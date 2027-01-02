"""Official *partial* accessibility evidence for a blocked trip preflight.

This is not a route or booking system; no single-site publication proves an
end-to-end step-free journey, availability on the requested date, or fit for
a person's mobility device. All claims are scoped to the named organization.
"""
from dataclasses import dataclass
import re

CHECKED="2027-01-01"

@dataclass(frozen=True)
class Source:
    title: str
    url: str
    published: str
    detail: str

@dataclass(frozen=True)
class Evidence:
    key: str
    chain: str
    name: str
    city: str
    aliases: tuple[str,...]
    sources: tuple[Source,...]
    known: tuple[str,...]
    ask: tuple[str,...]
    contact: str=""
    status: str="官方部分证据"

RAIL=Evidence("rail-12306","往返交通","铁路12306 · 特殊重点旅客服务","",(),(
    Source("12306特殊重点旅客常见问题","https://kyfw.12306.cn/otn/gonggao/specialKeyPassengers.html","现行公开FAQ；页面未标发布日期","官方申请渠道、时间、服务范围与条件"),
    Source("12306特殊重点旅客预约说明","https://kyfw.12306.cn/otn/view/icentre_qxyy.html","页面未标发布日期","转乘需逐段申请"),
),(
    "符合条件且持有效车票的旅客，可申请协助进出站、登乘、站内轮椅与车上关照。",
    "线上申请须在出发前至少6小时提交；现场申请及预约会合点通常需在出发前至少60分钟办理或到达。",
    "铁路服务通常仅覆盖规定的站内会合点、站台及车厢，不覆盖车站外接驳。换乘各段分别申请，改签后重新确认。",
),(
    "向12306核对本人符合的服务类别及实际车次、起终站的受理结果；证明材料仅交官方渠道。",
    "核对会合点至站台的电梯、上下车协助、轮椅尺寸、车内卫生间及返程各段是否适合。",
),"12306")

AIRPORT=Evidence("urumqi-airport","往返交通","乌鲁木齐天山国际机场","乌鲁木齐",("乌鲁木齐天山国际机场",),(
    Source("新疆自治区政府：机场辅具共享服务启用","https://www.xinjiang.gov.cn/xinjiang/dzdt/202612/63898ebe0dfb46afa8dc564615d1dab1.shtml","2026-12-03启用","机场共享轮椅及求助点位"),
    Source("乌鲁木齐市政府：特殊旅客保障服务","https://www.wlmq.gov.cn/wlmqs/c119052/202607/7abdca36e1da486da889802aa9c39d43.shtml","2026-07","机场公布特殊旅客专人引导服务"),
),(
    "公开资料显示出发厅配置20辆共享轮椅，可免费借用；航站楼入口、停车楼及交通中心共有17处呼叫点。",
    "机场公布轮椅旅客可获得从进入航站楼至登机的引导照护。",
),(
    "先向实际承运航空公司确认航班、机场服务预约、轮椅类别、登机和转机协助；共享轮椅不等于机上轮椅或剩余库存。",
    "另落实到达端接车、行李、登机口无台阶通行及抵达后当地车辆；本资料不保证机上卫生间或酒店接驳。",
))

NATIONAL=Evidence("beijing-national-museum","景点内部","中国国家博物馆","北京",("中国国家博物馆","国家博物馆","国博"),(
    Source("国博官网：2026年暑期设施服务升级","https://www.chnmuseum.cn/zx/gbxw/202608/t20260813_281865.shtml","2026-08-13","场馆已设置无障碍电梯及工作人员协助"),
    Source("国博官网：服务与参观导览","https://www.chnmuseum.cn//cg/","页面未标发布日期","北门服务台、辅具借用及参观服务"),
),(
    "国博官网公布6部无障碍电梯通往参观区域，并有工作人员协助乘梯及轮椅通行。",
    "北门入口服务台公布有轮椅借用服务；公开服务页列当日免费借用、有效证件及500元押金，仍须核对馆方当日数量和手续。",
),(
    "确认所需展厅开放、入口和当日可用电梯、无障碍卫生间及实际动线；轮椅借用数量、押金、预约票需独立确认。",
),"010-65116400")

PALACE=Evidence("beijing-palace-museum","景点内部","故宫博物院","北京",("故宫博物院","故宫"),(
    Source("故宫博物院官方导览","https://www.dpm.org.cn/Visit.html","页面未标发布日期","官方开放区域、无障碍通道地图、客服"),
    Source("故宫官方：数字故宫导览","https://www.dpm.org.cn/classify_detail/257034.html","2021年公开","官方小程序内设无障碍路线及设施指引"),
),(
    "官方导览包含无障碍通道及开放区域指引；数字故宫小程序提供相关路线和设施查询。",
    "参观实行南入北/东出单向参观；不能假定任何殿宇或专馆均无台阶。",
),(
    "联系馆方确认当天无障碍入口、坡道、实际席位、专馆是否可达及无障碍卫生间位置。",
    "核对午门入口、神武门或东华门出口至无障碍接车点的连续通行路线。",
),"400-950-1925")

XJ_MUSEUM=Evidence("xj-museum","景点内部","新疆维吾尔自治区博物馆","乌鲁木齐",("新疆维吾尔自治区博物馆","新疆博物馆"),(
    Source("自治区文旅厅：博物馆机构与联系方式","https://wlt.xinjiang.gov.cn/wlt/jgzn/202412/5dde59aa445a4fc0937af923da432b5b.shtml","2025-05-15","馆方办公电话及位置"),
),(
    "文旅厅公布博物馆办公联系方式。该页没有证明观众无台阶入口、展厅电梯和无障碍卫生间。",
),(
    "请向馆方咨询参观服务：具体停车落客点到入口的平层动线、各展厅电梯、厕所、轮椅租借与预约方式。",
),"0991-4533451（办公电话）","仅官方联系线索")

HAKKA=Evidence("hakka-museum","景点内部","中国客家博物馆","梅州",("中国客家博物馆","广东中国客家博物馆"),(
    Source("中国客家博物馆：官方预约服务","https://www.kjbwg.cn/zwgk/fw/yyfw/index.htm","2015-05-04发布；以当前公告为准","主馆预约及咨询电话"),
    Source("中国客家博物馆：暑期公告","https://www.kjbwg.cn/zwgk/gg/t20260709_1120.htm","2026-07-09","馆方最新公开服务联系渠道"),
),(
    "馆方公开主馆预约联系方式；当前所查页面不足以证明入口、电梯或无障碍卫生间。",
),(
    "向主馆确认下车至主入口的实际通行、展厅楼层电梯、轮椅转弯空间和卫生间，另核对当天预约及开馆公告。",
),"0753-2253668","仅官方联系线索")

HAMPTON=Evidence("urumqi-hampton-rail","住宿客房","乌鲁木齐高铁站希尔顿欢朋酒店","乌鲁木齐",("乌鲁木齐高铁站希尔顿欢朋酒店",),(
    Source("希尔顿该门店官网（英文FAQ）","https://www.hilton.com/en/hotels/urcuchx-hampton-urumqi-high-speed-railway-station/","页面未标发布日期","酒店公布客房无障碍设施；官网说明FAQ由物业提供、AI整理"),
    Source("希尔顿该门店住宿信息","https://www.hilton.com/en/hotels/urcuchx-hampton-urumqi-high-speed-railway-station/hotel-info/","页面未标发布日期","门店实际地址与客服"),

),(
    "门店公开地址为燕山街369号；官网列有行动无障碍客房，相关门净宽32英寸（约81.3厘米）、公共入口至客房通行、登记台和无障碍停车。",
),(
    "向这个确切门店确认所选入住日期有适用房型且可以保证安排，而不是只在预订备注里申请。",
    "核对无台阶淋浴、扶手、卫生间及床边转移空间、轮椅净宽是否合适；需落实具体客房至早餐/出口的全链路线。",
),"0991-3720888","酒店官网部分信息 · 非房量保证")

GARDEN=Evidence("urumqi-hgi-exhibition","住宿客房","乌鲁木齐会展中心希尔顿花园酒店","乌鲁木齐",("乌鲁木齐会展中心希尔顿花园酒店","乌鲁木齐国际会展中心希尔顿花园酒店"),(
    Source("希尔顿该门店官网FAQ","https://www.hilton.com/en/hotels/urcexgi-hilton-garden-inn-urumqi-exhibition-center/","页面未标发布日期","客房及公共区域无障碍设施，由物业提供、AI整理"),
    Source("希尔顿该门店住宿信息","https://www.hilton.com/en/hotels/urcexgi-hilton-garden-inn-urumqi-exhibition-center/hotel-info/","页面未标发布日期","具体门店及电话、无机场班车"),
),(
    "会展大道555号门店公开设行动无障碍客房，部分门净宽32英寸（约81.3厘米），入口、登记、餐厅及停车等显示相应设施。",
    "门店住宿信息未提供机场班车，不能把酒店设施视为机场至酒店可达。",
),(
    "确认具体房型及入住日期库存、浴室是否无台阶、转移空间及可达电梯；落实轮椅适配车辆及落客点。",
),"0991-3550999","酒店官网部分信息 · 非房量保证")

CATALOG=(NATIONAL,PALACE,XJ_MUSEUM,HAKKA,HAMPTON,GARDEN)

# Optional, explicitly selected travel requirements. They are questions to
# verify, not diagnoses, inferred needs or newly verified site facilities.
FOCUS={
    "step_free":("连续无台阶 / 坡道",(
        ("本地接驳","从实际下车点到入口、在不同地点之间是否始终无台阶？若有坡道，核对坡度、门槛和可替代通道。"),
        ("景点内部","从实际入口到所选展区及出口的连续路线是否有台阶、门槛或仅步梯可达？"),
    )),
    "mobility_device":("轮椅 / 助行器适配",(
        ("本地接驳","确认适配车辆、乘降方式及携带本人设备的要求；核对门净宽、转弯空间、扶手及实际落客点。"),
        ("景点内部","确认入口通道、转弯空间、可使用的辅具及借用库存；不得把借用轮椅当作本人设备适配保证。"),
    )),
    "toilet":("无障碍卫生间",(
        ("景点内部","核对实际参观路线沿途的无障碍卫生间位置、开放状态、扶手与转移空间。"),
        ("餐饮休息","确认餐厅/中途休息点有符合本人要求的卫生间，或附近有连续可达的替代地点。"),
    )),
    "lift":("电梯与跨楼层通行",(
        ("景点内部","核对所需楼层及当天实际开放电梯、轿厢门净宽；停运时可否从同层替代路线参观。"),
        ("住宿客房","由确切酒店确认公共入口至指定客房、早餐及出口的电梯与连续通行。"),
    )),
    "rest":("排队、坐席与独立休息",(
        ("景点内部","核对预约排队时是否有可以坐下等待的位置、可用休息区及需要事先联系的协助。"),
        ("餐饮休息","确认就餐座位、轮椅旁空间（如本人需要）、实际可独立休息的位置和时段。"),
    )),
    "communication":("听觉 / 视觉信息辅助",(
        ("景点内部","向场馆确认字幕、文字/语音导览、人工指引、预约及当日可用服务；按本人选择核对形式。"),
        ("本地接驳","确认必要的文字/语音到站信息、人工引导和路线变更通知是否可用。"),
    )),
    "station_help":("乘降与站内协助",(
        ("往返交通","向实际承运方核对去返各段协助的申请渠道、会合点、办理时限及接受结果；材料只交官方渠道。"),
        ("本地接驳","确认站内出入口、实际乘降、换乘与落客协助，区分站内和站外服务范围。"),
    )),
    "room":("适配客房 / 浴室",(
        ("住宿客房","向确切门店确认指定日期可保证的适配房型、门净宽、无台阶淋浴、扶手及床边/卫生间的转移空间。"),
    )),
}


def _focus(raw,rows):
    # Whitelist only known, unique selections; never echo arbitrary text or
    # store the selections in profile, the planning model or trip archive.
    values=raw if isinstance(raw,list) else []
    keys=list(dict.fromkeys(x for x in values if isinstance(x,str) and x in FOCUS))
    groups=[]
    for key in keys:
        label,checks=FOCUS[key];actions=[]
        for chain,ask in checks:
            matched=[r for r in rows if r["chain"]==chain]
            if not matched:
                continue
            # These are relevant contacts, *not* proof of this chosen condition.
            relevant=[r["name"] for r in matched if r["sources"]]
            actions.append(dict(chain=chain,ask=ask,reference_names=list(dict.fromkeys(relevant))))
        groups.append(dict(key=key,label=label,actions=actions,
                           note="" if actions else "本次未安排该环节（例如当日往返不含住宿）。如行程变化，应另行确认。"))
    return groups


def _city(value):
    return str(value or "").strip().removesuffix("市")


def _mode(value):
    text=str(value or "").lower()
    if any(x in text for x in ("flight","飞机","航空","航班")):return "flight"
    if any(x in text for x in ("high_speed","train","高铁","火车","铁路","动车")):return "train"
    return ""


def _missing(chain,name,*ask):
    return dict(chain=chain,name=name,status="缺少对应证据",known=[],ask=list(ask),sources=[],contact="",matched="未验证")


def _row(entry,matched):
    return dict(chain=entry.chain,name=entry.name,status=entry.status,known=list(entry.known),ask=list(entry.ask),
                sources=[{"title":s.title,"url":s.url,"published":s.published,"detail":s.detail,"checked":CHECKED} for s in entry.sources],
                contact=entry.contact,matched=matched)


def checklist(c=None):
    """Build a non-bookable evidence checklist, before any map/model/booking calls."""
    c=c or {};city=_city(c.get("city"));origin=_city(c.get("origin"));mode=_mode(c.get("transport_mode"))
    text=str(c.get("request") or c.get("idea") or "")+" "+str(c.get("must_do") or "")+" "+str(c.get("hotel_requirements") or "")
    from . import destinations
    targets=c.get("visit_targets") or destinations.extract(str(c.get("request") or c.get("idea") or ""),str(c.get("must_do") or ""),str(c.get("city") or ""))
    names=[str(t.get("name") or "") for t in targets if isinstance(t,dict) and t.get("kind")=="sight"]
    text+=" "+" ".join(names)
    try:days=max(1,int(c.get("days") or 1))
    except (ValueError,TypeError):days=1
    rows=[]
    local_only=bool(c.get("local_only")) or origin in ("","仅规划市内","已在当地") or city==origin
    if not local_only:
        if mode=="train":rows.append(_row(RAIL,"所选铁路方式"))
        elif mode=="flight":
            if "乌鲁木齐" in (city,origin):rows.append(_row(AIRPORT,"所选起终点机场线索"))
            rows.append(_missing("往返交通","实际航空公司及去返班次",
                        "向承运人核对登机/中转/机上辅具与卫生间限制，以及出发和到达机场的预约受理结果。"))
        else:rows.append(_missing("往返交通","尚未确认交通工具","先选实际铁路、航班或适配车辆，再核对双方运营方无障碍受理条件与日期。"))
    elif not city:rows.append(_missing("目的地","先填写目的地","明确城市和希望参观的地点，才能匹配确切官网资料。"))
    rows.append(_missing("本地接驳","落客点至入口、地点之间与返程接驳",
                "逐段确认适配车辆、轮椅上下车、无台阶落客点、连续平坦通路及备用安排；地图驾车/步行时间不是通行证明。"))
    sites=[e for e in CATALOG if e.city==city and e.chain=="景点内部"]
    def mentioned_positive(entry):
        return any(a in names for a in entry.aliases)
    def excluded(entry):
        return any(re.search(r"(?:不去|不要去|不想去|禁止去|不考虑|不要安排|不安排)\s*"+re.escape(a),text) for a in entry.aliases)
    matched=[e for e in sites if mentioned_positive(e)]
    chosen=matched or ([e for e in sites if not excluded(e)][:2] if not names and not str(c.get("must_do") or "").strip() else [])
    rows.extend(_row(e,"用户点名地点" if e in matched else "同城官网资料线索，未选定") for e in chosen)
    uncovered=[x for x in names if not any(x in e.aliases for e in matched)]
    if uncovered or not chosen:
        rows.append(_missing("景点内部","其他必去景点："+ "、".join(uncovered) if uncovered else "实际选定景点入口与展区",
                            "请联系指定景点运营方，核对无台阶入口、全程动线、厕所、电梯、开放区域及预约受理。"))
    rows.append(_missing("餐饮休息","实际餐厅与休息点",
                 "确认预约座位的无台阶入口、餐桌及转移空间，沿线可用无障碍卫生间和能够真正休息的地点。"))
    if days>1:
        hotels=[e for e in CATALOG if e.city==city and e.chain=="住宿客房"]
        # Avoid treating a substring as the exact branch (e.g. a different
        # railway-station hotel with an additional street name).
        specified=str(c.get("hotel_name") or c.get("hotel_requirements") or "").strip()
        matched_hotels=[e for e in hotels if specified in e.aliases and not excluded(e)]
        rows.extend(_row(e,"用户点名门店" if e in matched_hotels else "同城官网资料线索，未选定/未询价") for e in (matched_hotels or [e for e in hotels if not excluded(e)][:2]))
        regions=[str(x) for x in c.get("route_regions") or [] if _city(x)!=city]
        rows.append(_missing("住宿客房","指定日期的具体房型与完整动线",
                   "确认每晚可保证的适配房型、无台阶浴室/淋浴、扶手、床边空间和入口至客房/餐厅/出口的连续通行；目前没有完成实际房态确认。",
                   *(["若在这些沿线地区停宿，需另行逐店核对："+"、".join(dict.fromkeys(regions))+"。"] if regions else [])))
    rows.append(_missing("实际日期确认","完整链路尚未闭合",
                "对每段证据分别确认具体日期、实际订单和设施可用性；准备替代联系人与路线。请勿把部分公开设施当成当天保证。"))
    return {"city":city,"start_date":str(c.get("start_date") or "未确定"),"days":days,
            "checked_at":CHECKED,"release_allowed":False,
            "scope":"无障碍资料核对表 · 不是可执行行程、预订或现场通行保证",
            "focus_options":[{"key":k,"label":v[0]} for k,v in FOCUS.items()],
            "focus":_focus(c.get("accessibility_needs"),rows),"rows":rows}


def blocker(c=None):
    from .profile import accessibility_blocker
    report=checklist(c)
    refs=[row["name"] for row in report["rows"] if row["sources"]]
    links=[row["sources"][0]["url"] for row in report["rows"] if row["sources"]]
    return accessibility_blocker()+" 可先核对："+("、".join(refs[:4]) if refs else "所选场馆、当地接驳及酒店的准确官方信息")+"；完整核对链路见无障碍证据核对表。"+(" 官方入口："+links[0] if links else "")


def markdown(report):
    lines=["# "+report["scope"],f"目的地：{report['city'] or '未填写'}  |  计划日期：{report['start_date']}  |  {report['days']} 天",
           f"资料查阅：{report['checked_at']} · 不是出行日的设施可用性核验 · 当前不会放行全程无障碍行程。","不要求在随风上传身份证、病历或证明材料；如服务方有条件，请仅通过其官方入口办理。"]
    if report.get("focus"):
        lines.extend(["","## 我的本次核对重点（本人主动选择）",
                      "以下均是待本人逐项确认的行动，不表示设施已经核验。相关资料线索列在后方；下载到本机后，分享前请核对是否愿意公开所选条件。"])
        for group in report["focus"]:
            lines.append("### "+group["label"])
            if group["note"]:lines.append(group["note"])
            for action in group["actions"]:
                lines.append(f"- [ ] {action['chain']}：{action['ask']}")
                if action["reference_names"]:
                    lines.append("  - 相关资料线索（非该项证明）： "+"、".join(action["reference_names"]))
                else:
                    lines.append("  - 尚无对应资料；向实际服务方核对。")
    for row in report["rows"]:
        lines.extend(["",f"## {row['chain']} · {row['name']}",f"**{row['status']}** · {row['matched']}"])
        for item in row["known"]:lines.append("- 公开资料："+item)
        for item in row["ask"]:lines.append("- 需本人确认："+item)
        if row["contact"]:lines.append("联系："+row["contact"])
        for s in row["sources"]:lines.append(f"- [{s['title']}]({s['url']}) · {s['published']} · 查阅 {s['checked']}")
    return "\n".join(lines)
