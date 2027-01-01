"""Portable tentative calendar export from saved itinerary times, never appointments.

RFC 5545 UTC DTSTART/DTEND avoid floating times, ambiguous DST and missing
VTIMEZONE. Known city-to-IANA mapping is deliberately finite; unknown location
and unproved arrival day reject export instead of assuming the user's timezone.
"""
from __future__ import annotations
from datetime import date,datetime,time,timedelta,timezone
import hashlib,json,re
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from . import config,destinations,journal,regions,zh_labels

class CalendarError(ValueError):pass

OVERSEAS_ZONES={
 '东京':'Asia/Tokyo','东京都':'Asia/Tokyo','大阪':'Asia/Tokyo','京都':'Asia/Tokyo','北海道':'Asia/Tokyo',
 '曼谷':'Asia/Bangkok','清迈':'Asia/Bangkok','普吉岛':'Asia/Bangkok','普吉':'Asia/Bangkok','新加坡':'Asia/Singapore',
 '首尔':'Asia/Seoul','釜山':'Asia/Seoul','巴黎':'Europe/Paris','伦敦':'Europe/London','纽约':'America/New_York',
 '悉尼':'Australia/Sydney','罗马':'Europe/Rome','巴塞罗那':'Europe/Madrid',
}
_CITY_ZONES={}
for province,cities in regions.PROVINCE_CITIES.items():
    zone={'台湾省':'Asia/Taipei','香港特别行政区':'Asia/Hong_Kong','澳门特别行政区':'Asia/Macau'}.get(province,'Asia/Shanghai')
    for city in [province,*cities]:
        _CITY_ZONES[city]=zone;_CITY_ZONES[city.removesuffix('市')]=zone
for city in destinations.SIGHT_CITY_HINTS.values():
    _CITY_ZONES.setdefault(city,'Asia/Shanghai');_CITY_ZONES.setdefault(city.removesuffix('市'),'Asia/Shanghai')
for city,zone in OVERSEAS_ZONES.items():
    _CITY_ZONES[city]=zone;_CITY_ZONES[config.OVERSEAS_QUERY[city].casefold()]=zone
for city,alias in {'香港特别行政区':'香港','澳门特别行政区':'澳门','Hong Kong':'香港','Macau':'澳门','Taipei':'台北市','Tokyo':'东京','Kyoto':'京都','Osaka':'大阪','New York':'纽约','Paris':'巴黎','London':'伦敦','Singapore':'新加坡','Sydney':'悉尼','Seoul':'首尔','Bangkok':'曼谷','Rome':'罗马','Barcelona':'巴塞罗那','Ürümqi':'乌鲁木齐市','Urumqi':'乌鲁木齐市','Shenzhen':'深圳市'}.items():
    _CITY_ZONES[city.casefold()]=_CITY_ZONES[alias]


def city_zone(name):
    name=str(name or '').strip()
    return _CITY_ZONES.get(name) or _CITY_ZONES.get(name.casefold())


def _fail(name,why):raise CalendarError(f'{name or "行程"}：{why}。没有生成日历，原手册不变。')


def _date(value):
    try:return date.fromisoformat(str(value))
    except (TypeError,ValueError):return None


def _clock(value):
    m=re.fullmatch(r'\s*(\d{1,2})[:：](\d{2})\s*',str(value or ''))
    if not m:return None
    try:return time(int(m.group(1)),int(m.group(2)))
    except ValueError:return None


def _utc(day,clock,zone,name):
    if not day or not clock or not zone:_fail(name,'日期、时间或当地时区缺少确切依据')
    try:z=ZoneInfo(zone)
    except ZoneInfoNotFoundError:_fail(name,'本机缺少此地区时区资料')
    naive=datetime.combine(day,clock);choices=set()
    for fold in (0,1):
        local=naive.replace(tzinfo=z,fold=fold);candidate=local.astimezone(timezone.utc)
        if candidate.astimezone(z).replace(tzinfo=None)==naive:choices.add(candidate)
    if len(choices)!=1:_fail(name,'当地夏令时切换导致时刻不存在或重复，不能猜测')
    return next(iter(choices))


def _day(c,d,i):
    if d.get('date'):
        return _date(d['date'])
    start=_date(c.get('start_date'));return start+timedelta(days=i) if start else None


def _item_zone(c,item,name):
    known=city_zone(item.get('query_city') or c.get('city'))
    base=city_zone(c.get('city'))
    system=str(item.get('coordinate_system') or c.get('coordinate_system') or '').upper()
    if known and system=='GCJ-02' and known not in ('Asia/Shanghai','Asia/Hong_Kong','Asia/Macau','Asia/Taipei'):_fail(name,'地图坐标地区与当地时区矛盾')
    if not known and base=='Asia/Shanghai' and system=='GCJ-02':
        # For mapped mainland tours, actual domestic coordinate metadata is
        # retained even when a county is absent from the prefecture table.
        known=base
    if not known:_fail(name,'没有已知地点的当地时区依据')
    return known


def _legs(it,direction):
    vals=[x for x in (it.get('long_haul') or {}).get('legs') or [] if x.get('direction')==direction]
    return vals[0] if len(vals)==1 else {}


def _event_span(c,it,item,day):
    name=item.get('name');a,b=_clock(item.get('start')),_clock(item.get('end'))
    if not a or not b:_fail(name,'缺少完整明确的起止时间，不自动补一小时')
    direction=item.get('long_haul')
    end_day=item.get('arrival_date') or item.get('end_date');explicit_end=_date(end_day) if end_day else None
    if end_day and explicit_end is None:_fail(name,'到达日期格式无效')
    if direction:
        if direction not in ('outbound','inbound'):_fail(name,'往返方向不明确')
        origin,dest=(c.get('origin'),c.get('city')) if direction=='outbound' else (c.get('city'),c.get('origin'))
        z1,z2=city_zone(origin),city_zone(dest);leg=_legs(it,direction)
        if not z1 or not z2:_fail(name,'往返两端当地时区均须明确')
        # Cross-zone or overnight arrival must be backed by stored exact dates
        # or a unique arrival day matching measured/published duration.
        leg_end=_date(leg.get('arrival_date')) if leg.get('arrival_date') else None
        if leg.get('arrival_date') and not leg_end:_fail(name,'来源到达日期无效')
        if explicit_end and leg_end and explicit_end!=leg_end:_fail(name,'到达日期与班次来源矛盾')
        explicit_end=explicit_end or leg_end
        source_matches=(_clock(leg.get('departure_time'))==a and _clock(leg.get('arrival_time'))==b)
        if leg and (leg.get('departure_time') or leg.get('arrival_time')) and not source_matches:_fail(name,'行程时刻与班次来源矛盾')
        def duration():
            try:return int(leg.get('duration_min') or item.get('duration_min') or 0)
            except (ValueError,TypeError):return 0
        dur=duration();start=_utc(day,a,z1,name)
        if explicit_end:
            if (z1!=z2 or explicit_end!=day or b<=a) and not (source_matches and (leg_end or dur>0)):
                _fail(name,'跨日或跨时区的到达日期缺少匹配班次来源')
            end=_utc(explicit_end,b,z2,name)
            if dur>0 and abs((end-start).total_seconds()/60-dur)>1:_fail(name,'到达日期时刻与来源行程时长冲突')
        elif z1==z2 and b>a:
            end=_utc(day,b,z2,name)
            if dur>0 and abs((end-start).total_seconds()/60-dur)>1:_fail(name,'起止时刻与来源行程时长冲突')
        elif dur>0 and source_matches:
            possible=[]
            for offset in (-1,0,1,2):
                try:candidate=_utc(day+timedelta(days=offset),b,z2,name)
                except CalendarError:continue
                if candidate>start and abs((candidate-start).total_seconds()/60-dur)<=1:possible.append(candidate)
            if len(possible)!=1:_fail(name,'跨日或跨时区抵达日期无法由来源时间唯一确定')
            end=possible[0]
        else:_fail(name,'跨日或跨时区缺少来源抵达日期/完整时长，不猜测')
        detail=f'出发当地 {day.isoformat()} {a.strftime("%H:%M")} ({z1})；到达当地 {end.astimezone(ZoneInfo(z2)).strftime("%Y-%m-%d %H:%M")} ({z2})。航班或车次仅作计划参考，未确认出票或预约。'
    else:
        z=_item_zone(c,item,name);start=_utc(day,a,z,name);end=_utc(explicit_end or day,b,z,name)
        detail=f'当地时间 {day.isoformat()} {a.strftime("%H:%M")} – {end.astimezone(ZoneInfo(z)).strftime("%Y-%m-%d %H:%M")} ({z})。'
    if end<=start:_fail(name,'结束时间不晚于开始时间，跨日必须有明确日期')
    return start,end,detail


def _escape(value):return str(value or '').replace('\\','\\\\').replace(';','\\;').replace(',','\\,').replace('\r\n','\n').replace('\r','\n').replace('\n','\\n')


def _fold(line):
    chunks=[];cur=''
    for ch in line:
        if len((cur+ch).encode('utf-8'))>(74 if chunks else 75):chunks.append(cur);cur=ch
        else:cur+=ch
    return '\r\n '.join(chunks+[cur])


def build(result):
    """Complete atomic export. No partial/guessed calendar, no automatic import."""
    c=result.get('constraints') or {};it=result.get('itinerary') or {};days=it.get('days') or []
    if result.get('release_checked') and journal.release_problems(result):_fail('原手册','未通过正式校验')
    haul=it.get('long_haul') or {}
    ref=bool(haul.get('future_reference') or c.get('future_reference') or c.get('reference_date') or any(leg.get('future_reference') for leg in haul.get('legs') or []) or any(row.get('future_reference') for d in days for row in d.get('items') or []))
    if ref:_fail('出发日期','为远期参考日期且交通未确认，请先确定日期和班次再导入（仍可保存离线手册）')
    city=c.get('city') or it.get('city') or '旅行';events=[];last=None
    for di,d in enumerate(days):
        local_day=_day(c,d,di)
        for index,item in enumerate(d.get('items') or []):
            if item.get('roadtrip_rental') and not (item.get('start') or item.get('end')):continue
            if journal.accounting(item) and not any(item.get(k) for k in ('long_haul','gateway_action','roadtrip_anchor','reserved','locked')):continue
            name=str(item.get('name') or '').strip()
            if not name:_fail('行程','有未命名活动')
            start,end,detail=_event_span(c,it,item,local_day)
            if last and start<last:_fail(name,'转换为真实时间后与前一活动重叠，请核对日期/时区')
            last=end
            events.append(dict(di=di,index=index,name=name,kind=str(item.get('type') or ''),start=start,end=end,detail=detail,address=str(item.get('address') or ''),cost=item.get('cost')))
    if not events:_fail(city,'没有可用时段')
    signature=hashlib.sha256(json.dumps((c.get('city'),c.get('origin'),c.get('start_date'),c.get('people'),c.get('budget'),events),ensure_ascii=False,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ');fmt=lambda d:d.strftime('%Y%m%dT%H%M%SZ')
    lines=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//SUIFENG//Tentative Travel Journal//ZH','CALSCALE:GREGORIAN','METHOD:PUBLISH','X-WR-CALNAME:'+_escape(city+' · 旅行计划参考')]
    for e in events:
        uid=hashlib.sha256(f"{signature}:{e['di']}:{e['index']}".encode()).hexdigest()[:40]+'@suifeng.local'
        desc=e['detail']+' 这是规划参考，不代表已订票、已预约、实时路况或付款。'
        if result.get('draft') or result.get('example'):desc+=' 草稿或示例，未经正式验收。'
        lines.extend(['BEGIN:VEVENT','UID:'+uid,'DTSTAMP:'+stamp,'DTSTART:'+fmt(e['start']),'DTEND:'+fmt(e['end']),'STATUS:TENTATIVE','TRANSP:TRANSPARENT','SUMMARY:'+_escape(zh_labels.item_type(e['kind'])+'：'+e['name']+'（计划）'),'LOCATION:'+_escape(e['address'] or e['name']),'DESCRIPTION:'+_escape(desc),'END:VEVENT'])
    lines.append('END:VCALENDAR');return ('\r\n'.join(_fold(line) for line in lines)+'\r\n').encode('utf8')
