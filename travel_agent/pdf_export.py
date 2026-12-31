"""行程单 PDF 导出：fpdf2 + 内嵌 Noto Sans SC（SIL OFL 1.1）。

为什么用 fpdf2 而不是 WeasyPrint / pdfkit：
- 纯 Python 依赖（Pillow / fonttools），不依赖系统级 libcairo / pango，
  Streamlit Community Cloud 的构建环境可以直接 pip 装上。
- 原生支持 TrueType / OpenType 子集化嵌入，8.3MB 的中文字体只会嵌入
  实际用到的字形，一份 3 天行程单 PDF 通常在 100KB 量级。
- 页眉页脚、分页、表格行不跨页这些排版能力都是内置的，不用起浏览器。

字体来源：Noto Sans SC Regular（notofonts/noto-cjk 的 SubsetOTF），
版权 © 2014-2021 Adobe，SIL Open Font License 1.1，允许随软件再分发，
许可证全文见同目录 OFL-NotoCJK.txt。
"""
from __future__ import annotations

import io
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import requests
from fpdf import FPDF
from fpdf.enums import TableBordersLayout
from fpdf.fonts import FontFace
from PIL import Image, ImageOps

from . import config, tools, zh_labels, journal, http_clients, place_sources

_logger = logging.getLogger("travel_agent.detail")

ASSET_DIR = Path(__file__).resolve().parent / "assets"
FONT_PATH = ASSET_DIR / "NotoSansSC-Regular.otf"
APP_NAME = "TRAVEL AGENT · AI 旅行规划师"

PHOTO_TIMEOUT = (5, 10)          # 连接 3s / 读取 8s：慢图不拖死整份 PDF
PHOTO_MAX_BYTES = 12 * 1024 * 1024
PHOTO_MAX_WIDTH = 2400
PHOTOS_PER_DAY = 3
PHOTO_WORKERS = 5

NAVY = (30, 41, 59)
ACCENT = (13, 116, 144)
GRAY = (100, 116, 139)
LIGHT = (241, 245, 249)
LINE = (226, 232, 240)


# --------------------------------------------------------------------------- #
# 文本 / 图片工具
# --------------------------------------------------------------------------- #
def _clean(value: Any) -> str:
    """去掉 emoji（非 BMP）与换行，避免字体缺字或表格串行。"""
    text = str(value or "")
    text = "".join(ch for ch in text if ord(ch) <= 0xFFFF)
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return re.sub(r"\s{2,}", " ", text).strip()


def _money(value: Any, free: str = "免费") -> str:
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount <= 0 and free:
        return free
    return f"¥{amount:,.0f}"


def _fit(pdf: FPDF, text: str, width: float) -> str:
    """按当前字号把文字截到宽度内，末尾补省略号。"""
    text = str(text or "")
    if pdf.get_string_width(text) <= width:
        return text
    ellipsis = "…"
    while text and pdf.get_string_width(text + ellipsis) > width:
        text = text[:-1]
    return (text + ellipsis) if text else ellipsis


_PHOTO_CACHE={}


def _photo_cache_file(url):
    from . import store
    return store.data_dir()/"photo_cache"/(hashlib.sha256(url.encode("utf-8")).hexdigest()+".jpg")


def _read_cached_photo(url):
    import time
    try:
        path=_photo_cache_file(url)
        if not path.is_file() or time.time()-path.stat().st_mtime>7*86400:return None
        data=path.read_bytes()
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
            if max(im.size)<900 or min(im.size)<360:return None
        return data
    except (OSError,ValueError):return None
    except Exception:return None


def _save_cached_photo(url,data):
    import tempfile,os
    try:
        path=_photo_cache_file(url);path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,suffix=".tmp") as handle:
            handle.write(data);name=handle.name
        os.replace(name,path)
    except OSError:pass


def _fetch_photo(url: str, aspect: float = 1.5) -> bytes | None:
    """服务端取高德图，超时 / 非图片 / 过大一律返回 None 走占位图。"""
    url = str(url or "")
    if url.startswith("data:image/jpeg;base64,") and len(url)<2_000_000:
        try:
            import base64
            data=base64.b64decode(url.split(",",1)[1],validate=True)
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
                if max(im.size)>=900 and min(im.size)>=360: return data
        except Exception: return None
        return None
    if not url.lower().startswith(("http://", "https://")):
        return None
    if url in _PHOTO_CACHE: return _PHOTO_CACHE[url]
    cached=_read_cached_photo(url)
    if cached:
        _PHOTO_CACHE[url]=cached
        return cached
    try:
        resp = http_clients.get(
            url,
            timeout=PHOTO_TIMEOUT,
            headers={"User-Agent": "Mozilla/5.0 (TravelAgent PDF)"},
            stream=True,
        )
        if resp.status_code != 200:
            return None
        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_content(64 * 1024):
            size += len(chunk)
            if size > PHOTO_MAX_BYTES:
                return None
            chunks.append(chunk)
    except requests.RequestException as exc:
        _logger.info("pdf_photo_failed %s %s", url, exc)
        return None
    try:
        image = Image.open(io.BytesIO(b"".join(chunks)))
        image.load()
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception:  # noqa: BLE001 - 坏图直接占位
        return None
    # No crop, no upscaling; tiny thumbnails cannot pass the publication gate.
    if max(image.size) < 900 or min(image.size) < 360:
        return None
    image.thumbnail((PHOTO_MAX_WIDTH, PHOTO_MAX_WIDTH), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=93, optimize=True)
    data=buffer.getvalue()
    if len(_PHOTO_CACHE)>=96: _PHOTO_CACHE.pop(next(iter(_PHOTO_CACHE)),None)
    _PHOTO_CACHE[url]=data
    _save_cached_photo(url,data)
    return data


def _collect_photos(days: list[dict[str, Any]]) -> dict[int, list[tuple[str, str]]]:
    """每天最多取 3 张景点实拍图，返回 {day_index: [(景点名, url)]}。"""
    picked: dict[int, list[tuple[str, str]]] = {}
    seen: set[str] = set()
    for index, day in enumerate(days):
        slots: list[tuple[str, str]] = []
        for item in day.get("items") or []:
            if item.get("type") != "attraction":
                continue
            for url in item.get("photos") or []:
                url = str(url or "")
                if not url or url in seen:
                    continue
                seen.add(url)
                slots.append((_clean(item.get("name")), url))
                break
            if len(slots) >= PHOTOS_PER_DAY:
                break
        if slots:
            picked[index] = slots
    return picked


# --------------------------------------------------------------------------- #
# Private Travel Journal · editorial pagination
# --------------------------------------------------------------------------- #
PAPER = (250,247,240)
CREAM = (234,229,218)
INK = (35,43,38)
MUTED = (104,105,95)
RUST = (162,68,49)
OLIVE = (77,102,83)
RULE = (221,214,200)
WHITE = (255,255,255)
PHOTO_ASPECT = 2.55


class _ItineraryPDF(FPDF):
    def __init__(self, title: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = title
        self.set_margins(16, 20, 16)
        self.set_auto_page_break(auto=True, margin=19)
        self.alias_nb_pages()
        self.add_font("noto", "", str(FONT_PATH))
        self.set_font("noto", size=10)
        self.set_title(title)
        self.set_author(journal.BRAND)

    def header(self):
        self.set_fill_color(*PAPER)
        self.rect(0, 0, self.w, self.h, "F")
        self.set_xy(self.l_margin, 7)
        self.set_font("Times", style="B", size=9)
        self.set_text_color(*RUST)
        self.cell(self.epw*.52, 5, "SUIFENG   /   TRAVEL JOURNAL")
        self.set_font("noto", size=8)
        self.set_text_color(*MUTED)
        self.cell(self.epw*.48, 5, _fit(self, self.doc_title, self.epw*.48), align="R")
        self.set_draw_color(*RULE)
        self.set_line_width(.3)
        self.line(self.l_margin, 15, self.w-self.r_margin,15)
        self.set_xy(self.l_margin, 21)

    def footer(self):
        self.set_draw_color(*RULE)
        self.set_line_width(.25)
        self.line(self.l_margin, self.h-15, self.w-self.r_margin,self.h-15)
        self.set_y(-13)
        self.set_font("noto", size=7.5)
        self.set_text_color(*MUTED)
        self.cell(self.epw*.76, 6, "随风 · PRIVATE TRAVEL JOURNAL")
        self.set_font("Times", size=10)
        self.cell(self.epw*.24,6,f"{self.page_no():02d}   /   {{nb}}",align="R")


def _text(pdf, value, size=10, color=INK, height=None, x=None, width=None):
    pdf.set_font("noto",size=size)
    pdf.set_text_color(*color)
    if x is not None:
        pdf.set_x(x)
    else:
        pdf.set_x(pdf.l_margin)
    pdf.multi_cell(width or 0, height or max(4.2,size*.43), _clean(value),
                   new_x="LMARGIN",new_y="NEXT")


def _kicker(pdf, value):
    pdf.set_font("Times",style="B",size=10)
    pdf.set_text_color(*RUST)
    pdf.set_x(pdf.l_margin)
    pdf.cell(0,6,value,new_x="LMARGIN",new_y="NEXT")


def _rule(pdf):
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(.25)
    pdf.line(pdf.l_margin,pdf.get_y(),pdf.w-pdf.r_margin,pdf.get_y())
    pdf.ln(2)


def _photo_block(pdf, featured, *, height=68):
    if not featured or not featured[1]:
        return
    name, photo = featured
    with Image.open(io.BytesIO(photo)) as im:
        w,h=im.size
    scale=min(pdf.epw/w,height/h)
    dw,dh=w*scale,h*scale
    if pdf.will_page_break(dh+9):
        pdf.add_page()
    y=pdf.get_y()
    pdf.image(io.BytesIO(photo),x=pdf.l_margin+(pdf.epw-dw)/2,y=y,w=dw,h=dh)
    pdf.set_y(y+dh+1)
    _text(pdf,name,8,MUTED,4.5)
    pdf.ln(1)

def _section(pdf, kicker, title, subtitle=""):
    if not pdf.page_no() or pdf.will_page_break(44): pdf.add_page()
    else: pdf.ln(6)
    _kicker(pdf,kicker)
    _text(pdf,title,28,INK,13)
    if subtitle:
        _text(pdf,subtitle,10,MUTED,5.8)
    pdf.ln(3)
    _rule(pdf)


def _record(pdf, left, title, detail="", price=None, photo=None, compact=False):
    """A split timeline / ledger row with measured wrapping and natural page breaks."""
    x=pdf.l_margin
    right=x+36
    width=pdf.epw-36
    pw=ph=0
    photo_w,photo_h=(62,36) if compact else (68,52)
    if photo:
        with Image.open(io.BytesIO(photo[1])) as im:
            iw,ih=im.size
        scale=min(photo_w/iw,photo_h/ih)
        pw,ph=iw*scale,ih*scale
        width-=photo_w+4
    pdf.set_font("noto",size=13)
    title_lines=pdf.multi_cell(width,6.7,_clean(title),dry_run=True,output="LINES")
    pdf.set_font("noto",size=9)
    detail_lines=pdf.multi_cell(width,4.7,_clean(detail),dry_run=True,output="LINES") if detail else []
    need=max(12,ph+1,6.7*max(1,len(title_lines))+4.7*len(detail_lines)+(5.3 if price else 0))+5
    if pdf.will_page_break(min(need,90)):
        pdf.add_page()
    y=pdf.get_y()
    _text(pdf,left,9,OLIVE,5,x,width=32)
    ly=pdf.get_y()
    pdf.set_xy(right,y)
    _text(pdf,title,13,INK,6.7,right,width)
    if detail:
        _text(pdf,detail,9,MUTED,4.7,right,width)
    if price:
        _text(pdf,price,9,RUST if "待核实" in price else OLIVE,5.3,right,width)
    text_end=pdf.get_y()
    if photo:
        pdf.image(io.BytesIO(photo[1]),x=pdf.w-pdf.r_margin-photo_w+(photo_w-pw)/2,y=y,w=pw,h=ph)
    pdf.set_y(max(ly,text_end,y+ph)+3)
    _rule(pdf)


def _cover(pdf, result, v, feature):
    pdf.add_page()
    _kicker(pdf,"PRIVATE EDITION    /    VOL. 01")
    _text(pdf,v["city"].removesuffix("市"),39,INK,17)
    _text(pdf,f'{v["count"] or 1} 天 · 私人旅行杂志',21,RUST,10)
    _text(pdf, "  /  ".join(filter(None,(v["start"],str(v["people"])+" 人同行",v["pace"]))),10,MUTED,5.5)
    pdf.ln(6)
    if feature: _photo_block(pdf,feature,height=135)
    _kicker(pdf,"THE JOURNEY")
    if v['issues'] or v['pending']: _text(pdf,'内部草稿 · 非成稿',11,RUST,6)
    if v["origin"]:
        _text(pdf,f'{v["origin"]} → {v["city"]}',10,MUTED,5)
    _text(pdf,v["summary"][:150]+("…" if len(v["summary"])>150 else "") if v["summary"] else "时间、地点、住宿与费用集中在这本专属手册。途中有变时，以调整后的最新行程为准。",11,INK,5.8)
    pdf.ln(5)
    _rule(pdf)
    _text(pdf,f'旅行预算 {journal.money(v["total"])}   /   上限 {journal.money(v["cap"])}',17,INK,8)
    if v["pending"] or v["total"]>v["cap"]>0: _text(pdf,journal.budget_caption(v),10,RUST,5.2)
    _text(pdf,"01 每日行程    02 住宿    03 费用手账    04 出发攻略",9,MUTED,5)
    if v["cap"] and v["total"]<=v["cap"]:
        _text(pdf,"预算余量 "+journal.money(v["cap"]-v["total"])+" · 全程费用分项见手账",10,OLIVE,5)
    target_names=list(dict.fromkeys(t.get("name") for t in (result.get("constraints") or {}).get("visit_targets") or [] if t.get("name")))
    if target_names:_text(pdf,"特别去处  /  "+" · ".join(target_names),10,INK,5.5)


def _chapter(pdf, day, index, photos):
    items=day.get("items") or []
    choices=[(row,photos[(index-1,row)]) for row,it in enumerate(items) if (index-1,row) in photos]
    hero=min(choices,key=lambda x:(items[x[0]].get("type")!="attraction",x[0])) if choices else None
    # Each day opens its own spread; never orphan a new day under yesterday.
    pdf.add_page()
    _section(pdf,f"DAY {index:02d}  /  THE ROUTE",
             journal.day_title(day),
             f'第 {index} 天 · {journal.text(day.get("date"),"日期待定")}'+(" · "+journal.weather(day) if journal.weather(day)!="天气待核实" else ""))
    count=sum(not journal.accounting(it) for it in items)
    hero_height=112 if count<=2 else 85 if count==3 else 52 if count==4 else 42
    if hero:_photo_block(pdf,hero[1],height=hero_height)
    _kicker(pdf,"YOUR TIMELINE")
    for row,item in enumerate(day.get("items") or []):
        if journal.accounting(item):
            continue # All accounting entries remain in the separate expense ledger.
        kind=zh_labels.item_type(item.get("type"))
        detail=journal.item_notes(item,include_price=False)
        if item.get("photo_credit"): detail += " · 图片："+str(item["photo_credit"])
        mode=zh_labels.transport(item.get("transport"))
        if mode and mode!="无需移动":
            detail=mode+(" · "+detail if detail else "")
        photo=None if hero and row==hero[0] else photos.get((index-1,row))
        _record(pdf,journal.span(item)+"\n"+kind,journal.text(item.get("name"),"未命名地点"),detail,photo=photo,compact=count>=4)


def _lodging(pdf,v):
    _section(pdf,"02   /   STAYS","住宿","逐晚核对入住、地点与房费；规划建议不等于完成预订。")
    groups={};missing=[]
    for day in v["days"]:
        hotels=[it for it in day.get("items") or [] if it.get("type") in ("hotel","accommodation")]
        for it in hotels:groups.setdefault(_venue_key(it),[]).append((day,it))
        if not hotels and int(day.get("day") or 0)<len(v["days"]):missing.append(day)
    for stays in groups.values():
        first=stays[0][1];dates="、".join(str(d.get("date") or "")[5:] for d,_ in stays)
        detail=journal.text(first.get("address"))+" · "+" / ".join(f"{str(d.get('date') or '')[5:]} {journal.price(it)}" for d,it in stays)
        total=sum(journal.number(it.get("cost")) or 0 for _,it in stays)
        _record(pdf,f"{len(stays)} 晚\n{dates}",journal.text(first.get("name"),"住宿待定"),detail,journal.money(total))
    for day in missing:_record(pdf,journal.text(day.get("date")),"住宿待确认","该晚没有住宿条目。","房费待核实")
    if not groups and len(v["days"])<=1:_text(pdf,"当日往返，无住宿安排。",11,MUTED)


def _ledger(pdf,v):
    _section(pdf,"03   /   TRAVEL EXPENSES","费用手账","费用与行程分开阅读；已计价小计不是最终消费。")
    _text(pdf,journal.money(v["total"]),32,INK,15)
    _text(pdf,f'预算上限 {journal.money(v["cap"])} · {journal.budget_caption(v)}',11,RUST if v["pending"] else MUTED)
    if v["cap"]:
        y=pdf.get_y()+3;pdf.set_fill_color(*CREAM);pdf.rect(pdf.l_margin,y,pdf.epw,3,"F")
        pdf.set_fill_color(*(RUST if v["total"]>v["cap"] else OLIVE))
        pdf.rect(pdf.l_margin,y,pdf.epw*min(1,max(0,v["total"]/v["cap"])),3,"F")
        pdf.set_y(y+7)
    for category, amount in v["budget"].get("breakdown",{}).items():
        _record(pdf,"分类",zh_labels.budget_item(category),"",journal.money(amount))
    for day in v["days"]:
        costs=[it for it in day.get("items") or [] if it.get("type") in ("attraction","food","meal","hotel","accommodation","transport")]
        day_total=tools.summarize_cost({"days":[day]}).get("total",0)
        notes="；".join(f"{journal.text(it.get('name'))} {journal.price(it)}" for it in costs)
        _record(pdf,f'第 {day.get("day")} 天',journal.money(day_total),notes)
    if v["budget"].get("route_note"):
        _text(pdf,v["budget"]["route_note"],9,MUTED)


def _guide(pdf,result,v):
    _section(pdf,"04   /   BEFORE YOU GO","出发攻略","先确认关键条件，再安心出发。")
    if v["issues"]:
        _kicker(pdf,"NEEDS YOUR ATTENTION")
        for i,issue in enumerate(v["issues"],1):
            _record(pdf,f"{i:02d}","待调整 / 待核实",issue)
    if v["tips"]:
        _kicker(pdf,"TRAVEL NOTES")
        for i,tip in enumerate(v["tips"],1):
            _record(pdf,f"{i:02d}","行前提示",tip)
    else:
        _record(pdf,"01","出发准备","保存离线手册及购票订单，出发日查看天气预报。")
    for entry in result.get("guide_tips") or []:
        if isinstance(entry,dict):
            _record(pdf,"攻略",journal.text(entry.get("title") or entry.get("category"),"旅行提示"),journal.text(entry.get("text") or entry.get("body") or entry.get("note")))
        elif entry:
            _text(pdf,entry,10,MUTED)
    credits={}
    for day in v["days"]:
        for item in day.get("items") or []:
            if item.get("photo_source") and item.get("photo_credit"):
                credits[item["photo_source"]]=(item.get("name"),item["photo_credit"])
    if credits:
        _kicker(pdf,"PHOTO CREDITS")
        for url,(name,credit) in credits.items():
            _text(pdf,f"{name} · {credit} · {url}",8,MUTED,4.2)
    bookings={}
    for day in v["days"]:
        for it in day.get("items") or []:
            for key,label in (("price_url","价格／购票"),("schedule_url","航班时刻")):
                url=journal.image_url(it.get(key))
                if url and url not in bookings:bookings[url]=(journal.text(it.get("name")),label)
    if bookings:
        _kicker(pdf,"BOOK & PLAN")
        for url,(name,label) in bookings.items():
            pdf.set_font("noto",size=9);pdf.set_text_color(*RUST);pdf.set_x(pdf.l_margin)
            pdf.cell(0,5,_fit(pdf,name+" · "+label,pdf.epw),link=url,new_x="LMARGIN",new_y="NEXT")
    maps=result.get("map_sources") or []
    if maps:
        _text(pdf,"地点与路线来源："+ " / ".join(str(s) for s in maps),9,MUTED)
    if "osm" in maps and not result.get("example"):
        _text(pdf,"地点数据 © OpenStreetMap contributors (openstreetmap.org/copyright)；估算路线与价格非实时承诺。",8,MUTED)


def fetch_journal_photos(days):
    """Fetch only the chosen editorial photographs, with bounded parallelism.
    Returns {day_index: (actual POI name, JPEG bytes or None)}; no fabricated photos.
    """
    jobs=[(n,name,url) for n,d in enumerate(days) for name,url in journal.day_photos(d,2)]
    out={}
    if jobs:
        with ThreadPoolExecutor(max_workers=min(PHOTO_WORKERS,len(jobs))) as pool:
            images=pool.map(lambda t:_fetch_photo(t[2],PHOTO_ASPECT),jobs)
            for (n,name,_),data in zip(jobs,images):
                if data and n not in out:
                    out[n]=(name,data)
    return out


def _venue_key(item):
    return (str(item.get("name") or "").strip().casefold(), item.get("lng"), item.get("lat"))

def photo_locations(days):
    seen=set()
    for n, day in enumerate(days):
        for i,item in enumerate(day.get("items") or []):
            if item.get("type") not in ("attraction","food","meal","restaurant","hotel","accommodation"):
                continue
            key=_venue_key(item)
            if key not in seen:
                seen.add(key)
                yield n,i,item

def _photo_signature(data):
    with Image.open(io.BytesIO(data)) as im:
        small=im.convert("L").resize((9,8),Image.Resampling.LANCZOS)
        px=list(small.getdata())
    return sum((px[y*9+x]>px[y*9+x+1])<<(y*8+x) for y in range(8) for x in range(8))

def _find_photo_candidates(item, city):
    urls=list(dict.fromkeys(journal.image_url(u) for u in item.get("photos") or [] if journal.image_url(u)))
    name=item.get("name")
    lng,lat=item.get("lng"),item.get("lat")
    if not name or lng is None or lat is None or not city:
        return urls
    try:
        result=tools.search_poi(item.get("query_city") or city,name,3,center=(lng,lat),exact_search=True)
        for p in result.get("pois") or []:
            if str(p.get("name") or "").strip().casefold()!=str(name).strip().casefold(): continue
            if tools.haversine_m(lng,lat,p["lng"],p["lat"])>500: continue
            urls.extend(journal.image_url(u) for u in p.get("photos") or [] if journal.image_url(u))
    except Exception:
        pass
    return list(dict.fromkeys(urls))

def fetch_place_photos(days, city="", *, enrich=False):
    """One full-frame source photo per unique venue; reject duplicate pixels/near duplicates."""
    if enrich:
        for day in days:
            for it in day.get("items") or []:
                it["journal_photo"]=""
                it["photo_checked"]=True
    locations=list(photo_locations(days))
    def gather(loc):
        n,i,it=loc
        urls=[journal.image_url(u) for u in it.get("photos") or [] if journal.image_url(u)]
        def first(xs):
            for url in xs:
                data=_fetch_photo(url)
                if data: return [(url,data)]
            return []
        verified=place_sources.image(it,city)
        # Use the source-cited local photo if available; no unnecessary map image download.
        if verified:
            u,meta=verified
            data=_fetch_photo(u)
            if data:
                if enrich: it["photo_credit"]=meta["credit"];it["photo_source"]=meta["photo_url"]
                return [(u,data)]
        found=first(urls[:4])
        if not found and enrich:
            urls=_find_photo_candidates(it,city)
            found=first(urls[:8])
        return found
    with ThreadPoolExecutor(max_workers=6) as pool:
        choices=list(pool.map(gather,locations))
    out={}; signatures=[]; missing=[]
    for (n,i,it),options in zip(locations,choices):
        for url,data in options:
            sig=_photo_signature(data)
            if any((sig^existing).bit_count()<=5 for existing in signatures): continue
            signatures.append(sig)
            out[n,i]=(it["name"],data)
            if enrich: it["photos"]=[url]; it["journal_photo"]=url
            break
        else:
            # Try remaining same-venue URLs if the preferred image duplicated another site.
            found=False
            if options:
                alt=[journal.image_url(u) for u in it.get("photos") or []]
                for url in alt:
                    if not url or url==options[0][0]: continue
                    data=_fetch_photo(url)
                    if not data: continue
                    sig=_photo_signature(data)
                    if any((sig^existing).bit_count()<=5 for existing in signatures): continue
                    out[n,i]=(it["name"],data); signatures.append(sig); found=True
                    if enrich: it["photos"]=[url]; it["journal_photo"]=url
                    break
            if not found: missing.append(it["name"])
    return out,missing

def build_itinerary_pdf(result: dict[str,Any], *, strict=False) -> bytes:
    """Compact continuous magazine, one image per distinct visited location."""
    v=journal.overview(result)
    if strict:
        journal.require_release(result)
    photos,missing=fetch_place_photos(v["days"],v["city"])
    if strict and missing:
        raise journal.ReleaseError("图片清晰度或完整性未通过："+ "、".join(missing))
    pdf=_ItineraryPDF(v["city"]+" · 私人旅行杂志")
    cover=place_sources.editorial_cover(result)
    feature=None
    if cover:
        sig=_photo_signature(cover[1])
        if not any((sig^_photo_signature(row[1])).bit_count()<=5 for row in photos.values()):feature=cover[:2]
    _cover(pdf,result,v,feature)
    for n,d in enumerate(v["days"]):
        _chapter(pdf,d,n+1,photos)
    pdf.add_page()
    _lodging(pdf,v)
    _ledger(pdf,v)
    _guide(pdf,result,v)
    if feature and cover:
        _text(pdf,"封面实景来源："+cover[2]+" · https://creativecommons.org/licenses/by-sa/4.0/",8,MUTED,4.2)
    return bytes(pdf.output())
