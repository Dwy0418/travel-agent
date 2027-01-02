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

from . import config, tools, zh_labels, journal, http_clients, place_sources, road_atlas

_logger = logging.getLogger("travel_agent.detail")

ASSET_DIR = Path(__file__).resolve().parent / "assets"
FONT_PATH = ASSET_DIR / "NotoSansSC-Regular.otf"
# Noto Serif SC Medium is an OFL 1.1 static instance (wght=500), subset to
# common Chinese and Latin typography; uncommon glyphs fall back to Noto Sans SC.
SERIF_PATH = ASSET_DIR / "NotoSerifSC-Medium.ttf"
APP_NAME = "TRAVEL AGENT · AI 旅行规划师"

PHOTO_TIMEOUT = (5, 10)          # 连接与单次读取超时
PHOTO_STREAM_LIMIT = 20.0         # 连续流下载也受总时间预算检查
PHOTO_NEGATIVE_TTL = 75.0        # 仅本次进程短期失败冷却，不宣称图片不存在
PHOTO_JOIN_LIMIT = 35.0           # 同 URL 的其他线程不再发重复请求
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
from threading import Lock,Event
import time as _photo_time
_PHOTO_LOCK=Lock()
_PHOTO_PENDING={}
_PHOTO_NEGATIVE={}


def _remember_photo(url,data):
    with _PHOTO_LOCK:
        if len(_PHOTO_CACHE)>=96 and url not in _PHOTO_CACHE:_PHOTO_CACHE.pop(next(iter(_PHOTO_CACHE)),None)
        _PHOTO_CACHE[url]=data;_PHOTO_NEGATIVE.pop(url,None)


def _cooldown(url):
    now=_photo_time.monotonic()
    with _PHOTO_LOCK:
        for key,until in list(_PHOTO_NEGATIVE.items()):
            if until<=now:_PHOTO_NEGATIVE.pop(key,None)
        if len(_PHOTO_NEGATIVE)>=256 and url not in _PHOTO_NEGATIVE:_PHOTO_NEGATIVE.pop(next(iter(_PHOTO_NEGATIVE)),None)
        _PHOTO_NEGATIVE[url]=now+PHOTO_NEGATIVE_TTL


def prefer_cached_photos(urls):
    """Exact URLs only, inline and recent cached bytes first; stable source order."""
    def rank(u):
        if str(u).startswith('data:image/jpeg;base64,'):return 0
        with _PHOTO_LOCK:
            if u in _PHOTO_CACHE:return 1
            failed=_PHOTO_NEGATIVE.get(u,0)>_photo_time.monotonic()
        try:
            path=_photo_cache_file(u)
            if path.is_file() and _photo_time.time()-path.stat().st_mtime<=7*86400:return 1
        except (OSError,ValueError):pass
        return 3 if failed else 2
    return sorted(dict.fromkeys(urls),key=rank)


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
    name=None
    try:
        path=_photo_cache_file(url);path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,suffix=".tmp") as handle:
            name=handle.name;handle.write(data)
        os.replace(name,path);name=None
    except OSError:pass
    finally:
        if name:
            try:os.unlink(name) # own temporary file only
            except OSError:pass


def _fetch_photo(url: str, aspect: float = 1.5) -> bytes | None:
    """服务端取高德图，超时 / 非图片 / 过大一律返回 None 走占位图。"""
    url = str(url or "")
    if url.startswith("data:image/jpeg;base64,") and len(url)<PHOTO_MAX_BYTES*4//3+64:
        try:
            import base64
            data=base64.b64decode(url.split(",",1)[1],validate=True)
            if len(data)>PHOTO_MAX_BYTES:return None
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
                if max(im.size)>=900 and min(im.size)>=360: return data
        except Exception: return None
        return None
    if not url.lower().startswith(("http://", "https://")):
        return None
    # One leader per exact URL; concurrent candidates and simultaneous exports
    # share a validated result instead of opening duplicate remote responses.
    with _PHOTO_LOCK:
        if url in _PHOTO_CACHE:return _PHOTO_CACHE[url]
        pending=_PHOTO_PENDING.get(url)
        if pending is None:
            pending={"ready":Event(),"data":None};_PHOTO_PENDING[url]=pending;leader=True
        else:leader=False
    if not leader:
        return pending["data"] if pending["ready"].wait(PHOTO_JOIN_LIMIT) else None
    answer=None
    try:
        cached=_read_cached_photo(url)
        if cached:answer=cached;_remember_photo(url,cached);return cached
        with _PHOTO_LOCK:
            if _PHOTO_NEGATIVE.get(url,0)>_photo_time.monotonic():return None
        data=_download_photo(url)
        if data is None:_cooldown(url);return None
        answer=data;_remember_photo(url,data);_save_cached_photo(url,data);return data
    finally:
        with _PHOTO_LOCK:
            pending["data"]=answer;_PHOTO_PENDING.pop(url,None);pending["ready"].set()


def _download_photo(url):
    """Bound HTTP stream work; always release response, even on early refusal."""
    from urllib3.exceptions import HTTPError as StreamError
    response=None;started=_photo_time.monotonic()
    try:
        response=http_clients.get(url,timeout=PHOTO_TIMEOUT,headers={"User-Agent":"Mozilla/5.0 (TravelAgent PDF)"},stream=True)
        if response.status_code!=200 or _photo_time.monotonic()-started>PHOTO_STREAM_LIMIT:return None
        chunks=[];size=0
        from urllib3.response import HTTPResponse
        def stream():
            # read1 does not wait to accumulate a full 64K chunk. This lets
            # slow-drip public sources hit the total deadline promptly.
            raw=getattr(response,"raw",None)
            encoding=str(getattr(response,"headers",{}).get("Content-Encoding","") or "").lower()
            if isinstance(raw,HTTPResponse) and hasattr(raw,"read1") and encoding in ("","identity"):
                while _photo_time.monotonic()-started<=PHOTO_STREAM_LIMIT:
                    data=raw.read1(64*1024,decode_content=True)
                    if not data:break
                    yield data
            else:yield from response.iter_content(16*1024)
        for chunk in stream():
            if _photo_time.monotonic()-started>PHOTO_STREAM_LIMIT:return None
            size+=len(chunk)
            if size>PHOTO_MAX_BYTES:return None
            chunks.append(chunk)
        if _photo_time.monotonic()-started>PHOTO_STREAM_LIMIT:return None
    except (requests.RequestException,StreamError,OSError,ValueError) as exc:
        # Never log private query strings or tokens embedded in source URLs.
        _logger.info("pdf_photo_failed %s",type(exc).__name__);return None
    finally:
        if response is not None:
            try:response.close()
            except (AttributeError,requests.RequestException,OSError):pass
    try:
        image=Image.open(io.BytesIO(b"".join(chunks)));image.load();image=ImageOps.exif_transpose(image).convert("RGB")
    except Exception:return None
    # No crop, no upscaling; tiny thumbnails cannot pass publication.
    if max(image.size)<900 or min(image.size)<360:return None
    image.thumbnail((PHOTO_MAX_WIDTH,PHOTO_MAX_WIDTH),Image.Resampling.LANCZOS)
    buffer=io.BytesIO();image.save(buffer,format="JPEG",quality=93,optimize=True);return buffer.getvalue()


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
PAPER = (252,250,245)
CREAM = (235,230,219)
INK = (29,33,31)
MUTED = (88,90,83)
RUST = (141,74,46)  # accessible bronze for small-print links
OLIVE = (48,75,63)
RULE = (219,214,203)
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
        self.set_fill_color(*PAPER)
        self.rect(0,0,self.w,self.h,"F")
        if self.page_no()==1:
            self.set_xy(self.l_margin,16)
            return
        x=self.l_margin
        self.set_xy(x,8)
        self.set_font("serif",size=11);self.set_text_color(*INK)
        self.cell(30,5,"随风")
        self.set_font("Times",size=8);self.set_text_color(*RUST)
        self.set_char_spacing(.8);self.cell(70,5,"SUIFENG  /  THE JOURNEY");self.set_char_spacing(0)
        self.set_font("noto",size=8);self.set_text_color(*MUTED)
        self.cell(self.epw-100,5,_fit(self,self.doc_title,self.epw-100),align="R")
        self.set_xy(x,18)

    def footer(self):
        if self.page_no()==1:return
        self.set_y(-12)
        self.set_font("Times",size=8);self.set_text_color(*MUTED)
        self.set_char_spacing(.7);self.cell(self.epw*.75,5,"SUIFENG   /   FIELD NOTES");self.set_char_spacing(0)
        self.set_font("Times",size=11);self.set_text_color(*INK)
        self.cell(self.epw*.25,5,f"{self.page_no():02d}  /  {{nb}}",align="R")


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



def _record(pdf,left,title,detail="",price=None,photo=None,compact=False,links=(),tight=False):
    """Three-column editorial rhythm: chronology, copy, full-frame photo."""
    x=pdf.l_margin; right=x+30; width=pdf.epw-30
    pw=ph=0
    photo_w, photo_h=(49,27) if tight else (53,32) if compact else (62,42)
    if photo:
        with Image.open(io.BytesIO(photo[1])) as im: iw,ih=im.size
        scale=min(photo_w/iw,photo_h/ih);pw,ph=iw*scale,ih*scale
        width-=photo_w+5
    pdf.set_font("serif",size=13)
    titles=pdf.multi_cell(width,6.2,_clean(title),align="L",dry_run=True,output="LINES")
    pdf.set_font("noto",size=9)
    lines=pdf.multi_cell(width,4.3,_clean(detail),align="L",dry_run=True,output="LINES") if detail else []
    link_lines=1 if links else 0
    if links:
        pdf.set_font("noto",size=8)
        link_lines=max(1,int(sum(pdf.get_string_width(label)+5 for label,_ in links)/width)+1)
    need=max(13,ph,6.2*max(1,len(titles))+4.3*len(lines)+(5 if price else 0)+4.7*link_lines)+4
    if pdf.will_page_break(min(need,pdf.h-44)):pdf.add_page()
    y=pdf.get_y()
    for n,part in enumerate(str(left).splitlines()):
        _text(pdf,part,10 if n==0 else 8,INK if n==0 else RUST,4.8,x,27,family="serif" if n==0 else "noto")
    ly=pdf.get_y()
    pdf.set_xy(right,y)
    _text(pdf,title,13,INK,6.2,right,width,family="serif")
    if detail:_text(pdf,detail,9,MUTED,4.3,right,width)
    if price:_text(pdf,price,10,OLIVE if "待核实" not in price else RUST,4.8,right,width,family="serif")
    if links:
        link_y=pdf.get_y();pdf.set_font("noto",size=8);pdf.set_text_color(*RUST)
        pdf.set_xy(right,link_y)
        for label,url in links:
            w=pdf.get_string_width(label)+5
            if pdf.get_x()+w>right+width:
                link_y+=4.7;pdf.set_xy(right,link_y)
            pdf.cell(w,4.7,label,link=url,new_x="RIGHT",new_y="TOP")
        pdf.set_y(link_y+4.7)
    end=max(ly,pdf.get_y(),y+ph)+2
    if photo:
        pdf.image(io.BytesIO(photo[1]),x=pdf.w-pdf.r_margin-pw,y=y,w=pw,h=ph)
    pdf.set_draw_color(*RULE);pdf.set_line_width(.2);pdf.line(x+26,y,x+26,end)
    pdf.set_fill_color(*RUST);pdf.ellipse(x+25.25,y+2,1.5,1.5,"F")
    pdf.set_y(end);pdf.set_draw_color(*RULE);pdf.line(right,end,pdf.w-pdf.r_margin,end);pdf.ln(2)


def _item_links(item, seen):
    links=[]
    kind=str(item.get("type") or "")
    price_label=("房价参考" if kind in ("hotel","accommodation") else
                 "购票参考" if kind=="transport" else "门票信息" if kind=="attraction" else "费用来源")
    fields=(("booking_source","预约渠道公告"),("price_url",price_label),("schedule_url","航班时刻"),("booking_url","预约说明"),("opening_url","开放公告"),("official_location_url","机构地址来源"))
    if item.get("gateway_action"):
        label=("地铁运营时刻参考" if (item.get("gateway_route") or {}).get("mode")=="transit" else
               "乘机须知" if item.get("gateway_action")=="checkin" else "航站区指南")
        fields=(*fields,("venue_url",label))
    for key,label in fields:
        url=journal.image_url(item.get(key))
        if url and url.startswith(("https://","http://")) and url not in seen:
            seen.add(url);links.append((label,url))
    return links



def _day_metrics(items):
    mins=sum((journal.number(i.get("route_minutes")) or 0)+(journal.number((i.get("gateway_route") or {}).get("minutes")) or 0) for i in items)
    km=sum((journal.number((i.get("route") or {}).get("driving_distance_m")) or 0) if (i.get("route") or {}).get("scenic_shuttle") else (journal.number((i.get("route") or {}).get("distance_m")) or 0) if (i.get("route") or {}).get("self_drive") else 0 for i in items)/1000+sum(journal.number((i.get("gateway_route") or {}).get("distance_m")) or 0 for i in items)/1000
    start=next((str(i["start"]) for i in items if i.get("start")),"")
    end=next((str(i["end"]) for i in reversed(items) if i.get("end")),"")
    depart=next((str((i.get("route") or {})["depart_at"]) for i in items if (i.get("route") or {}).get("depart_at")),"")
    if not depart:depart=next((str(i.get("start")) for i in items if i.get("gateway_route")),"")
    return mins,km,start,end,depart

def _day_intro(pdf,day,hero,items,height):
    """Image and marginal annotations, not a dashboard panel. Preserve the frame."""
    y=pdf.get_y();x=pdf.l_margin; name,data=hero
    with Image.open(io.BytesIO(data)) as im: iw,ih=im.size
    wide=len(items)<=3
    frame=pdf.epw if wide else pdf.epw*.76
    scale=min(frame/iw,height/ih);pw,ph=iw*scale,ih*scale
    pdf.image(io.BytesIO(data),x=x,y=y,w=pw,h=ph)
    if wide:
        pdf.set_xy(x,y+ph+1)
        _text(pdf,name,8,MUTED,4.2,x,pw)
        mins,km,start,end,depart=_day_metrics(items)
        row_y=pdf.get_y()+2
        if km or mins:
            _text(pdf,f"{km:.0f} km" if km else f"{int(mins)} min",24,INK,10,x,pdf.epw*.45,family="serif")
            pdf.set_xy(x+pdf.epw*.49,row_y+1)
            _text(pdf,(("机场接驳出发 " if any(i.get("gateway_route") for i in items) else "建议出发 ")+depart+"  /  " if depart else "")+f"接驳约 {int(mins)} 分钟",10,MUTED,5,x+pdf.epw*.49,pdf.epw*.51)
            pdf.set_y(max(pdf.get_y(),row_y+13))
        weather=journal.weather(day)
        if weather and weather!="天气待核实":_text(pdf,weather,8,MUTED,4.2,x)
        return
    sx=x+pw+5;sw=pdf.w-pdf.r_margin-sx
    pdf.set_xy(sx,y+1)
    _text(pdf,"今日路线",9,RUST,5,sx,sw)
    mins,km,start,end,depart=_day_metrics(items)
    if km:
        _text(pdf,f"{km:.0f}",30,INK,12,sx,sw,family="serif")
        _text(pdf,"公里  /  自驾",9,MUTED,4.5,sx,sw)
    elif mins:
        _text(pdf,str(int(mins)),28,INK,12,sx,sw,family="serif")
        _text(pdf,"分钟  /  接驳",9,MUTED,4.5,sx,sw)
    if start and end:_text(pdf,f"{start}–{end}",11,INK,6,sx,sw,family="serif")
    if depart:_text(pdf,("机场接驳出发 " if any(i.get("gateway_route") for i in items) else "建议出发 ")+depart,9,MUTED,4.5,sx,sw)
    if mins and km:_text(pdf,"接驳约 "+str(int(mins))+" 分钟",9,MUTED,4.5,sx,sw)
    meta_end=pdf.get_y()
    pdf.set_xy(x,y+ph+1)
    _text(pdf,name,8,MUTED,4.2,x,pw)
    pdf.set_y(max(pdf.get_y(),meta_end)+3)
    weather=journal.weather(day)
    if weather and weather!="天气待核实":_text(pdf,weather,8,MUTED,4.2,x)



def _edition_header(pdf,v,result):
    """A compact editorial opening, with no reserved empty photo frame."""
    x=pdf.l_margin;w=pdf.epw
    pdf.set_xy(x,12)
    pdf.image(str(ASSET_DIR/"editorial-seal.png"),x=x,y=11,w=9,h=9)
    _text(pdf,"随风",16,INK,7,x+11,40,family="serif")
    pdf.set_xy(x+w*.43,13);pdf.set_font("Times",size=8);pdf.set_text_color(*RUST)
    pdf.cell(w*.57,5,"FIELD EDITION  /  "+journal.edition_id(result),align="R")
    pdf.set_draw_color(*INK);pdf.set_line_width(.35);pdf.line(x,23,x+w,23)
    pdf.set_xy(x,27)
    city=v["city"].removesuffix("市")
    size=37
    pdf.set_font("serif",size=size)
    while size>22 and pdf.get_string_width(city)>w*.65:
        size-=1;pdf.set_font("serif",size=size)
    _text(pdf,city,size,INK,max(12,size*.42),x,w*.66,family="serif")
    title_bottom=pdf.get_y()
    pdf.set_xy(x+w*.69,28)
    _text(pdf,"私人旅行档案",13,INK,6,x+w*.69,w*.31,family="serif")
    _text(pdf,f'{v["count"] or 1} 天 · {v["people"]} 人',9,RUST,5,x+w*.69,w*.31)
    y=max(title_bottom,pdf.get_y())+2
    pdf.set_fill_color(*CREAM);pdf.rect(x,y,w,17,"F")
    for j,(label,value) in enumerate((("计划出发日期",v["start"]),("行程参考",journal.money(v["total"])),("预算上限",journal.money(v["cap"]) if v["cap"] else "未设置"))):
        cx=x+j*w/3+3
        pdf.set_xy(cx,y+2);_text(pdf,label,8,MUTED,4,cx,w/3-6)
        _text(pdf,value,12,INK,6,cx,w/3-6,family="serif")
    pdf.set_y(y+19)
    if v["issues"] or v["pending"] or v["missing_stays"]:
        _text(pdf,"内部草稿 · "+journal.budget_caption(v),9,RUST,4.5,x,w)
    else:
        _text(pdf,"专属行程 · 参考金额非订单",8,MUTED,4.5,x,w)
    pdf.ln(1)


def _cover(pdf,result,v,feature):
    """Destination-specific book jacket: image, editorial masthead, quiet colophon."""
    pdf.add_page(); x=pdf.l_margin;w=pdf.epw
    pdf.set_xy(x,13)
    pdf.image(str(ASSET_DIR/"editorial-seal.png"),x=x,y=12,w=10,h=10)
    _text(pdf,"随风",19,INK,9,x+13,47,family="serif")
    pdf.set_xy(x+w*.54,14);pdf.set_font("Times",size=10);pdf.set_text_color(*RUST)
    pdf.set_char_spacing(.8);pdf.cell(w*.46,6,"PRIVATE TRAVEL SERIES",align="R");pdf.set_char_spacing(0)
    pdf.set_draw_color(*INK);pdf.set_line_width(.45);pdf.line(x,27,x+w,27)
    pdf.set_xy(x,34)
    c=result.get("constraints") or {}
    north=bool(c.get("local_self_drive") and "北疆" in c.get("request",""))
    city=journal.cover_title(result)
    size=64 if len(city)<=3 else 44
    pdf.set_font("serif",size=size)
    while size>24 and pdf.get_string_width(city)>w-3:
        size-=1;pdf.set_font("serif",size=size)
    _text(pdf,city,size,INK,max(18,size*.43),x,w,family="serif")
    _text(pdf,"自驾环线  ·  私人旅行档案" if north else "私人旅行档案",19,INK,9.5,x,w,family="serif")
    pdf.ln(3)
    if feature:
        name,data=feature
        with Image.open(io.BytesIO(data)) as im:iw,ih=im.size
        y=pdf.get_y();scale=min(pdf.w/iw,120/ih);pw,ph=iw*scale,ih*scale
        # Edge-to-edge when natural landscape allows; no cropping or distortion.
        pdf.image(io.BytesIO(data),x=(pdf.w-pw)/2,y=y,w=pw,h=ph)
        pdf.set_y(y+ph+1);_text(pdf,name,7.5,MUTED,4.2,x,w)
    else:
        # A real trip index fills the editorial panel instead of a missing-photo box.
        _kicker(pdf,"THE JOURNEY / AT A GLANCE")
        indexed=v["days"][:8]
        for row in range(0,len(indexed),2):
            y=pdf.get_y();ends=[]
            for col,day in enumerate(indexed[row:row+2]):
                cx=x+col*w/2
                _text(pdf,f"{row+col+1:02d}",16,RUST,7,cx,13,family="serif")
                pdf.set_xy(cx+15,y)
                _text(pdf,_day_title(day),11,INK,5,cx+15,w/2-18,family="serif")
                _text(pdf,str(day.get("date") or "")[5:],8,MUTED,4,cx+15,w/2-18)
                ends.append(pdf.get_y())
            pdf.set_y(max(ends)+3)
            _rule(pdf)
        if len(v["days"])>len(indexed):
            _text(pdf,f"另有 {len(v['days'])-len(indexed)} 天详见每日行程。",9,MUTED,5)
    pdf.set_y(max(pdf.get_y()+4,205) if feature else pdf.get_y()+5)
    y=pdf.get_y()
    route=f'{v["origin"]} → {v["city"]}' if v["origin"] else v["city"]
    signature=journal.route_title(result)
    _text(pdf,"专属行程  /  "+route if signature else "专属行程  /  TRIP EDITION",9,RUST,5,x,w)
    label=signature or route
    size=16;pdf.set_font("serif",size=size)
    while size>10 and pdf.get_string_width(label)>w-2:size-=1;pdf.set_font("serif",size=size)
    _text(pdf,label,size,INK,8,x,w,family="serif")
    pdf.ln(2)
    y=pdf.get_y();pdf.set_draw_color(*RULE);pdf.set_line_width(.25);pdf.line(x,y,x+w,y)
    cols=[(journal.reference_date_label(result),v["start"]),("旅行时长",f'{v["count"] or 1} 天 · {v["people"]} 人'),("参考预算",journal.money(v["total"]))]
    cw=w/3
    for j,(label,value) in enumerate(cols):
        cx=x+j*cw;pdf.set_xy(cx,y+3)
        _text(pdf,label,8,MUTED,4.2,cx,cw-3)
        _text(pdf,value,15,INK,7,cx,cw-3,family="serif")
    pdf.set_y(y+16)
    if v["issues"] or v["pending"] or v["missing_stays"]:
        _text(pdf,"内部草稿 · 非成稿  /  "+journal.budget_caption(v),9,RUST,4.5,x,w)
    elif v["cap"]:
        _text(pdf,"预算上限 "+journal.money(v["cap"])+" · "+journal.budget_caption(v),9,MUTED,4.5,x,w)
    pdf.set_y(max(pdf.get_y()+2,271) if feature else pdf.get_y()+5)
    edition=journal.edition_id(result)
    pdf.set_font("Times",size=8);pdf.set_text_color(*RUST);pdf.set_char_spacing(.65)
    pdf.cell(w*.7,5,"SUIFENG   /   PERSONAL EDITION");pdf.cell(w*.3,5,edition,align="R");pdf.set_char_spacing(0)

def _day_title(day):
    items=day.get("items") or []
    title=journal.day_title(day)
    if any(i.get("gateway_action")=="pickup" for i in items):return "抵达 · 取车与休息"
    if any(i.get("roadtrip_anchor") or i.get("gateway_action")=="return" for i in items):return "归途 · 还车与返程"
    if not any(i.get("type")=="attraction" for i in items):
        _,km,_,_,_=_day_metrics(items)
        if km>=200:
            h=next((i for i in items if i.get("type")=="hotel"),{})
            city=(h.get("query_city") or h.get("city") or "").removesuffix("市")
            if city:return "长途转场 · "+city
    return title.removeprefix("阿勒泰地区布尔津").replace("国家级风景名胜区","")




def _route_atlas(pdf,v,result):
    """Shared verified overnight/terminal atlas; schematic day order only."""
    atlas=road_atlas.build(result)
    if not atlas or len(atlas["nodes"])<2:return
    pdf.add_page();x=pdf.l_margin;w=pdf.epw
    _kicker(pdf,"01   /   THE ROUTE ATLAS")
    _text(pdf,"沿途一览",32,INK,13,family="serif")
    km=atlas["drive_km"] if atlas["drive_km"] is not None else atlas["known_drive_km"]
    km_text=(f"已记录驾车 {km:g} 公里" if km is not None else "无独立驾车里程记录")
    dt=atlas["drive_minutes"];mixed=atlas["mixed_segments"]
    time_text=(f"独立驾驶 {dt//60} 小时 {dt%60} 分" if dt is not None else
               f"{mixed} 段混合接驳未拆驾驶分钟" if mixed else "无完整独立驾驶时长记录")
    _text(pdf,f"{len(v['days'])} 天 · {km_text} · {time_text}",10,MUTED,5)
    pdf.ln(2)
    y=pdf.get_y();h=91
    def xy(a,b):return x+a/atlas["width"]*w,y+b/atlas["height"]*h
    pdf.set_fill_color(*CREAM);pdf.rect(x,y,w,h,"F")
    pdf.set_draw_color(*RULE);pdf.set_line_width(.15)
    for k in range(1,5):
        pdf.line(x+k*w/5,y,x+k*w/5,y+h);pdf.line(x,y+k*h/5,x+w,y+k*h/5)
    nodes={p["id"]:p for p in atlas["nodes"]}
    pdf.set_draw_color(*RUST);pdf.set_line_width(.55);pdf.set_dash_pattern(dash=1.6,gap=1.2)
    for first,second in atlas["edges"]:
        a,b=nodes[first],nodes[second];ax,ay=xy(a["x"],a["y"]);bx,by=xy(b["x"],b["y"]);pdf.line(ax,ay,bx,by)
    pdf.set_dash_pattern()
    for n in nodes.values():
        true_x,true_y=xy(n["x"],n["y"]);ax,ay=xy(n["draw_x"],n["draw_y"]);lab=n.get("label")
        if (true_x,true_y)!=(ax,ay):
            pdf.set_draw_color(*MUTED);pdf.set_line_width(.2);pdf.line(true_x,true_y,ax,ay)
            pdf.set_fill_color(*MUTED);pdf.ellipse(true_x-.45,true_y-.45,.9,.9,"F")
        if lab:
            lx,ly=xy(lab["lead_x"],lab["lead_y"])
            pdf.set_draw_color(*MUTED);pdf.set_line_width(.18);pdf.line(ax,ay,lx,ly)
    def diamond(ax,ay,size):
        pdf.set_draw_color(*RUST);pdf.set_fill_color(*PAPER);pdf.set_line_width(.5)
        pdf.polygon([(ax,ay-size),(ax+size,ay),(ax,ay+size),(ax-size,ay)],style="DF")
    for n in nodes.values():
        ax,ay=xy(n["draw_x"],n["draw_y"])
        if n["kind"]=="terminal":diamond(ax,ay,2.15)
        else:
            pdf.set_fill_color(*PAPER);pdf.set_draw_color(*INK);pdf.set_line_width(.45);pdf.ellipse(ax-2,ay-2,4,4,"DF")
            if len(n["days"])>1:pdf.ellipse(ax-1,ay-1,2,2)
    for n in nodes.values():
        lab=n.get("label")
        if lab:
            ax,ay=xy(lab["x"],lab["y"]);bw,bh=lab["w"]/atlas["width"]*w,lab["h"]/atlas["height"]*h
            pdf.set_fill_color(*CREAM);pdf.rect(ax,ay,bw,bh,"F")
            pdf.set_xy(ax+1,ay);pdf.set_font("noto",size=8);pdf.set_text_color(*INK);pdf.cell(bw-2,bh,lab["text"])
    pdf.set_xy(x+4,y+3);_text(pdf,"N  ↑",9,INK,4,x+4,20,family="serif")
    pdf.set_y(y+h+3)
    ly=pdf.get_y()
    pdf.set_fill_color(*PAPER);pdf.set_draw_color(*INK);pdf.ellipse(x+1,ly+1,3,3,"DF")
    pdf.set_xy(x+6,ly);pdf.set_font("noto",size=8);pdf.set_text_color(*INK);pdf.cell(30,5,"住宿锚点")
    pdf.set_draw_color(*INK);pdf.ellipse(x+40,ly+1,3,3);pdf.ellipse(x+40.75,ly+1.75,1.5,1.5)
    pdf.set_xy(x+45,ly);pdf.cell(29,5,"同店多日")
    diamond(x+81,ly+2.5,1.7);pdf.set_xy(x+85,ly);pdf.set_font("noto",size=8);pdf.set_text_color(*INK);pdf.cell(30,5,"返程航站区")
    pdf.set_draw_color(*RUST);pdf.set_line_width(.55);pdf.set_dash_pattern(dash=1.6,gap=1.2);pdf.line(x+121,ly+2.5,x+130,ly+2.5);pdf.set_dash_pattern()
    pdf.set_xy(x+133,ly);pdf.set_font("noto",size=8);pdf.set_text_color(*INK);pdf.cell(w-133,5,"连续日序（非道路）")
    pdf.set_y(ly+6)
    _text(pdf,"已验点位转为 WGS-84 方位示意，近邻符号用细线指回原点；非导航。航站区不是租车柜台。",8,MUTED,4,x,w)
    if atlas["missing_days"]:_text(pdf,"缺少精确锚点：第 "+"、".join(str(n) for n in atlas["missing_days"])+" 天；不猜测连线。",8,RUST,4,x,w)
    pdf.ln(1);_kicker(pdf,"JOURNEY INDEX  /  RECORDED ROUTE")
    cw=w/2
    for row in range(0,len(v["days"]),2):
        ry=pdf.get_y();ends=[]
        for j,day in enumerate(v["days"][row:row+2]):
            n=row+j+1;cx=x+j*cw;a=atlas["days"][n-1];anchor=a.get("anchor")
            pdf.set_xy(cx,ry);_text(pdf,f"{n:02d}",17,RUST,7,cx,14,family="serif")
            pdf.set_xy(cx+15,ry);_text(pdf,_day_title(day),11,INK,5,cx+15,cw-17,family="serif")
            _text(pdf,str(day.get("date",""))[5:]+" · "+a["drive_label"],8,MUTED,4,cx+15,cw-17)
            if anchor:
                label=("航站区定位" if anchor["kind"]=="terminal" else anchor["region"]+" · 计划住宿定位" if anchor["kind"]=="stay" else anchor["region"]+" · 锚点定位")
                _text(pdf,label,8,RUST,4,cx+15,cw-17,link=anchor["map_url"])
            else:_text(pdf,"无精确锚点记录",8,MUTED,4,cx+15,cw-17)
            ends.append(pdf.get_y())
        pdf.set_y(max(ends)+2)
    pdf.set_draw_color(*RULE);pdf.line(x,pdf.get_y(),x+w,pdf.get_y())


def _day_heading(pdf,day,index,*,paired=False):
    x=pdf.l_margin;y=pdf.get_y()+2;tw=pdf.epw-40
    pdf.set_xy(x,y)
    _text(pdf,journal.text(day.get("date"),"日期待定")+"  /  每日行程",9,RUST,5,x,tw)
    title=_day_title(day);size=25 if paired else 33
    pdf.set_font("serif",size=size)
    while size>20 and pdf.get_string_width(title)>tw-3:
        size-=1;pdf.set_font("serif",size=size)
    _text(pdf,title,size,INK,max(9 if paired else 12,size*.44),x,tw,family="serif")
    end=pdf.get_y()
    pdf.set_xy(x+tw+3,y-1)
    _text(pdf,"DAY",8,RUST,4,x+tw+3,37)
    _text(pdf,f"{index:02d}",32 if paired else 43,INK,12 if paired else 16,x+tw+3,37,family="serif")
    pdf.set_y(max(end,pdf.get_y())+3)
    pdf.set_draw_color(*INK);pdf.set_line_width(.38);pdf.line(x,pdf.get_y(),x+pdf.epw,pdf.get_y());pdf.ln(3)


def _chapter(pdf, day, index, photos, seen_links=None, *, new_page=True, compact_opening=False, paired=False, hero_override=None):
    items=day.get("items") or []
    timeline=[it for it in items if not journal.accounting(it)]
    choices=[(row,photos[(index-1,row)]) for row,it in enumerate(items) if (index-1,row) in photos]
    hero=min(choices,key=lambda x:({"attraction":0,"hotel":1,"accommodation":1}.get(items[x[0]].get("type"),2),x[0])) if choices else None
    if new_page:pdf.add_page()
    _day_heading(pdf,day,index,paired=paired)
    count=len(timeline)
    tight=paired or compact_opening and count>4
    if tight and hero_override is None:
        # The first-day editorial photo belongs beside its actual timeline stop;
        # a separate hero would duplicate the visual hierarchy and use scarce height.
        hero=None
        mins,km,start,end,depart=_day_metrics(timeline)
        depart_label="机场接驳出发" if any(i.get("gateway_route") for i in timeline) else "建议出发"
        summary=" · ".join(x for x in [f"{start}–{end}" if start and end else "",
            f"自驾 {km:.0f} 公里" if km else "", f"接驳约 {int(mins)} 分钟" if mins else "",
            f"{depart_label} {depart}" if depart else ""] if x)
        if summary:_text(pdf,summary,9,MUTED,5)
    elif hero:
        dense=sum(len(journal.item_notes(it,include_price=False)) for it in timeline)>420
        hero_height=117 if count<=2 else 102 if count==3 else (60 if dense else 70) if count==4 else 48
        if compact_opening:hero_height=min(hero_height,52)
        if hero_override is not None:hero_height=hero_override
        _day_intro(pdf,day,hero[1],timeline,hero_height)
    else:
        # A travel day is an intentional typographic plate, not a missing-picture placeholder.
        mins,km,start,end,depart=_day_metrics(timeline)
        if km or mins:
            x=pdf.l_margin;y=pdf.get_y();pdf.set_fill_color(*CREAM);pdf.rect(x,y,pdf.epw,28,"F")
            pdf.set_xy(x+5,y+3)
            _text(pdf,"返程接驳" if any(i.get("roadtrip_anchor") for i in timeline) else "今日接驳",9,RUST,5,x+5,70)
            _text(pdf,f"{km:.0f} km" if km else f"{int(mins)} min",29,INK,13,x+5,80,family="serif")
            pdf.set_xy(x+95,y+4)
            _text(pdf,(("机场接驳出发 " if any(i.get("gateway_route") for i in timeline) else "建议出发 ")+depart) if depart else "按时间轴出发",12,INK,6,x+95,pdf.epw-100,family="serif")
            if mins:_text(pdf,"预计接驳 "+str(int(mins))+" 分钟",10,MUTED,5,x+95,pdf.epw-100)
            pdf.set_y(y+32)
    seen_links=seen_links if seen_links is not None else set()
    _kicker(pdf,"FIELD NOTES  /  TIMELINE")
    for row,item in enumerate(items):
        if journal.accounting(item):continue
        kind=zh_labels.item_kind(item)
        detail=journal.item_notes(item,include_price=False)
        mode=journal.item_mode(item)
        if mode and mode!="无需移动":
            detail=mode+(" · "+detail if detail else "")
        photo=None if hero and row==hero[0] else photos.get((index-1,row))
        _record(pdf,journal.span(item)+"\n"+kind,journal.text(item.get("name"),"未命名地点"),detail,
                photo=photo,compact=count>=4,tight=tight,links=() if item.get("type") in ("hotel","accommodation") else _item_links(item,seen_links))



def _quiet_transfer(day,index,photos):
    """Only pure logistic days without a new venue image may share a leaf."""
    timeline=[x for x in day.get("items") or [] if not journal.accounting(x)]
    if not timeline or len(timeline)>7 or any((index-1,j) in photos for j in range(len(day.get("items") or []))):return False
    logistics={"transport","hotel","accommodation","rest","food","meal","restaurant"}
    if any(x.get("type") not in logistics for x in timeline):return False
    return any(x.get("type")=="transport" or x.get("gateway_action") or x.get("roadtrip_anchor") or (x.get("route") or {}).get("cross_city_access") for x in timeline)


def _adaptive_short_chapter(pdf,day,index,photos,seen_links,*,new_page,compact_opening,credit_reserve=0):
    """Try a larger full-frame hero only when the complete chapter fits.

    Reserve the real final credit block next to its photographs. No row, text,
    source or other venue image can be dropped by the fit test.
    """
    items=day.get("items") or [];timeline=[x for x in items if not journal.accounting(x)]
    # Do not select a meal photo as a scenic hero solely to fill empty space.
    if not any(x.get("type")=="attraction" and (index-1,i) in photos for i,x in enumerate(items)) or len(timeline)>6:
        _chapter(pdf,day,index,photos,seen_links,new_page=new_page,compact_opening=compact_opening);return
    if new_page:pdf.add_page()
    chosen=None
    hero_row=next(i for i,x in enumerate(items) if x.get("type")=="attraction" and (index-1,i) in photos)
    with Image.open(io.BytesIO(photos[index-1,hero_row][1])) as im:iw,ih=im.size
    frame=pdf.epw if len(timeline)<=3 else pdf.epw*.76
    for height in (112,98,86,74,62):
        # Do not enlarge a small photograph below a 150-dpi effective print
        # density. The whole frame remains intact (no pan/crop or upscaling).
        scale=min(frame/iw,height/ih)
        if not scale or 25.4/scale<150:continue
        with pdf.offset_rendering() as probe:
            _chapter(probe,day,index,photos,set(seen_links),new_page=False,compact_opening=compact_opening,hero_override=height)
            probe.ln(credit_reserve+4)
        if not probe.page_break_triggered:
            chosen=height;break
    _chapter(pdf,day,index,photos,seen_links,new_page=False,compact_opening=compact_opening,hero_override=chosen)


def _chapters(pdf,days,photos,seen_links,*,inline=False,adaptive_short=False,credit_reserve=0):
    """Join only consecutive sparse logistics chapters after full dry layout.

    No rows, photos, booking/source links, or route metrics are omitted. If
    either complete chronology cannot fit we render independent normal pages.
    """
    n=0
    while n<len(days):
        can_pair=(len(days)>2 and n+1<len(days) and
                  _quiet_transfer(days[n],n+1,photos) and _quiet_transfer(days[n+1],n+2,photos))
        if can_pair:
            pdf.add_page()
            with pdf.offset_rendering() as probe:
                simulated=set(seen_links)
                _chapter(probe,days[n],n+1,photos,simulated,new_page=False,paired=True)
                probe.ln(7)
                _chapter(probe,days[n+1],n+2,photos,simulated,new_page=False,paired=True)
                probe.ln(3) # keep a quiet closing margin in addition to the footer
            if not probe.page_break_triggered:
                _chapter(pdf,days[n],n+1,photos,seen_links,new_page=False,paired=True)
                pdf.ln(7)
                _chapter(pdf,days[n+1],n+2,photos,seen_links,new_page=False,paired=True)
                n+=2;continue
            _chapter(pdf,days[n],n+1,photos,seen_links,new_page=False)
        else:
            if adaptive_short and len(days)<=2:
                _adaptive_short_chapter(pdf,days[n],n+1,photos,seen_links,new_page=not (inline and n==0),compact_opening=inline and n==0,credit_reserve=credit_reserve if n==len(days)-1 else 0)
            else:_chapter(pdf,days[n],n+1,photos,seen_links,new_page=not (inline and n==0),compact_opening=inline and n==0)
        n+=1


def _lodging(pdf,v,seen_links=None, *, compact=False):
    confirmed=any(i.get("user_confirmed_hotel") is True for d in v["days"] for i in d.get("items") or [])
    if confirmed:
        _section(pdf,"02   /   STAYS","已确认住宿","房费由本人确认 · 随风未代订、未查询订单或库存。",compact=True)
    elif compact:
        _section(pdf,"02   /   STAYS","住宿与入住","参考房费 · 不代表完成预订。",compact=True)
    else:
        _section(pdf,"02   /   STAYS","夜宿之选","每一晚独立列出 · 参考房费与住客卫生评价，不等于完成预订。",compact=True)
    groups={};missing=[]
    for day in v["days"]:
        hotels=[it for it in day.get("items") or [] if it.get("type") in ("hotel","accommodation")]
        for it in hotels:groups.setdefault(_venue_key(it),[]).append((day,it))
        if not hotels and int(day.get("day") or 0)<len(v["days"]):missing.append(day)
    all_stays=[it for group in groups.values() for _,it in group]
    from . import hotel_quality
    quality=[hotel_quality.public(it) for it in all_stays]
    ratings=[q["cleanliness"] for q in quality if q["state"]=="verified" and q["cleanliness"] is not None]
    years=[q["year"] for q in quality if q["state"]=="verified" and q["year"] is not None]
    if all_stays and not compact:
        x=pdf.l_margin;y=pdf.get_y()+2;w=pdf.epw
        cols=[("住宿晚数",str(len(all_stays))+" 晚"),("卫生评分",f"{min(ratings):.1f}–{max(ratings):.1f} / 5" if ratings and len(ratings)==len(all_stays) else f"{len(ratings)}/{len(all_stays)} 晚可复核"),("最早开业",str(min(years))+" 年" if years and len(years)==len(all_stays) else f"{len(years)}/{len(all_stays)} 晚可复核")]
        for j,(label,value) in enumerate(cols):
            cx=x+j*w/3;pdf.set_xy(cx,y)
            _text(pdf,label,8,RUST,4.5,cx,w/3-3)
            _text(pdf,value,16,INK,8,cx,w/3-3,family="serif")
        pdf.set_y(y+16);_rule(pdf)
    seen_links=seen_links if seen_links is not None else set()
    for stays in groups.values():
        first=stays[0][1];dates="、".join(str(d.get("date") or "")[5:] for d,_ in stays)
        try:
            ds=[date.fromisoformat(str(d.get("date"))) for d,_ in stays]
            if len(ds)>1 and all(b-a==timedelta(days=1) for a,b in zip(ds,ds[1:])):
                dates=ds[0].strftime("%m-%d")+" 至 "+ds[-1].strftime("%m-%d")
        except (TypeError,ValueError):pass
        detail=journal.text(first.get("address"))
        if len(stays)>1:detail+=" · "+" / ".join(f"{str(d.get('date') or '')[5:]} {journal.price(it).removesuffix(' · 估算')}" for d,it in stays)
        q=hotel_quality.public(first)
        if q["state"]!="unavailable":detail+=" · "+q["note"]
        total=sum(journal.number(it.get("cost")) or 0 for _,it in stays)
        price=journal.money(total)
        if all(it.get("user_confirmed_hotel") is True for _,it in stays):
            detail+=" · 本人确认房费，随风未核订单或库存"
        if any(it.get("reference_budget_cap") for _,it in stays):
            detail+=" · 含远期订房预算上限，非实时房价或房态"
        links=_item_links(first,seen_links)
        if q["url"] and q["url"] not in seen_links:
            seen_links.add(q["url"]);links.append(("住宿公开资料",q["url"]))
        _record(pdf,f"{len(stays)} 晚\n{dates}",journal.text(first.get("name"),"住宿待定"),detail,price,links=links)
    for day in missing:_record(pdf,journal.text(day.get("date")),"住宿待确认","该晚没有住宿条目。","房费待核实")
    if not groups and len(v["days"])<=1:_text(pdf,"当日往返，无住宿安排。",11,MUTED)


def _ledger(pdf,v,seen_links=None, *, compact=False,itemized=False):
    _section(pdf,"03   /   TRAVEL EXPENSES","费用手账","参考预算，实际消费以出票与入住价格为准。",compact=True)
    if compact:
        x=pdf.l_margin;y=pdf.get_y();w=pdf.epw
        _text(pdf,journal.money(v["total"]),28,INK,12,x,w*.45,family="serif")
        pdf.set_xy(x+w*.46,y+1)
        if v["people"]:_text(pdf,"人均 "+journal.money(v["total"]/v["people"]),12,RUST,6,x+w*.46,w*.54,family="serif")
        if v["cap"]:_text(pdf,"预算上限 "+journal.money(v["cap"]),9,MUTED,4.5,x+w*.46,w*.54)
        pdf.set_y(max(y+12,pdf.get_y())+1)
        _text(pdf,journal.budget_caption(v),9,RUST if v["pending"] else MUTED,4.5)
    else:
        _text(pdf,journal.money(v["total"]),36,INK,16,family="serif")
        if v["people"]:_text(pdf,"人均 "+journal.money(v["total"]/v["people"]),13,RUST,7,family="serif")
        _text(pdf,f'预算上限 {journal.money(v["cap"])} · {journal.budget_caption(v)}',10,RUST if v["pending"] else MUTED,5)
    if v["cap"] and not compact:
        y=pdf.get_y()+2;pdf.set_fill_color(*CREAM);pdf.rect(pdf.l_margin,y,pdf.epw,2.5,"F")
        pdf.set_fill_color(*(RUST if v["total"]>v["cap"] else OLIVE))
        pdf.rect(pdf.l_margin,y,pdf.epw*min(1,max(0,v["total"]/v["cap"])),2.5,"F")
        pdf.set_y(y+6)
    # Category totals read across a single strip rather than four oversized rows.
    categories=list(v["budget"].get("breakdown",{}).items())
    if v["total"]>0:
        y=pdf.get_y()+1;xx=pdf.l_margin
        colors=(RUST,INK,(116,133,120),(198,174,131))
        for k,(_,amount) in enumerate(categories):
            part=pdf.epw*max(0,float(amount or 0))/v["total"]
            pdf.set_fill_color(*colors[k%len(colors)]);pdf.rect(xx,y,part,5,"F");xx+=part
        pdf.set_y(y+8)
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
        # Two-day field editions can afford a true itemized account. Keep each
        # charge visible on the same line as the payee, without another giant table.
        if itemized:
            if pdf.will_page_break(19):pdf.add_page()
            x=pdf.l_margin;right=x+32;width=pdf.epw-32;y=pdf.get_y()
            _text(pdf,f'第 {day.get("day")} 天',8,MUTED,4.2,x,29)
            _text(pdf,journal.money(day_total),11,INK,5.1,x,29,family="serif")
            left_end=pdf.get_y()
            pdf.set_xy(right,y)
            for it in costs:
                label=journal.text(it.get("name"));amount=journal.price(it).removesuffix(" · 估算")
                pdf.set_font("noto",size=8.8)
                label_width=width-29
                lines=pdf.multi_cell(label_width,4.5,_clean(label),dry_run=True,output="LINES")
                if pdf.will_page_break(max(5,4.5*len(lines))):pdf.add_page()
                yy=pdf.get_y()
                _text(pdf,label,8.8,MUTED,4.5,right,label_width)
                end=pdf.get_y()
                pdf.set_xy(right+label_width,yy)
                _text(pdf,amount,8.8,INK,4.5,right+label_width,29)
                pdf.set_y(max(end,pdf.get_y())+.5)
            for label,url in links:_text(pdf,label,8,RUST,4.3,right,width,link=url)
            pdf.set_y(max(left_end,pdf.get_y())+1)
            _rule(pdf)
            continue
        # A narrow daily-total column and a denser item-level breakdown.
        x=pdf.l_margin;right=x+32;width=pdf.epw-32
        pdf.set_font("noto",size=9.3)
        lines=pdf.multi_cell(width,4.65,_clean(notes),align="L",dry_run=True,output="LINES") if notes else []
        required=max(10,4.65*len(lines)+4.3*len(links))+3
        if pdf.will_page_break(required):pdf.add_page();_kicker(pdf,"DAILY EXPENSES / CONT.")
        y=pdf.get_y()
        _text(pdf,f'第 {day.get("day")} 天',8,MUTED,4.2,x,29)
        _text(pdf,journal.money(day_total),11,INK,5.1,x,29,family="serif")
        left_end=pdf.get_y()
        pdf.set_xy(right,y)
        _text(pdf,notes,9.3,MUTED,4.65,right,width)
        if links:
            for label,url in links:_text(pdf,label,8,RUST,4.3,right,width,link=url)
        pdf.set_y(max(pdf.get_y(),left_end)+1)
        _rule(pdf)
    if v["budget"].get("route_note"):
        _text(pdf,v["budget"]["route_note"],8,MUTED,4.3)


def _source_rows(result,v,cover=None):
    """One compact source block; links and legally required credit stay intact."""
    credits={}
    for day in v["days"]:
        for item in day.get("items") or []:
            url=journal.image_url(item.get("photo_source"))
            if url and url.startswith(("https://","http://")) and item.get("photo_credit"):
                credits[url]=(journal.text(item.get("name")),journal.text(item.get("photo_credit")))
    if cover:credits[cover[2]]=("封面",cover[0])
    rows=[(f"{name} · {credit}",url) for url,(name,credit) in credits.items()]
    maps=result.get("map_sources") or []
    if maps:rows.append(("地图与路线来源："+" / ".join(str(x) for x in maps),None))
    if "osm" in maps and not result.get("example"):
        rows.append(("地点数据 © OpenStreetMap contributors；估算路线与价格非实时承诺。","https://www.openstreetmap.org/copyright"))
    return rows


def _source_height(pdf, rows, *, compact=False):
    if not rows:return 0
    pdf.set_font("noto",size=8)
    lines=sum(max(1,len(pdf.multi_cell(pdf.epw,4.1,_clean(label),dry_run=True,output="LINES"))) for label,_ in rows)
    return (6.5+4.1*lines) if compact else 14+4.3*lines


def _sources(pdf,rows, *, compact=False):
    if not rows:return
    if pdf.will_page_break(_source_height(pdf,rows,compact=compact)):pdf.add_page()
    if compact:
        pdf.ln(.7)
        _text(pdf,"图片与地图来源 · 点击署名查看授权",8.5,MUTED,4.4)
        for label,url in rows:_text(pdf,label,8,MUTED,3.9,link=url or "")
    else:
        pdf.ln(1.5);_rule(pdf)
        _text(pdf,"图片与地图来源",10.5,INK,5.5,family="serif")
        _text(pdf,"点击署名可查看原始来源及授权信息。",8,MUTED,4.3)
        for label,url in rows:_text(pdf,label,8,MUTED,4.1,link=url or "")


def _guide_fits(pdf,result,v,cover=None,*,show_sources=True):
    """True only when the complete guide and quiet margin fit current page."""
    with pdf.offset_rendering() as probe:
        _guide(probe,result,v,cover,continuous=True,start_page=False,show_sources=show_sources,fitted=True)
        probe.ln(3)
    return not probe.page_break_triggered


def _guide(pdf,result,v,cover=None, *, continuous=False, start_page=False, show_sources=True, fitted=False):
    """One compact preparation checklist; attribution is a small linked appendix."""
    if start_page or not continuous or (not fitted and pdf.will_page_break(78)):pdf.add_page()
    _section(pdf,"04   /   BEFORE YOU GO","出发攻略","把出发前真正需要做的事集中在这里。",compact=continuous)
    if v["issues"]:
        _kicker(pdf,"NEEDS YOUR ATTENTION")
        for issue in v["issues"]:
            _text(pdf,"• "+str(issue),10,RUST,5.2)
    from . import preparation
    prep=preparation.build(result)
    if prep["tasks"]:
        _kicker(pdf,"PREPARATION / ACTION LIST")
        _text(pdf, (f"办理事项 {prep['total']} 项 · 未附私人状态" if prep.get("private_hidden") else f"已自行确认 {prep['done']} / {prep['total']} 项")+" · 日期是建议办理日，不是官方截止日；未代订。",9,MUTED,4.5)
        stay_requirement=journal.text((result.get("constraints") or {}).get("hotel_requirements"))
        if stay_requirement and any(t["category"]=="hotel" for t in prep["tasks"]):
            _text(pdf,"向所选酒店逐一确认住宿条件："+stay_requirement,9,INK,4.7)
        x=pdf.l_margin;right=x+29;width=pdf.epw-29
        title_h,status_h,note_h,stage_h,gap=(4.7,4,3.9,5.3,.7) if continuous else (5.1,4.4,4.2,6,1.4)
        for stage in preparation.STAGES:
            stage_tasks=[t for t in prep["tasks"] if t["stage"]==stage]
            if not stage_tasks: continue
            if not fitted and pdf.will_page_break(30): pdf.add_page();_kicker(pdf,"PREPARATION / CONT.")
            pdf.ln(gap)
            _text(pdf,stage,11,RUST,stage_h,family="serif")
            for task in stage_tasks:
                title=f"{task['title']}（{task['when']}）"
                status=("办理建议 · "+task["action"].removeprefix("已") if prep.get("private_hidden") else "已自行确认" if task["done"] else "未标记 · "+task["action"].removeprefix("已"))
                note=task.get("source_note") or (task["detail"] if task["category"] in ("dietary","comfort") else "")
                pdf.set_font("noto",size=9.7)
                lines=pdf.multi_cell(width,title_h,_clean(title),dry_run=True,output="LINES")
                pdf.set_font("noto",size=8)
                note_lines=pdf.multi_cell(width,note_h,_clean(note),dry_run=True,output="LINES") if note else []
                height=title_h*max(1,len(lines))+status_h+note_h*len(note_lines)+2
                if pdf.will_page_break(height):
                    pdf.add_page();_kicker(pdf,"PREPARATION / CONT.");_text(pdf,stage,10,RUST,5.5)
                y=pdf.get_y()
                _text(pdf,task["due"] or "日期确定后",9,MUTED,title_h,x,27)
                pdf.set_xy(right,y)
                _text(pdf,title,9.7,INK,title_h,right,width)
                _text(pdf,status,8,MUTED,status_h,right,width)
                if note:_text(pdf,note,8,MUTED,note_h,right,width,link=(task.get("booking_window") or {}).get("source"))
                pdf.ln(.6)
        _text(pdf,"每日行程中的来源链接可供办理参考；在随风行前准备页标记实际完成情况。",8,MUTED,4.2)
        pdf.ln(2)
        _rule(pdf)
    tips=list(dict.fromkeys(str(t).strip() for t in v["tips"] if str(t).strip()))
    # The model's day-by-day recap predates final venue selection. It duplicates the
    # authoritative itinerary and can refer to superseded hotels; never publish it.
    tips=[t for t in tips if not t.startswith(("简短攻略：","简短攻略:","本次根据地图候选自动排程"))]
    if not tips: tips=["保存离线手册及购票订单，出发日查看天气预报。"]
    for entry in result.get("guide_tips") or []:
        if isinstance(entry,dict):
            title=journal.text(entry.get("title") or entry.get("category"))
            body=journal.text(entry.get("text") or entry.get("body") or entry.get("note"))
            if body:
                relevant=preparation.filter_execution_tip(result,(title+"：" if title else "")+body)
                if relevant:tips.append(relevant)
        elif entry:
            relevant=preparation.filter_execution_tip(result,str(entry))
            if relevant:tips.append(relevant)
    # The self-arranged meal condition already appears in the timeline, cost
    # ledger and preparation task. Keep safety/weather notes without repeating
    # identical scope text as a separate mostly-empty page.
    if (result.get("constraints") or {}).get("self_arranged_meals"):
        tips=[t for t in tips if not t.startswith(("本次餐食由你自行落实","按真实地点导航。用餐内容和地点由本人决定"))]
    tips=list(dict.fromkeys(tips))
    if tips:
        pdf.set_font("noto",size=9)
        first_lines=pdf.multi_cell(pdf.epw-13,4.3,_clean(tips[0]),dry_run=True,output="LINES")
        if pdf.will_page_break(6+4.3*max(1,len(first_lines))+3.2):pdf.add_page()
        _kicker(pdf,"TRAVEL NOTES")
    # A short numbered checklist, not a separate repeated title for every sentence.
    for n,tip in enumerate(tips,1):
        # Preflight the full copy column before drawing the number. Otherwise the
        # number auto-breaks, the saved previous-page y creates an orphan page.
        pdf.set_font("noto",size=9)
        lines=pdf.multi_cell(pdf.epw-13,4.3,_clean(tip),dry_run=True,output="LINES")
        if pdf.will_page_break(max(1,len(lines))*4.3+1.2):
            pdf.add_page();_kicker(pdf,"TRAVEL NOTES / CONT.")
        pdf.ln(.6);y=pdf.get_y();x=pdf.l_margin
        _text(pdf,f"{n:02d}",9,RUST,4.3,x,12,family="serif")
        pdf.set_xy(x+13,y)
        _text(pdf,tip,9,INK,4.3,x+13,pdf.epw-13)
    pdf.ln(2);_rule(pdf)
    if not continuous:
        _text(pdf,"订票、预约与价格",13,INK,6.5,family="serif")
        _text(pdf,"每日行程中的「购票参考 / 门票信息 / 房价参考 / 航班时刻」可直接点击；请按实际库存与出票、入住政策完成预订。",9,MUTED,4.8)
    elif not prep["tasks"]:
        _text(pdf,"每日行程中的来源链接可供订票与预约参考；未代订。",8,MUTED,4.2)
    if show_sources:_sources(pdf,_source_rows(result,v,cover),compact=continuous)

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

def editorial_feature(result, *, photos=None):
    """Same independently licensed cover across surfaces, never a venue duplicate.

    On interactive surfaces inspect existing verified images only. Missing cache
    or uncertain identity means typography, not an extra remote image request.
    The PDF supplies its already-validated images to the same deduplication gate.
    """
    cover=place_sources.editorial_cover(result)
    if not cover:return None
    caption,data,source=cover
    if not source.startswith("https://commons.wikimedia.org/wiki/") or "CC BY" not in caption:return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            if max(im.size)<900 or min(im.size)<360:return None
            im.verify()
        sig=_photo_signature(data)
        if photos is None:
            photos={}
            for n,i,item in photo_locations((result.get("itinerary") or {}).get("days") or []):
                url=journal.image_url(item.get("journal_photo"))
                if item.get("photo_checked") is not True or not url:return None
                if source==item.get("photo_source"):return None
                raw=_fetch_photo(url) if url.startswith("data:image/jpeg;base64,") else (_PHOTO_CACHE.get(url) or _read_cached_photo(url))
                if not raw:return None
                photos[n,i]=(item.get("name"),raw)
        if any((sig^_photo_signature(row[1])).bit_count()<=5 for row in photos.values()):return None
    except (OSError,ValueError,TypeError):return None
    return cover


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

def fetch_place_photos(days, city="", *, enrich=False, annotate=False, record_selected=False):
    """One full-frame source photo per unique venue; reject duplicate pixels/near duplicates.

    A targeted verified revision may record its new selected source pointer without
    changing the previously checked photos of any unaffected venue.
    """
    previous={}
    if enrich or annotate or record_selected:
        for day in days:
            for it in day.get("items") or []:
                previous[id(it)]=it.get("journal_photo")
                if enrich:
                    it["journal_photo"]=""
                    it["photo_checked"]=True
    def selected(it,url,meta):
        if enrich or annotate or record_selected:
            if enrich:it["photos"]=[url];it["journal_photo"]=url
            if record_selected:it["journal_photo"]=url;it["photo_checked"]=True
            if meta:
                it["photo_credit"]=meta["credit"];it["photo_source"]=meta["photo_url"]
            elif url!=previous.get(id(it)):
                it.pop("photo_credit",None);it.pop("photo_source",None)
    locations=list(photo_locations(days))
    def gather(loc):
        n,i,it=loc
        urls=[journal.image_url(u) for u in it.get("photos") or [] if journal.image_url(u)]
        def first(xs):
            for url in xs:
                data=_fetch_photo(url)
                if data: return [(url,data,None)]
            return []
        if record_selected and it.get("photo_checked") and journal.image_url(previous.get(id(it))):
            # Unaffected places keep their exact originally approved picture. A
            # missing original or duplicate must fail the candidate, not silently
            # replace another stop's photograph to make the new point pass.
            return first([previous[id(it)]])
        verified=place_sources.image(it,city)
        # Use the source-cited local photo if available; no unnecessary map image download.
        if verified:
            u,meta=verified
            data=_fetch_photo(u)
            if data:
                return [(u,data,meta)]
        found=first(urls[:4])
        if not found and enrich:
            urls=_find_photo_candidates(it,city)
            found=first(urls[:8])
        return found
    with ThreadPoolExecutor(max_workers=6) as pool:
        choices=list(pool.map(gather,locations))
    out={}; signatures=[]; missing=[]
    for (n,i,it),options in zip(locations,choices):
        for url,data,meta in options:
            sig=_photo_signature(data)
            if any((sig^existing).bit_count()<=5 for existing in signatures): continue
            signatures.append(sig)
            out[n,i]=(it["name"],data)
            selected(it,url,meta)
            break
        else:
            # Try remaining same-venue URLs if the preferred image duplicated another site.
            found=False
            if options and not (record_selected and it.get("photo_checked") and journal.image_url(previous.get(id(it)))):
                alt=[journal.image_url(u) for u in it.get("photos") or []]
                for url in alt:
                    if not url or url==options[0][0]: continue
                    data=_fetch_photo(url)
                    if not data: continue
                    sig=_photo_signature(data)
                    if any((sig^existing).bit_count()<=5 for existing in signatures): continue
                    out[n,i]=(it["name"],data); signatures.append(sig); found=True
                    selected(it,url,None)
                    break
            if not found: missing.append(it["name"])
    return out,missing

def _press_photo(data):
    """Full pixel dimensions and framing; avoid needlessly large delivery PDFs."""
    with Image.open(io.BytesIO(data)) as image:
        b=io.BytesIO()
        image.convert("RGB").save(b,format="JPEG",quality=92,optimize=True)
        output=b.getvalue()
    return output if len(output)<len(data) else data


def build_itinerary_pdf(result: dict[str,Any], *, strict=False) -> bytes:
    """Compact continuous magazine, one image per distinct visited location."""
    if strict:
        journal.require_release(result)
    # Export-local annotations reflect the exact embedded photograph. The
    # original released itinerary (and carry-on HTML) remains unchanged.
    from copy import deepcopy
    result=deepcopy(result)
    v=journal.overview(result)
    photos,missing=fetch_place_photos(v["days"],v["city"],annotate=True)
    if strict and missing:
        raise journal.ReleaseError("图片清晰度或完整性未通过："+ "、".join(missing))
    pdf=_ItineraryPDF(v["city"]+" · 私人旅行杂志")
    cover=editorial_feature(result,photos=photos)
    feature=cover[:2] if cover else None
    photos={key:(name,_press_photo(data)) for key,(name,data) in photos.items()}
    if feature:feature=(feature[0],_press_photo(feature[1]))
    short=1<=v["count"]<=2
    inline=short and not feature
    if inline:
        pdf.add_page()
        _edition_header(pdf,v,result)
    else:
        _cover(pdf,result,v,feature)
    _route_atlas(pdf,v,result)
    seen_links=set()
    source_rows=_source_rows(result,v,cover if feature else None)
    credit_reserve=_source_height(pdf,source_rows,compact=True) if short and source_rows else 0
    _chapters(pdf,v["days"],photos,seen_links,inline=inline,adaptive_short=short,credit_reserve=credit_reserve)
    # A compact credit block belongs beside the images if the final route page
    # has room, rather than creating a nearly empty page after the notes.
    sources_on_route=bool(short and source_rows and not pdf.will_page_break(_source_height(pdf,source_rows,compact=True)))
    if sources_on_route:_sources(pdf,source_rows,compact=True)
    has_stays=any(True for _ in journal.stays(v["days"])) or v["missing_stays"]
    # Short books keep related logistics together; long books keep their
    # existing independent chapters. An empty stay chapter is never created.
    pdf.add_page()
    if has_stays:
        _lodging(pdf,v,seen_links,compact=short)
        if not short or pdf.will_page_break(105):pdf.add_page()
    _ledger(pdf,v,seen_links,compact=short,itemized=v["count"]==2)
    fitted=False
    if v["count"]==2:
        # Keep section hierarchy but do not force another page if the actual
        # complete guide, including source credits, fits with a quiet margin.
        fitted=_guide_fits(pdf,result,v,cover if feature else None,show_sources=not sources_on_route)
    _guide(pdf,result,v,cover if feature else None,continuous=short,start_page=v["count"]==2 and not fitted,show_sources=not sources_on_route,fitted=fitted)
    return bytes(pdf.output())
