"""保留可用日程，仅用本次已查到的真实景点修复日期和游览空缺。"""
from __future__ import annotations

from datetime import date, timedelta
import re

from . import validator


def fill_days(plan, c, candidates, weather):
    """按日序保留有效安排，预留后续日期的景点。无法补全时交给正常校验。"""
    if c.get("edit_day"):
        return []
    start = date.fromisoformat(c["start_date"])
    dates = [(start + timedelta(days=i)).isoformat() for i in range(c["days"])]
    slots = {}
    for pos, day in enumerate(plan.get("days") or [], 1):
        number = day.get("day", pos)
        # 未提供日序时 Pydantic 默认为 1，此时优先使用匹配的日期。
        if number == 1 and day.get("date") in dates:
            number = dates.index(day["date"]) + 1
        if number in slots or number not in range(1, len(dates) + 1):
            number = dates.index(day["date"]) + 1 if day.get("date") in dates else pos
        if number not in slots and 1 <= number <= len(dates):
            slots[number] = day
    days = []
    for n, when in enumerate(dates, 1):
        day = slots.get(n, {"items": [], "weather_note": ""})
        day.update(day=n, date=when)
        days.append(day)
    plan.update(days=days, city=c["city"])
    cross_boundary=bool(c.get("_publication") and c.get("origin") and c.get("origin")!=c.get("city"))
    empty = [day for day in days if not any(i.get("type") == "attraction" for i in day["items"]) and not (cross_boundary and day["day"] in (1,len(days)))]
    if not empty:
        return []

    used = {i.get("name") for d in days for i in d["items"] if i.get("type") == "attraction"}
    used.update(p["name"] for p in candidates if p.get("requested") in used)
    pool = {p["name"]: p for p in candidates if p["name"] not in used}
    rain = {r["date"] for r in weather if r.get("date") and r.get("is_outdoor_ok") is False}
    must = [p.strip() for p in re.split(r"[、，,；;\n]", c.get("must_do") or "") if p.strip()]
    cross = c.get("origin") and c["origin"].removesuffix("市") != c["city"].removesuffix("市")
    choices = {}
    for day in empty:
        number = day["day"]
        options = []
        weekday = date.fromisoformat(day["date"]).weekday()
        for name, poi in pool.items():
            hours = poi.get("open_time") or ""
            indoor = validator.is_indoor(poi)
            if (weekday in validator.closed_weekdays(hours)
                    or (c.get("pet") and indoor)
                    or (c.get("no_mountain") and any(w in name for w in validator.MOUNTAIN_WORDS))):
                continue
            for begin, end in (("09:30", "11:00"), ("14:30", "16:00")):
                a, b = validator.parse_hm(begin), validator.parse_hm(end)
                if number == 1 and (a < (validator.parse_hm(c.get("arrive_time")) or 0)
                                    or (cross and len(days) > 1 and a < 720)):
                    continue
                if number == len(days) and (b > (validator.parse_hm(c.get("return_time")) or 1440)
                                            or (cross and len(days) > 1 and b > 720)):
                    continue
                windows = validator.opening_windows(hours)
                if windows and not any(x <= a and b <= y for x, y in windows):
                    continue
                if any((validator.parse_hm(i.get("start")) or 0) < b + 15 and
                       (validator.parse_hm(i.get("end")) or 0) > a - 15 for i in day["items"]):
                    continue
                score = (day["date"] in rain and not indoor,
                         not any(q in name or name in q for q in must),
                         name not in c.get("request", "") and not poi.get("requested"),
                         bool(c.get("indoor") and not indoor))
                options.append((score, name, begin, end))
                break
        choices[number] = sorted(options, key=lambda v: v[0])
    # 先给开放选择少的日期分配，避免前一天占用后一天唯一可用的场馆。
    filled = []
    for day in sorted(empty, key=lambda d: len(choices[d["day"]])):
        for _, name, begin, end in choices[day["day"]]:
            if name in used:
                continue
            poi = pool[name]
            day["items"].append(dict(type="attraction", name=name, start=begin, end=end,
                                     lng=poi["lng"], lat=poi["lat"], transport="driving",
                                     indoor=validator.is_indoor(poi), open_time=poi.get("open_time") or "",
                                     cost=None, cost_basis="unknown", recovered_sight=True,
                                     note="从当日可用的地图候选中补充"))
            day["items"].sort(key=lambda i: validator.parse_hm(i.get("start")) or 0)
            used.add(name)
            filled.append(day["day"])
            break
    return sorted(filled)


def limit_visits(plan, constraints, candidates):
    """慢节奏行程删减超量的可选景点，保留预约、点名景点和用餐住宿。"""
    limit = constraints.get("max_attractions")
    if not limit or constraints.get("edit_day"):
        return []
    named = {p["name"] for p in candidates if p.get("requested") and (not constraints.get("_publication") or any(t.get("kind")=="sight" and t.get("name")==p.get("requested") for t in constraints.get("visit_targets") or []))}
    removed = []
    for day in plan["days"]:
        visits = [it for it in day["items"] if it.get("type") == "attraction"]
        excess = len(visits) - limit
        for item in reversed(visits):
            if excess <= 0:
                break
            if (validator.required_place(item, constraints) or item.get("locked")
                    or item.get("name") in named or item.get("name") in constraints.get("request", "")):
                continue
            day["items"].remove(item)
            removed.append(item["name"])
            excess -= 1
    return removed


def ensure_visit_targets(plan, constraints, candidates, weather):
    """点名地点未被模型选中时，优先用已核实候选替换一个可变动的游览日。

    不凭空创建地点，不碰预约/锁定和跨城首末日；正常路线/时间/天气校验随后执行。
    城市目的地至少安排一个当地景点，而不是一个写了城市名的酒店或车站。
    """
    from . import destinations, tools

    targets = constraints.get("visit_targets") or []
    if constraints.get("edit_day") or not targets:
        return []
    days = plan.get("days") or []
    if not days:
        return []
    rain = {r["date"] for r in weather if r.get("date") and r.get("is_outdoor_ok") is False}
    inserted = []
    base = (constraints.get("lng"), constraints.get("lat"))
    cross = constraints.get("origin") and constraints["origin"].removesuffix("市") != constraints["city"].removesuffix("市")
    for target in targets:
        if any(destinations.matches(target, item) for day in days for item in day["items"]
               if item.get("type") == "attraction"):
            continue
        used = {item.get("name") for day in days for item in day["items"] if item.get("type") == "attraction"}
        options = [p for p in candidates if destinations.matches(target, p) and p["name"] not in used
                   and not (constraints.get("pet") and validator.is_indoor(p))
                   and not (constraints.get("no_mountain") and any(w in p["name"] for w in validator.MOUNTAIN_WORDS))]
        if not options:
            continue
        # 远郊/跨城优先安排独立游览日，以免上午市内下午百公里外。
        far = target["kind"] == "city" or (all(v is not None for v in base) and any(
            tools.haversine_m(*base, p["lng"], p["lat"]) > 25000 for p in options))
        ordered = sorted(days, key=lambda d: (d["day"] in (1, len(days)), d["day"]))
        for day in ordered:
            if cross and day["day"] in (1, len(days)):
                continue
            if (day["day"] == 1 and constraints.get("arrive_time")) or (day["day"] == len(days) and constraints.get("return_time")):
                continue
            items = day["items"]
            if any(it.get("reserved") or it.get("locked") or validator.required_place(it, constraints) for it in items):
                continue
            attrs = [it for it in items if it.get("type") == "attraction"]
            if not attrs:
                continue
            when = date.fromisoformat(day["date"])
            begin, end = ("10:00", "12:00") if far else (attrs[0].get("start"), attrs[0].get("end"))
            a, b = validator.parse_hm(begin), validator.parse_hm(end)
            if a is None or b is None or b <= a:
                continue
            candidate = next((p for p in options
                              if when.weekday() not in validator.closed_weekdays(p.get("open_time") or "")
                              and not (day["date"] in rain and not validator.is_indoor(p))
                              and (not (windows := validator.opening_windows(p.get("open_time") or ""))
                                   or any(x <= a and b <= y for x, y in windows))), None)
            if candidate is None:
                continue
            # 保留住宿/餐饮；远途当天把可变动餐食交给邻近候选重选，避免市内往返。
            if far:
                items[:] = [it for it in items if it.get("type") not in ("attraction", "food", "meal")]
            else:
                items.remove(attrs[0])
            items.append(dict(type="attraction", name=candidate["name"], start=begin, end=end,
                              lng=candidate["lng"], lat=candidate["lat"], transport="driving",
                              query_city=candidate.get("query_city"), indoor=validator.is_indoor(candidate),
                              open_time=candidate.get("open_time") or "", cost=None, cost_basis="unknown",
                              recovered_sight=True, note="补入用户明确指定的去处"))
            items.sort(key=lambda i: validator.parse_hm(i.get("start")) or 0)
            inserted.append(target["name"])
            break
    return inserted

def optimize_publication_days(plan,c,weather):
    """Minimize inter-day backtracking with real map coordinates; fixed dates untouched."""
    import itertools
    from . import tools
    days=plan.get("days") or []
    if not c.get("_publication") or c.get("edit_day") or len(days)<4 or len(days)>9 or len(c.get("visit_targets") or [])<2: return False
    if any(it.get("locked") or it.get("reserved") for day in days for it in day.get("items") or []): return False
    def stops(day):
        return [it for it in day.get("items") or [] if it.get("type") in ("hotel","food","attraction") and it.get("lng") is not None and it.get("lat") is not None]
    def distance(a,b):
        s,t=stops(a),stops(b)
        if not s or not t:return 0
        x,y=s[-1],t[0]
        try:return tools.haversine_m(float(x["lng"]),float(x["lat"]),float(y["lng"]),float(y["lat"]))
        except (ValueError,TypeError):return 0
    def score(order):
        return sum(distance(x,y) for x,y in zip(order,order[1:]))
    original=score(days)
    best=min(([days[0],*perm,days[-1]] for perm in itertools.permutations(days[1:-1])),key=score)
    if original-score(best)<15000:return False
    start=date.fromisoformat(c["start_date"]);notes={x.get("date"):x for x in weather or []}
    for i,day in enumerate(best):
        when=(start+timedelta(days=i)).isoformat()
        day.update(day=i+1,date=when,weather_note="")
    plan["days"]=best
    return True

def remove_overlapping_subsites(plan,c):
    """A selected parent scenic area covers a named child, unless user explicitly wants it."""
    count=0
    for day in plan.get("days") or []:
        sites=[it for it in day.get("items") or [] if it.get("type")=="attraction"]
        names={it.get("name") for it in sites}
        for it in sites:
            text=str(it.get("name") or "")
            parent=re.split(r"[-—·]",text,1)[0]
            if parent!=text and parent in names and text not in c.get("request","") and not it.get("locked") and not it.get("reserved"):
                day["items"].remove(it);count+=1
    return count


def fit_verified_route_gaps(plan,c):
    """Shift unlocked stops using already measured legs, never shorten a measured route.

    Leave an infeasible day untouched so the normal validator can reject it.
    """
    if not c.get("_publication") or c.get("edit_day"): return 0
    count=0;days=plan.get("days") or []
    for index,day in enumerate(days):
        items=day.get("items") or []
        if not items or any(it.get("reserved") or it.get("locked") for it in items): continue
        last_end=0;venue_end=None;new=[];valid=True
        for it in items:
            start,end=validator.parse_hm(it.get("start")),validator.parse_hm(it.get("end"))
            if start is None or end is None or end<=start: valid=False;break
            route=it.get("route") or {};minutes=it.get("route_minutes") or 0
            planned=max(start,last_end)
            if it.get("type") in ("attraction","hotel","food"):
                if route.get("cross_city_access"): planned=max(planned,420+minutes)
                elif minutes and venue_end is not None: planned=max(planned,venue_end+minutes)
            finish=planned+end-start
            windows=validator.opening_windows(it.get("open_time") or "")
            if (windows and it.get("type") in ("attraction","food") and not any(a<=planned and finish<=b for a,b in windows)) or finish>21*60:
                valid=False;break
            if index==len(days)-1 and c.get("return_time") and finish>(validator.parse_hm(c["return_time"]) or 0): valid=False;break
            new.append((it,planned,finish));last_end=finish
            if it.get("type") in ("attraction","food","hotel"):venue_end=finish
        if not valid:continue
        for it,start,end in new:
            if it.get("start")!=validator.fmt_hm(start) or it.get("end")!=validator.fmt_hm(end):
                it.update(start=validator.fmt_hm(start),end=validator.fmt_hm(end));count+=1
    return count


def canonical_required_sights(plan,c,candidates):
    """Prefer the actual requested scenic area rather than an optional named subsite.

    Only replace when the map returned the exact parent and the user did not ask for the child.
    """
    from . import destinations,place_sources
    if c.get("edit_day"):return 0
    changed=0
    for target in c.get("visit_targets") or []:
        if target.get("kind")!="sight":continue
        name=str(target.get("name") or "")
        exact=[p for p in candidates if p.get("name") in (name,name+"风景区",name+"景区",name+"景点") and destinations.matches(target,p)]
        if not exact:continue
        parent=min(exact,key=lambda p:(not bool(place_sources.price(p,c["city"],c.get("start_date"))),len(p["name"])))
        for day in plan.get("days") or []:
            for it in day.get("items") or []:
                old=str(it.get("name") or "")
                if (it.get("type")=="attraction" and old!=parent["name"] and old.startswith(name) and any(x in old for x in ("-","—","·")) and old not in c.get("request","") and not it.get("locked") and not it.get("reserved")):
                    it.update(name=parent["name"],lng=parent["lng"],lat=parent["lat"],query_city=parent.get("query_city"),address=parent.get("address") or "",open_time=parent.get("open_time") or "")
                    changed+=1
    return changed


def ensure_publication_rest(plan,c):
    if not c.get("_publication") or not (c.get("slow_pace") or c.get("relaxed")) or c.get("edit_day"):return 0
    count=0
    for day in plan.get("days") or []:
        items=day.get("items") or []
        def adequate(it):
            a,b=validator.parse_hm(it.get("start")),validator.parse_hm(it.get("end"))
            return it.get("type") in ("food","meal","rest") and a is not None and b is not None and b-a>=45 and a<=870 and b>=690
        if any(map(adequate,items)) or not any(it.get("type")=="attraction" for it in items):continue
        blocked=list(items);last=None
        for it in items:
            route=it.get("route") or {};minutes=route.get("minutes") or it.get("route_minutes") or 0
            if route.get("cross_city_access"):
                a=validator.parse_hm(route.get("depart_at"))
            else:a=validator.parse_hm(last.get("end")) if last else None
            if a is not None and minutes>0:blocked.append({"start":validator.fmt_hm(a),"end":validator.fmt_hm(min(1440,a+minutes))})
            if it.get("type") in ("attraction","food","hotel"):last=it
        a,b=validator._free_slot(blocked,45,(690,870))
        if a and b:
            items.append({"type":"rest","name":"午间休息","start":a,"end":b,"cost":0,"cost_basis":"free","transport":"walking"});items.sort(key=lambda x:validator.parse_hm(x.get("start")) or 1440);count+=1
    return count
