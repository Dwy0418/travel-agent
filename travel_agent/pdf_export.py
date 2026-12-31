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
from datetime import date
from pathlib import Path
from typing import Any

import requests
from fpdf import FPDF
from fpdf.enums import TableBordersLayout
from fpdf.fonts import FontFace
from PIL import Image, ImageOps

from . import config, tools, zh_labels, journal

_logger = logging.getLogger("travel_agent.detail")

ASSET_DIR = Path(__file__).resolve().parent / "assets"
FONT_PATH = ASSET_DIR / "NotoSansSC-Regular.otf"
APP_NAME = "TRAVEL AGENT · AI 旅行规划师"

PHOTO_TIMEOUT = (3, 8)          # 连接 3s / 读取 8s：慢图不拖死整份 PDF
PHOTO_MAX_BYTES = 3 * 1024 * 1024
PHOTO_MAX_WIDTH = 1200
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


def _fetch_photo(url: str, aspect: float = 1.5) -> bytes | None:
    """服务端取高德图，超时 / 非图片 / 过大一律返回 None 走占位图。"""
    url = str(url or "")
    if not url.lower().startswith(("http://", "https://")):
        return None
    try:
        resp = requests.get(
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
        image = image.convert("RGB")
    except Exception:  # noqa: BLE001 - 坏图直接占位
        return None
    ratio = PHOTO_MAX_WIDTH / max(image.width, 1)
    if ratio < 1:
        image = image.resize((PHOTO_MAX_WIDTH, max(1, int(image.height * ratio))), Image.LANCZOS)
    # 按版面格子的宽高比裁切，避免图片两侧留白或被拉伸
    target_h = int(round(image.width / max(aspect, 0.2)))
    if image.height > target_h:
        top = (image.height - target_h) // 2
        image = image.crop((0, top, image.width, top + target_h))
    else:
        target_w = int(round(image.height * aspect))
        if target_w < image.width:
            left = (image.width - target_w) // 2
            image = image.crop((left, 0, left + target_w, image.height))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=84, optimize=True)
    return buffer.getvalue()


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
        self.cell(self.epw*.76, 6, "行程为规划建议 · 出发前核对开放、预约、路况和实际价格")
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
    x,y=pdf.l_margin,pdf.get_y()
    width=pdf.epw
    if featured and featured[1]:
        name,photo=featured
        # Our cached JPEG is cropped for this editorial aspect. Keep the photo sharp, not stretched.
        with Image.open(io.BytesIO(photo)) as im:
            fitted=ImageOps.fit(im,(1000,max(1,int(1000*height/width))),Image.Resampling.LANCZOS)
            crop=io.BytesIO();fitted.save(crop,format="JPEG",quality=85)
        pdf.image(io.BytesIO(crop.getvalue()),x=x,y=y,w=width,h=height)
        pdf.set_y(y+height+2)
        _text(pdf,"图像 · "+name+"（地图地点配图）",8,MUTED,4.7)
    else:
        # Editorial blank artwork is explicitly not a destination photo.
        pdf.set_fill_color(211,219,205)
        pdf.rect(x,y,width,height,"F")
        pdf.set_draw_color(165,183,161)
        pdf.set_line_width(.45)
        for off in (0,7,14):
            pdf.ellipse(x+width*.40+off,y+6,width*.56-off,height-13)
        pdf.set_xy(x+8,y+height-14)
        pdf.set_font("Times",style="I",size=17)
        pdf.set_text_color(*OLIVE)
        pdf.cell(width-16,6,"A place to remember.")
        pdf.set_y(y+height+2)
        _text(pdf,"本日暂无可用地点照片 · 留白等候真实风景",8,MUTED,4.7)
    pdf.ln(2)


def _section(pdf, kicker, title, subtitle=""):
    pdf.add_page()
    _kicker(pdf,kicker)
    _text(pdf,title,28,INK,13)
    if subtitle:
        _text(pdf,subtitle,10,MUTED,5.8)
    pdf.ln(3)
    _rule(pdf)


def _record(pdf, left, title, detail="", price=None):
    """A split timeline / ledger row with measured wrapping and natural page breaks."""
    x=pdf.l_margin
    right=x+36
    width=pdf.epw-36
    pdf.set_font("noto",size=13)
    title_lines=pdf.multi_cell(width,6.7,_clean(title),dry_run=True,output="LINES")
    pdf.set_font("noto",size=9)
    detail_lines=pdf.multi_cell(width,4.7,_clean(detail),dry_run=True,output="LINES") if detail else []
    need=max(12,6.7*max(1,len(title_lines))+4.7*len(detail_lines)+(5.3 if price else 0))+5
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
    pdf.set_y(max(ly,pdf.get_y())+3)
    _rule(pdf)


def _cover(pdf, result, v, feature):
    pdf.add_page()
    _kicker(pdf,"PRIVATE EDITION    /    VOL. 01")
    _text(pdf,v["city"].removesuffix("市"),39,INK,17)
    _text(pdf,f'{v["count"] or 1} 天 · 私人旅行杂志',21,RUST,10)
    _text(pdf, "  /  ".join(filter(None,(v["start"],str(v["people"])+" 人同行",v["pace"]))),10,MUTED,5.5)
    pdf.ln(6)
    _photo_block(pdf,feature,height=90)
    _kicker(pdf,"THE JOURNEY")
    _text(pdf,v["status"],15,RUST,8)
    if v["origin"]:
        _text(pdf,f'{v["origin"]} → {v["city"]}',10,MUTED,5)
    _text(pdf,v["summary"][:150]+("…" if len(v["summary"])>150 else "") if v["summary"] else "时间、地点、住宿与费用集中在这本专属手册。途中有变时，以调整后的最新行程为准。",11,INK,5.8)
    pdf.ln(5)
    _rule(pdf)
    _text(pdf,f'已计价小计 {journal.money(v["total"])}   /   预算 {journal.money(v["cap"])}',17,INK,8)
    _text(pdf,journal.budget_caption(v),10,RUST if v["pending"] else MUTED,5.2)
    _text(pdf,"01 每日行程    02 住宿    03 费用手账    04 出发攻略",8,MUTED,5)


def _chapter(pdf, day, index, feature):
    _section(pdf,f"DAY {index:02d}  /  THE ROUTE",
             journal.day_title(day),
             f'第 {index} 天 · {journal.text(day.get("date"),"日期待定")} · {journal.weather(day)}')
    _photo_block(pdf,feature,height=66)
    _kicker(pdf,"YOUR TIMELINE")
    for item in day.get("items") or []:
        if journal.accounting(item):
            continue # All accounting entries remain in the separate expense ledger.
        kind=zh_labels.item_type(item.get("type"))
        detail=journal.item_notes(item)
        mode=zh_labels.transport(item.get("transport"))
        if mode and mode!="无需移动":
            detail=mode+(" · "+detail if detail else "")
        _record(pdf,journal.span(item)+"\n"+kind,journal.text(item.get("name"),"未命名地点"),detail)
    day_cost=tools.summarize_cost({"days":[day]})
    _text(pdf,f'当日小计 {journal.money(day_cost.get("total",0))} · 待核实 {day_cost.get("missing_count",0)} 项；详见费用手账',9,MUTED,5)


def _lodging(pdf,v):
    _section(pdf,"02   /   STAYS","住宿","逐晚核对入住、地点与房费；规划建议不等于完成预订。")
    found=0
    for day in v["days"]:
        hotels=[it for it in day.get("items") or [] if it.get("type") in ("hotel","accommodation")]
        for it in hotels:
            found+=1
            _record(pdf,journal.text(day.get("date"),f'第 {day.get("day")} 天'),journal.text(it.get("name"),"住宿待定"),journal.item_notes(it),journal.price(it))
        if not hotels and int(day.get("day") or 0)<len(v["days"]):
            _record(pdf,journal.text(day.get("date"),"日期待定"),"住宿待确认","该晚尚无住宿安排，不能视为已预订或免费。","房费待核实")
    if not found and len(v["days"])<=1:
        _text(pdf,"本行程尚无住宿条目。若需过夜，请先核对住宿和费用。",11,MUTED)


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
    _kicker(pdf,"ITEM BY ITEM")
    for _,day,it in tools.iter_cost_items({"days":v["days"]}):
        if pdf.will_page_break(22): pdf.add_page()
        desc=journal.text(it.get("price_note")) or journal.text(it.get("price_source")) or ("价格待核实" if journal.price_pending(it) else "")
        _record(pdf,f'第 {day.get("day")} 天',journal.text(it.get("name"),"未命名费用"),desc,journal.price(it))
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
        _record(pdf,"01","核对实际情况","出发前确认预约、营业时间、天气、交通和住宿。")
    for entry in result.get("guide_tips") or []:
        if isinstance(entry,dict):
            _record(pdf,"攻略",journal.text(entry.get("title") or entry.get("category"),"旅行提示"),journal.text(entry.get("text") or entry.get("body") or entry.get("note")))
        elif entry:
            _text(pdf,entry,10,MUTED)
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


def build_itinerary_pdf(result: dict[str,Any]) -> bytes:
    """A4 private travel magazine; a cover, independent day chapters, lodging, costs and guide."""
    v=journal.overview(result)
    photos=fetch_journal_photos(v["days"])
    feature=next(iter(photos.values()),None)
    pdf=_ItineraryPDF(v["city"]+" · 私人旅行杂志")
    _cover(pdf,result,v,feature)
    for n,d in enumerate(v["days"]):
        _chapter(pdf,d,n+1,photos.get(n))
    _lodging(pdf,v)
    _ledger(pdf,v)
    _guide(pdf,result,v)
    return bytes(pdf.output())
