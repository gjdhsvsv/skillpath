"""Shared deployment and consent checks. A dashboard switch cannot enable transport."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from fastapi import Request
from sqlalchemy import Connection, text

from app.config import GoalProvider
from app.http import Problem
from app.model_access import key_loader
from app.service_templates import TEMPLATES
from app.writes import fingerprint

FLAGS = {
    "journal_extract": "SP_JOURNAL_AI",
    "resource_mapping": "SP_MAPPING_AI",
    "resource_recommendation": "SP_RECOMMENDATION_AI",
    "profile_review": "SP_PROFILE_AI",
}
CATEGORIES = {
    "goal_parse": "goal_draft",
    "difficulty_review": "difficulty",
    "journal_extract": "journal_text",
    "resource_mapping": "resource_outline",
    "resource_recommendation": "selected_materials",
    "profile_review": "profile_statistics",
}


@dataclass(frozen=True)
class Gate:
    epoch: int
    template: str
    monthly_tokens: int
    input_price: Decimal | None
    output_price: Decimal | None
    price_target: str | None


def consent_tag(account: UUID, revision: int, config: GoalProvider | None) -> str:
    return f'"{account}.{revision}.{fingerprint(config.scope if config else None)[:16]}"'


def deployed(request: Request, config: GoalProvider | None, purpose: str) -> bool:
    if not config:
        return False
    state = request.app.state
    if purpose == "goal_parse":
        return state.goal_parser is not None
    if purpose == "difficulty_review":
        return state.review_enabled
    return key_loader(state.settings, config, FLAGS[purpose]) is not None


def availability(db: Connection, request: Request, config: GoalProvider | None) -> dict[str, bool]:
    rows = db.execute(
        text("""
        SELECT p.purpose,s.enabled AND p.enabled AS enabled
          FROM service_purposes p CROSS JOIN service_settings s
    """)
    )
    return {r.purpose: r.enabled and deployed(request, config, r.purpose) for r in rows}


def gate(db: Connection, purpose: str, epoch: int | None = None, *, lock: bool = True) -> Gate:
    row = db.execute(
        text(
            """
            SELECT p.epoch,p.template_version,s.monthly_tokens,s.input_price,s.output_price,s.price_target
            FROM service_settings s CROSS JOIN service_purposes p
            WHERE s.enabled AND p.enabled AND p.purpose=:purpose
        """
            + (" FOR SHARE OF s,p" if lock else "")
        ),
        {"purpose": purpose},
    ).one_or_none()
    if (
        not row
        or row.template_version not in TEMPLATES[purpose]
        or (epoch is not None and row.epoch != epoch)
    ):
        raise Problem(503, "AI_DISABLED", "此用途已停用或配置已变化，仍可使用本机功能。")
    return Gate(
        row.epoch,
        row.template_version,
        row.monthly_tokens,
        row.input_price,
        row.output_price,
        row.price_target,
    )


def permissions(db: Connection, uid: int, target: str | None) -> dict[str, bool]:
    rows = db.execute(
        text("SELECT purpose,target FROM service_permissions WHERE user_id=:uid"), {"uid": uid}
    )
    return {r.purpose: bool(target and r.target == target) for r in rows}


def change_permissions(
    db: Connection,
    uid: int,
    target: str | None,
    revision: int,
    requested: dict[str, bool],
    enabled: bool,
) -> None:
    for purpose in FLAGS:
        allowed = enabled and requested.get(purpose)
        if enabled and purpose not in requested:
            continue
        params = {
            "uid": uid,
            "purpose": purpose,
            "target": target if allowed else None,
            "rev": revision,
        }
        db.execute(
            text("""
            INSERT INTO service_permissions(user_id,purpose,target,revision)
            VALUES(:uid,:purpose,:target,:rev)
            ON CONFLICT (user_id,purpose) DO UPDATE SET target=excluded.target,revision=excluded.revision
              WHERE service_permissions.target IS DISTINCT FROM excluded.target
        """),
            params,
        )
        if not allowed:
            # The worker fences the in-flight call and still settles its usage.
            db.execute(
                text("""
                UPDATE service_drafts SET source_text=NULL,candidate=NULL,version=version+1,
                    status=CASE WHEN status IN ('queued','succeeded') THEN 'cancelled' ELSE status END,
                    error_code=CASE WHEN status IN ('queued','succeeded') THEN 'CONSENT_REQUIRED' ELSE error_code END,
                    finished_at=CASE WHEN status='queued' THEN clock_timestamp() ELSE finished_at END
                WHERE user_id=:uid AND purpose=:purpose
                  AND (status='queued' OR source_text IS NOT NULL OR candidate IS NOT NULL)
            """),
                params,
            )
