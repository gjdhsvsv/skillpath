"""Only anonymous, sufficiently broad aggregates may affect material quality."""

from uuid import uuid4

from sqlalchemy import text

from app.route_planner import aggregate_quality


def test_threshold_distinct_contributors_revocation_and_private_materials(admin):
    # Isolated transaction, including the temporary threshold. No real-user data or text.
    with admin.connect() as db:
        transaction = db.begin()
        try:
            db.execute(text("UPDATE catalog_revision SET group_minimum=NULL"))
            assert aggregate_quality(db) == {}
            code = "test." + uuid4().hex
            db.execute(
                text("""
                INSERT INTO resources(code,title,kind,status,library_managed,checked_on)
                VALUES(:code,'合成公共样本','book','published',true,current_date)
            """),
                {"code": code},
            )
            db.execute(
                text("""
                INSERT INTO resource_items(code,resource_code,title,position,minutes,device)
                VALUES(:code,:code,'章节',1,10,'any')
            """),
                {"code": code},
            )
            learners = []
            for n in range(6):
                key = uuid4().hex
                uid = db.scalar(
                    text("""
                    INSERT INTO users(username,password_hash) VALUES(:name,'test-only-no-login')
                    RETURNING id
                """),
                    {"name": "group_" + key},
                )
                learners.append(uid)
                db.execute(
                    text("""
                    INSERT INTO study_records(user_id,local_day,origin_key,occurred_at,title,
                        feeling,source,item_code,origin_tag)
                    VALUES (:uid,current_date,:key,now(),'样本',:feeling,'manual',:code,:key)
                """),
                    {
                        "uid": uid,
                        "key": key,
                        "feeling": "有些困难" if n == 0 else "基本理解",
                        "code": code,
                    },
                )
            db.execute(
                text("""
                INSERT INTO study_records(user_id,local_day,origin_key,occurred_at,title,feeling,
                                          source,item_code,origin_tag)
                VALUES (:uid,current_date,'again',now(),'样本','很顺利','manual',:code,'test')
            """),
                {"uid": learners[1], "code": code},
            )
            db.execute(text("UPDATE catalog_revision SET group_minimum=5"))
            assert code not in aggregate_quality(db)
            db.execute(
                text("UPDATE users SET allow_group_stats=true WHERE id=ANY(:ids)"),
                {"ids": learners[:4]},
            )
            assert code not in aggregate_quality(db)  # Four people, five records.
            db.execute(
                text("UPDATE users SET allow_group_stats=true WHERE id=:uid"), {"uid": learners[4]}
            )
            assert aggregate_quality(db)[code] == 0.8
            db.execute(
                text("UPDATE users SET allow_group_stats=false WHERE id=:uid"), {"uid": learners[0]}
            )
            assert code not in aggregate_quality(db)
            db.execute(
                text("UPDATE users SET allow_group_stats=true WHERE id=:uid"), {"uid": learners[5]}
            )
            assert aggregate_quality(db)[code] == 1
            db.execute(
                text("UPDATE study_records SET deleted_at=now() WHERE user_id=:uid"),
                {"uid": learners[5]},
            )
            assert code not in aggregate_quality(db)
            db.execute(
                text("UPDATE users SET allow_group_stats=true WHERE id=:uid"), {"uid": learners[0]}
            )
            db.execute(
                text("UPDATE resources SET owner_id=:uid WHERE code=:code"),
                {"uid": learners[0], "code": code},
            )
            assert code not in aggregate_quality(db)
        finally:
            transaction.rollback()
