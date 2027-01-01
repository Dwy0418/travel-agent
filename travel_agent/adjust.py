"""单日改时。模型最多识别动作，所有时间、保护条件和改动量由本地计算。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
import re

from . import revisions as rev, validator as v, llm
from .revisions import Conflict


@dataclass(frozen=True)
class Request:
    index: int
    minutes: int
    kind: str = "delay"
    protect: int | None = None


def timed(day):
    return [(i, it) for i, it in enumerate(day["items"]) if not rev.accounting(it)]


def _check(req, day):
    stops = dict(timed(day))
    if (
        type(req.index) is not int
        or req.index not in stops
        or req.kind not in ("delay", "extend")
        or type(req.minutes) is not int
        or not 1 <= req.minutes <= 180
        or req.protect is not None
        and (
            type(req.protect) is not int
            or req.protect <= req.index
            or req.protect not in stops
        )
    ):
        raise Conflict("请选择当天的一站，写明要推迟或延长的分钟数（1 至 180 分钟）。")
    target = stops[req.index]
    if rev.fixed(target) or target.get("type") == "transport":
        raise Conflict(f"「{target['name']}」已固定。可以改另一站，或先解除时间锁。")
    return req


def interpret(day, text, *, online=False):
    """先处理常见短句。只有真实行程且规则不理解时才发送最少的单日上下文。"""
    s = re.sub(r"[\s，。！,！!、]", "", text.strip())
    if not s or len(s) > 150:
        raise Conflict(
            "请用一句话说清要修改哪一站，例如「第一站晚到45分钟，下午不动」。"
        )
    prefix = re.match(r"^第([0-9一二三四五六七八九十]+)天", s)
    if prefix:
        val = prefix[1]
        no = int(val) if val.isdecimal() else "一二三四五六七八九十".find(val) + 1
        if no != int(day["day"]):
            raise Conflict("文字中的日期和当前选择不同，请先切换到对应的那一天。")
        s = s[prefix.end() :]
    stops = timed(day)
    if not stops:
        raise Conflict("当天还没有可以调整的安排。")
    aliases = {"第一站": stops[0][0], "首站": stops[0][0], "上午": stops[0][0]}
    for i, it in stops:
        name = str(it.get("name") or "")
        if name:
            aliases[name] = i
        if (
            it.get("type") in ("food", "meal")
            and 600 <= (v.parse_hm(it.get("start")) or 0) <= 885
        ):
            aliases.update({"午饭": i, "午餐": i})
        if (v.parse_hm(it.get("start")) or 0) >= 840:
            aliases.setdefault("下午", i)
    names = "|".join(re.escape(x) for x in sorted(aliases, key=len, reverse=True))
    s = (
        s.replace("一个半小时", "90分钟")
        .replace("半个小时", "30分钟")
        .replace("半小时", "30分钟")
    )
    s = (
        s.replace("一个小时", "60分钟")
        .replace("一小时", "60分钟")
        .replace("两小时", "120分钟")
    )
    match = re.fullmatch(
        rf"({names})?(晚到|晚了|晚|推迟|晚出发|顺延|多留|多玩|多逛|延长|多休息|多坐|多吃|多)(\d{{1,3}})(分钟|分|小时)(?:再出发)?(?:({names})(?:的)?(?:预约|安排)?(?:不动|不变|照旧|时间不变))?",
        s,
    )
    if match:
        who, action, count, unit, anchor = match.groups()
        kind = "extend" if action.startswith(("多", "延")) else "delay"
        return _check(
            Request(
                aliases[who] if who else stops[0][0],
                int(count) * (60 if unit == "小时" else 1),
                kind,
                aliases.get(anchor),
            ),
            day,
        )
    if online:
        desc = [
            [i, str(it.get("name", ""))[:60], it.get("start"), it.get("end")]
            for i, it in stops
        ]
        prompt = """将一句话转成一个时间调整动作。只返回 JSON，不调整计划、不输出代码。
输入 stops 为 [编号,地点,开始,结束] 列表。kind 只能为 delay（晚到）或 extend（多停留）。
index 为目标编号。minutes 为实际增加的整数分钟。protect 为需要保持原时刻的下一项编号，无则 null。
一旦不明确、涉及其他日期、换地点、删地点、改预算、多项动作或不支持的限制，必须返回 {}。"""
        try:
            msg, _ = llm.chat(
                [
                    dict(role="system", content=prompt),
                    dict(
                        role="user",
                        content=json.dumps(
                            dict(stops=desc, request=text), ensure_ascii=False
                        ),
                    ),
                ],
                max_tokens=1600,
                json_mode=True,
            )
            data = json.loads(msg.get("content") or "{}")
            if isinstance(data, dict) and set(data) == {
                "index",
                "minutes",
                "kind",
                "protect",
            }:
                return _check(Request(**data), day)
        except (json.JSONDecodeError, TypeError):
            pass
        except llm.LLMError as exc:
            raise Conflict(str(exc)) from exc
    raise Conflict(
        "还没看懂要改哪一站。试试「第一站晚到45分钟，下午不动」或「午餐多留30分钟」。"
    )


def _gap(prev, it):
    if prev is None:
        return 0
    base = v.parse_hm(it["start"]) - v.parse_hm(prev["end"])
    try:
        known = math.ceil(float(it.get("route_minutes") or 0))
    except (ValueError, TypeError, OverflowError):
        raise Conflict("站间交通时间有误，请先核对。") from None
    return max(0, base, known, 30 if it.get("long_haul") else 0)


def _feasible(it, start, end, today):
    if start < 0 or end >= 1440 or start >= end:
        return False
    if it.get("type") not in ("attraction", "food", "meal"):
        return True
    desc = str(it.get("open_time") or "")
    windows = v.opening_windows(desc)
    if today and today.weekday() in v.closed_weekdays(desc):
        return False
    return not windows or any(a <= start and end <= b for a, b in windows)


def _solve(day, c, req, save_food):
    """每个可能结束时刻只保留最优解。先最小化总缩短量，再比较用餐或游览损失。"""
    stops = timed(day)
    today = v.day_date(day, c, int(day.get("day") or 1) - 1)
    states = {None: ((0, 0, 0, 0), [])}
    previous = None
    for i, it in stops:
        a, b = v.parse_hm(it.get("start")), v.parse_hm(it.get("end"))
        if a is None or b is None or a >= b:
            raise Conflict("有安排缺少有效的起止时间，请先检查原行程。")
        fixed = (
            i < req.index
            or rev.fixed(it)
            or it.get("type") == "transport"
            or req.protect is not None
            and i >= req.protect
        )
        gap = _gap(previous, it)
        duration = b - a
        extra = req.minutes if req.kind == "extend" and i == req.index else 0
        food = it.get("type") in ("meal", "food")
        minimum = 60 if it.get("type") == "attraction" else 45 if food else duration
        limit = 0 if fixed or extra else max(0, min(duration - minimum, duration // 2))
        next_states = {}
        for cursor, (score, path) in states.items():
            soon = cursor + gap if cursor is not None else a
            wanted = a + (req.minutes if req.kind == "delay" and i == req.index else 0)
            start = max(wanted, soon)
            if (fixed or i == req.index) and start != wanted:
                continue
            # 仅压缩抵消延误所需的时间，不能提前到达下一站。
            max_cut = min(limit, start - a)
            cuts = [*range(0, max_cut + 1, 5)]
            if max_cut % 5:
                cuts.append(max_cut)
            for cut in cuts:
                end = start + duration + extra - cut
                if not _feasible(it, start, end, today):
                    continue
                candidate = (
                    score[0] + cut,
                    score[1] + (cut if food == save_food else 0),
                    score[2] + int(start != a or end != b),
                    score[3] + start - a,
                )
                if end not in next_states or candidate < next_states[end][0]:
                    next_states[end] = (candidate, path + [(i, start, end, cut)])
        if not next_states:
            name = it.get("name") or "这一站"
            if fixed and states and None not in states:
                short = min(states) + gap - a
                if short > 0:
                    raise Conflict(
                        f"赶不上 {it['start']} 的「{name}」。即使缩短可调整的停留，也还差 {short} 分钟。请减少延误或更改预约，原计划已保留。"
                    )
            raise Conflict(
                f"「{name}」没有合适的时间段。请核对开放时间、交通或跨日安排，原计划已保留。"
            )
        states = next_states
        previous = it
    _, path = min(states.values(), key=lambda x: x[0])
    edited = deepcopy(day)
    changes = []
    for i, a, b, cut in path:
        it = edited["items"][i]
        before = it["start"] + "–" + it["end"]
        if (a, b) == (v.parse_hm(it["start"]), v.parse_hm(it["end"])):
            continue
        it.update(start=v.fmt_hm(a), end=v.fmt_hm(b))
        changes.append(
            dict(
                name=it["name"],
                before=before,
                after=it["start"] + "–" + it["end"],
                cut=cut,
            )
        )
    problems, unknown = rev.check_day(edited, c)
    if problems or not changes:
        raise Conflict(problems[0] if problems else "没有需要调整的时间。")
    return dict(
        day=edited,
        changes=changes,
        unknown=unknown,
        label="优先保留用餐时间" if save_food else "优先保留游览时间",
    )


def proposals(result, day_no, text):
    if result.get("release_checked"):
        raise Conflict("正式行程请使用「行中调整」，明确实际进度后预览；不能仅凭一句话自动缩短必去景点或移动住宿。")
    day = rev.day_of(result["itinerary"], day_no)
    req = interpret(day, text, online=not result.get("example"))
    choices = []
    for prefer in (True, False):
        option = _solve(day, result["constraints"], req, prefer)
        if not choices or choices[0]["changes"] != option["changes"]:
            choices.append(option)
    if len(choices) == 1:
        choices[0]["label"] = "建议调整"
    target = day["items"][req.index]["name"]
    reason = (
        f"「{target}」"
        + ("晚到" if req.kind == "delay" else "多停留")
        + f" {req.minutes} 分钟"
    )
    if req.protect is not None:
        keep = day["items"][req.protect]
        reason += f"，从 {keep['start']} 的「{keep['name']}」起不动"
    return dict(
        options=choices,
        source=deepcopy(day),
        reason=reason,
        number=day_no,
        trip=result.get("_local_id"),
        text=text,
    )


def apply(result, draft, index):
    if result.get("release_checked"):
        raise Conflict("正式行程请使用「行中调整」，旧的时间候选不能直接采用。")
    new = deepcopy(result)
    current = rev.day_of(new["itinerary"], draft["number"])
    if draft["trip"] != new.get("_local_id") or draft["source"] != current:
        raise Conflict("这份行程已经变化，请重新预览。")
    current.update(deepcopy(draft["options"][index]["day"]))
    return new
