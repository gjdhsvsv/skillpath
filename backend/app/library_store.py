"""Resource visibility, immutable chapter identities and publication snapshots."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import ValidationError
from sqlalchemy import Connection, text

from app.http import Problem
from app.library_models import Edit, Item, Material, Metadata, safe_url


def missing() -> Problem:
    return Problem(404, "NOT_FOUND", "找不到这份材料或关联的内容。")


def conflict() -> Problem:
    return Problem(409, "STATE_CONFLICT", "材料或引用已经变化，请刷新后重新核对。")


def revision(data: dict) -> str:
    return f'"resource-{data["id"]}-{data["version"]}"'


def available_link(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return safe_url(value)
    except ValueError:
        return None


def active_topics(db: Connection, codes: set[str] | None = None) -> dict[str, str]:
    if codes is not None and not codes:
        return {}
    return dict(
        db.execute(
            text("""
        SELECT t.code,t.name FROM topics t JOIN learning_domains d ON d.code=t.domain_id
         WHERE t.active AND d.active AND (CAST(:codes AS text[]) IS NULL OR t.code=ANY(:codes))
         ORDER BY d.code,t.code
    """),
            {"codes": sorted(codes) if codes else None},
        )
        .tuples()
        .all()
    )


def _metadata(row) -> dict:
    return {k: row[k] for k in Metadata.model_fields}


# All account-scoped projections stay tied to the authenticated user, including on public rows.
_LIST = """
    SELECT r.*,
       ARRAY(SELECT g.public_id FROM goal_resources l
            JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
            WHERE l.user_id=:uid AND l.resource_code=r.code AND g.state<>'trashed'
            ORDER BY g.id) AS goal_ids,
       ARRAY(SELECT g.public_id FROM goals g WHERE g.user_id=:uid AND g.state<>'trashed' AND (
           EXISTS (SELECT FROM stages s WHERE s.user_id=g.user_id AND s.goal_id=g.id
                    AND s.primary_resource_code=r.code)
           OR EXISTS (SELECT FROM task_goals l JOIN tasks t ON (t.user_id,t.id)=(l.user_id,l.task_id)
                      JOIN resource_items i ON i.code=t.item_code
                      WHERE l.user_id=g.user_id AND l.goal_id=g.id AND NOT l.skipped
                        AND i.resource_code=r.code)) ORDER BY g.id) AS used_goal_ids,
       EXISTS(SELECT FROM resource_items i WHERE i.resource_code=r.code AND (
           EXISTS(SELECT FROM library_positions p WHERE p.user_id=:uid AND p.item_code=i.code)
           OR EXISTS(SELECT FROM study_records h WHERE h.user_id=:uid AND h.item_code=i.code
                     AND h.deleted_at IS NULL))) OR
       EXISTS(SELECT FROM library_changes c WHERE c.user_id=:uid
                   AND r.code IN (c.old_resource,c.new_resource)) AS history,
       ARRAY(SELECT DISTINCT m.topic_code FROM resource_items i JOIN item_topics m ON m.item_code=i.code
             JOIN topics t ON t.code=m.topic_code AND t.active
             WHERE i.resource_code=r.code AND i.active ORDER BY m.topic_code) AS topic_ids,
       (SELECT count(*) FROM resource_items i WHERE i.resource_code=r.code AND i.active) AS item_count
    FROM resources r
"""


def summary(row) -> dict:
    return {
        "id": row.code,
        "kind": row.kind,
        "title": row.title,
        "scope": "public" if row.owner_id is None else "private",
        "status": row.status,
        "version": row.version,
        "checked_on": row.checked_on,
        "url": available_link(row.url) if row.status != "withdrawn" else None,
        "metadata": _metadata(row._mapping),
        "goal_ids": row.goal_ids,
        "used_goal_ids": row.used_goal_ids,
        "history": row.history,
        "topic_ids": row.topic_ids,
        "item_count": row.item_count,
    }


def listing(
    db: Connection,
    uid: int,
    *,
    scope: str,
    goal_id: UUID | None,
    topic_id: str | None,
    q: str,
    kind: str | None,
    language: str | None,
    difficulty: int | None,
    max_cost,
    page: int,
) -> dict:
    admin = scope == "admin"
    where = (
        "r.owner_id IS NULL"
        if admin
        else """(
        r.owner_id=:uid OR (r.owner_id IS NULL AND r.status IN ('published','withdrawn')))"""
    )
    params: dict[str, Any] = {"uid": uid, "offset": (page - 1) * 25}
    for name, value in (("kind", kind), ("language", language), ("difficulty", difficulty)):
        if value is not None:
            where += f" AND r.{name}=:{name}"
            params[name] = value
    if q.strip():
        where += """ AND (strpos(lower(concat_ws(' ',r.title,r.author,r.source,r.audience)),lower(:q))>0
                  OR EXISTS (SELECT FROM resource_items i WHERE i.resource_code=r.code AND i.active
                                AND strpos(lower(i.title),lower(:q))>0))"""
        params["q"] = q.strip()
    if max_cost is not None:
        where += " AND r.cost<=:max_cost"
        params["max_cost"] = max_cost
    used = "(cardinality(used_goal_ids)>0 OR history)"
    visible = {
        "admin": "true",
        "public": "owner_id IS NULL AND status='published'",
        "private": "owner_id=:uid",
        "mine": f"(owner_id=:uid OR {used})",
        "all": f"(owner_id=:uid OR status='published' OR {used})",
    }[scope]
    if goal_id:
        visible += " AND (:goal=ANY(goal_ids) OR :goal=ANY(used_goal_ids))"
        params["goal"] = goal_id
    if topic_id:
        visible += " AND :topic=ANY(topic_ids)"
        params["topic"] = topic_id
    rows = db.execute(
        text(
            "SELECT * FROM ("
            + _LIST
            + " WHERE "
            + where
            + ") AS listed WHERE "
            + visible
            + """
        ORDER BY cardinality(used_goal_ids)>0 DESC,owner_id IS NULL,title,code LIMIT 26 OFFSET :offset
    """
        ),
        params,
    ).all()
    return {"items": [summary(row) for row in rows[:25]], "page": page, "more": len(rows) > 25}


def resource(
    db: Connection,
    uid: int,
    code: str,
    *,
    admin: bool = False,
    own: bool = False,
    lock: bool = False,
) -> dict:
    scope = (
        "r.owner_id IS NULL"
        if admin
        else "r.owner_id=:uid"
        if own
        else ("(r.owner_id=:uid OR (r.owner_id IS NULL AND r.status<>'preview'))")
    )
    params = {"uid": uid, "code": code}
    row = db.execute(
        text(_LIST + " WHERE r.code=:code AND " + scope + (" FOR UPDATE OF r" if lock else "")),
        params,
    ).one_or_none()
    if not row or (
        not admin and row.status == "withdrawn" and not row.history and not row.used_goal_ids
    ):
        raise missing()
    result = summary(row)
    result["etag"] = revision(result)
    if admin:
        result["url"] = available_link(row.url)
    result["items"] = []
    for item in db.execute(
        text("""
        SELECT i.*,coalesce(p.position,rec.position) AS saved_position,coalesce(p.version,0) AS bookmark_version,
            ARRAY(SELECT t.title FROM tasks t WHERE t.user_id=:uid AND t.item_code=i.code
                  AND EXISTS (SELECT FROM task_goals l JOIN goals g ON (g.user_id,g.id)=(l.user_id,l.goal_id)
                              WHERE l.user_id=:uid AND l.task_id=t.id AND NOT l.skipped AND g.state<>'trashed')
                  ORDER BY t.id) AS task_titles,
            coalesce((SELECT jsonb_agg(jsonb_build_object('topic_id',m.topic_code,'coverage',m.coverage,
                       'guidance',m.guidance) ORDER BY m.topic_code)
                      FROM item_topics m WHERE m.item_code=i.code),'[]'::jsonb) AS mappings
        FROM resource_items i
        LEFT JOIN library_positions p ON p.item_code=i.code AND p.user_id=:uid
        LEFT JOIN LATERAL (SELECT position FROM study_records h WHERE h.user_id=:uid AND h.item_code=i.code
                            AND h.position IS NOT NULL AND h.deleted_at IS NULL
                            ORDER BY h.occurred_at DESC,h.id DESC LIMIT 1) rec ON true
        WHERE i.resource_code=:code AND i.active ORDER BY i.position
    """),
        params,
    ):
        result["items"].append(
            {
                "id": item.code,
                "title": item.title,
                "location": item.location,
                "position": item.position,
                "url": available_link(item.url) if admin or row.status != "withdrawn" else None,
                "device": item.device,
                "minutes": item.minutes,
                "topics": item.mappings + item.unmapped,
                "unmapped": [t["topic_id"] for t in item.unmapped],
                "saved_position": item.saved_position,
                "task_titles": item.task_titles,
                "position_etag": f'"position-{item.code}-{row.version}-{item.bookmark_version}"',
            }
        )
    return result


def content(data: dict) -> dict:
    # Never copy the reader's bookmark, associations or progress into a shared snapshot.
    return {
        "kind": data["kind"],
        "title": data["title"],
        "metadata": data["metadata"],
        "url": data["url"],
        "items": [{key: item[key] for key in Item.model_fields} for item in data["items"]],
    }


def merged(current: dict, patch: Edit) -> Material:
    values = content(current)
    fields = patch.model_dump(exclude_unset=True, exclude={"verified", "goal_ids"})
    if "metadata" in fields:
        fields["metadata"] = {**values["metadata"], **fields["metadata"]}
    try:
        return Material.model_validate({**values, **fields})
    except ValidationError:
        raise Problem(422, "VALIDATION_FAILED", "请核对材料、章节、费用与币种。") from None


def replace_goals(db: Connection, uid: int, code: str, goal_ids: list[UUID]) -> None:
    if len(set(goal_ids)) != len(goal_ids):
        raise Problem(422, "VALIDATION_FAILED", "请勿重复关联同一目标。")
    rows = db.execute(
        text("""
        SELECT g.id,g.state,EXISTS(
            SELECT FROM goal_resources l WHERE l.user_id=g.user_id
                AND l.goal_id=g.id AND l.resource_code=:code
        ) AS linked FROM goals g WHERE g.user_id=:uid AND g.public_id=ANY(:goals)
        ORDER BY id FOR UPDATE
    """),
        {"uid": uid, "goals": goal_ids, "code": code},
    ).all()
    if len(rows) != len(goal_ids):
        raise missing()
    if any(row.state not in {"active", "pending"} and not row.linked for row in rows):
        raise Problem(409, "STATE_CONFLICT", "只能关联待确认或学习中的目标。")
    # Dormant or trashed goals are absent from the editor. Preserve their links for restore.
    rows = [row for row in rows if row.state in {"active", "pending"}]
    params = {"uid": uid, "code": code}
    db.execute(
        text("""
        DELETE FROM goal_resources l USING goals g
        WHERE l.user_id=:uid AND l.resource_code=:code AND (l.user_id,l.goal_id)=(g.user_id,g.id)
          AND g.state IN ('active','pending')
        """),
        params,
    )
    if rows:
        db.execute(
            text("""
            INSERT INTO goal_resources(user_id,resource_code,goal_id) VALUES (:uid,:code,:gid)
        """),
            [{**params, "gid": row.id} for row in rows],
        )


def archive(db: Connection, current: dict) -> None:
    snapshot = Material.model_validate(content(current)).model_dump(mode="json")
    db.execute(
        text("""
        INSERT INTO library_versions(resource_code,version,snapshot) VALUES (:id,:v,:payload)
    """),
        {"id": current["id"], "v": current["version"], "payload": Jsonb(snapshot)},
    )


def _chapter_data(item: Item) -> tuple:
    # Relation order is not a chapter edit. Bookmarks follow the chapter on reorder.
    topics = tuple(sorted((m.topic_id, m.coverage, m.guidance) for m in item.topics))
    return item.title, item.location, item.url, item.device, item.minutes, topics


def save_material(
    db: Connection,
    owner: int | None,
    material: Material,
    current: dict | None = None,
    *,
    verified: bool = False,
    known: dict[str, str] | None = None,
) -> str:
    """Keep chapter identities on reorder. Changed chapters never overwrite study references."""
    code = current["id"] if current else "lib." + uuid4().hex
    prior = (
        {i["id"]: _chapter_data(Item.model_validate(i)) for i in content(current)["items"]}
        if current
        else {}
    )
    explicit = {item.id for item in material.items if item.id}
    if explicit - prior.keys():
        raise missing()
    # A reimported directory can omit local chapter ids. Match unchanged content once,
    # without consuming a row that was explicitly referenced elsewhere in the batch.
    unassigned: dict[tuple, list[str]] = {}
    for key, data in prior.items():
        if key not in explicit:
            unassigned.setdefault(data, []).append(key)
    located = all(
        not item.topics or item.location or item.url or material.url for item in material.items
    )
    eligible = located and (owner is None or verified or not any(material.links()))
    fields = {
        **material.metadata.model_dump(),
        "code": code,
        "owner": owner,
        "kind": material.kind,
        "title": material.title,
        "url": material.url,
        "checked": date.today() if eligible else None,
        "status": "published" if eligible else "preview",
    }
    if current:
        archive(db, current)
        db.execute(
            text("""
            UPDATE resources SET title=:title,kind=:kind,url=:url,source=:source,author=:author,
            language=:language,cost=:cost,currency=:currency,audience=:audience,difficulty=:difficulty,
            minutes=:minutes,checked_on=:checked,status=:status,library_managed=true,version=version+1
            WHERE code=:code AND owner_id IS NOT DISTINCT FROM CAST(:owner AS bigint)
        """),
            fields,
        )
        db.execute(
            text("UPDATE resource_items SET active=false WHERE resource_code=:code AND active"),
            fields,
        )
    else:
        db.execute(
            text("""
            INSERT INTO resources(code,owner_id,library_managed,title,kind,url,source,author,language,
                cost,currency,audience,difficulty,minutes,checked_on,status)
            VALUES(:code,:owner,true,:title,:kind,:url,:source,:author,:language,:cost,:currency,
                   :audience,:difficulty,:minutes,:checked,:status)
        """),
            fields,
        )
    if known is None:
        known = active_topics(db, {m.topic_id for item in material.items for m in item.topics})
    for index, item in enumerate(material.items, 1):
        identity = _chapter_data(item)
        matches = unassigned.get(identity)
        old_id = item.id or (matches.pop(0) if matches else None)
        if old_id and prior[old_id] == identity:
            db.execute(
                text("""
                UPDATE resource_items SET active=true,position=:pos WHERE code=:id AND resource_code=:code
            """),
                {"id": old_id, "pos": index, "code": code},
            )
            continue
        key = "ch." + uuid4().hex
        unknown = [m.model_dump() for m in item.topics if m.topic_id not in known]
        if owner is None and unknown:
            raise conflict()
        db.execute(
            text("""
            INSERT INTO resource_items(code,resource_code,title,position,minutes,device,url,location,unmapped)
            VALUES (:key,:resource,:title,:position,:minutes,:device,:url,:location,:unknown)
        """),
            {
                **item.model_dump(),
                "key": key,
                "resource": code,
                "position": index,
                "unknown": Jsonb(unknown),
            },
        )
        mappings = [{"key": key, **m.model_dump()} for m in item.topics if m.topic_id in known]
        if mappings:
            db.execute(
                text("""
                INSERT INTO item_topics(item_code,topic_code,coverage,guidance)
                VALUES (:key,:topic_id,:coverage,:guidance)
            """),
                mappings,
            )
    return code
