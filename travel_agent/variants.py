"""Select substantive, source-qualified alternatives instead of filling a quota.

No model calls here. Candidates keep their actual route edition and source data;
missing/duplicate/non-comparable outcomes are reported, never silently repainted.
"""
from __future__ import annotations
from math import isfinite
import re,json
from . import comparison,destinations,journal,tools,validator,osm_map

NUMERIC={'days','people','rooms','budget','budget_target','max_walk_km','min_rest_minutes','max_daily_hours','rental_daily_cap','flight_budget_cap','roadtrip_extra_cap'}
LIMITS={'max_walk_km','min_rest_minutes','max_daily_hours'}
BOOL={'local_only','local_self_drive','strict_accessibility','no_mountain','pet','complete_meals'}
UNORDERED={'hard','avoid'}
CORE={**comparison.BASE_FIELDS,'local_only':'仅当地段','pace':'行程节奏','rental_daily_cap':'租车预算','flight_budget_cap':'飞机预算','roadtrip_extra_cap':'自驾额外预算'}


def _num(v):
    try:n=float(v);return n if isfinite(n) else None
    except (TypeError,ValueError):return None


def _norm(key,value):
    if key in NUMERIC:
        return (_num(value) or 0.0) if key in LIMITS else _num(value)
    if key in BOOL:return value is True or str(value).strip().lower() in ('1','true','yes')
    if key in UNORDERED:
        if value is None:return ()
        if isinstance(value,(list,tuple,set)):return tuple(sorted(str(x).strip() for x in value if str(x).strip()))
        return (str(value).strip(),) if str(value).strip() else ()
    text=str(value or '').strip()
    if key in ('city','origin'):return text.removesuffix('市').casefold()
    if key=='start_date':return text[:10]
    return re.sub(r'\s+','',text).casefold()


def _local(c):
    return _norm('local_only',c.get('local_only')) or (bool(c.get('origin')) and _norm('origin',c.get('origin'))==_norm('city',c.get('city')))


def _core_differences(a,b,*,requested=False):
    different=[]
    for key,label in CORE.items():
        v=a.get(key)
        if not requested and key=='pace':continue # variant pace is a tradeoff if not explicitly fixed
        if requested and (key not in a or v is None or v=='' or key in ('hard','avoid') and not v or key=='transport_mode' and v=='auto' or key in ('budget_target','rental_daily_cap','flight_budget_cap','roadtrip_extra_cap') and not _num(v)):
            continue
        if key=='origin' and _local(a) and _local(b):continue
        if key=='local_only':
            if _local(a)!=_local(b):different.append(label)
            continue
        if _norm(key,v)!=_norm(key,b.get(key)):different.append(label)
    return different


def _name(s):
    text=re.sub(r'[\W_]+','',str(s or '').casefold())
    for suffix in ('国家级风景名胜区','国家风景名胜区','国家级旅游景区','风景名胜区','旅游景区','风景区','旅游区','景区','景点'):
        if text.endswith(suffix) and len(text)>len(suffix)+1:return text[:-len(suffix)]
    return text


def _point(row):
    a,b=_num(row.get('lng')),_num(row.get('lat'))
    if a is None or b is None:return None
    if str(row.get('coordinate_system') or '').upper() in ('GCJ-02','GCJ02'):return osm_map.gcj_to_wgs(a,b)
    return a,b


def _same_place(a,b):
    x,y=_name(a.get('name')),_name(b.get('name'));pa,pb=_point(a),_point(b)
    if not x or not y:return False
    near=tools.haversine_m(*pa,*pb) if pa and pb else None
    if x==y:
        if a.get('address') and b.get('address') and _norm('address',a['address'])==_norm('address',b['address']):return True
        if near is not None:return near<=250
        c1,c2=_norm('city',a.get('query_city')),_norm('city',b.get('query_city'))
        return not (c1 and c2 and c1!=c2) and (not a.get('address') or not b.get('address') or _norm('address',a.get('address'))==_norm('address',b.get('address')))
    # Same-place aliases must also agree geographically; do not identify two
    # independent same-name outlets miles apart or generic landmarks by text.
    return bool(near is not None and near<=100 and min(len(x),len(y))>=2 and (x in y or y in x))


def _same_set(a,b):
    if len(a)!=len(b):return False
    remaining=list(b)
    for x in a:
        j=next((i for i,y in enumerate(remaining) if _same_place(x,y)),None)
        if j is None:return False
        remaining.pop(j)
    return True


def _rows(result,kinds):
    return [[x for x in d.get('items') or [] if x.get('type') in kinds and x.get('name')] for d in (result.get('itinerary') or {}).get('days') or []]


def _flat(rows):return [x for day in rows for x in day]


def _time(x):
    a,b=validator.parse_hm(x.get('start')),validator.parse_hm(x.get('end'))
    return (a,b) if a is not None and b is not None and b>a else None


def _distinct(a,b,pa,pb):
    if journal.edition_id(a)==journal.edition_id(b):return None
    av,bv=_rows(a,{'attraction'}),_rows(b,{'attraction'})
    if not _same_set(_flat(av),_flat(bv)):return '实际游览的地点有实质差异'
    ah,bh=_rows(a,{'hotel','accommodation'}),_rows(b,{'hotel','accommodation'})
    if len(ah)!=len(bh) or any(not _same_set(x,y) for x,y in zip(ah,bh)):return '住宿门店或连住夜数不同'
    # Same destinations, but intentionally longer/shorter visits or rest can be
    # a substantive pace choice. A 5-minute shift or edited prose alone is not.
    for x in _flat(av):
        y=next((v for v in _flat(bv) if _same_place(x,v)),None);tx,ty=_time(x),_time(y) if y else None
        if tx and ty and abs((tx[1]-tx[0])-(ty[1]-ty[0]))>=30:return '实际景点停留至少有30分钟差异'
    for da,db in zip(pa['daily'],pb['daily']):
        if abs(da['rest_minutes']-db['rest_minutes'])>=30:return '独立休息／简餐时段有实质差异'
        if da['activity_minutes'] is not None and db['activity_minutes'] is not None and abs(da['activity_minutes']-db['activity_minutes'])>=45:return '单日首末活动跨度至少有45分钟差异'
    ar,br=_rows(a,{'attraction','food','restaurant','meal','hotel','accommodation'}),_rows(b,{'attraction','food','restaurant','meal','hotel','accommodation'})
    for da,db in zip(ar,br):
        ta,tb=[t[0] for x in da if (t:=_time(x))],[t[0] for x in db if (t:=_time(x))]
        if ta and tb and abs(min(ta)-min(tb))>=60:return '实际活动开始时间至少相差一小时'
    changed_order=any(len(x)!=len(y) or any(not _same_place(u,v) for u,v in zip(x,y)) for x,y in zip(av,bv))
    if changed_order and pa['source_segments']==pb['source_segments'] and pa['connection_minutes'] is not None and pb['connection_minutes'] is not None:
        x,y=pa['connection_minutes'],pb['connection_minutes'];delta=abs(x-y)
        if delta>=20 and delta>=.1*max(x,y):return '相同景点的实际动线有可辨别的已测接驳时间差异'
    meals_a,meals_b=_flat(_rows(a,{'food','restaurant','meal'})),_flat(_rows(b,{'food','restaurant','meal'}))
    if len(meals_a)>=2 and len(meals_b)>=2:
        unmatched=sum(not any(_same_place(x,y) for y in meals_a) for x in meals_b)
        if unmatched>=2:return '真实正餐门店至少有两处不同'
    return None


def select(candidates,*,requested,payload=None,request=''):
    """Candidates are explicit (label,result,error reason) records in requested order."""
    payload=payload or {};accepted=[];profiles=[];accepted_details=[];rejected=[]
    required=destinations.extract(request,str(payload.get('must_do') or ''),str(payload.get('city') or '')) if payload else []
    for slot in candidates:
        label=str(slot.get('label') or '备选方案');result=slot.get('result')
        def reject(kind,reason,edition=None):
            item={'label':label,'kind':kind,'reason':str(reason)[:200]}
            if edition:item['edition']=edition
            rejected.append(item)
        if not result:
            reject('failed',slot.get('error') or '没有取得可验收行程');continue
        if not isinstance(result,dict):reject('unqualified','候选结构不完整，未通过正式校验');continue
        try:faults=journal.release_problems(result)
        except (ValueError,TypeError,KeyError,AttributeError):reject('unqualified','候选结构无法复核');continue
        if not result.get('release_checked') or faults:
            reject('unqualified','未通过正式校验'+('：'+'；'.join(faults[:2]) if faults else ''));continue
        c=result.get('constraints') or {};p=comparison.profile(result)
        changed=_core_differences(payload,c,requested=True)
        if changed:reject('conditions','与原明确条件不一致：'+'、'.join(changed),p['edition']);continue
        missing=[t for t in required if not any(destinations.matches(t,x) for x in _flat(_rows(result,{'attraction'}))) ]
        if missing:reject('conditions','缺少原指定去处：'+'、'.join(t['name'] for t in missing),p['edition']);continue
        if profiles:
            group=comparison.cohort([profiles[0],p]);different=_core_differences((accepted[0].get('constraints') or {}),c)
            if not group['comparable'] or different:
                reject('conditions','与同组核心条件不同：'+'、'.join(dict.fromkeys(group['differences']+different)),p['edition']);continue
        distinctions=[];duplicate=None
        for old,old_profile in zip(accepted,profiles):
            reason=_distinct(old,result,old_profile,p)
            if not reason:duplicate=old_profile;break
            distinctions.append(reason)
        if duplicate:
            reject('duplicate','与 '+duplicate['edition']+' 的实际路线、住宿及可证实节奏缺少实质差异，不重复出稿。',p['edition']);continue
        accepted.append(result);profiles.append(p);accepted_details.append({'label':label,'edition':p['edition'],'difference':'；'.join(dict.fromkeys(distinctions)) or '通过正式与核心条件校验'})
    missing_count=max(0,int(requested)-len(accepted));report={'requested':int(requested),'accepted':len(accepted),'shortfall':missing_count,'rejected':rejected,'accepted_details':accepted_details,'message':f'你选择 {requested} 套，获得 {len(accepted)} 套有实质差异且通过正式验收的方案。'+('未通过或重复的候选不凑数；未额外自动调用模型。' if missing_count else '全部按同组核心条件保留。')}
    return accepted,report
