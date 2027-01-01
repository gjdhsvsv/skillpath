"""Additional exercises use the shared review inbox and published chapter index."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.auth import Admin, Current
from app.goals import owned_goal
from app.http import Database, Problem, Result
from app.library_models import Material
from app.route_planner import RouteOptions, preset_templates, reviewed_chapters
from app.s1 import require_write

router = APIRouter()

# Authoring input only. A learner's question, answer and location always come from
# the actual published revision, never from this candidate or the pending inbox.
FILES = "SkillPath · 文件整理 · 第二组副本"
CATALOG = {"file-organize": FILES}
PRACTICE = Material.model_validate(
    {
        "title": "在副本上预演改名 · 第二组",
        "kind": "project",
        "metadata": {
            "source": FILES,
            "language": "zh-CN",
            "difficulty": 1,
            "cost": 0,
            "minutes": 15,
            "author": "SkillPath",
            "audience": "第一次整理工作簿的人",
        },
        "items": [
            {
                "title": title,
                "minutes": 5,
                "location": f"第二组副本 · {index} / {name}",
                "topics": [{"topic_id": topic, "coverage": "practice", "guidance": solution}],
            }
            for index, (topic, name, title, solution) in enumerate(
                [
                    (
                        "py.pathparts",
                        "识别文件名",
                        "副本/01_北区.xlsx 去掉开头的编号和下划线，哪个部分要留下？",
                        "只改文件名，保留目录和扩展名。预计路径为 副本/北区.xlsx。先打印新旧路径，不执行移动。",
                    ),
                    (
                        "py.conflicts",
                        "找出重名",
                        "同一目录下有 01_北区.xlsx、02_北区.xlsx、03_南区.xlsx、南区.xlsx、04_西区.xlsx。去掉编号后，哪一份能安全改名？",
                        "两个北区都指向北区.xlsx，南区.xlsx 已存在。原本没有编号的文件保持不变。只有 04_西区.xlsx 能改为西区.xlsx。",
                    ),
                    (
                        "py.move",
                        "复查改名清单",
                        "只把 04_西区.xlsx 改成西区.xlsx 后再跑一次，应该改动几份？",
                        "零份。西区已没有编号，北区重名和南区目标已存在的问题都还在。重新检查目录，保留冲突项，避免覆盖。",
                    ),
                ],
                1,
            )
        ],
    }
)


@router.get("/admin/case-practices")
def candidate(request: Request, current: Admin) -> Result[list[Material]]:
    return Result(data=[PRACTICE], trace_id=request.state.trace_id)


@router.get("/case-practices/{template_id}")
def cards(
    template_id: str,
    request: Request,
    db: Database,
    current: Current,
    goal_id: UUID | None = None,
    language: Literal["any", "zh-CN", "en"] = "any",
    free_only: bool = True,
    exclude_project: bool = False,
) -> Result[dict]:
    uid = current.user_id
    require_write(db, uid, "s6_extension")
    require_write(db, uid, "s4_learning")
    source = CATALOG.get(template_id)
    template = preset_templates(db, template_id).get(template_id)
    if not source or not template:
        raise Problem(404, "NOT_FOUND", "找不到这个案例。")
    options = RouteOptions(
        language=language,
        free_only=free_only,
        excluded_media_types=["project"] if exclude_project else [],
    )
    locations = {
        topic: (i, stage.title)
        for i, stage in enumerate(template.stages, 1)
        for topic in stage.topics
    }
    unavailable = []
    if goal_id:
        gid, goal = owned_goal(db, uid, goal_id)
        if goal.template_id != template_id:
            raise Problem(404, "NOT_FOUND", "无法定位原路线。")
        options = goal.options
        if goal.has_route:
            locations = {}
            for row in db.execute(
                text("""
                SELECT n.topic_code,s.ordinal,s.title,
                  (r.source=:source AND r.owner_id IS NULL AND r.library_managed AND
                   (r.status<>'published' OR NOT i.active OR r.version<>n.material_version)) AS obsolete
                FROM route_nodes n JOIN stages s ON (s.user_id,s.goal_id,s.id)=(n.user_id,n.goal_id,n.stage_id)
                LEFT JOIN resource_items i ON i.code=n.item_code
                LEFT JOIN resources r ON r.code=i.resource_code
                WHERE n.user_id=:uid AND n.goal_id=:gid AND NOT n.removed AND NOT n.skipped
            """),
                {"uid": uid, "gid": gid, "source": source},
            ):
                locations[row.topic_code] = (row.ordinal, row.title)
                if row.obsolete:
                    unavailable.append(row.topic_code)
    items = []
    for item in reviewed_chapters(db, uid, topic_ids=list(locations)).values():
        if (
            item.personal
            or not item.managed
            or item.source != source
            or item.kind != "project"
            or not item.fits(options)
            or item.topic_id in options.known_topic_ids
        ):
            continue
        stage, name = locations[item.topic_id]
        items.append(
            {
                "topic_id": item.topic_id,
                "stage": stage,
                "stage_title": name,
                "title": item.title,
                "location": item.location,
                "guidance": item.guidance,
                "resource_id": item.resource_id,
                "item_id": item.item_id,
                "minutes": item.minutes,
                "resource_title": item.resource_title,
                "version": item.material_version,
            }
        )
    items.sort(key=lambda i: (i["stage"], i["item_id"]))
    return Result(
        data={"items": items, "unavailable": unavailable}, trace_id=request.state.trace_id
    )
