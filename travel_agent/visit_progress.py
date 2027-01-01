"""Explicit on-device travel-day completion, separate from formal archives."""
from collections import Counter
from contextlib import closing
import hashlib,json,sqlite3
from . import expenses,revisions,store,validator

class VisitError(ValueError):pass

def _key(result):
    try:return expenses._key(result)
    except expenses.ExpenseError as e:raise VisitError(str(e).replace('记录实际消费','记录实际进度')) from e

def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,default=str,separators=(',',':')).encode()).hexdigest()

def _rows(result):
    out=[];occurrences=Counter()
    for day in (result.get('itinerary') or {}).get('days') or []:
        for index,item in enumerate(day.get('items') or []):
            if revisions.accounting(item) or validator.parse_hm(item.get('start')) is None or validator.parse_hm(item.get('end')) is None:continue
            payload=(str(day.get('day')),day.get('date'),{k:item.get(k) for k in ('type','name','start','end','address','lat','lng','long_haul','gateway_action','cost','cost_basis')},{k:(item.get('route') or {}).get(k) for k in ('from','mode','minutes','distance_m','provider','depart_at','cross_city_access')})
            fingerprint=_hash(payload);occurrences[fingerprint]+=1
            out.append({'id':_hash((fingerprint,occurrences[fingerprint])),'day':int(day['day']),'index':index,'name':item.get('name'),'start':item.get('start'),'end':item.get('end')})
    return out

def _path():return store.data_dir()/'visit_progress.sqlite3'
def _connect():
    p=_path();p.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(p,timeout=5);db.execute('CREATE TABLE IF NOT EXISTS marks (edition TEXT NOT NULL, stop TEXT NOT NULL, done INTEGER NOT NULL, PRIMARY KEY(edition,stop))');return db

def _stored(key):
    if not _path().exists():return {}
    try:
        with closing(_connect()) as db:return {str(k):v==1 for k,v in db.execute('SELECT stop,done FROM marks WHERE edition=?',(key,))}
    except (sqlite3.Error,OSError) as e:raise VisitError('暂时不能核对本机实际进度；不推断已完成，暂不修改正式行程。') from e

def read(result):
    key=_key(result);marks=_stored(key);rows=_rows(result)
    for row in rows:row['done']=marks.get(row['id'],False)
    return {'stops':rows,'completed':sum(x['done'] for x in rows),'total':len(rows),'initialized':bool(marks)}

def mark(result,stop,done):
    key=_key(result);rows=_rows(result)
    if type(done) is not bool or not isinstance(stop,str) or stop not in {x['id'] for x in rows}:raise VisitError('该项不属于当前正式版本，未改变进度。')
    try:
        with closing(_connect()) as db,db:db.execute('INSERT INTO marks VALUES(?,?,?) ON CONFLICT(edition,stop) DO UPDATE SET done=excluded.done',(key,stop,int(done)))
    except (sqlite3.Error,OSError) as e:raise VisitError('未能写入本机实际进度，请重试。') from e
    return read(result)

def active(result):
    # Unarchived test/draft itinerary cannot have private marks. Never guess from
    # client-projected done flags or current clock. Stored source identity only.
    if not result.get('release_checked') or not result.get('_local_id'):return []
    try:return [row for row in read(result)['stops'] if row['done']]
    except VisitError as e:raise revisions.Conflict(str(e)) from e

def completed(result,day,index):return any(row['day']==int(day) and row['index']==int(index) for row in active(result))

def require_uncompleted(result,day,index):
    if completed(result,day,index):raise revisions.Conflict('该项已由你标记完成；请先撤销完成标记，再调整。未改动原行程。')

def preserve(original,revised):
    finished=active(original)
    if not finished:return
    remaining={r['id'] for r in _rows(revised)}
    changed=[r['name'] for r in finished if r['id'] not in remaining]
    if changed:raise revisions.Conflict('已完成的安排不能被改动：'+'、'.join(str(x) for x in changed[:3])+'。如标记有误，请先撤销完成；原行程保留。')

def transfer(original,revised):
    oldkey,newkey=_key(original),_key(revised)
    if oldkey==newkey:return
    stored=_stored(oldkey)
    if not stored:return
    current=_rows(revised)
    try:
        with closing(_connect()) as db,db:
            db.executemany('INSERT OR IGNORE INTO marks VALUES(?,?,?)',[(newkey,r['id'],int(stored.get(r['id'],False))) for r in current])
    except (sqlite3.Error,OSError) as e:raise VisitError('已保留修订，但本机完成标记暂未同步。') from e
