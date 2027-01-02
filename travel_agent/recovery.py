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
            visit_windows = (("10:00", "11:15"), ("14:00", "15:15")) if c.get("max_daily_hours") and c.get("daily_hours",8)<=7.5 else (("09:30", "11:00"), ("14:30", "16:00"))
            for begin, end in visit_windows:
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
                                     lng=poi["lng"], lat=poi["lat"], query_city=poi.get("query_city"), transport="driving",
                                     indoor=validator.is_indoor(poi), open_time=poi.get("open_time") or "",
                                     cost=None, cost_basis="unknown", recovered_sight=True,
                                     note="从当日可用的地图候选中补充"))
            day["items"].sort(key=lambda i: validator.parse_hm(i.get("start")) or 0)
            used.add(name)
            filled.append(day["day"])
            break
    return sorted(filled)


def limit_redundant_meals(plan,c):
    """Do not let unrequested repeated lunch/dinner venues consume an explicit slow-day cap.

    Preserve every explicitly named/locked venue and one normal meal per slot.
    This runs before the actual venue/route lookup, so any later route and price
    calculation is based only on the retained itinerary, never stale legs.
    """
    if not c.get("max_daily_hours") or c.get("edit_day"):
        return []
    request=str(c.get("request") or "")
    if any(w in request for w in ("美食之旅","专门逛吃","吃遍","美食巡游","小吃巡游","逐家尝","多家餐厅")):
        return []
    removed=[]
    for day in plan.get("days") or []:
        items=day.get("items") or []
        groups={}
        for item in items:
            if item.get("type") not in ("food","meal","restaurant"):continue
            start=validator.parse_hm(item.get("start"))
            if start is None:continue
            group="breakfast" if start<660 else "lunch" if start<960 else "dinner"
            groups.setdefault(group,[]).append(item)
        drop=set()
        for group,rows in groups.items():
            if len(rows)<=1:continue
            protected=[x for x in rows if validator.required_place(x,c)
                       or (str(x.get("name") or "").strip() and str(x["name"]).strip() in request)]
            if protected:
                keep={id(x) for x in protected}
            else:
                def score(x):
                    t=validator.parse_hm(x.get("start"))
                    meal_clock=720 if group=="lunch" else 960 if group=="dinner" else 480
                    return (abs(t-meal_clock),items.index(x))
                keep={id(min(rows,key=score))}
            for item in rows:
                if id(item) not in keep:
                    drop.add(id(item))
                    removed.append(str(item.get("name") or "重复餐次"))
        if drop:
            day["items"]=[x for x in items if id(x) not in drop]
    return removed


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
    from . import destinations,place_sources,poi_identity
    if c.get("edit_day"):return 0
    changed=0
    targets=list(c.get("visit_targets") or [])
    # A confirmed comma-separated must-do field may be richer than the
    # natural-language target parser. Only exact named map candidates qualify.
    import re
    for token in re.split(r"[、，,；;\n]",str(c.get("must_do") or "")):
        token=token.strip()
        if token and not any(t.get("name")==token for t in targets) and any(p.get("name")==token for p in candidates):
            targets.append({"name":token,"kind":"sight","city":c.get("city")})
    for target in targets:
        if target.get("kind")!="sight":continue
        name=str(target.get("name") or "")
        exact=[p for p in candidates if (p.get("name") in (name,name+"风景区",name+"景区",name+"景点") or poi_identity.main_alias(name)) and destinations.matches(target,p)]
        if not exact:continue
        parent=min(exact,key=lambda p:(not bool(place_sources.price(p,c["city"],c.get("start_date"))),len(p["name"])))
        for day in plan.get("days") or []:
            for it in day.get("items") or []:
                old=str(it.get("name") or "")
                if (it.get("type")=="attraction" and old!=parent["name"]
                        and ((old.startswith(name) and (any(x in old for x in ("-","—","·")) or any(x in old[len(name):] for x in ("取票处","售票处","停车场","出入口","卫生间","暂停营业"))))
                             or (poi_identity.main_alias(name) and any(old.startswith(alias) for alias in poi_identity.HAKKA_MAIN_NAMES) and not poi_identity.main_alias(old)))
                        and old not in c.get("request","") and not it.get("locked") and not it.get("reserved")):
                    it.update(name=parent["name"],lng=parent["lng"],lat=parent["lat"],query_city=parent.get("query_city"),address=parent.get("address") or "",open_time=parent.get("open_time") or "")
                    # The old child is NOT the parent's photo or price evidence.
                    for k in ("journal_photo","photo_checked","photo_source","photo_credit","price_source","price_url","price_note","cost_basis","booking_required","booking_url","opening_url"):
                        it.pop(k,None)
                    it["photos"]=list(parent.get("photos") or []);it["price_pending"]=True
                    changed+=1
    return changed


def ensure_publication_rest(plan,c):
    requested=int(c.get("min_rest_minutes") or 0)
    if (not c.get("_publication") and not requested) or not (c.get("slow_pace") or c.get("relaxed") or requested) or c.get("edit_day"):return 0
    count=0
    for day in plan.get("days") or []:
        items=day.get("items") or []
        def adequate(it):
            if it.get("self_arranged_meal"):return False
            a,b=validator.parse_hm(it.get("start")),validator.parse_hm(it.get("end"))
            if requested:
                return it.get("type")=="rest" and a is not None and b is not None and min(b,870)-max(a,690)>=requested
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
        if requested:
            busy=[(validator.parse_hm(it.get("start")),validator.parse_hm(it.get("end"))) for it in blocked]
            # 只使用实际空档，既不占用景点/餐饮也不占用已核实的接驳。
            start=next((minute for minute in range(690,871-requested)
                        if all(lo is None or hi is None or minute+requested<=lo or minute>=hi
                               for lo,hi in busy)),None)
            a,b=(validator.fmt_hm(start),validator.fmt_hm(start+requested)) if start is not None else ("","")
        else:
            a,b=validator._free_slot(blocked,45,(690,870))
        if a and b:
            items.append({"type":"rest","name":"午间休息","start":a,"end":b,"cost":0,"cost_basis":"free","transport":"walking"});items.sort(key=lambda x:validator.parse_hm(x.get("start")) or 1440);count+=1
    return count


def compile_slow_regional_plan(plan,c,candidates,hotel_rates,hotels):
    """Compile a slow mixed-region trip from real searched candidates, not model-invented timings.

    Reserve boundary days for long-haul, one geography per full day, and return to the departure city before the flight.
    Model-selected attractions rank the feasible candidates; explicit user destinations always win.
    """
    from . import destinations,place_sources,publication_inventory,tools
    if not c.get("_publication") or c.get("edit_day") or not c.get("slow_pace") or not c.get("origin") or not c.get("visit_targets"):return False
    norm=lambda x:str(x or "").removesuffix("市")
    city=c["city"];base=norm(city);days=int(c.get("days") or 0)
    if norm(c["origin"])==base or days<4 or days>12:return False
    if any(i.get("locked") or i.get("reserved") for d in plan.get("days") or [] for i in d.get("items") or []):return False
    selected={i.get("name"):j for j,i in enumerate(i for d in plan.get("days") or [] for i in d.get("items") or [] if i.get("type")=="attraction")}
    by_name={};regions={}
    for p in candidates:
        name=str(p.get("name") or "");region=norm(p.get("query_city") or city)
        if not name or p.get("lng") is None or p.get("lat") is None:continue
        # Unrequested child entries are not substitutes for a listed parent scenic area.
        if any(t.get("kind")=="sight" and name.startswith(t["name"]) and any(x in name for x in ("-","—","·")) and name not in c.get("request","") for t in c["visit_targets"]):continue
        if name not in by_name:by_name[name]=p;regions.setdefault(region,[]).append(p)
    mandatory={};remote=[]
    for t in c["visit_targets"]:
        region=norm(t["city"])
        choices=[p for p in by_name.values() if destinations.matches(t,p)]
        if not choices:return False
        def score(p):
            return (not bool(place_sources.price(p,city,c["start_date"])),not bool((place_sources.match(p,city) or {}).get("file")),p["name"] not in selected,selected.get(p["name"],999),len(p["name"]))
        p=min(choices,key=score);region=norm(p.get("query_city") or t["city"])
        if p["name"] not in {x["name"] for x in mandatory.get(region,[])}:mandatory.setdefault(region,[]).append(p)
        if region!=base and region not in remote:remote.append(region)
    available=days-2
    if len(remote)>available or not regions.get(base):return False
    def region_hotels(region,when=None):
        return [p for p in hotels if norm(p.get("query_city") or city)==region and (when in hotel_rates.get(publication_inventory.key(p),{}) if when else bool(hotel_rates.get(publication_inventory.key(p),{})))]
    if not region_hotels(base):return False
    # Day trips without any quoted local overnight lodging first; then regions with rooms.
    remote.sort(key=lambda r:(bool(region_hotels(r)),r))
    extra=available-len(remote)
    # Use the last interior day to return to the airport city when there was an overnight away.
    sequence=([base]*max(0,extra-1))+remote+([base] if extra else [])
    start=date.fromisoformat(c["start_date"]);used=set();out=[]
    last_region=base;last_hotel=None
    for index,region in enumerate([base,*sequence,base]):
        when=(start+timedelta(days=index)).isoformat();boundary=index in (0,days-1)
        stay=base if boundary or index==days-2 or not region_hotels(region,when) else region
        available_places=[p for p in regions.get(region,[]) if p["name"] not in used and date.fromisoformat(when).weekday() not in validator.closed_weekdays(p.get("open_time") or "")]
        must=[p for p in mandatory.get(region,[]) if p["name"] not in used]
        if any(p not in available_places for p in must):return False
        only_one=region!=base or region!=last_region or boundary
        def priority(p):return (p not in must,not bool(place_sources.price(p,city,when)),p["name"] not in selected,selected.get(p["name"],999),len(p["name"]))
        places=[] if boundary else sorted(available_places,key=priority)[:max(len(must),1 if only_one else min(2,c.get("max_attractions") or 2))]
        if not boundary and not places:return False
        if any(p not in places for p in must):return False
        items=[]
        for n,p in enumerate(places):
            # Allow the measured intercity transfer before the first sightseeing stop.
            first=("13:00","15:00") if region!=last_region else ("10:00","11:30")
            a,b=first if n==0 else ("14:30","16:00")
            if region!=base and n==0:a,b="13:00","15:30"
            fact=place_sources.price(p,city,when)
            items.append(dict(type="attraction",name=p["name"],start=a,end=b,lng=p["lng"],lat=p["lat"],query_city=p.get("query_city") or city,address=p.get("address") or "",open_time=(fact or {}).get("hours") or p.get("open_time") or "",transport="transit",cost=0,cost_basis="unknown",indoor=validator.is_indoor(p)))
            used.add(p["name"])
        # A real restaurant will be resolved by the venue selector; no placeholder is published.
        midday=("12:00","13:00") if not boundary else ("12:00","13:00")
        for a,b in (midday,("18:00","19:00")):
            items.append(dict(type="food",name="",start=a,end=b,transport="transit",cost=0))
        if index<days-1:
            choices=region_hotels(stay,when)
            if not choices:return False
            anchor=places[-1] if places and stay==region else None
            def rank(p):
                rate=hotel_rates[publication_inventory.key(p)][when]
                d=tools.haversine_m(anchor["lng"],anchor["lat"],p["lng"],p["lat"])/1000 if anchor else 0
                return rate+min(d,20)*3
            h=min(choices,key=rank)
            # Avoid moving hotels on consecutive nights just to save a small amount; the slow-trip preference matters.
            if last_hotel in choices and stay==last_region and hotel_rates[publication_inventory.key(last_hotel)][when]<=hotel_rates[publication_inventory.key(h)][when]+100:
                h=last_hotel
            last_hotel=h
            items.append(dict(type="hotel",name=h["name"],start="19:30",end="20:00",lng=h["lng"],lat=h["lat"],query_city=h.get("query_city") or city,transport="transit",cost=0))
        items.sort(key=lambda it:validator.parse_hm(it.get("start")) or 1440)
        out.append(dict(day=index+1,date=when,items=items,_publication_region=region,_publication_stay_region=stay))
        last_region=stay
    if any(p["name"] not in used for ps in mandatory.values() for p in ps):return False
    plan["days"]=out;plan["_publication_clustered"]=True
    return True


def fit_cross_city_capacity(plan,c):
    """Trim only flexible dwell time using measured transfer minutes and the hard daily time cap.

    A requested attraction still gets a substantive visit; we never delete a required visit or shorten a measured route.
    """
    from . import config
    from math import ceil
    if not c.get("_publication") or c.get("edit_day"):return 0
    changed=0
    for day in plan.get("days") or []:
        items=day.get("items") or []
        if not any((it.get("route") or {}).get("cross_city_access") for it in items):continue
        visits=[it for it in items if it.get("type")=="attraction"]
        dwell=sum(max(0,(validator.parse_hm(it.get("end")) or 0)-(validator.parse_hm(it.get("start")) or 0)) for it in visits)
        travel=sum(max(0,float(it.get("route_minutes") or 0)) for it in items)
        excess=dwell+travel+config.LUNCH_MINUTES-float(c.get("daily_hours") or config.DAILY_HOURS)*60
        if excess<=0:continue
        # Prefer an optional site, and always leave a meaningful 120-minute visit for the required scenic area.
        for it in sorted(visits,key=lambda x:validator.required_place(x,c)):
            if excess<=0:break
            if it.get("locked") or it.get("reserved"):continue
            a,b=validator.parse_hm(it.get("start")),validator.parse_hm(it.get("end"))
            if a is None or b is None or b<=a:continue
            floor=120 if validator.required_place(it,c) else 60
            removable=max(0,b-a-floor)
            trim=min(removable,ceil(excess/5)*5)
            if trim<=0:continue
            it["end"]=validator.fmt_hm(b-trim);it["dwell_fixed"]=True
            excess-=trim;changed+=1
    return changed


def trim_optional_local_day(plan,c,measure):
    """Planning-only fallback: at most one optional local sight, with fresh routes.

    A measured trial must satisfy the unchanged active/walking/rest/meal/opening
    constraints and budget. A rejected trial never mutates the original.
    measure(trial) returns actual route cost, notes and route issues.
    """
    from copy import deepcopy
    from . import active_schedule, destinations, dining, tools
    if (not c.get("_publication") or not active_schedule.limit_minutes(c) or c.get("edit_day")
            or c.get("local_self_drive") or len(plan.get("days") or [])!=1):
        return None
    city=str(c.get("city") or "").removesuffix("市")
    origin=str(c.get("origin") or city).removesuffix("市")
    if not city or origin!=city:return None
    day=plan["days"][0]
    if not active_schedule.audit_day(day,c,0,1):return None
    items=day.get("items") or []
    attractions=[it for it in items if it.get("type")=="attraction"]
    if len(attractions)<2 or any(it.get("long_haul") or it.get("roadtrip_anchor") for it in items):
        return None
    requested=destinations.affirmative_text(str(c.get("request") or ""))
    minimum=max(1,int(active_schedule.number(c.get("min_attractions"),1)))
    explicit=re.search(r"(?:至少|最少|必须(?:要)?|不少于|一定要)\s*(?:游览|参观|去|打卡|安排|逛)?\s*([一二两三四五六七八九十]|\d{1,2})\s*(?:个|处|站)?(?:景点|地方|景区)",requested)
    if explicit:
        digits={"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10}
        minimum=max(minimum,digits.get(explicit[1],int(explicit[1]) if explicit[1].isdigit() else 1))
    if len(attractions)-1<minimum:return None
    optional=[(i,it) for i,it in enumerate(items) if it.get("type")=="attraction" and it.get("name")
              and not validator.required_place(it,c) and it["name"] not in requested
              and not any(it.get(k) for k in ("locked","reserved","needs_booking","_required_city_representative"))
              and not (it.get("route") or {}).get("cross_city_access")
              and str(it.get("query_city") or city).removesuffix("市")==city]
    if any((it.get("route") or {}).get("cross_city_access") for it in items):
        return None
    optional.sort(key=lambda row: -(active_schedule.number(row[1].get("route_minutes"))+
                                  active_schedule.number((items[row[0]+1] if row[0]+1<len(items) else {}).get("route_minutes"))))
    for index,removed in optional[:2]:
        trial=deepcopy(plan)
        trial_day=trial["days"][0]
        trial_day["items"].pop(index)
        # Remove only untimed accounting, never fixed transport or reservations.
        trial_day["items"]=[it for it in trial_day["items"] if not active_schedule._accounting(it)]
        for it in trial_day["items"]:
            if active_schedule._venue(it):
                it.pop("route",None);it.pop("route_minutes",None)
        try:
            cost,notes,route_issues=measure(trial)
        except Exception:
            continue
        cost=active_schedule.number(cost,-1)
        if cost<0:continue
        physical=[it for it in trial_day["items"] if active_schedule._venue(it)]
        if any(not (it.get("route") or {}).get("provider") or any(w in str((it.get("route") or {}).get("provider")).lower() for w in ("estimated","fallback","straight_line")) for it in physical[1:]):continue
        fitted=active_schedule.repair(trial,c)
        remaining=active_schedule.remove_resolved_route_issues(route_issues,fitted["solved"])
        if fitted["issues"] or remaining or active_schedule.audit_day(trial_day,c,0,1):continue
        meal_stops=[it for it in trial_day["items"] if it.get("type") in ("food","meal","restaurant") and dining.main_meal_venue(it)]
        if not meal_stops:continue
        if c.get("complete_meals") and not (any(660<=(validator.parse_hm(it.get("start")) or 0)<=870 for it in meal_stops) and any((validator.parse_hm(it.get("start")) or 0)>=960 for it in meal_stops)):continue
        budget=tools.summarize_cost(trial)
        from . import budget_intent
        cap=budget_intent.effective_cap(c)
        if cap>0 and budget["total"]+cost>cap:continue
        kept=[it["name"] for it in trial_day["items"] if it.get("type")=="attraction"]
        trial["summary"]="、".join(kept)+" · 留足午间休息、正餐和实测接驳时间"
        if removed["name"] in str(trial_day.get("weather_note") or ""):trial_day["weather_note"]=""
        for item in trial_day["items"]:
            note=str(item.get("note") or "")
            if removed["name"] in note:item["note"]=" · ".join(part for part in note.split(" · ") if removed["name"] not in part)
        trial["tips"]=[tip for tip in trial.get("tips") or [] if removed["name"] not in str(tip)]
        trial["tips"].append(f"为了遵守你设定的单日活动时长，本版未安排可选的「{removed['name']}」；保留指定地点、实际休息与正餐。")
        return trial,cost,notes,remaining,removed["name"],fitted
    return None
