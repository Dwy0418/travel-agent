"""On-demand date- and location-specific forecast separate from original plan.

Open-Meteo Forecast API: https://open-meteo.com/en/docs (up to 16 days,
IANA timezone and daily maximum precipitation probability / WMO weather code).
Official China weather warnings hand-off: https://m.nmc.cn/ . We do not
retrieve or infer active warnings or road closure, and never update reservations.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta,timezone
import math
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from . import calendar_export,journal,navigation,osm_map,tools,validator

SOURCE='Open-Meteo 日预报'
SOURCE_URL='https://open-meteo.com/en/docs'
CHINA_WARNINGS='https://m.nmc.cn/'
MAX_POINTS=3
GROUP_METERS=8000
FORECAST_DAYS=16

WEATHER_CODES={0:'晴',1:'大部晴',2:'局部多云',3:'阴',45:'雾',48:'雾凇',51:'小毛毛雨',53:'毛毛雨',55:'较强毛毛雨',56:'冻毛毛雨',57:'较强冻毛毛雨',61:'小雨',63:'中雨',65:'较强降雨',66:'冻雨',67:'较强冻雨',71:'小雪',73:'中雪',75:'较强降雪',77:'雪粒',80:'小阵雨',81:'阵雨',82:'较强阵雨',85:'小阵雪',86:'较强阵雪',95:'雷暴',96:'雷暴伴冰雹',99:'较强雷暴伴冰雹'}
CONDITION_REVIEW={45,48,56,57,65,66,67,71,73,75,77,82,85,86,95,96,99}

class WeatherIssue(ValueError):pass


def _number(v,lower,upper):
    try:
        n=float(v)
        return n if math.isfinite(n) and lower<=n<=upper else None
    except (TypeError,ValueError):return None


def _local_zone(c,item,point):
    region=item.get('query_city') or c.get('city') or ''
    zone=calendar_export.city_zone(region);base=calendar_export.city_zone(c.get('city'))
    if not zone and point.get('coordinate_system')=='GCJ-02' and base=='Asia/Shanghai':zone=base
    if zone and point.get('coordinate_system')=='GCJ-02' and zone not in ('Asia/Shanghai','Asia/Hong_Kong','Asia/Macau','Asia/Taipei'):return region,None
    return str(region),zone


def _point_groups(result,day):
    c=result.get('constraints') or {};items=day.get('items') or []
    # Priority: actual visited attractions and the night's hotel. If a day has
    # neither, use the actual meal/other public place, not the city centroid.
    preferred=[x for x in items if x.get('type') in ('attraction','hotel','accommodation')]
    candidates=preferred or [x for x in items if x.get('type') in ('food','restaurant','meal','shopping')]
    groups=[];unqueried=[]
    for item in candidates:
        name=str(item.get('name') or '')
        if not name:continue
        point=navigation.exact_point(item,c,formal=True)
        if not point:
            unqueried.append({'name':name,'reason':'没有可用的已验地点坐标'});continue
        region,zone=_local_zone(c,item,point)
        if not zone:
            unqueried.append({'name':name,'reason':'地点当地时区无可靠依据'});continue
        lng,lat=point['lng'],point['lat']
        if point['coordinate_system']=='GCJ-02':lng,lat=osm_map.gcj_to_wgs(lng,lat)
        elif point['coordinate_system']!='WGS-84':
            unqueried.append({'name':name,'reason':'坐标系未确认'});continue
        same=next((g for g in groups if zone==g['timezone'] and region==g['region'] and tools.haversine_m(lng,lat,g['lng'],g['lat'])<=GROUP_METERS),None)
        if same:
            if name not in same['covered']:same['covered'].append(name)
            continue
        if len(groups)>=MAX_POINTS:
            unqueried.append({'name':name,'reason':f'单次最多查询{MAX_POINTS}个代表点，未用其他地区天气替代'});continue
        groups.append({'name':name,'region':region,'timezone':zone,'lng':lng,'lat':lat,'covered':[name],'source_coordinate_system':point['coordinate_system']})
    return groups,unqueried


def _forecast(group,chosen,stamp,fetch):
    g={**group};zone=g['timezone']
    try:local=stamp.astimezone(ZoneInfo(zone))
    except ZoneInfoNotFoundError:return {**g,'status':'unavailable','message':'本机缺少该地时区资料，未请求'}
    today=local.date();last=today+timedelta(days=FORECAST_DAYS-1);g.update(local_today=today.isoformat(),horizon_end=last.isoformat(),date=chosen.isoformat(),check_time=local.isoformat(timespec='seconds'))
    if zone=='Asia/Shanghai':g['official_warning_url']=CHINA_WARNINGS
    if chosen<today:return {**g,'status':'past','message':'这是已过去的当地日期，不用今日预报冒充历史实况。'}
    if chosen>last:return {**g,'status':'out_of_range','message':f'所选日期超出未来{FORECAST_DAYS}天日预报范围；临近出发再刷新，不发起天气查询。'}
    g['query_time']=local.isoformat(timespec='seconds')
    try:raw=fetch(g['lng'],g['lat'],(chosen-today).days+1,timezone_name=zone)
    except Exception:return {**g,'status':'unavailable','message':'天气服务暂不可用；没有查询成功不等于晴天。'}
    if not isinstance(raw,dict) or not raw.get('success'):return {**g,'status':'unavailable','message':'天气服务未返回可用预报，原行程保留。'}
    # Native tools expose whether provider timezone was actually returned;
    # injected source test providers must likewise specify a timezone.
    if raw.get('timezone_reported') is False or raw.get('timezone')!=zone:return {**g,'status':'unavailable','message':'预报来源时区缺失或与行程当地时区不一致，不混用日期。'}
    rows=[x for x in raw.get('days') or [] if isinstance(x,dict)]
    def d(s):
        try:return date.fromisoformat(str(s))
        except ValueError:return None
    actual_days=sorted(value for value in (d(row.get('date')) for row in rows) if value)
    if actual_days:g.update(returned_start=actual_days[0].isoformat(),returned_end=actual_days[-1].isoformat())
    chosen_rows=[row for row in rows if d(row.get('date'))==chosen]
    if len(chosen_rows)!=1:return {**g,'status':'unavailable','message':'来源未提供该确切当地日期的唯一预报。'}
    row=chosen_rows[0];low=_number(row.get('min_temp'),-100,70);high=_number(row.get('max_temp'),-100,70)
    if low is not None and high is not None and low>high:low=high=None
    prob=_number(row.get('rain_prob'),0,100);code=_number(row.get('weathercode'),0,99)
    code=int(code) if code is not None and code.is_integer() and int(code) in WEATHER_CODES else None
    if all(v is None for v in (low,high,prob,code)):return {**g,'status':'unavailable','message':'来源有日期但没有可用的气温、降水概率或天气现象。'}
    message='模型日预报仅代表区域、全天，不确定具体游览时刻或山区微气候；出发前核对当地官方天气及交通/景区公告。'
    if code in CONDITION_REVIEW:message='模型预报包含'+WEATHER_CODES[code]+'现象，先查当地官方气象预警及交通/景区公告再决定；此预报不是官方预警，不代表道路关闭。'
    suggestions=[]
    if low is not None and low<0:suggestions.append('日最低气温预报低于零度，准备保暖衣物；是否结冰以实际路况和官方公告为准。')
    if high is not None and high>=35:suggestions.append('日最高气温预报较高，可准备饮水和遮阳用品。')
    if prob is not None and prob>=30:suggestions.append('日最大降水概率较高，可备雨具或防水衣物；不能确定游览时段降水。')
    return {**g,'status':'forecast','min_temp':low,'max_temp':high,'precip_probability_max':prob,'weather_code':code,'phenomenon':WEATHER_CODES.get(code),'message':message,'suggestions':suggestions}


def refresh(result,day_no,*,fetch=None,now=None):
    if not result.get('release_checked') or journal.release_problems(result):raise WeatherIssue('请打开本机正式原件，才可按已验地理点刷新天气。')
    days=(result.get('itinerary') or {}).get('days') or [];c=result.get('constraints') or {}
    if type(day_no) is not int or not 1<=day_no<=len(days):raise WeatherIssue('请选择正式行程中的一天。')
    day=days[day_no-1];chosen=validator.day_date(day,c,day_no-1)
    if chosen is None:raise WeatherIssue('没有明确出行日期，不用今日天气冒充计划天气。')
    stamp=now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:raise WeatherIssue('刷新时刻必须包含时区。')
    groups,unqueried=_point_groups(result,day);fetch=fetch or tools.get_weather
    with ThreadPoolExecutor(max_workers=MAX_POINTS) as pool:points=list(pool.map(lambda g:_forecast(g,chosen,stamp,fetch),groups))
    return {'edition':journal.edition_id(result),'day':day_no,'date':chosen.isoformat(),'source':SOURCE,'source_url':SOURCE_URL,'queried_at_utc':stamp.astimezone(timezone.utc).isoformat(timespec='seconds'),'points':points,'unqueried':unqueried,
            'note':f'仅在点击刷新时查询，最多{MAX_POINTS}个景点或住宿代表点；同地区8公里内的地点显示为同一片区参考。实际路线、费用、预约和原旅行手册不变。'}
