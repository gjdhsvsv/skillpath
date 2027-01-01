"""Explain already eligible chapters. Do not create a visit or change the route."""

from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from app.route_planner import RouteOptions, _Chapter, preference_notes

# These are find-in-page cues for the exact reviewed seed, never guessed anchors
# on a later edition or on a reader's personal URL.
_CUES = {
    "glob": "定位到 Path.glob，查看通配符示例。",
    "dict": "定位到 5.5 字典，查看键和值。",
    "io": "页内查找「pd.read_excel(」，跟着示例读回工作簿，核对表头和行数。",
    "read-excel": "页内查找 Examples，对照 sheet_name 选择工作表。",
    "rename": "页内查找 Rename columns，对照 columns 参数。",
    "subset": "页内查找 select specific columns，查看按列名取数。",
    "concat": "页内查找「pd.concat(」，对照纵向合并示例。",
    "statistics": "页内查找 Aggregating statistics，对照分组汇总。",
    "write-excel": "页内查找 Examples，查看 to_excel 的参数。",
    "load": "定位到 Loading from a file，查看如何打开已有的工作簿。",
}


def describe(item: _Chapter, options: RouteOptions) -> dict:
    if item.personal:
        use = "personal"
    elif item.kind in {"reference", "document"}:
        use = "lookup"
    elif item.kind in {"tutorial", "project", "course"} and item.coverage == "practice":
        use = "follow"
    else:
        use = "other"
    cue = None
    if not item.managed:
        cue = _CUES.get(item.item_id)
        if item.item_id == "io" and item.topic_id == "py.export":
            cue = "页内查找「to_excel(」，跟着示例写出工作簿，再读回核对。"
    host = urlsplit(item.url).hostname if item.url else None
    return {
        **item.material().model_dump(),
        "material_version": item.material_version,
        "minutes": item.minutes,
        "device": item.device,
        "cost": item.cost,
        "currency": item.currency,
        "use": use,
        "source": item.source or host or "个人资料，来源未注明",
        "host": host,
        "cue": cue or item.location or item.title,
        "guidance": item.guidance,
        "access": "外部原文" if item.url else "按标注查阅",
        "review": "本人自备，未经平台审核" if item.personal else "已审核发布",
        "checked_on": item.checked_on,
        "notes": preference_notes(item, options),
    }


def ordered_options(
    items: list[_Chapter], options: RouteOptions, current: str | None
) -> list[dict]:
    def order(item: _Chapter):
        return (
            item.personal,
            bool(options.preferred_language and item.language != options.preferred_language),
            bool(options.media_types and item.kind not in options.media_types),
            bool(options.session_min and item.minutes > options.session_min),
            item.item_id != current,
            item.minutes,
            item.item_id,
        )

    return [describe(item, options) for item in sorted(items, key=order)]


def changes(db: Connection, uid: int, gid: int, stage: int) -> list[dict]:
    # A past title does not imply current publication or authorize opening a link.
    rows = db.execute(
        text("""
        SELECT c.id, c.created_at, old.title AS previous, new.title AS replacement,
               c.reason, i.title AS start_title
          FROM library_changes c
          LEFT JOIN resources old ON old.code=c.old_resource
            AND (old.owner_id IS NULL OR old.owner_id=c.user_id)
          LEFT JOIN resources new ON new.code=c.new_resource
            AND (new.owner_id IS NULL OR new.owner_id=c.user_id)
          LEFT JOIN resource_items i ON i.code=c.start_item_code AND i.resource_code=new.code
         WHERE c.user_id=:uid AND c.goal_id=:gid AND c.ordinal=:stage
         ORDER BY c.created_at DESC,c.id DESC
        """),
        {"uid": uid, "gid": gid, "stage": stage},
    ).mappings()
    return [dict(row) for row in rows]
