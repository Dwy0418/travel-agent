"""Comparison of actual saved travel editions, not model marketing labels."""
from __future__ import annotations
from math import isfinite
import re
import json
from . import journal,destinations,validator

BASE_FIELDS={
 'origin':'出发地','city':'目的地','start_date':'出发日期','days':'天数','people':'同行人数','rooms':'房间数','budget':'预算上限','budget_target':'目标预算','transport_mode':'大交通','local_self_drive':'当地自驾','max_walk_km':'步行上限','min_rest_minutes':'午休要求','max_daily_hours':'每日活动上限','strict_accessibility':'无障碍条件','hotel_requirements':'住宿要求','no_mountain':'不爬山','pet':'宠物条件','dietary':'饮食限制','complete_meals':'完整正餐','arrive_time':'固定到达时间','return_time':'固定返程时间','hard':'额外硬条件','avoid':'明确避开',
}


def _num(v):
    try:
        f=float(v)
        return f if isfinite(f) and f>=0 else None
    except (TypeError,ValueError):return None


def _duration(x):
    a,b=validator.parse_hm(x.get('start')),validator.parse_hm(x.get('end'))
    return b-a if a is not None and b is not None and b>a else None


def _route_metric(row):
    """Evidence-backed travel component; planned rest/queue is not driving."""
    route=row.get('route') or {};gateway=row.get('gateway_route') or {}
    if row.get('gateway_action') in ('drive_to_stay','drive_to_airport') and gateway.get('provider'):
        route={**gateway,'mode':'driving','self_drive':True,'driving_minutes':gateway.get('minutes'),'minutes':(_num(gateway.get('minutes')) or 0)+(_num(gateway.get('buffer_minutes')) or 0),'drive_rest_buffer_minutes':0}
    if not route or not route.get('provider') or route.get('estimated') or route.get('distance_m') is None:return None
    m=_num(route.get('minutes'));dist=_num(route.get('distance_m'))
    if m is None or dist is None or m<=0:return None
    veh=route.get('mode')=='driving';mixed=bool(route.get('scenic_shuttle'))
    if not veh:return dict(total_minutes=m,drive_m=0,drive_minutes=0,drive=False,mixed=False)
    dm=_num(route.get('driving_distance_m')) if mixed else dist
    dt=_num(route.get('driving_minutes'))
    if dt is None and route.get('driving_duration_sec') is not None:
        seconds=_num(route['driving_duration_sec']);dt=seconds/60 if seconds is not None else None
    if dt is None and not mixed:
        buffer=_num(route.get('drive_rest_buffer_minutes'))
        if buffer is None:
            match=re.search(r'含途中安全停车休息预留(\d+)分钟',str(route.get('summary') or ''))
            buffer=float(match.group(1)) if match else 0
        dt=m-buffer if m>=buffer else None
    return dict(total_minutes=m,drive_m=dm,drive_minutes=dt,drive=True,mixed=mixed and dt is None)


def _hotel_key(x):
    return str(x.get('name') or '').strip(),str(x.get('address') or '').strip()


def profile(result):
    c=result.get('constraints') or {};it=result.get('itinerary') or {};days=it.get('days') or [];v=journal.overview(result)
    problems=journal.release_problems(result);formal=bool(result.get('release_checked') and not problems)
    attrs=[x for d in days for x in d.get('items') or [] if x.get('type')=='attraction'];targets=c.get('visit_targets') or []
    if not targets and c.get('must_do'):targets=destinations.extract('',str(c['must_do']),str(c.get('city') or ''),explicit_only=True)
    goals=[{'name':str(t.get('name') or ''),'matched':any(destinations.matches(t,x) for x in attrs)} for t in targets if isinstance(t,dict) and t.get('name')]
    daily=[];hotel_runs=[];hotel_unknown=False;previous=None;source_count=0;drive_km_known=True;drive_time_known=True;drive_total_m=0.;drive_total_min=0.;drive_days=[];mixed_count=0;route_total=0.;all_rest=0;span=[]
    for di,d in enumerate(days):
        items=d.get('items') or [];visit=[x['name'] for x in items if x.get('name') and x.get('type')=='attraction']
        route_metrics=[m for x in items if (m:=_route_metric(x)) is not None];source_count+=len(route_metrics)
        minutes=sum(m['total_minutes'] for m in route_metrics);route_total+=minutes
        drivers=[m for m in route_metrics if m['drive']];distance=sum(m['drive_m'] or 0 for m in drivers);drive_time=sum(m['drive_minutes'] or 0 for m in drivers)
        missing_m=any(m['drive_m'] is None for m in drivers);missing_t=any(m['drive_minutes'] is None for m in drivers);drive_km_known &= not missing_m;drive_time_known &= not missing_t;mixed_count+=sum(m['mixed'] for m in drivers)
        drive_total_m+=distance;drive_total_min+=drive_time
        if drivers:drive_days.append((di+1,drive_time,missing_t))
        rest=sum(_duration(x) or 0 for x in items if x.get('type')=='rest');all_rest+=rest
        timed=[(validator.parse_hm(x.get('start')),validator.parse_hm(x.get('end'))) for x in items if not journal.accounting(x) and (x.get('start') or x.get('end'))]
        activity=max(e for _,e in timed)-min(a for a,_ in timed) if timed and all(a is not None and e is not None and e>a for a,e in timed) else None
        if activity is not None:span.append((di+1,activity))
        hotels=[x for x in items if x.get('type') in ('hotel','accommodation')]
        hotel_name=''
        if di<len(days)-1:
            hotel_keys={_hotel_key(x) for x in hotels if x.get('name')}
            if len(hotel_keys)!=1:hotel_unknown=True;previous=None
            else:
                key=next(iter(hotel_keys));hotel_name=key[0]
                if previous==key:hotel_runs[-1]['nights']+=1
                else:hotel_runs.append({'name':hotel_name,'nights':1,'first_day':di+1});previous=key
        daily.append(dict(day=di+1,title=journal.day_title(d),date=d.get('date'),stops=visit,hotel=hotel_name,rest_minutes=rest,activity_minutes=activity,connection_minutes=round(minutes) if route_metrics else None,drive_km=round(distance/1000,1) if drivers and not missing_m else None,known_drive_minutes=round(drive_time) if drivers else None,drive_minutes=round(drive_time) if drivers and not missing_t else None,drive_partial=missing_t))
    people=_num(c.get('people'));cap=v['cap'];amount=v['total'] if formal else None
    max_known=max(drive_days,key=lambda p:p[1],default=None);peak=max(span,key=lambda p:p[1],default=None)
    return {'edition':journal.edition_id(result),'title':journal.route_title(result) or c.get('city') or '旅行','label':(result.get('variant') or {}).get('label',''),
            'formal':formal,'status':'已通过正式校验' if formal else ('示例／草稿' if result.get('draft') or result.get('example') else '尚未通过正式校验'),
            'issues':problems[:4] if not formal else [],'base':{**{k:c.get(k) for k in BASE_FIELDS},'budget':cap},'reference_date':journal.reference_date_label(result),
            'people':int(people) if people else None,'days':len(days),'total':amount,'per_person':round(amount/people,2) if amount is not None and people else None,'cap':cap,'target':_num(c.get('budget_target')),
            'pending':v['pending'],'visit_count':len(attrs),'goals':goals,'unparsed_goals':bool(c.get('must_do') and not goals),'daily':daily,'nights':max(0,len(days)-1),
            'hotel_runs':hotel_runs,'longest_stay_name':max(hotel_runs,key=lambda x:x['nights'],default={}).get('name') if not hotel_unknown else None,'hotel_switches':max(0,len(hotel_runs)-1) if not hotel_unknown else None,'longest_stay':max((x['nights'] for x in hotel_runs),default=0) if not hotel_unknown else None,
            'drive_km':round(drive_total_m/1000,1) if drive_days and drive_km_known else None,'known_drive_km':round(drive_total_m/1000,1) if drive_days else None,
            'drive_minutes':round(drive_total_min) if drive_days and drive_time_known else None,'known_drive_minutes':round(drive_total_min) if drive_days else None,
            'max_drive_day':max_known[0] if max_known and drive_time_known else None,'max_drive_minutes':round(max_known[1]) if max_known and drive_time_known else None,
            'known_max_drive_day':max_known[0] if max_known else None,'known_max_drive_minutes':round(max_known[1]) if max_known else None,'mixed_segments':mixed_count,
            'source_segments':source_count,'connection_minutes':round(route_total) if source_count else None,'rest_minutes':all_rest,'min_rest_day':min((x['rest_minutes'] for x in daily),default=None),
            'max_activity_day':peak[0] if peak and len(span)==len(days) else None,'max_activity_minutes':peak[1] if peak and len(span)==len(days) else None}


def _cohort_value(key,value):
    if key in ('days','people','rooms','budget','budget_target'):
        return _num(value)
    if key in ('max_walk_km','min_rest_minutes','max_daily_hours'):
        return _num(value) or 0.0
    if key in ('local_self_drive','strict_accessibility','no_mountain','pet','complete_meals'):
        return value is True or str(value).lower() in ('1','true','yes')
    if key in ('hard','avoid'):
        return tuple(sorted(str(x).strip() for x in value)) if isinstance(value,(list,tuple)) else str(value or '').strip()
    if key in ('city','origin'):return str(value or '').strip().removesuffix('市')
    return str(value or '').strip()


def _cohort_value(key,value):
    if key in ('days','people','rooms','budget','budget_target'):
        return _num(value)
    if key in ('max_walk_km','min_rest_minutes','max_daily_hours'):
        return _num(value) or 0.0
    if key in ('local_self_drive','strict_accessibility','no_mountain','pet','complete_meals'):
        return value is True or str(value).lower() in ('1','true','yes')
    if key in ('hard','avoid'):
        return tuple(sorted(str(x).strip() for x in value)) if isinstance(value,(list,tuple)) else str(value or '').strip()
    if key in ('city','origin'):return str(value or '').strip().removesuffix('市')
    return str(value or '').strip()


def cohort(profiles):
    if not profiles:return {'comparable':False,'differences':[],'route_goals_differ':False}
    different=[]
    for key,label in BASE_FIELDS.items():
        vals={json.dumps(_cohort_value(key,p['base'].get(key)),ensure_ascii=False,sort_keys=True,default=str) for p in profiles}
        if len(vals)>1:different.append(label)
    for key in ('origin','city','start_date','days','people','budget'):
        if any(p['base'].get(key) in (None,'') or (key in ('days','people') and not _num(p['base'].get(key))) for p in profiles):different.append(BASE_FIELDS[key]+'缺少记录')
    date_labels={p['reference_date'] for p in profiles}
    if len(date_labels)>1:different.append('日期性质')
    goal_sets={tuple(sorted(g['name'] for g in p['goals'])) for p in profiles}
    return {'comparable':not different and all(p['formal'] for p in profiles),'differences':different,'route_goals_differ':len(goal_sets)>1 or any(p['unparsed_goals'] for p in profiles)}


def duration_text(n):
    if n is None:return '缺少独立时长'
    h,m=divmod(int(n),60);return (f'{h}小时' if h else '')+(f'{m}分' if m or not h else '')
