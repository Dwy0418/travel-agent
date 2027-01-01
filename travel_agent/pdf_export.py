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
from datetime import date, timedelta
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
# Noto Serif SC Medium is an OFL 1.1 static instance (wght=500), subset to
# common Chinese and Latin typography; uncommon glyphs fall back to Noto Sans SC.
SERIF_PATH = ASSET_DIR / "NotoSerifSC-Medium.ttf"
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
# A heritage travel-house palette: warm paper, ink pine, antique brass.
PAPER = (249,247,241)
CREAM = (235,231,220)
INK = (27,45,39)
MUTED = (81,89,82)
RUST = (128,94,57)  # accessible bronze for small-print links
OLIVE = (48,75,63)
RULE = (216,210,195)
WHITE = (255,255,255)
PINE = (25,49,42)
GOLD = (190,161,112)
LIGHT_GOLD = (222,202,163)
IVORY = (248,244,232)
PHOTO_ASPECT = 2.55


class _ItineraryPDF(FPDF):
    def __init__(self, title: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = title
        self.set_margins(16, 20, 16)
        self.set_auto_page_break(auto=True, margin=19)
        self.alias_nb_pages()
        self.add_font("noto", "", str(FONT_PATH))
        self.add_font("serif", "", str(SERIF_PATH))
        self.set_fallback_fonts(["noto"],exact_match=False)
        self.set_font("noto", size=10)
        self.set_title(title)
        self.set_author(journal.BRAND)

    def header(self):
        self.set_fill_color(*(PINE if self.page_no()==1 else PAPER))
        self.rect(0,0,self.w,self.h,"F")
        if self.page_no()==1:
            self.set_xy(self.l_margin,18)
            return
        x=self.l_margin
        self.set_xy(x,7)
        self.set_font("serif",size=12);self.set_text_color(*INK)
        self.cell(21,6,"随 风")
        self.set_font("Times",size=8);self.set_text_color(*RUST)
        self.set_char_spacing(.7)
        self.cell(80,6,"SUIFENG  /  PRIVATE COLLECTION")
        self.set_char_spacing(0)
        self.set_font("noto",size=8);self.set_text_color(*MUTED)
        self.cell(self.epw-101,6,_fit(self,self.doc_title,self.epw-101),align="R")
        self.set_draw_color(*RULE);self.set_line_width(.24)
        self.line(x,15,self.w-self.r_margin,15)
        self.set_draw_color(*GOLD);self.set_line_width(.55)
        self.line(x,15,x+22,15)
        self.set_xy(x,20)

    def footer(self):
        if self.page_no()==1:return
        self.set_draw_color(*RULE);self.set_line_width(.22)
        self.line(self.l_margin,self.h-15,self.w-self.r_margin,self.h-15)
        self.set_y(-13)
        self.set_font("Times",size=8);self.set_text_color(*RUST)
        self.set_char_spacing(.55)
        self.cell(self.epw*.76,6,"S U I F E N G   /   PRIVATE JOURNEY")
        self.set_char_spacing(0)
        self.set_font("Times",size=11);self.set_text_color(*INK)
        self.cell(self.epw*.24,6,f"{self.page_no():02d}  /  {{nb}}",align="R")



def _text(pdf, value, size=10, color=INK, height=None, x=None, width=None, link=None, family="noto"):
    pdf.set_font(family,size=size)
    pdf.set_text_color(*color)
    if x is not None:
        pdf.set_x(x)
    else:
        pdf.set_x(pdf.l_margin)
    pdf.multi_cell(width or 0, height or max(4.2,size*.43), _clean(value),
                   align="L",link=link,new_x="LMARGIN",new_y="NEXT")


def _kicker(pdf, value):
    pdf.set_font("Times",size=9)
    pdf.set_text_color(*RUST)
    pdf.set_x(pdf.l_margin)
    pdf.set_char_spacing(.65)
    pdf.cell(0,6,value,new_x="LMARGIN",new_y="NEXT")
    pdf.set_char_spacing(0)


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

def _section(pdf, kicker, title, subtitle="", compact=False):
    if not pdf.page_no() or pdf.will_page_break(38 if compact else 44): pdf.add_page()
    else: pdf.ln(2 if compact else 6)
    _kicker(pdf,kicker)
    _text(pdf,title,23 if compact else 28,INK,10 if compact else 13,family="serif")
    if subtitle:
        _text(pdf,subtitle,9 if compact else 10,MUTED,4.6 if compact else 5.8)
    pdf.ln(1 if compact else 3)
    _rule(pdf)


def _record(pdf, left, title, detail="", price=None, photo=None, compact=False, links=()):
    """Measured, left-aligned rows. Time, content and photos share a stable grid."""
    x=pdf.l_margin
    right=x+32
    width=pdf.epw-32
    pw=ph=0
    photo_w,photo_h=(57,34) if compact else (66,45)
    if photo:
        with Image.open(io.BytesIO(photo[1])) as im:
            iw,ih=im.size
        scale=min(photo_w/iw,photo_h/ih)
        pw,ph=iw*scale,ih*scale
        width-=photo_w+5
    pdf.set_font("serif",size=12)
    title_lines=pdf.multi_cell(width,6.1,_clean(title),align="L",dry_run=True,output="LINES")
    pdf.set_font("noto",size=9)
    detail_lines=pdf.multi_cell(width,4.55,_clean(detail),align="L",dry_run=True,output="LINES") if detail else []
    need=max(12,photo_h if photo else 0,6.1*max(1,len(title_lines))+4.55*len(detail_lines)+(5 if price else 0)+(5.2 if links else 0))+4
    if pdf.will_page_break(min(need,pdf.h-44)):
        pdf.add_page()
    y=pdf.get_y()
    # Keep the category on its own line, rather than collapsing the time and type.
    for n,part in enumerate(str(left).splitlines()):
        _text(pdf,part,10 if n==0 else 8,INK if n==0 else RUST,4.8,x,width=29,family="serif" if n==0 else "noto")
    ly=pdf.get_y()
    pdf.set_fill_color(*GOLD);pdf.ellipse(right-3.4,y+1.8,1.4,1.4,"F")
    pdf.set_xy(right,y)
    _text(pdf,title,12,INK,6.1,right,width,family="serif")
    if detail:
        _text(pdf,detail,9,MUTED,4.55,right,width)
    if price:
        _text(pdf,price,9,RUST if "待核实" in price else OLIVE,5,right,width)
    if links:
        link_y=pdf.get_y()
        pdf.set_font("noto",size=8); pdf.set_text_color(*RUST)
        pdf.set_xy(right,link_y)
        for label,url in links:
            w=pdf.get_string_width(label)+5
            pdf.cell(w,5.2,label,link=url,new_x="RIGHT",new_y="TOP")
        pdf.set_y(link_y+5.2)
    text_end=pdf.get_y()
    if photo:
        # Fit the entire original; right edges align even for portrait photos.
        # Natural image proportions, no bulky grey matte.
        image_x=pdf.w-pdf.r_margin-pw; image_y=y+(photo_h-ph)/2
        pdf.image(io.BytesIO(photo[1]),x=image_x,y=image_y,w=pw,h=ph)
        pdf.set_draw_color(*RULE);pdf.set_line_width(.2);pdf.rect(image_x,image_y,pw,ph)
    pdf.set_y(max(ly,text_end,y+(photo_h if photo else 0))+2)
    _rule(pdf)


def _item_links(item, seen):
    links=[]
    kind=str(item.get("type") or "")
    price_label=("房价参考" if kind in ("hotel","accommodation") else
                 "购票参考" if kind=="transport" else "门票信息" if kind=="attraction" else "费用来源")
    for key,label in (("price_url",price_label),("schedule_url","航班时刻")):
        url=journal.image_url(item.get(key))
        if url and url.startswith(("https://","http://")) and url not in seen:
            seen.add(url);links.append((label,url))
    return links


def _day_intro(pdf, day, hero, items, height):
    """Asymmetric full-frame photography and a pine-green concierge panel."""
    y=pdf.get_y();x=pdf.l_margin
    frame_w=pdf.epw*(.60 if len(items)<=3 else .54)
    name,data=hero
    with Image.open(io.BytesIO(data)) as im: iw,ih=im.size
    height=min(height,frame_w*ih/iw) if len(items)<=3 else height
    scale=min(frame_w/iw,height/ih)
    pw,ph=iw*scale,ih*scale
    # Make the photo itself the left column; use the remaining width purposefully.
    pdf.image(io.BytesIO(data),x=x,y=y+(height-ph)/2,w=pw,h=ph)
    panel_x=x+pw+3;panel_w=pdf.epw-pw-3
    pdf.set_fill_color(*PINE);pdf.rect(panel_x,y,panel_w,height,"F")
    pdf.set_draw_color(*GOLD);pdf.set_line_width(.35)
    pdf.line(panel_x+6,y+5,panel_x+20,y+5)
    tx=panel_x+5;tw=panel_w-10
    start=next((str(i.get("start")) for i in items if i.get("start")),"")
    end=next((str(i.get("end")) for i in reversed(items) if i.get("end")),"")
    mins=sum(journal.number(i.get("route_minutes")) or 0 for i in items)
    driving_km=sum((journal.number((i.get("route") or {}).get("driving_distance_m")) or 0) if (i.get("route") or {}).get("scenic_shuttle") else (journal.number((i.get("route") or {}).get("distance_m")) or 0) if (i.get("route") or {}).get("self_drive") else 0 for i in items)/1000
    split=bool(mins and tw>=91)
    left_w=tw*.65 if split else tw
    pdf.set_xy(tx,y+6)
    _text(pdf,"今日节奏  /  AT A GLANCE",8,LIGHT_GOLD,4.5,tx,left_w)
    if start and end:
        size=20
        pdf.set_font("serif",size=size)
        while size>13 and pdf.get_string_width(f"{start}–{end}")>left_w-2:
            size-=1;pdf.set_font("serif",size=size)
        _text(pdf,f"{start}–{end}",size,IVORY,9,tx,left_w,family="serif")
    categories=[]
    for kinds,label in ((("attraction",),"景点"),(("food","meal","restaurant"),"餐饮"),(("hotel","accommodation"),"住宿"),(("transport",),"交通")):
        n=sum(i.get("type") in kinds for i in items)
        if n: categories.append(f"{n} {label}")
    if categories:_text(pdf,"  ·  ".join(categories),9,IVORY,4.5,tx,left_w)
    if mins and not split:_text(pdf,f"已规划接驳约 {int(mins)} 分钟",8.5,LIGHT_GOLD,4.3,tx,left_w)
    if driving_km:_text(pdf,f"自驾约 {driving_km:.0f} 公里",8.5,LIGHT_GOLD,4.3,tx,left_w)
    first_route=(items[0].get("route") or {}) if items else {}
    if first_route.get("depart_at"):_text(pdf,"首段建议出发 "+str(first_route["depart_at"]),8.5,LIGHT_GOLD,4.3,tx,left_w)
    left_end=pdf.get_y()
    if split:
        sx=tx+left_w+2;sw=tw-left_w-2
        pdf.set_draw_color(*GOLD);pdf.set_line_width(.17);pdf.line(sx-2,y+7,sx-2,y+height-6)
        pdf.set_xy(sx,y+7)
        _text(pdf,"预计接驳",8,LIGHT_GOLD,4.5,sx,sw)
        _text(pdf,str(int(mins)),23,IVORY,11,sx,sw,family="serif")
        _text(pdf,"分钟  /  MIN",8,LIGHT_GOLD,4.5,sx,sw)
        pdf.set_y(max(left_end,pdf.get_y()))
    weather=journal.weather(day)
    panel_end=pdf.get_y()
    pdf.set_xy(x,y+height+1)
    _text(pdf,name,8,MUTED,4.2,x,pw)
    if weather and weather!="天气待核实":
        _text(pdf,weather,8,MUTED,4.2,x,pdf.epw)
    pdf.set_y(max(pdf.get_y(),panel_end)+2)


def _cover(pdf,result,v,feature):
    pdf.add_page()
    x=pdf.l_margin;w=pdf.epw
    # Individually tailored book jacket with hairline brass keyline.
    pdf.set_draw_color(*GOLD);pdf.set_line_width(.28);pdf.rect(9,9,pdf.w-18,pdf.h-18)
    pdf.set_xy(x,17)
    _text(pdf,"随 风",18,IVORY,10,x,w*.48,family="serif")
    pdf.set_xy(x+w*.54,18);pdf.set_font("Times",size=9);pdf.set_text_color(*LIGHT_GOLD)
    pdf.set_char_spacing(.65);pdf.cell(w*.46,6,"PRIVATE COLLECTION",align="R")
    pdf.set_char_spacing(0)
    pdf.set_draw_color(*GOLD);pdf.line(x,30,x+w,30)
    pdf.set_xy(x,35)
    _text(pdf,"私人旅行档案",11,LIGHT_GOLD,6,x,w,family="serif")
    city="北疆自驾环线" if (result.get("constraints") or {}).get("local_self_drive") and "北疆" in (result.get("constraints") or {}).get("request","") else v["city"].removesuffix("市")
    size=42
    pdf.set_font("serif",size=size)
    while size>24 and pdf.get_string_width(city)>w-3:
        size-=1;pdf.set_font("serif",size=size)
    _text(pdf,city,size,IVORY,max(16,size*.46),x,w,family="serif")
    targets=list(dict.fromkeys(t.get("name") for t in (result.get("constraints") or {}).get("visit_targets") or [] if t.get("name")))
    route=f'{v["origin"]} → {v["city"]}' if v["origin"] else v["city"]
    _text(pdf,route+("   /   "+" · ".join(targets) if targets else ""),10,LIGHT_GOLD,5.5,x,w)
    pdf.ln(4)
    if feature:
        name,data=feature
        with Image.open(io.BytesIO(data)) as im:iw,ih=im.size
        max_h=min(130,218-pdf.get_y())
        scale=min(w/iw,max_h/ih)
        pw,ph=iw*scale,ih*scale
        y=pdf.get_y();ix=x+(w-pw)/2
        pdf.image(io.BytesIO(data),x=ix,y=y,w=pw,h=ph)
        pdf.set_draw_color(*GOLD);pdf.set_line_width(.24);pdf.rect(ix,y,pw,ph)
        pdf.set_y(y+ph+1)
        _text(pdf,name,7.5,LIGHT_GOLD,4.2,x,w)
    else:
        # An honest typographic cover for destinations without separate editorial photography.
        y=pdf.get_y();pdf.set_draw_color(*GOLD);pdf.line(x,y,x+w,y);pdf.ln(5)
        _text(pdf,"行程一览",17,IVORY,9,x,w,family="serif")
        for n,day in enumerate(v["days"][:6],1):
            y=pdf.get_y()
            _text(pdf,f"{n:02d}",11,LIGHT_GOLD,7,x,13,family="serif")
            pdf.set_xy(x+14,y)
            _text(pdf,journal.day_title(day),12,IVORY,7,x+14,w-14)
        if len(v["days"])>6:_text(pdf,f"另有 {len(v['days'])-6} 天行程详见内页",9,LIGHT_GOLD,5)
    # Practical details are a discrete colophon, not a dashboard.
    pdf.set_y(max(pdf.get_y()+5,225))
    y=pdf.get_y();pdf.set_draw_color(*GOLD);pdf.line(x,y,x+w,y)
    pdf.set_y(y+3)
    cols=[("出发日期",v["start"]),("旅行时长",f'{v["count"] or 1} 天 · {v["people"]} 人'),("参考预算",journal.money(v["total"]))]
    cw=w/3; y=pdf.get_y()
    for j,(label,value) in enumerate(cols):
        cx=x+j*cw
        if j:pdf.set_draw_color(*GOLD);pdf.line(cx-2,y,cx-2,y+17)
        pdf.set_xy(cx,y)
        _text(pdf,label,8,LIGHT_GOLD,4.5,cx,cw-4)
        _text(pdf,value,14,IVORY,7.5,cx,cw-4,family="serif")
    pdf.set_y(y+18)
    _text(pdf,"为本次旅程独立编制  ·  "+v["pace"],10,IVORY,5,x,w)
    target=(result.get("constraints") or {}).get("budget_target")
    if target and target!=v["cap"]:_text(pdf,"目标预算 "+journal.money(target)+" · 预算机动上限 "+journal.money(v["cap"]),9,LIGHT_GOLD,4.8,x,w)
    if v["issues"] or v["pending"] or v["missing_stays"]:
        _text(pdf,"内部草稿 · 非成稿  /  "+journal.budget_caption(v),9,LIGHT_GOLD,4.8,x,w)
    elif v["cap"]:
        _text(pdf,"预算上限 "+journal.money(v["cap"])+("  ·  预算余量 "+journal.money(v["cap"]-v["total"]) if v["total"]<=v["cap"] else "  ·  "+journal.budget_caption(v)),9,LIGHT_GOLD,4.8,x,w)
    pdf.set_y(max(pdf.get_y()+3,270))
    pdf.set_font("Times",size=8);pdf.set_text_color(*LIGHT_GOLD);pdf.set_char_spacing(.7)
    raw="|".join((v["city"],v["start"],str(v["count"]),str(v["people"]),v["pace"]))
    edition="SF-"+hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8].upper()
    pdf.cell(w*.70,5,"SUIFENG   /   PRIVATE JOURNEY DOSSIER",align="L")
    pdf.cell(w*.30,5,edition,align="R")
    pdf.set_char_spacing(0)


def _day_heading(pdf,day,index):
    x=pdf.l_margin;y=pdf.get_y()+3;tx=x+31;tw=pdf.epw-31
    pdf.set_xy(x,y)
    _text(pdf,"DAY",9,RUST,5,x,25,family="noto")
    _text(pdf,f"{index:02d}",35,INK,16,x,26,family="serif")
    pdf.set_draw_color(*GOLD);pdf.set_line_width(.4);pdf.line(x+25,y,x+25,y+27)
    pdf.set_xy(tx,y)
    _text(pdf,f'第 {index} 天  /  {journal.text(day.get("date"),"日期待定")}',9,RUST,5,tx,tw)
    title=journal.day_title(day);size=27
    pdf.set_font("serif",size=size)
    while size>19 and pdf.get_string_width(title)>tw-3:
        size-=1;pdf.set_font("serif",size=size)
    _text(pdf,title,size,INK,max(10,size*.46),tx,tw,family="serif")
    pdf.set_y(max(pdf.get_y()+3,y+27))
    _rule(pdf)


def _chapter(pdf, day, index, photos, seen_links=None):
    items=day.get("items") or []
    timeline=[it for it in items if not journal.accounting(it)]
    choices=[(row,photos[(index-1,row)]) for row,it in enumerate(items) if (index-1,row) in photos]
    hero=min(choices,key=lambda x:(items[x[0]].get("type")!="attraction",x[0])) if choices else None
    pdf.add_page()
    _day_heading(pdf,day,index)
    count=len(timeline)
    if hero:
        hero_height=87 if count<=2 else 73 if count==3 else 50 if count==4 else 43
        _day_intro(pdf,day,hero[1],timeline,hero_height)
    seen_links=seen_links if seen_links is not None else set()
    _kicker(pdf,"THE ITINERARY   /   DAY PLAN")
    for row,item in enumerate(items):
        if journal.accounting(item):continue
        kind=zh_labels.item_type(item.get("type"))
        detail=journal.item_notes(item,include_price=False)
        mode=zh_labels.transport(item.get("transport"))
        if mode and mode!="无需移动":
            detail=mode+(" · "+detail if detail else "")
        photo=None if hero and row==hero[0] else photos.get((index-1,row))
        _record(pdf,journal.span(item)+"\n"+kind,journal.text(item.get("name"),"未命名地点"),detail,
                photo=photo,compact=count>=4,links=_item_links(item,seen_links))


def _lodging(pdf,v):
    _section(pdf,"02   /   STAYS","住宿","逐晚核对地址与参考房费；规划不等于完成预订。",compact=True)
    groups={};missing=[]
    for day in v["days"]:
        hotels=[it for it in day.get("items") or [] if it.get("type") in ("hotel","accommodation")]
        for it in hotels:groups.setdefault(_venue_key(it),[]).append((day,it))
        if not hotels and int(day.get("day") or 0)<len(v["days"]):missing.append(day)
    for stays in groups.values():
        first=stays[0][1];dates="、".join(str(d.get("date") or "")[5:] for d,_ in stays)
        try:
            ds=[date.fromisoformat(str(d.get("date"))) for d,_ in stays]
            if len(ds)>1 and all(b-a==timedelta(days=1) for a,b in zip(ds,ds[1:])):
                dates=ds[0].strftime("%m-%d")+" 至 "+ds[-1].strftime("%m-%d")
        except (TypeError,ValueError):pass
        detail=journal.text(first.get("address"))+" · "+" / ".join(f"{str(d.get('date') or '')[5:]} {journal.price(it).removesuffix(' · 估算')}" for d,it in stays)
        total=sum(journal.number(it.get("cost")) or 0 for _,it in stays)
        if first.get("hotel_quality_note"): detail+=" · "+first["hotel_quality_note"]
        _record(pdf,f"{len(stays)} 晚\n{dates}",journal.text(first.get("name"),"住宿待定"),detail,journal.money(total))
    for day in missing:_record(pdf,journal.text(day.get("date")),"住宿待确认","该晚没有住宿条目。","房费待核实")
    if not groups and len(v["days"])<=1:_text(pdf,"当日往返，无住宿安排。",11,MUTED)


def _ledger(pdf,v,seen_links=None):
    _section(pdf,"03   /   TRAVEL EXPENSES","费用手账","参考预算，实际消费以出票与入住价格为准。",compact=True)
    _text(pdf,journal.money(v["total"]),27,INK,12,family="serif")
    _text(pdf,f'预算上限 {journal.money(v["cap"])} · {journal.budget_caption(v)}',10,RUST if v["pending"] else MUTED,5)
    if v["cap"]:
        y=pdf.get_y()+2;pdf.set_fill_color(*CREAM);pdf.rect(pdf.l_margin,y,pdf.epw,2.5,"F")
        pdf.set_fill_color(*(RUST if v["total"]>v["cap"] else OLIVE))
        pdf.rect(pdf.l_margin,y,pdf.epw*min(1,max(0,v["total"]/v["cap"])),2.5,"F")
        pdf.set_y(y+6)
    # Category totals read across a single strip rather than four oversized rows.
    categories=list(v["budget"].get("breakdown",{}).items())
    ncols=min(4,max(1,len(categories)));cw=pdf.epw/ncols
    for row in range(0,len(categories),ncols):
        if pdf.will_page_break(15):pdf.add_page()
        y=pdf.get_y()
        for j,(category,amount) in enumerate(categories[row:row+ncols]):
            x=pdf.l_margin+j*cw
            if j:
                pdf.set_draw_color(*RULE);pdf.line(x,y,x,y+12)
            pdf.set_xy(x+1,y)
            _text(pdf,zh_labels.budget_item(category),8,MUTED,4.2,x+1,cw-2)
            _text(pdf,journal.money(amount),12,INK,6,x+1,cw-2,family="serif")
        pdf.set_y(y+14)
    _rule(pdf)
    _kicker(pdf,"DAILY EXPENSES")
    seen_links=seen_links if seen_links is not None else set()
    for day in v["days"]:
        costs=[it for it in day.get("items") or [] if it.get("type") in ("attraction","food","meal","hotel","accommodation","transport") or (it.get("budget_item") and (journal.number(it.get("cost")) or 0)>0)]
        day_total=tools.summarize_cost({"days":[day]}).get("total",0)
        notes="；".join(f"{journal.text(it.get('name'))} {journal.price(it).removesuffix(' · 估算')}" for it in costs)
        links=[link for it in costs if journal.accounting(it) for link in _item_links(it,seen_links)]
        # A narrow daily-total column and a denser item-level breakdown.
        x=pdf.l_margin;right=x+32;width=pdf.epw-32
        pdf.set_font("noto",size=8.5)
        lines=pdf.multi_cell(width,4.25,_clean(notes),align="L",dry_run=True,output="LINES") if notes else []
        required=max(10,4.25*len(lines)+4.3*len(links))+3
        if pdf.will_page_break(required):pdf.add_page();_kicker(pdf,"DAILY EXPENSES / CONT.")
        y=pdf.get_y()
        _text(pdf,f'第 {day.get("day")} 天',8,MUTED,4.2,x,29)
        _text(pdf,journal.money(day_total),11,INK,5.1,x,29,family="serif")
        left_end=pdf.get_y()
        pdf.set_xy(right,y)
        _text(pdf,notes,8.5,MUTED,4.25,right,width)
        if links:
            for label,url in links:_text(pdf,label,8,RUST,4.3,right,width,link=url)
        pdf.set_y(max(pdf.get_y(),left_end)+1)
        _rule(pdf)
    if v["budget"].get("route_note"):
        _text(pdf,v["budget"]["route_note"],8,MUTED,4.3)


def _guide(pdf,result,v,cover=None):
    """One compact preparation checklist; attribution is a small linked appendix."""
    pdf.add_page()
    _section(pdf,"04   /   BEFORE YOU GO","出发攻略","把出发前真正需要做的事集中在这里。")
    if v["issues"]:
        _kicker(pdf,"NEEDS YOUR ATTENTION")
        for issue in v["issues"]:
            _text(pdf,"• "+str(issue),10,RUST,5.2)
    _kicker(pdf,"TRAVEL CHECKLIST")
    tips=list(dict.fromkeys(str(t).strip() for t in v["tips"] if str(t).strip()))
    if not tips: tips=["保存离线手册及购票订单，出发日查看天气预报。"]
    for entry in result.get("guide_tips") or []:
        if isinstance(entry,dict):
            title=journal.text(entry.get("title") or entry.get("category"))
            body=journal.text(entry.get("text") or entry.get("body") or entry.get("note"))
            if body:tips.append((title+"：" if title else "")+body)
        elif entry:tips.append(str(entry))
    # A short numbered checklist, not a separate repeated title for every sentence.
    for n,tip in enumerate(dict.fromkeys(tips),1):
        pdf.ln(.6);y=pdf.get_y();x=pdf.l_margin
        _text(pdf,f"{n:02d}",9,RUST,4.3,x,12,family="serif")
        pdf.set_xy(x+13,y)
        _text(pdf,tip,9,INK,4.3,x+13,pdf.epw-13)
    pdf.ln(2);_rule(pdf)
    _text(pdf,"订票、预约与价格",13,INK,6.5,family="serif")
    _text(pdf,"每日行程中的「购票参考 / 门票信息 / 房价参考 / 航班时刻」可直接点击；请按实际库存与出票、入住政策完成预订。",9,MUTED,4.8)
    # Preserve source/author/license and real hyperlinks without sprawling raw URLs.
    credits={}
    for day in v["days"]:
        for item in day.get("items") or []:
            url=journal.image_url(item.get("photo_source"))
            if url and url.startswith(("https://","http://")) and item.get("photo_credit"):
                credits[url]=(journal.text(item.get("name")),journal.text(item.get("photo_credit")))
    if cover:
        credits[cover[2]]=("封面",cover[0])
    if credits:
        pdf.ln(1.5);_rule(pdf)
        _text(pdf,"图片来源与授权",12,INK,6,family="serif")
        _text(pdf,"点击地点名称可查看原图及其授权信息。",8,MUTED,4.5)
        for url,(name,credit) in credits.items():
            _text(pdf,f"{name} · {credit}",8,MUTED,4.1,link=url)
    maps=result.get("map_sources") or []
    if maps:
        pdf.ln(2)
        _text(pdf,"地图与路线来源："+" / ".join(str(s) for s in maps),8,MUTED,4.5)
    if "osm" in maps and not result.get("example"):
        _text(pdf,"地点数据 © OpenStreetMap contributors；估算路线与价格非实时承诺。",8,MUTED,4.5,link="https://www.openstreetmap.org/copyright")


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

def _press_photo(data):
    """Full pixel dimensions and framing; avoid needlessly large delivery PDFs."""
    with Image.open(io.BytesIO(data)) as image:
        b=io.BytesIO()
        image.convert("RGB").save(b,format="JPEG",quality=85,optimize=True)
        output=b.getvalue()
    return output if len(output)<len(data) else data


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
    photos={key:(name,_press_photo(data)) for key,(name,data) in photos.items()}
    if feature:feature=(feature[0],_press_photo(feature[1]))
    _cover(pdf,result,v,feature)
    seen_links=set()
    for n,d in enumerate(v["days"]):
        _chapter(pdf,d,n+1,photos,seen_links)
    pdf.add_page()
    _lodging(pdf,v)
    _ledger(pdf,v,seen_links)
    _guide(pdf,result,v,cover if feature else None)
    return bytes(pdf.output())
