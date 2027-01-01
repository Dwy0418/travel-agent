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


def html(result,*,day_links=True):
    """Static semantic HTML/SVG for the offline booklet and Streamlit.

    No JavaScript, map tiles, telemetry or remote images. Marker links are
    explicit source-derived destinations and only open if the traveler clicks.
    """
    from html import escape
    atlas=build(result)
    if not atlas:return ""
    ed=journal.edition_id(result)
    def e(v):return escape(str(v or ""),quote=True)
    def q(v):return f"{float(v):g}"
    nodes={x['id']:x for x in atlas['nodes']}
    markup=""
    if len(nodes)>=2:
        lines=[]
        for i in range(1,5):
            a=i*WIDTH/5;b=i*HEIGHT/5
            lines.extend([f'<line x1="{q(a)}" y1="0" x2="{q(a)}" y2="{HEIGHT}"/>',
                          f'<line x1="0" y1="{q(b)}" x2="{WIDTH}" y2="{q(b)}"/>'])
        grid='<g class="j-atlas-grid">'+''.join(lines)+'</g>'
        lines=[]
        for i,j in atlas['edges']:
            a,b=nodes[i],nodes[j];lines.append(f'<line class="j-atlas-edge" x1="{q(a["x"])}" y1="{q(a["y"])}" x2="{q(b["x"])}" y2="{q(b["y"])}"/>')
        routes=''.join(lines)
        leads=[];marks=[];labels=[]
        for n in nodes.values():
            ax,ay=n['draw_x'],n['draw_y'];tx,ty=n['x'],n['y'];lab=n.get('label')
            if (ax,ay)!=(tx,ty):
                leads.append(f'<line class="j-atlas-lead" x1="{q(tx)}" y1="{q(ty)}" x2="{q(ax)}" y2="{q(ay)}"/><circle class="j-atlas-dot" cx="{q(tx)}" cy="{q(ty)}" r="2.5"/>')
            if lab:
                leads.append(f'<line class="j-atlas-lead" x1="{q(ax)}" y1="{q(ay)}" x2="{q(lab["lead_x"])}" y2="{q(lab["lead_y"])}"/>')
                labels.append(f'<g><rect class="j-atlas-label-back" x="{q(lab["x"])}" y="{q(lab["y"])}" width="{q(lab["w"])}" height="{q(lab["h"])}" rx="4"/><text class="j-atlas-label" x="{q(lab["x"]+5)}" y="{q(lab["y"]+24)}">{e(lab["text"])}</text></g>')
            if n['kind']=='terminal':
                coords=' '.join(f'{q(a)},{q(b)}' for a,b in ((ax,ay-13),(ax+13,ay),(ax,ay+13),(ax-13,ay)))
                marks.append(f'<polygon class="j-atlas-terminal" points="{coords}"/>')
            else:
                marks.append(f'<circle class="j-atlas-stay" cx="{q(ax)}" cy="{q(ay)}" r="11"/>')
                if len(n['days'])>1:marks.append(f'<circle class="j-atlas-stay-inner" cx="{q(ax)}" cy="{q(ay)}" r="5"/>')
        svg=(f'<svg xmlns="http://www.w3.org/2000/svg" class="j-atlas-svg" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="已验住宿与航站区方位示意，不是真实公路">'+grid+routes+''.join(leads+marks+labels)+'<text class="j-atlas-label" x="18" y="34">N ↑</text></svg>')
        markup=(f'<div class="j-atlas-figure"><input class="j-atlas-zoom" id="atlas-zoom-{e(ed)}" type="checkbox" aria-controls="atlas-map-{e(ed)}"><label for="atlas-zoom-{e(ed)}" class="j-atlas-toggle">放大图示（可横向滑动）</label>'
                f'<div class="j-atlas-scroll" id="atlas-map-{e(ed)}" tabindex="0" role="region" aria-label="路线图，可横向滚动">{svg}</div>'
                '<div class="j-atlas-legend"><span>○ 计划住宿</span><span>◎ 同店多日</span><span>◇ 返程航站区</span><span>┄ 连续日序（非道路）</span></div></div>')
    else:markup='<p class="j-atlas-note">原件精确锚点不足，保留下列已记录日程，不猜测地图位置。</p>'
    km=atlas['drive_km'] if atlas['drive_km'] is not None else atlas['known_drive_km'];km_text=f'{km:g} km' if km is not None else '无独立记录'
    minutes=atlas['drive_minutes']
    drive=f'{minutes//60}小时{minutes%60}分' if minutes is not None else (f'{atlas["mixed_segments"]} 段混合接驳未拆驾驶分钟' if atlas['mixed_segments'] else '无完整独立驾驶时长记录')
    cards=[]
    for r in atlas['days']:
        x=r['anchor']
        handoff=(f'<p><strong>{e(x["name"])}</strong></p><small>{e(x["note"])}</small><a class="j-atlas-map-link" href="{e(x["map_url"])}" rel="noreferrer noopener" target="_blank">{e(x["map_label"])} ↗</a>'
                 if x and x['map_url'].startswith('https://') else '<small>无保存精确锚点，请查看当天详情。</small>')
        jump=f'<a href="#travel-day-{int(r["day"])}" class="j-atlas-jump">查看当天 →</a>' if day_links else ''
        cards.append(f'<article class="j-atlas-day"><div class="j-atlas-day-head"><small>DAY {int(r["day"]):02d} · {e(r["date"])}</small>{jump}</div><h3>{e(r["title"])}</h3><p class="j-atlas-drive">{e(r["drive_label"])}</p>{handoff}</article>')
    missing=('<p class="j-atlas-note">缺少精确锚点：第 '+e('、'.join(str(n) for n in atlas['missing_days']))+' 天；不跨缺口画线。</p>') if atlas['missing_days'] else ''
    return ('<div class="journal"><section class="journal-atlas" id="route-atlas"><div class="journal-kicker">01 / THE ROUTE ATLAS</div><h2>沿途一览 · 自驾参考</h2>'
            '<div class="j-atlas-metrics"><div><small>已记录驾车里程</small><strong>'+e(km_text)+'</strong></div><div><small>独立驾驶时间</small><strong>'+e(drive)+'</strong></div></div>'
            +markup+'<p class="j-atlas-note">'+e(atlas['note'])+'</p>'+missing+'<div class="j-atlas-days">'+''.join(cards)+'</div></section></div>')
