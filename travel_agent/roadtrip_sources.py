"""Destination-specific accommodation evidence, independent of actual room availability.
Planning caps are spending allowances, never presented as live hotel quotes.
"""
import re
from . import northwest_evidence

HOTELS=(
    dict(city="乌鲁木齐市",name="全季酒店(乌鲁木齐天山国际机场阳光恒昌店)",query="全季酒店 阳光恒昌",tokens=("北京北路","3999"),address="乌鲁木齐市新市区北京北路3999号阳光恒昌H座1楼",year=2025,clean=4.9,cap=400,note="免费停车、接送机",url="https://mm.ctrip.com/html5/hotel/hoteldetail/130638813.html"),
    dict(city="布尔津县",name="布尔津问津别苑",query="问津别苑",tokens=("47","1-2"),address="布尔津迎宾路布尔津镇七彩小镇47幢1-2单元",year=2025,clean=5.0,cap=400,note="住客评价房间洁净、适合自驾",url="https://m.ctrip.com/html5/hotel/hoteldetail/131706862.html"),
    dict(city="布尔津县",name="崇野集·屿桐|观景民宿(喀纳斯景区店)",query="崇野集",aliases=("崇野集·屿桐|观景民宿(喀纳斯老村店)",),tokens=("哈纳斯","82"),address="布尔津禾木喀纳斯蒙古族乡哈纳斯村哈纳斯路82号",year=2025,clean=4.9,cap=900,note="景区内，私家车停贾登峪，携行李换乘区间车；干净整洁评价",url="https://m.ctrip.com/html5/hotel/hoteldetail/131830077.html"),
    dict(city="布尔津县",name="喀纳斯喀福酒店",query="喀福酒店",tokens=("贾登峪","45"),address="布尔津贾登峪综合旅游接待基地三区别墅及酒店45号楼",year=2026,clean=None,cap=550,note="景区外备选；住客评价干净、设施新，综合评分4.5/5",url="https://mm.ctrip.com/html5/hotel/hoteldetail/134672440.html"),
    dict(city="布尔津县",name="鹏游山居·山野秘境·民宿(禾木店)",query="鹏游山居",tokens=("阿西麦里","64"),address="布尔津禾木喀纳斯蒙古族乡阿西麦里路64号",year=2025,clean=4.9,cap=900,note="景区内；携行李乘区间车，住客评价干净安静",url="https://m.ctrip.com/html5/hotel/hoteldetail/131569612.html"),
    dict(city="布尔津县",name="禾木吉克普林滑雪度假区亚朵见野酒店",query="亚朵见野酒店",tokens=("吉克普林","西区"),address="布尔津吉克普林国际滑雪度假区西区大厅东南200米",year=2026,clean=4.7,cap=850,note="免费班车、充电桩、洗衣房；确认夏季接驳",url="https://m.ctrip.com/html5/hotel/hoteldetail/133409834.html"),
    dict(city="克拉玛依市",name="兰欧·尚品酒店(克拉玛依乌尔禾世界魔鬼城店)",query="兰欧尚品酒店",tokens=("金边南路","明都"),address="克拉玛依市乌尔禾区金边南路和迎宾路交叉口明都大厦1幢",year=2025,clean=4.8,cap=400,note="免费停车、健身室、床品洁净评价",url="https://m.ctrip.com/html5/hotel/hoteldetail/130272437.html"),
    dict(city="博乐市",name="赛湖天泉酒店(赛里木湖景区店)",query="赛湖天泉酒店",tokens=("天泉","收费站"),address="博乐市G219赛里木湖天泉收费站综合楼",year=2025,clean=4.8,cap=650,note="免费停车、设施新，距入口十余分钟",url="https://m.ctrip.com/html5/hotel/hoteldetail/132011144.html"),
    dict(city="奎屯市",name="奎屯美居酒店(友好时尚购物中心店)",query="美居酒店",aliases=("美居酒店(友好时尚购物中心奎屯站店)",),tokens=("团结东街","12"),address="奎屯市团结东街12号",year=2025,clean=4.8,cap=400,note="免费停车、充电桩、健身室",url="https://m.ctrip.com/html5/hotel/hoteldetail/131831632.html"),
)

HOTELS=(*HOTELS,*northwest_evidence.HOTELS)

def norm(s):
    return re.sub(r"[^\w\u4e00-\u9fff]","",str(s or "")).lower()

def match(p):
    name=norm(p.get("name")); address=str(p.get("address") or "")
    if not name or "暂停营业" in str(p.get("name")) or "永久关闭" in str(p.get("name")):return None
    for h in HOTELS:
        n=norm(h["name"])
        # Strong exact branch name plus address evidence; tolerate OTA suffixes in the map name.
        names=[n,*[norm(a) for a in h.get("aliases",())]]
        # Do not mistake a paired charging station, car park, or restaurant
        # for the verified accommodation merely because its name contains the hotel.
        name_equal=name in names
        if not name_equal and any(t in name for t in ("充电站","停车场","会议厅","餐厅","公交站","停车点")):continue
        ptype=str(p.get("type") or "").lower()
        if ptype and not any(t in ptype for t in ("住宿","酒店","宾馆","民宿","旅馆","hotel","hostel","accommodation","guesthouse")):continue
        region=str(p.get("query_city") or "").strip()
        if region and re.sub(r"[市县]$","",region)!=re.sub(r"[市县]$","",h["city"]):continue
        primary=all(t in address for t in h["tokens"])
        # A verified alternate street spelling/number needs both the exact venue
        # name and public business telephone; it is not a relaxed fuzzy match.
        phones={re.sub(r"\D","",tel) for tel in re.split(r"[;；,，/]",str(p.get("tel") or ""))}
        alternate=bool(name_equal and h.get("identity_phone") in phones and any(all(t in address for t in group) for group in h.get("alternate_tokens",())))
        if (name_equal or (len(name)>=5 and (name in n or n in name))) and (primary or alternate):
            return h
    return None

def label(h):
    return f"{h['year']}年开业；"+(f"携程卫生{h['clean']:.1f}/5；" if h.get("clean") else "")+h["note"]+f"（{h.get('source_checked_at') or '2026'}公开住客评价，非现场承诺）"

def requested(cities):
    regions={str(x).removesuffix("市").removesuffix("县") for x in cities}
    return [h for h in HOTELS if h["city"].removesuffix("市").removesuffix("县") in regions]

def enrich(p,h):
    from . import hotel_quality
    evidence=hotel_quality.evidence_for(p,h)
    if evidence is None:return p
    p.update(hotel_quality_note=label(h),hotel_quality_url=h["url"],hotel_quality_evidence=evidence,reference_hotel_cap=h["cap"],website=p.get("website") or h["url"])
    return p

# Summer park private-car restriction: 2026 operating guide, not a future reservation.
SCENIC_RULE_URL="https://www.btzx.com.cn/web/2025/11/21/ARTI1763721671391382.html"
SCENIC_SUMMER_URL="https://k.sina.cn/article_7857141524_1d452771401903e372.html?from=travel"
GATES={"kanas":("贾登峪游客服务中心","贾登峪"),"hemu":("禾木游客服务中心","禾木风景区游客服务中心")}

def scenic_zone(p):
    """Identify core scenic-area points, not the similarly named county road or gate."""
    if not p or not str(p.get("query_city") or "").startswith("布尔津"):return None
    try:lng,lat=float(p["lng"]),float(p["lat"])
    except (KeyError,ValueError,TypeError):return None
    if 86.95<=lng<=87.18 and 48.59<=lat<=48.87:return "kanas"
    if 87.35<=lng<=87.49 and 48.50<=lat<=48.63:return "hemu"
    return None

def get_gate(zone,lookup):
    name,exact=GATES[zone];r=lookup("布尔津县",name,6)
    for p in r.get("pois") or []:
        n=str(p.get("name") or "")
        if (n==name or n==exact) and not any(x in n for x in ("公交站","售票处","停车场")):
            return p
    return None

def scenic_route(prev,cur,lookup,route):
    """Measure road legs to the public entrance; account for mandatory shuttles separately.
    route takes two verified POI dictionaries and a mode, and returns map duration.
    Shuttle time is a conservative planning allowance informed by the road length,
    never a claimed published exact departure or a route for private cars inside the park.
    """
    from . import tools
    a,b=scenic_zone(prev),scenic_zone(cur)
    if not a and not b:return None
    parts=[];drive_m=drive_s=0;shuttle_s=0;summary=[]
    def direct(x,y,mode):
        if tools.haversine_m(x["lng"],x["lat"],y["lng"],y["lat"])<60:
            return dict(success=True,distance_m=0,duration_sec=0,map_provider="mapped_same_site")
        v=route(x,y,mode)
        if not v.get("success") or not v.get("map_provider") or v.get("estimated"):
            return None
        return v
    def add(x,y,inside):
        nonlocal drive_m,drive_s,shuttle_s
        if inside and tools.haversine_m(x["lng"],x["lat"],y["lng"],y["lat"])<800:
            r=direct(x,y,"walking")
            if r is None:return False
            t=r["duration_sec"];shuttle_s+=t;summary.append("景区步行")
        else:
            r=direct(x,y,"driving")
            if r is None:return False
            t=float(r["duration_sec"])
            if inside:
                # Mandatory local shuttle; road route supplies a physical baseline only.
                t+=20*60
                shuttle_s+=t;summary.append("景区区间车及候车")
            else:
                drive_m+=float(r["distance_m"]);drive_s+=t;summary.append("自驾至景区游客中心" if b else "出景区后自驾")
        parts.append((r,t))
        return True
    if a and a==b:
        ok=add(prev,cur,True)
    else:
        ag=get_gate(a,lookup) if a else prev;bg=get_gate(b,lookup) if b else cur
        if not ag or not bg:return {"success":False,"error":"缺少景区入口实际地图点"}
        ok=(not a or add(prev,ag,True)) and add(ag,bg,False) and (not b or add(bg,cur,True))
    if not ok:return {"success":False,"error":"景区换乘路段未核实"}
    return {"success":True,"mode":"driving" if drive_m else "transit","duration_sec":round(drive_s+shuttle_s),
            "distance_m":round(sum(float(r["distance_m"]) for r,_ in parts)),
            "driving_distance_m":round(drive_m),"driving_duration_sec":round(drive_s),
            "map_provider":next((r.get("map_provider") for r,_ in parts if r.get("map_provider")!="mapped_same_site"),"mapped_same_site"),
            "estimated":False,"summary":"；".join(dict.fromkeys(summary))+"（旺季私家车停游客中心；区间车时间含候车预留）",
            "cost_yuan":0,"scenic_shuttle":True,"source_url":SCENIC_SUMMER_URL}

# Exact public OTA property gallery images inspected for correct property, not generic scene art.
HOTEL_PHOTOS={'全季酒店(乌鲁木齐天山国际机场阳光恒昌店)': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc2412000mgzh65pE6EB.jpg', 'photo_url': 'https://mm.ctrip.com/html5/hotel/hoteldetail/130638813.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '布尔津问津别苑': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc4t12000rdg4pta9499.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/131706862.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '崇野集·屿桐|观景民宿(喀纳斯景区店)': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc3f12000u6qdqcl8434.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/131830077.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '禾木吉克普林滑雪度假区亚朵见野酒店': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc6m12000tc3oca09A90.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/133409834.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '兰欧·尚品酒店(克拉玛依乌尔禾世界魔鬼城店)': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc3x12000m5a67byA7BA.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/130272437.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '赛湖天泉酒店(赛里木湖景区店)': {'remote_image': 'https://dimg04.c-ctrip.com/images/0201n12000oiwu01wDE3B.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/132011144.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '奎屯美居酒店(友好时尚购物中心店)': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc5h12000o8e2cze214D.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/131831632.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}, '鹏游山居·山野秘境·民宿(禾木店)': {'remote_image': 'https://dimg04.c-ctrip.com/images/1mc5112000nxffjed600B_Z_1280_1280_R50_Q90_Mht8_3.jpg', 'photo_url': 'https://m.ctrip.com/html5/hotel/hoteldetail/131569612.html', 'credit': '携程对应门店公开相册（房型/季节参考）'}}

HOTEL_PHOTOS.update(northwest_evidence.HOTEL_PHOTOS)

def meal_venue(p):
    """Filter establishments that cannot plausibly satisfy a main meal."""
    from .dining import main_meal_venue
    return main_meal_venue(p)


def compile_route_days(engine,plan,c):
    """Compile a user-specified ordered road-trip spine from actual mapped venues.
    The model supplies free-text preferences and venue suggestions; the compiler enforces
    confirmed overnight regions, no invented stops, and source-qualified lodging/food.
    Measured route times are then checked and adjusted by the normal Agent validators.
    """
    from datetime import date,timedelta
    from . import publication_inventory,place_sources,tools,validator,destinations
    specs=c.get("roadtrip_days") or []
    if not c.get("local_self_drive") or len(specs)!=int(c.get("days") or 0):return False
    if any(i.get("locked") or i.get("reserved") for d in plan.get("days") or [] for i in d.get("items") or []):return False
    candidates={publication_inventory.key(p):p for _,p in engine._poi_candidates()}
    rates=engine.state.get("publication_hotel_rates") or {}
    photo=engine.state.get("publication_photos") or {}
    meals=engine.state.get("publication_food_rates") or {}
    model_names={i.get("name") for d in plan.get("days") or [] for i in d.get("items") or []}
    used=set();out=[]
    people=max(1,int(c.get("people") or 2));meal_allowance=40*people
    start=date.fromisoformat(c["start_date"])
    def source_hotel(ref,when):
        xs=[]
        for key,p in candidates.items():
            h=match(p)
            if h and ref in (h["name"],h.get("query")) and key in photo and when in rates.get(key,{}):
                xs.append(p)
        return xs[0] if xs else None
    def sight(ref):
        xs=[]
        for key,p in candidates.items():
            if key not in photo or not place_sources.price(p,c["city"],c["start_date"]):continue
            if not destinations.matches({"kind":"sight","name":ref},p):continue
            if any(x in p["name"] for x in ("游客服务中心","停车场","自驾线路","售票处")):continue
            xs.append(p)
        return min(xs,key=lambda p:("地名地址信息" in str(p.get("type") or ""),p["name"]!=ref,not bool(place_sources.match(p,c["city"])),len(p["name"]))) if xs else None
    def meal(anchor,maxkm=25,region=None):
        if not anchor:return None
        options=[]
        for key,p in candidates.items():
            if key not in meals or key not in photo or key in used:continue
            name=p.get("name","")
            if not meal_venue(p):continue
            if region and p.get("query_city")!=region:continue
            distance=tools.haversine_m(anchor["lng"],anchor["lat"],p["lng"],p["lat"])/1000
            if distance>maxkm:continue
            options.append((distance+meals[key]/60+(8 if any(x in name for x in ("肯德基","德克士","麦当劳","必胜客")) else 0)+(0 if name in model_names else .3),key,p))
        if not options:return None
        options=[x for x in options if meals[x[1]]<=250] or options
        _,key,p=min(options,key=lambda x:x[0]);used.add(key);return p
    def as_item(p,kind,a,b,note=""):
        return dict(type=kind,name=p["name"],lng=p["lng"],lat=p["lat"],address=p.get("address") or "",
                    query_city=p.get("query_city") or c["city"],open_time=p.get("open_time") or "",
                    venue_type=p.get("type") or "",start=a,end=b,transport="driving",cost=0,cost_basis="unknown",note=note,photos=([photo[publication_inventory.key(p)]] if publication_inventory.key(p) in photo else []))
    for i,spec in enumerate(specs):
        when=(start+timedelta(days=i)).isoformat()
        stay=source_hotel(spec["hotel"],when) if spec.get("hotel") else None
        attr=sight(spec["sight"]) if spec.get("sight") else None
        if (spec.get("hotel") and not stay) or (spec.get("sight") and not attr):
            if hasattr(engine,"_trace"):engine._trace(f"自驾编译缺少第{i+1}天有据地点：酒店 {spec.get('hotel')}={bool(stay)}，景点 {spec.get('sight')}={bool(attr)}","validation")
            return False
        items=[]
        for row in spec.get("events") or []:
            kind,a,b,anchor=row[:4];note=row[4] if len(row)>4 else ""
            if kind=="hotel" and stay:items.append(as_item(stay,"hotel",a,b,note))
            elif kind=="attraction" and attr:
                item=as_item(attr,"attraction",a,b,note)
                fact=place_sources.price(attr,c["city"],when)
                if fact and fact.get("hours"):item["open_time"]=fact["hours"]
                items.append(item)
            elif kind=="food":
                p=meal(attr if anchor=="sight" else stay,maxkm=float(spec.get("meal_radius_km") or 35))
                if p:items.append(as_item(p,"food",a,b,note))
                else:items.append(dict(type="rest",name="沿途简餐与补给",start=a,end=b,cost=meal_allowance,cost_basis="estimated",budget_item="food",transport="walking",note=f"不绑定虚构餐厅；在有正规停车条件的服务区或到达地选餐，{people}人预算预留"))
            elif kind=="meal_allowance":
                items.append(dict(type="rest",name="行车休息与简餐" if anchor=="road" else "轻食与休息",start=a,end=b,cost=meal_allowance,cost_basis="estimated",budget_item="food",transport="walking",note=note or f"{people}人预算预留；在正规服务区或当晚酒店周边选餐。"))
            elif kind=="airport":
                # Use actual airport coordinates rather than a made-up city-center point.
                p=(engine.state.get("adaptive_roadtrip") or {}).get("airport")
                if not p or p.get("name")!="乌鲁木齐天山国际机场":
                    r=tools.search_poi(c["city"],"乌鲁木齐天山国际机场",5)
                    p=next((p for p in r.get("pois") or [] if p.get("name")=="乌鲁木齐天山国际机场"),None)
                if not p:
                    if hasattr(engine,"_trace"):engine._trace("自驾编译未取得真实机场点，停止编译","validation")
                    return False
                item=as_item(p,"transport",a,b,note);item.update(roadtrip_anchor=True,cost=0,cost_basis="free")
                items.append(item)
        if not items:return False
        out.append(dict(day=i+1,date=when,items=items,roadtrip_transfer=bool(spec.get("transfer")),
                        _publication_region=(attr or stay or {}).get("query_city","").removesuffix("市"),
                        _publication_stay_region=(stay or {}).get("query_city","").removesuffix("市")))
    plan["days"]=out
    # Compiled actual visits/overnights are the source of truth, not the prior model prose.
    visits=[item["name"] for d in out for item in d["items"] if item.get("type")=="attraction"]
    actual_stays=list(dict.fromkeys(item.get("query_city") or c["city"] for d in out for item in d["items"] if item.get("type")=="hotel"))
    plan["summary"]=f"{len(out)}天自驾，重点游览"+"、".join(visits)+"；沿线住宿安排在"+"、".join(actual_stays)+"，长距离驾驶日预留停车休息。"
    plan["tips"]=[
        "自驾出发前核对实际道路开放、天气与景区车辆管控公告；不依赖未确认开通的季节性道路。",
        "取车时核查轮胎、灯光及保险；行驶约两小时在合法停车点休息，不夜间赶路。",
        "远期酒店预算上限、航班参考与餐饮估算均非订单；按手册办理时间和真实入口确认价格后预订。"
    ]
    plan["_publication_clustered"]=True
    plan["_roadtrip_compiled"]=True
    return True


def north_loop_spine():
    """Eight-day warm-season loop; timing and overnight preferences only.
    Exact venues, photos, pricing and routes are resolved by the Agent at run time.
    """
    return [{'events': [('food', '18:00', '18:50', 'hotel', '抵达后在酒店周边用晚餐'),
                 ('hotel', '19:20', '19:50', 'hotel', '机场取车后入住')],
      'hotel': '全季酒店 阳光恒昌',
      'transfer': True},
     {'events': [('food', '14:00', '14:45', 'hotel', 'S21自驾抵达布尔津午餐'),
                 ('attraction', '15:45', '17:15', 'sight', '沿额尔齐斯河雅丹栈道欣赏彩色河岸'),
                 ('food', '18:15', '19:00', 'hotel', '布尔津镇晚餐'),
                 ('hotel', '19:35', '20:00', 'hotel', '入住休整')],
      'hotel': '问津别苑',
      'sight': '五彩滩'},
     {'events': [('attraction', '11:45', '14:00', 'sight', '贾登峪停车，区间车进入喀纳斯，湖边慢走；三湾按开放接驳择优'),
                 ('food', '14:40', '15:25', 'sight', '喀纳斯景区午餐'),
                 ('food', '17:15', '18:00', 'hotel', '老村晚餐'),
                 ('hotel', '18:45', '19:10', 'hotel', '留车在贾登峪，乘区间车入住景区民宿')],
      'hotel': '崇野集',
      'sight': '喀纳斯湖边观景台'},
     {'events': [('food', '12:45', '13:30', 'sight', '喀纳斯乘车出景区，自驾前往禾木游客中心并换乘'),
                 ('attraction', '14:10', '16:45', 'sight', '禾木村木屋、白桦林、观景台，按体力游览'),
                 ('food', '17:30', '18:15', 'hotel', '禾木村晚餐'),
                 ('hotel', '19:00', '19:30', 'hotel', '入住，车辆停指定游客中心')],
      'hotel': '鹏游山居',
      'sight': '禾木风景区'},
     {'events': [('meal_allowance', '12:00', '12:40', 'road', '正规服务区简餐，行车途中休息已预留'),
                 ('attraction', '15:20', '16:50', 'sight', '离开禾木景区后自驾南下，世界魔鬼城乘观光小火车观赏雅丹地貌'),
                 ('food', '18:05', '18:50', 'hotel', '乌尔禾镇晚餐'),
                 ('hotel', '19:40', '20:00', 'hotel', '优质酒店休整')],
      'hotel': '兰欧尚品酒店',
      'sight': '世界魔鬼城'},
     {'events': [('meal_allowance', '12:00', '12:40', 'road', '长途转场，正规服务区午餐；全程分段休息'),
                 ('hotel', '15:30', '16:00', 'hotel', '沿高速前往赛里木湖东门外酒店，不重复购买入园票'),
                 ('meal_allowance', '18:00', '19:00', 'hotel', '在湖区东门外/酒店周边就餐，优先酒店确认可供餐选项')],
      'hotel': '赛湖天泉酒店',
      'transfer': True},
     {'events': [('attraction', '08:30', '12:30', 'sight', '东门凭预约入园，自驾环湖约90公里，点将台、亲水滩等择优；午后从许可出口离开'),
                 ('food', '13:00', '13:45', 'sight', '湖区晚点午餐'),
                 ('food', '18:30', '19:15', 'hotel', '奎屯市区晚餐'),
                 ('hotel', '19:50', '20:15', 'hotel', '入住奎屯，次日返机场')],
      'hotel': '美居酒店',
      'sight': '赛里木湖'},
     {'events': [('airport', '12:00', '12:30', 'road', '奎屯出发，天山机场还车及行李值机；按实际航班提前至少2小时到机场'),
                 ('meal_allowance', '12:40', '13:20', 'airport', '航站楼简餐、等候返深航班')],
      'transfer': True}]
