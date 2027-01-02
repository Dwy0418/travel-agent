"""Small, curated official booking-policy reference layer.

A public rule is not a live release announcement, a stock check or an order.
Never parse an arbitrary model-provided note as a booking window.
"""
from datetime import date, timedelta

CHECKED = "2027-01-02"
RAIL = "https://help.12306.cn/cms/answer/h5/001531826595438842083440b580b2e0"
RAIL_QUERY = "https://kyfw.12306.cn/index/view/infos/sale_time.html"
# Explicit supported mainland endpoints; unknown geography is not evidence.
MAINLAND = frozenset("北京 上海 天津 重庆 广州 深圳 珠海 佛山 东莞 中山 惠州 梅州 汕头 潮州 揭阳 韶关 河源 清远 肇庆 江门 阳江 湛江 茂名 云浮 杭州 宁波 温州 台州 绍兴 金华 嘉兴 湖州 南京 苏州 无锡 常州 扬州 镇江 南通 徐州 连云港 福州 厦门 泉州 莆田 漳州 龙岩 宁德 南昌 赣州 九江 长沙 株洲 湘潭 衡阳 岳阳 武汉 宜昌 襄阳 郑州 洛阳 开封 西安 咸阳 宝鸡 兰州 天水 西宁 银川 成都 绵阳 乐山 眉山 德阳 贵阳 遵义 昆明 大理 丽江 南宁 桂林 柳州 海口 三亚 济南 青岛 烟台 威海 潍坊 淄博 石家庄 保定 唐山 秦皇岛 太原 大同 呼和浩特 包头 鄂尔多斯 沈阳 大连 长春 哈尔滨 齐齐哈尔 乌鲁木齐 吐鲁番 哈密 库尔勒 阿克苏 喀什 伊宁 博乐 阿勒泰 奎屯 石河子 克拉玛依".split())
VENUES = (
    dict(names=("故宫", "故宫博物院"), address="景山前街4号",
         label="故宫博物院", days=7, moment="20:00",
         policy="按馆方一般规则，提前7天20:00开始预约；不出售当日常规票。",
         source="https://www.dpm.org.cn/singles_detail/259831.html",
         booking="https://www.dpm.org.cn/subject_booking/index.html"),
    dict(names=("中国国家博物馆", "国家博物馆", "国博"), address="东长安街16号",
         label="国家博物馆", days=7, moment="17:00",
         policy="馆方公布最多提前7天预约、每日17:00放票。",
         source="https://www.chnmuseum.cn/zx/gbxw/202609/t20260923_282658.shtml",
         booking="https://wapticket.chnmuseum.cn/museum/"),
)


def _window(day, days, moment, policy, source, booking, label):
    if type(day) is not date:
        return None
    # Real trip dates are ordinary dates, not unbounded model integers.
    try:
        first = (day-timedelta(days=days)).isoformat()
    except OverflowError:
        return None
    timing = first + (" "+moment+"（北京时间）" if moment else "（车站起售时刻另查）")
    text = f"{label}公开规则参考：{timing} 起查。{policy}（{CHECKED}查阅）未实时查目标日期的开放、库存或订单；以官方当前公告为准。"
    return dict(date=first, travel_date=day.isoformat(), time=moment, detail=text, source=source, booking=booking,
                label=label, checked_at=CHECKED, availability="not_checked")


def rail(item, origin, city, day):
    if not isinstance(item, dict) or item.get("type")!="transport":
        return None
    if item.get("long_haul_mode") not in ("train","high_speed"):
        return None
    if item.get("transport") not in ("train","high_speed"):
        return None
    name=str(item.get("name") or "")
    if "飞机" in name or not any(x in name for x in ("高铁","火车","铁路","动车")):
        return None
    if origin==city or origin not in MAINLAND or city not in MAINLAND:
        return None
    # The official 15-day period includes the trip date: subtract 14.
    return _window(day,14,"","铁路网上预售通常为含乘车日共15天；可能临时调整。",
                   RAIL,RAIL_QUERY,"12306")


def venue(item, city, day):
    if not isinstance(item,dict) or item.get("type")!="attraction":
        return None
    region=str(item.get("query_city") or city or "").strip().removesuffix("市")
    address=str(item.get("address") or "").replace(" ","").replace("　","")
    name=str(item.get("name") or "").strip()
    if region not in ("北京","北京市东城区","北京东城区","东城区") or not address:
        return None
    if not isinstance(item.get("lng"),(int,float)) or not isinstance(item.get("lat"),(int,float)):
        return None
    # The main venues are adjacent in central Beijing; reject other lookalikes
    # even when a name and a user-provided ambiguous address happen to match.
    if not 116.35<=item["lng"]<=116.45 or not 39.85<=item["lat"]<=39.95:
        return None
    for r in VENUES:
        if name in r["names"] and r["address"] in address:
            return _window(day,r["days"],r["moment"],r["policy"],r["source"],r["booking"],r["label"])
    return None
