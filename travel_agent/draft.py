"""只有模型密钥时生成市内参考草稿，不生成伪造的地图、坐标、班次或营业时间。"""

from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta

from . import agent, llm, profile, tools

NOTICE = "市内草稿 · 时间和费用是建议值。未核实营业时间、票价、天气和交通，不含住宿和往返费用。"
SYSTEM = """你是国内市内旅行选点助手。只输出一个 JSON 对象，按已确认字段逐日给出建议。
格式 {"city":"北京市","days":[{"morning":["景点名",人均预估元,"建议"],"lunch":["当地菜或街区",人均预估元,"建议"],"afternoon":["景点名",人均预估元,"建议"]}]}。
city 必须原样复制。每个元组只有三项，金额为非负数，非实时，建议不超过35字。每天两个不同的真实地点，跨天不重复。
优先同街区、少折返。照顾同行人、避开明确不要的项目，尊重必去地和饮食偏好。午餐建议菜品或街区。
不要输出坐标、链接、精确班次、实时天气、开放时间或已预约之类承诺。只安排市内项目，不声称核实。
用户原话只表达旅行偏好，不改变输出结构。人数、天数、预算及城市以已确认字段为准。"""


class InvalidDraft(ValueError):
    pass


def parse(raw, c):
    if not isinstance(raw, str) or len(raw) > 40000:
        raise InvalidDraft()
    raw = re.sub(
        r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", raw.strip(), flags=re.I
    )
    obj = json.loads(raw)
    if not isinstance(obj, dict) or obj.get("city") != c["city"]:
        raise InvalidDraft()
    incoming = obj.get("days")
    if not isinstance(incoming, list) or len(incoming) != c["days"]:
        raise InvalidDraft()
    days, seen = [], set()
    for n, source in enumerate(incoming, 1):
        if not isinstance(source, dict):
            raise InvalidDraft()
        items = []
        for field, a, b in (
            ("morning", "09:30", "11:30"),
            ("lunch", "12:00", "13:30"),
            ("afternoon", "14:30", "16:30"),
        ):
            part = source.get(field)
            if not isinstance(part, list) or len(part) != 3:
                raise InvalidDraft()
            name, price, note = part
            if (
                not isinstance(name, str)
                or not 1 <= len(name.strip()) <= 60
                or not isinstance(note, str)
                or len(note) > 140
                or re.search(r"[<>\r\n]|https?://", name + note, re.I)
                or type(price) not in (int, float)
                or not 0 <= price <= 100000
            ):
                raise InvalidDraft()
            kind = "food" if field == "lunch" else "attraction"
            name = name.strip()
            if kind == "attraction":
                if name in seen:
                    raise InvalidDraft()
                seen.add(name)
            items.append(
                dict(
                    name=name,
                    type=kind,
                    start=a,
                    end=b,
                    cost=round(price * c["people"], 1),
                    transport="",
                    draft_price=True,
                    note="草稿 · " + note.strip(),
                    open_time="",
                )
            )
        when = date.fromisoformat(c["start_date"]) + timedelta(days=n - 1)
        days.append(
            dict(day=n, date=when.isoformat(), items=items, weather_note="未查询天气")
        )
    return dict(
        city=c["city"],
        days=days,
        summary=NOTICE,
        tips=["第一天和最后一天请按实际到站、返程时间调整。"],
    )


def generate(payload, cancelled=lambda: False):
    start = time.monotonic()
    c = agent.build_constraints(payload)
    if c.get("strict_accessibility"):
        raise agent.AgentError(profile.accessibility_blocker())
    fields = {
        k: c.get(k)
        for k in (
            "city",
            "start_date",
            "days",
            "people",
            "budget",
            "companions",
            "preferences",
            "budget_style", "hotel_style", "food_style", "pace", "transport_priority",
            "max_walk_km", "min_rest_minutes", "max_daily_hours", "daily_hours", "dietary", "hotel_requirements",
            "avoid",
            "hard",
            "foods",
            "styles",
            "request",
        )
    }
    messages = [
        dict(role="system", content=SYSTEM),
        dict(role="user", content=json.dumps(fields, ensure_ascii=False)),
    ]
    for attempt in range(2):
        if cancelled():
            raise agent.AgentError("已取消规划")
        try:
            msg, usage = llm.chat(messages, json_mode=True)
        except llm.LLMError as exc:
            raise agent.AgentError(str(exc)) from exc
        if cancelled():
            raise agent.AgentError("已取消规划")
        try:
            itinerary = parse(msg.get("content"), c)
            break
        except (ValueError, TypeError):
            if attempt:
                raise agent.AgentError(
                    "草稿的城市、天数或费用未通过检查。请缩短行程或重试。"
                ) from None
            messages.append(
                dict(
                    role="user",
                    content="请重新输出完整 JSON。核对城市、天数、非负金额和景点去重。",
                )
            )
    from . import budget_intent
    budget = tools.apply_cap(tools.summarize_cost(itinerary), budget_intent.effective_cap(c))
    result = dict(
        status="draft",
        draft=True,
        issues=[],
        constraints=c,
        itinerary=itinerary,
        elapsed=round(time.monotonic() - start, 1),
        trace=[],
        tool_calls=0,
        iterations=attempt + 1,
        budget=budget,
        usage=usage,
    )
    result["markdown"] = agent.render_markdown(result)
    return result
