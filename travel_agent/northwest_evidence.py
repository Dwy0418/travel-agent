"""Northwest Xinjiang source facts checked 2027-01-01. No route or future offers.
Hotel caps are configurable spending allowances applied by the existing far-date
road-trip budget logic, never room quotes or inventory. Photos are venue galleries
or openly licensed location references with credits retained.
"""
SOURCE_DATE="2027-01-01"
HOTELS=(
    dict(city="伊宁市",name="伊宁希尔顿欢朋酒店",query="伊宁希尔顿欢朋酒店",tokens=("西环路","360"),address="伊宁市西环路360号（仁和·九城广场A座）",identity_url="https://www.hilton.com.cn/zh-cn/hotels/yindehx-hampton-by-hilton-yining",year=2025,clean=4.8,cap=500,note="免费公共停车、无烟楼层、卫生评价良好",url="https://hotels.ctrip.com/hotels/130512921.html",source_checked_at=SOURCE_DATE),
    dict(city="新源县",name="那臻小楼·Excellencyyl·庭院度假美宿(那拉提景区店)",query="那臻小楼",tokens=("天马街","012"),address="新源县那拉提镇天马街27巷012号",year=2025,clean=4.8,cap=650,note="专属免费停车、充电桩、卫生评价良好",url="https://hotels.ctrip.com/hotels/130069321.html",source_checked_at=SOURCE_DATE),
    dict(city="富蕴县",name="可可托海盛泰酒店",query="可可托海盛泰酒店",tokens=("和平路","29"),address="富蕴县可可托海镇和平路29号",year=2025,clean=4.9,cap=550,note="免费专属停车、充电桩、干湿分离评价",url="https://hotels.ctrip.com/hotels/131707298.html",source_checked_at=SOURCE_DATE),
    dict(city="阿勒泰市",name="柏曼酒店(阿勒泰雪都机场店)",query="柏曼酒店 阿勒泰雪都机场",tokens=("山水郦城","12栋"),alternate_tokens=(("阿勒泰路","62"),),identity_phone="09067507888",address="阿勒泰市阿勒泰路额河社区36号山水郦城商业12栋1层商业5号",year=2025,clean=4.8,cap=400,note="专属免费停车、免费接送机、公开住客卫生评价",url="https://hotels.ctrip.com/hotels/130009739.html",source_checked_at=SOURCE_DATE),
    dict(city="福海县",name="东驿客栈(阿勒泰福海人民路店)",query="东驿客栈",tokens=("勒帕克村","23"),address="福海县人民路勒帕克村23号",year=2025,clean=4.8,cap=350,note="免费公共停车、洗衣房、公开住客卫生评价；不含早餐",url="https://hotels.ctrip.com/hotels/129450678.html",source_checked_at=SOURCE_DATE),
)
_PHOTOS=[
    "https://dimg04.c-ctrip.com/images/0201412000mbedf69C7C3_W_1280_853_R5_Q70.jpg",
    "https://dimg04.c-ctrip.com/images/1mc3x12000lznw8ah4C9B_W_1280_853_R5_Q70.jpg",
    "https://dimg04.c-ctrip.com/images/1mc2b12000ntdhwouDB36_W_1280_853_R5_Q70.jpg",
    "https://dimg04.c-ctrip.com/images/0202b12000lu87a7sEEE9_W_1280_853_R5_Q70.jpg",
    "https://dimg04.c-ctrip.com/images/1mc5v12000q345kgw7AC2_W_1280_853_R5_Q70.jpg",
]
HOTEL_PHOTOS={h["name"]:dict(remote_image=img,photo_url=h["url"],credit="携程对应门店公开相册（房型参考，2027-01-01查阅）") for h,img in zip(HOTELS,_PHOTOS)}
RECORDS=(
    dict(names=("那拉提草原","那拉提景区","那拉提旅游风景区","那拉提风景区","那拉提草原景区"),regions=("新源","伊犁"),file="nalati.jpg",
        credit="Yoshi Canopus / CC0 1.0（2024实景，缩放）", photo_url="https://commons.wikimedia.org/wiki/File:Nalati_Grassland_4,_Xinjiang,_China.jpg",
        source="伊犁州政府2024挂牌票95+空中草原区间车40；2026县政府旺季08:30-19:00（18:00停售）。2027-01-01查阅，2027以景区现行公告为准。私家车停游客中心后乘区间车。",
        price_url="https://www.xjyl.gov.cn/xjylz/c112876/202403/4f2409a82fb44107bb6fdcad8f53d68c.shtml",price=135,
        opening_url="https://www.xinyuan.gov.cn/xinyuan/c113962/202606/01a5d90c98c24896beefaf5590850482.shtml",
        booking=True,booking_url="https://www.xjyl.gov.cn/xjylz/c112876/202605/f30d3b1beb464dd59228d130ee56d423.shtml",
        booking_note="景区官方小程序智游那拉提；建议购买门票+区间车，入园自驾另有驾驶证满3年和实名预约等规则，未查询余票。",
        hours="08:30-19:00", reference_season=(5,6,7,8,9,10),valid_from="2026-06-01",valid_to="2026-10-15",source_checked_at=SOURCE_DATE),
    dict(names=("可可托海景区","可可托海风景区","可可托海","额尔齐斯大峡谷","可可托海额尔齐斯大峡谷"),regions=("富蕴","阿勒泰"),file="koktokay.jpg",
        credit="Yanxutong1215 / CC BY-SA 4.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:可可托海景区额尔齐斯大峡谷.jpg",
        source="富蕴县文体广旅局2026-04-14旺季参考：门票90+区间车26；2027-01-01查阅，未来以园方公告为准。",
        price_url="https://m.thepaper.cn/newsDetail_forward_32975702",price=116,hours="09:30-19:00",
        booking=True,booking_url="https://www.keketuohai.com.cn/reserved_guide.php",booking_note="景区官方购票指南，服务热线0906-8781188；私家车停游客服务中心后乘区间车。",
        reference_season=(5,6,7,8,9,10),valid_from="2026-04-14",valid_to="2026-10-15",source_checked_at=SOURCE_DATE),
    dict(names=("可可苏里景区","可可苏里湖","可可苏里"),regions=("富蕴","阿勒泰"),
        source="富蕴县文体广旅局2026-04-14公开门票28、参考开放09:30-19:00；2027-01-01查阅，未来以园方公告为准。",
        price_url="https://m.thepaper.cn/newsDetail_forward_32975702",price=28,hours="09:30-19:00",reference_season=(5,6,7,8,9,10),valid_from="2026-04-14",valid_to="2026-10-15",source_checked_at=SOURCE_DATE),
    dict(names=("可可托海国家矿山公园","可可托海国家矿山公园景区","可可托海稀有金属国家矿山公园"),regions=("富蕴","阿勒泰"),
        source="富蕴县文体广旅局2026-04-14夏季参考80元（含区间车、矿洞寻宝、讲解）；2027-01-01查阅。与大峡谷分别售票。",
        price_url="https://m.thepaper.cn/newsDetail_forward_32975702",price=80,hours="09:00-20:00",reference_season=(5,6,7,8,9,10),valid_from="2026-04-14",valid_to="2026-10-15",source_checked_at=SOURCE_DATE),
    dict(names=("伊宁市六星街","六星街","六星街景区","伊宁市六星街景区"),regions=("伊宁","伊犁"),file="yining-sixstar.jpg",
        credit="HaziiDozen / CC BY-SA 4.0（街区内清真寺外观，缩放，不代表宗教场所对游客开放）",
        photo_url="https://commons.wikimedia.org/wiki/File:六星街清真寺.jpg",
        source="伊犁州政府2026-03公开街区全年全天无门票，商业项目另计。2027-01-01查阅，街区外围停车，避免进入禁行区域。",
        price_url="https://www.xjyl.gov.cn/xjylz/c112876/202603/57d55fb6219a4daba874221b4b9bbf3d.shtml",price=0,
        opening_url="https://www.yining.gov.cn/yining/c115630/202604/acbe8f52314b41e78c7a284a5f37a236.shtml",
        reference_season=tuple(range(1,13)),valid_from="2026-03-01",valid_to="2026-12-31",source_checked_at=SOURCE_DATE),
    dict(names=("汉家公主纪念馆","伊宁市汉家公主纪念馆"),regions=("伊宁","伊犁"),file="yining-han-princess.jpg",
        credit="HaziiDozen / CC BY-SA 4.0（缩放）",photo_url="https://commons.wikimedia.org/wiki/File:汉家公主纪念馆.jpg",
        source="伊宁市文旅局2026-06免费开放公示；入馆登记，团体需提前2天预约。2027-01-01查阅，参考开放时间。",
        price_url="https://www.yining.gov.cn/yining/wtlyj/202606/8d79af1263f7470fa3582a0be7f6d247.shtml",price=0,
        opening_url="https://www.yining.gov.cn/yining/wtjznjg/202609/48674db3419c46e587981095e9442646.shtml",hours="10:00-18:30 周一闭馆",reference_season=(5,6,7,8,9,10),valid_from="2026-06-23",valid_to="2026-10-15",source_checked_at=SOURCE_DATE),
    dict(names=("独山子大峡谷","独山子大峡谷景区"),regions=("克拉玛依","独山子"),
        source="克拉玛依市政府2026-09公开门票30；开放09:30-21:00。2027-01-01查阅，未来以最新公告为准。",
        price_url="https://www.klmy.gov.cn/klmys/ggwhfw/202609/1b6e661aa5db40658097a6d29f68ba6c.shtml",price=30,hours="09:30-21:00",
        reference_season=(5,6,7,8,9,10),valid_from="2026-09-01",valid_to="2026-12-31",source_checked_at=SOURCE_DATE),
    dict(names=("乌伦古湖黄金海岸景区","乌伦古湖(黄金海岸景区)","乌伦古湖黄金海岸"),regions=("福海","阿勒泰"),remote_image="https://dimg04.c-ctrip.com/images/0105w120009cehaav1157.jpg",credit="携程对应景区实景资料照（公开来源，2027-01-01查阅）",photo_url="https://you.ctrip.com/sight/fuhai1446398/5635402.html",
        source="携程2026-10-07游客评价提及35元门票（非官方票价），2026季参考10:30-18:30（18:00停止入园）；2027-01-01去哪儿售票页当前优惠票19元起，非秋季订单。按2026秋季35元预留，未来以当日实价为准；水上活动另计。",
        price_url="https://you.ctrip.com/sight/fuhai1446398/5635402.html",price=35,hours="10:30-18:30",
        booking_url="https://touch.piao.qunar.com/touch/detail.htm?id=5431",reference_season=(5,6,7,8,9,10),valid_from="2026-10-07",valid_to="2026-12-31",source_checked_at=SOURCE_DATE),
    dict(names=("黑油山","黑油山景区"),regions=("克拉玛依",),
        source="克拉玛依市政府2026-09公开全天开放、门票40；2027-01-01查阅，未来以景区公告为准。",
        price_url="https://www.klmy.gov.cn/klmys/ggwhfw/202609/1b6e661aa5db40658097a6d29f68ba6c.shtml",price=40,hours="全天",
        reference_season=(5,6,7,8,9,10),valid_from="2026-09-01",valid_to="2026-12-31",source_checked_at=SOURCE_DATE),
)
