"""Turn the actual itinerary into a dated, source-linked, user-confirmed departure checklist.

No external transactions, invented booking windows or implicit reservation claims.
The suggested dates are planning reminders, not venue/operator deadlines.
"""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import math
from urllib.parse import urlsplit

from . import booking_window, budget_intent, config, tools, visitor_rights

CHECKED_KEY = "_preparation_checked"
STAGES = ("尽早办理", "出发前两天", "出发当天")
HOTELS = ("hotel", "accommodation")
MEALS = ("food", "meal", "restaurant")
NOTICE = "建议办理日仅用于安排准备工作，不是开售或截止时间。完成标记由你自行确认，随风不会代下单、查验订单或保证余票。"


def _s(value):
    return str(value).strip() if value is not None else ""


def _date(value):
    try:
        return date.fromisoformat(_s(value))
    except (ValueError, TypeError):
        return None


def _due(day, offset=0):
    return (day + timedelta(days=offset)).isoformat() if day else ""


def _identity(item):
    # Names alone are insufficient for outlets with the same name.
    return (_s(item.get("name")).casefold(), _s(item.get("address")),
            _s(item.get("lng")), _s(item.get("lat")))


def _timing(item):
    return "–".join(t for t in (_s(item.get("start")), _s(item.get("end"))) if t)


def _url(value):
    value = _s(value)
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    return ""


def _links(items, category):
    items = list(items)
    links = []
    distinct = len({_s(x.get("name")) for x in items}) > 1
    price_label={"transport":"购票参考","hotel":"房价参考","ticket":"门票信息"}.get(category,"价格参考")
    if category == "opening":
        fields=(("opening_url","开放公告"),("venue_url","场馆信息"),("website","地点网站"),("booking_url","预约说明"),("booking_source","预约渠道公告"),("official_location_url","机构地址来源"))
    elif category == "dietary":
        fields=(("menu_url","菜单参考"),("venue_url","餐厅信息"),("website","餐厅网站"))
    else:
        fields=(("booking_url","预约说明"),("booking_source","预约渠道公告"),("schedule_url","班次时刻参考"),("price_url",price_label),("official_location_url","机构地址来源"),
                ("venue_url","场馆 / 门店信息"),("website","地点网站"),("menu_url","菜单参考"))
    for item in items:
        for key,label in fields:
            url = _url(item.get(key))
            if url and not any(x["url"] == url for x in links):
                links.append({"label": (_s(item.get("name"))+" · " if distinct else "")+label, "url": url})
    return links

def _price(items):
    total = 0.0
    estimated = False
    reference_source = True
    for item in items:
        amount = tools._to_float(item.get("cost"))
        basis = _s(item.get("cost_basis")).lower()
        if (amount is None or not math.isfinite(amount) or amount < 0 or item.get("price_pending") or basis in ("unknown","未核实","待核实")
                or any(w in _s(item.get("note")) for w in ("票价未核实", "价格未核实", "价格未知"))):
            return "尚无完整价格依据"
        if amount == 0 and basis not in ("free", "免费") and "免费" not in _s(item.get("note")):
            return "尚无明确收费依据"
        total += amount
        estimated |= basis not in ("confirmed", "free", "免费")
        reference_source &= bool(item.get("price_source") or item.get("price_url"))
    if total == 0:
        return "已有免费依据（不代表无需预约）"
    if all(item.get("user_confirmed_hotel") is True for item in items):
        return f"全组 ¥{total:,.2f}".rstrip("0").rstrip(".")+" · 本人确认金额，随风未核订单或库存"
    if any(item.get("reference_budget_cap") for item in items):
        return f"全组参考 ¥{total:,.2f}".rstrip("0").rstrip(".")+" · 含订房预算上限，非房价或库存"
    return f"全组参考 ¥{total:,.2f}".rstrip("0").rstrip(".") + (" · 含估算，非订单" if estimated else " · 来源金额，非订单" if reference_source else " · 计划金额，非订单")


def _digest(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:24]


def _city(value):
    return _s(value).removesuffix("市").casefold()


def _direction(item):
    direction = item.get("long_haul")
    if direction in ("outbound", "departure"):
        return "outbound"
    if direction in ("inbound", "return"):
        return "inbound"
    name = _s(item.get("name"))
    if item.get("type") == "transport":
        if name.startswith("去程："):
            return "outbound"
        if name.startswith(("返程：", "回程：")):
            return "inbound"
    return ""


def build(result, *, today=None):
    """Derive a preparation checklist from the CURRENT plan; only explicit user marks count."""
    today = today or date.today()
    c = result.get("constraints") or {}
    it = result.get("itinerary") or {}
    days = it.get("days") or []
    reference_date=c.get("reference_date") is True
    reference_scope=bool(c.get("scope_reference") is True or c.get("transport_reference") is True)
    reference_budget=c.get("budget_reference") is True
    reference_plan=reference_date or reference_scope or reference_budget
    demo = bool(result.get("example") or result.get("draft") or reference_plan)
    hidden=bool(it.get("_preparation_hidden"))
    checked = {} if hidden else (it.get(CHECKED_KEY) or {})
    checked = checked if isinstance(checked, dict) else {}
    start = None if reference_date else (_date(c.get("start_date")) or (_date(days[0].get("date")) if days else None))
    people, rooms = c.get("people") or 1, c.get("rooms") or None
    origin, city = _city(c.get("origin")), _city(c.get("city") or it.get("city"))
    mode = (it.get("long_haul") or {}).get("mode") or c.get("transport_mode")
    tasks, blockers = [], []

    def add(category, stage, title, detail, when, due, identity, items=(), action="确认已完成", source_note="", window=None):
        links = _links(items,category)
        if reference_plan:
            due="";when="参考："+when
        if window:
            # Existing completion IDs must not imply confirmation of a changed policy.
            identity = (identity, window["date"],window["time"],window["source"],window["detail"])
            detail += "；"+window["detail"]
            source_note = (source_note+"；" if source_note else "")+window["detail"]
            for label,value in (("官方预约规则",window["source"]),("官方日期／时刻查询",window["booking"])):
                if not any(x["url"]==value for x in links):
                    links.append({"label":label,"url":value})
        task_id = _digest(category, identity)
        done = not demo and checked.get(task_id) is True
        due_label = due or "日期确定后"
        if window:
            due_label += (" "+window["time"]+"（北京时间，参考）" if window["time"] else "（起售时刻另查）")
        if not done and _date(due) and _date(due) < today and (not start or today <= start or bool(window and today.isoformat()<=window.get("travel_date",""))):
            due_label += "（建议日已过，请尽快办理）"
        tasks.append(dict(id=task_id, category=category, stage=stage, title=title,
                          detail=detail, when=when, due=due, due_label=due_label, action=action,
                          links=links, source_note=source_note, done=done, private_hidden=hidden, booking_window=window))

    if not days:
        return dict(tasks=[], blockers=["行程暂无完整日程"], demo=demo, done=0, total=0, private_hidden=hidden, rights=[])
    day_dates = [_date(d.get("date")) or (start + timedelta(days=i) if start else None)
                 for i, d in enumerate(days)]
    dated_plan=bool(start and day_dates[0]==start and all(d==start+timedelta(days=i) for i,d in enumerate(day_dates)))
    if reference_date:
        blockers.append("当前仅为参考日期；请确认实际出发日再办理预约与购票")
    elif not start:
        blockers.append("尚未确定出发日期，不能安排具体办理日")
    elif day_dates[0] != start or any(d != start+timedelta(days=i) for i,d in enumerate(day_dates)):
        blockers.append("实际日程日期与出发日期不连续，需先重新确认日期")
    if reference_scope:
        blockers.append("实际出行范围或往返方式尚未统一确认，不能按参考路线办理预约")
    if reference_budget:
        blockers.append("预算金额或口径尚未确认，不按参考费用办理订单")
    if demo and not reference_plan:
        blockers.append("样册 / 草稿不代表可执行计划，不能标记预订确认")
    if not demo and result.get("status") not in (None, "", "ok"):
        blockers.append("行程尚未通过完整性校验")
    for issue in result.get("issues") or []:
        if _s(issue):
            blockers.append(_s(issue))

    flat = [(i, d, item) for i, d in enumerate(day_dates) for item in days[i].get("items") or []]
    if c.get("days") and str(len(days)) != str(c.get("days")):
        blockers.append("日程天数与出行条件不一致")
    for direction, label in (("outbound", "去程"), ("inbound", "返程")):
        legs = [(i, d, item) for i, d, item in flat if _direction(item) == direction]
        if not legs and origin and city and origin != city and origin != "仅规划市内" and not c.get("local_only"):
            blockers.append(f"{label}交通未列明，需先补齐行程")
        for i, d, item in legs:
            if not d or not item.get("start") or not item.get("end"):
                blockers.append(label+"交通缺少明确日期或时段")
            when = f"{_due(d) or ('第'+str(i+1)+'天')} {_timing(item)}".strip()
            own_car = mode == "self_drive" or "自驾" in _s(item.get("name"))
            cn_rail = mode in ("train","high_speed") and origin and city and not (
                config.is_overseas(_s(c.get("origin"))) or config.is_overseas(_s(c.get("city"))))
            detail = ("检查自驾道路、车辆状态与出发时间；" if own_car else
                      "按目标日期查询可售班次、出发站点、行李限制及实际票价，再确认订单；")
            detail += _price([item])
            if cn_rail:
                detail += "；在铁路12306查询实际起售时间、车次与候补，不保证有票。"
            if mode=="flight":
                from . import validator
                departure=validator.parse_hm(item.get("start"))
                if departure is not None and departure>=120:
                    detail += "；按当前航班参考，建议"+validator.fmt_hm(departure-120)+"前到达出发机场（实际以出票与航司要求为准）。"
            window=booking_window.rail(item,origin,city,d) if cn_rail and not demo and dated_plan else None
            add("transport", STAGES[0], label+" · "+_s(item.get("name")).removeprefix(label+"："),
                detail, when, window["date"] if window else _due(start, -14 if cn_rail else -7), (direction, when, _identity(item), people, mode, item.get("schedule_url"), _s(item.get("note"))), [item],
                "已核对路线" if own_car else "已确认实际车票 / 机票", window=window)
            if cn_rail:
                tasks[-1]["links"].insert(0,{"label":"中国铁路12306官方购票查询","url":"https://kyfw.12306.cn/index/"})

    # Airport-rail reference is not a flight ticket, car booking or confirmed
    # subway service. Verify the actual date and luggage conditions separately.
    if (it.get("airport_gateway") or {}).get("passenger_reference"):
        from . import passenger_gateway
        for i,d,item in flat:
            r=item.get("gateway_route") or {}
            if item.get("gateway_action") not in ("drive_to_stay","drive_to_airport") or r.get("mode")!="transit":
                continue
            when=f"{_due(d) or ('第'+str(i+1)+'天')} {_timing(item)}".strip()
            detail=("核对出行当天机场捷运/1号线实际运行、换乘与行李限制；保留原准备及值机时间，不以旧参考代替实际班次；"+_price([item]))
            add("transport", STAGES[2], _s(item.get("name"))+" · 核对机场轨道交通",
                detail, when, _due(d), (when,people,r.get("origin"),r.get("destination"),r.get("rail_legs"),r.get("walking_distance_m"),r.get("group_reserve")), (),
                "已核对当日地铁安排")
            tasks[-1]["links"]=[
                {"label":"轨道运营方时刻表","url":passenger_gateway.RAIL_SERVICE_URL},
                {"label":"机场捷运运营资料","url":passenger_gateway.RAIL_LINK_URL},
                {"label":"历史运营时间公告","url":passenger_gateway.RAIL_NOTICE_URL},
            ]

    # Group only consecutive nights in the same exact property; a later return is a new stay.
    lodging = []
    for i, d in enumerate(day_dates[:-1]):
        hotels = [item for item in days[i].get("items") or [] if item.get("type") in HOTELS]
        if not hotels:
            blockers.append(f"第 {i+1} 晚没有具体住宿")
        for item in hotels:
            lodging.append((i, item))
    groups = []
    for i, item in lodging:
        if (groups and groups[-1][-1][0] == i-1 and _identity(groups[-1][-1][1]) == _identity(item)
                and (item.get("address") or (item.get("lng") is not None and item.get("lat") is not None))):
            groups[-1].append((i,item))
        else:
            groups.append([(i,item)])
    for group in groups:
        first, hotel = group[0]
        last = group[-1][0]
        checkin, checkout = day_dates[first], day_dates[last+1]
        when = f"{_due(checkin) or ('第'+str(first+1)+'天')} 入住 → {_due(checkout) or ('第'+str(last+2)+'天')} 退房"
        items = [item for _, item in group]
        requirement = _s(c.get("hotel_requirements"))
        room_label = f"{rooms} 间" if rooms else "原行程未留存房间数，按实际人数确认"
        detail = f"{len(group)} 晚 / {room_label}，核对门店、房型、取消政策与入住条件；"+_price(items)
        if requirement:
            detail += "；预订前向酒店确认："+requirement
        elif c.get("hotel_style") == "安静休息":
            detail += "；确认安静房间与休息便利性"
        elif c.get("hotel_style") == "品质酒店":
            detail += "；查看近期实际房间与服务评价"
        add("hotel", STAGES[0], _s(hotel.get("name")), detail, when,
            _due(start,-7), (_identity(hotel),when,people,rooms,requirement,c.get("hotel_style")),items,"已确认实际住宿订单")

    for i,d,item in flat:
        if item.get("roadtrip_rental"):
            handoff={x.get("gateway_action"):(d,x) for _,d,x in flat if x.get("gateway_action") in ("pickup","return")}
            evidence=it.get("airport_gateway") or {}
            if {"pickup","return"}<=set(handoff):
                pd,pick=handoff["pickup"];rd,drop=handoff["return"]
                when=f"{_due(pd)} {_timing(pick)} 取车 → {_due(rd)} {_timing(drop)} 还车（参考窗口）"
                detail=("先确认实际租车门店、取还车交接点与是否需要接驳；按订单核对车型、驾驶资格、保险责任和押金。"
                        "航站区参考取还车各留60分钟、实际线路另有15分钟缓冲；不是已预订柜台。"+_price([item]))
                identity=(when,people,_identity(item),pick.get("name"),drop.get("name"))
            else:
                when=f"{_due(start)} 取车 → {_due(day_dates[-1])} 还车"
                detail="核对取还车地点、车型、驾驶资格、保险责任和押金；"+_price([item])
                identity=(when,people,_identity(item))
            add("rental",STAGES[0],"自驾 · 确认租车订单",detail,when,_due(start,-7),identity,[item],"已确认实际租车订单")
            for label,field in (("航司官方航站区信息","terminal_url"),("航司官方乘机须知","checkin_url")):
                if _url(evidence.get(field)):tasks[-1]["links"].append({"label":label,"url":evidence[field]})

    visits = [(i,d,item) for i,d,item in flat if item.get("type") == "attraction"]
    for i,d,item in visits:
        window=booking_window.venue(item,city,d) if not demo and dated_plan else None
        if not (window or item.get("needs_booking") or item.get("booking_required")
                or (tools._to_float(item.get("cost")) or 0)>0):
            continue
        when = f"{_due(d) or ('第'+str(i+1)+'天')} {_timing(item)}".strip()
        detail = "按计划日期和到达时间查看预约政策、开售安排及库存；"+_price([item])
        if item.get("booking_note") and (_url(item.get("booking_url")) or _url(item.get("booking_source"))):
            detail += "；" + _s(item.get("booking_note")).rstrip("。")
        if item.get("open_time"):
            detail += "；已列营业参考：" + _s(item.get("open_time"))
        # 'reserved' from a historical/model result is not a ticket confirmation.
        add("ticket",STAGES[0],_s(item.get("name")),detail,when,window["date"] if window else _due(start,-3),
            (_identity(item),when,people,bool(item.get("needs_booking")),bool(item.get("booking_required")),
             _s(item.get("booking_url")), _s(item.get("booking_note")))+((_s(item.get("booking_source")),) if _url(item.get("booking_source")) else ()),[item],
            "已确认实际预约 / 购票" if item.get("booking_required") or window else "已确认实际预约 / 购票或无需预约",
            source_note=_s(item.get("booking_note")) if (_url(item.get("booking_url")) or _url(item.get("booking_source"))) else "",window=window)

    meal_items = [item for _,_,item in flat if item.get("type") in MEALS]
    dietary = _s(c.get("dietary"))
    if c.get("self_arranged_meals") is True:
        from . import self_meals
        meals=[item for d in days for item in d.get("items") or [] if item.get("self_arranged_meal")]
        add("dietary",STAGES[1],"落实自主餐食",
            "实际食品、用餐地点及安全由本人按适用专业指导与店家确认；日人均额度已预留，不代办。" ,
            "全程午晚餐",_due(start,-2),("self-arranged",c.get("self_meal_budget_pp_day"),[_timing(x) for x in meals]),
            meals,"我已按本人条件落实实际餐食")
    elif dietary:
        names = "、".join(dict.fromkeys(_s(x.get("name")) for x in meal_items if x.get("name")))
        add("dietary",STAGES[1],"确认饮食要求",
            "按实际餐厅逐一确认能否满足「"+dietary+"」；有过敏需求时，以餐厅确认的食材及交叉接触情况为准。"
            +("餐厅："+names if names else "目前未选到具体餐厅。"),
            "全程用餐",_due(start,-2),(dietary,[_identity(x) for x in meal_items],_due(start)),
            meal_items,"已向餐厅确认")

    if visits:
        names = "、".join(dict.fromkeys(_s(item.get("name")) for _,_,item in visits if item.get("name")))
        # One review instead of repeating a boilerplate warning at every venue.
        add("opening",STAGES[1],"核对景点开放与临时公告",
            "检查计划日期是否闭馆、限流或因天气关闭；重点地点："+names,
            "全程景点",_due(start,-2),[(_identity(item),_due(d),_timing(item),item.get("open_time"),item.get("opening_url")) for _,d,item in visits],
            [item for _,_,item in visits],"已查看营业与公告")

    if c.get("max_walk_km") or c.get("min_rest_minutes") or c.get("max_daily_hours") or c.get("strict_accessibility"):
        needs = [f"日步行不超 {c['max_walk_km']:g} 公里" if isinstance(c.get("max_walk_km"),(int,float)) and c.get("max_walk_km") else "",
                 f"午间休息至少 {c['min_rest_minutes']} 分钟" if c.get("min_rest_minutes") else "",
                 f"日活动最多 {c['max_daily_hours']} 小时" if c.get("max_daily_hours") else "",
                 "全程无障碍" if c.get("strict_accessibility") else ""]
        needs = "、".join(x for x in needs if x)
        from . import walk_evidence
        walk_summary=walk_evidence.reference_summary(result)
        add("comfort",STAGES[1],"复核步行与休息条件",
            "按实际入口、接驳和休息地点复核："+needs+"。"+walk_summary+"地图估算不等于实际可达性或体力保障。",
            "全程",_due(start,-2),(needs,[(_identity(item),_due(d),_timing(item)) for _,d,item in flat]),(),"已核对所需条件")

    all_identity = [(_identity(item),_due(d),_timing(item)) for _,d,item in flat]
    add("pack",STAGES[1],"随身保存行程和订单资料",
        "下载离线手册、住宿地址和已有订单；备好所需证件及紧急联络方式，实名预约按场馆要求携带证件。涉出入境国/地区按个人证件及官方规定确认。",
        "出发前",_due(start,-2),(all_identity,people),(),"已准备好资料")
    add("last_check",STAGES[2],"出门前查看实际天气、路况与班次",
        "按已确认的订单、临时公告与实际交通调整出发时间，不把规划时刻当成登机或验票承诺。",
        "出发日",_due(start),(all_identity,people),(),"当天已核对")

    if c.get("strict_accessibility"):
        blockers.append("当前规划不能证明全程无障碍；勾选清单不能替代可达性证据")
    budget = tools.summarize_cost(it)
    if budget.get("unknown_items") or budget.get("verify_items"):
        blockers.append(f"尚有 {len(budget.get('unknown_items') or [])+len(budget.get('verify_items') or [])} 项费用没有完整依据")
    cap = budget_intent.effective_cap(c)
    if cap and budget.get("total",0)>cap:
        blockers.append("当前行程超出已设总预算")
    tasks = sorted({task["id"]:task for task in tasks}.values(),
                   key=lambda task: (STAGES.index(task["stage"]), task["due"]))
    return dict(tasks=tasks, blockers=list(dict.fromkeys(blockers)), demo=demo, private_hidden=hidden,
                done=sum(task["done"] for task in tasks), total=len(tasks), rights=visitor_rights.collect(tasks))


def mark(result, task_id, completed):
    """Persist only current task IDs; date/place/version changes require a fresh mark."""
    prep = build(result)
    active = {task["id"] for task in prep["tasks"]}
    if prep["demo"] or task_id not in active:
        return False
    it = result["itinerary"]
    old = it.get(CHECKED_KEY) or {}
    checked = {key:True for key in active if isinstance(old,dict) and old.get(key) is True}
    if completed:
        checked[task_id] = True
    else:
        checked.pop(task_id, None)
    it[CHECKED_KEY] = checked
    return True


def export_text(result):
    prep = build(result)
    c = result.get("constraints") or {}
    lines = [_s(c.get("city"))+" · 随风行前清单", NOTICE,
             (f"办理事项 {prep['total']} 项 · 私人确认状态未随文件展示" if prep.get("private_hidden") else f"已自行确认 {prep['done']} / {prep['total']} 项")]
    if prep["blockers"]:
        lines += ["需要先处理的规划问题", *("- "+b for b in prep["blockers"])]
    for stage in STAGES:
        lines += ["", stage]
        for task in prep["tasks"]:
            if task["stage"] != stage:
                continue
            lines += [f"{'' if prep.get('private_hidden') else '[已自行确认]' if task['done'] else '[ ]'} {task['title']} | {task['when']}",
                      f"建议办理日：{task['due_label']} · {task['detail']}"]
            lines += [f"{link['label']}：{link['url']}" for link in task["links"]]
    return "\n".join(lines)


def filter_execution_tip(result, raw):
    """Keep only advice relevant to the FINAL selected itinerary.

    Older local files can contain a verified engine trace identifying discarded
    venues. This is display filtering; never delete a user's archived notes.
    """
    import re
    tip=_s(raw)
    if not tip or result.get("example") or result.get("draft"):return tip
    it=result.get("itinerary") or {}
    c=result.get("constraints") or {}
    items=[x for d in it.get("days") or [] for x in d.get("items") or []]
    if not items:return tip
    names={_s(x.get("name")) for x in items if x.get("name") and (x.get("type") in ("attraction","food","meal","restaurant","hotel","accommodation") or x.get("roadtrip_anchor"))}
    excluded={x for x in it.get("guide_excluded_places") or [] if isinstance(x,str)}
    for entry in result.get("trace") or []:
        if not isinstance(entry,dict):continue
        line=_s(entry.get("line"))
        if line.startswith("按每日景点上限精简了 "):excluded.update(line.removeprefix("按每日景点上限精简了 ").split("、"))
        elif line.startswith("严格活动时长下精简未指定的重复餐次"):
            excluded.update(line.split("：",1)[-1].split("、"))
    excluded={x for x in excluded if x and not any(x in name or name in x for name in names)}
    # An explicit planning decision is not a stale recommendation.
    if tip.startswith("为了遵守你设定的单日活动时长，本版未安排可选的"):return tip
    if any(name in tip for name in excluded):return ""
    # Older road-trip source-specific reminders were unconditional.
    if tip.startswith("喀纳斯与禾木："):
        selected=[label for label in ("喀纳斯","禾木") if any(label in n for n in names)]
        if not selected:return ""
        if len(selected)==1:tip=tip.replace("喀纳斯与禾木：",selected[0]+"：",1)
    if tip.startswith("赛里木湖：") and not any("赛里木湖" in n for n in names):return ""
    local=bool(c.get("local_only") or (_city(c.get("origin")) and _city(c.get("origin"))==_city(c.get("city"))))
    if local and "，山地景区以开放区域为准" in tip and not any(any(x in n for x in ("天池","山景区","峡谷","雪山")) for n in names):
        tip=tip.split("，山地景区以开放区域为准",1)[0]+"。"
    # Do not publish guessed venue rules as instructions. Preserve generic
    # equipment advice, and exact rules already supported by a venue source.
    rules=("脱鞋","穿鞋套","寄存行李","禁止拍照","不能拍照","禁止携带")
    supported=" ".join(str(x.get("booking_note") or "") for x in items
                       if _url(x.get("booking_url")) or _url(x.get("booking_source")) or _url(x.get("venue_url")) or _url(x.get("opening_url")))
    fragments=re.split(r"(?<=[。！？；])",tip)
    return "".join(fragment for fragment in fragments if any(word in fragment for word in ("询问","咨询","确认是否","如需")) or not any(rule in fragment and rule not in supported for rule in rules)).strip()


def guide_tips(result):
    """Preserve unique advice; do not duplicate generic worklist actions or local-trip cross-city boilerplate."""
    it=result.get("itinerary") or {}
    c=result.get("constraints") or {}
    days=it.get("days") or []
    visits=[x for d in days for x in d.get("items") or [] if x.get("type")=="attraction"]
    local=bool(c.get("local_only") or (_city(c.get("origin")) and _city(c.get("origin"))==_city(c.get("city"))))
    ticket_names={_s(x.get("name")) for x in visits if x.get("needs_booking") or x.get("booking_required")
                  or (tools._to_float(x.get("cost")) or 0)>0}
    tips=[]
    for raw in it.get("tips") or []:
        tip=filter_execution_tip(result,raw)
        if not tip or tip.startswith(("简短攻略：","简短攻略:")):
            continue
        if days and not (result.get("example") or result.get("draft")):
            if local and "出发前核对景区开放、区间交通和跨城返程安排" in tip:
                continue
            if tip=="出行：保存离线旅行手册、酒店地址与电子票；跨城接驳日提前按时间轴出发。":
                continue
            if tip.startswith("预约：") and "，按照行程日期在官方购票或预约渠道实名办理" in tip:
                named=set(tip.removeprefix("预约：").split("，按照行程日期",1)[0].split("、"))
                if named and named<=ticket_names:
                    continue
        tips.append(tip)
    if any("保暖分层衣物" in t for t in tips):
        tips=[t for t in tips if t.strip("。 ") not in ("建议穿着保暖衣物","注意保暖","建议注意保暖")]
    return list(dict.fromkeys(tips))


def markdown_lines(result):
    """Same dated worklist in the ordinary Markdown travel handbook."""
    prep=build(result)
    if prep["demo"] or not prep["tasks"]:
        return []
    lines=["", "## 行前准备", "", NOTICE,
           f"已自行确认 {prep['done']} / {prep['total']} 项", ""]
    lines += ["- 先处理："+b for b in prep["blockers"]]
    for stage in STAGES:
        tasks=[t for t in prep["tasks"] if t["stage"]==stage]
        if not tasks:
            continue
        lines += ["", "### "+stage, ""]
        for task in tasks:
            tick="[x]" if task["done"] else "[ ]"
            lines += [f"- {tick} **{task['due'] or '日期确定后'} · {task['title']}** · {task['when']}",
                      "  "+task["detail"]]
            if task["links"]:
                links=[]
                for link in task["links"]:
                    label=link["label"].replace("[","（").replace("]","）")
                    url=link["url"].replace(" ","%20").replace("(","%28").replace(")","%29")
                    links.append(f"[{label}]({url})")
                lines += ["  来源："+" / ".join(links)]
    return lines
