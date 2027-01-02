"""Small, extendable source-backed POI facts catalog. No itinerary is stored here.

Only enrich a POI already returned by a map, using exact normalized name + region.
Price is public reference pricing, not remaining tickets or a booking quote.
"""
from pathlib import Path
from datetime import date
import base64
from . import northwest_evidence, poi_identity

ASSETS=Path(__file__).parent/"assets"/"place_sources"
RECORDS=(
    dict(names=("嘉应古城","嘉应古城历史文化街区"),regions=("梅州","梅江"),
         source="高德公开景点榜列为免费开放街区；2027-01-01查阅的基本参观参考（商业项目另计）",
         price_url="https://www.amap.com/ranking/meizhou/scenic/441402",price=0,valid_from="2027-01-01",valid_to="2027-01-31"),
    dict(names=("剑英公园","梅州市剑英公园"),regions=("梅州","梅江"),
         source="广东省游览参观点免费目录第337项；广东省现行城市休闲公园免费政策，基本入园不含另收费项目",
         price_url="https://www.zc.gov.cn/gk/zdly/jghsfxxgk/jfbz/fwsf/201411/W020171025838225455623.pdf",
         price=0,valid_from="2027-01-01",valid_to="2027-01-31"),
    dict(names=poi_identity.HAKKA_MAIN_NAMES,regions=("梅州","梅江"),identity="hakka-main",
         official_address="梅州市东山大道2号",official_location_url=poi_identity.HAKKA_LOCATION,
         source="广东省2024年度博物馆名单第224项列为免费；博物馆官网参观导览周一闭馆、需核对预约",
         price_url="https://whly.gd.gov.cn/attachment/0/580/580061/4710888.pdf#page=151",
         price=0,valid_from="2027-01-01",valid_to="2027-01-31",hours="09:00-17:00 周一闭馆",booking=True,
         booking_required=True,booking_url="https://www.kjbwg.cn/zwgk/fw/yyfw/index.htm",
         opening_url="https://www.kjbwg.cn/zwgk/gg/t20260831_1127.htm",
         booking_note="馆方预约指南：通过中国客家博物馆官方微信公众号预约，入馆需验预约并安检；主馆预约咨询 0753-2253668。2027-01-01 查阅，未查询余票。"),
    dict(names=("亲水公园","梅州亲水公园"),regions=("梅州","梅江"),
         source="南航梅州旅行公开指南：公园基本参观免费；2027-01-01查阅，非实时营业承诺",
         price_url="https://www.csair.com/h5/cn/tourism_strategy/guonei_lvyougonglve/MeiZhou2/1ci126iiq8gfv.shtml",
         price=0,valid_from="2027-01-01",valid_to="2027-01-31"),
    dict(names=("梅州千佛塔","千佛塔","千佛塔寺"),regions=("梅州","梅江"),
         source="高德公开景点榜列为免门票，南航指南交叉印证；2027-01-01查阅，开放范围按现场公告",
         price_url="https://www.amap.com/ranking/meizhou/scenic/441402",price=0,valid_from="2027-01-01",valid_to="2027-01-31"),
    dict(names=("喀纳斯景区","喀纳斯风景区","喀纳斯湖","喀纳斯","喀纳斯湖景区","喀纳斯湖边观景台"),regions=("布尔津","阿勒泰"),file="kanas.jpg",
         credit="CatOnMars / CC BY 4.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:DSC_-_Altay_-_Khanas_Lake_-_Lake_View.jpg",
         source="2026旺季公开参考：门票160+基础区间车70；2027以景区正式公告为准",price_url="https://travel.sina.cn/2026-07-11/detail-inihmrex8205487.d.html",price=230,reference_season=(5,6,7,8,9,10),valid_from="2026-06-01",valid_to="2026-10-15",booking=True,hours="08:00-20:00"),
    dict(names=("禾木风景区","禾木景区","禾木村","禾木"),regions=("布尔津","阿勒泰"),file="hemu.jpg",
         credit="CatOnMars / CC BY 4.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:DSC_-_Altay_-_Hemu_Valley_1.jpg",
         source="2026旺季公开参考：门票及景区车，按102元预算；2027以景区公告为准",price_url="https://travelnews.qunar.com/qa_strategy/kanasi-first-travel-guide",price=102,reference_season=(5,6,7,8,9,10),valid_from="2026-06-01",valid_to="2026-10-15",booking=True,hours="08:00-20:00"),
    dict(names=("五彩滩","五彩滩景区","阿勒泰地区布尔津五彩滩"),regions=("布尔津","阿勒泰"),file="wucaitan.jpg",
         credit="Fanghong / CC BY-SA 3.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:ColourfulBeach.jpg",
         source="公开旅游指南门票参考价；2027以景区公告为准",price_url="https://www.xinjianghaiwai.cn/j_17",price=50,reference_season=(5,6,7,8,9,10),valid_from="2026-06-01",valid_to="2026-10-15",hours="09:00-21:30"),
    dict(names=("世界魔鬼城","世界魔鬼城景区","乌尔禾魔鬼城","魔鬼城景区"),regions=("克拉玛依","乌尔禾"),file="urho.jpg",
         credit="M3th04 / CC0 1.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:新疆乌尔禾魔鬼城景观.jpg",
         source="克拉玛依市文旅局2026公开门票42元，另按区间车20元预留；2027以景区公告为准",price_url="https://www.klmy.gov.cn/klmys/ggwhfw/202609/1b6e661aa5db40658097a6d29f68ba6c.shtml",price=62,reference_season=(5,6,7,8,9,10),valid_from="2026-09-01",valid_to="2026-12-31",hours="08:30-21:00"),
    dict(names=("赛里木湖","赛里木湖景区","赛里木湖国家级风景名胜区","赛里木湖风景名胜区"),regions=("博乐","博尔塔拉"),file="sayram.jpg",
         credit="CatOnMars / CC BY 4.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:DJI_-_Lake_Sayram_-_Lakeshore_Drone_View.jpg",
         source="2026公开门票70元；5座车自驾服务费另120元/车；2027以景区公告为准",price_url="https://www.xinhuanet.com/local/20260803/4c0b11cad281454cb65de812d8fae976/c.html",price=70,vehicle_fee=120,reference_season=(5,6,7,8,9,10),valid_from="2026-08-20",valid_to="2026-12-31",booking=True,hours="08:00-20:00"),
    dict(names=("天山天池","天山天池风景区"),regions=("阜康","昌吉"),file="tianchi.jpg",
         credit="David Stanley / CC BY 2.0",photo_url="https://commons.wikimedia.org/wiki/File:Tianchi_Heavenly_Lake_(41516480271).jpg",
         source="新疆文旅厅公开门票及区间车价格；2026冬春政策",price_url="https://wlt.xinjiang.gov.cn/wlt/c112791/202409/e9392913591d403885cf81adac0e44f4.shtml",
         price=105,valid_from="2026-11-01",valid_to="2027-03-31",hours="09:30-17:00"),
    dict(names=("交河故城","交河故城景区"),regions=("吐鲁番",),file="jiaohe.jpg",
         credit="Caitriana Nicholson / CC BY-SA 2.0",photo_url="https://commons.wikimedia.org/wiki/File:The_ruined_city_of_Jiao_He_交河故城_(8064166528).jpg",
         source="高昌区文旅局2026年6月公示：门票70元+区间车25元",price_url="https://gcq.tlf.gov.cn/gcq/c124143/202606/e4eeea2ef9534c97aaf80ee3c802a6ab.shtml",
         price=95,valid_from="2026-12-31",valid_to="2027-01-31",hours="10:00-19:00"),
    dict(names=("新疆维吾尔自治区博物馆","新疆博物馆"),regions=("乌鲁木齐",),file="museum.jpg",
         credit="David Stanley / CC BY 2.0",photo_url="https://commons.wikimedia.org/wiki/File:Xinjiang_Uygar_Autonomous_Region_Museum_(27189563508).jpg",
         source="自治区文旅厅2026年实名免费预约公告",price_url="https://www.sina.cn/news/detail/5327777362349693.html",
         price=0,valid_from="2026-08-01",valid_to="2027-01-31",hours="10:00-18:30 周一闭馆",booking=True,booking_required=True,
         official_address="乌鲁木齐市沙依巴克区西北路581号",
         official_location_url="https://wlt.xinjiang.gov.cn/wlt/jgzn/202412/5dde59aa445a4fc0937af923da432b5b.shtml",
         booking_source="https://www.sina.cn/news/detail/5327777362349693.html",
         booking_note="自治区文化和旅游厅2026-08-01实施的声明：通过「新疆维吾尔自治区博物馆」官方微信公众号预约，非第三方代办；实名预约及入馆核验，具体时段与余票请在馆方渠道查看。"),
    dict(names=("红山公园","乌鲁木齐市红山公园"),regions=("乌鲁木齐",),file="hongshan.jpg",
         credit="Radoslaw Botev / CC BY 3.0 PL",photo_url="https://commons.wikimedia.org/wiki/File:Urumqi_Hong_Shan_park.jpg",
         source="乌鲁木齐市人民政府公示：公园免费，园内另收费",price_url="https://www.wlmq.gov.cn/wlmqs/c119392/202511/3576e4c4b4764806ab7c7c0f8e1daf6e.shtml",
         price=0,valid_from="2025-11-01",valid_to="2027-01-31",hours=""),
    dict(names=("新疆国际大巴扎","国际大巴扎"),regions=("乌鲁木齐",),file="bazaar.jpg",
         credit="螺钉 / CC BY-SA 4.0",photo_url="https://commons.wikimedia.org/wiki/File:新疆国际大巴扎.jpg",
         source="南航旅行指南：大巴扎街区免费，登塔另收费",price_url="https://www.csair.com/h5/cn/tourism_strategy/guonei_lvyougonglve/Wulumuqi/1c295dvkokm9p.shtml",
         price=0,valid_from="2026-12-31",valid_to="2027-01-31",hours="09:30-22:00"),
    dict(names=("人民公园","乌鲁木齐人民公园"),regions=("乌鲁木齐",),source="新疆视窗：市内公共公园免费开放",
         price_url="https://lookxj.com/news/article-332.html",price=0,valid_from="2026-12-31",valid_to="2027-01-31"),
    dict(names=("苏公塔",),regions=("吐鲁番",),source="高昌区文旅局2026年6月公示成人票45元",
         price_url="https://gcq.tlf.gov.cn/gcq/c124143/202606/e4eeea2ef9534c97aaf80ee3c802a6ab.shtml",
         price=45,valid_from="2026-06-24",valid_to="2027-01-31",hours="10:00-18:00"),
    dict(names=("坎儿井民俗园","吐鲁番坎儿井民俗园"),regions=("吐鲁番",),source="高昌区文旅局2026年6月公示成人票40元",
         price_url="https://gcq.tlf.gov.cn/gcq/c124143/202606/e4eeea2ef9534c97aaf80ee3c802a6ab.shtml",price=40,valid_from="2026-06-24",valid_to="2027-01-31"),
    dict(names=("如家酒店·neo(乌鲁木齐南湖北路地铁站店)","如家·neo-乌鲁木齐南湖北路地铁站店","如家酒店(乌鲁木齐南湖北路地铁站店)","Home Inn Urumqi Nanhu North Road"),
         regions=("乌鲁木齐",),remote_image="https://dimg04.c-ctrip.com/images/1mc2m12000ljm5dq62E7E.jpg",credit="携程指定门店相册",photo_url="https://m.ctrip.com/html5/hotel/hoteldetail/994598.html",
         local_name="如家酒店·neo(乌鲁木齐南湖北路地铁站店)",address_tokens=("南湖西路","北三巷"),address_full="乌鲁木齐市水磨沟区南湖西路北三巷24号",identity_url="https://www.bthhotels.com/hotel/099112"),
    dict(names=("Howard Johnson Changsheng Plaza Meizhou","梅州昌盛豪生大酒店","梅州昌盛豪生大酒店(梅州西站店)"),regions=("梅州","梅县"),
         local_name="梅州昌盛豪生大酒店",address_tokens=("府前大道","8号"),address_full="梅州市梅县区府前大道8号",
         catalog_key="g635520-d5545786",identity_url="https://www.tripadvisor.cn/Hotel_Review-g635520-d5545786-Reviews-Howard_Johnson_Changsheng_Plaza_Meizhou-Meizhou_Guangdong.html"),
    dict(names=("Jinxiu Jinhua Hotel","吐鲁番锦绣金华酒店","锦绣金华酒店"),regions=("吐鲁番",),local_name="吐鲁番锦绣金华酒店",address_tokens=("高昌","712"),address_full="吐鲁番市高昌区高昌路712号",
         identity_url="https://www.trip.com/hotels/turpan-hotel-detail-1872536/jinxiu-jinhua-hotel/",remote_image="https://dimg04.c-ctrip.com/images/200a0o000000ep6xz4F5B.jpg",credit="携程指定门店相册",photo_url="https://hk.trip.com/hotels/turpan-hotel-detail-1872536/jinxiu-jinhua-hotel/photo.html"),
    dict(names=("Jinhong grape hotel","锦鸿葡萄酒店(吐鲁番文化西路店)","锦鸿葡萄酒店"),regions=("吐鲁番",),local_name="锦鸿葡萄酒店(吐鲁番文化西路店)",address_tokens=("文化西路","汇金"),address_full="吐鲁番市高昌区文化西路汇金壹号H区1号楼115号",
         identity_url="https://hotels.ctrip.com/hotels/122846104.html",remote_image="https://ak-d.tripcdn.com/images/1mc1012000qtwkfao900A.jpg",credit="携程指定门店相册",photo_url="https://hk.trip.com/hotels/turpan-hotel-detail-122846104/jifeng-international-hotel/photo.html"),
    dict(names=("Holiday Inn Express Urumqi Station","乌鲁木齐站智选假日酒店","乌鲁木齐站智选假日酒店(乌鲁木齐站店)"),regions=("乌鲁木齐",),local_name="乌鲁木齐站智选假日酒店",address_tokens=("高铁南四路","99"),address_full="乌鲁木齐市高铁南四路99号",
         identity_url="https://www.ihg.com.cn/holidayinnexpress/hotels/cn/zh/urumqi/urcqi/hoteldetail",remote_image="https://ak-d.tripcdn.com/images/0202a1200006erfy68387.jpg",credit="携程指定门店相册",photo_url="https://hk.trip.com/hotels/urumqi-hotel-detail-60596617/holiday-inn-express-urumqi-station-by-ihg/photo.html"),
    dict(names=("新疆美术馆",),regions=("乌鲁木齐",),source="新疆美术馆官网：免费入馆",
         price_url="https://www.xinjiangartmuseum.cn/",price=0,valid_from="2026-12-31",valid_to="2027-01-31",booking=True)
)
RECORDS=(*RECORDS,*northwest_evidence.RECORDS)

def match(item,city=""):
    if not item or item.get("lng") is None or item.get("lat") is None: return None
    name=str(item.get("name") or "").strip()
    region=str(item.get("query_city") or city or "")
    for r in RECORDS:
        if not any(k in region for k in r["regions"]):continue
        if r.get("identity")=="hakka-main":
            if poi_identity.match(r["names"][0],item):return r
        elif name in r["names"]:return r
    return None
def price(item,city,when):
    r=match(item,city)
    if not r or "price" not in r or not when: return None
    try:t=date.fromisoformat(str(when)).isoformat()
    except ValueError:return None
    if not r["valid_from"]<=t<=r["valid_to"]:
        # Last-published seasonal tariff can be used only as an explicitly labelled reference,
        # never as a dated offer or future verified opening schedule.
        if not (r.get("reference_season") and t>r["valid_to"] and int(t[5:7]) in r["reference_season"]):
            return None
    return r
def image(item,city):
    r=match(item,city)
    if not r:
        from . import roadtrip_sources
        hotel=roadtrip_sources.match(item)
        r=roadtrip_sources.HOTEL_PHOTOS.get(hotel["name"]) if hotel else None
    if not r: return None
    if r.get("remote_image"): return (r["remote_image"],r)
    if not r.get("file"): return None
    p=ASSETS/r["file"]
    if not p.is_file(): return None
    return ("data:image/jpeg;base64,"+base64.b64encode(p.read_bytes()).decode("ascii"),r)


def search_names(cities, when):
    """Find source-backed candidate names to look up on the selected map, not a preset itinerary."""
    try:when=date.fromisoformat(str(when)).isoformat()
    except ValueError:return []
    result=[]
    for city in dict.fromkeys(cities):
        for r in RECORDS:
            if "price" in r and r["regions"][0] in city and (r["valid_from"]<=str(when)<=r["valid_to"] or (r.get("reference_season") and str(when)>r["valid_to"] and int(str(when)[5:7]) in r["reference_season"])):
                result.append((city,r["names"][0]))
    return result


def editorial_cover(result):
    """Use a distinct, location- and season-matched editorial photograph, never a fake place image."""
    c=result.get("constraints") or {};when=str(c.get("start_date") or "")
    try:month=date.fromisoformat(when).month
    except ValueError:return None
    visits=[it for day in (result.get("itinerary") or {}).get("days") or [] for it in day.get("items") or [] if it.get("type")=="attraction"]
    if month in (5,6,7,8,9,10):
        # Editorial cover has its own distinct, credited summer reference
        # photograph; it never repeats a venue or generates a fictitious view.
        options=(
            ("那拉提","cover_nalati.jpg","空中草原 · 那拉提夏季实景资料照 · Benjamin W. / CC BY-SA 3.0","https://commons.wikimedia.org/wiki/File:鸟览那拉提空中草原_-_panoramio.jpg"),
            ("喀纳斯","cover_kanas.jpg","阿尔泰山湖光 · 喀纳斯夏季实景资料照 · Wang Xiaozhe and Meng Jie / CC BY-SA 3.0","https://commons.wikimedia.org/wiki/File:Lake_Kanas.jpg"),
            ("乌伦古湖","cover_ulungur.jpg","戈壁湖滨 · 乌伦古湖东南岸实景资料照 · B_Aichner / CC BY-SA 4.0","https://commons.wikimedia.org/wiki/File:Ulungur_lake.jpg"),
        )
        for keyword,filename,caption,url in options:
            if any(keyword in (it.get("name") or "") for it in visits):
                p=ASSETS/filename
                if p.is_file():return (caption,p.read_bytes(),url)
    if month in (5,6,7,8,9,10) and any("赛里木湖" in (it.get("name") or "") for it in visits):
        p=ASSETS/"cover_sayram.jpg"
        if p.is_file():return ("塞外湖光 · 赛里木湖实景资料照 · CatOnMars / CC BY 4.0",p.read_bytes(),"https://commons.wikimedia.org/wiki/File:DJI_-_Lake_Sayram_-_Lake_%26_Island_Drone_View.jpg")
    if month in (11,12,1,2,3) and any(it.get("name") in ("天山天池","天山天池风景区") and "阜康" in str(it.get("query_city") or "") for it in visits):
        p=ASSETS/"cover_tianchi_winter.jpg"
        if p.is_file():return ("冬日天山天池 · 实景资料照 · Jacy Mao / CC BY-SA 4.0",p.read_bytes(),"https://commons.wikimedia.org/wiki/File:Frozen_heaven_lake.jpg")
    return None
