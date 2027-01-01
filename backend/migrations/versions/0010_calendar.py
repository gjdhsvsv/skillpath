"""Dated calendar overlays, budget lists and revalidated plan versions."""

from alembic import op

revision = "0010_calendar"
down_revision = "0009_goals"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE time_rules DROP CONSTRAINT time_rules_pkey,
            DROP CONSTRAINT time_rules_scope_check,
            ADD COLUMN id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            ADD COLUMN version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
            ADD COLUMN start_date date,
            ADD COLUMN end_date date,
            ADD COLUMN operation text NOT NULL DEFAULT 'replace',
            ADD COLUMN daily_min integer[],
            ADD COLUMN weekly_min integer;
        UPDATE time_rules SET operation='cancel' WHERE scope='once';
        -- Null dates preserve the original weekly editor and the D04 fixture.
        ALTER TABLE time_rules ADD CONSTRAINT calendar_period CHECK (
            (start_date IS NULL AND end_date IS NULL AND scope IN ('future','once'))
            OR (start_date IS NOT NULL AND start_date BETWEEN week_start AND week_start+6
                AND ((scope='future' AND end_date IS NULL)
                  OR (scope='once' AND end_date IS NOT NULL AND end_date=start_date)
                  OR (scope='range' AND end_date IS NOT NULL AND end_date>=start_date)))),
            ADD CONSTRAINT calendar_amount CHECK (
                operation IN ('add','cancel','replace') AND (
                (daily_min IS NULL AND weekly_min IS NULL) OR
                (operation='replace' AND slots='[]'::jsonb AND
                  ((daily_min IS NOT NULL AND weekly_min IS NULL AND cardinality(daily_min)=7
                    AND array_position(daily_min,NULL) IS NULL
                    AND 0<=ALL(daily_min) AND 1440>=ALL(daily_min))
                   OR (daily_min IS NULL AND weekly_min BETWEEN 0 AND 10080)))));
        CREATE INDEX calendar_owner ON time_rules(user_id,week_start);
        CREATE UNIQUE INDEX calendar_grid ON time_rules(user_id,week_start,scope)
            WHERE start_date IS NULL;

        ALTER TABLE weekly_plans
            ADD COLUMN mode text NOT NULL DEFAULT 'slots' CHECK (mode IN ('slots','daily','weekly')),
            ADD COLUMN source text NOT NULL DEFAULT '原周计划',
            ADD COLUMN restore_from_id uuid,
            ADD FOREIGN KEY (user_id,week_start,restore_from_id)
                REFERENCES weekly_plans(user_id,week_start,id);
        -- The original multi-column checks have generated names. Keep the duration bounds.
        DO $migration$
        DECLARE c record;
        BEGIN
            FOR c IN SELECT conname FROM pg_constraint
                WHERE conrelid='plan_entries'::regclass AND contype='c'
                  AND pg_get_constraintdef(oid) LIKE '%IS NULL%'
            LOOP
                EXECUTE format('ALTER TABLE plan_entries DROP CONSTRAINT %I', c.conname);
            END LOOP;
        END $migration$;
        ALTER TABLE plan_entries DROP CONSTRAINT plan_entries_pkey,
            DROP CONSTRAINT plan_entries_minutes_check,
            ADD COLUMN entry_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            ADD COLUMN recommendation_id uuid,
            ADD COLUMN priority smallint CHECK (priority BETWEEN 1 AND 5),
            ADD COLUMN list_order integer CHECK (list_order>0),
            ADD COLUMN old_list_order integer CHECK (old_list_order>0),
            ADD CONSTRAINT calendar_minutes CHECK (minutes>0 OR (minutes=0 AND change='unplaced')),
            ADD CONSTRAINT calendar_position CHECK (
                (change='unplaced' AND day IS NULL AND start_min IS NULL AND list_order IS NULL)
                OR (change<>'unplaced' AND (
                    (list_order IS NOT NULL AND start_min IS NULL)
                    OR (list_order IS NULL AND day IS NOT NULL AND start_min IS NOT NULL)))),
            ADD CONSTRAINT calendar_previous CHECK (
                (old_list_order IS NOT NULL AND old_start_min IS NULL)
                OR (old_list_order IS NULL AND (old_day IS NULL)=(old_start_min IS NULL))),
            ADD CONSTRAINT calendar_review FOREIGN KEY (user_id,task_id,recommendation_id)
                REFERENCES difficulties(user_id,task_id,id) ON DELETE CASCADE;
        CREATE UNIQUE INDEX calendar_task ON plan_entries(user_id,plan_id,task_id)
            WHERE recommendation_id IS NULL;
        CREATE UNIQUE INDEX calendar_review_entry ON plan_entries(user_id,plan_id,recommendation_id)
            WHERE recommendation_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DO $migration$
        BEGIN
            IF EXISTS (SELECT FROM time_rules WHERE start_date IS NOT NULL
                        OR daily_min IS NOT NULL OR weekly_min IS NOT NULL)
                OR EXISTS (SELECT FROM weekly_plans WHERE mode<>'slots'
                           OR restore_from_id IS NOT NULL OR source<>'原周计划')
                OR EXISTS (SELECT FROM plan_entries WHERE recommendation_id IS NOT NULL
                           OR list_order IS NOT NULL OR old_list_order IS NOT NULL OR minutes=0)
            THEN
                RAISE EXCEPTION 'Back up dated rules and new plan versions before downgrading';
            END IF;
        END $migration$;
        DROP INDEX calendar_task, calendar_review_entry;
        ALTER TABLE plan_entries DROP CONSTRAINT calendar_minutes,
            DROP COLUMN entry_id, DROP COLUMN recommendation_id, DROP COLUMN priority,
            DROP COLUMN list_order, DROP COLUMN old_list_order,
            ADD PRIMARY KEY (user_id,plan_id,task_id),
            ADD CONSTRAINT plan_entries_minutes_check CHECK (minutes>0),
            ADD CHECK ((day IS NULL)=(start_min IS NULL)),
            ADD CHECK ((day IS NULL)=(change='unplaced')),
            ADD CHECK ((old_day IS NULL)=(old_start_min IS NULL));
        ALTER TABLE weekly_plans DROP COLUMN mode, DROP COLUMN source, DROP COLUMN restore_from_id;
        DROP INDEX calendar_owner, calendar_grid;
        ALTER TABLE time_rules DROP COLUMN id, DROP COLUMN version, DROP COLUMN start_date,
            DROP COLUMN end_date, DROP COLUMN operation, DROP COLUMN daily_min, DROP COLUMN weekly_min,
            ADD PRIMARY KEY (user_id,week_start,scope),
            ADD CONSTRAINT time_rules_scope_check CHECK (scope IN ('future','once'));
    """)
