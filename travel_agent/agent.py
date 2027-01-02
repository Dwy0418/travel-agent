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

from . import config, destinations, dining, geo_map, hotel_quality, hotels, llm, long_haul, natural, pricing, profile, recovery, schemas, tools, validator, zh_labels
from .store import prefs as _prefs

#: 技术明细（原始参数、坐标、耗时）只进后台日志文件，不上屏。
_detail_logger = logging.getLogger("travel_agent.detail")


SYSTEM_PROMPT = """你是专业的旅行规划师，严格遵守以下规则：
1. 景点、天气和路程必须调用工具获取，禁止编造；工具没有返回的价格只能明确标为估算或待核实。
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
14. 正餐、住宿、门票由程序查价，未取得价格时填 cost=0 和 cost_basis=unknown，禁止编造金额。
15. 仅在明确跨城出游时，首日与末日要给大交通留时间：首日只排到达后的半天（最多 2 个景点、游览不超过 3 小时），
    末日只排返程前的半天（最多 2 个景点），返程后不再排景点；中间日正常安排。
    跨城去程/回程条目由代码统一生成并标注「估算」，你不要自行添加跨城大交通，也不要编造机票/高铁票价。
16. 出发城市与目的地城市相同（「北京市」与「北京」算同一座城）时，禁止生成任何「去程 / 返程 / 大交通 / 高铁 / 动车 / 机票」
    条目，只排市内地铁 / 公交 / 打车；跨城时 name 必须写成「去程：出发城市→目的地城市」，不得出现「北京市→北京市」这种同城箭头。
17. 不要在 summary / tips 里写「大交通约 X 元」「高铁二等座约 X」这类汇总说明：合计与票价依据由程序渲染，你只负责逐条 items。
18. 工具一轮发完：同一轮可以同时调用多个工具（程序会并行执行），同一天的几段 route、餐厅、酒店一次发出，
    不要一个点一个点分多轮查；上文已给天气与景点候选的，除非确实缺数据，不要再重复搜索。
    目标是「最多 3 轮工具调用 + 1 轮定稿」，用户不接受把时间耗在反复取数上。
19. 用户不应再自行拼凑方案：过夜行程要给具体住宿地点、入住时段和到下一站的交通；
    每天给午餐和晚餐的具体餐厅与用餐时段，过夜时提示次日早餐选择；住宿 cost 要覆盖全部房间，
    重点标明每段怎么走、花多久、钱是实价还是估价。
    用户偏好省钱则优先免费景点、交通方便的低价住宿和少花钱的出行方式；
    用户偏好奢华则优先品质住宿、精致餐饮与舒适交通，不得机械套用经济模板。
    对营业、菜单、房价和票价等未返回的数据明确写待核实，不能假装已订或已验证。
20. 景点、餐厅和酒店名称必须能在地点检索结果中找到。菜名不能当餐厅名，酒店周边散步不能当景点。
    默认过夜数为天数减一；若提到续住、加住，必须有单独住宿条目及对应费用。"""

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
          "cost": 0,
          "cost_basis": "unknown",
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
- cost_basis 只能是 confirmed / estimated / unknown / free。POI 未返回票价时，景点 cost 填 0、cost_basis 填 unknown，不得称免费；
  餐饮和住宿由程序按店名核价，未查到时填 unknown；确有免费依据才填 free。
- open_time 取 POI 的 open_time（未返回填空字符串，不要编造）。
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

# 错题本 + 标准范例：免费小模型每次都在同样的几处漏写（房费 / 餐费 / 车费 / 超时），
# 与其让它反复重排，不如把历次评测的错误清单和一份能过校验的结构样例固化进提示词。
LESSONS_BLOCK = """

【高频错题本（历次评测失败最多的地方，交付前逐条对照，违反任何一条都会被打回重写）】
① 每个过夜日（第 1 天到倒数第 2 天）都要有一条 type=hotel 的住宿条目；最后一天不需要住宿。
② 当天只要有 driving / transit（打车、公交、地铁、自驾、包车），当天就必须有一条 type=transport 且 cost>0 的车费条目并写明金额；只走路不用写。
③ 每天至少一条 type=food 的正餐；正餐必须是 search_poi 查到的真实店名，禁止写「待定 / 自理 / 特色餐厅 / 当地餐厅」这类占位名称。
④ 单日「游览时长 + 交通时长 + 午休 1 小时」不超过 8 小时：交通超过 1.5 小时就少排一个景点，或把每个景点压到 1~1.5 小时。
⑤ 后一项 start 不能早于前一项 end（入住写 "18:00"-"18:30"，不要写 18:00-18:00）。
⑥ 带老人/小孩：单日景点 ≤2 个、12:00-14:00 要有一条 ≥45 分钟的 rest、步行合计不超上限。
⑦ plan_route 返回的 cost_yuan 直接写进当天交通条目的 cost，别留 0。
【标准结构范例（只示范一条过夜日怎么写全，景点/餐厅/酒店必须换成本次工具查到的真实结果）】
{"day":1,"date":"2026-01-01","weather_note":"晴","items":[
{"start":"09:00","end":"10:30","type":"attraction","name":"<真实景点>","lng":116.1,"lat":24.2,"cost":0,"cost_basis":"unknown","indoor":true,"open_time":"09:00-17:00","transport":"driving","walk_km":1.0,"note":""},
{"start":"10:40","end":"11:00","type":"transport","name":"打车：<景点>→<餐厅>","lng":116.1,"lat":24.2,"cost":25,"cost_basis":"estimated","indoor":false,"open_time":"","transport":"driving","walk_km":0,"note":"按路线估算"},
{"start":"11:00","end":"12:10","type":"food","name":"<真实餐厅>","lng":116.1,"lat":24.2,"cost":0,"cost_basis":"unknown","indoor":true,"open_time":"","transport":"walking","walk_km":0,"note":"午餐"},
{"start":"12:10","end":"13:10","type":"rest","name":"回酒店午休","lng":116.1,"lat":24.2,"cost":0,"cost_basis":"free","indoor":true,"open_time":"","transport":"walking","walk_km":0,"note":"午休"},
{"start":"14:00","end":"15:30","type":"attraction","name":"<真实景点>","lng":116.2,"lat":24.3,"cost":0,"cost_basis":"unknown","indoor":false,"open_time":"08:00-18:00","transport":"driving","walk_km":1.2,"note":""},
{"start":"17:40","end":"18:10","type":"hotel","name":"<真实酒店>","lng":116.1,"lat":24.2,"cost":0,"cost_basis":"unknown","indoor":true,"open_time":"","transport":"driving","walk_km":0,"note":"办理入住"}
]}"""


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
                if str(item.get("type") or "") == "transport" and _item_cost(item) <= 0 and not item.get("gateway_action")
            ),
            None,
        )
        if target is not None:
            target["cost"] = round(amount, 1)
            target["note"] = (str(target.get("note") or "") + " · 按路线估算").strip(" ·")
            target.setdefault("cost_basis", "estimated")
            target.setdefault("auto_fixed", True)
        else:
            stops = [
                item
                for item in items
                if item.get("lng") is not None and item.get("lat") is not None
            ]
            ref = stops[-1] if stops else {}
            long_access = any((it.get("route") or {}).get("cross_city_access") for it in items)
            items.append(
                {
                    "start": "",
                    "end": "",
                    "type": "transport",
                    "name": "跨城及市内接驳（估算补差）" if long_access else "市内交通（估算）",
                    "lng": ref.get("lng"),
                    "lat": ref.get("lat"),
                    "cost": round(amount, 1),
                    "cost_basis": "estimated",
                    "indoor": False,
                    "open_time": "",
                    "transport": "driving",
                    "walk_km": 0.0,
                    "note": "跨城及市内接驳按路线估算，已扣除当天已有车费" if long_access else "市内接驳按路线估算",
                    "auto_fixed": True,
                }
            )
        added += 1
    return added


def collect_code_changes(itinerary: dict[str, Any]) -> dict[str, list[str]]:
    """抓出「被代码改过」的条目清单，供结果页如实告诉用户改了什么。

    返回三组人话描述：
    - replaced：条目本身被替换（换点 / 换酒店 / 占位名换成真实店家）
    - adjusted：时间、停留时长、交通方式被代码挪过
    - estimated：金额是估算的（cost_basis=estimated），不是实时报价
    """
    replaced: list[str] = []
    adjusted: list[str] = []
    estimated: list[str] = []
    for index, day in enumerate(itinerary.get("days") or []):
        label = f"第 {index + 1} 天"
        for item in day.get("items") or []:
            name = str(item.get("name") or "").strip() or "未命名条目"
            old = str(item.get("swapped_from") or "").strip()
            if old:
                replaced.append(f"{label}「{name}」替换了「{old}」")
            reasons = [
                text for flag, text in (
                    ("auto_fixed", "金额为程序估算"),
                    ("recovered_sight", "从本次地图结果中补充的景点"),
                    ("time_trimmed", "停留时长被压缩"),
                    ("time_fixed", "时间被挪进营业时段"),
                    ("mode_fixed", "交通方式改为驾车"),
                ) if item.get(flag)
            ]
            if reasons:
                adjusted.append(f"{label}「{name}」：{'、'.join(reasons)}")
            if str(item.get("cost_basis") or "").lower() == "estimated":
                estimated.append(f"{label}「{name}」¥{_item_cost(item):g}（估算）")
    return {"replaced": replaced, "adjusted": adjusted, "estimated": estimated}


def _provided_plan_date(raw):
    """An actual calendar date, not an approximate season or a hidden default."""
    value=(raw or {}).get("start_date")
    if type(value) is date:return value
    if isinstance(value,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",value.strip()):
        try:return date.fromisoformat(value.strip())
        except ValueError:return None
    return None


def date_issue(raw, *, today=None):
    """Pure preflight; never starts paid map, inventory or model calls."""
    today=today or date.today()
    day=_provided_plan_date(raw)
    if (raw or {}).get("reference_date") is True or day is None:
        return "请先确认具体且有效的计划出发日期；如果只确定旅行季节，可选择一个参考日期查看，未确认前不生成正式行程。"
    if day<today:
        return "所选出发日期已经过去，请重新选择实际计划出发日。"
    return ""


def build_constraints(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """把界面/命令行输入整理成结构化用户约束（含默认值）。

    「大致想法」只走 travel_agent.natural 这一套抽取：人数、天数、预算、
    同行人、偏好、避雷、硬需求、美食、风格都在这里统一落成约束字段，
    前端展示与后端规划用的是同一份结果，不存在两套正则各说各话。
    """
    raw = dict(raw or {})
    city = str(raw.get("city") or "").strip()
    if not city:
        raise AgentError("请先填写目的地城市")
    request = str(raw.get("request") or "").strip()
    saved = _prefs()  # 已保存的偏好：只在这次没说到的项上补默认
    # 开启偏好时，把没填写的条件用已存偏好补上；本次原话仍优先。
    if saved.get("enabled"):
        for _k, _sv in (("days", saved.get("days")), ("people", saved.get("people")),
                         ("budget_style", saved.get("budget_style")), ("hotel_style", saved.get("hotel_style")),
                         ("food_style", saved.get("food_style")), ("transport_priority", saved.get("transport_priority")),
                         ("pace", saved.get("pace")), ("must_do", saved.get("must_do")),
                         ("hotel_requirements", saved.get("hotel_requirements")), ("dietary", saved.get("food"))):
            if _sv and not str(raw.get(_k) or "").strip():
                raw[_k] = _sv
        if saved.get("companion") and not raw.get("companions"):
            raw["companions"] = [saved["companion"]]
    nat = natural.extract_all(request)
    from . import budget_intent
    money_report = budget_intent.details(request)
    selected = profile.normalize(raw, text=request)
    trip_needs = profile.resolve_needs(raw,request,saved)
    must_do_nat = natural.extract_all(selected["must_do"])

    # 冲突规则：原话写明的天数 / 人数 / 预算优先于下拉框，与前端填写口径一致。
    # 首页已用自然语言填好控件。用户二次修订控件后，原句不能再覆盖它们。
    if raw.get("confirmed"):
        nat.update(days=None, people=None, budget=None, per_person=None)
    days = int(nat["days"] or raw.get("days") or 1)
    if not 1 <= days <= 10:
        raise AgentError("行程天数需在 1-10 天之间")
    people = max(1, int(nat["people"] or raw.get("people") or 1))
    raw_budget = budget_intent._positive(raw.get("budget"))
    budget = raw_budget or float(profile.suggested_budget(selected["budget_style"],people,days))
    if nat["per_person"] is not None:
        budget=float(nat["per_person"])*people
    elif nat["budget"] is not None:
        budget=float(nat["budget"])
    elif saved.get("enabled") and saved.get("budget") and not raw_budget:
        budget=budget_intent._positive(saved["budget"]) or budget
    budget_reference=bool(budget_intent.issue(raw,request=request))
    if budget<=0:
        budget=float(profile.suggested_budget(selected["budget_style"],people,days))
    budget_hard_cap=budget_intent.hard_cap(raw,money_report,people,budget)
    if budget_hard_cap is not None:budget=min(budget,budget_hard_cap)

    entered_date = _provided_plan_date(raw)
    reference_date = raw.get("reference_date") is True or entered_date is None
    start = entered_date if entered_date is not None else date.today()+timedelta(days=1)


    companions = raw.get("companions") or []
    if isinstance(companions, str):
        companions = [c.strip() for c in companions.replace("，", ",").split(",") if c.strip()]
    companions = _merge_tags(companions, nat["companions"])

    preferences = str(raw.get("preferences") or "").strip()
    for tag in nat["preferences"]:
        if tag not in preferences:
            preferences = f"{preferences}、{tag}" if preferences else tag
    # 偏好里勾了「少走路」而这次没提节奏，就按少走路补上；这次说了以这次为准
    if saved.get("enabled") and saved.get("walk") and not any(
        word in request for word in ("少走路", "多逛", "多玩", "赶", "密集")
    ) and "少走路/休闲游" not in preferences:
        preferences = f"{preferences}、少走路/休闲游" if preferences else "少走路/休闲游"

    avoid = _merge_tags(raw.get("avoid"), nat["avoid"])
    hard = _merge_tags(raw.get("hard"), nat["hard"])
    if "无障碍" in hard:
        trip_needs["strict_accessibility"] = True
    if trip_needs["strict_accessibility"] and "无障碍" not in hard:
        hard.append("无障碍")
    foods = _merge_tags(_merge_tags(raw.get("foods"), nat["foods"]), must_do_nat["foods"])
    styles = _merge_tags(_merge_tags(raw.get("styles"), nat["styles"]), must_do_nat["styles"])

    elder = "带老人" in companions
    child = "带小孩" in companions
    relaxed = "少走路/休闲游" in preferences or selected["pace"] == "轻松慢游"
    indoor = "室内为主" in preferences
    slow_pace = elder or child or relaxed or selected["pace"] == "轻松慢游"

    from . import trip_scope
    scope = trip_scope.details(raw, parsed=nat)
    mode = scope["transport_mode"]
    origin = scope["origin"]

    local_self_drive = bool(raw.get("local_self_drive") or scope["local_drive_intent"] or (not config.is_overseas(city) and (any(w in request for w in ("当地租车","租车自驾","自驾环线","自驾游")) or ("自驾" in request and "环线" in request))))
    roadtrip_days=raw.get("roadtrip_days") or []
    route_regions=list(dict.fromkeys(str(x).strip() for x in (raw.get("route_regions") or []) if str(x).strip()))
    hotel_requirements=str(raw.get("hotel_requirements") or profile.infer(request).get("hotel_requirements") or "").strip()[:100]
    if not hotel_requirements and ("酒店" in request or "住宿" in request) and any(x in request for x in ("干净","卫生","新一点","新开业","新装修")):
        hotel_requirements="优先近期新开业或翻新、公开卫生口碑好、环境舒适；自驾优先停车方便"
    target_budget=float(raw.get("budget_target") or budget)
    rental_cap=tools._to_float(raw.get("rental_daily_cap")) or 0
    flight_cap=tools._to_float(raw.get("flight_budget_cap")) or 0
    extra_cap=tools._to_float(raw.get("roadtrip_extra_cap")) or 0
    # A scoped, season-aware default roadbook for the user's northern Xinjiang loop.
    # The compiler still resolves actual map venues, prices, photos and routes.
    if local_self_drive and "北疆" in request and "环线" in request and "乌鲁木齐" in city and days==8 and 5<=start.month<=9 and not roadtrip_days and not selected["must_do"]:
        from . import roadtrip_sources
        roadtrip_days=roadtrip_sources.north_loop_spine()
        route_regions=["布尔津县","克拉玛依市","博乐市","奎屯市"]
        selected["must_do"]="喀纳斯湖边观景台、禾木风景区、五彩滩、世界魔鬼城、赛里木湖"
        hotel_requirements=hotel_requirements or "优先干净、环境舒适、停车方便的酒店"
        rental_cap=rental_cap or round(min(350,max(200,budget*.1375/days)))
        extra_cap=extra_cap or 200
        if mode=="flight" and "深圳" in origin:flight_cap=flight_cap or round(budget*.325/100)*100
        if not raw.get("confirmed") and not raw.get("budget_target") and budget_intent.flexible(money_report,target_budget,people):
            budget=round(budget*1.05)
            if budget_hard_cap is not None:budget=min(budget,budget_hard_cap)
    return {
        "origin": origin,
        "local_only": scope["local_only"],
        "scope_reference": scope["scope_reference"],
        "transport_reference": scope["transport_reference"],
        "city": city,
        "days": days,
        "people": people,
        "transport_mode": mode,
        "transport_label": long_haul.mode_label(mode),
        "local_self_drive": local_self_drive,
        "roadtrip_days": roadtrip_days,
        "route_regions": route_regions,
        "rental_daily_cap": rental_cap,
        "flight_budget_cap": flight_cap,
        "flight_reference_only": raw.get("flight_reference_only") is True,
        "budget_target": target_budget,
        "roadtrip_extra_cap": extra_cap,
        "rooms": max(1, int(raw.get("rooms") or (people + 1) // 2)),
        "hotel_requirements": hotel_requirements,
        "budget": budget,
        "budget_hard_cap": budget_hard_cap,
        "budget_reference": budget_reference,
        "companions": companions,
        "preferences": preferences,
        "start_date": start.isoformat(),
        "reference_date": reference_date,
        **trip_needs,
        "daily_hours": min(10 if local_self_drive else config.DAILY_HOURS, trip_needs["max_daily_hours"])
            if trip_needs["max_daily_hours"] else (10 if local_self_drive else config.DAILY_HOURS),
        "food_per_person_per_day": tools._to_float(raw.get("food_per_person_per_day")),
        "confirmed_hotel": raw.get("confirmed_hotel") is True,
        "confirmed_hotel_name": str(raw.get("confirmed_hotel_name") or "").strip() if raw.get("confirmed_hotel") is True else "",
        "confirmed_hotel_address": str(raw.get("confirmed_hotel_address") or "").strip() if raw.get("confirmed_hotel") is True else "",
        "confirmed_hotel_nightly": raw.get("confirmed_hotel_nightly") if raw.get("confirmed_hotel") is True else None,
        "self_arranged_meals": raw.get("self_arranged_meals") is True,
        "self_meal_budget_pp_day": tools._to_float(raw.get("self_meal_budget_pp_day")),
        "hotel_per_night": tools._to_float(raw.get("hotel_per_night")),
        **selected,
        "budget_custom": bool(raw.get("budget_custom") or nat["budget"] or nat["per_person"]),
        "budget_conflict": bool(
            (raw.get("budget_custom") or nat["budget"] or nat["per_person"])
            and selected["budget_style"] in ("舒适优先", "品质奢华")
            and budget < profile.suggested_budget(selected["budget_style"], people, days) * .6
        ),
        "complete_meals": bool(raw.get("confirmed") or raw.get("complete_meals")),
        "request": request,
        "visit_targets": destinations.extract(request, selected["must_do"], city, explicit_only=bool(local_self_drive and selected["must_do"])),
        # 约束提取的落地口径：validator 与提示词共用，避免各说各话。
        "elder": elder,
        "child": child,
        "relaxed": relaxed,
        "indoor": indoor,
        "slow_pace": slow_pace,
        "max_attractions": 2 if slow_pace else config.MAX_ATTRACTIONS_PER_DAY,
        "dwell_hours": 4 if slow_pace else 5,
        "rest_required": bool(slow_pace or trip_needs["min_rest_minutes"]),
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
        # 到离时间：只有用户填了返程才参与「最晚离开」计算，没填就是未知，不猜。
        "arrive_time": str(raw.get("arrive_time") or "").strip(),
        "return_time": _clock_text(raw.get("return_time")),
        "station_buffer": _minutes_value(raw.get("station_buffer"), 60),
        "transfer_minutes": _minutes_value(raw.get("transfer_minutes"), None),
    }


def _clock_text(value: Any) -> str:
    """把 17:00 / 17：00 / 17 点 归一成 HH:MM；认不出就留空。"""
    text = str(value or "").strip().replace("：", ":")
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*点?", text)
    if not match:
        return ""
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return ""
    return f"{hour:02d}:{minute:02d}"


def _minutes_value(value: Any, default: int | None) -> int | None:
    try:
        return max(0, int(float(value))) if value is not None and value != "" else default
    except (TypeError, ValueError):
        return default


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


def _unsupported_local_transit(itinerary: dict[str, Any]) -> bool:
    """The OSM adapter cannot verify transit lines, stops, travel times or fares."""
    for day in itinerary.get("days") or []:
        for item in day.get("items") or []:
            if str(item.get("transport") or "") == "transit":
                return True
            if str(item.get("type") or "") == "transport":
                description = f"{item.get('name') or ''} {item.get('note') or ''}"
                if any(word in description for word in ("公交", "地铁", "换乘", "乘坐")):
                    return True
    return False


def _osm_only(c: dict[str, Any]) -> bool:
    """当前只有 OSM 一种地图服务：没有公交线路数据，市内只能步行/驾车。

    海外不算：海外走 Transitous（真实班次）+ Geoapify，公交路线可以核实，
    查不到班次时由路线层降级并标注估算。
    """
    return config.map_provider() == "osm" and not config.is_overseas(str(c.get("city") or ""))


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
        f"- 消费档次：{c.get('budget_style', '均衡性价比')}；住宿：{c.get('hotel_style', '交通方便')}；"
        f"餐饮：{c.get('food_style', '本地特色')}；市内交通：{c.get('transport_priority', '少折腾')}；"
        f"节奏：{c.get('pace', '适中')}",
        f"- 每日可用时长：{c['daily_hours']:.0f} 小时"+("（含自驾、观光、吃饭及途中休息；驾驶不超过8小时，每2小时安全休息）" if c.get("local_self_drive") else "（09:00-18:00）"),
        f"- 大交通：{long_haul.mode_label(c.get('transport_mode'))}。首日扣除大交通后只排半天"
        "（最多 2 个景点、游览不超过 3 小时），末日返程前只排半天（最多 2 个景点）；"
        "去程/回程条目由代码统一生成，你不要自行添加跨城大交通，也不要写机票/高铁票价",
    ]
    if not c.get("origin") or _same_city_name(c.get("origin"), c.get("city")):
        lines[-1] = "- 只规划市内交通，首末日都按整天安排，不计往返大交通费用。"
    if c.get("flight_reference_only") and not c.get("local_self_drive"):
        from . import flight_sources
        from . import validator as flight_validator
        legs=flight_sources.roundtrip(c)
        if legs:
            arrive=flight_validator.fmt_hm(min(1439,flight_validator.parse_hm(legs[0]["arrive"])+95))
            leave=flight_validator.fmt_hm(max(0,flight_validator.parse_hm(legs[1]["depart"])-180))
            lines.append(f"- 普通飞机旅客参考时序：公开航线示例 {legs[0]['arrive']} 落地、{legs[1]['depart']} 返程起飞；首日城市内第一站建议不早于 {arrive}，末日城市内最后一站建议不晚于 {leave} 结束，留出行李、真实路线和机场值机缓冲。实际地图路线及最终硬校验由代码完成；不要生成自行猜测的机场、火车站或跨城行程。优先完整独立的可核实景点，不把同一场馆的内部展厅另排成一天的独立景点。")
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
    if c.get("self_arranged_meals"):
        lines.append("- 用户明确自行安排餐食：只预留午餐、晚餐时间（type=rest，名称写午餐·自行安排或晚餐·自行安排），不要推荐餐厅、菜品或编造食物安全承诺；预算由程序按确认的日人均额度预留。")
    if c.get("dietary") and not c.get("self_arranged_meals"):
        lines.append(f"- 饮食要求：{c['dietary']}；餐厅菜单无法从地点搜索核实时，必须标注待确认并提供可替换选择")
    lines.append(f"- 住宿需要 {c['rooms']} 间房，程序按入住日期查询，缺价时请勿猜测")
    if c.get("origin") and not _same_city_name(c.get("origin"), c.get("city")):
        lines.append(
            f"- 跨城出行共需 {max(0, int(c['days']) - 1)} 晚住宿：每一晚（含到达当晚、即使傍晚才到）都要写一条 hotel 条目并计房费，返程日不需要住宿，首晚不得漏写"
        )
    if int(c["days"]) == 1:
        lines.append("- 本次为一日行程，没有过夜住宿；不安排或询价新增酒店。用户明确指定、已经固定的地点或预约仍需保留，不重复计房费。")
    elif c.get("hotel_requirements"):
        lines.append(f"- 住宿硬要求：{c['hotel_requirements']}；地图无法验证设施时标注待向酒店确认，不得声称已核实")
    if c.get("local_self_drive"):
        lines.append("- 当地采用租车自驾，远程大交通仍然按已选飞机。连续路线按前晚住宿至下一站真实驾车接驳，普通公路不安排公交/出租车；喀纳斯、禾木夏季通常禁止社会车辆入核心区，私家车分别停贾登峪/禾木游客服务中心停车场，购买门票及区间车，往返接驳安排至少90分钟和候车缓冲，住景区内要换乘运送行李，不写自驾开入村庄。不要来回折返、不要强塞景点；先保证住宿和驾驶安全。")
        if c.get("rental_daily_cap"):
            lines.append(f"- 租车及基础保险按全程每天 {c['rental_daily_cap']:g} 元预算预留，代码单独计入；不要重复写车租金或把出租车费用当作自驾花费。")
    if c.get("visit_targets"):
        lines.append("- 用户点名的去处（不得无声省略）：" + "、".join(t["name"] for t in c["visit_targets"]) + "；跨城单独安排并核实交通。")
        lines.append("- 按地理片区聚合路线：同一片区连排，不在不同方向反复折返；到达日与返程日只安排交通节点附近短活动，跨城日减少站数并留足实际接驳。")
    if c.get("must_do"):
        lines.append(f"- 一定要安排：{c['must_do']}；若无法查到真实地点，明确说明未满足，不要杜撰")
    if c.get("budget_conflict"):
        lines.append("- 消费档次与明确预算有冲突：预算上限优先；在上限内尽量保留用户看重的品质，做不到的项目要如实说明")
    if c.get("max_walk_km"):
        lines.append(f"- 单日步行估算总上限 {c['max_walk_km']:g} 公里（含园内步行及已查点间步行）；"
                     "不得通过缩改数字假装达标，路线不足则减少非必去点或明示无法证明。")
    if c.get("min_rest_minutes"):
        lines.append(f"- 必须在 11:30–14:30 窗口留下实际休息至少 {c['min_rest_minutes']} 分钟，type=rest；餐食不抵扣独立休息需求。")
    if c.get("max_daily_hours"):
        lines.append(f"- 用户确认单日活动上限 {c['daily_hours']:g} 小时；不包括睡眠，包含餐饮、游览、接驳。首站至最后一项活动的时间跨度不得超过上限；短日可推迟第一站、提前晚餐至16:00之后或减少景点。")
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
            "- 极限压缩（必须执行）：住宿改青旅/床位或该城市最便宜的选项，市内交通以可查证的低价方式和步行为主，"
            "餐饮按人均 30 元/天以内，只安排免费或低价景点；每一项仍要写清单次花费"
        )
    if _osm_only(c):
        lines.append(
            "- 当前地图仅能核实步行与驾车路线，没有公交/地铁线路数据。市内交通只安排 walking 或 driving；"
            "不得把直线距离估算写成公交线路、站名、票价或确切车程。短距离优先步行，远距离驾车费用标估算。"
        )
    elif config.is_overseas(str(c.get("city") or "")):
        lines.append(
            "- 市内公共交通（地铁/公交/城铁）可以安排：路线与班次由代码用当地公开时刻表核实，"
            "transit 条目的车程以查到的结果为准。查不到班次的路段代码会自动改标注为估算，"
            "你不得自行编造线路号、站名或票价；当地票价一律写「车费待核」。"
        )
    if config.is_overseas(str(c.get("city") or "")):
        lines.append(
            "- 海外目的地：景点/餐饮/酒店名称一律照抄地图返回的原名（可能是日文、泰文、英文等），不要自行翻译或编造；"
            "待查的价格一律标 unknown，程序负责查询和换算。"
        )
    if c.get("return_time"):
        buffer = c.get("station_buffer")
        transfer = c.get("transfer_minutes")
        tail = f"- 末日返程：{c['return_time']}"
        if buffer is not None:
            tail += f"，需提前 {buffer} 分钟到站"
        if transfer is not None:
            tail += f"，最后一站到车站约 {transfer} 分钟"
        lines.append(
            tail + "；末日的景点必须在离开时刻前结束，返程班次不得改动，"
            "如果时间不够就少排一站或缩短停留"
        )
    if c.get("arrive_time"):
        lines.append(f"- 首日到达：{c['arrive_time']} 之后才开始安排市内项目")
    return "\n".join(lines)


class TravelAgent:
    """带自纠错闭环的旅行规划 Agent（手写循环，不依赖任何 Agent 框架）。"""

    def __init__(
        self,
        trace_callback: Callable[[dict[str, Any]], None] | None = None,
        chat: Callable[..., tuple[dict[str, Any], dict[str, Any]]] = llm.chat,
        cancelled: Callable[[], bool] | None = None,
        publication: bool = False,
    ) -> None:
        self.publication = publication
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
        """Attach only exact-name, nearby-coordinate photo sources (not same-name branches)."""
        gallery={}
        for result in (self.state.get("tool_results_cache") or {}).values():
            if not isinstance(result,dict): continue
            for poi in result.get("pois") or []:
                if isinstance(poi,dict) and poi.get("name") and poi.get("photos"):
                    gallery.setdefault(str(poi["name"]).strip().casefold(),[]).append(poi)
        for day in itinerary.get("days") or []:
            for item in day.get("items") or []:
                candidates=gallery.get(str(item.get("name") or "").strip().casefold(),[])
                matched=[]
                for poi in candidates:
                    try:
                        dist=tools.haversine_m(float(item["lng"]),float(item["lat"]),float(poi["lng"]),float(poi["lat"]))
                    except (KeyError,TypeError,ValueError): continue
                    if dist<=500: matched.append((dist,poi))
                if matched:
                    _,poi=min(matched,key=lambda row:row[0])
                    item["photos"]=list(dict.fromkeys(str(u) for u in poi["photos"] if u))[:4]
                    if poi.get("query_city"): item["query_city"]=poi["query_city"]

    def _annotate_cost_basis(self, itinerary: dict[str, Any]) -> None:
        """Keep unknown tickets out of the 'free' bucket and mark unsourced prices."""
        pois = [poi for result in (self.state.get("tool_results_cache") or {}).values()
                if isinstance(result, dict) for poi in (result.get("pois") or [])
                if isinstance(poi, dict)]
        for day in itinerary.get("days") or []:
            for item in day.get("items") or []:
                kind = str(item.get("type") or "")
                if kind not in ("attraction", "food", "hotel", "transport"):
                    continue
                if item.get("priced_by_agent"):
                    continue
                cost = _item_cost(item)
                def same_place(poi: dict[str, Any]) -> bool:
                    if not poi.get("name") or str(poi["name"]) not in str(item.get("name") or ""):
                        return False
                    try:
                        return (abs(float(poi["lng"]) - float(item["lng"])) < .001
                                and abs(float(poi["lat"]) - float(item["lat"])) < .001)
                    except (KeyError, TypeError, ValueError):
                        return False

                source = next((poi for poi in pois if same_place(poi)), None)
                if kind == "attraction":
                    if cost <= 0 and (source is None or source.get("cost") is None):
                        item["cost_basis"] = "unknown"
                    elif cost > 0 and (source is None or source.get("cost") is None):
                        item["cost_basis"] = "estimated"
                elif kind in ("food", "hotel") and cost > 0:
                    item["cost_basis"] = "estimated" if source is None or source.get("cost") is None else (item.get("cost_basis") or "estimated")
                elif kind == "transport" and cost > 0:
                    item["cost_basis"] = item.get("cost_basis") or "estimated"

    def _unverified_venues(self, itinerary: dict[str, Any]) -> list[str]:
        """Check that named places were returned by a map search in this run."""
        known = {
            str(poi.get("name") or "").strip()
            for result in (self.state.get("tool_results_cache") or {}).values()
            if isinstance(result, dict)
            for poi in result.get("pois") or []
            if isinstance(poi, dict) and poi.get("name")
        }
        missing: list[str] = []
        for day in itinerary.get("days") or []:
            for item in day.get("items") or []:
                if item.get("type") not in ("attraction", "food", "meal", "hotel"):
                    continue
                name = str(item.get("name") or "").strip()
                if not any(
                    name == place or name.startswith(place + " ") or name.startswith(place + "（")
                    for place in known
                ) and name not in missing:
                    missing.append(name or "未命名地点")
        return missing

    def _poi_candidates(self) -> list[tuple[str, dict[str, Any]]]:
        """收集本次运行 search_poi 查到的全部真实地点（带来源关键词），供代码兜底换点用。"""
        out: list[tuple[str, dict[str, Any]]] = []
        seen: set[tuple[str, str]] = set()
        if fixed:=self.state.get("confirmed_hotel_poi"):
            out.append(("酒店",fixed))
            seen.add(("酒店",str(fixed["name"])))
        for key, result in list((self.state.get("tool_results_cache") or {}).items()):
            if not str(key).startswith("search_poi:") or not isinstance(result, dict) or not result.get("success"):
                continue
            try:
                keyword = str(json.loads(str(key).split(":", 1)[1]).get("keyword") or "")
            except (json.JSONDecodeError, IndexError, AttributeError):
                keyword = ""
            for poi in result.get("pois") or []:
                if not isinstance(poi, dict) or not geo_map.visitor_candidate(poi):
                    continue
                name = str(poi.get("name") or "").strip()
                if not name or (keyword, name) in seen or poi.get("lng") is None or poi.get("lat") is None:
                    continue
                seen.add((keyword, name))
                out.append((keyword, poi))
        return out

    def _attraction_pool(self) -> list[dict[str, Any]]:
        """本次检索到的真实景点候选（排除餐饮、住宿类地点）。"""
        pool = [
            poi for keyword, poi in self._poi_candidates()
            if keyword not in ("美食", "酒店")
            and not re.match(r"^(?:h[oô]tel|hostel|motel)\s+(?!de ville\b)",poi["name"],re.I)
            and not any(w in str(poi.get("type") or "").lower() for w in
                        ("餐饮", "住宿", "酒店", "宾馆", "旅馆", "民宿", "catering", "restaurant", "accommodation", "hotel"))
        ]
        if self.publication:
            c=self.state.get("user_constraints") or {}
            if c and not c.get("edit_day"):
                from . import place_sources
                eligible=[p for p in pool if place_sources.price(p,c["city"],c.get("start_date")) or p.get("fee")=="no" or p.get("charge") or any(t.get("kind")=="sight" and destinations.matches(t,p) for t in c.get("visit_targets") or [])]
                cross=bool(c.get("origin") and not _same_city_name(c["origin"],c["city"]))
                needed=max(1,int(c.get("days") or 1)-(2 if cross else 0))
                if len({p["name"] for p in eligible})>=needed and all(any(destinations.matches(t,p) for p in eligible) for t in c.get("visit_targets") or []):
                    if "publication_photos" in self.state:
                        from . import publication_inventory
                        pics=[p for p in eligible if publication_inventory.key(p) in self.state["publication_photos"]]
                        if len({p["name"] for p in pics})>=needed and all(any(destinations.matches(t,p) for p in pics) for t in c.get("visit_targets") or []):return pics
                    return eligible
        return pool

    #: 换点排序先按直线距离截前几个候选再查真实路线，避免为一个换点打出一串路线请求
    ROUTE_RANK_LIMIT = 3
    #: 每次规划最多为「换点排序」新查多少段路线；超出就按直线距离退化，不让排序拖慢出稿
    ROUTE_RANK_BUDGET = 12

    def _route_minutes(
        self, origin: tuple[Any, Any], dest: tuple[Any, Any], mode: str = "driving"
    ) -> float | None:
        """两点之间的真实路线耗时（分钟），用于换点排序。

        先命中工具缓存（同一段路只请求一次），没有再调 plan_route；查不到返回 None，
        调用方按直线距离退化——路线接口抖动不能让换点卡住或报错。
        """
        if any(self._num(value) is None for value in (*origin, *dest)):
            return None
        if float(origin[0]) == 0 or float(origin[1]) == 0 or float(dest[0]) == 0 or float(dest[1]) == 0:
            # 0 坐标是「没有坐标」的占位值，拿去查路线只会得到跨洲的离谱耗时
            return None
        pair = ((float(origin[0]), float(origin[1])), (float(dest[0]), float(dest[1])))
        with self._lock:
            route = self._cached_route(mode, pair[0], pair[1])
            if route is None:
                if int(self.state.get("route_rank_calls") or 0) >= self.ROUTE_RANK_BUDGET:
                    return None
                self.state["route_rank_calls"] = int(self.state.get("route_rank_calls") or 0) + 1
        if route is None:
            try:
                route = self._validate_router(
                    "plan_route",
                    {
                        "origin_lng": pair[0][0],
                        "origin_lat": pair[0][1],
                        "dest_lng": pair[1][0],
                        "dest_lat": pair[1][1],
                        "mode": mode,
                    },
                )
            except Exception:  # noqa: BLE001 - 路线失败按直线距离兜底
                return None
        if not isinstance(route, dict) or not route.get("success"):
            return None
        seconds = self._num(route.get("duration_sec"))
        if seconds is None or seconds <= 0:
            return None
        return float(seconds) / 60.0

    def _pick_by_route(
        self, ref: tuple[Any, Any], candidates: list[dict[str, Any]], mode: str = "driving"
    ) -> dict[str, Any] | None:
        """按「到参考点的真实路线耗时」挑最近的候选点（不再只看直线距离）。

        先用直线距离截前 ROUTE_RANK_LIMIT 个（路线请求量与候选池大小脱钩），
        再查真实路线排序；路线查不到的候选按直线距离排在后面。
        """
        usable = [p for p in candidates if p.get("lng") is not None and p.get("lat") is not None]
        if not usable:
            return None
        ref_ok = all(self._num(value) not in (None, 0) for value in ref)
        if not ref_ok:
            # 没有有效参考点（坐标缺失 / 0 占位）就不排序，按候选池顺序取第一个
            return usable[0]

        def straight(poi: dict[str, Any]) -> float:
            return tools.haversine_m(float(ref[0]), float(ref[1]), float(poi["lng"]), float(poi["lat"]))

        best: dict[str, Any] | None = None
        best_key: tuple[float, float] | None = None
        shortlist = sorted(usable, key=straight)[: max(1, self.ROUTE_RANK_LIMIT)]
        points = list(dict.fromkeys((float(p["lng"]), float(p["lat"])) for p in shortlist))
        def duration(point):
            return self._route_minutes(ref, point, mode)

        remaining = self.ROUTE_RANK_BUDGET - int(self.state.get("route_rank_calls") or 0)
        if 1 < len(points) <= remaining:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(points))) as pool:
                times = dict(zip(points, pool.map(duration, points)))
        else:
            # 额度不足时按原顺序优先查近处，避免并发抢占最后几个名额。
            times = {point: duration(point) for point in points}
        for poi in shortlist:
            minutes = times[(float(poi["lng"]), float(poi["lat"]))]
            key = (0.0, minutes) if minutes is not None else (1.0, straight(poi) / 1000.0)
            if best_key is None or key < best_key:
                best, best_key = poi, key
        return best

    def _swap_for_weather(self, itinerary: dict[str, Any], c: dict[str, Any]) -> int:
        """雨天排了户外 / 室内占比不够 / 带宠物排了室内时，用本次检索到的真实候选替换（不编造）。"""
        attrs_pool = self._attraction_pool()
        if not attrs_pool:
            return 0
        indoor_pool = [p for p in attrs_pool if validator.is_indoor(p)]
        outdoor_pool = [p for p in attrs_pool if not validator.is_indoor(p)]
        days = itinerary.get("days") or []
        used = {
            str(it.get("name") or "").strip()
            for d in days for it in (d.get("items") or [])
            if it.get("type") in ("attraction", "food", "hotel")
        }
        weather = {
            str(d.get("date")): d
            for d in ((self.state.get("prefetch") or {}).get("weather") or [])
            if isinstance(d, dict) and d.get("date")
        }
        if not weather:
            weather = validator.weather_map(itinerary, c, self._validate_router)

        def swap(item: dict[str, Any], reason: str, pool: list[dict[str, Any]]) -> bool:
            if validator.required_place(item, c):
                return False
            free = [p for p in pool if str(p.get("name") or "").strip() not in used]
            if not free:
                return False
            poi = self._pick_by_route((item.get("lng"), item.get("lat")), free)
            if poi is None:
                return False
            name = str(poi.get("name") or "").strip()
            if not name:
                return False
            old = str(item.get("name") or "")
            item["name"] = name
            item["lng"], item["lat"] = poi.get("lng"), poi.get("lat")
            item["indoor"] = validator.is_indoor(poi)
            item["open_time"] = str(poi.get("open_time") or "")
            cost = poi.get("cost")
            if isinstance(cost, (int, float)) and cost > 0:
                item["cost"], item["cost_basis"] = float(cost), "confirmed"
            else:
                item["cost"], item["cost_basis"] = 0, "unknown"
            item["note"] = reason
            item["address"] = poi.get("address") or ""
            item["query_city"] = poi.get("query_city")
            item["walk_km"] = config.WALK_KM_PER_ATTRACTION
            item["needs_booking"] = False
            item["swapped_from"] = old
            used.add(name)
            return True

        swapped = 0
        if indoor_pool:
            for index, day in enumerate(days):
                current = validator.day_date(day, c, index)
                info = weather.get(current.isoformat()) if current else None
                if not info or info.get("is_outdoor_ok") is not False:
                    continue
                for item in day.get("items") or []:
                    if item.get("type") == "attraction" and not validator.is_indoor(item):
                        if swap(item, "雨天改室内候选", indoor_pool):
                            swapped += 1
        if c.get("indoor") and indoor_pool:
            attrs = [it for d in days for it in (d.get("items") or []) if it.get("type") == "attraction"]
            indoor_count = sum(1 for it in attrs if validator.is_indoor(it))
            for item in attrs:
                if len(attrs) < 2 or indoor_count * 2 >= len(attrs):
                    break
                if not validator.is_indoor(item) and swap(item, "室内偏好改室内候选", indoor_pool):
                    swapped += 1
                    indoor_count += 1
        if c.get("pet") and outdoor_pool:
            for day in days:
                for item in day.get("items") or []:
                    if item.get("type") == "attraction" and validator.is_indoor(item):
                        if swap(item, "带宠物改户外候选", outdoor_pool):
                            swapped += 1
        return swapped

    def _indoor_shortfall(self, itinerary: dict[str, Any], c: dict[str, Any]) -> str | None:
        """室内偏好在本次候选池里根本满足不了时，返回给用户看的说明。

        只有「池子里的室内点位确实不够补」才返回；池子够、只是模型没排时返回 None，
        让校验照常打回重排。用途是避免模型对一条物理上做不到的约束空转到迭代上限
        （实测 E01：博物馆整组候选丢失后，4 个景点凑不出 2 个室内，10 轮也过不了）。
        """
        if not c.get("indoor"):
            return None
        attrs = [
            item
            for day in itinerary.get("days") or []
            for item in (day.get("items") or [])
            if item.get("type") == "attraction"
        ]
        if len(attrs) < 2:
            return None
        need = (len(attrs) + 1) // 2  # 与 validator 的「室内至少占一半」同口径
        indoor_count = sum(1 for item in attrs if validator.is_indoor(item))
        if indoor_count >= need:
            return None
        indoor_pool = [poi for poi in self._attraction_pool() if validator.is_indoor(poi)]
        if not indoor_pool:
            return None  # 一个室内候选都没有：多半是检索失败，仍让模型自己再搜
        used = {
            str(item.get("name") or "").strip()
            for day in itinerary.get("days") or []
            for item in (day.get("items") or [])
            if item.get("type") in ("attraction", "food", "hotel")
        }
        spare = [poi for poi in indoor_pool if str(poi.get("name") or "").strip() not in used]
        if len(spare) >= need - indoor_count:
            return None  # 还有足够室内候选可换，交给换点/模型继续处理
        names = list(dict.fromkeys(str(poi.get("name") or "").strip() for poi in indoor_pool))
        return (
            f"本次只核实到 {len(names)} 个室内点位（{'、'.join(names[:3])}），"
            f"不足以凑满 {len(attrs)} 个景点里的一半室内，其余按当地可核实的户外点位安排。"
        )

    def _replace_duplicate_attractions(self, itinerary: dict[str, Any]) -> int:
        """同一景点跨天重复、而当天只剩这一个景点没法删时，换成检索到的其他真实候选。"""
        pool = self._attraction_pool()
        if not pool:
            return 0
        days = itinerary.get("days") or []
        used = {
            str(it.get("name") or "").strip()
            for d in days for it in (d.get("items") or [])
            if it.get("type") in ("attraction", "food", "hotel")
        }
        def point(row):
            if row.get("lng") is None or row.get("lat") is None:
                return None
            return (round(float(row["lng"]), 6), round(float(row["lat"]), 6))
        used_points = {point(x) for d in days for x in d.get("items", []) if point(x)}
        seen_points = set()
        seen: set[str] = set()
        replaced = 0
        for day in days:
            items = day.get("items") or []
            attrs = [it for it in items if it.get("type") == "attraction"]
            stops = [it for it in items if it.get("lng") is not None and it.get("lat") is not None]
            ref_lng = sum(float(it["lng"]) for it in stops) / len(stops) if stops else 0.0
            ref_lat = sum(float(it["lat"]) for it in stops) / len(stops) if stops else 0.0
            for item in attrs:
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                key = point(item)
                if name not in seen and (key is None or key not in seen_points):
                    seen.add(name)
                    if key:
                        seen_points.add(key)
                    continue
                if item.get("reserved") or item.get("locked") or validator.required_place(item, self.state.get("user_constraints") or {}):
                    continue
                free = [p for p in pool if str(p.get("name") or "").strip() not in used
                        and point(p) not in used_points]
                if not free:
                    continue
                poi = self._pick_by_route((ref_lng, ref_lat), free)
                if poi is None:
                    continue
                new_name = str(poi.get("name") or "").strip()
                item["name"] = new_name
                item["lng"], item["lat"] = poi.get("lng"), poi.get("lat")
                item["query_city"]=poi.get("query_city")
                item["indoor"] = validator.is_indoor(poi)
                item["open_time"] = str(poi.get("open_time") or "")
                cost = poi.get("cost")
                if isinstance(cost, (int, float)) and cost > 0:
                    item["cost"], item["cost_basis"] = float(cost), "confirmed"
                else:
                    item["cost"], item["cost_basis"] = 0, "unknown"
                item["note"] = "重复景点改为检索到的其他候选"
                item["address"] = poi.get("address") or ""
                item["walk_km"] = config.WALK_KM_PER_ATTRACTION
                used.add(new_name)
                used_points.add(point(poi))
                seen_points.add(point(poi))
                seen.add(new_name)
                replaced += 1
        return replaced

    def _select_venues(self, itinerary: dict[str, Any], c: dict[str, Any]) -> list[str]:
        """按地图类别核验店名和坐标，缺项时按邻近站点和偏好选择真实店家。"""
        pools = {"food": [], "hotel": [], "attraction": self._attraction_pool()}
        for keyword, poi in self._poi_candidates():
            category = str(poi.get("type") or "").lower()
            if any(t in category for t in ("酒店", "住宿", "宾馆", "民宿", "hotel", "accommodation", "hostel")):
                pools["hotel"].append(poi)
            elif any(t in category for t in ("餐饮", "餐厅", "美食", "小吃", "restaurant", "catering")):
                if dining.main_meal_venue(poi):
                    pools["food"].append(poi)
            elif not category and keyword in ("酒店", "美食"):
                if keyword == "酒店" or dining.main_meal_venue(poi):
                    pools["hotel" if keyword == "酒店" else "food"].append(poi)
        days = itinerary.get("days") or []
        issues = []
        used = set()
        from . import self_meals
        if c.get("self_arranged_meals"):
            try:self_meals.ensure(itinerary,c)
            except ValueError as exc:raise AgentError(str(exc)) from exc
        priced_food = []
        if c.get("complete_meals") and not c.get("self_arranged_meals") and c.get("city") and c.get("people") and c.get("rooms") and not c.get("edit_day"):
            options = sorted(pools["food"],key=lambda p: not bool(p.get("website") or p.get("menu") or p.get("cost")))
            priced_food = pricing.priced_restaurants(options[:12],c,self.state.setdefault("price_cache",{}))
        reserved_sights = {it.get("name") for d in days for it in d.get("items", [])
                           if it.get("type") == "attraction" and it.get("name")}
        reserved_sights.update(p["name"] for p in pools["attraction"] if p.get("requested") in reserved_sights)
        hotel = None
        for index, day in enumerate(days):
            items = day.setdefault("items", [])
            if c.get("edit_day") and index + 1 != c["edit_day"]:
                continue
            if index == len(days)-1:
                # A day trip and the final arrival/departure day need no newly invented room night.
                # Explicit user-selected or fixed items must still be protected.
                items[:] = [x for x in items if x.get("type") != "hotel" or x.get("reserved") or x.get("locked") or validator.required_place(x,c)]
            # A model may put a hotel in the morning as the departure point.
            # On a cross-city arrival day schedule the overnight stay after visits.
            if index == 0 and len(days) > 1 and c.get("origin") and not _same_city_name(c["origin"], c["city"]):
                for stay in items:
                    if stay.get("type") == "hotel" and not (stay.get("reserved") or stay.get("locked")) and (validator.parse_hm(stay.get("start")) or 0) < 12*60:
                        slot = validator._free_slot([x for x in items if x is not stay], 30, (19*60+30, 23*60))
                        if slot[0]:
                            stay["start"], stay["end"] = slot
            # A short active day should not be forced into the normal 18:00 dinner slot.
            dinner_start = "16:00" if c.get("max_daily_hours") and c["daily_hours"] <= 7.5 else "18:00"
            dinner_end = "17:00" if dinner_start == "16:00" else "19:00"
            for kind, start, end in (("food", "12:00", "13:00"), ("food", dinner_start, dinner_end),
                                     ("hotel", "19:30", "20:00")):
                dinner = kind == "food" and start == dinner_start
                if kind == "hotel" and index == len(days) - 1:
                    continue
                if kind == "food" and (itinerary.get("_roadtrip_compiled") or c.get("self_arranged_meals")):continue
                if kind == "food" and not c.get("complete_meals") and dinner:
                    continue
                if kind == "food" and index == len(days) - 1 and c.get("return_time"):
                    if validator.parse_hm(c["return_time"]) <= validator.parse_hm(end):
                        continue
                matches = [it for it in items if it.get("type") == kind and
                           (kind == "hotel" or ((validator.parse_hm(it.get("start")) or 0) >= 960) == dinner)]
                if matches:
                    continue
                if kind == "food":
                    rest = next((it for it in items if it.get("type") == "rest" and
                                 "午餐" in str(it.get("name")) and start == "12:00" and not c.get("min_rest_minutes")), None)
                    if rest:
                        rest.update(type="food", name="", cost=0)
                        continue
                start, end = validator._free_slot(items, 30 if kind == "hotel" else 60,
                                                  (validator.parse_hm(start), validator.parse_hm(start) + 60))
                if not start:
                    issues.append(f"第{index + 1}天没有可用的{kind}时段")
                    continue
                items.append(dict(type=kind, start=start, end=end, name="", cost=0))
            items.sort(key=lambda it: validator.parse_hm(it.get("start")) or 1440)
            for item in items:
                kind = item.get("type")
                if kind not in pools:
                    continue
                name = str(item.get("name") or "").strip()
                pool = pools[kind]
                if kind=="hotel" and c.get("confirmed_hotel"):
                    fixed=self.state.get("confirmed_hotel_poi")
                    if not fixed:raise AgentError("已订酒店未完成地图门店核对。")
                    if (item.get("locked") or item.get("reserved")) and name and name!=fixed["name"]:
                        raise AgentError("既有固定酒店与本人确认的已订酒店冲突，不擅自替换。")
                    pool=[fixed]
                    name=fixed["name"]
                    item.update(name=name,locked=True)
                if self.publication and kind=="hotel" and not validator.required_place(item,c) and (quality_req:=hotel_quality.requirements(c)):
                    from . import roadtrip_sources
                    pool=[p for p in pool if hotel_quality.satisfies(roadtrip_sources.match(p),quality_req)]
                if kind in ("food","hotel") and self.publication and day.get("_publication_region") and not itinerary.get("_roadtrip_compiled"):
                    region=day.get("_publication_stay_region") if kind=="hotel" else day.get("_publication_region")
                    same=[p for p in pool if _same_city_name(p.get("query_city") or c["city"], region)]
                    if same or (region and kind=="hotel" and c.get("local_self_drive") and not validator.required_place(item,c)):
                        pool=same
                if kind=="hotel" and self.publication and not validator.required_place(item,c):
                    from . import publication_inventory
                    rates=self.state.get("publication_hotel_rates") or {}
                    offered=publication_inventory.dated_hotels(pool,rates,day.get("date") or c.get("start_date"))
                    if offered: pool=offered
                if kind in ("food","hotel") and self.publication and "publication_photos" in self.state and not validator.required_place(item,c):
                    from . import publication_inventory
                    photos=self.state["publication_photos"]
                    eligible=[p for p in pool if publication_inventory.key(p) in photos and (kind=="hotel" or publication_inventory.key(p) in self.state.get("publication_food_rates",{}))]
                    if eligible:pool=eligible
                if kind in ("food", "attraction") and not validator.required_place(item, c):
                    current = validator.day_date(day, c, index)
                    pool = [p for p in pool if current.weekday() not in validator.closed_weekdays(p.get("open_time") or "")]
                match = next((p for p in pool if name == p["name"] or (name and name == p.get("requested")) or name.startswith(p["name"] + "（")
                              or name.startswith(p["name"] + " ")), None)
                if self.publication and kind=="food" and not match and name and not dining.main_meal_venue(item):
                    if item.get("locked") or item.get("reserved") or name in str(c.get("request") or ""):
                        issues.append(f"指定或已固定的「{name}」不具备正餐资格；保留该要求，请将其作为单独茶歇或选择有正餐依据的门店。")
                        continue
                if kind == "attraction" and not match:
                    if validator.required_place(item, c):
                        continue
                    pool = [p for p in pool if p["name"] not in used | reserved_sights and
                            (not c.get("indoor") or validator.is_indoor(p))]
                nearby_sights = [it for it in items if it.get("type") == "attraction" and it.get("lng") is not None and it.get("lat") is not None]
                planned_daytrip=bool(self.publication and kind=="hotel" and day.get("_publication_stay_region") and day.get("_publication_stay_region")!=day.get("_publication_region") and match)
                if kind in ("food", "hotel") and nearby_sights and not validator.required_place(item, c) and not planned_daytrip:
                    anchor = min(nearby_sights, key=lambda it: abs((validator.parse_hm(it.get("start")) or 0)
                                 - (validator.parse_hm(item.get("start")) or 0)))
                    def local_to_anchor(p):
                        return tools.haversine_m(anchor["lng"], anchor["lat"], p["lng"], p["lat"]) <= 25000
                    local = [p for p in pool if local_to_anchor(p)]
                    if local:
                        pool = local
                        if not match or not local_to_anchor(match):
                            match = None
                    elif self.publication and pool:
                        if kind=="hotel" and c.get("local_self_drive"):
                            # An arbitrary distant hotel is not local accommodation.
                            pool=[p for p in pool if anchor.get("query_city") and
                                  _same_city_name(p.get("query_city"),anchor["query_city"])]
                            if not pool:
                                for key in ("lng","lat","address","query_city"):
                                    item.pop(key,None)
                                issues.append(f"第{index+1}晚缺少{anchor.get('query_city') or anchor.get('name')}附近住宿，不能用异地门店替代")
                                continue
                            if match not in pool:match=None
                        def dist(p): return tools.haversine_m(anchor["lng"],anchor["lat"],p["lng"],p["lat"])
                        threshold=min(map(dist,pool))+5000
                        pool=[p for p in pool if dist(p)<=threshold]
                        if match not in pool: match=None
                if kind == "hotel" and hotel and hotel in pool and not validator.required_place(item, c):
                    if not nearby_sights or all(tools.haversine_m(it["lng"], it["lat"], hotel["lng"], hotel["lat"]) <= 25000 for it in nearby_sights):
                        match = hotel
                if (kind == "food" and match and priced_food and match not in priced_food
                        and any(p in priced_food for p in pool)
                        and not validator.required_place(item,c) and not item.get("locked")):
                    match = None
                if kind == "food" and match and match["name"] in used:
                    match = None
                already_quoted=False
                if self.publication and kind=="hotel" and match:
                    from . import publication_inventory
                    already_quoted=(day.get("date") or c.get("start_date")) in (self.state.get("publication_hotel_rates") or {}).get(publication_inventory.key(match),{})
                if kind == "hotel" and match and not c.get("confirmed_hotel") and not already_quoted and (self.publication or not match.get("hotel_key")) and (self.publication or not c.get("hotel_requirements")) and not validator.required_place(item, c):
                    # 已核实酒店目录中的同区附近酒店报价可作为替代；原店无价不能套用别家价格。
                    quote_constraints = dict(c, start_date=day.get("date") or c.get("start_date"))
                    quoted = pricing.compare_hotels(pool, match, quote_constraints, self.state.setdefault("price_cache", {}))
                    if quoted:
                        match = quoted
                if not match:
                    candidates = [p for p in pool if p["name"] not in used] or pool
                    if kind == "food":
                        begin, finish = validator.parse_hm(item.get("start")), validator.parse_hm(item.get("end"))
                        current = validator.day_date(day, c, index)
                        def serving(p):
                            hours = p.get("open_time") or ""
                            windows = validator.opening_windows(hours)
                            return (not current or current.weekday() not in validator.closed_weekdays(hours)) and (
                                not windows or (begin is not None and finish is not None
                                                and any(a <= begin and finish <= b for a, b in windows)))
                        candidates = [p for p in candidates if serving(p)]
                    if kind == "food" and priced_food:
                        offered = [p for p in candidates if p in priced_food]
                        if offered:
                            candidates = offered
                    if not candidates and kind == "food":
                        candidates = [p for p in pool if serving(p)]
                    if not candidates:
                        if kind=="hotel" and self.publication and c.get("local_self_drive"):
                            for key in ("lng","lat","address","query_city"):
                                item.pop(key,None)
                        issues.append(f"第{index + 1}天缺少可核实的{'酒店' if kind == 'hotel' else '餐厅' if kind == 'food' else '景点'}")
                        continue
                    neighbors = [it for it in items if it.get("type") == "attraction" and
                                 it.get("lng") is not None and it.get("lat") is not None]
                    ref = min(neighbors, key=lambda it: abs((validator.parse_hm(it.get("start")) or 0)
                              - (validator.parse_hm(item.get("start")) or 0)), default=c)
                    def rank(p):
                        text = str(p["name"]) + str(p.get("type") or "") + str(p.get("cuisine") or "")
                        preferences = c.get("foods", []) if kind == "food" else []
                        if kind == "hotel":
                            preferences = {"品质酒店": ("国际", "万豪", "希尔顿", "Marriott", "Hilton", "Grand"),
                                           "省钱实用": ("经济", "快捷", "青年", "hostel", "旅馆"),
                                           "特色民宿": ("民宿", "客栈", "guest_house")}.get(c.get("hotel_style"), ())
                        distance = tools.haversine_m(ref["lng"], ref["lat"], p["lng"], p["lat"]) if ref.get("lng") is not None else 0
                        source = (p.get("hotel_key") if kind == "hotel" else
                                  (p.get("menu") or p.get("website") or p.get("cost")) if kind == "food" else None)
                        price_penalty=0
                        if self.publication and kind=="food":
                            from . import publication_inventory
                            price=self.state.get("publication_food_rates",{}).get(publication_inventory.key(p))
                            if price is not None:price_penalty=35*price
                            if c.get("food_style")=="本地特色" and not any(t in text for t in preferences) and any(t in text for t in ("华莱士","麦当劳","肯德基","汉堡","披萨")):
                                price_penalty+=12000
                        return (not any(w in text for w in preferences), not bool(p.get("address")),
                                distance + (0 if source else 800)+price_penalty)
                    if kind == "hotel" and c.get("city") and not config.is_overseas(c["city"]):
                        # Directory-only coordinates can point to a city centroid instead of the hotel.
                        located = [p for p in candidates if p.get("address") and p.get("address") not in (c["city"],p.get("query_city"))]
                        if located:
                            candidates = located
                    if kind == "hotel" and not c.get("confirmed_hotel") and not c.get("hotel_requirements") and c.get("hotel_style") in (None, "", "交通方便", "省钱实用"):
                        match = pricing.compare_hotels(candidates, ref, dict(c, start_date=day.get("date") or c.get("start_date")), self.state.setdefault("price_cache", {}))
                    if not match:
                        match = min(candidates, key=rank)
                changed = name != match["name"]
                item.update(name=match["name"], lng=match["lng"], lat=match["lat"],
                            address=match.get("address") or "", open_time=match.get("open_time") or "")
                if match.get("query_city"):
                    item["query_city"] = match["query_city"]
                item["coordinate_system"] = "WGS-84" if config.is_overseas(c.get("city", "")) else "GCJ-02"
                used.add(match["name"])
                if kind == "attraction":
                    if changed or item.get("indoor") is None:
                        item.update(note="根据地图候选调整" if changed else "", walk_km=config.WALK_KM_PER_ATTRACTION,
                                    indoor=validator.is_indoor(match), cost=match.get("cost") or 0,
                                    cost_basis="confirmed" if match.get("cost") else "unknown", needs_booking=False)
                    continue
                if kind == "hotel":
                    hotel = match
                    if c.get("confirmed_hotel"):
                        item.update(confirmed_stay_map_provider=match.get("confirmed_stay_map_provider"),locked=True)
                if changed or not _item_cost(item):
                    item["cost"] = 0
                    item["note"] = "办理入住" if kind == "hotel" else ("午餐" if validator.parse_hm(item["start"]) < 960 else "晚餐")
                if kind == "food":
                    item["venue_type"] = match.get("type") or ""
                    if match.get("cuisine"):
                        item["cuisine"] = match["cuisine"]
                item["cost_basis"] = "estimated"
                item["indoor"] = True
                item["walk_km"] = 0
                item.setdefault("transport", "driving")
        return issues

    PLACEHOLDER_PLACE_WORDS = (
        "待定", "待核实", "待安排", "待确认", "自行安排", "自理", "敬请",
        "推荐餐厅", "特色餐厅", "当地餐厅", "当地特色", "美食街", "美食广场",
        "小吃街", "灵活安排", "自由用餐", "自由觅食", "自由活动", "自由时间", "自由安排",
    )

    def _replace_placeholder_venues(self, itinerary: dict[str, Any]) -> int:
        """景点/酒店/餐厅写成「待定」「自由活动」这类占位名时，用本次检索到的真实同类地点替换。"""
        cands = self._poi_candidates()
        days = itinerary.get("days") or []
        used = {
            str(it.get("name") or "").strip()
            for d in days for it in (d.get("items") or [])
            if it.get("type") in ("attraction", "food", "hotel")
        }
        replaced = 0
        for day in days:
            items = day.get("items") or []
            stops = [it for it in items if it.get("lng") is not None and it.get("lat") is not None]
            ref_lng = sum(float(it["lng"]) for it in stops) / len(stops) if stops else 0.0
            ref_lat = sum(float(it["lat"]) for it in stops) / len(stops) if stops else 0.0
            for item in items:
                kind = str(item.get("type") or "")
                if kind not in ("hotel", "food", "meal", "attraction"):
                    continue
                name = str(item.get("name") or "").strip()
                if not name or not any(word in name for word in self.PLACEHOLDER_PLACE_WORDS):
                    continue
                if kind == "hotel":
                    pool = [
                        poi for keyword, poi in cands
                        if ("酒店" in keyword or "住宿" in keyword
                            or any(w in str(poi.get("type") or "") for w in ("住宿", "酒店", "宾馆", "旅馆", "民宿")))
                    ]
                elif kind in ("food", "meal"):
                    pool = [
                        poi for keyword, poi in cands
                        if dining.main_meal_venue(poi) and ("美食" in keyword
                            or any(w in str(poi.get("type") or "") for w in ("餐饮", "餐厅", "美食", "小吃")))
                    ]
                else:
                    pool = [
                        poi for keyword, poi in cands
                        if keyword not in ("美食", "酒店")
                        and not any(w in str(poi.get("type") or "") for w in ("餐饮", "住宿", "酒店", "宾馆", "旅馆", "民宿"))
                    ]
                free = [p for p in pool if str(p.get("name") or "").strip() not in used]
                if not free:
                    continue
                poi = self._pick_by_route((ref_lng, ref_lat), free)
                if poi is None:
                    continue
                new_name = str(poi.get("name") or "").strip()
                item["name"] = new_name
                item["lng"], item["lat"] = poi.get("lng"), poi.get("lat")
                tip = {
                    "hotel": "占位名改为检索到的真实酒店",
                    "food": "占位名改为检索到的真实餐厅",
                    "meal": "占位名改为检索到的真实餐厅",
                }.get(kind, "占位名改为检索到的真实景点")
                if kind == "attraction":
                    item["indoor"] = validator.is_indoor(poi)
                    item["open_time"] = str(poi.get("open_time") or "")
                    cost = poi.get("cost")
                    if isinstance(cost, (int, float)) and cost > 0:
                        item["cost"], item["cost_basis"] = float(cost), "confirmed"
                    else:
                        item["cost"], item["cost_basis"] = 0, "unknown"
                note = str(item.get("note") or "").strip()
                item["note"] = (note + f" · {tip}").strip(" ·") if note else tip
                used.add(new_name)
                replaced += 1
        return replaced

    def _normalize_publication_venues(self,plan,c):
        if not self.publication: return
        from . import destinations, place_sources
        candidates=self._poi_candidates()
        def category(keyword,p):
            desc=str(p.get("type") or "").lower()
            if any(x in desc for x in ("酒店","宾馆","民宿","住宿","旅馆","hotel","accommodation","hostel")) or keyword.split("·")[-1]=="酒店": return "hotel"
            if any(x in desc for x in ("餐饮","餐厅","美食","restaurant","catering","小吃")) or keyword.split("·")[-1]=="美食": return "food"
            return "attraction"
        for day in plan.get("days") or []:
            for it in day.get("items") or []:
                if it.get("type") not in ("food","hotel","attraction") or it.get("locked") or it.get("reserved"): continue
                match=next(((k,p) for k,p in candidates if p.get("name")==it.get("name")),None)
                if match is None:
                    # Only a unique actual POI with matching geographic prefix.
                    name=str(it.get("name") or "")
                    if "·" in name:
                        region, exact=name.split("·",1)
                        qualified={(p.get("name"),p.get("lng"),p.get("lat")):(k,p)
                                   for k,p in candidates
                                   if p.get("name")==exact.strip()
                                   and p.get("query_city")
                                   and _same_city_name(p["query_city"],region.strip())}
                        if len(qualified)==1:
                            match=next(iter(qualified.values()))
                if match:
                    k,p=match
                    it.update(name=p["name"],type=category(k,p),lng=p["lng"],lat=p["lat"],query_city=p.get("query_city") or c["city"])
                    if it["type"]=="food": it["venue_type"]=p.get("type") or ""
    @staticmethod
    def _publication_repair_draft(plan):
        """Keep the verified draft in repair context without images or provider payloads."""
        days=[]
        for day in plan.get("days") or []:
            items=[]
            for item in day.get("items") or []:
                if item.get("type")=="transport" and (not item.get("start") or not item.get("end")):continue
                row={k:item[k] for k in ("type","name","start","end","transport") if k in item}
                if item.get("price_pending") or item.get("cost_basis")=="unknown":
                    row["verified_price"]="unavailable"
                elif item.get("cost") is not None: row["verified_price"]=item["cost"]
                if item.get("route_minutes") is not None: row["route_minutes"]=item["route_minutes"]
                if item.get("_required_city_representative") or item.get("locked") or item.get("reserved"):
                    row["required"]=True
                items.append(row)
            days.append({"day":day.get("day"),"items":items})
        return json.dumps({"days":days},ensure_ascii=False,separators=(",",":"))

    def _mark_required_cities(self,plan,c):
        if not self.publication: return
        from . import destinations, place_sources
        visits=[(d,it) for d in plan.get("days") or [] for it in d.get("items") or [] if it.get("type")=="attraction"]
        for _,it in visits: it.pop("_required_city_representative",None)
        for target in c.get("visit_targets") or []:
            if target.get("kind")!="city":continue
            matches=[(d,it) for d,it in visits if destinations.matches(target,it)]
            if matches:
                _,it=min(matches,key=lambda row:(not bool(place_sources.price(row[1],c["city"],row[0].get("date"))),row[0].get("day") or 0))
                it["_required_city_representative"]=True

    def _prefer_priced_sights(self,plan,c):
        """Replace optional unpriced sights with real same-region publicly priced candidates."""
        if not self.publication or c.get("edit_day"): return 0
        from . import place_sources, destinations
        pool=self._attraction_pool()
        days=plan.get("days") or []
        used={it.get("name") for day in days for it in day.get("items") or [] if it.get("type")=="attraction"}
        def known(it,when):
            return bool(place_sources.price(it,c["city"],when) or it.get("fee")=="no" or it.get("charge"))
        def protected(it):
            if it.get("locked") or it.get("reserved") or str(it.get("name") or "") in c.get("request",""): return True
            return any(t.get("kind")=="sight" and destinations.matches(t,it) for t in c.get("visit_targets") or [])
        changed=0
        for day in days:
            when=day.get("date")
            for it in list(day.get("items") or []):
                if it.get("type")!="attraction" or protected(it): continue
                selected=next((p for p in pool if p.get("name")==it.get("name") and p.get("lng")==it.get("lng") and p.get("lat")==it.get("lat")),it)
                if known(selected,when): continue
                region=selected.get("query_city") or it.get("query_city") or c["city"]
                try:
                    candidates=[p for p in pool if p["name"] not in used and _same_city_name(p.get("query_city") or c["city"],region) and known(p,when)
                                and tools.haversine_m(float(it["lng"]),float(it["lat"]),float(p["lng"]),float(p["lat"]))<=12000]
                except (ValueError,TypeError,KeyError):continue
                if not candidates: continue
                candidate=min(candidates,key=lambda p:(not bool(place_sources.match(p,c["city"])),not bool(p.get("photos")),tools.haversine_m(it["lng"],it["lat"],p["lng"],p["lat"])))
                it.update(name=candidate["name"],lng=candidate["lng"],lat=candidate["lat"],query_city=candidate.get("query_city") or region,address=candidate.get("address") or "",open_time=candidate.get("open_time") or "",mode="",cost=0,cost_basis="unknown",note="同片区有公开票价的真实候选")
                used.add(candidate["name"]);changed+=1
        return changed

    def _hotel_pool(self) -> list[dict[str, Any]]:
        """本次检索到的真实酒店候选（带坐标，可直接换点）。"""
        return [
            poi for keyword, poi in self._poi_candidates()
            if keyword == "酒店"
            or any(w in str(poi.get("type") or "") for w in ("住宿", "酒店", "宾馆", "旅馆", "民宿"))
        ]

    def _swap_far_hotel(self, itinerary: dict[str, Any], c: dict[str, Any]) -> list[str]:
        """最后一个景点到当晚住宿超过 25 公里时，就近换成检索到的真实酒店。

        只改当晚这一条住宿（不动景点、不动顺序），换店后金额清零交给报价/估算环节重算；
        返回给用户看的提示，空列表表示没有需要兜底的晚上。
        """
        pool = self._hotel_pool()
        if not pool:
            return []
        days = itinerary.get("days") or []
        notices: list[str] = []
        used = {
            str(it.get("name") or "").strip()
            for day in days for it in (day.get("items") or [])
            if it.get("type") == "hotel"
        }
        for index, day in enumerate(days):
            if index >= len(days) - 1:
                continue
            items = day.get("items") or []
            hotel = next((it for it in reversed(items)
                          if it.get("type") == "hotel"
                          and it.get("lng") is not None and it.get("lat") is not None), None)
            last_attr = next((it for it in reversed(items)
                              if it.get("type") == "attraction"
                              and it.get("lng") is not None and it.get("lat") is not None), None)
            if hotel is None or last_attr is None:
                continue
            far = tools.haversine_m(
                float(last_attr["lng"]), float(last_attr["lat"]),
                float(hotel["lng"]), float(hotel["lat"]),
            ) / 1000.0
            if far <= validator.DAILY_CLOSING_MAX_KM:
                continue
            if self.publication:
                from . import publication_inventory
                if (day.get("date") or c.get("start_date")) in (self.state.get("publication_hotel_rates") or {}).get(publication_inventory.key(hotel),{}):
                    # Keep a priced hotel, then judge actual return travel in route validation.
                    continue
            day_pool=pool
            if self.publication:
                from . import publication_inventory
                day_pool=publication_inventory.dated_hotels(pool,self.state.get("publication_hotel_rates") or {},day.get("date") or c.get("start_date"))
                if not day_pool: continue
            candidates = [
                p for p in day_pool
                if p.get("lng") is not None and p.get("lat") is not None
                and str(p.get("name") or "").strip() not in used
            ] or day_pool
            ref = (last_attr["lng"], last_attr["lat"])
            nearest = self._pick_by_route(ref, candidates)
            if nearest is None:
                continue
            near = tools.haversine_m(
                float(last_attr["lng"]), float(last_attr["lat"]),
                float(nearest["lng"]), float(nearest["lat"]),
            ) / 1000.0
            # 真实路线耗时明显更短才换：直线近了但绕路更久的情况不值得让用户搬酒店
            near_min = self._route_minutes(ref, (nearest["lng"], nearest["lat"]))
            far_min = self._route_minutes(ref, (hotel["lng"], hotel["lat"]))
            quicker = near_min is not None and far_min is not None and near_min < far_min - 2
            if not quicker and near >= far - 1:
                continue
            old = str(hotel.get("name") or "住宿").strip()
            name = str(nearest.get("name") or "").strip()
            if not name:
                continue
            hotel.update(
                name=name,
                lng=nearest.get("lng"),
                lat=nearest.get("lat"),
                address=str(nearest.get("address") or ""),
                open_time=str(nearest.get("open_time") or ""),
                swapped_from=old,
            )
            hotel["cost"], hotel["cost_basis"] = 0, "unknown"
            travel = f"、车程约 {far_min:.0f} 分钟" if far_min is not None else ""
            tip = f"末站到店 {far:.0f} 公里过远{travel}，就近换到「{name}」（约 {near:.1f} 公里）"
            note = str(hotel.get("note") or "").strip()
            hotel["note"] = f"{note} · {tip}".strip(" ·") if note else tip
            used.discard(old)
            used.add(name)
            notices.append(f"第 {index + 1} 天{tip}")
        return notices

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
            return {"success": False, "error": "天气接口暂不可用，天气待核实，请为室外活动保留备选"}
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

        if name == "plan_route":
            # 海外行程坐标是 WGS-84，只交给全球路线服务
            valid = dict(valid)
            valid["overseas"] = config.is_overseas(self._city())
            # 明确要求跨城，且至少一个端点来自目标城市的真实检索结果，
            # 才允许较长驾车/公交路线通过体检。市内错误坐标仍按旧阈值拦截。
            c = self.state.get("user_constraints") or {}
            target_cities = {t["city"] for t in c.get("visit_targets") or []
                             if not _same_city_name(t["city"], c.get("city", ""))}
            target_cities.update(c.get("route_regions") or [])
            if target_cities and not valid["overseas"]:
                points = [(valid.get("origin_lng"), valid.get("origin_lat")),
                          (valid.get("dest_lng"), valid.get("dest_lat"))]
                if any(p.get("query_city") in target_cities and any(
                    all(v is not None for v in (*pt, p.get("lng"), p.get("lat"))) and
                    tools.haversine_m(*pt, p["lng"], p["lat"]) < 250 for pt in points)
                       for _, p in self._poi_candidates()):
                    valid["allow_intercity"] = True
                    if c.get("local_self_drive") and valid.get("mode")=="driving": valid["allow_roadtrip"]=True
        cache: dict[str, Any] = self.state.setdefault("tool_results_cache", {})
        cache_key = f"{name}:{json.dumps(valid, sort_keys=True, ensure_ascii=False)}"
        failures = self.state.setdefault("route_failures", {})
        if name != "estimate_budget" and cache_key in cache and (
                name != "plan_route" or cache[cache_key].get("success") or failures.get(cache_key, 0) >= 2):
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
        if name == "plan_route" and not result.get("success"):
            failures[cache_key] = failures.get(cache_key, 0) + 1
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
        for key, value in cache.copy().items():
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

        逐天判断：已经有收费交通条目的那天不重复算，只给漏写车费的日期补算。
        按天累计写入 state["leg_by_day"]，供兜底逻辑把车费落回对应日期的明细条目。
        """
        paid_days = {
            day_index
            for day_index, day in enumerate(itinerary.get("days") or [])
            for item in (day.get("items") or [])
            if item.get("type") == "transport" and (self._num(item.get("cost")) or 0) > 0
            and not item.get("gateway_action")
            and not (self.publication and item.get("long_haul"))
        }
        total = 0.0
        notes: list[str] = []
        by_day: dict[int, float] = {}
        pairs: list[
            tuple[int, dict[str, Any], dict[str, Any], str, tuple[Any, Any], tuple[Any, Any]]
        ] = []
        previous_hotel = None
        cross_day = set()
        overnight_indices=set()
        from . import overnight_access
        travel_constraints = self.state.get("user_constraints") or {}
        from . import walk_evidence
        no_car=self.publication and walk_evidence.car_forbidden(travel_constraints)
        only_walk=self.publication and walk_evidence.walking_only(travel_constraints)
        for day_index, day in enumerate(itinerary.get("days") or []):
            stops = [
                item
                for item in (day.get("items") or [])
                if (item.get("type") in ("attraction", "food", "hotel") or item.get("roadtrip_anchor"))
                and self._num(item.get("lng")) is not None
                and self._num(item.get("lat")) is not None
            ]
            if stops and travel_constraints.get("visit_targets"):
                # 从前一晚酒店去次日首站；没有前晚酒店时，首日市内从目的地中心估计。
                anchor = previous_hotel
                if day_index == 0 and not anchor and (not travel_constraints.get("origin")
                        or _same_city_name(travel_constraints["origin"], travel_constraints["city"])):
                    if travel_constraints.get("lng") is not None:
                        anchor = {"name": travel_constraints["city"] + "出发点", "lng": travel_constraints["lng"], "lat": travel_constraints["lat"]}
                first = stops[0]
                if anchor and tools.haversine_m(anchor["lng"], anchor["lat"], first["lng"], first["lat"]) > 25000 and not (day_index and travel_constraints.get("_overnight_access_v1") and overnight_access.anchors({"items":[anchor]},day,travel_constraints)):
                    cross_day.add(len(pairs))
                    intercity_mode="driving" if travel_constraints.get("local_self_drive") else "transit" if self.publication else "driving"
                    pairs.append((day_index, dict(anchor, end="07:00"), first, intercity_mode,
                                  (anchor["lng"], anchor["lat"]), (first["lng"], first["lat"])))
            if day_index and stops and previous_hotel and travel_constraints.get("_overnight_access_v1") and not any(pairs[j][0]==day_index for j in cross_day):
                anchor_pair=overnight_access.anchors({"items":[previous_hotel]},day,travel_constraints)
                if anchor_pair:
                    a,z=anchor_pair
                    if a.get("lng") is not None and a.get("lat") is not None and z.get("lng") is not None and z.get("lat") is not None:
                        overnight_mode=z.get("transport") if z.get("transport") in ("walking","driving","transit") else "driving"
                        if only_walk:overnight_mode="walking"
                        elif no_car and overnight_mode=="driving":overnight_mode="transit"
                        overnight_indices.add(len(pairs));pairs.append((day_index,dict(a,end="00:00"),z,overnight_mode,(self._num(a["lng"]),self._num(a["lat"])),(self._num(z["lng"]),self._num(z["lat"]))))
            previous_hotel=next((it for it in reversed(stops) if it.get("type")=="hotel"),None)
            for prev, cur in zip(stops, stops[1:]):
                mode = cur.get("transport")
                mode = mode if mode in ("driving", "walking", "transit", "bicycle") else "driving"
                if travel_constraints.get("local_self_drive") and mode!="walking":
                    mode="driving"
                elif only_walk:mode="walking"
                elif no_car and mode=="driving":mode="transit"
                origin = (self._num(prev.get("lng")), self._num(prev.get("lat")))
                dest = (self._num(cur.get("lng")), self._num(cur.get("lat")))
                pairs.append((day_index, prev, cur, mode, origin, dest))

        from . import roadtrip_sources
        scenic_indices={i for i,(_,prev,cur,mode,origin,dest) in enumerate(pairs)
                        if travel_constraints.get("local_self_drive") and (roadtrip_sources.scenic_zone(prev) or roadtrip_sources.scenic_zone(cur))}
        route_cache=self.state.setdefault("scenic_roadtrip_routes",{})
        routes: list[dict[str, Any] | None] = [
            route_cache.get((prev.get("name"),cur.get("name"),origin,dest)) if i in scenic_indices else self._cached_route(mode, origin, dest)
            for i,(_, prev,cur,mode, origin, dest) in enumerate(pairs)
        ]
        missing = [(idx, pair) for idx, pair in enumerate(pairs) if not (routes[idx] or {}).get("success")]
        if missing:
            def fetch(item: tuple[int, tuple[Any, ...]]) -> tuple[int, dict[str, Any]]:
                idx, (_, prev, cur, mode, origin, dest) = item
                if idx in scenic_indices:
                    def route_part(a,b,m):
                        return tools.plan_route(a["lng"],a["lat"],b["lng"],b["lat"],mode=m,allow_intercity=True,allow_roadtrip=True)
                    r=roadtrip_sources.scenic_route(prev,cur,tools.search_poi,route_part)
                    if r and r.get("success"):
                        route_cache[(prev.get("name"),cur.get("name"),origin,dest)]=r
                    return idx,r or {"success":False,"error":"景区接驳失败"}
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
                if self.publication and mode=="transit" and not result.get("success") and not no_car:
                    result=self._validate_router("plan_route",{"origin_lng":origin[0],"origin_lat":origin[1],"dest_lng":dest[0],"dest_lat":dest[1],"mode":"driving"})
                return idx, result

            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(missing))) as pool:
                for idx, route in pool.map(fetch, missing):
                    routes[idx] = route

        if self.publication and not travel_constraints.get("local_self_drive"):
            from . import publication_routes
            options=[]
            fast_days={pairs[idx][0] for idx in cross_day}
            for idx,(pair,result) in enumerate(zip(pairs,routes)):
                alt_mode=publication_routes.option_mode(pair,result,prefer_fast=pair[0] in fast_days)
                if alt_mode and not (alt_mode=="walking" and travel_constraints.get("max_walk_km")) and not (no_car and alt_mode=="driving") and not only_walk:
                    options.append((idx,alt_mode,pair))
            def compare_actual(option):
                idx,alt_mode,pair=option;_,_,_,_,origin,dest=pair
                alt=self._cached_route(alt_mode,origin,dest)
                if not alt or not alt.get("success"):
                    alt=self._validate_router("plan_route",{"origin_lng":origin[0],"origin_lat":origin[1],"dest_lng":dest[0],"dest_lat":dest[1],"mode":alt_mode})
                return idx,alt_mode,alt
            if options:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(4,len(options))) as pool:
                    for idx,alt_mode,alt in pool.map(compare_actual,options):
                        if publication_routes.choose_option(pairs[idx],routes[idx],alt,alt_mode,max(1,int(travel_constraints.get("people") or 1)),prefer_fast=pairs[idx][0] in fast_days):
                            routes[idx]=dict(alt,mode=alt_mode)
        walk_switches=set()
        if travel_constraints.get("max_walk_km"):
            from . import publication_routes
            def actual_driving(pair):
                _,_,_,_,origin,dest=pair
                cached=self._cached_route("driving",origin,dest)
                if not cached or not cached.get("success"):
                    cached=self._validate_router("plan_route",{"origin_lng":origin[0],"origin_lat":origin[1],"dest_lng":dest[0],"dest_lat":dest[1],"mode":"driving"})
                return cached
            walk_switches=publication_routes.repair_walking_budget(pairs,routes,itinerary,travel_constraints,actual_driving,skip=scenic_indices)
            if walk_switches:
                self._trace(f"步行硬上限：已核对并改用 {len(walk_switches)} 段实测驾车接驳，地图参考车费计入预算，不改写园内步行距离","validation")
        self.state["route_issues"] = []
        daily_route_minutes = {}
        daily_drive_minutes = {}
        for route_index, ((day_index, prev, cur, mode, _origin, _dest), route) in enumerate(zip(pairs, routes)):
            if not route or not route.get("success"):
                self.state["route_issues"].append(f"第{day_index + 1}天「{prev['name']}→{cur['name']}」路线未核实")
                continue
            if (self.publication or route_index in walk_switches) and route.get("mode") in ("transit","driving","walking"): mode=route["mode"];cur["transport"]=mode
            if route_index in walk_switches:
                cur["note"]=" · ".join(dict.fromkeys(filter(None,(cur.get("note"),"为满足步行上限，使用已测驾车接驳；参考车费计入预算"))))
            minutes = max(1, round(float(route.get("duration_sec") or 0) / 60))
            drive_min=round(float(route.get("driving_duration_sec",route.get("duration_sec",0)) or 0)/60) if mode=="driving" else 0
            rest_buffer=(drive_min//120)*15 if travel_constraints.get("local_self_drive") else 0
            minutes+=rest_buffer
            daily_route_minutes[day_index] = daily_route_minutes.get(day_index, 0) + minutes
            if mode=="driving": daily_drive_minutes[day_index]=daily_drive_minutes.get(day_index,0)+round(float(route.get("driving_duration_sec",route.get("duration_sec",0)) or 0)/60)
            cur["route_minutes"] = minutes
            cur["route"] = {"from": prev["name"], "mode": mode, "minutes": minutes,
                            "distance_m": route.get("distance_m"), "provider": route.get("map_provider")}
            if mode=="driving":
                cur["route"].update(driving_minutes=drive_min,drive_rest_buffer_minutes=rest_buffer)
            if route.get("estimated") is True:cur["route"]["estimated"]=True
            if mode=="transit":
                transit_walk=walk_evidence.meters({**route,"mode":"transit"})
                if transit_walk is not None:cur["route"]["walking_distance_m"]=transit_walk
                elif travel_constraints.get("_walk_evidence_v2"):
                    self.state["route_issues"].append(f"第{day_index+1}天「{prev['name']}→{cur['name']}」公交接驳步行距离未核实")
            if travel_constraints.get("local_self_drive") and mode=="driving":cur["route"]["self_drive"]=True
            if route.get("scenic_shuttle"):
                cur["route"].update(scenic_shuttle=True,driving_distance_m=route.get("driving_distance_m"),source_url=route.get("source_url"))
            if route_index in cross_day:
                cur["route"]["from_previous_night"] = day_index > 0
                cur["route"]["cross_city_access"] = True
                arrival = validator.parse_hm(cur.get("start"))
                if arrival is not None:
                    cur["route"]["depart_at"] = validator.fmt_hm(max(0, arrival - minutes))
            if route_index in overnight_indices:
                cur["route"].update(from_previous_night=True,overnight_access=True,origin_lng=_origin[0],origin_lat=_origin[1],dest_lng=_dest[0],dest_lat=_dest[1])
                arrival=validator.parse_hm(cur.get("start"))
                if arrival is not None:cur["route"]["depart_at"]=validator.fmt_hm(max(0,arrival-minutes))
            if route.get("summary"):
                # 海外公交的真实换乘链（如「步行 3 分 → 地铁 E 2 分」），结果页直接展示
                cur["route"]["summary"] = str(route["summary"])
            if rest_buffer:cur["route"]["summary"]="；".join(filter(None,[cur["route"].get("summary"),f"含途中安全停车休息预留{rest_buffer}分钟"]))
            if route.get("transfers") is not None:
                cur["route"]["transfers"] = int(route["transfers"])
            end, start = validator.parse_hm(prev.get("end")), validator.parse_hm(cur.get("start"))
            if end is not None and start is not None and start - end < minutes:
                begin = validator.parse_hm(prev.get("start"))
                shortened = start - minutes
                if route_index in cross_day or route_index in overnight_indices:
                    self.state["route_issues"].append(f"第{day_index + 1}天「{prev['name']}→{cur['name']}」需要{minutes}分钟，前夜住宿或跨城接驳时间不足")
                elif travel_constraints.get("max_daily_hours"):
                    self.state["route_issues"].append(f"第{day_index + 1}天「{prev['name']}→{cur['name']}」需要{minutes}分钟，交通时间不足")
                elif (prev.get("type") == "attraction" and begin is not None and shortened - begin >= 60
                        and not any(prev.get(k) for k in ("locked", "reserved", "needs_booking"))
                        and not validator.required_place(prev, travel_constraints)):
                    prev["end"] = f"{shortened//60:02d}:{shortened%60:02d}"
                elif (cur.get("type") in ("attraction", "food", "hotel")
                      and not any(cur.get(k) for k in ("locked", "reserved", "needs_booking"))
                      and not validator.required_place(cur, travel_constraints)
                      and (validator.parse_hm(cur.get("end")) or 0) - end - minutes >= {"attraction":60,"food":30,"hotel":15}[cur["type"]]):
                    arrival = end + minutes
                    cur["start"] = f"{arrival//60:02d}:{arrival%60:02d}"
                else:
                    self.state["route_issues"].append(f"第{day_index + 1}天「{prev['name']}→{cur['name']}」需要{minutes}分钟，交通时间不足")
            if mode == "walking" or (day_index in paid_days and not any(pairs[idx][0] == day_index for idx in cross_day|overnight_indices)):
                continue
            cost = self._num(route.get("cost_yuan")) or 0.0
            if travel_constraints.get("local_self_drive") and mode=="driving":
                # Fuel and road-charge budget, not a taxi meter: documented planning rate.
                cost=round((self._num(route.get("driving_distance_m",route.get("distance_m"))) or 0)/1000*1.0,1)
            if self.publication and mode=="transit": cost*=max(1,int(travel_constraints.get("people") or 1))
            if cost <= 0:
                continue
            total += cost
            by_day[day_index] = round(by_day.get(day_index, 0.0) + cost, 1)
            notes.append(f"{prev.get('name') or '?'}→{cur.get('name') or '?'} {cost:.0f} 元")
        if travel_constraints.get("visit_targets") or overnight_indices:
            cross_days = {pairs[idx][0] for idx in cross_day|overnight_indices}
            for day_index, day in enumerate(itinerary.get("days") or []):
                if day_index not in cross_days:
                    continue
                covered = sum(_item_cost(it) for it in day["items"] if it.get("type") == "transport" and not (self.publication and it.get("long_haul")))
                if covered and day_index in by_day:
                    deduction = min(covered, by_day[day_index])
                    total -= deduction
                    by_day[day_index] = round(by_day[day_index] - deduction, 1)
                dwell = sum(max(0, (validator.parse_hm(it.get("end")) or 0) - (validator.parse_hm(it.get("start")) or 0))
                            for it in day["items"] if it.get("type") == "attraction")
                total_min = dwell + daily_route_minutes.get(day_index, 0) + config.LUNCH_MINUTES
                if travel_constraints.get("local_self_drive") and daily_drive_minutes.get(day_index,0)>480:
                    self.state["route_issues"].append(f"第{day_index+1}天驾车预计超过8小时，请拆分行程、不要夜间赶路")
                if total_min > float(travel_constraints.get("daily_hours") or config.DAILY_HOURS) * 60:
                    self.state["route_issues"].append(f"第{day_index+1}天计入前夜住宿或跨城接驳后总耗时约{total_min/60:.1f}小时，超过每日可用时间；请减少可选景点或改为合理过夜安排")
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
                f"\n城市中心坐标（已由 geocode 工具返回，{c.get('coordinate_system') or 'GCJ-02'}，经度在前）："
                f"lng={c['lng']}, lat={c['lat']}，可直接用于 get_weather。"
            )
        prefetched = self._prefetch_block(c)
        prefetch_part = ""
        if prefetched:
            prefetch_part = (
                "【已预取数据（代码在本轮对话开始前已调用工具查好，均为真实数据）】\n"
                f"{prefetched}\n"
                "以上候选无需重复查询。先输出行程，程序会逐段核实路线和费用。\n\n"
            )
        return (
            "【用户需求（大致想法原文）】\n"
            f"{request or '按默认偏好规划'}\n\n"
            "用户确认后的城市、天数、人数、日期和预算优先于原句。\n"
            "【从大致想法提取的约束（必须执行，不能只把原话抄一遍）】\n"
            f"{constraint_lines(c)}\n"
            f"- 同行人：{'、'.join(c.get('companions') or []) or '无'}\n"
            f"- 偏好：{c.get('preferences') or '无'}\n"
            f"- 消费档次：{c['budget_style']}；住宿：{c['hotel_style']}；餐饮：{c['food_style']}；"
            f"市内交通：{c['transport_priority']}；节奏：{c['pace']}\n"
            + (f"- 忌口/饮食要求：{c['dietary']}（菜单未核实就写待确认）\n" if c.get('dietary') else "")
            + (f"- 一定要安排：{c['must_do']}\n" if c.get('must_do') else "")
            + f"- 每日景点上限：{c.get('max_attractions', config.MAX_ATTRACTIONS_PER_DAY)} 个；"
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
            "1. 直接按候选名单生成行程 JSON。仅缺少必去地点时补查，程序负责路线、住宿和用餐补全。\n"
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
            + LESSONS_BLOCK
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
            if self.state.get("publication_json"):
                message, usage = self._chat(messages, json_mode=True, max_tokens=min(config.MAX_OUTPUT_TOKENS,5000))
            elif self.state.get("prefetched_plan"):
                message, usage = self._chat(messages, json_mode=True)
            else:
                message, usage = self._chat(messages, tools=schemas.TOOLS)
        except llm.LLMUnavailable:
            raise
        except llm.LLMError as exc:
            raise AgentError(str(exc)) from exc
        if usage:
            self.state["usage"] = usage
            if usage.get("provider_label"):
                self.state["llm_providers_used"] = list(dict.fromkeys(
                    [*(self.state.get("llm_providers_used") or []), usage["provider_label"]]
                ))
                self._trace(f"{self._rp()}模型：{usage['provider_label']}", "model")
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
            self.state["city_provider"] = result.get("map_provider")
            c["coordinate_system"] = result.get("coordinate_system") or "GCJ-02"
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

    def _longhaul_budget(self, c: dict[str, Any]) -> float:
        """跨城往返大交通的估算费用：先把这笔钱算进预算校验，别等生成完才发现超支。"""
        from . import flight_sources
        reference=flight_sources.roundtrip(c)
        if reference:return sum(r["budget"] for r in reference)*max(1,int(c.get("people") or 1))
        origin = str(c.get("origin") or "").strip()
        if not origin or _same_city_name(origin, str(c.get("city") or "")):
            return 0.0
        if None in (c.get("origin_lng"), c.get("origin_lat"), c.get("lng"), c.get("lat")):
            return 0.0
        distance = long_haul.haversine_km((c["origin_lng"], c["origin_lat"]), (c["lng"], c["lat"]))
        if not distance:
            return 0.0
        mode = long_haul.resolve_mode(c.get("transport_mode"), distance)
        return float(long_haul.estimate(mode, distance, int(c.get("people") or 1))["total"]) * 2

    # ------------------------------------------------------------------ #
    # 代码侧预取：进模型前把天气与景点候选查好（省掉 1-2 轮纯取数往返）
    # ------------------------------------------------------------------ #
    PREFETCH_KEYWORDS = (("景点", 8), ("美食", 10), ("酒店", 8))
    PREFETCH_KEEP = 10

    def _prefetch_results(
        self, tasks: list[tuple[str, dict[str, Any]]], workers: int | None = None
    ) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
        """并行执行预取任务，结果写入工具缓存（模型后续重复调用直接命中，不再发请求）。

        workers 默认最多 4 个并发；补查时传 1 串行执行，避开地图接口的并发限流。
        """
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
        workers = min(workers or 4, len(prepared))
        done: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            c = self.state.get("user_constraints") or {}
            center = (c["lng"], c["lat"]) if c.get("lng") is not None and c.get("lat") is not None else None
            def arguments(name, valid):
                if name != "search_poi":
                    return valid
                args = dict(valid)
                if center and _same_city_name(valid["city"], c["city"]):
                    args["center"] = center
                if any(t["kind"] == "sight" and t["name"] == valid["keyword"] for t in c.get("visit_targets") or []):
                    args["exact_search"] = True
                return args
            futures = [pool.submit(tools.execute_tool, name, arguments(name, valid)) for name, valid, _ in prepared]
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
        requires_stays = int(c["days"]) > 1
        keywords = [(kw,n) for kw,n in self.PREFETCH_KEYWORDS if (requires_stays and not c.get("confirmed_hotel")) or kw != "酒店"]
        keywords.append(("博物馆", 8))
        # 点名景点和跨城目的地优先检索，独立城市的候选不能沿用主城市中心坐标。
        targets = c.get("visit_targets") or []
        requested = [t for t in targets if t["kind"] == "sight"]
        # 兼容旧版裸景点短语（例如「美食 + 熊猫基地」），只补检索，不强加硬约束。
        for part in re.split(r"[+＋、，,；;\n]", c.get("request") or ""):
            part = re.sub(r"^(?:我想去|想要去|一定要去|必须去|想去|希望去|计划去|去)","",part.strip())
            if geo_map.named_sight(part) and not any(t["name"] == part for t in requested):
                requested.append({"name": part, "kind": "sight", "city": c["city"]})
        requested_tasks = [("search_poi", {"city": t["city"], "keyword": t["name"], "count": 5})
                           for t in requested]
        extra_cities = list(dict.fromkeys([*(t["city"] for t in targets if not _same_city_name(t["city"], c["city"])),*(r for r in c.get("route_regions") or [] if not _same_city_name(r,c["city"]))]))
        for city in extra_cities:
            requested_tasks.extend(("search_poi", {"city": city, "keyword": keyword, "count": count})
                                   for keyword, count in (("景点", 6), ("美食", 8), ("酒店", 6))
                                   if requires_stays or keyword != "酒店")
        if not c.get("indoor") and (c.get("slow_pace") or c.get("budget_style") == "省钱优先"):
            keywords.append(("公园", 5))
        # 用户点名的景观类型直接进候选，模型才有真实可用的点位可挑
        for style in (c.get("styles") or [])[:2]:
            if all(kw != style for kw, _ in keywords):
                keywords.append((style, 4))
        if self.publication:
            from . import place_sources
            for city,name in place_sources.search_names([c["city"],*extra_cities],c.get("start_date")):
                if not any(args.get("city")==city and args.get("keyword")==name for _,args in requested_tasks):
                    requested_tasks.append(("search_poi",{"city":city,"keyword":name,"count":3}))
        if c.get("self_arranged_meals"):
            keywords=[(kw,n) for kw,n in keywords if kw not in ("美食","餐厅","餐饮")]
        tasks += requested_tasks
        tasks += [
            ("search_poi", {"city": c["city"], "keyword": kw, "count": n})
            for kw, n in keywords
        ]
        started = time.time()
        weather: list[dict[str, Any]] = []
        pois: dict[str, list[dict[str, Any]]] = {}

        from . import poi_identity
        alternate_targets={}

        def collect(name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
            nonlocal weather
            if not result.get("success"):
                if name == "get_weather":
                    self.state["weather_unavailable"] = True
                return
            if name == "get_weather":
                weather = result.get("days") or []
            elif name == "search_poi":
                keyword, city = str(args.get("keyword")), str(args.get("city"))
                result["pois"] = [p for p in result.get("pois") or [] if geo_map.visitor_candidate(p)]
                keyword=alternate_targets.get((city,keyword),keyword)
                if any(keyword == t["name"] for t in requested):
                    result["pois"] = [p for p in result.get("pois") or [] if geo_map.matches_sight(keyword, p)]
                    for p in result["pois"]:
                        p["requested"] = keyword
                for p in result["pois"]:
                    p["query_city"] = city
                    if keyword == "景点" and any(t["kind"] == "city" and _same_city_name(city, t["city"]) for t in targets):
                        p["requested"] = city.removesuffix("市")
                label = keyword if _same_city_name(city, c["city"]) else f"{city}·{keyword}"
                pois[label] = (result.get("pois") or [])[: self.PREFETCH_KEEP]

        for name, args, result in self._prefetch_results(tasks):
            collect(name, args, result)
        # 并发预取偶尔被地图接口限流 / 超时（实测 E01 的「博物馆」整组丢失，
        # 室内占比从此无候选可用、模型空转到迭代上限）：关键候选缺失时串行补查一次。
        retry = [(name, args) for name, args in tasks if name == "search_poi"
                 and args["keyword"] not in ("美食", "酒店")
                 and not poi_identity.main_alias(args["keyword"])
                 and not pois.get(args["keyword"] if _same_city_name(args["city"], c["city"])
                                  else f"{args['city']}·{args['keyword']}")]
        if retry:
            self._trace(
                f"{self._rp()}关键候选缺失，串行补查 {len(retry)} 组",
                "prepare",
                detail="、".join(str(args.get("keyword")) for _, args in retry),
            )
            for name, args, result in self._prefetch_results(retry, workers=1):
                collect(name, args, result)
        # A named umbrella campus needs the exact main venue. One distinct query, not repeated blind retries.
        for target in requested:
            if not poi_identity.main_alias(target["name"]):continue
            if any(destinations.matches(target,p) for rows in pois.values() for p in rows):continue
            city=target["city"]; alternate=poi_identity.HAKKA_MAIN_ALTERNATE
            if alternate==target["name"]:alternate=poi_identity.HAKKA_MAIN_NAMES[0]
            alternate_targets[(city,alternate)]=target["name"]
            for name,args,result in self._prefetch_results([("search_poi",{"city":city,"keyword":alternate,"count":6,"exact_search":True})],workers=1):
                collect(name,args,result)

        if self.publication:
            # Remote attractions need restaurants near the actual scenic entrance, not the city center.
            anchors=[]
            for target in requested:
                if _same_city_name(target["city"],c["city"]):continue
                options=[p for items in pois.values() for p in items if destinations.matches(target,p) and p.get("lng") is not None and p.get("lat") is not None]
                if options:
                    anchor=min(options,key=lambda p:(p.get("name") not in (target["name"],target["name"]+"风景区",target["name"]+"景区"),len(p.get("name") or "")))
                    anchors.append((target["city"],anchor))
            # A specifically requested city can contain distant major sights too. Seed around-source food for the leading verified landmark.
            from . import place_sources
            for target in targets:
                if target.get("kind")!="city" or _same_city_name(target["city"],c["city"]):continue
                options=[p for items in pois.values() for p in items if destinations.matches(target,p) and place_sources.price(p,c["city"],c.get("start_date"))]
                if options:
                    anchor=min(options,key=lambda p:(not bool((place_sources.match(p,c["city"]) or {}).get("file")),len(p.get("name") or ""),p.get("name") or ""))
                    if not any(a.get("name")==anchor.get("name") for _,a in anchors):anchors.append((target["city"],anchor))
            def fetch_nearby(row):
                city,p=row;result=tools.search_poi(city,"美食",10,center=(p["lng"],p["lat"]),radius_m=10000)
                return city,p,result
            if anchors and not c.get("self_arranged_meals"):
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(3,len(anchors))) as pool:
                    for city,p,result in pool.map(fetch_nearby,anchors):
                        if not result.get("success"):continue
                        for q in result.get("pois") or []:q["query_city"]=city
                        key="search_poi:"+json.dumps({"city":city,"keyword":"美食","nearby_anchor":p["name"]},ensure_ascii=False,sort_keys=True)
                        self.state["tool_results_cache"][key]=result;self._remember_places(result)
                        pois[f"{city}·{p['name']}·美食"]=result.get("pois") or []
                        self.state["tool_call_count"]=self.state.get("tool_call_count",0)+1
                        self._trace(f"已按{p['name']}的实际坐标补查周边 {len(result.get('pois') or [])} 家餐厅","prepare")
        if (c["days"] > 1 and not c.get("confirmed_hotel") and c.get("lng") is not None and c.get("lat") is not None
                and any(r.get("map_provider") for r in self.state["tool_results_cache"].values())):
            existing = pois.get("酒店", [])
            extra = hotels.catalog(c["city"], (c["lng"], c["lat"]), existing)
            if not config.is_overseas(c["city"]) and not any(p.get("hotel_key") for p in existing):
                # Include named hotels on the map beyond the initial search radius.
                more = tools.search_poi(c["city"], "酒店", 10, center=(c["lng"],c["lat"]), prefer_geoapify=True)
                if more.get("success"):
                    nearby = more["pois"]
                    for p in nearby:
                        for h in extra:
                            if (hotels._name(h["name"]) in (hotels._name(p["name"]),hotels._name(p.get("name_en")))
                                    and tools.haversine_m(p["lng"],p["lat"],h["lng"],h["lat"]) <= 1000):
                                p.update(hotel_key=h["hotel_key"],hotel_url=h["hotel_url"])
                    self.state["tool_results_cache"]['search_poi:{"keyword":"酒店","source":"nearby"}'] = more
                    self._remember_places(more)
            if extra:
                catalog = {"success": True, "pois": extra, "price_source": "Xotelo"}
                self.state["tool_results_cache"]['search_poi:{"keyword":"酒店","source":"Xotelo"}'] = catalog
                self._remember_places(catalog)
                pois["酒店"] = sorted(existing + extra, key=lambda p: not p.get("hotel_key"))
        for city in extra_cities:
            hotel_label = f"{city}·酒店"
            existing = pois.get(hotel_label) or []
            if existing and any(r.get("map_provider") for r in self.state["tool_results_cache"].values()):
                anchor = existing[0]
                extra = hotels.catalog(city, (anchor["lng"], anchor["lat"]), existing)
                if extra:
                    for p in extra:
                        p["query_city"] = city
                    catalog = {"success": True, "pois": extra, "price_source": "Xotelo"}
                    self.state["tool_results_cache"][f'search_poi:{{"keyword":"酒店","city":"{city}","source":"Xotelo"}}'] = catalog
                    self._remember_places(catalog)
                    pois[hotel_label] = sorted(existing + extra, key=lambda p: not p.get("hotel_key"))
        if requires_stays and (c.get("local_self_drive") and c.get("hotel_requirements") or hotel_quality.requirements(c)):
            from . import roadtrip_sources
            quality_rows=roadtrip_sources.requested([c["city"],*extra_cities])
            quality_req=hotel_quality.requirements(c)
            if quality_req:quality_rows=[h for h in quality_rows if hotel_quality.satisfies(h,quality_req)]
            def quality_lookup(h):
                try:
                    q=None
                    for term,exact in ((h.get("query") or h["name"].split("|")[0],False),(h["name"],True)):
                        r=tools.search_poi(h["city"],term,8,exact_search=exact)
                        q=next((p for p in r.get("pois") or [] if roadtrip_sources.match(p)==h),None)
                        if q:break
                    if not q:
                        # Door address must include the published region, not just its street/number.
                        g=tools.geocode(h["address"])
                        resolved=str(g.get("name") or "")
                        if g.get("success") and h["city"].removesuffix("市").removesuffix("县") in resolved and all(t in resolved for t in h["tokens"]):
                            q=dict(name=h["name"],address=h["address"],lng=g["lng"],lat=g["lat"],type="酒店",map_provider=g.get("map_provider"))
                    if q:
                        q["query_city"]=h["city"]
                        return h,roadtrip_sources.enrich(q,h)
                except Exception:pass
                return h,None
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                for h,p in pool.map(quality_lookup,quality_rows):
                    if not p:continue
                    city=h["city"];label="酒店" if _same_city_name(city,c["city"]) else f"{city}·酒店"
                    rows=pois.setdefault(label,[])
                    rows.insert(0,p)
                    self.state["tool_results_cache"]["search_poi:"+json.dumps({"city":city,"keyword":"酒店","quality_name":h["name"]},ensure_ascii=False,sort_keys=True)]={"success":True,"pois":[p],"map_provider":p.get("map_provider") or "address"}
                    self._remember_places({"pois":[p]})
            self._trace("已按酒店实际门店地址补查新开业/卫生口碑候选","prepare")
        self.state["prefetch"] = {"weather": weather, "pois": pois}
        if self.state.get("weather_unavailable"):
            self._trace(
                f"{self._rp()}天气接口本次不可用，已跳过重复查询，天气待核实",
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
            ok = day.get("is_outdoor_ok")
            flag = (
                "适宜户外" if ok is True
                else "不宜户外（优先排室内）" if ok is False
                else "天气数据缺失，未核实能否户外"
            )
            prob = day.get("rain_prob")
            prob_text = f"{prob:.0f}%" if isinstance(prob, (int, float)) else "未知"
            lines.append(
                f"- 第{index + 1}天 {key}：降水概率 {prob_text}，"
                f"{day.get('min_temp')}~{day.get('max_temp')}℃，{flag}"
            )
        if lines:
            lines.insert(0, "天气（已按行程日期查好，数据真实，不要再调用 get_weather）：")

        if self.state.get("weather_unavailable"):
            lines.append(
                "天气：接口本次不可用（代码已尝试），不要再调用 get_weather；"
                "请将天气标为待核实，不能虚构温度或天气，户外项目提供室内备选。"
            )

        pois = data.get("pois") or {}
        if pois:
            lines.append(f"地图候选（{c.get('coordinate_system') or 'GCJ-02'} 坐标，经度在前）：")
            eligible={p["name"] for p in self._attraction_pool()} if self.publication else None
            for keyword, items in pois.items():
                lines.append(f"「{keyword}」：")
                for poi in items:
                    if eligible is not None and keyword.split("·")[-1] not in ("美食","酒店") and poi.get("name") not in eligible:
                        continue
                    from . import place_sources
                    fact=place_sources.price(poi,c["city"],c.get("start_date"))
                    cached=place_sources.match(poi,c["city"])
                    photo_hint = ("有来源图库" if cached and (cached.get("file") or cached.get("remote_image")) else f"地点图库 {len(poi.get('photos') or [])} 张") if self.publication else ""
                    if self.publication and "publication_photos" in self.state:
                        from . import publication_inventory
                        venue_key=publication_inventory.key(poi)
                        if keyword.split("·")[-1] in ("酒店","美食") and venue_key not in self.state["publication_photos"]:continue
                        if venue_key in self.state["publication_photos"]:photo_hint="高清实景已验收"
                        if keyword.split("·")[-1]=="美食":
                            price=self.state.get("publication_food_rates",{}).get(venue_key)
                            if not price:continue
                            photo_hint+=f" · 全团参考价¥{price:g}"
                    if fact: photo_hint += f" · 公开参考价{fact['price']}元/人"
                    cost_text = "地图标注免费" if poi.get("fee") == "no" else "票价待查"
                    if keyword.split("·")[-1] in ("酒店", "美食"):
                        hint = "可按日查房价" if poi.get("hotel_key") else ""
                        if self.publication and keyword.split("·")[-1]=="酒店" and "publication_hotel_rates" in self.state:
                            from . import publication_inventory
                            hint=publication_inventory.quote_label(poi,self.state["publication_hotel_rates"])
                            if not hint:continue
                            hint=("本人确认每晚全团房费（非供应商报价或库存）：" if c.get("confirmed_hotel") else "每晚全团参考预算（远期无订单报价时是上限而非实际房价）：" if c.get("local_self_drive") else "已查每晚全团参考价：")+hint
                            if poi.get("hotel_quality_note"):
                                hint+=" | "+poi["hotel_quality_note"]
                        if keyword == "美食" and (poi.get("menu") or poi.get("website")):
                            hint = "有官网"
                        if keyword.split("·")[-1]=="美食" and poi.get("nearby_anchor"):
                            hint+=" | 距"+str(poi["nearby_anchor"])+"直线约"+str(poi.get("nearby_distance_m"))+"米（实际接驳另测）"
                        lines.append(f"  · {poi.get('name')} | {poi.get('address') or ''} | {hint} | {photo_hint}")
                        continue
                    lines.append(
                        f"  · {poi.get('name')} | {poi.get('query_city') or c['city']} | lng={poi.get('lng')}, lat={poi.get('lat')} | "
                        f"{cost_text} | {poi.get('open_time') or '营业时间未知'} | "
                        f"{'室内' if validator.is_indoor(poi) else '户外'} | {photo_hint}"
                    )
            lines.append("在用户偏好和距离相近时，优先选可按日查房价的酒店与有官网的餐厅。价格由程序查询，不猜金额。")
            if self.publication:
                lines.append("正式成稿优先选择带真实地点图库、可查询营业和价格的同区候选。不同景点/餐厅不重复，用户点名去处必须保留；缺价不能写零。")
                if self.state.get("publication_hotel_rates"):
                    if c.get("local_self_drive"):
                        lines.append("自驾环线必须顺路过夜离开上一个片区，优先选择上面有开业年份和卫生评分证据的旅宿；远期无实时报价时仅用明确的住宿预算上限，不假称有房。")
                    else:
                        lines.append("已确认住宿每晚都固定同一地图门店，费用由本人确认，不声称供应商库存或订单状态。" if c.get("confirmed_hotel") else "只允许使用上述实际列出对应日期房价的酒店；如果某个片区没有已查房价酒店，安排当天往返已查价住宿城市，不能在该片区过夜。")
                    lines.append(f"往返大交通预留 ¥{self._longhaul_budget(c):.0f}，当地住宿、餐食、门票、点间交通总预算仅 ¥{max(0,c['budget']-self._longhaul_budget(c)):.0f}。优先匹配用户交通及住宿品质要求，并控制预算。")
        return "\n".join(lines)

    # ------------------------------------------------------------------ #
    # 主循环
    # ------------------------------------------------------------------ #
    def _setup(self, request: str, constraints: dict[str, Any]) -> dict[str, Any]:
        """约束归一化 + 城市定位 + 天气/景点预取，两段式与一次性规划共用。"""
        payload = dict(constraints)
        payload["request"] = request or payload.get("request") or ""
        c = build_constraints(payload)
        if c.get("strict_accessibility"):
            # Current map/price providers have no complete verified accessible route and venue inventory.
            # Stop early rather than let the model assert unsupported accessibility or spend retry tokens.
            from . import accessibility_evidence
            raise AgentError(accessibility_evidence.blocker(c))
        from . import food_safety,self_meals,confirmed_stay
        if confirmed_stay.enabled(c) and not self.publication:raise AgentError("已订住宿仅支持正式行程模式。")
        if (stay_block:=confirmed_stay.scope_issue(c)):raise AgentError(stay_block)
        if (scope_block:=self_meals.scope_issue(c)):raise AgentError(scope_block)
        if (food_block:=food_safety.blocker(c)):raise AgentError(food_block)
        if self.publication and (day_issue:=date_issue(c)):raise AgentError(day_issue)
        from . import trip_scope
        if self.publication and (scope_issue:=trip_scope.issue(payload)):raise AgentError(scope_issue)
        from . import budget_intent
        if self.publication and (money_issue:=budget_intent.issue(payload,request=request)):raise AgentError(money_issue)
        from . import flight_sources
        if (flight_issue:=flight_sources.reference_issue(c)):raise AgentError(flight_issue)
        c["_publication"]=self.publication
        if self.publication:
            c["_local_transport_evidence"]=True
            c["_passenger_gateway_v1"]=True
            if not c.get("local_self_drive") and not config.is_overseas(c.get("city") or ""):c["_overnight_access_v1"]=True
            if c.get("max_walk_km"):c["_walk_evidence_v2"]=True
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
        if confirmed_stay.enabled(c):
            result=tools.search_poi(c["city"],c["confirmed_hotel_name"],6,exact_search=True)
            poi=confirmed_stay.choose(result.get("pois") or [],c) if result.get("success") else None
            if not poi or result.get("map_provider") not in ("amap","tencent","geoapify","osm"):
                raise AgentError("未能在地图精确定位本次已订酒店，请核对门店名及详细地址；不替换或虚构住宿。")
            poi=dict(poi,confirmed_stay_map_provider=result["map_provider"])
            self.state["confirmed_hotel_poi"]=poi
            self.state["prefetch"]["pois"]["酒店"]=[poi]
            self.state["tool_results_cache"]["search_poi:"+json.dumps({"city":c["city"],"keyword":"酒店","source":"confirmed_stay"},ensure_ascii=False,sort_keys=True)]={"success":True,"pois":[poi],"map_provider":result["map_provider"]}
            self._remember_places({"success":True,"pois":[poi]})
        pools = (self.state.get("prefetch") or {}).get("pois", {})
        if not any(items for keyword, items in pools.items() if keyword not in ("美食", "酒店")):
            raise AgentError("地图暂时没有返回可核实的景点，请稍后重试，避免生成未经核实的行程。")
        self._check_cancelled()
        return c

    def run(self, request: str, constraints: dict[str, Any]) -> dict[str, Any]:
        """一次完整规划：多轮工具调用 + 校验重排，最多 config.MAX_ITERATIONS 轮。"""
        started = time.time()
        c = self._setup(request, constraints)
        return self._plan_loop(c, started)

    def _plan_loop(self, c: dict[str, Any], started: float) -> dict[str, Any]:
        from . import active_schedule
        if self.publication and not c.get("edit_day") and "publication_hotel_rates" not in self.state:
            from . import publication_inventory
            if c.get("confirmed_hotel"):
                from . import confirmed_stay
                poi=self.state.get("confirmed_hotel_poi")
                if not poi:raise AgentError("已订住宿未完成地图核对。")
                rates={publication_inventory.key(poi):{when:confirmed_stay.amount(c) for when in confirmed_stay.nights(c)}}
                self._trace("住宿金额由本人确认；地图核对指定门店，不查询供应商房量或代订","prepare")
            elif int(c["days"]) > 1:
                restored=publication_inventory.ensure_primary_catalog(self,c)
                if restored:self._trace(f"主目的地住宿候选补查成功，恢复 {restored} 家真实酒店目录","prepare")
                mapped=publication_inventory.localize_hotels(self,c)
                if mapped:self._trace(f"已将 {mapped} 家酒店目录的英文名称、房价和地图实景精确合并为同一门店","prepare")
                rates=publication_inventory.hotel_calendar(self._hotel_pool(),c,self.state.setdefault("price_cache",{}))
                if c.get("days",0)>1 and not publication_inventory.has_base_quotes(rates,self._hotel_pool(),c):
                    self._trace("主目的地按日房价暂未返回，正在独立重试酒店目录与报价服务","prepare")
                    publication_inventory.ensure_primary_catalog(self,c,force=True)
                    publication_inventory.localize_hotels(self,c)
                    cache=self.state.setdefault("price_cache",{})
                    for k,value in list(cache.items()):
                        if len(k)>1 and k[1]=="hotel" and value[0][0] is None:cache.pop(k,None)
                    rates=publication_inventory.hotel_calendar(self._hotel_pool(),c,cache)
            else:
                rates={}
                self._trace("一日行程无过夜住宿：不等待酒店目录、门店匹配或房价服务","prepare")
            self.state["publication_hotel_rates"]=rates
            if int(c["days"]) > 1 and not c.get("confirmed_hotel"):
                self._trace(f"已按每晚入住日期查实 {sum(map(len,rates.values()))} 笔酒店参考报价，仅用有来源参考金额的地点","prepare")
            self._trace("正在验证景点与住宿实景；自主餐食不查询餐厅" if c.get("self_arranged_meals") else "正在并行验证餐厅参考价与各地点真实高清图","prepare")
            photos,food_rates=publication_inventory.venue_inventory(self,c,rates)
            self._check_cancelled()
            if not c.get("self_arranged_meals"):photos,food_rates=publication_inventory.recover_meal_inventory(self,c,rates,photos,food_rates)
            self._check_cancelled()
            self.state["publication_photos"]=photos;self.state["publication_food_rates"]=food_rates
            self._trace(f"真实高清图通过 {len(photos)} 处，餐厅已查价 {len(food_rates)} 家","prepare")
        if self.publication and not c.get("edit_day"):
            from . import publication_inventory
            blocked=None if c.get("self_arranged_meals") else publication_inventory.meal_evidence_blocker(self,c)
            if blocked:raise AgentError(blocked)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._user_prompt(c["request"], c)},
        ]
        pools = (self.state.get("prefetch") or {}).get("pois", {})
        sights = self._attraction_pool()
        ready = (len({p["name"] for p in sights}) >= c["days"]
                 and len(pools.get("美食", [])) >= 2 * c["days"]
                 and (c["days"] == 1 or pools.get("酒店"))
                 and not c.get("must_do") and not c.get("hotel_requirements")
                 and not c.get("arrive_time") and not c.get("return_time")
                 and (not c.get("origin") or _same_city_name(c["origin"], c["city"])))
        if (c.get("complete_meals") or ready) and not c.get("edit_day") and not c.get("visit_targets") and sights and not any(c.get(k) for k in ("max_daily_hours","min_rest_minutes","max_walk_km")):
            c["complete_meals"] = True
            self.state["prefetched_plan"] = True
            messages = [
                {"role": "system", "content": "你是旅行规划师，只返回JSON。只从下面的地图候选中选景点，原名照抄，严禁杜撰。"
                 "程序会补齐住宿、午晚餐、坐标、价格、路线。只填写景点和用户特别指定的店家。"
                 "每天安排1至2个景点，上午09:30-11:00，下午14:30-16:00，留出午餐和晚餐的交通时间。"
                 "尽量附近游览，雨天选室内，遵守必去要求和避雷，景点不重复。"
                 "示例格式：{\"days\":[{\"day\":1,\"items\":[{\"type\":\"attraction\",\"name\":\"候选原名\",\"start\":\"09:30\",\"end\":\"11:00\",\"transport\":\"driving\"}]}]}"},
                {"role": "user", "content": f"{c['city']}，{c['days']}天，{c['request']}\n{constraint_lines(c)}\n{self._prefetch_block(c)}"},
            ]
        if self.publication and not c.get("edit_day"):
            self.state["publication_json"]=True
            self.state["prefetched_plan"]=False
            messages=[
                {"role":"system","content":(
                    "你是行程编排器。地图、天气、车费、价格由程序已查询或随后核实。只输出一个完整JSON对象，"
                    "不调用工具，不解释，不加代码块。以下是唯一结构："
                    '{"days":[{"day":1,"items":[{"type":"attraction","name":"候选原名","start":"10:00","end":"12:00","transport":"driving"}]}],"tips":["简短攻略"]}。'
                    "type只允许attraction,food,hotel,transport,rest。每项只写type、name、start、end、transport；不要自行填价格、坐标或营业时间。"
                    "每一天按日序写，所有时间用HH:MM。必去地点不能删除。首末日只在城市当地安排短活动，跨城日不要串不同方向；"
                    "同一地理片区连续游览；跨城专门留时间，优先公共交通(transit)；不要在同一天安排主景区及其子景点两次。城市住宿选有图库和报价线索的真实门店，可以连续住同一酒店。餐厅选同片区真实候选。"
                    "轻松慢游的远郊或跨城日只安排一个主要景点，预留长途来回和接驳时间，避免用昂贵出租车串联偏远地点。"
                    "可连续住同一家有可查房价的酒店，优先免费、公开参考价明确的景点；没有报价线索的可选景点不要硬塞。"
                    "每项保留接驳和午休，不编造时间重叠安排。完整写完所有天数，tips最多3条。"
                )},
                {"role":"user","content":f"{c['city']}，{c['days']}天，{c['request']}\n{constraint_lines(c)}\n{self._prefetch_block(c)}"}
            ]
        if c.get("self_arranged_meals"):
            messages[0]["content"]+=" 本次用户明确自行安排餐食，不推荐任何餐厅、菜品或医疗安全保证。午餐和晚餐仅用type=rest的独立时间，实际餐食由用户落实。不要写店名。请遵守独立午休及所有出行条件。"
        itinerary: dict[str, Any] | None = None
        issues: list[str] = []
        iterations = 0
        issue_signature: tuple[str, ...] | None = None
        same_streak = 0
        parse_retries = 0

        def map_draft(reason):
            self._check_cancelled()
            if c.get("edit_day") or not self._attraction_pool():
                raise AgentError(f"{reason}，无法安全补全行程，请重试。")
            self.state["map_only_plan"] = True
            self._trace(f"{reason}，已改用本次地图检索结果排程并执行完整校验", "validation")
            return {"days": [], "tips": ["本次根据地图候选自动排程，详情请查看每日安排。"]}

        for round_no in range(1, config.MAX_ITERATIONS + 1):
            if self._cancelled():
                raise AgentError("已取消规划")
            iterations = round_no
            self.round_no = round_no
            self._check_cancelled()
            parsed = None
            try:
                if self.state.get("publication_json"):
                    action = "编排行程" if round_no == 1 else "根据核验结果调整行程"
                    self._trace(f"{self._rp()}正在{action}，等待模型返回…", "prepare")
                message = self._call_llm(messages)
            except llm.LLMUnavailable:
                parsed = map_draft("模型超时或服务暂不可用")
                message = {}
            self._check_cancelled()
            tool_calls = message.get("tool_calls") or []
            if tool_calls and (round_no == config.MAX_ITERATIONS or (round_no >= 3 and
                    not c.get("edit_day") and len({p["name"] for p in self._attraction_pool()}) >= c["days"])):
                parsed = map_draft("模型多轮查询后仍未给出草稿")
                tool_calls = []

            if tool_calls:
                turn = {"role": "assistant", "content": message.get("content") or "", "tool_calls": tool_calls}
                # 服务端要求多轮工具调用携带的上下文只在这一轮请求链内使用。
                if message.get("reasoning_content"):
                    turn["reasoning_content"] = message["reasoning_content"]
                messages.append(turn)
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
            if parsed is None:
                parsed, err = schemas.parse_itinerary(text if isinstance(text, str) else "")
            if parsed is None and (parse_retries or round_no == config.MAX_ITERATIONS):
                parsed = map_draft("行程草稿未能完整解析")
            if parsed is None:
                parse_retries += 1
                truncated = self.state.pop("truncated", False)
                self._trace(f"{self._rp()}行程草稿没能按格式解析，已请模型重发", "parse_error", detail=str(err))
                self._log_detail("parse_error",{"error":str(err),"finish_reason":(self.state.get("usage") or {}).get("finish_reason"),"chars":len(str(text))})
                if self.state.get("publication_json"):
                    # Keep the previous validated draft and its repair requirements.
                    # Never feed malformed text back or contradict JSON object mode with a fenced block.
                    messages=[m for m in messages if not str(m.get("content") or "").startswith("上面的输出无法解析为结构化行程")]
                    extra="只返回完整 JSON 对象，根字段 days 必须为数组；每项仅 type/name/start/end/transport，不加代码块、价格或解释。"
                else:
                    messages.append({"role": "assistant", "content": str(text)[:1200]})
                    extra=("上一次回复达到输出长度上限。请压缩 note / weather_note，保留必要字段，确保 JSON 完整闭合。" if truncated else "请只输出一个 ```json 代码块，字段严格按模板，不要输出任何额外文字。")
                messages.append(
                    {
                        "role": "user",
                        "content": f"上面的输出无法解析为结构化行程（{err}）。{extra}",
                    }
                )
                continue
            self.state.pop("truncated", None)
            # The confirmed start date plus day number determines an omitted date.
            # Explicit conflicting dates remain untouched for validation.
            if c.get("start_date"):
                for pos,day in enumerate(parsed.get("days") or []):
                    if not day.get("date"):
                        number=day.get("day") or pos+1
                        if isinstance(number,int) and 1<=number<=int(c.get("days") or 0):
                            day["date"]=(date.fromisoformat(c["start_date"])+timedelta(days=number-1)).isoformat()
            self._normalize_publication_venues(parsed,c)
            if c.get("self_arranged_meals"):
                from . import self_meals
                try:self_meals.ensure(parsed,c)
                except ValueError as exc:raise AgentError(str(exc)) from exc
            duplicated_meals=recovery.limit_redundant_meals(parsed,c)
            if duplicated_meals:
                self._trace("严格活动时长下精简未指定的重复餐次（保留正常餐食与用户点名餐厅）："+"、".join(duplicated_meals),"validation")
            if self.publication:
                recovery.canonical_required_sights(parsed,c,self._attraction_pool())
            if c.get("local_self_drive"):
                from . import roadtrip_sources
                if not c.get("roadtrip_days") and self.publication:
                    from . import adaptive_roadtrip
                    dynamic=adaptive_roadtrip.synthesize(self,c,parsed)
                    if dynamic:c={**c,"roadtrip_days":dynamic}
                if roadtrip_sources.compile_route_days(self,parsed,c):self._trace("按确认的北疆自驾顺序、真实住宿门店、地图景点和已验证价格动态编排行程","validation")
            if not c.get("local_self_drive") and recovery.compile_slow_regional_plan(parsed,c,self._attraction_pool(),self.state.get("publication_hotel_rates") or {},self._hotel_pool()):
                self._trace("已按真实城市片区编排慢游日期，避免同日跨多个方向且返程前住回出发城市","validation")
            filled = [] if parsed.get("_publication_clustered") or c.get("local_self_drive") else recovery.fill_days(parsed, c, self._attraction_pool(),
                                        (self.state.get("prefetch") or {}).get("weather") or [])
            if filled:
                self._trace("已用本次地图候选补齐景点，涉及第 " + "、".join(map(str, filled)) + " 天", "validation")
            if c.get("visit_targets"):
                for d in parsed["days"]:
                    for item in d["items"]:
                        if item.get("type") == "attraction":
                            match = next((p for p in self._attraction_pool() if p["name"] == item.get("name")), None)
                            if match:
                                item.update(query_city=match.get("query_city"), lng=match["lng"], lat=match["lat"])
            if self.publication: recovery.remove_overlapping_subsites(parsed,c)
            inserted = recovery.ensure_visit_targets(parsed, c, self._attraction_pool(),
                                                       (self.state.get("prefetch") or {}).get("weather") or [])
            self._mark_required_cities(parsed,c)
            if inserted:
                self._trace("已补入用户点名去处：" + "、".join(inserted), "validation")
            removed = recovery.limit_visits(parsed, c, self._attraction_pool())
            if removed:
                self._trace("按每日景点上限精简了 " + "、".join(removed), "validation")

            # 时间重叠 / 结束早于开始这类纯时间问题，代码直接平移解决，
            # 免得为了挪几十分钟让模型把整份行程重写一遍（一次多等 8-12 秒）。
            if self.state.get("prefetched_plan"):
                parsed["city"] = c["city"]
                for index, day in enumerate(parsed["days"]):
                    day["day"] = index + 1
                    day["date"] = (date.fromisoformat(c["start_date"]) + timedelta(days=index)).isoformat()
                    day["weather_note"] = self._outline_weather(day["date"])
                    if (index + 1 not in filled and all(i.get("type") == "attraction" for i in day["items"])
                            and (not c.get("origin") or _same_city_name(c["origin"], c["city"]))
                            and not c.get("return_time") and not c.get("arrive_time")
                            and not any(i.get("reserved") or validator.required_place(i, c) for i in day["items"])):
                        # 模型负责挑选景点，固定预留正餐和接驳间隔，避免缺餐或无时间转场。
                        attrs = [i for i in day["items"] if i["type"] == "attraction"]
                        attrs.sort(key=lambda i: not validator.required_place(i, c))
                        day["items"] = attrs[:2]
                        if (len(day["items"]) == 1 and not filled
                                and len({p["name"] for p in self._attraction_pool()}) >= 2 * c["days"]):
                            day["items"].append(dict(type="attraction", name="", cost=0))
                        for item, (start, end) in zip(day["items"], (("09:30", "11:00"), ("14:30", "16:00"))):
                            item.update(start=start, end=end, transport="driving", indoor=None)
                        if c.get("slow_pace"):
                            day["items"].append(dict(name="午间休息", type="rest", start="13:00", end="13:45", cost=0))
            fixed_times = 0 if c.get("max_daily_hours") else validator.autofix_times(parsed)
            if fixed_times:
                self._trace(f"代码已平移 {fixed_times} 处时间，不再让模型整份重排", "validation")
            if not c.get("edit_day") and not parsed.get("_publication_clustered"):
                replaced = self._replace_placeholder_venues(parsed)
                if replaced:
                    self._trace(f"已用检索到的真实地点替换 {replaced} 个占位名称", "validation")
            # Reserve meals before assigning venues. For simple round trips the
            # first morning and last evening must also fit the intercity legs.
            if (c.get("complete_meals") and not any(c.get(k) for k in ("edit_day","must_do","arrive_time","return_time"))
                    and not any(c.get(k) for k in ("max_daily_hours","min_rest_minutes","max_walk_km"))
                    and len(parsed["days"]) > 1 and c.get("origin") and not _same_city_name(c["origin"], c["city"])
                    and c.get("transport_mode") in ("train","high_speed")
                    and not any(x.get("locked") or x.get("reserved") or validator.required_place(x,c)
                                for d in parsed["days"] for x in d["items"])):
                for idx, day in enumerate(parsed["days"]):
                    sights_today = [x for x in day["items"] if x.get("type")=="attraction"]
                    if not sights_today:
                        continue
                    slots = [("10:30","11:30"),("14:00","15:30")] if idx == 0 else [("09:30","11:00"),("14:00","15:30")]
                    day["items"] = sights_today[:2]
                    for sight,(start,end) in zip(day["items"],slots):
                        sight.update(start=start,end=end)
                    if idx < len(parsed["days"])-1:
                        day["items"].append(dict(type="hotel",name="",start="19:45",end="20:15",cost=0))
                    for start,end in (("12:00","13:00"),("17:30","18:30")):
                        day["items"].append(dict(type="food",name="",start=start,end=end,cost=0))
            venue_issues = [] if parsed.get("_roadtrip_compiled") else self._select_venues(parsed, c)
            if not parsed.get("_roadtrip_compiled") and self._prefer_priced_sights(parsed,c):
                venue_issues=self._select_venues(parsed,c)
                self._trace("已优先使用同片区公开票价可查的候选","validation")
            if not c.get("local_self_drive") and not parsed.get("_publication_clustered") and recovery.optimize_publication_days(parsed,c,(self.state.get("prefetch") or {}).get("weather") or []):
                self._trace("已按实际地点坐标重新排列跨城日期，减少折返","validation")
                for day in parsed["days"]: day["weather_note"]=self._outline_weather(day["date"])
            swaps = 0 if parsed.get("_roadtrip_compiled") else self._swap_for_weather(parsed, c)
            if swaps:
                self._trace(f"代码已按天气/室内偏好/宠物要求替换 {swaps} 个景点为检索到的候选", "validation")
            dropped = validator.autofix_duplicates(parsed, c)
            if dropped:
                self._trace(f"代码已删除 {dropped} 个跨天重复的景点", "validation")
            dup_swapped = self._replace_duplicate_attractions(parsed)
            if dup_swapped:
                self._trace(f"代码已把 {dup_swapped} 个跨天重复景点换成其他候选", "validation")
            # 海外博物馆缺少营业表时留出开馆余量，不把默认时间当作已核实的开放时间。
            if config.is_overseas(c["city"]) and not c.get("edit_day"):
                for day in parsed["days"]:
                    for item in day["items"]:
                        if (item.get("type") == "attraction" and not item.get("open_time")
                                and not item.get("reserved") and not item.get("locked")
                                and re.search(r"博物馆|纪念馆|美术馆|museum|musée|mémorial|gallery", item["name"], re.I)):
                            if (item.get("start"), item.get("end")) == ("09:30", "11:00"):
                                item["start"] = "10:00"
                            item["note"] = " · ".join(filter(None, (item.get("note"), "开放时段待核实")))
            # 单日「园内步行」是硬上限：带老人/小孩时由代码直接钳制，并把提示写进小贴士
            for notice in validator.autofix_walk_limit(parsed, c):
                self._trace(f"代码已钳制步行量：{notice}", "validation")
                parsed["tips"] = list(parsed.get("tips") or []) + [notice]
            mode_fixed = validator.autofix_route_mode(parsed, router=self._validate_router)
            if mode_fixed:
                self._trace(f"代码已把 {mode_fixed} 段耗时超过 2 小时的步行/公交改为驾车", "validation")
            trimmed = 0 if c.get("max_daily_hours") else validator.autofix_dwell(parsed, c, router=self._validate_router)
            if trimmed:
                self._trace(
                    f"代码已按单日 8 小时上限压缩 {trimmed} 个景点的游览时长，不再整份重排",
                    "validation",
                )
            moved = 0 if c.get("max_daily_hours") else validator.autofix_hours(parsed)
            if moved:
                self._trace(f"代码已把 {moved} 个景点的时间挪进营业时段", "validation")
            # 末站到当晚住宿太远（夜里折返）时，就近换一家检索到的真实酒店
            for notice in ([] if parsed.get("_roadtrip_compiled") else self._swap_far_hotel(parsed, c)):
                self._trace(f"代码已就近换酒店：{notice}", "validation")
                parsed["tips"] = list(parsed.get("tips") or []) + [notice]

            for day in parsed["days"]:
                day["items"].sort(key=lambda i: validator.parse_hm(i.get("start")) or 1440)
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
            if active_schedule.limit_minutes(c):
                # Resolve source-backed opening windows before moving any actual stop.
                pricing.apply(parsed, c, self._poi_candidates(), self.state.setdefault("price_cache", {}))
            leg_cost, leg_notes = self._leg_transport(parsed)
            if active_schedule.limit_minutes(c):
                repaired=active_schedule.repair(parsed,c)
                if repaired["issues"]:
                    prior_routes={k:self.state.get(k) for k in ("route_issues","leg_by_day")}
                    def measured_trial(trial):
                        measured_cost,measured_notes=self._leg_transport(trial)
                        return measured_cost,measured_notes,list(self.state.get("route_issues") or [])
                    fallback=recovery.trim_optional_local_day(parsed,c,measured_trial)
                    if fallback:
                        accepted,leg_cost,leg_notes,remaining,removed,repaired=fallback
                        parsed.clear();parsed.update(accepted)
                        self.state["route_issues"]=remaining
                        self._trace(f"严格活动上限：实测重排后保留必去、午休及正餐，本版不安排非指定可选景点「{removed}」","validation")
                    else:
                        self.state.update(prior_routes)
                self.state["route_issues"]=active_schedule.remove_resolved_route_issues(
                    self.state.get("route_issues") or [],repaired["solved"])
                self.state["route_issues"].extend(repaired["issues"])
                if repaired["changed"]:
                    self._trace(f"已按用户单日活动上限、营业与实测接驳重排 {repaired['changed']} 处时段，保留必去地点、午休和入住","validation")
            else:
                capacity_fixed=recovery.fit_cross_city_capacity(parsed,c)
                if capacity_fixed:
                    leg_cost,leg_notes=self._leg_transport(parsed)
                    self._trace(f"已按实测跨城接驳和每日8小时上限微调 {capacity_fixed} 处游览停留，保留必去景点","validation")
                adjusted=recovery.fit_verified_route_gaps(parsed,c)
                if adjusted:
                    leg_cost,leg_notes=self._leg_transport(parsed)
                    self._trace(f"已依据实测路线平移 {adjusted} 个时段并重新校验接驳","validation")
                if recovery.ensure_publication_rest(parsed,c):
                    self._trace("已在不占用已核实接驳的空档补充午间休息","validation")
            # 即使最终因校验未通过而停在 max_iterations，也要把最后一稿的估算车费落回明细，
            # 否则模型漏写 transport 条目时 transport 桶会一直是 0。
            self.state["leg_transport"] = (leg_cost, leg_notes)
            # 交通明细按路线汇总；酒店、餐厅和景点由独立价格查询处理。
            transport_added = 0
            if leg_cost > 0:
                transport_added = _ensure_transport_items(parsed, self.state.get("leg_by_day") or {})
                if transport_added:
                    self._trace(f"已整理 {transport_added} 天的交通条目", "validation")
            if not active_schedule.limit_minutes(c):
                pricing.apply(parsed, c, self._poi_candidates(), self.state.setdefault("price_cache", {}))
            extra_fare = validator.autofix_transport(parsed)
            if extra_fare:
                self._trace(f"代码已为 {extra_fare} 天补上估算车费（当天有付费出行但路线没报价）", "validation")
            if config.is_overseas(c["city"]):
                for _, _, item in tools.iter_cost_items(parsed):
                    if (item.get("type") == "transport"
                            and item.get("transport") not in ("walking", "bicycle")):
                        item.update(cost=None, cost_basis="unknown", price_pending=True,
                                    note="已查路线，未取得当地车费")
                leg_cost, leg_notes = 0.0, []
                self.state["leg_transport"] = (leg_cost, leg_notes)
            longhaul_cost = self._longhaul_budget(c) + (c.get("rental_daily_cap",0)*c["days"]+c.get("roadtrip_extra_cap",0) if c.get("local_self_drive") else 0)
            # 车费已经写进明细条目时就不能再当 extra_transport，否则预算会重复计算
            issues = validator.validate(parsed, c, router=self._validate_router,
                                        extra_transport=(0.0 if transport_added else leg_cost) + longhaul_cost)
            if self.publication:
                unknown_prices=[str(item.get("name")) for _,_,item in tools.iter_cost_items(parsed)
                                if item.get("price_pending") or item.get("cost_basis")=="unknown"]
                if unknown_prices:
                    issues.append("这些地点没有可靠报价，不能出稿："+ "、".join(dict.fromkeys(unknown_prices[:12]))+
                                  "。优先从同片区、已有营业和报价依据的候选中替换可选地点；保留指定必去地点，不得捏造价格。")
            # 室内候选确实不够时，这条约束无论模型怎么改都过不了：豁免重排，改为明确告知用户，
            # 否则会一路空转到迭代上限（E01 的 max_iterations 就是这么来的）。
            indoor_note = self._indoor_shortfall(parsed, c)
            if indoor_note:
                before = len(issues)
                issues = [issue for issue in issues if "室内为主" not in issue]
                if len(issues) < before:
                    self._trace(f"代码判定室内候选不足，不再为这条约束重排：{indoor_note}", "validation")
                if indoor_note not in (parsed.get("tips") or []):
                    parsed["tips"] = list(parsed.get("tips") or []) + [indoor_note]
            issues.extend(venue_issues)
            issues.extend(self.state.get("route_issues", []))
            unverified = self._unverified_venues(parsed)
            if unverified:
                issues.append(
                    "以下地点未在地图检索结果中找到：" + "、".join(unverified[:5])
                    + "。请搜索并换成真实景点/餐厅/酒店名称；找不到就明确取消，不得编造。"
                )
            if _osm_only(c or {}) and _unsupported_local_transit(parsed):
                issues.append("当前地图查不到公交/地铁线路；请改用已核实的步行或驾车路线，不能编造公交车程和票价")
            if any("续住" in str(item.get("note") or "") or "加住" in str(item.get("note") or "")
                   for day in parsed.get("days") or [] for item in day.get("items") or []):
                issues.append("行程备注提到续住/加住，但房费可能没有单列；请去掉未经确认的续住承诺，或增加对应住宿费用条目")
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
                if self.state.get("map_only_plan") or (not c.get("edit_day") and
                        len({p["name"] for p in self._attraction_pool()}) < c["days"] and
                        any("没有任何景点" in issue for issue in issues)):
                    break
                if same_streak >= 2:
                    self._trace(
                        f"{self._rp()}同一组问题已连续 {same_streak + 1} 轮未改善，"
                        "停止重排以免空转到上限（节省时间与接口费用）",
                        "give_up",
                    )
                    break
                if self.state.get("publication_json"):
                    messages=messages[:2]
                    messages.append({"role":"user","content":"这是上一轮经实际地图、路线和价格校验的行程草稿。保留通过校验的地点，重点修复下方问题。verified_price为全团金额；unavailable表示不可用，非必去地点应删除或替换；route_minutes为实际接驳耗时。只输出第一条消息要求的字段，不要输出这些校验字段：\n"+self._publication_repair_draft(parsed)})
                else:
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
        self._annotate_cost_basis(itinerary)
        code_changes = collect_code_changes(itinerary)
        if self.state.get("weather_unavailable"):
            for day in itinerary.get("days", []):
                day["weather_note"] = "天气待核实"
        # 小贴士里的金额是模型自己算的，和明细必然对不上：只留文字建议，金额一律删掉
        itinerary["tips"] = _merge_tags(
            _sanitize_tips(itinerary.get("tips") or []), _reservation_tips(itinerary)
        )
        status = ("max_iterations" if issues else "ok") if itinerary.get("days") else "failed"
        if status == "ok" and not (self.state.get("prefetch") or {}).get("pois"):
            issues.append("地图服务未返回可核实的地点，行程地点和坐标尚未核实")
            status = "max_iterations"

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
            info = long_haul.apply(itinerary, c, distance, origin_coord, dest_coord, realtime=False)
        else:
            info = None
        if info:
            previous_route_issues = set(self.state.get("route_issues") or [])
            for d in itinerary.get("days", []):
                if self.publication:
                    d["items"]=[x for x in d.get("items",[]) if not (x.get("type")=="transport" and x.get("auto_fixed") and not x.get("long_haul") and not x.get("roadtrip_anchor"))]
                for x in d.get("items", []):
                    x.pop("route", None)
                    x.pop("route_minutes", None)
            if self.publication:
                from . import airport_gateway
                if airport_gateway.required(itinerary,c):
                    try:
                        def gateway_measure(a,b):                            self._check_cancelled()
                            def query(origin,destination):
                                return self._validate_router("plan_route",{"origin_lng":origin[0],"origin_lat":origin[1],"dest_lng":destination[0],"dest_lat":destination[1],"mode":"driving"})
                            return airport_gateway.measure_domestic(a,b,query)                        itinerary=airport_gateway.install(itinerary,c,gateway_measure)
                        reused=sum(bool((i.get("gateway_route") or {}).get("cached_reference")) for d in itinerary.get("days") or [] for i in d.get("items") or [])
                        self._trace("已用实际国内地图核对机场航站区与双向接驳"+(f"（{reused}段同日精确路线参考）" if reused else "")+"；取还车和值机时序为计划缓冲，非订单承诺","validation")
                    except airport_gateway.GatewayConflict as exc:
                        issues.append("机场取还车："+str(exc))
                        if status=="ok":status="needs_adjustment"
                        self._trace("机场取还车："+str(exc),"issue")
                from . import passenger_gateway
                if passenger_gateway.required(itinerary,c):
                    try:
                        def passenger_measure(a,b):                            self._check_cancelled()
                            mode=passenger_gateway.transfer_mode(c)                            def query(origin,destination):                                return self._validate_router("plan_route",{"origin_lng":origin[0],"origin_lat":origin[1],"dest_lng":destination[0],"dest_lat":destination[1],"mode":mode})                            # Metro reference is not a driving-cache entry. A legacy                            # transit result lacking stations or actual fare is rejected.                            return query(a,b) if mode=="transit" else airport_gateway.measure_domestic(a,b,query,require_fare=True)                        itinerary=passenger_gateway.install(itinerary,c,passenger_measure)
                        self._trace("已核对普通飞机旅客现役航站区、双向实测接驳及值机缓冲；不代叫车或冒称确认航班","validation")
                    except airport_gateway.GatewayConflict as exc:
                        issues.append("普通旅客机场接驳："+str(exc))
                        if status=="ok":status="needs_adjustment"
                        self._trace("普通旅客机场接驳："+str(exc),"issue")
            final_leg_cost,final_leg_notes=self._leg_transport(itinerary)
            if active_schedule.limit_minutes(c):
                final_repair=active_schedule.repair(itinerary,c)
                self.state["route_issues"]=active_schedule.remove_resolved_route_issues(
                    self.state.get("route_issues") or [],final_repair["solved"])
                self.state["route_issues"].extend(final_repair["issues"])
                if final_repair["changed"]:
                    self._trace(f"已按实际去返程时刻重新安排 {final_repair['changed']} 处活动，保留地点及固定交通","validation")
            if self.publication:
                self.state["leg_transport"]=(final_leg_cost,final_leg_notes)
                _ensure_transport_items(itinerary,self.state.get("leg_by_day") or {})
            issues = [msg for msg in issues if msg not in previous_route_issues]
            # Long-haul placement may remove a last-day sight after the first            # validation pass. Discard a duplicate warning only when the final            # itinerary no longer contains that duplicate.            attraction_counts = {}            for day in itinerary.get("days") or []:                for item in day.get("items") or []:                    if item.get("type") == "attraction":                        name = str(item.get("name") or "").strip()                        attraction_counts[name] = attraction_counts.get(name, 0) + 1            issues = [msg for msg in issues if not (                (match := re.match(r"^「(.+?)」在行程中出现 \d+ 次", str(msg)))                and attraction_counts.get(match.group(1), 0) <= 1            )]            issues.extend(self.state.get("route_issues") or [])
            if not issues:
                status = "ok"
            travel_issues = long_haul.feasibility_issues(itinerary, info)
            if travel_issues:
                issues.extend(travel_issues)
                if status == "ok":
                    status = "needs_adjustment"
                for issue in travel_issues:
                    self._trace(f"{self._rp()}大交通可行性：{issue}", "issue", detail=issue)
            if info.get("source") == "amap":
                price_note = f"票价来自高德实时查询（{info.get('queried_at')}，往返约 {info['total']:.0f} 元）"
            elif info.get("source") == "published_reference":
                price_note=f"当前公开航线时刻示例、目标票价预算上限（往返 {info['total']:.0f} 元）" if info.get("future_reference") else f"实际日期公开航班时刻及航线市场参考价（往返预算预留 {info['total']:.0f} 元）"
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
        # 校验前已经由代码写进明细的，这里不再重复追加（否则同一天车费会算两遍）
        has_paid_transport = any(
            str(item.get("type") or "") == "transport" and (self._num(item.get("cost")) or 0) > 0
            for day in itinerary.get("days") or []
            for item in day.get("items") or []
        )
        if leg_cost > 0 and not has_paid_transport:
            by_day = self.state.get("leg_by_day") or {}
            if not by_day:
                by_day = {0: leg_cost}
            _ensure_transport_items(itinerary, by_day)

        # 租车/保险与按实测里程计算的油费路桥费分别入账。
        if c.get("local_self_drive") and c.get("rental_daily_cap") and itinerary.get("days"):
            first=itinerary["days"][0]["items"]
            if not any(it.get("roadtrip_rental") for it in first):
                first.append(dict(type="transport",name="全程租车及基础保险预算",cost=round(c["rental_daily_cap"]*c["days"],1),cost_basis="estimated",note="车型与取还车日期确认后按实际订单结算；不含已单列的燃油、路桥费",roadtrip_rental=True))
        if c.get("local_self_drive") and c.get("roadtrip_extra_cap") and itinerary.get("days"):
            itinerary["days"][0]["items"].append(dict(type="transport",name="环湖燃油、停车与机动预留",cost=c["roadtrip_extra_cap"],cost_basis="estimated",note="自驾环湖约90公里、停车与临时路况预算预留，实际按消费结算"))
        if c.get("local_self_drive"):
            for day in itinerary.get("days") or []:
                for it in day.get("items") or []:
                    if it.get("type")=="transport" and not it.get("long_haul") and not it.get("roadtrip_rental") and ("市内交通" in str(it.get("name")) or "跨城及市内接驳" in str(it.get("name"))):
                        it["name"]="自驾燃油及路桥费预算"
                        it["note"]="按地图已规划实际路段每公里约1元预算；停车与路况变化留机动金"
        # 最终花费只认明细逐项累加，不再用日单价公式
        budget = tools.summarize_cost(itinerary)
        if leg_notes:
            budget["route_note"] = "点间交通费按路线估算并已写入当天的交通条目"
        from . import budget_intent
        cap = budget_intent.effective_cap(c)
        budget = tools.apply_cap(budget, cap)
        budget["remaining_for_unpriced"] = round(max(0, cap - budget["known_total"]), 1) if cap else None
        missing = {}
        for _, _, item in tools.iter_cost_items(itinerary):
            if item.get("price_pending") or item.get("cost_basis") == "unknown":
                kind = {"hotel": "住宿", "food": "餐饮", "meal": "餐饮", "attraction": "门票", "transport": "交通"}.get(item.get("type"), "其他")
                missing[kind] = missing.get(kind, 0) + 1
        budget["pending_by_category"] = missing
        budget["budget_status"] = ("over" if budget.get("over") else "incomplete" if budget.get("missing_count") else "within_estimate")
        budget["budget_verified"] = not budget.get("missing_count") and not budget.get("estimated_items") and not budget.get("over")
        if budget.get("missing_count"):
            counts = "、".join(f"{key}{n}项" for key, n in missing.items())
            issues.append(f"费用尚有 {budget['missing_count']} 项未核实（{counts or '见明细'}）；"
                          f"已计入小计 {budget['known_total']:.0f} 元，不代表总费用，无法确认符合预算。"
                          + (f"剩余预算 {budget['remaining_for_unpriced']:.0f} 元需覆盖所有未核实项。" if cap else ""))
            if status == "ok":
                status = "needs_adjustment"
        if itinerary.get("days"):
            travel_tips = []
            if c.get("local_self_drive"):
                travel_tips.extend([
                    "租车：优先紧凑/中型SUV；确认异地限制、基础保险、车损免赔、押金及还车油量；取车检查轮胎、备胎、灯光和拍照留档。",
                    "驾驶：长途每天实驾尽量不超过8小时，每约2小时在正规服务区休息；两人如均持有效驾照可轮换。山路、连续转场避免夜间疲劳驾驶。",
                    "喀纳斯与禾木：夏季私家车通常不能驶入核心区，停车游客中心，按景区区间车运营及住宿接送安排携带一晚随身行李；不要尝试开车进村。",
                    "赛里木湖：2026公开政策5座及以下车辆服务费120元/车，门票另购；出发前按官方小程序最新放票规则预约自驾车，约不到则乘区间车。",
                    "住宿：远期房价为订房预算上限而非订单报价；预订时查看最近卫生及隔音差评、无烟房、独立卫浴、热水和必要的停车/接驳，达不到标准换同片区同品质备选。",
                ])
            if missing:
                travel_tips.append("出发前核对待核实的酒店房价、餐饮人均和景点门票，确认全部支出后再预订。")
            if c.get("visit_targets"):
                named = "、".join(t["name"] for t in c["visit_targets"])
                travel_tips.append(f"{named}：出发前核对景区开放、区间交通和跨城返程安排；实际车程变化时预留接驳余量。")
            if self.state.get("weather_unavailable"):
                travel_tips.append("天气尚未核实，出发前查看目的地天气并准备室内备选。")
            if self.publication:
                booking=list(dict.fromkeys(it.get("name") for day in itinerary.get("days") or [] for it in day.get("items") or [] if it.get("needs_booking")))
                if booking:travel_tips.append("预约："+"、".join(booking)+"，按照行程日期在官方购票或预约渠道实名办理，入场携带身份证。")
                travel_tips.append("出行：保存离线旅行手册、酒店地址与电子票；跨城接驳日提前按时间轴出发。")
                if c.get("start_date","")[5:7] in ("11","12","01","02","03") and c.get("visit_targets"):
                    travel_tips.append("冬季户外：穿保暖分层衣物和防滑鞋，山地景区以开放区域为准；遇到冰雪封路时使用当日市内备选。")
                if info and info.get("source")=="published_reference":travel_tips.append("航班：未来日期先以手册所列航线和时段参考筛选直飞航班，实际出票时选择相近时刻、出发前至少两小时到机场。" if info.get("future_reference") else "航班：按手册航班号购买经济舱，出发前至少两小时抵达机场；机上正餐与机场接驳已纳入大交通预算。")
            if not itinerary.get("tips") and not travel_tips:
                travel_tips.append("出发前核对各站开放时间、预约要求与交通时间，并保存离线行程。")
            itinerary["tips"] = _merge_tags(itinerary.get("tips") or [], travel_tips)
        if self.publication:
            final_names={str(it.get("name") or "") for day in itinerary.get("days") or [] for it in day.get("items") or [] if it.get("name")}
            all_tips=" ".join(str(t) for t in itinerary.get("tips") or [])+" "+str(itinerary.get("summary") or "")
            excluded={str(p.get("name") or "") for _,p in self._poi_candidates()}
            itinerary["guide_excluded_places"]=sorted(n for n in excluded if n and n in all_tips and not any(n in name or name in n for name in final_names))
            from . import preparation
            guide_context={"itinerary":itinerary,"constraints":c,"status":status,"trace":self.state.get("trace_log") or []}
            itinerary["tips"]=preparation.guide_tips(guide_context)
            itinerary["summary"]=preparation.filter_execution_tip(guide_context,itinerary.get("summary"))
        if budget.get("over") and status in ("ok", "needs_adjustment"):
            note = (f"行程预计合计 {budget['total']:.0f} 元，超过设定的 {cap:.0f} 元"
                    f"（超 {budget['over_by']:.0f} 元）；可改更省钱的交通方式或住宿，或提高预算")
            if note not in issues:
                issues.append(note)
            if status == "ok":
                status = "needs_adjustment"
            self._trace(f"{self._rp()}预算超支：{note}", "issue", detail=note)
        elapsed = round(time.time() - started, 1)
        tool_calls = self.state.get("tool_call_count", 0)
        cache_hits = self.state.get("cache_hits", 0)
        self._trace(
            f"【完成】状态：{zh_labels.status(status)}｜迭代 {iterations} 次｜工具调用 {tool_calls} 次｜"
            f"耗时 {elapsed} 秒｜已计入小计 {budget.get('total')} 元",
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
            "code_changes": code_changes,
            "usage": self.state.get("usage", {}),
        }
        result["map_only_plan"] = bool(self.state.get("map_only_plan"))
        result["map_sources"] = sorted({v["map_provider"] for v in self.state["tool_results_cache"].values()
                                        if v.get("success") and v.get("map_provider")})
        attempts = [a for v in self.state["tool_results_cache"].values() for a in v.get("map_attempts", [])]
        if not config.is_overseas(c["city"]) and "amap" not in result["map_sources"]:
            amap_failures = list(dict.fromkeys(a["reason"] for a in attempts if a["provider"] == "amap" and not a["ok"]))
            if amap_failures:
                map_note = "高德地图查询未成功，已回退其他地图：" + "；".join(amap_failures[:2])
            elif not config.AMAP_KEY:
                map_note = "本次运行未读取到高德 Web 服务 Key，已使用其他地图；请核对运行环境配置。"
            elif "amap" not in config.map_candidates(c["city"]):
                map_note = "当前 MAP_PROVIDER / MAP_PROVIDER_ORDER 设置未选择高德，已使用配置中的地图服务。"
            else:
                map_note = "本次未取得高德地图数据，请检查地图来源和接口配置。"
            result["map_notice"] = map_note
            if amap_failures and map_note not in issues:
                issues.append(map_note)
        result["markdown"] = render_markdown(result)
        return result


    # ------------------------------------------------------------------ #
    # 两段式：先出大纲（3-5 秒），再复用同一份缓存跑完整规划
    # ------------------------------------------------------------------ #


    def run_two_stage(
        self,
        request: str,
        constraints: dict[str, Any],
        on_outline: Callable[[dict[str, Any] | None], None] | None = None,
    ) -> dict[str, Any]:
        """优先展示预取景点的参考顺序。预览不另发模型请求，也不会阻塞终稿。"""
        started = time.time()
        c = self._setup(request, constraints)
        self._check_cancelled()
        if on_outline is not None:
            try:
                outline = self._build_outline(c, started)
                if outline:
                    self.state["outline_seconds"] = round(time.time()-started, 2)
                    on_outline(outline)
            except Exception:
                _detail_logger.exception("outline_callback_failed")
        self._check_cancelled()
        result = self._plan_loop(c,started)
        result["outline_seconds"] = self.state.get("outline_seconds")
        return result

    def _build_outline(self, c: dict[str, Any], started: float) -> dict[str, Any] | None:
        days = self._fallback_outline(c)
        if not days:
            return None
        itinerary = {
            "city": c["city"],
            "summary": "根据已查到的地点生成的预览。具体时间与费用以终稿为准。",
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

    def _outline_weather(self, day_date: str) -> str:
        for row in (self.state.get("prefetch") or {}).get("weather") or []:
            if str(row.get("date")) != day_date:
                continue
            low, high = row.get("min_temp"), row.get("max_temp")
            if low is None or high is None:
                return ""
            tail = {True: "适合户外", False: "优先室内"}.get(row.get("is_outdoor_ok"), "天气待核实")
            return f"{float(low):.0f}~{float(high):.0f}℃，{tail}"
        return ""

    def _fallback_outline(self, c: dict[str, Any]) -> list[dict[str, Any]]:
        """用预取的候选地点做临时分组，同一天优先邻近地点，不声称已验证通勤时间。"""
        pois: list[dict[str, Any]] = []
        seen: set[str] = set()
        pools = (self.state.get("prefetch") or {}).get("pois", {})
        for kw, items in pools.items():
            if kw.split("·")[-1] in {"美食", "酒店"}:
                continue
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
        for index in range(int(c["days"])):
            items: list[dict[str, Any]] = []
            cross = bool(c.get("origin")) and not _same_city_name(c["origin"],c["city"])
            subset = slots
            if cross and int(c["days"]) > 1:
                if index == 0:
                    subset = slots[1:]
                elif index == int(c["days"])-1:
                    subset = slots[:1]
            for begin, end, transport in subset:
                candidates = []
                for i, candidate in enumerate(pois):
                    hours = str(candidate.get("open_time") or "")
                    windows = validator.opening_windows(hours)
                    if windows and not any(a <= validator.parse_hm(begin) and validator.parse_hm(end) <= b for a,b in windows):
                        continue
                    if (start_date+timedelta(days=index)).weekday() in validator.closed_weekdays(hours):
                        continue
                    indoor = validator.is_indoor(candidate)
                    if c.get("no_mountain") and any(k in candidate["name"] for k in ("山","峰","岭")):
                        continue
                    prev = items[-1] if items else c
                    distance = long_haul.haversine_km((prev.get("lng"),prev.get("lat")) if prev.get("lng") is not None and prev.get("lat") is not None else None,
                                                     (self._num(candidate["lng"]), self._num(candidate["lat"])))
                    candidates.append((bool(c.get("indoor") and not indoor), distance or 0., i))
                if not candidates:
                    continue
                poi = pois.pop(min(candidates)[2])
                items.append(
                    {
                        "type": "attraction",
                        "name": str(poi.get("name")),
                        "query_city": poi.get("query_city"),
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
                continue
            day_date = (start_date + timedelta(days=index)).isoformat()
            days.append(
                {
                    "day": index + 1,
                    "date": day_date,
                    "weather_note": self._outline_weather(day_date),
                    "items": items,
                }
            )
        if c.get("visit_targets"):
            recovery.ensure_visit_targets({"days": days}, c, self._attraction_pool(),
                                          (self.state.get("prefetch") or {}).get("weather") or [])
        return days


# --------------------------------------------------------------------------- #
# 交付层：Markdown 行程单
# --------------------------------------------------------------------------- #
TYPE_LABELS = zh_labels.ITEM_TYPE_LABELS
TRANSPORT_LABELS = zh_labels.TRANSPORT_LABELS


def render_markdown(result: dict[str, Any], *, include_diagnostics: bool = False) -> str:
    """Reader-facing magazine text. Engineering traces are opt-in, not part of an export."""
    from . import journal, preparation
    v=journal.overview(result); c=result.get("constraints") or {}
    itinerary=result.get("itinerary") or {}
    lines=[f'# {v["city"].removesuffix("市")} · 私人旅行杂志', "", "SUIFENG / PRIVATE TRAVEL JOURNAL", "",
           f'**{v["start"]} · {v["count"]} 天 · {v["people"]} 人同行 · {v["pace"]}**',
           f'出发地：{v["origin"] or "未指定"}  |  状态：{v["status"]}', "",
           f'**已计价小计 {journal.money(v["total"])} · 总预算 {journal.money(v["cap"])}**',
           journal.budget_caption(v), ""]
    if v["summary"]: lines.extend(["> "+v["summary"],""])
    lines.extend(["## 每日行程",""])
    for n,day in enumerate(v["days"],1):
        lines.extend([f'### 第{n}天 · {journal.day_title(day)}',
                      f'{journal.text(day.get("date"),"日期待定")} · {journal.weather(day)}',""])
        photos=journal.day_photos(day,1)
        if photos: lines.extend([f'本日影像：{photos[0][0]}（地图地点配图见 PDF/随身版）',""])
        for item in day.get("items") or []:
            if journal.accounting(item): continue
            kind=zh_labels.item_kind(item)
            lines.append(f'**{journal.span(item)} · {journal.text(item.get("name"),"未命名地点")}**  ·  {kind}  ·  {journal.price(item)}')
            note=journal.item_notes(item)
            mode=journal.item_mode(item)
            if note or mode: lines.append("  "+ " · ".join(filter(None,(mode,note))))
            lines.append("")
    lines.extend(["## 住宿",""])
    for d in v["days"]:
        hotels=[i for i in d.get("items") or [] if i.get("type") in ("hotel","accommodation")]
        if not hotels and int(d.get("day") or 0)<v["count"]:
            lines.append(f'- {d.get("date") or "日期待定"}：住宿待确认，房费未知。')
        for it in hotels:
            lines.append(f'- {d.get("date") or "日期待定"} · {journal.text(it.get("name"))} · {journal.price(it)} · {journal.item_notes(it,include_hotel_quality=True)}')
    lines.extend(["","## 预算明细","", "| 项目 | 金额 |", "| --- | --- |"])
    for key,val in v["budget"].get("breakdown",{}).items():
        lines.append(f'| {zh_labels.budget_item(key)} | {journal.money(val)} |')
    lines.extend([f'| **已计价小计** | **{journal.money(v["total"])}** |',"",journal.budget_caption(v),""])
    for _,d,it in tools.iter_cost_items(itinerary):
        if journal.price_pending(it): lines.append(f'- 第 {d.get("day")} 天 · {it.get("name")} · {journal.price(it)}')
    lines.extend(preparation.markdown_lines(result))
    lines.extend(["","## 出发攻略",""])
    for issue in v["issues"]: lines.append("- 待确认："+issue)
    for tip in v["tips"]: lines.append("- "+tip)
    if not v["issues"] and not v["tips"]: lines.append("- 出发前核实开放、预约、天气和交通。")
    lines.extend(["","---","",("离线样册，未查询地图或天气。" if result.get("example") else
                  "市内草稿，未查询地图或天气。" if result.get("draft") else
                  f'数据来源：{config.LLM_LABEL} / '+ " / ".join(str(x) for x in result.get("map_sources") or [config.map_provider()])+" / Open-Meteo。参考价格非实际付款。")])
    if include_diagnostics:
        lines.extend(["","## 执行过程","", "（仅供开发验收）","","```text"])
        lines.extend(str(e.get("line","")) for e in (result.get("trace") or [])[-30:] if zh_labels.is_key_trace(e))
        lines.append("```")
    return "\n".join(lines)
