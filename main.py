import json
from datetime import date, datetime, timedelta

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools
from icalendar import Calendar

from .core.config import ICS_URL, SHANGHAI_TZ
from .core.ics_parser import fetch_ics, ics_generator
from .core.render import bind_hint, query_hint, schedule_hint, title
from .core.room_parser import NNUClassroomTool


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
        self, url: str, sender_id: str
    ) -> str | None:
        raw_data = await fetch_ics(url)
        if not raw_data:
            return "无法获取课程表数据，更新失败。"

        try:
            ics_content = ics_generator(raw_data)
            with open(self.plugin_data_dir / f"{sender_id}.ics", "wb") as f:
                f.write(ics_content)
        except Exception:
            logger.exception("解析课表失败")
            return "日历文件解析失败。"
        return None

    def _schedule_result(self, event: AstrMessageEvent, days: int):
        if days == 0:
            label, other, other_label = "今", "/明日课表", "查明天的"
        else:
            label, other, other_label = "明", "/今日课表", "查今天的"

        sender_id = event.get_sender_id()
        platform_name = event.get_platform_name()

        if not (self.plugin_data_dir / f"{sender_id}.ics").is_file():
            return event.plain_result(
                bind_hint(platform_name)
            )
        schedule_date = datetime.now(SHANGHAI_TZ).date() + timedelta(days=days)

        try:
            message = self._get_schedule(sender_id, schedule_date)
        except Exception:
            logger.exception("读取课表时出错")
            return event.plain_result("读取课表出错，试试重新更新课表。")

        if not message:
            return event.plain_result(f"☕ 你{label}天没有课哦~")

        return event.plain_result(
            f"{title(platform_name, label)}"
            + "".join(f"- {item}" for item in message)
            + f"\n> 🕒 日期: {schedule_date} "
            + f"{schedule_hint(platform_name, other, other_label)}"
        )

    def _get_schedule(self, sender_id: str, target_date: date):

        with open(
            self.plugin_data_dir / f"{sender_id}.ics", "r", encoding="utf-8"
        ) as ics_file:
            sch_cal = Calendar.from_ical(ics_file.read())
            notifications = []
            for component in sch_cal.walk("VEVENT"):
                dtstart = component.decoded("DTSTART")
                coures_date = dtstart.date()
                # 依赖排序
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

    @filter.command("更新课表")
    async def command_update(self, event: AstrMessageEvent):
        """更新课表"""

        sender_id = event.get_sender_id()
        platform_name = event.get_platform_name()
        if sender_id not in self.urls:
            yield event.plain_result(
                bind_hint(platform_name)
            )
            return

        reference_address = self.urls[sender_id]

        error = await self._refresh_schedule(reference_address, sender_id)
        if error:
            yield event.plain_result(f"❌ {error}")
            return

        yield event.plain_result(
            f"✅ 更新课表成功。{query_hint(platform_name)}"
        )

    @filter.command("绑定课表")
    async def command_bind(self, event: AstrMessageEvent, reference_address: str = ""):
        """绑定课表"""

        url = reference_address.strip()
        if not url.startswith(ICS_URL):
            yield event.plain_result(f"请发送：绑定课表 <你的课表链接>")
            return

        sender_id = event.get_sender_id()
        platform_name = event.get_platform_name()
        error = await self._refresh_schedule(url, sender_id)
        if error:
            yield event.plain_result(f"❌ {error}")
            return

        self.urls[sender_id] = url
        self._save_plugin_data()

        yield event.plain_result(
            f"✅ 绑定课表成功。{query_hint(platform_name)}"
        )

    @filter.command("今日课表")
    async def command_today_schedule(self, event: AstrMessageEvent):
        """查看今日课表"""
        yield self._schedule_result(event, days=0)

    @filter.command("明日课表")
    async def command_tomorrow_schedule(self, event: AstrMessageEvent):
        """查看明日课表"""
        yield self._schedule_result(event, days=1)


    async def terminate(self):
        """插件被卸载/停用"""
        logger.info("NNU课表插件已卸载。")
