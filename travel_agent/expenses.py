"""Private, manually recorded trip spending; never itinerary price evidence.

Separate transactional local storage. Precise plan edition and local archive
identity isolate revisions, while marking preparation/visit completion does not
create a different ledger. No payment providers, account linking or export.
"""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import sqlite3

from . import journal, store

CATEGORIES=('餐饮','交通','住宿','景点','购物','其他')
MAX_RECORDS=500
MAX_CENTS=100_000_000

class ExpenseError(ValueError):
    pass


def _key(result):
    if not result.get('release_checked') or journal.release_problems(result):
        raise ExpenseError('仅对本机已验收的正式行程记录实际消费。')
    ident=str(result.get('_local_id') or '')
    if not ident or len(ident)>80:raise ExpenseError('请先保存本机正式原件，再记录实际消费。')
    c=result.get('constraints') or {};days=(result.get('itinerary') or {}).get('days') or []
    fields=('type','name','start','end','address','lat','lng','cost','cost_basis','long_haul','gateway_action')
    route_fields=('from','mode','minutes','distance_m','cost_yuan','provider','depart_at')
    route=[(d.get('day'),d.get('date'),[{**{k:x.get(k) for k in fields},'route':{k:(x.get('route') or {}).get(k) for k in route_fields}} for x in d.get('items') or []]) for d in days]
    payload=(ident,{k:c.get(k) for k in ('city','origin','start_date','days','people','rooms','budget','local_self_drive','transport_mode')},route,journal.overview(result)['total'])
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()


def _db_path():return store.data_dir()/'actual_expenses.sqlite3'


def _connect():
    path=_db_path();path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=5)
    db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS entries (ledger TEXT NOT NULL, id TEXT NOT NULL, day TEXT NOT NULL, category TEXT NOT NULL, label TEXT NOT NULL, cents INTEGER NOT NULL, created TEXT NOT NULL, PRIMARY KEY(ledger,id))')
    db.execute('CREATE TABLE IF NOT EXISTS splits (ledger TEXT NOT NULL, id TEXT NOT NULL, payer INTEGER NOT NULL, participants TEXT NOT NULL, PRIMARY KEY(ledger,id))')
    return db


def _record_id(value):
    value=str(value or '')
    if not re.fullmatch(r'[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',value):raise ExpenseError('记录编号无效。')
    return value


def _clean(label,amount,day,category):
    label=' '.join(str(label or '').split())
    if not label or len(label)>60:raise ExpenseError('请输入1–60字的消费用途，不要填写付款账号、卡号或凭据。')
    if re.search(r'(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)',label):raise ExpenseError('用途中不要记录卡号或支付凭据。')
    if category not in CATEGORIES:raise ExpenseError('请选择消费分类。')
    try:
        value=str(amount)
        if not re.fullmatch(r"\d{1,7}(?:\.\d{1,2})?",value):raise ValueError
        raw=Decimal(value);cents=raw*100
        if not raw.is_finite() or cents!=cents.to_integral_value() or not 0<cents<=MAX_CENTS:raise ValueError
        parsed=date.fromisoformat(str(day))
        if not 2000<=parsed.year<=2100:raise ValueError
    except (ValueError,InvalidOperation,OverflowError):raise ExpenseError('请输入正确日期和正数人民币金额，最多两位小数，单笔不超过100万元。') from None
    return label,int(cents),parsed.isoformat(),category


def group_size(result):
    n=(result.get('constraints') or {}).get('people',1)
    return n if type(n) is int and 2<=n<=50 else 0


def _split_values(n,payer,participants):
    if not n or type(payer) is not int or not isinstance(participants,list):
        raise ExpenseError('请在正式多人行程中明确选择垫付人与参与分摊的同行者。')
    if payer==0 and not participants:return 0,[]
    if not 1<=payer<=n or not participants or len(participants)>n or any(type(v) is not int or not 1<=v<=n for v in participants) or len(set(participants))!=len(participants):
        raise ExpenseError('请明确选择一个实际垫付者和至少一个有效且不重复的分摊同行者。')
    return payer,sorted(participants)


def _group(result,rows,splits):
    n=group_size(result)
    if not n:return None,{}
    paid=[0]*(n+1);share=[0]*(n+1);allocated=0;details={}
    for r in rows:
        data=splits.get(r['id'])
        if data is None:continue
        try:payer,people=_split_values(n,data[0],json.loads(data[1]))
        except (ExpenseError,ValueError,TypeError):continue
        if not payer:continue
        cents=r['cents'];allocated+=cents;paid[payer]+=cents;base,extra=divmod(cents,len(people))
        each=[{'member':v,'cents':base+(i<extra)} for i,v in enumerate(people)]
        for x in each:share[x['member']]+=x['cents']
        details[r['id']]={'payer':payer,'participants':people,'shares':each}
    total=sum(r['cents'] for r in rows)
    return {'member_count':n,'allocated_cents':allocated,'unallocated_cents':total-allocated,
            'allocated_count':len(details),'unallocated_count':len(rows)-len(details),
            'members':[{'member':v,'paid_cents':paid[v],'share_cents':share[v],'net_cents':paid[v]-share[v]} for v in range(1,n+1)]},details


def _summary(result,rows,splits=None):
    total=sum(r['cents'] for r in rows)/100
    from . import budget_intent
    cap=budget_intent.effective_cap(result.get('constraints') or {})
    group,details=_group(result,rows,splits or {})
    entries=[{'id':r['id'],'date':r['day'],'category':r['category'],'label':r['label'],'amount':r['cents']/100} for r in rows]
    if group:
        for row in entries:row['split']=details.get(row['id'])
    return {'edition':journal.edition_id(result),'entries':entries,'group':group,
            'recorded_total':total,'reference_total':journal.overview(result)['total'],'budget_cap':cap,'unrecorded_cap':round(cap-total,2) if cap else None}


def read(result):
    key=_key(result)
    try:
        if not _db_path().exists():return _summary(result,[])
        with closing(_connect()) as db:
            rows=db.execute('SELECT * FROM entries WHERE ledger=? ORDER BY day DESC,created DESC,id DESC',(key,)).fetchall()
            splits={r['id']:(r['payer'],r['participants']) for r in db.execute('SELECT id,payer,participants FROM splits WHERE ledger=?',(key,))}
        return _summary(result,rows,splits)
    except (sqlite3.Error,OSError) as e:raise ExpenseError('本机消费账本暂时不可读，未改变行程。') from e


def add(result,*,record_id,label,amount,day,category):
    key=_key(result);record_id=_record_id(record_id);label,cents,day,category=_clean(label,amount,day,category)
    try:
        with closing(_connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT label,cents,day,category FROM entries WHERE ledger=? AND id=?',(key,record_id)).fetchone()
            if previous:
                if tuple(previous)!=(label,cents,day,category):raise ExpenseError('同一记录编号已有不同内容，请重新填写。')
            else:
                if db.execute('SELECT COUNT(*) FROM entries WHERE ledger=?',(key,)).fetchone()[0]>=MAX_RECORDS:raise ExpenseError('此版本已达到500笔本机记录上限，请整理旧记录。')
                db.execute('INSERT INTO entries VALUES (?,?,?,?,?,?,?)',(key,record_id,day,category,label,cents,datetime.now(timezone.utc).isoformat()))
    except (sqlite3.Error,OSError) as e:raise ExpenseError('本机消费未能保存，请重试；原行程不受影响。') from e
    return read(result)


def split(result,record_id,*,payer,participants):
    """Explicit per-entry equal allocation, integer cents; never initiates payment."""
    key=_key(result);record_id=_record_id(record_id);payer,participants=_split_values(group_size(result),payer,participants)
    try:
        if not _db_path().exists():raise ExpenseError('这笔消费不属于当前版本，未保存分摊。')
        with closing(_connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM entries WHERE ledger=? AND id=?',(key,record_id)).fetchone():raise ExpenseError('这笔消费不属于当前版本，未保存分摊。')
            if not payer:db.execute('DELETE FROM splits WHERE ledger=? AND id=?',(key,record_id))
            else:db.execute('INSERT INTO splits VALUES(?,?,?,?) ON CONFLICT(ledger,id) DO UPDATE SET payer=excluded.payer,participants=excluded.participants',(key,record_id,payer,json.dumps(participants)))
    except (sqlite3.Error,OSError) as e:raise ExpenseError('本机分摊未能保存；消费记录及原行程不受影响。') from e
    return read(result)


def delete(result,record_id,*,confirm=False):
    key=_key(result);record_id=_record_id(record_id)
    if confirm is not True:raise ExpenseError('请确认删除该笔自行录入的消费。')
    try:
        if _db_path().exists():
            with closing(_connect()) as db,db:
                db.execute('DELETE FROM splits WHERE ledger=? AND id=?',(key,record_id));db.execute('DELETE FROM entries WHERE ledger=? AND id=?',(key,record_id))
    except (sqlite3.Error,OSError) as e:raise ExpenseError('无法删除该笔本机记录，未改变行程。') from e
    return read(result)
