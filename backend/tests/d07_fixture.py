"""D07. Disposable PostgreSQL snapshot with synthetic accounts, no reusable passwords."""

import secrets
import time
from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

from sqlalchemy import Connection, text

from app.auth import token_hash
from app.config import GoalProvider, Settings
from app.manage import bootstrap
from app.service_policy import consent_tag

MONDAY = "2026-12-21"
TODAY = "2026-12-22"
HOST = "127.0.0.1"
PORT = 5187
ORIGIN = f"http://{HOST}:{PORT}"


@contextmanager
def isolated_database(*, install: bool = True):
    base = Settings.load()
    if (base.environment, base.database, base.port) != ("test", "skillpath_test", 55434):
        raise RuntimeError("D07 只允许在本机隔离测试集群运行。")
    name = "skillpath_test_d07_" + uuid4().hex
    settings = replace(base, database=name, origin=ORIGIN)
    master = base.engine(admin=True)
    try:
        with master.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
            if db.scalar(text("SELECT current_database()")) != "skillpath_test":
                raise RuntimeError("测试集群与环境不符。")
            db.exec_driver_sql("CREATE DATABASE " + name)
            try:
                if install:
                    bootstrap(settings)
                yield settings
            finally:
                # Do not forcibly disconnect other clients or touch pre-existing databases.
                db.exec_driver_sql("DROP DATABASE " + name)
    finally:
        master.dispose()


def populate(db: Connection) -> list[tuple[str, str, str]]:
    if db.scalar(text("SELECT count(*) FROM users")):
        raise RuntimeError("D07 快照仅写入全新空库。")
    # One exercise per material. Distinct codes keep the real monthly preset unchanged.
    db.execute(
        text("""
        INSERT INTO topics(code,name,description,minutes,difficulty)
        SELECT 'py.d07-'||n,'练习 '||n,'合成知识点',20,2
        FROM generate_series(1,1000-(SELECT count(*) FROM topics)) n;
        INSERT INTO resources(code,title,kind,url,language,cost,currency,checked_on,status,library_managed)
        SELECT 'd07-'||n,'课程 '||n,'tutorial','https://example.org/d07/'||n,
               'zh-CN',0,'CNY','2026-12-21','published',true
        FROM generate_series(1,5000-(SELECT count(*) FROM resources)) n;
        INSERT INTO resource_items(code,resource_code,title,position,minutes,device,url)
        SELECT code,code,'目录第一章',1,20,'computer',url FROM resources WHERE code LIKE 'd07-%';
        INSERT INTO item_topics(item_code,topic_code,coverage,guidance)
        SELECT code,'py.d07-'||(1+(substr(code,5)::int-1)%992),'practice','独立完成并核对'
        FROM resource_items WHERE code LIKE 'd07-%';

        INSERT INTO users(username,password_hash,ai_enabled)
        SELECT 'd07-'||n,'no password',true FROM generate_series(1,200) n;
        INSERT INTO planning_state(user_id,sample_day) SELECT id,'2026-12-22' FROM users;
        INSERT INTO goals(user_id,title,criteria)
        SELECT id,'目标 '||n,'核对练习' FROM users,generate_series(1,2) n WHERE id<=50;
        INSERT INTO tasks(user_id,title,estimated_min,state,completed_at,topic_code,item_code,device,completion_rule)
        SELECT id,'独立练习 '||n,20,CASE WHEN n%4=0 THEN 'completed' ELSE 'pending' END,
               CASE WHEN n%4=0 THEN timestamptz '2026-12-21 15:00:00+08' END,
               'py.d07-'||n,'d07-'||n,'computer','独立完成并核对'
          FROM users,generate_series(1,40) n WHERE id<=50;
        INSERT INTO task_goals(user_id,task_id,goal_id,ordinal)
        SELECT t.user_id,t.id,g.id,1+((substr(t.item_code,5)::int-1)%20)
        FROM tasks t JOIN goals g ON t.user_id=g.user_id
          AND g.title='目标 '||(1+(substr(t.item_code,5)::int-1)/20);
        INSERT INTO study_records(user_id,task_id,occurred_at,local_day,duration_sec,origin_key,
                                  title,item_code,result)
        SELECT t.user_id,t.id,timestamptz '2026-12-22 10:00:00+08'-n*interval '5 hours',
               (timestamp '2026-12-22 10:00:00'-n*interval '5 hours')::date,1200,'d07-'||n,
               t.title,t.item_code,'completed'
        FROM tasks t,generate_series(0,99) n WHERE t.item_code='d07-'||((1+n%10)*4);
        INSERT INTO time_rules(user_id,week_start,scope,slots)
        SELECT id,'2026-11-30','future',(SELECT jsonb_agg(jsonb_build_object('weekday',d,
            'start_min',1140,'end_min',1260)) FROM generate_series(1,7) d)
        FROM users WHERE id<=50;
        INSERT INTO weekly_plans(user_id,week_start,version_no,input_revision,basis,status,strategy,
                                 available_min,cap_min,scheduled_min,confirmed_at)
        SELECT id,date '2026-12-21'-n*7,1,1,'D07','current','initial',840,672,100,now()
        FROM users,generate_series(0,3) n WHERE id<=50;
        INSERT INTO plan_entries(user_id,plan_id,task_id,title,goal_titles,day,start_min,minutes,
                                 completed,locked,change,reason)
        SELECT p.user_id,p.id,t.id,t.title,ARRAY['目标 1'],p.week_start+n,1140,20,
               false,false,'added','D07'
        FROM weekly_plans p CROSS JOIN generate_series(1,5) n
        JOIN tasks t ON t.item_code='d07-'||(n*2-1) WHERE p.user_id=t.user_id;
    """)
    )
    db.execute(
        text("""
        INSERT INTO service_permissions(user_id,purpose,target,revision)
        SELECT id,'journal_extract',:target,1 FROM users WHERE id<=30
    """),
        {"target": GoalProvider().scope},
    )
    plans = db.execute(
        text("""
        SELECT p.user_id,p.id,u.public_id,u.auth_rev
        FROM weekly_plans p JOIN users u ON u.id=p.user_id
        WHERE p.user_id<=30 AND p.week_start=:week ORDER BY p.user_id
    """),
        {"week": MONDAY},
    ).all()
    tokens = [secrets.token_urlsafe(32) for _ in plans]
    db.execute(
        text("""
        INSERT INTO login_sessions(user_id,token_hash,epoch,expires_at)
        VALUES(:uid,:token,1,now()+interval '2 hours')
    """),
        [
            {"uid": p.user_id, "token": token_hash(token)}
            for p, token in zip(plans, tokens, strict=True)
        ],
    )
    sizes = tuple(
        db.execute(
            text("""
        SELECT (SELECT count(*) FROM users),(SELECT count(DISTINCT user_id) FROM study_records
               WHERE local_day='2026-12-22'),(SELECT count(*) FROM login_sessions),
               (SELECT count(*) FROM topics),(SELECT count(*) FROM resources WHERE status='published'),
               (SELECT count(*) FROM goals),(SELECT count(*) FROM tasks),(SELECT count(*) FROM task_goals),
               (SELECT count(*) FROM study_records),(SELECT count(*) FROM weekly_plans)
    """)
        ).one()
    )
    if sizes != (200, 50, 30, 1000, 5000, 100, 2000, 2000, 5000, 200):
        raise RuntimeError(f"快照规模不符 {sizes}")
    db.execute(text("ANALYZE"))
    # Snapshot each synthetic learner's displayed permissions before the timed batches.
    config = GoalProvider()
    return [
        (token, str(p.id), consent_tag(p.public_id, p.auth_rev, config))
        for token, p in zip(tokens, plans, strict=True)
    ]


def collect(db: Connection, delay: float) -> tuple[list[dict], int]:
    """Drain after the measurement window. Return only counters and timing data."""
    finish = time.monotonic() + min(60, 5 + delay * 6)
    pending = text(
        "SELECT EXISTS (SELECT FROM service_drafts WHERE status IN ('queued','running'))"
    )
    while db.scalar(pending) and time.monotonic() < finish:
        time.sleep(0.2)
    rows = db.execute(
        text("""
        SELECT status,error_code,extract(epoch FROM created_at)::float*1000 AS created,
               extract(epoch FROM started_at-created_at)::float*1000 AS waiting,
               extract(epoch FROM finished_at-created_at)::float*1000 AS total
        FROM service_drafts
    """)
    ).mappings()
    saved = db.scalar(text("SELECT count(*) FROM study_records WHERE source='manual'"))
    return [dict(row) for row in rows], int(saved)
