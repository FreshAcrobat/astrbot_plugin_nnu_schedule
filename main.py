from datetime import date, datetime, timedelta
from pathlib import Path
import json
from urllib.parse import quote


from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools

from icalendar import Calendar

from .core.config import ICS_URL, SHANGHAI_TZ
from .core.ics_parser import fetch_ics, ics_generator
from .core.room_parser import NNUClassroomTool


def _cmd_enter(enter_text: str):
    return f'<qqbot-cmd-enter text="{enter_text}" />'


def _cmd_input(input_text: str, show_text: str):
    return f'<qqbot-cmd-input text="{quote(input_text, safe="")}" show="{quote(show_text, safe="")}" reference="false" />'


class NNUSchedulePlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.plugin_data_dir = StarTools.get_data_dir(self.name)
        self.data_file = self.plugin_data_dir / "plugin_data.json"
        self.context.add_llm_tools(NNUClassroomTool())

        self.urls = {}

        self._load_plugin_data()

    def _load_plugin_data(self):
        if self.data_file.exists():
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.urls = data.get("urls", {})
                logger.info(f"成功加载插件数据：{len(self.urls)} 个绑定链接。")
            except Exception as e:
                logger.error(f"加载插件数据失败: {e}")
        else:
            self._save_plugin_data()

    def _save_plugin_data(self):
        try:
            with open(self.data_file, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "urls": self.urls,
                    },
                    f,
                    ensure_ascii=False,
                    indent=4,
                )
        except Exception as e:
            logger.error(f"保存插件数据失败: {e}")

    async def _refresh_schedule(
        self, reference_address: str, sender_id: str
    ) -> str | None:
        raw_data = await fetch_ics(reference_address)
        if not raw_data:
            return "无法获取课程表数据，更新失败。"

        ics_content = ics_generator(raw_data)
        if not ics_content:
            return "日历文件解析失败。"
        try:
            with open(self.plugin_data_dir / f"{sender_id}.ics", "wb") as f:
                f.write(ics_content)
        except Exception:
            logger.exception("解析课表失败")
            return "日历文件解析失败，无法生成 ics 文件。"
        return None

    @filter.command("更新课表")
    async def command_update(self, event: AstrMessageEvent):
        """更新课表"""

        sender_id = event.get_sender_id()
        if sender_id not in self.urls:
            yield event.plain_result(
                f"❌ 你还没有绑定课表哦，请先使用 {_cmd_input('/绑定课表', ' 🔗 绑定课表')} 绑定吧。"
            )
            return

        reference_address = self.urls[sender_id]

        error = await self._refresh_schedule(reference_address, sender_id)
        if error:
            yield event.plain_result(f"❌ {error}")
            return

        yield event.plain_result(
            f"✅ 更新课表成功。\n开始查询: \n{_cmd_input('/今日课表', ' 📆 今日课表')} | {_cmd_input('/明日课表', ' 📆 明日课表')}"
        )

    @filter.command("绑定课表")
    async def command_bind(self, event: AstrMessageEvent, reference_address: str = ""):
        """绑定课表"""

        url = reference_address.strip()
        if not url.startswith(ICS_URL):
            yield event.plain_result(f"请发送：绑定课表 <你的课表链接>")
            return

        sender_id = event.get_sender_id()
        error = await self._refresh_schedule(reference_address, sender_id)
        if error:
            yield event.plain_result(f"❌ {error}")
            return

        self.urls[sender_id] = reference_address
        self._save_plugin_data()

        yield event.plain_result(
            f"✅ 绑定课表成功。\n开始查询: \n{_cmd_input('/今日课表', ' 📆 今日课表')} | {_cmd_input('/明日课表', ' 📆 明日课表')}"
        )

    @filter.command("今日课表")
    async def command_today_schedule(self, event: AstrMessageEvent):
        """查看今日课表"""
        yield self._schedule_result(event, days=0)

    @filter.command("明日课表")
    async def command_tomorrow_schedule(self, event: AstrMessageEvent):
        """查看明日课表"""
        yield self._schedule_result(event, days=1)

    def _schedule_result(self, event: AstrMessageEvent, days: int):
        if days == 0:
            label, other, other_label = "今", "/明日课表", "查明天的"
        else:
            label, other, other_label = "明", "/今日课表", "查今天的"

        sender_id = event.get_sender_id()

        if not Path(self.plugin_data_dir / f"{sender_id}.ics").is_file():
            return event.plain_result(
                f"❌ 你还没有绑定课表哦，请先使用 {_cmd_input('/绑定课表', ' 🔗 绑定课表')} 绑定吧。"
            )
        schedule_date = datetime.now(SHANGHAI_TZ).date() + timedelta(days=days)

        try:
            message = self.get_schedule(sender_id, schedule_date)
        except Exception:
            logger.exception("读取课表时出错")
            return event.plain_result("读取课表出错，试试重新更新课表。")

        if not message:
            return event.plain_result(f"☕ 你{label}天没有课哦~")

        return event.plain_result(
            f"# 📆 {label}日课程:\n"
            + "".join(f"- {item}" for item in message)
            + "\n"
            + f"> 🕒 日期: {schedule_date} \n"
            + f"{_cmd_input(other, other_label)}, 课表对不上? 试试看{_cmd_input('/更新课表', '更新课表')}"
        )

    def get_schedule(self, sender_id: str, target_date: date):

        with open(
            self.plugin_data_dir / f"{sender_id}.ics", "r", encoding="utf-8"
        ) as ics_file:
            sch_cal = Calendar.from_ical(ics_file.read())
            notifications = []
            for component in sch_cal.walk("VEVENT"):
                dtstart = component.decoded("DTSTART")
                coures_date = dtstart.date()
                if coures_date > target_date:
                    break
                if coures_date != target_date:
                    continue
                dtend = component.get("DTEND").dt
                summary = component.get("SUMMARY")
                location = component.get("LOCATION", "未知地点")
                tstart = f"{dtstart:%H:%M}"
                tend = f"{dtend:%H:%M}"

                notifications.append(
                    f"{summary}\n 📍 {location} | 🕒 {tstart}-{tend}\n"
                )
            return notifications

    async def terminate(self):
        """插件被卸载/停用"""
        logger.info("NNU课表插件已卸载。")
