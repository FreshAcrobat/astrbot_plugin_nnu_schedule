from datetime import datetime

import httpx
from astrbot.api import logger
from icalendar import Calendar, Event

from .config import SHANGHAI_TZ

async def fetch_ics(calender_url: str):

    try:
        # 获取课表数据并修补格式
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(calender_url)
            resp.raise_for_status()
        return resp.text.replace("DTSTART:\r", "DTSTART:19700101T000000\r")
    except Exception as e:
        logger.error(f"获取 ics 文件出错: {e}")
    return None


def ics_generator(ics: str) -> bytes:
    """简化课表信息"""
    cal = Calendar.from_ical(ics)
    dtstamp = datetime.now(SHANGHAI_TZ)

    simplifed = Calendar()
    simplifed.add("prodid", "-//NNU Schedule Converter//")
    simplifed.add("version", "2.0")
    simplifed.add("x-nnu-dtstamp", dtstamp)

    events = []
    for component in cal.walk("VEVENT"):

        dtstart = component.decoded("DTSTART").replace(tzinfo=SHANGHAI_TZ)
        dtend = component.decoded("DTEND").replace(tzinfo=SHANGHAI_TZ)
        if dtend < dtstamp:
            continue

        course_event = Event()
        course_event.add("uid",  component.get("UID"))
        course_event.add("dtstart", dtstart)
        course_event.add("dtend", dtend)
        course_event.add("summary", component.get("SUMMARY"))
        course_event.add("location", component.get("LOCATION"))
        events.append(course_event)

    for i in sorted(events, key=lambda e: e.decoded("DTSTART")):
        simplifed.add_component(i)

    return simplifed.to_ical()
