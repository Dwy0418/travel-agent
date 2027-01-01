"""Source-backed overnight/terminal atlas, not a road geometry or navigation map."""
from __future__ import annotations
import math
from . import comparison,journal,navigation,osm_map,config

WIDTH,HEIGHT=1000,600


def _anchor(result,di):
    c=result.get('constraints') or {};items=result['itinerary']['days'][di].get('items') or []
    # A formal airport return ends at the documented terminal, never at a guessed
    # rental office. Old roadtrip_anchor records may also be explicit.
    terminal=next(((i,x) for action in ('return','checkin','drive_to_airport') for i,x in enumerate(items) if x.get('gateway_action')==action),None)
    hotels=[(i,x) for i,x in enumerate(items) if x.get('type') in ('hotel','accommodation')]
    unique={(x.get('name'),x.get('address')) for _,x in hotels}
    legacy=next(((i,x) for i,x in reversed(list(enumerate(items))) if x.get('roadtrip_anchor')),None)
    if terminal:chosen=terminal;kind='terminal'
    elif len(unique)==1:chosen=hotels[-1];kind='stay'
    elif hotels:return None # ambiguous overnight property
    elif legacy:chosen=legacy;kind='transfer'
    else:return None
    index,item=chosen;nav=navigation.links_for(result,di,index);point=nav.get('point')
    link=next((x for x in nav.get('links',[]) if x.get('kind')=='marker'),None)
    if not point and kind=='transfer':
        point=navigation.exact_point(item,c,formal=True)
        href=navigation.marker(point,overseas=config.is_overseas(str(item.get('query_city') or c.get('city') or '')))
        if href:link={'kind':'marker','label':'地图精确定位','url':href}
    if not point or not link or not link.get('url'):return None
    lng,lat=point['lng'],point['lat']
    if point['coordinate_system']=='GCJ-02':lng,lat=osm_map.gcj_to_wgs(lng,lat)
    elif point['coordinate_system']!='WGS-84':return None
    if not math.isfinite(lng) or not math.isfinite(lat):return None
    if kind=='terminal':
        region='北航站楼' if '北航站楼' in point['name'] else '返程航站区'
        note='航站区的地图位置，不代表实际租车交接柜台；按订单核对交接点。'
    else:
        region=(str(item.get('query_city') or '').removesuffix('市').removesuffix('县') or point['name'][:8])[:10]
        note='计划住宿点位，不代表已入住或完成预订。' if kind=='stay' else '原计划实际地图锚点。'
    return {'index':index,'kind':kind,'name':point['name'],'address':point.get('address',''),'region':region,'lng':lng,'lat':lat,
            'coordinate_system':'WGS-84','source_coordinate_system':point['coordinate_system'],'map_url':link['url'],'map_label':link['label'],'note':note}


def _overlap(a,b):
    return a[0]<b[0]+b[2]+7 and b[0]<a[0]+a[2]+7 and a[1]<b[1]+b[3]+7 and b[1]<a[1]+a[3]+7


def _codes(numbers):
    runs=[]
    for n in numbers:
        if runs and n==runs[-1][-1]+1:runs[-1].append(n)
        else:runs.append([n])
    return "/".join((f"{r[0]:02d}-{r[-1]:02d}" if len(r)>=3 else "/".join(f"{x:02d}" for x in r)) for r in runs)


def _layout(nodes):
    if not nodes:return
    lons=[p['lng'] for p in nodes];span=max(lons)-min(lons)
    if span>180:lons=[lon+360 if lon<0 else lon for lon in lons] # antimeridian schematic
    lats=[p['lat'] for p in nodes];lo,hi=min(lons),max(lons);low,high=min(lats),max(lats)
    midlat=(low+high)/2;cos=max(.15,math.cos(math.radians(midlat)))
    dx=max(.04,(hi-lo)*cos);dy=max(.04,high-low);scale=min((WIDTH-300)/dx,(HEIGHT-155)/dy)
    for node,lon in zip(nodes,lons):
        node['x']=round(WIDTH/2+(lon-(lo+hi)/2)*cos*scale,2);node['y']=round(HEIGHT/2-(node['lat']-midlat)*scale,2)
    # Keep geographic vertices intact; displace only overlapping map symbols
    # and point short leader strokes back to the actual normalized coordinate.
    clusters=[]
    for node in nodes:
        near=next((g for g in clusters if any(math.hypot(node['x']-m['x'],node['y']-m['y'])<27 for m in g)),None)
        if near is None:clusters.append([node])
        else:near.append(node)
    for group in clusters:
        if len(group)==1:group[0].update(draw_x=group[0]['x'],draw_y=group[0]['y']);continue
        cx=sum(n['x'] for n in group)/len(group);cy=sum(n['y'] for n in group)/len(group)
        radius=17 if len(group)==2 else max(24,15*len(group)/math.pi)
        for i,node in enumerate(group):
            angle=math.pi+2*math.pi*i/len(group)
            node.update(draw_x=round(cx+radius*math.cos(angle),2),draw_y=round(cy+radius*math.sin(angle),2))
    boxes=[];markers=[(n['draw_x']-13,n['draw_y']-13,26,26) for n in nodes]
    for node in nodes:
        x,y=node['draw_x'],node['draw_y'];codes=_codes(node['days']);region=node['region'];full=(region[:6]+'…' if len(region)>6 else region)+' '+codes
        label=full;w=min(300,max(75,sum(23 if ord(ch)>127 else 12 for ch in label)+12));h=33
        choices=[]
        for shift in (0,42,84,126):
            choices.extend([(x+25,y-40-shift),(x+25,y+12+shift),(x-w-25,y-40-shift),(x-w-25,y+12+shift),
                            (x-w/2,y-53-shift),(x-w/2,y+31+shift)])
        # If nearby exact nodes require it, leaders may extend into free margins.
        choices.extend((xx,yy) for xx in (14,WIDTH-w-14) for yy in range(12,HEIGHT-40,48))
        valid=[(a,b,w,h) for a,b in choices if a>=9 and b>=9 and a+w<=WIDTH-9 and b+h<=HEIGHT-9
               and not any(_overlap((a,b,w,h),z) for z in boxes+markers)]
        if not valid:
            # Numeric day codes are always meaningful in the index, even when an
            # exceptionally crowded map cannot fit the short geographic name.
            label=codes;w=max(45,len(codes)*12+12)
            valid=[(a,b,w,h) for a in range(12,WIDTH-int(w)-9,45) for b in range(12,HEIGHT-40,40)
                   if not any(_overlap((a,b,w,h),z) for z in boxes+markers)]
        if valid:
            box=min(valid,key=lambda b:math.hypot(b[0]+b[2]/2-x,b[1]+b[3]/2-y));boxes.append(box)
            a,b,w,h=box;lead_x=max(a,min(x,a+w));lead_y=max(b,min(y,b+h))
            node['label']={'text':label,'x':round(a,2),'y':round(b,2),'w':round(w,2),'h':h,'lead_x':round(lead_x,2),'lead_y':round(lead_y,2)}
        else:node['label']=None


def drive_label(row):
    parts=[]
    if row.get('drive_km') is not None:parts.append(f"{row['drive_km']:g} km")
    else:parts.append('无独立驾车里程记录')
    if row.get('drive_minutes') is not None:
        m=int(row['drive_minutes']);h,mins=divmod(m,60);parts.append((f'{h}小时' if h else '')+f'{mins}分')
    elif row.get('drive_partial'):parts.append('混合接驳未拆驾车分钟')
    else:parts.append('无独立驾驶时长')
    return ' · '.join(parts)


def build(result,profile=None):
    c=result.get('constraints') or {};days=(result.get('itinerary') or {}).get('days') or []
    if not result.get('release_checked') or not c.get('local_self_drive') or not 3<=len(days)<=10:return None
    profile=profile or comparison.profile(result)
    if not profile.get('formal'):return None
    nodes=[];rows=[];by_key={}
    for di,day in enumerate(days):
        daily=profile['daily'][di];row={'day':di+1,'date':day.get('date'),'title':daily['title'],'drive_km':daily['drive_km'],'drive_minutes':daily['drive_minutes'],'drive_partial':daily['drive_partial']}
        anchor=_anchor(result,di);row['anchor']=anchor
        if anchor:
            key=(anchor['kind'],anchor['name'],round(anchor['lng'],5),round(anchor['lat'],5))
            node=by_key.get(key)
            if not node:
                node={'id':len(nodes)+1,**{k:anchor[k] for k in ('kind','region','lng','lat')},'days':[]};nodes.append(node);by_key[key]=node
            node['days'].append(di+1);row['node']=node['id']
        else:row['node']=None
        row['drive_label']=drive_label(row);rows.append(row)
    _layout(nodes)
    edges=[(a['node'],b['node']) for a,b in zip(rows,rows[1:]) if a['node'] and b['node'] and a['node']!=b['node']]
    return {'width':WIDTH,'height':HEIGHT,'nodes':nodes,'edges':edges,'days':rows,'missing_days':[r['day'] for r in rows if not r['node']],
            'drive_km':profile['drive_km'],'known_drive_km':profile['known_drive_km'],'drive_minutes':profile['drive_minutes'],'known_drive_minutes':profile['known_drive_minutes'],'mixed_segments':profile['mixed_segments'],
            'note':'基于已验计划住宿/航站区锚点的方位示意。近邻符号避让，用细线指回原点；虚线仅表示连续日序，不是公路轨迹或实时导航。日驾车指标为已记录地图参考，景区混合接驳不猜测驾驶分钟。'}
