import httpx
from astrbot.api import logger
from astrbot.core.agent.run_context import ContextWrapper
from astrbot.core.agent.tool import FunctionTool, ToolExecResult
from astrbot.core.astr_agent_context import AstrAgentContext
from pydantic import Field
from pydantic.dataclasses import dataclass

from .config import BUILDING_API, BUILDINGS, CLASSROOM_API, SCHOOL_UID


async def fetch_building(target_building_uid: str, target_api: str) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                target_api,
                params={"schoolUid": SCHOOL_UID, "buildingUid": target_building_uid},
            )
            resp.raise_for_status()
        return resp.json()
    except Exception:
        logger.exception("获取教学楼信息出错")
    return None


@dataclass
class NNUBuildingTool(FunctionTool[AstrAgentContext]):
    name: str = "get_nnu_building_status"  # 工具名称
    description: str = "根据教学楼名称，返回整栋楼教室全天的空闲/占用情况，也可以用来查看教室的课表"  # 工具描述
    parameters: dict = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "building_name": {
                    "type": "string",
                    "enum": list(BUILDINGS),
                    "description": "教学楼的名称",
                },
            },
            "required": ["building_name"],
        }
    )

    async def call(
        self, context: ContextWrapper[AstrAgentContext], **kwargs
    ) -> ToolExecResult:
        building_name = kwargs.get("building_name", "")
        building_url = BUILDINGS.get(building_name, "")
        if not building_url:
            return "输入的教学楼名称有误"

        classinfo = await fetch_building(building_url, BUILDING_API)
        if not classinfo or classinfo.get("msg") != "Success":
            return "获取教学楼信息出错了"

        lines = [f"教学楼: {building_name}"]
        course_time = (
            "课程节数时间说明: \n"
            "1节: 8:00-8:40 \n"
            "2节: 8:45-9:25 \n"
            "3节: 9:40-10:20 \n"
            "4节: 10:35-11:15 \n"
            "5节: 11:20-12:00 \n"
            "6节: 13:30-14:10 \n"
            "7节: 14:15-14:55 \n"
            "8节: 15:10-15:50 \n"
            "9节: 15:55-16:35 \n"
            "10节: 18:30-19:10 \n"
            "11节: 19:20-20:00 \n"
            "12节: 20:10-20:50 \n"
        )
        lines.append(course_time)

        for room in classinfo.get("data", []):
            occupied_lessons = []
            seen = set()

            for lesson in room.get("lessonList", []):
                if lesson.get("status") == 0:
                    continue

                key = (
                    lesson.get("activityName"),
                    lesson.get("lessonName"),
                    lesson.get("startTime"),
                    lesson.get("endTime"),
                )

                if key in seen:
                    continue
                seen.add(key)

                occupied_lessons.append(
                    {
                        "activityName": lesson.get("activityName"),
                        "lessonName": lesson.get("lessonName"),
                        "startTime": lesson.get("startTime"),
                        "endTime": lesson.get("endTime"),
                    }
                )

            room_name = room.get("roomName")
            lines.append(f"教室 {room_name}: ")

            if not occupied_lessons:
                lines.append("  - 无占用")
            else:
                for lesson in occupied_lessons:
                    activity = lesson["activityName"] or "未知活动"
                    lessonName = lesson["lessonName"] or "未知"
                    start = lesson["startTime"] or "?"
                    end = lesson["endTime"] or "?"
                    lines.append(f"  - {activity} {lessonName} {start}-{end}")
            lines.append("")

        return "\n".join(lines)


@dataclass
class NNUClassroomTool(FunctionTool[AstrAgentContext]):
    name: str = "get_nnu_classroom_status"  # 工具名称
    description: str = "根据教学楼和教室的名称，返回指定教室实时的空闲/占用情况、教室内人数、座位占用率信息"  # 工具描述
    parameters: dict = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "building_name": {
                    "type": "string",
                    "enum": list(BUILDINGS),
                    "description": "教学楼的名称",
                },
                "classroom_name": {
                    "type": "string",
                    "description": "教室的名称（如301、512等）",
                },
            },
            "required": ["building_name", "classroom_name"],
        }
    )

    async def call(
        self, context: ContextWrapper[AstrAgentContext], **kwargs
    ) -> ToolExecResult:
        building_name = kwargs.get("building_name", "")
        building_url = BUILDINGS.get(building_name, "")
        if not building_url:
            return "输入的教学楼名称有误"

        classroom_name = kwargs.get("classroom_name", "")
        if not classroom_name:
            return "输入教室的名称不能为空"
        classinfo = await fetch_building(building_url, CLASSROOM_API)
        if not classinfo or classinfo.get("msg") != "Success":
            return "获取教室信息出错了"

        for floorlist in classinfo.get("data", []):
            for room in floorlist.get("roomList", []):
                if room.get("roomName") == classroom_name:
                    classroom_info = f"教室：{classroom_name}\n"
                    activityname = room.get("activityName")
                    if activityname == "":
                        activityname = "无占用"
                        classroom_info += f"当前: {activityname}\n"
                    else:
                        startTime = room.get("startTime")
                        endTime = room.get("endTime")
                        classroom_info += (
                            f"开始时间: {startTime}, 结束时间: {endTime}\n"
                        )
                    classroom_info += f"当前人数: {room.get('currNum')}, 总座位数: {room.get('totalSeats')}"

                    return classroom_info

        return f"未找到教室: {classroom_name}，可能是教室名不存在或未接入教务系统"
