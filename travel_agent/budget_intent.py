"""Overall-trip money semantics, separated from room/rental/meal unit prices."""
from __future__ import annotations

import re
from decimal import Decimal,InvalidOperation

_CN={"零":0,"〇":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}
_UNITS={"十":10,"百":100,"千":1000,"万":10000}
_ARABIC=r"\d{1,12}(?:\.\d{1,2})?(?:\s*(?:万(?:\d{1,4}[千百十]?)?|千(?:\d{1,3}[百十]?)?|百(?:\d{1,2}十?)?|[wWkK]))?"
_CHINESE=r"[零〇一二两三四五六七八九十百千万]{1,14}"
_AMOUNT=rf"(?P<amount>(?<![\d.零〇一二两三四五六七八九十百千万wWkK])(?:{_ARABIC}|{_CHINESE}))(?![\d.零〇一二两三四五六七八九十百千万wWkK])"
_Q=r"(?:总共|一共|共计|合计|总计|上限|不超过|不能超过|不得超过|不超|不高于|最多|最高|控制在|改成|改为|改到|调整为|调整到|以内|以下|封顶|大约|大概|差不多|约|为|是|在|¥|￥)"
_BEFORE=rf"(?P<qual>(?:\s*{_Q})*)\s*"
_AFTER=r"(?P<tail>(?:\s*(?:元|块钱|块|人民币|左右|上下|以内|以下|封顶|不超过|为上限))*)"
_HARD=("上限","不超过","不能超过","不得超过","不超","不高于","最多","最高","以内","以下","封顶")
_APPROX=("约","大概","差不多","左右","上下")
_PER=re.compile(r"(?:人均总预算|每人总预算|人均预算|每人预算|人均|每人)"+_BEFORE+_AMOUNT+_AFTER)
_TOTAL=re.compile(r"(?P<label>全团总预算|全程总预算|总预算|预算总额|全程预算|全团预算|总花费|总费用|全程费用|预算|花费|费用)"+_BEFORE+_AMOUNT+_AFTER)
_BARE=re.compile(_BEFORE+_AMOUNT+r"\s*(?:元|块钱|块|人民币)"+_AFTER)
_ITEM_PREFIX=re.compile(r"(?:酒店|住宿|房费|机票|航班|车票|租车|餐饮|餐费|饭钱|吃饭|早餐|午餐|晚餐|门票|停车|打车|景点|每晚|每日|每天|每餐|单晚|单日|单程|单次)\s*(?:的\s*)?$")
_ITEM_CLAUSE=re.compile(r"(?:酒店|住宿|房费|机票|航班|车票|租车|餐饮|餐费|饭钱|吃饭|早餐|午餐|晚餐|门票|停车|打车|景点)(?:的)?\s*(?:预算|费用|花费|每晚|每人|单程|价格)|每晚|每日|每天|每餐|单晚|单日|单程")


def _amount(value):
    s=re.sub(r"\s+","",value or "")
    m=re.fullmatch(r"(\d{1,12}(?:\.\d{1,2})?)([万千百wWkK]?)",s)
    if m:
        try:return float(Decimal(m[1])*{"万":10000,"w":10000,"W":10000,"千":1000,"k":1000,"K":1000,"百":100}.get(m[2],1))
        except (InvalidOperation,ValueError):return None
    # Mixed written amounts such as 1万5千/1万5/1万5000, with no
    # intervening whitespace where a following traveler count could be mistaken.
    mixed=re.fullmatch(r"(\d{1,12}(?:\.\d{1,2})?)(万|千|百)(\d{1,4})(千|百|十)?",s)
    if mixed:
        scale=_UNITS[mixed[2]];tail=int(mixed[3])
        if mixed[4]:
            factor=_UNITS[mixed[4]]
            if factor>=scale or tail*factor>=scale:return None
            remainder=tail*factor
        elif len(mixed[3])==1:remainder=tail*scale//10
        elif len(mixed[3])==len(str(scale))-1 and tail<scale:remainder=tail
        else:return None
        return float(Decimal(mixed[1])*scale+remainder)
    if not s or any(c not in _CN and c not in _UNITS for c in s):return None
    if len(s)==1 and s in _CN:return float(_CN[s])
    # Conventional sections and common Chinese price shorthand: 一万五=15000,
    # 一万零五=10005. Never match only the front of a longer amount.
    total=section=0;pending=None;prior=100000;zero=False;used_unit=False
    for c in s:
        if c in _CN:
            if _CN[c]==0:
                if pending is not None:return None
                zero=True
            else:
                if pending is not None:return None
                pending=_CN[c]
            continue
        n=_UNITS[c];used_unit=True
        if n==10000:
            if prior==10000:return None
            section+=pending or 0
            if not section:return None
            total+=section*10000;section=0;pending=None;prior=10000;zero=False
            continue
        if n>=prior:return None
        if pending is None:
            if n!=10 or section or total:return None
            pending=1
        section+=pending*n;pending=None;prior=n;zero=False
    if not used_unit:return None
    if pending is not None:section+=pending*(prior//10 if prior>=100 and not zero else 1)
    return float(total+section)


def _row(match,kind,labelled):
    value=_amount(match.group("amount"))
    if value is None:return None
    qual=(match.group("qual") or "")+(match.group("tail") or "")
    # An approximate word is never permission when a hard limit was stated.
    hard=any(w in qual for w in _HARD)
    return dict(kind=kind,value=value,hard=hard,approx=not hard and any(w in qual for w in _APPROX),labelled=labelled or any(w in qual for w in ("总共","一共","共计","合计","总计")),revision=any(w in qual for w in ("改成","改为","改到","调整为","调整到")))


def details(text):
    # Only remove true thousands separators, not a separator between two
    # different prices. Keep punctuation splitting for actual clauses.
    raw=re.sub(r"(?<!\d)\d{1,3}(?:,\d{3})+(?!\d)",lambda m:m[0].replace(",",""),str(text or ""))
    entries=[]
    def append(row,prefix=""):
        if row["revision"] or re.search(r"(?:现在|改成|改为|改到|调整为|调整到)\s*$",prefix):
            entries[:]=[x for x in entries if x["kind"]!=row["kind"]]
        entries.append(row)
    for clause in re.split(r"[，,。；;！!？?\n]",raw):
        used=[]
        for m in _PER.finditer(clause):
            prefix=clause[:m.start()]
            if _ITEM_PREFIX.search(prefix):continue
            if (row:=_row(m,"per",True)):append(row,prefix);used.append(m.span())
        for m in _TOTAL.finditer(clause):
            prefix=clause[:m.start()]
            if re.search(r"(?:人均|每人)\s*$",prefix):continue
            label=m.group("label")
            if _ITEM_PREFIX.search(prefix) and not label.startswith(("总","全程","全团","预算总额")):continue
            if any(m.start()<end and m.end()>start for start,end in used):continue
            if (row:=_row(m,"total",True)):append(row,prefix);used.append(m.span())
        if re.search(r"人均|每人",clause) or _ITEM_CLAUSE.search(clause):continue
        for m in _BARE.finditer(clause):
            if any(m.start()<end and m.end()>start for start,end in used):continue
            if _ITEM_PREFIX.search(clause[:m.start()]):continue
            if (row:=_row(m,"total",False)):append(row,clause[:m.start()])
    # Once the traveler supplies a labeled overall/per-person budget, a bare
    # incidental currency amount is not a second whole-trip cap. Keep clear
    # independent hard limits and amounts explicitly tagged as group totals.
    if any(x["labelled"] for x in entries):
        entries=[x for x in entries if x["labelled"] or x["hard"]]
    def pick(kind):
        a=[row for row in entries if row["kind"]==kind]
        if not a:return None
        labelled=[row for row in a if row["labelled"]]
        hard=[row for row in a if row["hard"]]
        if hard:return min(row["value"] for row in hard)
        return (labelled or a)[-1]["value"]
    return dict(per_person=pick("per"),budget=pick("total"),entries=entries)


def group_hard_cap(report,people):
    limits=[x["value"]*(people if x["kind"]=="per" else 1) for x in report["entries"] if x["hard"] or not x["approx"]]
    return min(limits) if limits else None


def flexible(report,target,people):
    # Only the relevant amount's own explicit approximate qualifier may permit
    # a bounded reference uplift. "8天左右" never enters these money entries.
    return any(x["approx"] and abs(x["value"]*(people if x["kind"]=="per" else 1)-target)<0.01
               for x in report["entries"])


def _positive(value):
    if isinstance(value,bool):return None
    try:
        n=float(value)
        return n if 0<n<1e12 else None
    except (TypeError,ValueError,OverflowError):return None


def issue(raw, *, request=None):
    """Require enough information to honor an explicit group money limit."""
    from . import natural
    raw=raw or {};text=str(request if request is not None else raw.get("request") or raw.get("idea") or "")
    report=details(text)
    if raw.get("confirmed") is True:
        if _positive(raw.get("budget")) is None:return "请确认大于零的全团总预算。"
        return ""
    if raw.get("budget_reference") is True:return "预算金额或口径尚未确认，请选择实际全团预算。"
    per=report["per_person"];total=report["budget"]
    for kind in ("total","per"):
        exact={x["value"] for x in report["entries"] if x["kind"]==kind and x["labelled"] and not x["approx"] and not x["hard"]}
        if len(exact)>1:return "原话出现多个不同预算金额，请确认本次实际金额和口径。"
    if per is not None and per<=0 or total is not None and total<=0:
        return "请确认大于零的预算金额；不会将明确的零预算默认为有偿行程预算。"
    if per is None and total is None and raw.get("budget") is not None and _positive(raw.get("budget")) is None:
        return "预算金额无效，请确认实际全团总预算。"
    if per is None and total is None and _positive(raw.get("budget")) is None and re.search(r"(?:总预算|预算上限|人均预算)[^，。；;\\n]{0,12}[0-9零〇一二两三四五六七八九十百千万]",text):
        return "无法完整识别原话的预算金额，请明确全团总额或人均金额。"
    named_people=natural.extract_people(text)[0]
    people=named_people or _positive(raw.get("people"))
    if per is not None and not people:
        return "请先确认本次同行人数，才能把人均预算准确换算成全团总额。"
    if per is not None and total is not None and people:
        target=per*people;hard=group_hard_cap(report,people)
        if hard is not None and target>hard+0.01:
            return "原话的人均金额乘以人数超过明确总预算硬上限，请统一全团金额。"
        per_hard=any(x["kind"]=="per" and (x["hard"] or not x["approx"]) for x in report["entries"])
        if per_hard and total>target+0.01 and not any(x["kind"]=="total" and x["hard"] for x in report["entries"]):
            return "原话的全团金额与人均预算硬上限冲突，请统一预算口径。"
    return ""


def hard_cap(raw,report,people,target):
    """Keep a user hard cap independent of route heuristics or approximate goals."""
    raw=raw or {}
    entered=_positive(raw.get("budget"))
    if raw.get("confirmed") is True:
        return entered
    hard=group_hard_cap(report,people)
    previous=_positive(raw.get("budget_hard_cap"))
    if previous is not None:hard=min(hard,previous) if hard is not None else previous
    if _positive(raw.get("budget_target")) is not None and entered is not None:
        hard=min(hard,entered) if hard is not None else entered
    explicit=report["per_person"] is not None or report["budget"] is not None
    if not flexible(report,target,people) and (explicit or entered is not None):
        hard=min(hard,target) if hard is not None else target
    return hard if hard is not None and hard>0 else None


def effective_cap(constraints):
    """Both planning and final checks honor the tighter independently stored cap."""
    c=constraints or {}
    caps=[n for value in (c.get("budget"),c.get("budget_hard_cap")) if (n:=_positive(value)) is not None]
    return min(caps,default=0.)
