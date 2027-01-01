"""On-demand public opening reference for one exact, released attraction.

Not a live open/closed detector, ticket/booking check, or plan mutation.
"""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import math,re,unicodedata
from . import tools,config,journal,navigation,calendar_export,osm_map,place_sources,validator,official

MAX_DAYS_AHEAD=31
MAX_MATCH_METERS=200
PROVIDERS={'amap':'高德地图','tencent':'腾讯地图','geoapify':'Geoapify','osm':'OpenStreetMap'}

class OpeningIssue(ValueError):pass

def _norm(v):return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(v or '').strip())).casefold()

def _point_wgs(lng,lat,system):
    try:a,b=float(lng),float(lat)
    except (TypeError,ValueError):return None
    if not math.isfinite(a) or not math.isfinite(b) or not -180<=a<=180 or not -90<=b<=90:return None
    if system=='GCJ-02':return osm_map.gcj_to_wgs(a,b)
    return (a,b) if system=='WGS-84' else None

def _identity(original,poi,city):
    if not _norm(poi.get('name')):return False
    if _norm(original.get('name'))==_norm(poi.get('name')):return True
    a,b=place_sources.match(original,city),place_sources.match(poi,city)
    return bool(a and b and tuple(a['names'])==tuple(b['names']))

def _valid_category(poi,original):
    category=_norm(poi.get('type'));name=str(poi.get('name') or '')
    if any(k in category for k in ('交通设施','交通服务','道路','餐饮','住宿','restaurant','public_transport','accommodation')):return False
    if name!=original.get('name') and any(k in name for k in ('停车场','公交站','售票处','游客中心')):return False
    return True

def _match(result,original,point,city):
    provider=result.get('map_provider')
    if provider not in PROVIDERS:return None,'地图来源不明，未采用本次返回。'
    overseas=config.is_overseas(city);normalized_system='WGS-84' if overseas else 'GCJ-02'
    anchor=_point_wgs(point['lng'],point['lat'],point['coordinate_system']);matches=[]
    for x in result.get('pois') or []:
        if not isinstance(x,dict) or not _identity(original,x,city) or not _valid_category(x,original):continue
        place=_point_wgs(x.get('lng'),x.get('lat'),normalized_system)
        if not place or not anchor:continue
        meters=tools.haversine_m(*anchor,*place)
        if meters<=MAX_MATCH_METERS:matches.append((meters,x,place))
    if not matches:return None,'未获得同名/已知别名且坐标在原地点200米内的景点条目。未使用邻近商家。'
    matches.sort(key=lambda x:x[0]);first=matches[0]
    for other in matches[1:]:
        # Distinct entrances or records with conflicting hours cannot be picked
        # by convenience. Exact duplicate listings may be collapsed.
        if tools.haversine_m(*first[2],*other[2])>35 or _norm(first[1].get('open_time'))!=_norm(other[1].get('open_time')):
            return None,'地图返回多个相近同名地点或不同营业记录，不能确认唯一对应。'
    return first,''

def _regular(raw,when,start,end):
    if not raw:return 'no_hours','地图同一地点未提供营业时段；不能编造当日开馆状态。'
    if any(x in raw for x in ('暂停营业','暂停开放','临时闭馆','暂时关闭','永久关闭','暂不开放')):
        return 'notice','地图条目包含暂停/关闭字样，但没有可靠指定日期的馆方公告；请先看官方入口，勿按旧计划直接出发。'
    if when.weekday() in validator.closed_weekdays(raw):
        return 'conflict','当前公开常规规则标注该星期闭馆；节假日或临时调整须以馆方当日公告为准。'
    if any(x in raw for x in ('夏季','冬季','旺季','淡季','特殊营业','仅限','不定期','具体时间','详见公告','节日另行')) or re.search(r'\b(?:PH|SH)\b',raw):
        return 'complex','公开规则含季节或特殊日期条件，不能确认指定日期的时段。'
    # A simple everyday time range or explicitly noted closed weekdays is
    # usable as routine reference. Avoid combining different weekday periods.
    stripped=re.sub(r'(?:每)?周[一二三四五六日天](?:闭馆|闭园|休息|不开放|暂停开放|全天不开放)','',raw)
    if re.search(r'(?:周|星期)[一二三四五六日天]|\b(?:Mo|Tu|We|Th|Fr|Sa|Su)\b',stripped):
        return 'complex','公开规则包含分星期时段，未能可靠解析指定日期；请查看原始条目。'
    for h1,m1,h2,m2 in validator.TIME_RANGE.findall(raw):
        h1,m1,h2,m2=map(int,(h1,m1,h2,m2))
        if not (0<=h1<24 and 0<=m1<60 and 0<=h2<=24 and 0<=m2<60 and (h2!=24 or m2==0)):
            return 'no_hours','地图条目时分格式无效，未推断营业时段。'
    windows=validator.opening_windows(raw)
    if not windows or any(not (0<=a<1440 and a<b<=2880) for a,b in windows):return 'no_hours','地图同一地点未提供可可靠解析的常规营业时段。'
    if any(a<=start and end<=b for a,b in windows):
        return 'matches','原安排落在目前公开常规时段内。这不等于指定日期已确认开门、没有特殊闭馆或有余票。'
    return 'conflict','原安排与目前公开常规营业时段不匹配；如有临时或节假日公告，以馆方为准。'

def refresh(result,day_no,index,*,search=None,now=None):
    if not result.get('release_checked') or journal.release_problems(result):raise OpeningIssue('请打开本机正式原件，再查看已验景点营业参考。')
    days=(result.get('itinerary') or {}).get('days') or [];c=result.get('constraints') or {}
    if type(day_no) is not int or not 1<=day_no<=len(days):raise OpeningIssue('请选择正式行程中的一天。')
    day=days[day_no-1];items=day.get('items') or []
    if type(index) is not int or not 0<=index<len(items) or items[index].get('type')!='attraction':raise OpeningIssue('仅支持正式原件中的具体景点，不查询交通、住宿或简餐。')
    item=items[index];point=navigation.exact_point(item,c,formal=True)
    if not point:raise OpeningIssue('该景点没有可用已验点位，未向地图发送请求。')
    planned=validator.day_date(day,c,day_no-1)
    if planned is None:raise OpeningIssue('缺少实际计划日期，不用今日营业冒充出行日期。')
    start,end=validator.parse_hm(item.get('start')),validator.parse_hm(item.get('end'))
    if start is None or end is None or end<=start:raise OpeningIssue('原定参观时段不完整。')
    city=str(item.get('query_city') or c.get('city') or '')
    zone=calendar_export.city_zone(city) or (calendar_export.city_zone(c.get('city')) if point['coordinate_system']=='GCJ-02' else None)
    if not zone:raise OpeningIssue('地点当地时区未确认，不作日期判断。')
    stamp=now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:raise OpeningIssue('查询时刻必须含时区。')
    local=stamp.astimezone(ZoneInfo(zone));delta=(planned-local.date()).days
    record=place_sources.match(item,city) or {}
    nav=navigation.links_for(result,day_no-1,index);link=next((l for l in nav.get('links') or [] if l.get('kind')=='marker'),None)
    report={'edition':journal.edition_id(result),'day':day_no,'index':index,'name':item['name'],'date':planned.isoformat(),
            'scheduled':f'{item["start"]}–{item["end"]}','region':city,'timezone':zone,'queried_at':local.isoformat(timespec='seconds'),
            'original_hours':str(item.get('open_time') or ''),'original_address':str(item.get('address') or ''),
            'official_address':str(record.get('official_address') or ''),'official_location_url':official.safe_url(record.get('official_location_url')),
            'booking_note':str(item.get('booking_note') or record.get('booking_note') or ''),
            'booking_url':official.safe_url(item.get('booking_url') or record.get('booking_url')),'booking_source':official.safe_url(record.get('booking_source')),
            'opening_url':official.safe_url(item.get('opening_url') or record.get('opening_url')),
            'map_url':link.get('url') if link else '', 'provider':None,'fresh_hours':'','fresh_address':'','source_website':'','match_meters':None,'requested':False,'map_attempts':[],
            'date_context':'今日计划' if delta==0 else '未来日期的常规时段参考' if delta>0 else '已过去的计划日期',
            'note':'只在点击时查询当前公开地图条目，不代表指定日期临时开闭馆、入园截止、余票或预约成功。原行程、价格、坐标和预约状态不变。'}
    def finish(status,message):
        report.update(status=status,message=message)
        original=report.get('original_address');official_address=report.get('official_address');fresh=report.get('fresh_address')
        if official_address and any(text and _norm(text) not in _norm(official_address) and _norm(official_address) not in _norm(text) for text in (fresh,original)):
            report['address_note']='地图地址与馆方主管机关公布的机构地址不同；本次不改原件坐标或门牌，请通过精确点位及机构公开地址核对入口。'
        else:report['address_note']=''
        if status in ('conflict','notice'):
            report['suggestion']='这是必去地点，不能自动删除；先按馆方公告确认再调整当日时间或重新规划。' if validator.required_place(item,c) else '如馆方确认不可游览，再用正式换站或重新规划；保留原行程直到你确认。'
        else:report['suggestion']='参观前查看场馆公告和实际预约时段；不要根据地图常规时段推断临时开放。'
        return report
    if delta<0:return finish('past','计划日期已经过去，不用今天的营业条目回推当时实况；未请求地图。')
    if delta>MAX_DAYS_AHEAD:return finish('future','出行日期距今天超过31天，当前常规营业不代表远期季节安排；未请求地图，请临近出发再查看。')
    overseas=config.is_overseas(city);center=(point['lng'],point['lat'])
    if not overseas and point['coordinate_system']=='WGS-84':center=osm_map.wgs_to_gcj(*center)
    elif overseas and point['coordinate_system']=='GCJ-02':center=osm_map.gcj_to_wgs(*center)
    report['requested']=True
    try:data=(search or tools.search_poi)(city,item['name'],count=5,center=center)
    except (tools.ToolError,OSError,TimeoutError,ValueError):return finish('unavailable','地图服务暂未返回可用数据；原计划公开参考和入口仍保留。')
    if isinstance(data,dict):
        report['map_attempts']=[{'provider':PROVIDERS[x['provider']],'ok':x.get('ok') is True} for x in (data.get('map_attempts') or [])[:6] if isinstance(x,dict) and x.get('provider') in PROVIDERS]
    if not isinstance(data,dict) or not data.get('success'):return finish('unavailable','地图服务暂未返回可用数据；不猜测营业状态。')
    report['provider']=PROVIDERS.get(data.get('map_provider'));match,reason=_match(data,item,point,city)
    if not match:return finish('ambiguous',reason)
    meters,poi,_=match;raw=str(poi.get('open_time') or '').strip()[:400];report.update(fresh_hours=raw,fresh_address=str(poi.get('address') or '')[:180],source_website=official.safe_url(poi.get('website')),match_meters=round(meters,1))
    status,message=_regular(raw,planned,start,end)
    return finish(status,message)
