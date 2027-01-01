"""F52 uses only disposable subjects and transaction-local snapshots, never a live cleanup scan."""

import secrets
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from conftest import Learner
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.accounts import replace_password
from app.auth import password_matches, verify_password
from app.config import Settings
from app.http import Problem
from app.privacy_cleanup import Event, cleanup_subject, decisions, replay_events, require_owner
from app.privacy_maintenance import Manifest, _capture_prior_profile_decisions, decode, encode
from app.profile import preferences
from app.seed import create_learner

API = "/api/v1"


def test_runtime_has_no_maintenance_authority(settings: Settings) -> None:
    runtime = settings.engine()
    try:
        with runtime.connect() as db:
            assert db.scalar(text("SELECT current_user")) == "skillpath_app"
            assert not db.scalar(
                text("""
                SELECT has_table_privilege('users','DELETE')
                    OR has_table_privilege('privacy_events','SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
                    OR has_table_privilege('privacy_origin','SELECT,INSERT,UPDATE,DELETE')
                    OR has_function_privilege('privacy_decision()','EXECUTE')
                    OR has_function_privilege('privacy_profile_decision()','EXECUTE')
                    OR has_function_privilege('privacy_model_rejection()','EXECUTE')
                    OR has_function_privilege('privacy_journal_source()','EXECUTE')
                    OR has_function_privilege('privacy_forget_candidate(bigint,uuid)','EXECUTE')
                    OR has_column_privilege('users','privacy_closure_hold','UPDATE')
                    OR has_column_privilege('journals','privacy_job_ids','UPDATE')
                    OR has_column_privilege('study_records','recommendation_id','UPDATE')
            """)
            )
            with pytest.raises(PermissionError):
                require_owner(db)
    finally:
        runtime.dispose()


def test_signed_manifest_rejects_wrong_origin_changes_and_duplicates():
    subject = uuid4()
    event = Event(
        event_id=uuid4(),
        subject=subject,
        action="erase",
        effective_at=datetime.now(UTC),
        kind=None,
        object_id=None,
    )
    source = Manifest(database="skillpath_test", installation=uuid4(), events=[event])
    key = secrets.token_bytes(32)
    packet = encode(source, key)
    assert decode(packet, key, source.database, source.installation) == source
    assert all(
        field not in packet for field in (b"password", b"username", b"body", b"token", b"login")
    )
    for invalid, other, db, installation in (
        (packet[:-1], key, source.database, source.installation),
        (packet, secrets.token_bytes(32), source.database, source.installation),
        (packet, key, "other", source.installation),
        (packet, key, source.database, uuid4()),
        (
            encode(source.model_copy(update={"events": [event, event]}), key),
            key,
            source.database,
            source.installation,
        ),
    ):
        with pytest.raises(ValueError):
            decode(invalid, other, db, installation)


@pytest.mark.parametrize("age,can_reverse", [(144, True), (168, False)])
def test_closure_and_reversal_share_the_same_clock(
    client: TestClient,
    admin: Engine,
    temporary_learner: Learner,
    age: int,
    can_reverse: bool,
):
    user = temporary_learner
    login = client.post(API + "/auth/session", json=user.login()).json()["data"]
    subject = UUID(login["account"]["id"])
    response = client.post(
        API + "/me/closure-requests",
        json={
            "current_password": user.password,
            "confirm": True,
        },
        headers={"Idempotency-Key": str(uuid4()), "X-CSRF-Token": login["csrf_token"]},
    )
    assert response.status_code == 201
    assert client.get(API + "/recycle-bin").status_code == 401
    assert client.post(API + "/auth/session", json=user.login()).status_code == 401
    args = {"uid": user.id, "hours": age, "subject": subject}
    try:
        with admin.begin() as db:
            db.execute(
                text("""
                UPDATE users SET closing_at=clock_timestamp()-make_interval(hours=>:hours)
                 WHERE id=:uid AND status='closing'
            """),
                args,
            )
            assert not db.scalar(
                text("""
                SELECT 1 FROM login_sessions WHERE user_id=:uid AND revoked_at IS NULL
            """),
                args,
            )
            if can_reverse:
                assert cleanup_subject(db, subject) == (0, 0)
        result = client.post(
            API + "/auth/closure-reversals", json={**user.login(), "confirm": True}
        )
        assert result.status_code == (204 if can_reverse else 401)
        with admin.begin() as db:
            expected = (0, 0) if can_reverse else (1, 0)
            assert cleanup_subject(db, subject) == expected
            assert cleanup_subject(db, subject) == (0, 0)
            assert bool(db.scalar(text("SELECT 1 FROM users WHERE id=:uid"), args)) == can_reverse
            assert decisions(db, subject=subject)[-1].action == (
                "reverse" if can_reverse else "erase"
            )
    finally:
        with admin.begin() as db:
            db.execute(text("DELETE FROM privacy_events WHERE subject=:subject"), args)
            db.execute(text("DELETE FROM account_events WHERE actor_id=:uid"), args)


@pytest.mark.parametrize("reverse", [False, True])
def test_replay_password_hold_survives_closure_and_reversal(
    admin: Engine, temporary_learner: Learner, reverse: bool
):
    user = temporary_learner
    args = {"uid": user.id, "hours": 24 if reverse else 168}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        checkpoint = db.begin_nested()
        replace_password(db, user.id, SecretStr(secrets.token_urlsafe()))
        db.execute(
            text("""
            UPDATE users SET status='closing',closing_at=clock_timestamp()-make_interval(hours=>:hours)
             WHERE id=:uid
        """),
            args,
        )
        if reverse:
            db.execute(text("UPDATE users SET status='active',closing_at=NULL WHERE id=:uid"), args)
        events = decisions(db, subject=subject)
        assert [event.action for event in events] == ["restrict", "close"] + (
            ["reverse"] if reverse else []
        )
        checkpoint.rollback()
        verify_password(db, user.id, SecretStr(user.password))
        assert replay_events(db, events[:2]) == 2
        row = db.execute(
            text("SELECT status,closing_at,privacy_closure_hold FROM users WHERE id=:uid"), args
        ).one()
        assert row.status == "closing" and row.closing_at == events[1].effective_at
        assert row.privacy_closure_hold
        # The anonymous reversal endpoint uses this verifier even for closing accounts.
        usable = password_matches(
            db.execute(text("SELECT password_hash FROM users WHERE id=:uid"), args).scalar_one(),
            SecretStr(user.password),
        )
        assert not usable
        if reverse:
            assert cleanup_subject(db, subject) == (0, 0)
            assert replay_events(db, events) == 1
            assert db.scalar(
                text("SELECT status='disabled' AND closing_at IS NULL FROM users WHERE id=:uid"),
                args,
            )
            db.execute(text("UPDATE users SET status='active' WHERE id=:uid"), args)
            with pytest.raises(Problem) as rejected:
                verify_password(db, user.id, SecretStr(user.password))
            assert rejected.value.status == 403
        else:
            assert cleanup_subject(db, subject) == (1, 0)
            assert decisions(db, subject=subject)[-1].action == "erase"
        assert replay_events(db, events) == 0
        db.rollback()


def test_replay_inference_and_suggestion_decisions_are_minimal_and_scoped(
    admin: Engine, temporary_learner: Learner
):
    uid = temporary_learner.id
    args = {"uid": uid, "sid": uuid4()}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        db.execute(
            text("""
            INSERT INTO learner_profiles(user_id,manual,disabled_inferences)
             VALUES(:uid,'{"major":"保留手填"}',ARRAY['media_types'])
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO profile_suggestions(id,user_id,preference_key,source,proposed_value,basis,scope,state)
            VALUES (:sid,:uid,'preferred_language','model','"en"','{}','旧建议','accepted'),
              (gen_random_uuid(),:uid,'session_min','model','30','{}','合成依据','edited'),
              (gen_random_uuid(),:uid,'session_min','statistics','25','{}','合成依据','pending'),
              (gen_random_uuid(),:uid,'free_only','model','true','{}','独立偏好','accepted')
        """),
            args,
        )
        checkpoint = db.begin_nested()
        db.execute(
            text("""
            UPDATE learner_profiles SET disabled_inferences=ARRAY['media_types','session_min']
             WHERE user_id=:uid
        """),
            args,
        )
        db.execute(text("DELETE FROM profile_suggestions WHERE user_id=:uid AND id=:sid"), args)
        events = decisions(db, subject=subject)
        assert [(e.kind, e.object_id) for e in events] == [
            ("inference", "media_types"),
            ("inference", "session_min"),
            ("suggestion", str(args["sid"])),
        ]
        assert all(e.action == "purge" for e in events)
        packet = Manifest(
            database="skillpath_test", installation=uuid4(), events=events
        ).model_dump_json()
        assert all(
            value not in packet
            for value in ("保留手填", "旧建议", "合成依据", "preferred_language", "basis")
        )
        checkpoint.rollback()
        assert preferences(db, uid).effective["session_min"] == 30
        assert replay_events(db, events) == 2
        assert replay_events(db, events) == 0
        assert decisions(db, subject=subject) == events
        current = preferences(db, uid)
        assert current.disabled_inferences == ["media_types", "session_min"]
        assert current.effective == {"major": "保留手填", "free_only": True}
        assert not db.scalar(text("SELECT 1 FROM profile_suggestions WHERE id=:sid"), args)
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM profile_suggestions
             WHERE user_id=:uid AND preference_key='session_min' AND state='superseded'
        """),
                args,
            )
            == 2
        )
        db.rollback()


@pytest.mark.parametrize("state,manual", [("accepted", False), ("edited", True)])
def test_replay_model_rejection_is_scoped_and_repeatable(
    admin: Engine, temporary_learner: Learner, state: str, manual: bool
):
    uid = temporary_learner.id
    with admin.connect() as db:
        peer = create_learner(db, "test_" + secrets.token_hex(8), secrets.token_urlsafe())
        args = {"uid": uid, "peer": peer, "sid": uuid4(), "foreign": uuid4(), "state": state}
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        db.execute(
            text("""
            INSERT INTO learner_profiles(user_id,manual) VALUES(:uid,
                CASE WHEN :manual THEN jsonb_build_object('session_min',17) ELSE '{}'::jsonb END)
        """),
            {**args, "manual": manual},
        )
        db.execute(
            text("""
            INSERT INTO profile_suggestions(id,user_id,preference_key,source,proposed_value,basis,scope,state,version)
            VALUES (:sid,:uid,'session_min','model','32','{}','原建议',:state,2),
                   (:foreign,:peer,'session_min','model','45','{}','他人建议','accepted',2),
                   (gen_random_uuid(),:uid,'session_min','statistics','25','{}','并存建议','pending',1),
                   (gen_random_uuid(),:uid,'free_only','model','true','{}','另一偏好','accepted',2)
        """),
            args,
        )
        old = preferences(db, uid)
        checkpoint = db.begin_nested()
        db.execute(
            text("""
            UPDATE profile_suggestions SET state='rejected',decided_at=clock_timestamp(),version=version+1
             WHERE user_id=:uid AND id=:sid
        """),
            args,
        )
        _capture_prior_profile_decisions(db, subject=subject)
        (event,) = decisions(db, subject=subject)
        assert event.kind == "suggestion_rejection" and event.object_id == str(args["sid"])
        checkpoint.rollback()

        unrelated = event.model_copy(
            update={"event_id": uuid4(), "object_id": str(args["foreign"])}
        )
        assert replay_events(db, [unrelated]) == 1
        assert preferences(db, uid) == old
        assert preferences(db, peer).effective == {"session_min": 45}
        assert replay_events(db, [event]) == 1
        assert replay_events(db, [event]) == 0
        assert decisions(db, subject=subject) == [unrelated, event]
        assert replay_events(db, [event.model_copy(update={"event_id": uuid4()})]) == 1
        current = preferences(db, uid)
        assert current.version == 2 and current.manual == old.manual
        assert current.effective == {**old.manual, "free_only": True}
        assert db.execute(
            text("""
            SELECT state,version,decided_at FROM profile_suggestions WHERE user_id=:uid AND id=:sid
        """),
            args,
        ).one() == ("rejected", 3, event.effective_at)
        assert (
            db.scalar(
                text("""
            SELECT count(*) FROM profile_suggestions WHERE user_id=:uid AND source='statistics'
                AND state='pending' AND version=1
        """),
                args,
            )
            == 1
        )
        db.rollback()


def test_pre_upgrade_profile_decisions_use_only_existing_owner_facts(
    admin: Engine, temporary_learner: Learner
):
    args = {"uid": temporary_learner.id, "gone": uuid4(), "keep": uuid4(), "rejected": uuid4()}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        # Model a pre-0016 snapshot without changing triggers or other learners.
        db.execute(text("SET LOCAL skillpath.privacy_replay='on'"))
        db.execute(
            text("""
            INSERT INTO learner_profiles(user_id,disabled_inferences) VALUES(:uid,ARRAY['free_only'])
        """),
            args,
        )
        db.execute(text("SET LOCAL skillpath.privacy_replay='off'"))
        db.execute(
            text("""
            INSERT INTO profile_suggestions(id,user_id,preference_key,source,proposed_value,basis,scope,state)
            VALUES(:keep,:uid,'session_min','model','25','{}','保留建议','accepted'),
                  (:rejected,:uid,'session_min','model','22','{}','旧偏好','rejected'),
                  (gen_random_uuid(),:uid,'session_min','statistics','23','{}','统计建议','rejected')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO request_keys(user_id,operation,request_id,input_tag,result_ref)
             SELECT :uid,'POST /api/v1/me/profile-suggestions/'||id||'/decisions',
                    gen_random_uuid(),'sample',id::text
             FROM unnest(ARRAY[CAST(:gone AS uuid),CAST(:gone AS uuid),CAST(:keep AS uuid)]) AS ids(id)
        """),
            args,
        )
        assert not decisions(db, subject=subject)
        _capture_prior_profile_decisions(db, subject=subject)
        _capture_prior_profile_decisions(db, subject=subject)
        recorded = decisions(db, subject=subject)
        assert len(recorded) == 3
        assert {(e.kind, e.object_id) for e in recorded} == {
            ("inference", "free_only"),
            ("suggestion", str(args["gone"])),
            ("suggestion_rejection", str(args["rejected"])),
        }
        db.rollback()


def test_replay_journal_removes_exact_candidate_even_before_link_was_saved(
    admin: Engine, temporary_learner: Learner
):
    args = {"uid": temporary_learner.id, "job": uuid4()}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        db.execute(
            text("""
            INSERT INTO service_drafts(id,user_id,purpose,source_tag,context_tag,target,auth_rev,
                                       status,candidate,decision)
            VALUES(:job,:uid,'journal_extract','old','context','test',1,'succeeded','{}','accept'),
                (gen_random_uuid(),:uid,'journal_extract','other','context','test',1,'succeeded','{}','accept')
        """),
            args,
        )
        checkpoint = db.begin_nested()
        jid = db.scalar(
            text("""
            INSERT INTO journals(user_id,kind,body,local_day,extraction_id,extraction)
            VALUES(:uid,'journal','临时日志',current_date,gen_random_uuid(),
                   jsonb_build_object('service_job_id',CAST(:job AS text))) RETURNING id
        """),
            args,
        )
        db.execute(
            text("""
            UPDATE journals SET extraction=NULL,extraction_id=NULL,deleted_at=now()-interval '31 days'
             WHERE user_id=:uid AND id=:jid
        """),
            {**args, "jid": jid},
        )
        assert cleanup_subject(db, subject) == (0, 1)
        events = decisions(db, subject=subject)
        assert [(e.kind, e.object_id) for e in events] == [
            ("journal_candidate", str(args["job"])),
            ("journal", str(jid)),
        ]
        checkpoint.rollback()
        assert replay_events(db, events) == 2
        assert replay_events(db, events) == 0
        assert db.scalars(
            text("""
            SELECT source_tag FROM service_drafts WHERE user_id=:uid AND candidate IS NOT NULL
        """),
            args,
        ).all() == ["other"]
        db.rollback()


def test_resource_replay_removes_route_selection_without_a_stage_or_task(
    admin: Engine, temporary_learner: Learner
):
    args = {"uid": temporary_learner.id, "code": "lib." + uuid4().hex, "keep": "lib." + uuid4().hex}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        db.execute(
            text("""
            INSERT INTO resources(code,owner_id,library_managed,kind,title,status)
            VALUES (:code,:uid,true,'book','旧选择','preview'),(:keep,:uid,true,'book','保留','preview')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO goals(user_id,title,criteria,input_revision,route_options) VALUES
            (:uid,'已选','读完',7,jsonb_build_object('required_level','applied','selected_resources',
                jsonb_build_object('1',CAST(:code AS text),'2',CAST(:keep AS text),'3',CAST(:code AS text)))),
            (:uid,'未选','保留',8,jsonb_build_object('selected_resources',
                jsonb_build_object('1',CAST(:keep AS text))))
        """),
            args,
        )
        checkpoint = db.begin_nested()
        db.execute(text("DELETE FROM resources WHERE owner_id=:uid AND code=:code"), args)
        events = decisions(db, subject=subject)
        assert [(e.kind, e.object_id) for e in events] == [("resource", args["code"])]
        checkpoint.rollback()
        assert replay_events(db, events) == 1
        assert replay_events(db, events) == 0
        changed, other = db.execute(
            text(
                "SELECT version,input_revision,route_options FROM goals WHERE user_id=:uid ORDER BY id"
            ),
            args,
        ).all()
        assert changed.version == 2 and changed.input_revision is None
        assert changed.route_options == {
            "required_level": "applied",
            "selected_resources": {"2": args["keep"]},
        }
        assert other.version == 1 and other.input_revision == 8
        assert other.route_options == {"selected_resources": {"1": args["keep"]}}
        assert db.scalars(text("SELECT code FROM resources WHERE owner_id=:uid"), args).all() == [
            args["keep"]
        ]
        db.rollback()


def test_old_snapshot_cannot_revive_erased_subject_or_affect_reused_name(
    admin: Engine,
    temporary_learner: Learner,
):
    # This transaction never commits. Its savepoint represents the old snapshot,
    # including an unexpired recycle item, private material, a charge and a login.
    user = temporary_learner
    args = {"uid": user.id, "code": "lib." + uuid4().hex}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        db.execute(text("INSERT INTO learner_profiles(user_id) VALUES(:uid)"), args)
        db.execute(
            text("""
            INSERT INTO resources(code,owner_id,library_managed,kind,title,status)
            VALUES(:code,:uid,true,'book','临时教材','preview')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO working_drafts(user_id,kind,draft_key,content) VALUES(:uid,'journal','new','{}')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO journals(user_id,kind,body,local_day,deleted_at)
            VALUES(:uid,'journal','临时内容',current_date,now())
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO login_sessions(user_id,token_hash,epoch,expires_at)
              VALUES(:uid,gen_random_uuid()::text,1,now()+interval '1 day')
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO request_keys(user_id,operation,request_id,input_tag,result_ref)
              VALUES(:uid,'test',gen_random_uuid(),'sample','temporary')
        """),
            args,
        )
        call = db.scalar(
            text("""
            INSERT INTO ai_calls(user_id,source_id,source_version,auth_rev,reserved_tokens,model,
                                 template_version,state)
              VALUES(:uid,gen_random_uuid(),1,1,25,'sample','1','uncertain') RETURNING id
        """),
            args,
        )
        checkpoint = db.begin_nested()
        db.execute(
            text("""
            UPDATE users SET status='closing',closing_at=clock_timestamp()-interval '168 hours'
              WHERE id=:uid
        """),
            args,
        )
        assert cleanup_subject(db, subject) == (1, 0)
        events = decisions(db, subject=subject)
        assert events[-1].action == "erase"
        checkpoint.rollback()
        assert db.scalar(text("SELECT status FROM users WHERE id=:uid"), args) == "active"
        assert replay_events(db, events) == len(events)
        for table in (
            "login_sessions",
            "journals",
            "learner_profiles",
            "working_drafts",
            "request_keys",
        ):
            assert not db.scalar(text(f"SELECT 1 FROM {table} WHERE user_id=:uid"), args)
        assert not db.scalar(text("SELECT 1 FROM resources WHERE code=:code"), args)
        assert not db.scalar(text("SELECT 1 FROM users WHERE id=:uid"), args)
        assert db.scalar(
            text("""
            SELECT user_id IS NULL AND source_id IS NULL AND base_url IS NULL
              AND state='uncertain' AND reserved_tokens=25 FROM ai_calls WHERE id=:id
        """),
            {"id": call},
        )
        replacement = create_learner(db, user.username, secrets.token_urlsafe())
        assert replay_events(db, events) == 0
        assert db.scalar(text("SELECT 1 FROM users WHERE id=:new"), {"new": replacement}) == 1
        db.rollback()


def test_replay_before_trash_preserves_reversal_but_never_old_permissions(
    admin: Engine,
    temporary_learner: Learner,
):
    args = {"uid": temporary_learner.id}
    with admin.connect() as db:
        subject = db.execute(text("SELECT public_id FROM users WHERE id=:uid"), args).scalar_one()
        db.execute(
            text("""
            UPDATE users SET ai_enabled=true,allow_goal_parse=true,allow_group_stats=true WHERE id=:uid
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO service_permissions(user_id,purpose,target,revision)
              VALUES(:uid,'journal_extract','test',1)
        """),
            args,
        )
        db.execute(
            text("""
            INSERT INTO journals(user_id,kind,body,local_day)
             VALUES(:uid,'note','旧版本的笔记',current_date)
        """),
            args,
        )
        checkpoint = db.begin_nested()
        db.execute(
            text("""
            UPDATE journals SET deleted_at=now()-interval '31 days' WHERE user_id=:uid
        """),
            args,
        )
        assert cleanup_subject(db, subject) == (0, 1)
        db.execute(
            text("""
            UPDATE users SET status='closing',closing_at=clock_timestamp() WHERE id=:uid
        """),
            args,
        )
        db.execute(text("UPDATE users SET status='active',closing_at=NULL WHERE id=:uid"), args)
        events = decisions(db, subject=subject)
        assert [e.action for e in events] == ["purge", "close", "reverse"]
        checkpoint.rollback()
        assert db.scalar(
            text("SELECT 1 FROM journals WHERE user_id=:uid AND deleted_at IS NULL"), args
        )
        assert replay_events(db, events) == 3
        assert replay_events(db, events) == 0
        assert not db.scalar(text("SELECT 1 FROM journals WHERE user_id=:uid"), args)
        assert db.scalar(
            text("""
            SELECT status='active' AND NOT ai_enabled AND NOT allow_goal_parse
                   AND NOT allow_group_stats AND closing_at IS NULL
            FROM users WHERE id=:uid
        """),
            args,
        )
        assert not db.scalar(
            text("""
            SELECT 1 FROM service_permissions WHERE user_id=:uid AND target IS NOT NULL
        """),
            args,
        )
        db.rollback()
