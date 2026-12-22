"""核心 Agent 循环：理解需求 -> 多轮调工具 -> 生成行程 -> 代码校验 -> 自动重排 -> 交付。"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import re
import threading
import time
from datetime import date, timedelta
from typing import Any, Callable

from . import config, llm, long_haul, natural, schemas, tools, validator, zh_labels

#: 技术明细（原始参数、坐标、耗时）只进后台日志文件，不上屏。
_detail_logger = logging.getLogger("travel_agent.detail")


SYSTEM_PROMPT = """你是专业的国内旅行规划师，严格遵守以下规则：
1. 所有事实数据（景点、天气、路程、价格）必须调用工具获取，禁止编造任何信息。
2. 严格按照用户的约束规划：天数、预算、同行人、特殊需求（如避雨、少走路、老人同行等）。
3. 规划时按天拆分，每天不超过3个主要景点，景点间路程+游览时间总和不超过当日可用时长（默认8小时，早9到晚6）。
4. 优先把户外景点排到晴天，室内景点可以排雨天。
5. 当工具返回信息不足时，继续调用工具查询，不要猜测。
6. 当收到校验不通过的反馈时，根据问题重新调整行程，不要重复犯相同错误。
7. 最终输出结构化的行程单，包含每日时间安排、景点、交通方式、耗时、花费、注意事项。
8. 禁止自己计算距离、耗时、预算，一律以工具返回为准。
9. 高德接口坐标必须是 GCJ-02，且经纬度顺序为【经度在前、纬度在后】。
10. 【大致想法】是用户自然语言诉求，必须从中提取同行人（带老人 / 带小孩）与偏好（室内、少走路、美食）并落实到行程：
    识别到老人、小孩或「不想太累 / 轻松」时，每天最多 2 个景点、单日游览合计不超过 4 小时，
    并在 12:00-14:00 安排至少 45 分钟休息（type 填 rest）；偏好室内时优先博物馆 / 美术馆 / 展馆。
    只把原话抄进行程、不改变节奏和点位，视为没有执行约束。
11. 硬需求与避雷必须落到点位选择上，不能只在摘要里提一句：
    「不想爬山 / 不登山」时不得安排山、岭、峰、长城、索道类景点；
    带宠物时不得安排博物馆 / 展馆 / 商场等室内场馆（一律按不允许宠物入内处理），只排户外点位；
    孕妇 / 坐轮椅时避开登山、长城、陡坡与长台阶路线；
    写了「想吃 X」至少安排一顿 X 类餐厅（type 填 food / meal，名称或备注写明菜名）；
    写了「想看园林 / 古镇 / 海边」等风格时，优先能直接对上这类景观的景点。
12. 只给每个条目写单次花费 cost；禁止在 summary / tips / note 里写任何合计、总价、分类小计或人均花费
    （例如「交通108+餐饮70+住宿20」「总预算约198元」）。合计由程序逐项累加，你不要做任何加减。
13. 凡是打车 / 网约车 / 自驾 / 包车 / 地铁 / 公交等付费方式产生的车费，必须单列一条 type=transport
    的条目并写 cost（取 plan_route 返回的 cost_yuan）；景点条目的 transport 字段只表示「怎么到达」，
    不能代替交通条目。只有全程步行或免费接驳时，才允许没有 transport 条目。
14. 付费项目必须写真实单价，禁止用 0 敷衍：打车 / 网约车按里程估 10-30 元/段，正餐按 20-80 元/人，
    门票按实际票价填写。只有确实免费的项目（公园、步道、免费展馆、酒店含早）才填 0；
    安排了打车、正餐、收费景点却写 0 / 免费，会被校验打回重写。
15. 首日与末日必须给大交通留时间：首日只排到达后的半天（最多 2 个景点、游览不超过 3 小时），
    末日只排返程前的半天（最多 2 个景点），返程后不再排景点；中间日正常安排。
    跨城去程/回程条目由代码统一生成并标注「估算」，你不要自行添加跨城大交通，也不要编造机票/高铁票价。
16. 出发城市与目的地城市相同（「北京市」与「北京」算同一座城）时，禁止生成任何「去程 / 返程 / 大交通 / 高铁 / 动车 / 机票」
    条目，只排市内地铁 / 公交 / 打车；跨城时 name 必须写成「去程：出发城市→目的地城市」，不得出现「北京市→北京市」这种同城箭头。
17. 不要在 summary / tips 里写「大交通约 X 元」「高铁二等座约 X」这类汇总说明：合计与票价依据由程序渲染，你只负责逐条 items。
18. 工具一轮发完：同一轮可以同时调用多个工具（程序会并行执行），同一天的几段 route、餐厅、酒店一次发出，
    不要一个点一个点分多轮查；上文已给天气与景点候选的，除非确实缺数据，不要再重复搜索。
    目标是「最多 3 轮工具调用 + 1 轮定稿」，用户不接受把时间耗在反复取数上。"""

OUTPUT_SPEC = """最终回复只允许包含一个 ```json 代码块，结构如下（字段名不得改动、禁止多余文字）：
{
  "city": "梅州市",
  "summary": "一句话说明行程思路",
  "days": [
    {
      "day": 1,
      "date": "2026-11-02",
      "weather_note": "当天天气与安排理由",
      "items": [
        {
          "start": "09:00",
          "end": "11:00",
          "type": "attraction",
          "name": "雁南飞茶田",
          "lng": 116.407,
          "lat": 24.276,
          "cost": 60,
          "indoor": false,
          "open_time": "08:00-18:00",
          "transport": "driving",
          "walk_km": 1.5,
          "note": "备注"
        }
      ]
    }
  ],
  "tips": ["注意事项1"]
}
字段硬性要求：
- type 只能是 attraction / food / hotel / transport / rest；只有 attraction 参与可行性校验。
- lng / lat 必须是 geocode 或 search_poi 返回的真实坐标（GCJ-02），经度在前；禁止编造。
- cost 取 POI 的 cost 字段（未知填 0），open_time 取 POI 的 open_time（未返回填空字符串）。
- indoor：博物馆/展馆/纪念馆等室内为 true，公园/山地/街区/茶田等户外为 false。
- 每天时间在 09:00-18:00 之间，最多 3 个 attraction（结构化约束给出更低上限时以约束为准），相邻景点之间必须留出交通时间（按 plan_route 结果留足，宁可多留 10-15 分钟）。
- 单日时间预算（先算再排，别排完才发现超时）：游览合计 ≤ 5 小时（带老人/小孩 ≤ 4 小时）；
  排 3 个景点就每个排 1.5 小时（合计 4.5 小时），单个景点不要超过 2 小时；
  午休 1 小时 + 市内交通约 1.5 小时也占这 8 小时，排不下就果断少排一个景点——
  不要靠把单个景点压到 1 小时以下来硬凑，那样校验仍会判超时。
- transport 填到达该景点所用的 driving / walking / transit。
- walk_km 是**该景点园区内部的步行距离**（通常 0.5-2 公里/景点），不是景点之间的路程；带老人/小孩时单日合计不要超过 5 公里。
- note 不超过 20 字（只在必须要说明时才写，能不写就留空）、weather_note 不超过 15 字、tips 最多 3 条（控制输出长度，出稿更快、也不会被截断）。
- date 必须是 YYYY-MM-DD。"""


class AgentError(RuntimeError):
    """面向用户的、可直接展示的错误。"""


class AgentCancelled(AgentError):
    """用户在规划途中取消：run() 在轮次安全点提前返回，结果直接丢弃。"""


HARD_HINTS = {
    "宠物友好": "只能排公园 / 广场 / 街区等户外点位，博物馆 / 故宫 / 展馆 / 商场一律不能排",
    "无障碍": "避开登山、长城、陡坡与长台阶，选平缓且有无障碍通道的点位",
    "孕妇友好": "避开登山、长城、陡坡与长台阶，控制步行距离",
}


def _hard_line(hard: list[str]) -> str:
    parts = [f"{tag}（{HARD_HINTS[tag]}）" if tag in HARD_HINTS else tag for tag in hard]
    return f"- 硬需求：{'、'.join(parts)}（必须满足，选点前先排除不满足的场所）\n"


# 可执行性补丁：这些点位通常需要提前在官方渠道实名预约 / 限流入馆，定稿时统一提醒一次
RESERVATION_KEYWORDS = (
    "故宫", "博物院", "国家博物馆", "国博", "兵马俑", "莫高窟", "布达拉宫",
       "环球影城", "迪士尼", "黄鹤楼", "大雁塔", "华清池", "恭王府",
)


def _reservation_tips(itinerary: dict[str, Any]) -> list[str]:
    """扫描全部景点名，对通常需要预约 / 限流的点位生成提醒；没命中返回空列表。"""
    names: list[str] = []
    for day in itinerary.get("days") or []:
        for item in day.get("items") or []:
            if str(item.get("type") or "") != "attraction":
                continue
            name = str(item.get("name") or "").strip()
            if name and any(word in name for word in RESERVATION_KEYWORDS):
                names.append(name)
    tips: list[str] = []
    if names:
        shown = "、".join(list(dict.fromkeys(names))[: 5])
        tips.append(
            f"{shown} 等热门点位通常需要提前在官方公众号 / 小程序实名预约或购票，"
            "部分周一闭馆，请尽早预约并按预约时段入园。"
        )
    return tips


def _merge_tags(existing: Any, extra: list[str]) -> list[str]:
    """把自然语言抽到的标签并进调用方给的列表，去重且保持顺序。"""
    if isinstance(existing, str):
        existing = [part for part in re.split(r"[、,，]", existing)]
    out = [str(item).strip() for item in (existing or []) if str(item).strip()]
    for tag in extra:
        if tag not in out:
            out.append(tag)
    return out


_MONEY_IN_TIP = re.compile(r"[¥￥]|\d[\d,]*\s*(?:元|块)|预算|花费|合计|总价|总计|人均")


def _item_cost(item: dict[str, Any]) -> float:
    try:
        return float(item.get("cost") or 0)
    except (TypeError, ValueError):
        return 0.0


def _sanitize_tips(tips: list[Any]) -> list[str]:
    """删掉小贴士里模型自己算的金额，只留文字建议。

    按句/分句拆开，含金额、预算、合计、人均的分句整段丢弃；全被丢光的整条不再展示。
    UI 与 PDF 都读这一份 tips，所以不会出现页面写 198、PDF 写别的。
    """
    cleaned: list[str] = []
    for tip in tips:
        pieces = re.split(r"[。；;！!\n，,]", str(tip or ""))
        kept = [part.strip() for part in pieces if part.strip() and not _MONEY_IN_TIP.search(part)]
        if kept:
            cleaned.append("。".join(kept) + "。")
    return cleaned


def _ensure_transport_items(itinerary: dict[str, Any], by_day: dict[int, float]) -> int:
    """把按天估算的点间车费落回明细条目，返回写入的天数。

    优先写进当天已有的、cost 为 0 的 transport 条目；没有就新增一条交通条目。
    只有调用方确认「全行程没有任何收费交通条目」时才会传入 by_day，
    因此不会把模型已经单列的车费重复累加。
    """
    added = 0
    days = itinerary.get("days") or []
    for day_index, amount in sorted((by_day or {}).items()):
        try:
            idx = int(day_index)
            amount = float(amount)
        except (TypeError, ValueError):
            continue
        if amount <= 0 or not 0 <= idx < len(days):
            continue
        items = days[idx].setdefault("items", [])
        target = next(
            (
                item
                for item in items
                if str(item.get("type") or "") == "transport" and _item_cost(item) <= 0
            ),
            None,
        )
        if target is not None:
            target["cost"] = round(amount, 1)
            target["note"] = (str(target.get("note") or "") + " · 按路线估算").strip(" ·")
        else:
            stops = [
                item
                for item in items
                if item.get("lng") is not None and item.get("lat") is not None
            ]
            ref = stops[-1] if stops else {}
            items.append(
                {
                    "start": "",
                    "end": "",
                    "type": "transport",
                    "name": "市内交通（估算）",
                    "lng": ref.get("lng"),
                    "lat": ref.get("lat"),
                    "cost": round(amount, 1),
                    "indoor": False,
                    "open_time": "",
                    "transport": "driving",
                    "walk_km": 0.0,
                    "note": "打车/公交按路线估算",
                }
            )
        added += 1
    return added


def build_constraints(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """把界面/命令行输入整理成结构化用户约束（含默认值）。

    「大致想法」只走 travel_agent.natural 这一套抽取：人数、天数、预算、
    同行人、偏好、避雷、硬需求、美食、风格都在这里统一落成约束字段，
    前端展示与后端规划用的是同一份结果，不存在两套正则各说各话。
    """
    raw = raw or {}
    city = str(raw.get("city") or "").strip()
    if not city:
        raise AgentError("请先填写目的地城市")
    request = str(raw.get("request") or "").strip()
    nat = natural.extract_all(request)

    # 冲突规则：原话写明的天数 / 人数 / 预算优先于下拉框，与前端填写口径一致。
    days = int(nat["days"] or raw.get("days") or 1)
    if not 1 <= days <= 10:
        raise AgentError("行程天数需在 1-10 天之间")
    people = max(1, int(nat["people"] or raw.get("people") or 1))
    budget = float(raw.get("budget") or 0) or 3000.0
    if nat["per_person"]:
        budget = float(nat["per_person"]) * people
    elif nat["budget"]:
        budget = float(nat["budget"])

    start = raw.get("start_date")
    if isinstance(start, str):
        try:
            start = date.fromisoformat(start.strip())
        except ValueError:
            start = date.today() + timedelta(days=1)
    if not isinstance(start, date):
        start = date.today() + timedelta(days=1)

    companions = raw.get("companions") or []
    if isinstance(companions, str):
        companions = [c.strip() for c in companions.replace("，", ",").split(",") if c.strip()]
    companions = _merge_tags(companions, nat["companions"])

    preferences = str(raw.get("preferences") or "").strip()
    for tag in nat["preferences"]:
        if tag not in preferences:
            preferences = f"{preferences}、{tag}" if preferences else tag

    avoid = _merge_tags(raw.get("avoid"), nat["avoid"])
    hard = _merge_tags(raw.get("hard"), nat["hard"])
    foods = _merge_tags(raw.get("foods"), nat["foods"])
    styles = _merge_tags(raw.get("styles"), nat["styles"])

    elder = "带老人" in companions
    child = "带小孩" in companions
    relaxed = "少走路/休闲游" in preferences
    indoor = "室内为主" in preferences
    slow_pace = elder or child or relaxed

    mode = str(raw.get("transport_mode") or long_haul.DEFAULT_MODE).strip()
    if mode not in long_haul.MODE_LABELS:
        mode = next(
            (code for code, label in long_haul.MODE_LABELS.items() if label == mode),
            long_haul.DEFAULT_MODE,
        )

    return {
        "origin": str(raw.get("origin") or "").strip(),
        "city": city,
        "days": days,
        "people": people,
        "transport_mode": mode,
        "transport_label": long_haul.mode_label(mode),
        "rooms": max(1, int(raw.get("rooms") or (people + 1) // 2)),
        "budget": budget,
        "companions": companions,
        "preferences": preferences,
        "start_date": start.isoformat(),
        "daily_hours": config.DAILY_HOURS,
        "food_per_person_per_day": float(raw.get("food_per_person_per_day") or config.FOOD_PER_PERSON_PER_DAY),
        "hotel_per_night": float(raw.get("hotel_per_night") or config.HOTEL_PER_NIGHT),
        "request": request,
        # 约束提取的落地口径：validator 与提示词共用，避免各说各话。
        "elder": elder,
        "child": child,
        "relaxed": relaxed,
        "indoor": indoor,
        "slow_pace": slow_pace,
        "max_attractions": 2 if slow_pace else config.MAX_ATTRACTIONS_PER_DAY,
        "dwell_hours": 4 if slow_pace else 5,
        "rest_required": slow_pace,
        # 全维度抽取的其余维度：避雷 / 硬需求 / 美食 / 风格，validator 会硬校验其中可判定的部分。
        "avoid": avoid,
        "hard": hard,
        "foods": foods,
        "styles": styles,
        "per_person": float(nat["per_person"]) if nat["per_person"] else None,
        "no_mountain": "不爬山" in avoid,
        "pet": "宠物友好" in hard,
        "accessibility": "无障碍" in hard or "孕妇友好" in hard,
        "pregnant": "孕妇友好" in hard,
        "extreme_budget": bool(raw.get("extreme_budget")),
        # 定点修改（第 7 部分）：只重排指定的一天；edit_context 为当前整份行程 JSON 文本
        "edit_day": (int(raw.get("edit_day") or 0) or None),
        "edit_context": str(raw.get("edit_context") or ""),
    }


def _same_city_name(a: str, b: str) -> bool:
    """两个城市名是否同一座城：「北京市」与「北京」算同一座城。"""

    def norm(name: str) -> str:
        text = str(name or "").strip()
        for suffix in ("特别行政区", "自治州", "自治县", "地区", "盟", "市"):
            if len(text) > len(suffix) and text.endswith(suffix):
                return text[: -len(suffix)]
        return text

    left, right = norm(a), norm(b)
    return bool(left) and left == right


def constraint_lines(c: dict[str, Any]) -> str:
    start = date.fromisoformat(c["start_date"])
    dates = [f"第{i + 1}天 {(start + timedelta(days=i)).isoformat()}" for i in range(c["days"])]
    companions = "/".join(c["companions"]) or "无"
    lines = [
        f"- 目的地城市：{c['city']}",
        f"- 行程天数：{c['days']} 天（{'；'.join(dates)}）",
        f"- 出行人数：{c['people']} 人，房间：{c['rooms']} 间",
        f"- 总预算上限：{c['budget']:.0f} 元（硬性红线；每个条目按实际单价写 cost，不要写合计）",
        f"- 同行人：{companions}",
        f"- 特殊偏好：{c['preferences'] or '无'}",
        f"- 每日可用时长：{c['daily_hours']:.0f} 小时（09:00-18:00）",
        f"- 大交通：{long_haul.mode_label(c.get('transport_mode'))}。首日扣除大交通后只排半天"
        "（最多 2 个景点、游览不超过 3 小时），末日返程前只排半天（最多 2 个景点）；"
        "去程/回程条目由代码统一生成，你不要自行添加跨城大交通，也不要写机票/高铁票价",
    ]
    if c.get("origin"):
        lines.insert(0, f"- 出发地：{c['origin']}")
    else:
        lines.insert(
            0,
            "- 出发地：未提供（用户没有指定出发城市）。禁止生成任何去程 / 返程 / 大交通 / "
            "高铁 / 动车 / 机票条目，首日与末日不要为跨城预留时间，按已在目的地安排整天行程",
        )
    if c.get("hard"):
        lines.append(f"- 硬需求（必须满足）：{'、'.join(c['hard'])}")
    if c.get("avoid"):
        lines.append(f"- 避雷（必须规避）：{'、'.join(c['avoid'])}")
    if c.get("foods"):
        lines.append(f"- 想吃的当地美食：{'、'.join(c['foods'])}（至少安排一顿相关餐厅）")
    if c.get("styles"):
        lines.append(f"- 想看的景观类型：{'、'.join(c['styles'])}")
    if c.get("slow_pace"):
        lines.append(
            f"- 体力与节奏（必须执行）：每天最多 {c['max_attractions']} 个景点，"
            f"单日游览合计不超过 {c['dwell_hours']} 小时；"
            "12:00-14:00 安排至少 45 分钟休息（type 填 rest），减少长距离步行"
        )
    if c.get("indoor"):
        lines.append("- 室内优先：博物馆 / 美术馆 / 展馆至少占全部景点的一半，户外点位少排")
    if c.get("extreme_budget"):
        lines.append(
            "- 极限压缩（必须执行）：住宿改青旅/床位或该城市最便宜的选项，市内交通以公交/地铁/步行为主，"
            "餐饮按人均 30 元/天以内，只安排免费或低价景点；每一项仍要写清单次花费"
        )
    return "\n".join(lines)


class TravelAgent:
    """带自纠错闭环的旅行规划 Agent（手写循环，不依赖任何 Agent 框架）。"""

    def __init__(
        self,
        trace_callback: Callable[[dict[str, Any]], None] | None = None,
        chat: Callable[..., tuple[dict[str, Any], dict[str, Any]]] = llm.chat,
        cancelled: Callable[[], bool] | None = None,
    ) -> None:
        self.trace_callback = trace_callback
        self._chat = chat
        # 取消只在轮次边界生效：已经飞出去的 HTTP 请求收不回来，
        # 能省的是它之后的编排 / 校验 / 重排轮次。
        self._cancelled = cancelled or (lambda: False)
        self.state: dict[str, Any] = {}
        self.round_no = 0
        # 同一轮的工具并行执行时，缓存与 trace 仍按主线程串行写入
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # 状态 / Trace
    # ------------------------------------------------------------------ #
    def _rp(self) -> str:
        return zh_labels.round_label(self.round_no)

    def _trace(self, line: str, kind: str = "info", **extra: Any) -> None:
        entry = {"round": self.round_no, "kind": kind, "line": line, **extra}
        with self._lock:
            self.state.setdefault("trace_log", []).append(entry)
            if self.trace_callback:
                try:
                    self.trace_callback(entry)
                except Exception:  # noqa: BLE001 - 回调异常不影响主流程
                    pass

    def _check_cancelled(self) -> None:
        """轮次安全点：用户点了取消就直接抛出去，不再发起下一轮调用。

        注意边界：当前正在跑的那一次 LLM / 工具请求没法中断（Streamlit
        关不掉已经发出的服务端 HTTP），这里只是保证它之后的轮次不再发生。
        """
        if self._cancelled():
            raise AgentCancelled("用户已取消本次规划")

    def _flush_cache_summary(self) -> None:
        """缓存命中不逐条刷屏，每轮汇总一句。"""
        pending = int(self.state.pop("cache_hits_pending", 0) or 0)
        if pending:
            self._trace(
                f"{self._rp()}本轮命中缓存 {pending} 次，节省 {pending} 次接口调用",
                "cache",
                cache_hits=pending,
            )

    @staticmethod
    def _log_detail(kind: str, payload: dict[str, Any]) -> None:
        """原始参数 / 坐标 / 毫秒耗时写后台日志（页面看不到）。"""
        if _detail_logger.handlers or _detail_logger.propagate:
            try:
                _detail_logger.info("%s %s", kind, json.dumps(payload, ensure_ascii=False, default=str))
            except Exception:  # noqa: BLE001 - 日志失败不影响主流程
                pass

    def _remember_places(self, result: dict[str, Any]) -> None:
        """记住坐标 -> 名称，日志里才能写「A → B」而不是一串经纬度。"""
        if not result.get("success"):
            return
        names: dict[tuple[float, float], str] = self.state.setdefault("place_names", {})
        points = [result] if result.get("name") and result.get("lng") is not None else []
        points += [poi for poi in (result.get("pois") or []) if poi.get("name")]
        for point in points:
            try:
                key = (round(float(point["lng"]), 4), round(float(point["lat"]), 4))
            except (KeyError, TypeError, ValueError):
                continue
            names[key] = str(point["name"])

    def _attach_poi_photos(self, itinerary: dict[str, Any]) -> None:
        """把工具缓存里同名 POI 的实拍图挂到行程条目上，供片头 Marker 轮播。

        高德 place/text 在 extensions=all 时会返回 photos，是该地点自己的图库；
        缓存里找不到同名地点就不补图，由前端灰色占位，绝不跨城市借用照片。
        """
        gallery: dict[str, list[str]] = {}
        for result in (self.state.get("tool_results_cache") or {}).values():
            if not isinstance(result, dict):
                continue
            for poi in result.get("pois") or []:
                if not isinstance(poi, dict):
                    continue
                name = str(poi.get("name") or "")
                pics = [str(url) for url in (poi.get("photos") or []) if url]
                if name and pics:
                    gallery.setdefault(name, pics[:4])
        if not gallery:
            return
        for day in itinerary.get("days") or []:
            for item in day.get("items") or []:
                pics = gallery.get(str(item.get("name") or ""))
                if pics:
                    item["photos"] = list(pics)

    def _place_name(self, lng: Any, lat: Any) -> str:
        try:
            key = (round(float(lng), 4), round(float(lat), 4))
        except (TypeError, ValueError):
            return ""
        name = (self.state.get("place_names") or {}).get(key)
        if name:
            return str(name)
        # 兜底：校验阶段查路时，坐标来自模型已排好的行程草稿
        for day in (self.state.get("itinerary_draft") or {}).get("days") or []:
            for item in day.get("items") or []:
                try:
                    if (round(float(item.get("lng")), 4), round(float(item.get("lat")), 4)) == key:
                        return str(item.get("name") or "")
                except (TypeError, ValueError):
                    continue
        return ""


    # ------------------------------------------------------------------ #
    # 工具执行（参数校验 + 缓存 + Trace）
    # ------------------------------------------------------------------ #
    def _city(self) -> str:
        return str((self.state.get("user_constraints") or {}).get("city") or "")

    def _describe_call(self, name: str, args: dict[str, Any]) -> str:
        return zh_labels.describe_tool_call(
            name,
            args,
            city=self._city(),
            origin=self._place_name(args.get("origin_lng"), args.get("origin_lat")),
            dest=self._place_name(args.get("dest_lng"), args.get("dest_lat")),
        )

    def _execute(self, name: str, raw_args: Any, source: str = "model") -> dict[str, Any]:
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args or "{}")
            except json.JSONDecodeError as exc:
                result = {"success": False, "error": f"参数不是合法 JSON：{exc}"}
                self._trace(
                    f"{self._rp()}参数格式有误，已跳过这次工具调用",
                    "tool_call",
                    tool=name,
                    args_ok=False,
                    detail=str(exc),
                )
                return result
        if not isinstance(raw_args, dict):
            raw_args = {}
        if name == "get_weather" and self.state.get("weather_unavailable"):
            # 预取已确认天气接口不可用：别再让同一份行程等第二次超时
            return {"success": False, "error": "天气接口暂不可用，按晴天规划"}
        valid, err = schemas.validate_args(name, raw_args)
        if valid is None:
            result = {"success": False, "error": err or "参数非法"}
            self._trace(
                f"{self._rp()}参数不符合要求，已跳过这次工具调用",
                "tool_call",
                tool=name,
                args_ok=False,
                detail=str(err),
            )
            self._log_detail("tool_call_invalid", {"tool": name, "args": raw_args, "error": err})
            return result

        cache: dict[str, Any] = self.state.setdefault("tool_results_cache", {})
        cache_key = f"{name}:{json.dumps(valid, sort_keys=True, ensure_ascii=False)}"
        if name != "estimate_budget" and cache_key in cache:
            # 缓存命中不逐条打印，每轮汇总一句（见 _flush_cache_summary）
            with self._lock:
                self.state["cache_hits"] = self.state.get("cache_hits", 0) + 1
                self.state["cache_hits_pending"] = self.state.get("cache_hits_pending", 0) + 1
            self._log_detail("cache_hit", {"tool": name, "args": valid})
            return cache[cache_key]

        self._trace(
            f"{self._rp()}{self._describe_call(name, valid)}",
            "tool_call",
            tool=name,
            args=valid,
            args_ok=True,
        )
        self._log_detail("tool_call", {"tool": name, "args": valid, "source": source})
        started = time.time()
        result = tools.execute_tool(name, valid, draft=self.state.get("itinerary_draft"))
        elapsed_ms = int((time.time() - started) * 1000)
        if name != "estimate_budget":
            cache[cache_key] = result
        with self._lock:
            self.state["tool_call_count"] = self.state.get("tool_call_count", 0) + 1
        self._remember_places(result)
        self._trace(
            f"{self._rp()}{zh_labels.describe_tool_result(name, result)}",
            "tool_result",
            tool=name,
            args_ok=result.get("success", False),
            elapsed_ms=elapsed_ms,
        )
        self._log_detail(
            "tool_result",
            {"tool": name, "args": valid, "elapsed_ms": elapsed_ms, "result": result},
        )
        return result

    def _validate_router(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """校验层调用的工具走同一条通路（复用缓存，Trace 可追溯）。"""
        return self._execute(name, args, source="validator")

    def _call_one(self, call: dict[str, Any]) -> dict[str, Any]:
        fn = call.get("function") or {}
        name = fn.get("name") or ""
        return self._execute(name, fn.get("arguments"), source="model")

    def _execute_batch(self, tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """同一轮工具并行执行：plan_route 之间互不依赖，串行纯属白等。

        结果按模型给出的顺序返回，tool 消息顺序不变；缓存与计数在 _execute 内加锁。
        """
        if len(tool_calls) <= 1:
            return [self._call_one(call) for call in tool_calls]
        results: list[dict[str, Any] | None] = [None] * len(tool_calls)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(tool_calls))) as pool:
            futures = {pool.submit(self._call_one, call): idx for idx, call in enumerate(tool_calls)}
            for future in concurrent.futures.as_completed(futures):
                idx = futures[future]
                try:
                    results[idx] = future.result()
                except Exception as exc:  # noqa: BLE001 - 单个工具异常不能拖垮整轮
                    results[idx] = {"success": False, "error": f"工具执行异常：{exc}"}
        return [item or {"success": False, "error": "工具未返回结果"} for item in results]

    # ------------------------------------------------------------------ #
    # 点间交通费：模型只写「怎么去」，费用由代码按 plan_route 结果累加
    # ------------------------------------------------------------------ #
    @staticmethod
    def _num(value: Any) -> float | None:
        if isinstance(value, bool) or value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _cached_route(self, mode: str, origin: tuple[float, float], dest: tuple[float, float]) -> dict[str, Any] | None:
        """在工具结果缓存里找同一段路（坐标容差 1e-4 ≈ 11 米），命中就不重复请求。"""
        cache = self.state.get("tool_results_cache") or {}
        for key, value in cache.items():
            if not str(key).startswith("plan_route:"):
                continue
            try:
                args = json.loads(str(key).split(":", 1)[1])
            except (json.JSONDecodeError, IndexError):
                continue
            if args.get("mode") != mode:
                continue
            pairs = (
                (self._num(args.get("origin_lng")), origin[0]),
                (self._num(args.get("origin_lat")), origin[1]),
                (self._num(args.get("dest_lng")), dest[0]),
                (self._num(args.get("dest_lat")), dest[1]),
            )
            if all(a is not None and b is not None and abs(a - b) < 1e-4 for a, b in pairs):
                return value
        return None

    def _leg_transport(self, itinerary: dict[str, Any]) -> tuple[float, list[str]]:
        """汇总行程内相邻停靠点之间的用车费用，返回 (总额, 明细)。

        只在行程没有自带收费交通条目时启用，避免与模型的 transport 条目重复计算。
        按天累计写入 state["leg_by_day"]，供兜底逻辑把车费落回对应日期的明细条目。
        """
        for day in itinerary.get("days") or []:
            for item in day.get("items") or []:
                if item.get("type") == "transport" and (self._num(item.get("cost")) or 0) > 0:
                    self.state["leg_by_day"] = {}
                    return 0.0, []

        total = 0.0
        notes: list[str] = []
        by_day: dict[int, float] = {}
        pairs: list[
            tuple[int, dict[str, Any], dict[str, Any], str, tuple[Any, Any], tuple[Any, Any]]
        ] = []
        for day_index, day in enumerate(itinerary.get("days") or []):
            stops = [
                item
                for item in (day.get("items") or [])
                if item.get("type") in ("attraction", "food", "hotel")
                and self._num(item.get("lng")) is not None
                and self._num(item.get("lat")) is not None
            ]
            for prev, cur in zip(stops, stops[1:]):
                mode = cur.get("transport")
                mode = mode if mode in ("driving", "walking", "transit") else "driving"
                if mode == "walking":
                    continue
                origin = (self._num(prev.get("lng")), self._num(prev.get("lat")))
                dest = (self._num(cur.get("lng")), self._num(cur.get("lat")))
                pairs.append((day_index, prev, cur, mode, origin, dest))

        routes: list[dict[str, Any] | None] = [
            self._cached_route(mode, origin, dest)
            for _, _, _, mode, origin, dest in pairs
        ]
        missing = [(idx, pair) for idx, pair in enumerate(pairs) if routes[idx] is None][:10]
        if missing:
            def fetch(item: tuple[int, tuple[Any, ...]]) -> tuple[int, dict[str, Any]]:
                idx, (_, _, _, mode, origin, dest) = item
                result = self._validate_router(
                    "plan_route",
                    {
                        "origin_lng": origin[0],
                        "origin_lat": origin[1],
                        "dest_lng": dest[0],
                        "dest_lat": dest[1],
                        "mode": mode,
                    },
                )
                return idx, result

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(missing))) as pool:
                for idx, route in pool.map(fetch, missing):
                    routes[idx] = route

        for (day_index, prev, cur, _mode, _origin, _dest), route in zip(pairs, routes):
            if not route or not route.get("success"):
                continue
            cost = self._num(route.get("cost_yuan")) or 0.0
            if cost <= 0:
                continue
            total += cost
            by_day[day_index] = round(by_day.get(day_index, 0.0) + cost, 1)
            notes.append(f"{prev.get('name') or '?'}→{cur.get('name') or '?'} {cost:.0f} 元")
        self.state["leg_by_day"] = by_day if total > 0 else {}
        return round(total, 1), notes

    @staticmethod
    def _summarize(name: str, result: dict[str, Any]) -> str:
        """工具返回的一句话结论（人话版，不含坐标；兼容旧调用）。"""
        return zh_labels.describe_tool_result(name, result)

    # ------------------------------------------------------------------ #
    # 提示词组装
    # ------------------------------------------------------------------ #
    def _user_prompt(self, request: str, c: dict[str, Any]) -> str:
        coords = ""
        if c.get("lng") is not None:
            coords = (
                f"\n城市中心坐标（已由 geocode 工具返回，GCJ-02，经度在前）："
                f"lng={c['lng']}, lat={c['lat']}，可直接用于 get_weather。"
            )
        prefetched = self._prefetch_block(c)
        prefetch_part = ""
        if prefetched:
            prefetch_part = (
                "【已预取数据（代码在本轮对话开始前已调用工具查好，均为真实数据）】\n"
                f"{prefetched}\n"
                "以上天气与景点候选无需重复查询；仍需你调用 plan_route 查询所选景点之间的真实路程与耗时。\n\n"
            )
        return (
            "【用户需求（大致想法原文）】\n"
            f"{request or '按默认偏好规划'}\n\n"
            "【从大致想法提取的约束（必须执行，不能只把原话抄一遍）】\n"
            f"- 同行人：{'、'.join(c.get('companions') or []) or '无'}\n"
            f"- 偏好：{c.get('preferences') or '无'}\n"
            f"- 每日景点上限：{c.get('max_attractions', config.MAX_ATTRACTIONS_PER_DAY)} 个；"
            f"单日游览合计上限：{c.get('dwell_hours', 5)} 小时\n"
            + (
                "- 慢节奏要求：12:00-14:00 必须安排至少 45 分钟休息（type 填 rest），"
                "优先少走路、少换乘\n"
                if c.get("slow_pace")
                else ""
            )
            + ("- 室内要求：博物馆 / 美术馆 / 展馆至少占一半\n" if c.get("indoor") else "")
            + (_hard_line(c.get("hard") or []) if c.get("hard") else "")
            + (
                f"- 避雷：{'、'.join(c.get('avoid') or [])}（出现对应类型的点位即视为失败，必须换点）\n"
                if c.get("avoid")
                else ""
            )
            + (
                f"- 想吃：{'、'.join(c.get('foods') or [])}（至少一顿相关餐厅，name 或 note 写明菜名）\n"
                if c.get("foods")
                else ""
            )
            + (
                f"- 想看：{'、'.join(c.get('styles') or [])}（点位要能直接对上这类景观）\n"
                if c.get("styles")
                else ""
            )
            + "\n【结构化约束】\n"
            f"{constraint_lines(c)}{coords}\n\n"
            f"{prefetch_part}"
            "【工作方式】\n"
            "1. 第一轮就并行发出所有需要的工具调用：相邻景点逐段的 plan_route（当天相邻景点每段都要查，不要漏），"
            "不要一个工具一轮慢慢试。\n"
            "2. 景点从上面的候选清单里挑（坐标、票价、营业时间直接抄，不要编造）；候选不够时才补充 search_poi。\n"
            "3. 信息足够就立即输出最终 JSON，不要为了“再看看”多调工具；校验轮次越少越好。\n"
            "4. 所有景点名称、坐标、票价、营业时间都必须来自工具或预取结果，禁止编造。\n"
            "5. 输出前先自查三件事：① 每个条目 end 必须晚于 start（住宿写“18:00-18:30 办理入住”，不要写 18:00-18:00）；"
            "② 单日「游览 + 交通 + 午休 1 小时」不超过当日可用时长——先加一遍游览时长，"
            f"超过 {c.get('dwell_hours', 5)} 小时就直接删掉最远的那个景点；③ 降水概率高的日子不排户外景点。\n"
            "6. 约束落地：按上面的每日景点上限排点（不是模板里的 3 个），慢节奏时把休息条目真的写进 items，"
            "室内偏好时把室内景点排在前面。\n"
            f"7. 最终按下面的模板输出行程 JSON（最多 {c.get('max_attractions', config.MAX_ATTRACTIONS_PER_DAY)} 个景点/天，"
            f"每天总时长不超过 {config.DAILY_HOURS:.0f} 小时）：\n{OUTPUT_SPEC}"
            + self._edit_block(c)
        )

    def _edit_block(self, c: dict[str, Any]) -> str:
        """定点修改块：只在「只重排某一天」时追加，要求模型原样保留其余天。"""
        try:
            day_no = int(c.get("edit_day") or 0)
        except (TypeError, ValueError):
            return ""
        if not day_no:
            return ""
        context = str(c.get("edit_context") or "").strip()
        block = (
            "\n【定点修改（本次只改一天）】\n"
            f"只重排第 {day_no} 天。其余天的景点、顺序、时间、交通与花费必须原样保留，"
            "不许换点、不许增删、不许改时间；"
            f"第 {day_no} 天的景点仍须来自工具与预取的真实数据，禁止编造。"
            "输出仍为完整行程 JSON：未改动的天按原样照抄，不要省略。\n"
        )
        if context:
            block += f"【当前整份行程（照此保留其它天）】\n{context}\n"
        return block

    def _call_llm(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            message, usage = self._chat(messages, tools=schemas.TOOLS)
        except llm.LLMError as exc:
            raise AgentError(str(exc)) from exc
        if usage:
            self.state["usage"] = usage
            if usage.get("finish_reason") == "length":
                self.state["truncated"] = True
                self._trace(f"{self._rp()}输出触达长度上限被截断，将要求模型精简后重发", "truncated")
        return message

    # ------------------------------------------------------------------ #
    # 城市中心坐标（代码调用工具，供天气校验与模型使用）
    # ------------------------------------------------------------------ #
    def _seed_city(self, c: dict[str, Any]) -> None:
        self.round_no = 0
        result = self._execute("geocode", {"place_name": c["city"]}, source="prepare")
        if result.get("success"):
            c["lng"], c["lat"] = result["lng"], result["lat"]
            c["city_full"] = result.get("city") or c["city"]
            self._trace(
                f"{self._rp()}城市定位完成：{c['city_full']}（用于天气与路程计算）",
                "prepare",
                detail="坐标已记录到后台日志",
            )
            self._log_detail("city_center", {"city": c["city_full"], "lng": c["lng"], "lat": c["lat"]})
        else:
            self._trace(f"{self._rp()}城市定位失败，天气校验将跳过", "prepare")
            self._log_detail("city_center_failed", {"city": c["city"], "error": result.get("error")})
        # 出发地坐标：只用于估算跨城距离和票价（不参与景点路线）
        origin = str(c.get("origin") or "").strip()
        if origin and origin != c["city"]:
            seed = self._execute("geocode", {"place_name": origin}, source="prepare")
            if seed.get("success"):
                c["origin_lng"], c["origin_lat"] = seed["lng"], seed["lat"]
                self._log_detail("origin_center", {"city": origin, "lng": seed["lng"], "lat": seed["lat"]})

    # ------------------------------------------------------------------ #
    # 代码侧预取：进模型前把天气与景点候选查好（省掉 1-2 轮纯取数往返）
    # ------------------------------------------------------------------ #
    PREFETCH_KEYWORDS = (("景点", 8), ("公园", 6), ("博物馆", 6))

    def _prefetch_results(
        self, tasks: list[tuple[str, dict[str, Any]]]
    ) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
        """并行执行预取任务，结果写入工具缓存（模型后续重复调用直接命中，不再发请求）。"""
        prepared: list[tuple[str, dict[str, Any], str]] = []
        for name, raw in tasks:
            valid, err = schemas.validate_args(name, raw)
            if valid is None:
                self._trace(f"{self._rp()}预取参数不符合要求，已跳过", "tool_call", tool=name, args_ok=False)
                continue
            key = f"{name}:{json.dumps(valid, sort_keys=True, ensure_ascii=False)}"
            prepared.append((name, valid, key))
        if not prepared:
            return []

        cache: dict[str, Any] = self.state.setdefault("tool_results_cache", {})
        workers = min(4, len(prepared))
        done: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(tools.execute_tool, name, valid) for name, valid, _ in prepared]
            for (name, valid, key), future in zip(prepared, futures):
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001 - 预取失败不阻断主流程
                    result = {"success": False, "error": f"预取失败：{exc}"}
                cache[key] = result
                self.state["tool_call_count"] = self.state.get("tool_call_count", 0) + 1
                self._remember_places(result)
                self._trace(
                    f"{self._rp()}预取：{self._describe_call(name, valid)}",
                    "tool_call",
                    tool=name,
                    args=valid,
                    args_ok=True,
                )
                self._trace(
                    f"{self._rp()}预取：{self._summarize(name, result)}",
                    "tool_result",
                    tool=name,
                    args_ok=result.get("success", False),
                )
                self._log_detail("prefetch", {"tool": name, "args": valid, "result": result})
                done.append((name, valid, result))
        return done

    def _prefetch(self, c: dict[str, Any]) -> None:
        """并行查好天气与景点候选；失败只降级（模型仍可自行调工具），不影响主流程。"""
        tasks: list[tuple[str, dict[str, Any]]] = []
        if c.get("lng") is not None and c.get("lat") is not None:
            tasks.append(
                (
                    "get_weather",
                    {"lng": c["lng"], "lat": c["lat"], "days": validator.weather_query_days(c)},
                )
            )
        keywords = list(self.PREFETCH_KEYWORDS)
        # 餐饮与住宿也一起预取：模型少一轮「先查餐厅再查酒店」的往返，校验要的餐饮/住宿花费也有真值可填
        keywords += [("美食", 6), ("酒店", 4)]
        if c.get("indoor"):
            seen_kw = {kw for kw, _ in keywords}
            keywords += [(kw, n) for kw, n in (("美术馆", 4), ("展览馆", 4)) if kw not in seen_kw]
        # 用户点名的景观类型直接进候选，模型才有真实可用的点位可挑
        for style in (c.get("styles") or [])[:2]:
            if all(kw != style for kw, _ in keywords):
                keywords.append((style, 4))
        tasks += [
            ("search_poi", {"city": c["city"], "keyword": kw, "count": n})
            for kw, n in keywords
        ]
        started = time.time()
        weather: list[dict[str, Any]] = []
        pois: dict[str, list[dict[str, Any]]] = {}
        for name, args, result in self._prefetch_results(tasks):
            if not result.get("success"):
                if name == "get_weather":
                    self.state["weather_unavailable"] = True
                continue
            if name == "get_weather":
                weather = result.get("days") or []
            elif name == "search_poi":
                pois[str(args.get("keyword"))] = (result.get("pois") or [])[:6]
        self.state["prefetch"] = {"weather": weather, "pois": pois}
        if self.state.get("weather_unavailable"):
            self._trace(
                f"{self._rp()}天气接口本次不可用，已跳过重复查询，按晴天安排",
                "prepare",
            )
        hits = sum(len(items) for items in pois.values())
        self._trace(
            f"{self._rp()}预取完成：天气 {len(weather)} 天、景点候选 {hits} 个",
            "prepare",
            detail=f"{len(pois)} 个关键词，耗时 {round(time.time() - started, 1)} 秒",
            poi_total=hits,
        )

    def _prefetch_block(self, c: dict[str, Any]) -> str:
        """把预取结果整理成提示词片段：直接给模型可用的候选清单。"""
        data = self.state.get("prefetch") or {}
        lines: list[str] = []

        weather = {day.get("date"): day for day in data.get("weather") or [] if day.get("date")}
        start = date.fromisoformat(c["start_date"])
        for index in range(c["days"]):
            key = (start + timedelta(days=index)).isoformat()
            day = weather.get(key)
            if not day:
                continue
            flag = "适宜户外" if day.get("is_outdoor_ok") else "不宜户外（优先排室内）"
            lines.append(
                f"- 第{index + 1}天 {key}：降水概率 {day.get('rain_prob')}%，"
                f"{day.get('min_temp')}~{day.get('max_temp')}℃，{flag}"
            )
        if lines:
            lines.insert(0, "天气（已按行程日期查好，数据真实，不要再调用 get_weather）：")

        if self.state.get("weather_unavailable"):
            lines.append(
                "天气：接口本次不可用（代码已尝试），不要再调用 get_weather；"
                "按常规天气安排，户外项目顺手留一个室内备选即可。"
            )

        pois = data.get("pois") or {}
        if pois:
            lines.append("景点候选（search_poi 真实返回；GCJ-02 坐标，经度在前；已标注室内/户外）：")
            for keyword, items in pois.items():
                lines.append(f"「{keyword}」：")
                for poi in items:
                    cost = poi.get("cost")
                    cost_text = f"{cost:.0f} 元" if isinstance(cost, (int, float)) else "票价未知"
                    lines.append(
                        f"  · {poi.get('name')} | lng={poi.get('lng')}, lat={poi.get('lat')} | "
                        f"{cost_text} | {poi.get('open_time') or '营业时间未知'} | "
                        f"{'室内' if validator.is_indoor(poi) else '户外'}"
                    )
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    # 主循环
    # ------------------------------------------------------------------ #
    def _setup(self, request: str, constraints: dict[str, Any]) -> dict[str, Any]:
        """约束归一化 + 城市定位 + 天气/景点预取，两段式与一次性规划共用。"""
        payload = dict(constraints)
        payload["request"] = request or payload.get("request") or ""
        c = build_constraints(payload)
        self.state = {
            "user_constraints": c,
            "tool_results_cache": {},
            "itinerary_draft": None,
            "trace_log": [],
        }
        self.round_no = 0
        self._trace(
            f"{self._rp()}收到需求：{c['city']} {c['days']} 天 {c['people']} 人，预算 {c['budget']:.0f} 元，"
            f"同行人 {('、'.join(c['companions']) or '无')}，偏好 {c.get('preferences') or '无'}"
            + (
                f"，已按慢节奏约束：每天 ≤{c['max_attractions']} 个景点 / 游览 ≤{c['dwell_hours']} 小时"
                if c.get("slow_pace")
                else ""
            )
            + ("，室内优先" if c.get("indoor") else "")
            + (f"，硬需求 {('、'.join(c['hard']))}" if c.get("hard") else "")
            + (f"，避雷 {('、'.join(c['avoid']))}" if c.get("avoid") else "")
            + (f"，想吃 {('、'.join(c['foods']))}" if c.get("foods") else "")
            + (f"，想看 {('、'.join(c['styles']))}" if c.get("styles") else ""),
            "constraint",
        )
        self._seed_city(c)
        self._prefetch(c)
        self._check_cancelled()
        return c

    def run(self, request: str, constraints: dict[str, Any]) -> dict[str, Any]:
        """一次完整规划：多轮工具调用 + 校验重排，最多 config.MAX_ITERATIONS 轮。"""
        started = time.time()
        c = self._setup(request, constraints)
        return self._plan_loop(c, started)

    def _plan_loop(self, c: dict[str, Any], started: float) -> dict[str, Any]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._user_prompt(c["request"], c)},
        ]
        itinerary: dict[str, Any] | None = None
        issues: list[str] = []
        iterations = 0
        issue_signature: tuple[str, ...] | None = None
        same_streak = 0

        for round_no in range(1, config.MAX_ITERATIONS + 1):
            if self._cancelled():
                raise AgentError("已取消规划")
            iterations = round_no
            self.round_no = round_no
            self._check_cancelled()
            message = self._call_llm(messages)
            tool_calls = message.get("tool_calls") or []

            if tool_calls:
                messages.append(
                    {"role": "assistant", "content": message.get("content") or "", "tool_calls": tool_calls}
                )
                names = [zh_labels.tool_name((call.get("function") or {}).get("name")) for call in tool_calls]
                self._trace(
                    f"{self._rp()}模型决策：调用 {len(tool_calls)} 个工具（{'、'.join(names)}）",
                    "decision",
                )
                for call, result in zip(tool_calls, self._execute_batch(tool_calls)):
                    fn = call.get("function") or {}
                    name = fn.get("name") or ""
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id") or name,
                            "name": name,
                            "content": json.dumps(result, ensure_ascii=False),
                        }
                    )
                self._flush_cache_summary()
                self._check_cancelled()
                self.state["tool_rounds"] = self.state.get("tool_rounds", 0) + 1
                # 软提醒：预取已给了天气/景点/餐饮/住宿候选，第 4 轮工具后再查就是纯耗时。
                # 只说不硬拦——实测断掉 tools 反而会让模型编造工具调用、出不了稿。
                if self.state["tool_rounds"] >= 4 and not self.state.get("tool_round_nudged"):
                    self.state["tool_round_nudged"] = True
                    messages.append(
                        {
                            "role": "user",
                            "content": "候选点位、天气、餐饮与住宿都已经在上文了，"
                            "接下来请直接输出完整的行程 JSON，不要再调用工具。",
                        }
                    )
                continue

            text = message.get("content") or ""
            parsed, err = schemas.parse_itinerary(text)
            if parsed is None:
                truncated = self.state.pop("truncated", False)
                self._trace(f"{self._rp()}行程草稿没能按格式解析，已请模型重发", "parse_error", detail=str(err))
                messages.append({"role": "assistant", "content": text})
                extra = (
                    "上一次回复因为达到输出长度上限被截断。请把每个条目的 note / weather_note 压到 30 字以内，"
                    "只保留必要字段，确保整份 JSON 完整闭合。"
                    if truncated
                    else "请只输出一个 ```json 代码块，字段严格按模板，不要输出任何额外文字。"
                )
                messages.append(
                    {
                        "role": "user",
                        "content": f"上面的输出无法解析为结构化行程（{err}）。{extra}",
                    }
                )
                continue
            self.state.pop("truncated", None)

            # 时间重叠 / 结束早于开始这类纯时间问题，代码直接平移解决，
            # 免得为了挪几十分钟让模型把整份行程重写一遍（一次多等 8-12 秒）。
            fixed_times = validator.autofix_times(parsed)
            if fixed_times:
                self._trace(f"代码已平移 {fixed_times} 处时间，不再让模型整份重排", "validation")

            self.state["itinerary_draft"] = parsed
            _poi_confirmed = sum(
                1
                for _d in (parsed.get("days") or [])
                for _it in (_d.get("items") or [])
                if str(_it.get("type") or "") == "attraction"
            )
            if _poi_confirmed:
                self._trace(
                    f"{self._rp()}已确认 {_poi_confirmed} 个景点",
                    "poi_progress",
                    poi_done=_poi_confirmed,
                )
            leg_cost, leg_notes = self._leg_transport(parsed)
            # 即使最终因校验未通过而停在 max_iterations，也要把最后一稿的估算车费落回明细，
            # 否则模型漏写 transport 条目时 transport 桶会一直是 0。
            self.state["leg_transport"] = (leg_cost, leg_notes)
            issues = validator.validate(parsed, c, router=self._validate_router, extra_transport=leg_cost)
            if issues:
                self._flush_cache_summary()
                self._trace(f"{self._rp()}校验结果：发现 {len(issues)} 个问题，需要重排", "validation")
                for idx, issue in enumerate(issues[:5], 1):
                    self._trace(f"{self._rp()}问题 {idx}：{zh_labels.short_issue(issue)}", "issue", detail=issue)
                if len(issues) > 5:
                    self._trace(
                        f"{self._rp()}另有 {len(issues) - 5} 个问题，已一并反馈给模型",
                        "issue",
                    )
                signature = tuple(sorted(issues))
                if signature == issue_signature:
                    same_streak += 1
                else:
                    issue_signature, same_streak = signature, 0
                if same_streak >= 2:
                    self._trace(
                        f"{self._rp()}同一组问题已连续 {same_streak + 1} 轮未改善，"
                        "停止重排以免空转到上限（节省时间与接口费用）",
                        "give_up",
                    )
                    break
                messages.append({"role": "assistant", "content": text})
                messages.append(
                    {
                        "role": "user",
                        "content": "行程有以下问题，请重排（只修改有问题的地方，所有景点/坐标/价格仍必须来自工具结果，"
                        "不要重复犯同样的错误）：\n"
                        + "\n".join(f"{i}. {x}" for i, x in enumerate(issues, 1))
                        + "\n请重新输出完整行程 JSON。",
                    }
                )
                continue

            self._flush_cache_summary()
            self._trace(f"{self._rp()}校验结果：6 项规则全部通过", "validation")
            if leg_cost > 0:
                self._trace(
                    f"{self._rp()}点间交通费：{'、'.join(leg_notes)}，合计 {leg_cost:.0f} 元"
                    "（由路线规划结果按代码累加）",
                    "budget",
                )
            self.state["leg_transport"] = (leg_cost, leg_notes)
            itinerary = parsed
            break

        if itinerary is None:
            itinerary = self.state.get("itinerary_draft") or {}
        # 实拍图只从真实 POI 缓存里取，按地点名精确匹配；没有就留空
        self._attach_poi_photos(itinerary)
        # 小贴士里的金额是模型自己算的，和明细必然对不上：只留文字建议，金额一律删掉
        itinerary["tips"] = _merge_tags(
            _sanitize_tips(itinerary.get("tips") or []), _reservation_tips(itinerary)
        )
        status = "ok" if (itinerary and not issues) else ("max_iterations" if itinerary else "failed")

        # 跨城去程/回程由代码统一生成：写进首末日明细，价格按公开区间估算并标注「估算」。
        origin_coord = (
            (c.get("origin_lng"), c.get("origin_lat"))
            if c.get("origin_lng") is not None and c.get("origin_lat") is not None
            else None
        )
        dest_coord = (
            (c.get("lng"), c.get("lat"))
            if c.get("lng") is not None and c.get("lat") is not None
            else None
        )
        # 没给出发地、或出发地与目的地同城：跳过跨城大交通，
        # 否则会凭空冒出「去程：出发地→某市」这类条目并白扣首末日半天。
        origin_city = str(c.get("origin") or "").strip()
        if origin_city and not _same_city_name(origin_city, str(c.get("city") or "")):
            distance = long_haul.haversine_km(origin_coord, dest_coord)
            info = long_haul.apply(itinerary, c, distance, origin_coord, dest_coord)
        else:
            info = None
        if info:
            if info.get("source") == "amap":
                price_note = f"票价来自高德实时查询（{info.get('queried_at')}，往返约 {info['total']:.0f} 元）"
            elif info.get("source") == "mixed":
                price_note = f"单程实时、单程估算（往返约 {info['total']:.0f} 元，明细见行程条目）"
            else:
                price_note = f"票价按公布价分段估算（往返约 {info['total']:.0f} 元）"
            self._trace(
                f"{self._rp()}大交通：{info['label']}，单程约 {info['distance_km']:.0f} 公里，{price_note}",
                "budget",
            )

        # 路线估算的点间交通费要落回明细条目，否则表里看不到、总价却多出一截。
        # 只写当天缺车费的条目；当天没有交通条目就新增一条，避免 transport 桶为 0。
        leg_cost, leg_notes = self.state.get("leg_transport") or (0.0, [])
        if leg_cost > 0:
            by_day = self.state.get("leg_by_day") or {}
            if not by_day:
                by_day = {0: leg_cost}
            _ensure_transport_items(itinerary, by_day)

        # 最终花费只认明细逐项累加，不再用日单价公式
        budget = tools.summarize_cost(itinerary)
        if leg_notes:
            budget["route_note"] = "点间交通费按路线估算并已写入当天的交通条目"
        cap = float(c.get("budget") or 0)
        budget = tools.apply_cap(budget, cap)
        elapsed = round(time.time() - started, 1)
        tool_calls = self.state.get("tool_call_count", 0)
        cache_hits = self.state.get("cache_hits", 0)
        self._trace(
            f"【完成】状态：{zh_labels.status(status)}｜迭代 {iterations} 次｜工具调用 {tool_calls} 次｜"
            f"耗时 {elapsed} 秒｜总预算 {budget.get('total')} 元",
            "done",
            iterations=iterations,
            tool_calls=tool_calls,
            cache_hits=cache_hits,
        )
        result: dict[str, Any] = {
            "status": status,
            "itinerary": itinerary,
            "constraints": c,
            "budget": budget,
            "issues": issues,
            "iterations": iterations,
            "tool_calls": tool_calls,
            "cache_hits": cache_hits,
            "elapsed": elapsed,
            "trace": self.state["trace_log"],
            "usage": self.state.get("usage", {}),
        }
        result["markdown"] = render_markdown(result)
        return result


    # ------------------------------------------------------------------ #
    # 两段式：先出大纲（3-5 秒），再复用同一份缓存跑完整规划
    # ------------------------------------------------------------------ #
    OUTLINE_SYSTEM = "你是行程大纲助手。只输出 JSON，不调用工具，不写解释。"

    def run_two_stage(
        self,
        request: str,
        constraints: dict[str, Any],
        on_outline: Callable[[dict[str, Any] | None], None] | None = None,
    ) -> dict[str, Any]:
        """先给大纲回调，再返回完整结果。

        大纲与完整规划共用同一次城市定位和天气/景点预取（self.state），
        所以第二阶段不会再等一遍天气；失败也不阻断，直接按原流程出完整结果。
        两条线并行跑：大纲单独一次轻量请求（约 3 秒），让它和完整规划同时开始，
        终稿不必再等大纲那 3 秒。
        """
        started = time.time()
        c = self._setup(request, constraints)
        outline: dict[str, Any] | None = None
        worker = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        try:
            outline_task = worker.submit(self._build_outline, c, started)
            plan_task = worker.submit(self._plan_loop, c, started)
            try:
                outline = outline_task.result()
            except Exception as exc:  # noqa: BLE001 - 大纲失败不能让整次规划失败
                self._trace("大纲生成失败，直接进入完整规划", "prepare", detail=str(exc))
            self.state["outline_seconds"] = round(time.time() - started, 1)
            if on_outline is not None:
                try:
                    on_outline(outline)
                except Exception:  # noqa: BLE001 - UI 回调异常不影响规划
                    _detail_logger.exception("outline_callback_failed")
            self._check_cancelled()
            result = plan_task.result()
        finally:
            worker.shutdown(wait=False)
        result["outline_seconds"] = self.state.get("outline_seconds")
        return result

    def _build_outline(self, c: dict[str, Any], started: float) -> dict[str, Any] | None:
        days = self._parse_outline(self._outline_reply(c), c)
        if not days:
            days = self._fallback_outline(c)
        if not days:
            return None
        itinerary = {
            "city": c["city"],
            "summary": "AI 已给出每日框架，路况、预算与校验正在后台补全。",
            "days": days,
            "tips": [],
        }
        self._attach_poi_photos(itinerary)
        return {
            "status": "outline",
            "outline": True,
            "itinerary": itinerary,
            "constraints": c,
            "budget": {},
            "issues": [],
            "iterations": 0,
            "tool_calls": self.state.get("tool_call_count", 0),
            "cache_hits": self.state.get("cache_hits", 0),
            "elapsed": round(time.time() - started, 1),
            "trace": list(self.state.get("trace_log") or []),
            "usage": self.state.get("usage", {}),
            "markdown": "",
        }

    def _outline_reply(self, c: dict[str, Any]) -> str:
        """一次不带工具的轻量请求：只要每天点位 + 时间，输出约 150 token。"""
        user = (
            f"{self._prefetch_block(c)}\n\n"
            f"请为「{c['city']}」{c['days']} 天行程只输出大纲 JSON。\n"
            "要求：每天 2 个景点；坐标必须取自上面的候选，不要编造；"
            "只保留 name/start/end/lng/lat 五个字段，不要 note、花费、交通、天气。\n"
            '格式：{"days":[{"day":1,"date":"YYYY-MM-DD","items":['
            '{"name":"景点","start":"09:30","end":"11:30","lng":116.1,"lat":24.3}]}]}'
        )
        try:
            message, usage = self._chat(
                [
                    {"role": "system", "content": self.OUTLINE_SYSTEM},
                    {"role": "user", "content": user},
                ],
                tools=None,
                max_tokens=700,
            )
        except llm.LLMError as exc:
            raise AgentError(str(exc)) from exc
        if usage:
            self.state.setdefault("outline_usage", usage)
        return str(message.get("content") or "")

    @staticmethod
    def _outline_time(value: Any, fallback: str) -> str:
        text = str(value or "")
        match = re.search(r"(\d{1,2})\s*[:：]\s*(\d{2})", text)
        if not match:
            return fallback
        hour, minute = int(match.group(1)), int(match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return fallback
        return f"{hour:02d}:{minute:02d}"

    def _parse_outline(self, text: str, c: dict[str, Any]) -> list[dict[str, Any]]:
        """宽松解析模型大纲；坐标优先用候选清单里的真值，防止模型编坐标。"""
        raw = str(text or "").strip()
        fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.S)
        candidate = fenced.group(1) if fenced else raw
        if "{" in candidate and "}" in candidate:
            candidate = candidate[candidate.find("{") : candidate.rfind("}") + 1]
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            return []

        known: dict[str, tuple[float, float]] = {}
        for items in (self.state.get("prefetch") or {}).get("pois", {}).values():
            for poi in items:
                lng, lat = self._num(poi.get("lng")), self._num(poi.get("lat"))
                if poi.get("name") and lng is not None and lat is not None:
                    known[str(poi["name"])] = (lng, lat)

        start = c.get("start_date")
        try:
            start_date = date.fromisoformat(str(start)) if start else date.today()
        except ValueError:
            start_date = date.today()

        days: list[dict[str, Any]] = []
        for index, raw_day in enumerate((data.get("days") or [])[: int(c["days"])], 1):
            entries = raw_day.get("items") or raw_day.get("pois") or []
            items: list[dict[str, Any]] = []
            for slot, entry in enumerate(entries[:3]):
                name = str(entry.get("name") or "").strip()
                if not name:
                    continue
                lng, lat = known.get(name, (None, None))
                if lng is None:
                    lng, lat = self._num(entry.get("lng")), self._num(entry.get("lat"))
                if lng is None or lat is None:
                    continue
                if not (73 <= lng <= 136 and 3 <= lat <= 54):
                    continue
                fallback_start = "09:30" if slot == 0 else "14:00"
                fallback_end = "11:30" if slot == 0 else "16:00"
                items.append(
                    {
                        "type": "attraction",
                        "name": name,
                        "start": self._outline_time(entry.get("start"), fallback_start),
                        "end": self._outline_time(entry.get("end"), fallback_end),
                        "lng": lng,
                        "lat": lat,
                        "cost": 0,
                        "transport": "walking" if slot == 0 else "driving",
                        "walk_km": 0,
                        "note": "",
                        "open_time": "",
                        "photos": [],
                    }
                )
            if not items:
                continue
            day_date = str(raw_day.get("date") or "")
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_date):
                day_date = (start_date + timedelta(days=index - 1)).isoformat()
            days.append(
                {
                    "day": index,
                    "date": day_date,
                    "weather_note": self._outline_weather(day_date),
                    "items": items,
                }
            )
        return days

    def _outline_weather(self, day_date: str) -> str:
        for row in (self.state.get("prefetch") or {}).get("weather") or []:
            if str(row.get("date")) != day_date:
                continue
            low, high = row.get("min_temp"), row.get("max_temp")
            if low is None or high is None:
                return ""
            tail = "有雨，带伞" if row.get("is_rainy") else "适合户外"
            return f"{float(low):.0f}~{float(high):.0f}℃，{tail}"
        return ""

    def _fallback_outline(self, c: dict[str, Any]) -> list[dict[str, Any]]:
        """模型大纲不可用时，用预取到的真实 POI 直接排一个两段式骨架。"""
        pois: list[dict[str, Any]] = []
        seen: set[str] = set()
        for items in (self.state.get("prefetch") or {}).get("pois", {}).values():
            for poi in items:
                name = str(poi.get("name") or "")
                if not name or name in seen:
                    continue
                if self._num(poi.get("lng")) is None or self._num(poi.get("lat")) is None:
                    continue
                seen.add(name)
                pois.append(poi)
        if not pois:
            return []
        slots = (("09:30", "11:30", "walking"), ("14:00", "16:00", "driving"))
        start = c.get("start_date")
        try:
            start_date = date.fromisoformat(str(start)) if start else date.today()
        except ValueError:
            start_date = date.today()
        days: list[dict[str, Any]] = []
        cursor = 0
        for index in range(int(c["days"])):
            items: list[dict[str, Any]] = []
            for begin, end, transport in slots:
                if cursor >= len(pois):
                    break
                poi = pois[cursor]
                cursor += 1
                items.append(
                    {
                        "type": "attraction",
                        "name": str(poi.get("name")),
                        "start": begin,
                        "end": end,
                        "lng": self._num(poi.get("lng")),
                        "lat": self._num(poi.get("lat")),
                        "cost": poi.get("cost") or 0,
                        "transport": transport,
                        "walk_km": 0,
                        "note": "",
                        "open_time": poi.get("open_time") or "",
                        "photos": [],
                    }
                )
            if not items:
                break
            day_date = (start_date + timedelta(days=index)).isoformat()
            days.append(
                {
                    "day": index + 1,
                    "date": day_date,
                    "weather_note": self._outline_weather(day_date),
                    "items": items,
                }
            )
        return days


# --------------------------------------------------------------------------- #
# 交付层：Markdown 行程单
# --------------------------------------------------------------------------- #
TYPE_LABELS = zh_labels.ITEM_TYPE_LABELS
TRANSPORT_LABELS = zh_labels.TRANSPORT_LABELS


def render_markdown(result: dict[str, Any]) -> str:
    """把结构化行程渲染成可直接导出的 Markdown 行程单。"""
    c = result.get("constraints") or {}
    itinerary = result.get("itinerary") or {}
    budget = result.get("budget") or {}
    days = itinerary.get("days") or []

    lines = [f"# {itinerary.get('city') or c.get('city', '')} {c.get('days', len(days))} 天行程单", ""]
    if itinerary.get("summary"):
        lines += [f"> {itinerary['summary']}", ""]
    lines.append(
        f"- 出发日期：{c.get('start_date', '-')}　行程天数：{len(days)} 天　人数：{c.get('people', 1)} 人"
    )
    lines.append(
        f"- 同行人：{'、'.join(c.get('companions') or []) or '无'}　特殊偏好：{c.get('preferences') or '无'}"
    )
    lines.append(
        f"- 总预算：**{budget.get('total', 0)} 元**（用户上限 {float(c.get('budget') or 0):.0f} 元）"
    )
    lines.append(
        f"- 生成状态：{zh_labels.status(result.get('status'))}　迭代：{result.get('iterations')} 轮　"
        f"工具调用：{result.get('tool_calls')} 次　耗时：{result.get('elapsed')} 秒"
    )
    lines.append("")

    parts = budget.get("breakdown") or {}
    lines += ["## 预算明细", "", "| 项目 | 金额（元） |", "| --- | --- |"]
    for key, value in parts.items():
        lines.append(f"| {zh_labels.budget_item(key)} | {value} |")
    lines += [f"| **合计** | **{budget.get('total', 0)}** |", ""]
    if budget.get("route_note"):
        lines += [f"> {budget['route_note']}", ""]

    for index, day in enumerate(days):
        lines += [f"## 第{day.get('day') or index + 1}天 {day.get('date') or ''}", ""]
        if day.get("weather_note"):
            lines += [f"天气：{day['weather_note']}", ""]
        lines += [
            "| 时间 | 类型 | 安排 | 交通 | 花费（元） | 备注 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for item in day.get("items") or []:
            note = item.get("note") or ""
            if item.get("open_time"):
                note = f"营业 {item['open_time']}　{note}".strip()
            lines.append(
                "| {time} | {type} | {name} | {transport} | {cost} | {note} |".format(
                    time=f"{item.get('start', '')}-{item.get('end', '')}",
                    type=zh_labels.item_type(item.get("type")),
                    name=item.get("name", ""),
                    transport=zh_labels.transport(item.get("transport")),
                    cost=item.get("cost", 0),
                    note=note.replace("|", "/"),
                )
            )
        lines.append("")

    tips = itinerary.get("tips") or []
    if tips:
        lines += ["## 注意事项", ""] + [f"- {tip}" for tip in tips] + [""]

    issues = result.get("issues") or []
    if issues:
        lines += ["## 未解决的校验问题（已达迭代上限）", ""] + [f"- {issue}" for issue in issues] + [""]

    key_lines = [
        str(entry.get("line", ""))
        for entry in result.get("trace") or []
        if zh_labels.is_key_trace(entry) and entry.get("line")
    ]
    tech_lines = [
        zh_labels.describe_technical(entry)
        for entry in result.get("trace") or []
        if zh_labels.is_tech_trace(entry)
    ]
    lines += ["## 执行过程", "", "```text"]
    lines += key_lines[-30:]
    lines += ["```", "", "<details><summary>技术明细（每次工具调用的参数与耗时）</summary>", "", "```text"]
    lines += tech_lines
    lines += [
        "```",
        "",
        "</details>",
        "",
        "---",
        "",
        f"数据来源：{config.LLM_LABEL}（决策）· 高德地图（地理编码 / 地点检索 / 路径规划）· "
        "Open-Meteo（天气）· 预算与耗时由代码计算。",
    ]
    return "\n".join(lines)
