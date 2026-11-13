from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
from urllib.parse import quote


from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools
from astrbot.core.utils.session_waiter import (
    SessionController,
    SessionFilter,
    session_waiter,
)
from icalendar import Calendar

from .core.config import ICS_URL
from .core.ics_parser import fetch_ics, ics_generator
from .core.room_parser import NNUClassroomTool

SHANGHAI_TZ = timezone(timedelta(hours=8))
enter_bind = quote("/绑定课表", safe="")
enter_today = quote("/今日课表", safe="")
enter_tomorrow = quote("/明日课表", safe="")
enter_update = quote("/更新课表", safe="")


class CustomFilter(SessionFilter):
    def filter(self, event: AstrMessageEvent) -> str:
        return event.get_sender_id()


class NNUSchedulePlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.plugin_data_dir = StarTools.get_data_dir(self.name)
        self.data_file = self.plugin_data_dir / "plugin_data.json"
        self.context = context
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

    @filter.command("更新课表")
    async def command_update(self, event: AstrMessageEvent):
        """更新课表"""
        try:
            sender_id = event.get_sender_id()
            if sender_id not in self.urls:
                yield event.plain_result(
                    f'❌ 你还没有绑定课表哦，请先使用 <qqbot-cmd-input text="{enter_bind}" show=" 🔗 绑定课表" /> 绑定吧。'
                )
                return

            reference_address = self.urls[sender_id]

            raw_data = await fetch_ics(reference_address)
            if not raw_data:
                yield event.plain_result("无法获取课程表数据，更新失败。")
                return

            ics_content = ics_generator(raw_data)
            if not ics_content:
                yield event.plain_result("日历文件解析失败，无法生成 ics 文件。")
                return

            with open(self.plugin_data_dir / f"{sender_id}.ics", "wb") as f:
                f.write(ics_content)
        except Exception as e:
            logger.error(f"更新课表失败: {e}")
            yield event.plain_result("更新课表失败。")
            return
        yield event.plain_result(
            f'✅ 更新课表成功。\n开始查询: \n<qqbot-cmd-input text="{enter_today}" show=" 📆 今日课表" /> | <qqbot-cmd-input text="{enter_tomorrow}" show=" 📆 明日课表" />'
        )

    @filter.command("绑定课表")
    async def command_bind(self, event: AstrMessageEvent):
        """绑定课表"""
        try:
            sender_id = event.get_sender_id()
            yield event.plain_result(
                "请在60秒内，在本会话内直接发送你的课表外部引用链接(如果是群聊的话，需要@凛哦)。"
            )

            session_filter = CustomFilter()

            @session_waiter(timeout=60, record_history_chains=False)
            async def bind_waiter(
                controller: SessionController, event: AstrMessageEvent
            ):
                reference_address = event.message_str
                # 过滤 Napcat 神秘上报事件
                if reference_address == "":
                    return

                if ICS_URL not in reference_address:
                    await event.send(
                        event.plain_result("❌ 未输入正确的链接，已取消绑定。")
                    )
                    controller.stop()
                    return

                raw_data = await fetch_ics(reference_address)
                if not raw_data:
                    await event.send(event.plain_result("无法获取课程表数据。"))
                    controller.stop()
                    return

                try:
                    ics_content = ics_generator(raw_data)
                    if not ics_content:
                        await event.send(
                            event.plain_result("日历文件解析失败，无法生成 ics 文件。")
                        )
                        controller.stop()
                        return

                    with open(self.plugin_data_dir / f"{sender_id}.ics", "wb") as f:
                        f.write(ics_content)

                except Exception as e:
                    logger.error(f"处理引用链接失败: {e}")
                    await event.send(event.plain_result("处理引用链接失败。"))
                    controller.stop()
                    return

                self.urls[sender_id] = reference_address
                self._save_plugin_data()

                await event.send(
                    event.plain_result(
                        f'✅ 绑定课表成功。\n开始查询: \n<qqbot-cmd-input text="{enter_today}" show=" 📆 今日课表" /> | <qqbot-cmd-input text="{enter_tomorrow}" show=" 📆 明日课表" />'
                    )
                )
                controller.stop()

            try:
                await bind_waiter(event, session_filter=session_filter)
            except TimeoutError:
                yield event.plain_result("已超时，取消绑定。")
            except Exception as e:
                logger.error(f"绑定课表时出错：{e}")
                yield event.plain_result("发生错误，请联系管理员。")
            finally:
                event.stop_event()
        except Exception as e:
            logger.error(f"处理绑定课表出错: {e}")

    @filter.command("今日课表")
    async def command_today_schedule(self, event: AstrMessageEvent):
        """查看今日课表"""
        try:
            sender_id = event.get_sender_id()
            now = datetime.now(SHANGHAI_TZ)
            schedule_date = now.date()
            if not Path(self.plugin_data_dir / f"{sender_id}.ics").is_file():
                yield event.plain_result(
                    f'❌ 你还没有绑定课表哦，请先使用 <qqbot-cmd-input text="{enter_bind}" show=" 🔗 绑定课表" /> 绑定吧。'
                )
                return

            try:
                message = await self.get_schedule(event, schedule_date)
                if not message:
                    yield event.plain_result("☕ 你今天没有课哦~")
                    return
                yield event.plain_result(
                    "# 📆 今日课程:\n"
                    + "".join(f"- {item}" for item in message)
                    + f'> 🕒 日期: {schedule_date} \n<qqbot-cmd-input text="{enter_tomorrow}" show="查明天的" />, 课表对不上? 试试看<qqbot-cmd-input text="{enter_update}" show="更新课表" />'
                )
            except Exception as e:
                logger.exception(f"查看今日课表信息出错: {e}")
                yield event.plain_result("查看今日课表信息出错。")

        except Exception as e:
            logger.error(f"{e}")

    @filter.command("明日课表")
    async def command_tomorrow_schedule(self, event: AstrMessageEvent):
        """查看明日课表"""
        try:
            sender_id = event.get_sender_id()
            now = datetime.now(SHANGHAI_TZ) + timedelta(days=1)
            schedule_date = now.date()
            if not Path(self.plugin_data_dir / f"{sender_id}.ics").is_file():
                yield event.plain_result(
                    f'❌ 你还没有绑定课表哦，请先使用 <qqbot-cmd-input text="{enter_bind}" show=" 🔗 绑定课表" /> 绑定吧。'
                )
                return

            try:
                message = await self.get_schedule(event, schedule_date)
                if not message:
                    yield event.plain_result("☕ 你明天没有课哦~")
                    return

                result = event.plain_result(
                    "# 📆 明日课程:\n"
                    + "".join(f"- {item}" for item in message)
                    + f'> 🕒 日期: {schedule_date} \n<qqbot-cmd-input text="{enter_today}" show="查今天的" />, 课表对不上? 试试看<qqbot-cmd-input text="{enter_update}" show="更新课表" />'
                )
                yield result
            except Exception as e:
                logger.exception(f"查看明日课表信息出错: {e}")
                yield event.plain_result("查看明日课表信息出错。")

        except Exception as e:
            logger.error(f"{e}")

    async def get_schedule(self, event: AstrMessageEvent, target_date: date):
        sender_id = event.get_sender_id()
        with open(
            self.plugin_data_dir / f"{sender_id}.ics", "r", encoding="utf-8"
        ) as ics_file:
            sch_cal = Calendar.from_ical(ics_file.read())
            notifications = []
            for component in sch_cal.walk():
                if component.name == "VEVENT":
                    dtstart = component.get("DTSTART").dt
                    coures_date = dtstart.date()
                    if coures_date > target_date:
                        break
                    if not coures_date == target_date:
                        continue
                    dtend = component.get("DTEND").dt
                    summary = component.get("SUMMARY")
                    location = component.get("LOCATION")
                    tstart = format(dtstart, "%H:%M")
                    tend = format(dtend, "%H:%M")

                    notifications.append(
                        f"{summary}\n 📍 {location} | 🕒 {tstart}-{tend}\n"
                    )
            return notifications

    async def terminate(self):
        """插件被卸载/停用"""
        logger.info("NNU课表插件已卸载。")
