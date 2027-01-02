"""Navigation hand-off for exact saved map points, not live travel guarantees.

Amap official URI marker: https://lbs.amap.com/api/uri-api/guide/mobile-web/point
Amap route: https://lbs.amap.com/api/uri-api/guide/travel/route
Google Maps URLs: https://developers.google.com/maps/documentation/urls/get-started
No network calls, no device location permission and no inferred rental counter.
"""
from __future__ import annotations

import math
from urllib.parse import urlencode

from . import config, journal, osm_map

VENUES={'attraction','hotel','accommodation','food','meal','restaurant','shopping'}
VERIFIED_PROVIDERS={'amap','geoapify','osm','tencent','transitous'}
MODES={'driving':('car','driving','驾车'),'taxi':('car','driving','驾车'),
       'walking':('walk','walking','步行'),'transit':('bus','transit','公交'),
       'bicycle':('ride','bicycling','骑行')}


def _system(value):
    value=str(value or '').upper().replace('-','').replace('_','').replace(' ','')
    return 'GCJ-02' if value=='GCJ02' else 'WGS-84' if value in ('WGS84','GPS') else ''


def _number(value):
    try:
        n=float(value)
        return n if math.isfinite(n) and not isinstance(value,bool) else None
    except (ValueError,TypeError):return None


def exact_point(item,context=None,*,formal=False,amap_endpoint=False):
    """Item-level metadata wins. Legacy formal domestic venues may use the
    normalized coordinate system from the actual planner result, not a guess
    based only on the numerical range or city name.
    """
    context=context or {};lng,lat=_number(item.get('lng')),_number(item.get('lat'))
    if lng is None or lat is None or not -180<=lng<=180 or not -90<=lat<=90 or (lng==0 and lat==0):return None
    name=str(item.get('name') or '').strip()
    if not name:return None
    explicit=_system(item.get('coordinate_system'))
    if item.get('coordinate_system') and not explicit:return None
    system=explicit
    if not system and amap_endpoint:system='GCJ-02'
    if not system and formal and item.get('type') in VENUES and item.get('query_city'):
        declared=_system(context.get('coordinate_system'))
        if declared and config.is_overseas(item.get('query_city'))==config.is_overseas(context.get('city') or ''):
            system=declared
    if not system:return None
    return dict(name=name,lng=lng,lat=lat,coordinate_system=system,address=str(item.get('address') or ''))


def _label(point):
    return str(point['name']).replace(',', '，').replace('\n',' ').replace('\r',' ')[:80]


def _location(point,*,gcj=False):
    lng,lat=point['lng'],point['lat']
    if gcj and point['coordinate_system']=='WGS-84':lng,lat=osm_map.wgs_to_gcj(lng,lat)
    return f'{lng:.6f},{lat:.6f},{_label(point)}'


def marker(point,*,overseas=False):
    if not point:return None
    if overseas:
        if point['coordinate_system']!='WGS-84':return None
        return 'https://www.google.com/maps/search/?'+urlencode({'api':1,'query':f"{point['lat']:.6f},{point['lng']:.6f}"})
    return 'https://uri.amap.com/marker?'+urlencode({'position':f"{point['lng']:.6f},{point['lat']:.6f}",
            'name':_label(point),'coordinate':'gaode' if point['coordinate_system']=='GCJ-02' else 'wgs84',
            'src':'SUIFENG','callnative':0})


def directions(start,end,mode,*,overseas=False):
    if not end or mode not in MODES:return None
    if start and start['coordinate_system']==end['coordinate_system'] and abs(start['lng']-end['lng'])<1e-5 and abs(start['lat']-end['lat'])<1e-5:return None
    amap_mode,google_mode,_=MODES[mode]
    if overseas:
        if end['coordinate_system']!='WGS-84' or start and start['coordinate_system']!='WGS-84':return None
        fields={'api':1,'destination':f"{end['lat']:.6f},{end['lng']:.6f}",'travelmode':google_mode}
        if start:fields['origin']=f"{start['lat']:.6f},{start['lng']:.6f}"
        return 'https://www.google.com/maps/dir/?'+urlencode(fields)
    # The Amap route URI's documented coordinates are native map coordinates;
    # use the existing domestic conversion only for explicitly identified WGS84.
    return 'https://uri.amap.com/navigation?'+urlencode({'from':_location(start,gcj=True) if start else '',
       'to':_location(end,gcj=True),'mode':amap_mode,'policy':0,'src':'SUIFENG','callnative':0})


def _search(item,context):
    name=str(item.get('name') or '').strip();city=item.get('query_city') or context.get('city') or ''
    q=' '.join(str(s) for s in (city,name,item.get('address')) if s)
    if not name:return None
    if config.is_overseas(str(city)):
        return 'https://www.google.com/maps/search/?'+urlencode({'api':1,'query':q})
    return 'https://www.amap.com/search?'+urlencode({'query':q})


def _route_is_verified(route):
    return bool(route and route.get('provider') in VERIFIED_PROVIDERS and not route.get('estimated') and
                (_number(route.get('distance_m')) or 0)>0 and (_number(route.get('minutes')) or 0)>0)


def _previous(items,index,days,day_index,route,context,formal):
    name=route.get('from')
    if not name:return None
    if route.get('from_previous_night') and (route.get('cross_city_access') or route.get('overnight_access')):
        pool=[it for it in (days[day_index-1].get('items') or []) if it.get('type') in ('hotel','accommodation')] if day_index>0 else []
    else:pool=items[:index]
    exact=[exact_point(row,context,formal=formal) for row in pool if row.get('name')==name and row.get('type') in VENUES]
    exact=[p for p in exact if p]
    unique={(p['lng'],p['lat'],p['coordinate_system']) for p in exact}
    return exact[-1] if len(unique)==1 else None


def one_point(item,context=None,*,formal=False):
    context=context or {}
    if item.get('type') not in VENUES or item.get('long_haul') or journal.accounting(item):return None
    p=exact_point(item,context,formal=formal)
    city=item.get('query_city') or context.get('city') or ''
    overseas=config.is_overseas(str(city)) or bool(p and p['coordinate_system']=='WGS-84' and not city)
    target=marker(p,overseas=overseas)
    if target:return {'label':'Google 地图精确定位' if overseas else '高德精确定位','url':target,'kind':'marker'}
    url=_search(item,context)
    return {'label':'按名称／地址搜索（点位未确认）','url':url,'kind':'search'} if url else None


def links_for(result,day_index,index):
    context=result.get('constraints') or {};itinerary=result.get('itinerary') or {};days=itinerary.get('days') or []
    if not 0<=day_index<len(days):return {}
    items=days[day_index].get('items') or []
    if not 0<=index<len(items):return {}
    item=items[index];formal=bool(result.get('release_checked') and not result.get('example') and not result.get('draft'))
    if result.get('example') or result.get('draft'):
        url=_search(item,context) if item.get('type') in VENUES else None
        return {'links':[{'label':'按名称／地址搜索（示例或草稿）','url':url,'kind':'search'}]} if url else {}
    action=item.get('gateway_action');airport=itinerary.get('airport_gateway') or {};point=None;start=None;route={};mode='';note='';terminal=False
    if formal and action in ('arrival_luggage','pickup','return','checkin'):
        key='arrival' if action in ('arrival_luggage','pickup') else 'departure'
        terminal_source=airport.get(key) or {}
        point=exact_point(terminal_source,context,amap_endpoint=terminal_source.get('provider')=='amap' and airport.get('reference_terminal') is True)
        terminal=bool(point)
        if terminal:note='已核航站区定位参考；实际航站楼及乘车点以本人行程确认。' if airport.get('passenger_reference') else '已核航站区定位参考；具体租车门店及交接地点以实际订单为准。'
    elif formal and action in ('drive_to_stay','drive_to_airport'):
        r=item.get('gateway_route') or {}
        if _route_is_verified(r) and r.get('provider')=='amap':
            start=exact_point(r.get('origin') or {},context,amap_endpoint=True)
            point=exact_point(r.get('destination') or {},context,amap_endpoint=True)
            if start and point:
                route=r;mode=r.get('mode') or 'driving';terminal=action=='drive_to_airport'
                if not point.get('address'):
                    candidates=[x for d in days for x in d.get('items') or [] if x.get('name')==point['name'] and _number(x.get('lng'))==point['lng'] and _number(x.get('lat'))==point['lat'] and x.get('address')]
                    if candidates:point['address']=str(candidates[0]['address'])
                    elif terminal and airport.get('departure',{}).get('name')==point['name']:point['address']=str(airport['departure'].get('address') or '')
        note=('航站区轨道交通参考；请以出行当天官方班次、进出站和实际票价为准。' if mode=='transit' else '航站区与原计划地点的实测参考接驳，不代表已叫车；实际乘车点、路线及费用以本人选择。') if airport.get('passenger_reference') else '航站区与住宿的地图参考接驳，非具体租车交接柜台；订单确认后选择实际交接点。'
    elif item.get('type') in VENUES and not item.get('long_haul') and not journal.accounting(item):
        point=exact_point(item,context,formal=formal)
        r=item.get('route') or {}
        if formal and _route_is_verified(r):
            mode=r.get('mode') or ''
            if mode in MODES:route=r;start=_previous(items,index,days,day_index,r,context,formal)
        if not mode and formal and item.get('transport') in MODES:mode=item['transport']
    else:return {}
    city=item.get('query_city') or context.get('city') or ''
    overseas=config.is_overseas(str(city));primary=marker(point,overseas=overseas)
    if not primary:
        fallback=one_point(item,context,formal=formal)
        return {'links':[fallback],'note':'没有可靠坐标或坐标系，请在地图中核对地址。'} if fallback else {}
    links=[{'label':'航站区地图定位' if terminal else ('Google 地图精确定位' if overseas else '高德精确定位'), 'url':primary,'kind':'marker'}]
    if start and route and mode:
        href=directions(start,point,mode,overseas=overseas)
        if href:
            links.append({'label':'在地图中重算原计划接驳','url':href,'kind':'route'})
            meters=float(route['distance_m']);distance=f"{round(meters)} 米" if meters<1000 else f"{meters/1000:.1f} 公里"
            provider={'amap':'高德','tencent':'腾讯地图','geoapify':'Geoapify','osm':'OpenStreetMap','transitous':'公交时刻表'}.get(route['provider'],route['provider'])
            stamp=f"，查阅 {route['queried_at']}" if route.get('queried_at') else ''
            recorded=f"原规划从「{start['name']}」至「{point['name']}」约 {float(route['minutes']):g} 分钟 / {distance}（{provider} 地图参考{stamp}），不代表实时交通。"
            note=' '.join(v for v in (note,recorded) if v)
    # A provider chooses actual current location only after the traveler opens
    # its map and consents to location. We never transmit a guessed GPS point.
    if mode in MODES:
        href=directions(None,point,mode,overseas=overseas)
        if href:links.append({'label':f"从当前位置{MODES[mode][2]}（手机地图定位）",'url':href,'kind':'current'})
    return {'point':point,'links':links,'note':note or '打开地图查看保存的目的地点位，实际出发点及交通以现场为准。'}
