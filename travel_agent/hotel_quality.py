"""Accommodation quality evidence, not a promise about actual rooms.

Hard numerical thresholds come from an affirmative explicit request. Source facts
are re-derived from the registered exact branch, never from arbitrary model notes.
"""
from math import isfinite
import re
from . import roadtrip_sources


HOTELS={'hotel','accommodation'}
SOFT=('优先','尽量','希望','最好','偏好','不强制','不要求','仅参考','不用','不必','不要只看','不需要')
NOTICE='住客卫生评分与开业年份为公开资料，不代表现场卫生、具体房型或入住库存。'


def requirements(c):
    """Recognize explicit numeric quality requirements without upgrading preferences."""
    out={}
    # Retain the full clauses: soft/negative wording must remain visible.
    for field,value in (('hotel_requirements',c.get('hotel_requirements')),('request',c.get('request'))):
        accommodation=field=='hotel_requirements'
        for clause in re.split(r'[，。；;\n！!？?]',str(value or '')):
            if field=='request':
                if any(w in clause for w in ('酒店','住宿','民宿','旅馆','宾馆','客房')):accommodation=True
                elif any(w in clause for w in ('餐厅','餐饮','景点','景区','机票','交通','航班')):accommodation=False
                if not accommodation:continue
            if any(word in clause for word in SOFT) or re.search(r'(?:不要|不选|拒绝)\s*(?:住|选择|安排)?\s*20\d{2}',clause):continue
            clean=re.search(r'(?:卫生(?:口碑)?(?:评分|分数|分)?|清洁(?:评分|分数))\s*(?:必须|要)?\s*(?:(至少|不低于|不少于|不能低于|不得低于|≥|>=|高于|大于)\s*)?(\d{1,2}(?:\.\d{1,2})?)\s*(?:/\s*(\d{1,2})|分)?\s*(以上|及以上|或以上|起|\+)?',clause)
            if clean and (clean[1] or clean[4] or '必须' in clause or '硬要求' in clause):
                score=float(clean[2])
                if clean[3] and int(clean[3])!=5:out['unsupported_scale']=int(clean[3])
                # Scores outside the rating scale are not silently clamped.
                strict=clean[1] in ('高于','大于')
                out['min_clean'],out['strict_clean']=max((out.get('min_clean',-1),out.get('strict_clean',False)),(score,strict))
            rejected_low=re.search(r'(?:卫生(?:口碑)?(?:评分|分数|分)?|清洁(?:评分|分数))\s*(?:低于|少于)\s*(\d{1,2}(?:\.\d{1,2})?)\s*(?:/\s*5|分)?\s*(?:不考虑|不接受|不选|不要|排除)',clause)
            if rejected_low:
                out['min_clean'],out['strict_clean']=max((out.get('min_clean',-1),out.get('strict_clean',False)),(float(rejected_low[1]),False))
            year=re.search(r'(20\d{2})\s*年\s*(以来|起|及以后|以后|之后|后|及之后)\s*(?:新)?(?:开业|装修|翻新)',clause)
            if not year:year=re.search(r'(?:开业|装修|翻新)(?:年份)?\s*(?:不早于|至少|从)\s*(20\d{2})\s*年\s*(以来|起|及以后|以后|之后|后|及之后)?',clause)
            if year:
                minimum=int(year[1])+(1 if year[2] in ('以后','之后','后','及之后') else 0)
                out['min_year']=max(out.get('min_year',0),minimum)
    return out


def _same_identity(item,identity):
    if not isinstance(identity,dict):return False
    for field in ('name','address','query_city'):
        if str(item.get(field) or '')!=str(identity.get(field) or ''):return False
    try:
        return all(isfinite(float(item[k])) and float(item[k])==float(identity[k]) for k in ('lng','lat'))
    except (TypeError,ValueError,KeyError):return False


def evidence_for(p,h):
    """Capture the public business identity actually used in the source lookup."""
    if roadtrip_sources.match(p)!=h:return None
    return {'catalog_url':h['url'],'checked_at':h.get('source_checked_at') or '2026',
            'opened_year':h['year'],'cleanliness_5':h.get('clean'),
            'map_identity':{k:p.get(k) for k in ('name','address','query_city','lng','lat')} | {'public_business_phone':p.get('tel') or ''}}


def record(item):
    """Re-derive source data from catalog and verified exact branch identity."""
    if item.get('type') not in HOTELS:return None
    try:
        if not item.get('query_city') or not all(isfinite(float(item[k])) for k in ('lng','lat')):return None
    except (ValueError,TypeError,KeyError):return None
    url=str(item.get('hotel_quality_url') or '')
    if 'hotel_quality_evidence' in item:
        proof=item['hotel_quality_evidence']
        if not isinstance(proof,dict) or not _same_identity(item,proof.get('map_identity')):return None
        h=roadtrip_sources.match({**item,'tel':proof['map_identity'].get('public_business_phone')})
        if h and h['url']==url==proof.get('catalog_url') and proof.get('opened_year')==h['year'] and proof.get('cleanliness_5')==h.get('clean') and proof.get('checked_at')==(h.get('source_checked_at') or '2026'):return h
        return None
    # Legacy direct-address records can still be re-identified from the exact
    # published branch and URL; alternate addresses need retained phone proof.
    h=roadtrip_sources.match(item)
    return h if h and h['url']==url else None


def public(item):
    h=record(item)
    if h:return {'state':'verified','note':roadtrip_sources.label(h),'url':h['url'],'year':h['year'],'cleanliness':h.get('clean')}
    # Old released results may contain a source that was checked earlier but lost
    # the alternate branch's phone proof. Preserve the source, not a new claim.
    note=str(item.get('hotel_quality_note') or '');url=str(item.get('hotel_quality_url') or '')
    for row in roadtrip_sources.HOTELS:
        name=roadtrip_sources.norm(item.get('name'))
        if name not in {roadtrip_sources.norm(row['name']),*(roadtrip_sources.norm(a) for a in row.get('aliases',()))}:continue
        if url==row['url'] and note==roadtrip_sources.label(row) and str(item.get('query_city') or '').removesuffix('市').removesuffix('县')==row['city'].removesuffix('市').removesuffix('县') and any(all(t in str(item.get('address') or '') for t in group) for group in row.get('alternate_tokens',())):
            return {'state':'recorded','note':'原稿公开资料记录：'+note+'；原件未保留足够门店独立复核依据。','url':url,'year':None,'cleanliness':None}
    return {'state':'unavailable','note':'未取得可独立复核的本店卫生评分及开业年份。','url':'','year':None,'cleanliness':None}


def rows(result):
    return [(d.get('day'),it) for d in (result.get('itinerary') or {}).get('days') or [] for it in d.get('items') or [] if it.get('type') in HOTELS]


def summary(result):
    public_rows=[public(it) for _,it in rows(result)]
    return {'total':len(public_rows),'verified':sum(x['state']=='verified' for x in public_rows),
            'recorded':sum(x['state']=='recorded' for x in public_rows),'notice':NOTICE}


def satisfies(h,req):
    if not h or 'unsupported_scale' in req:return False
    if 'min_clean' in req:
        score=h.get('clean')
        if score is None or score<req['min_clean'] or req['strict_clean'] and score==req['min_clean']:return False
    return 'min_year' not in req or h['year']>=req['min_year']


def audit(result):
    req=requirements(result.get('constraints') or {})
    if not req:return []
    if 'unsupported_scale' in req and rows(result):return [f"要求卫生评分为{req['unsupported_scale']}分制；当前独立来源是5分制，不跨平台换算，请明确评分口径。"]
    faults=[]
    for day,it in rows(result):
        h=record(it);who=f"第{day}晚「{it.get('name')}」"
        if not h:
            faults.append(who+'缺少与实际分店匹配的公开开业/卫生来源，无法满足明确住宿硬要求')
            continue
        score=h.get('clean')
        if 'min_clean' in req and (score is None or score<req['min_clean'] or req['strict_clean'] and score==req['min_clean']):
            sign='高于' if req['strict_clean'] else '不低于'
            faults.append(who+f"公开卫生评分未能达到{sign}{req['min_clean']:g}/5")
        if 'min_year' in req and h['year']<req['min_year']:
            faults.append(who+f"无{req['min_year']}年起开业或翻新证据")
    return faults
