"""Private self-confirmation state, independent of formal itinerary archives.

The local edition key is identical in both interfaces, ignores preparation
marks and user progress metadata, and separates different route versions.
Explicit false records prevent stale copies from making a completed claim.
"""
from contextlib import closing
from copy import deepcopy
import sqlite3
from . import expenses,preparation,store

class ProgressError(ValueError):pass


def _key(result):
    try:return expenses._key(result) # stable local route-edition identity, no ledger rows accessed
    except expenses.ExpenseError as e:raise ProgressError(str(e)) from e


def _path():return store.data_dir()/'preparation_progress.sqlite3'


def _connect():
    p=_path();p.parent.mkdir(parents=True,exist_ok=True);db=sqlite3.connect(p,timeout=5);db.execute('CREATE TABLE IF NOT EXISTS marks (edition TEXT NOT NULL, task TEXT NOT NULL, done INTEGER NOT NULL, PRIMARY KEY(edition,task))');db.execute('CREATE TABLE IF NOT EXISTS assignments (edition TEXT NOT NULL, task TEXT NOT NULL, member INTEGER NOT NULL, PRIMARY KEY(edition,task))');return db


def _stored(key):
    if not _path().exists():return {}
    try:
        with closing(_connect()) as db:return {task:done==1 for task,done in db.execute('SELECT task,done FROM marks WHERE edition=?',(key,))}
    except (sqlite3.Error,OSError) as e:raise ProgressError('暂时无法读取本机行前确认状态，不推断已完成。') from e


def members(result):
    """Anonymous participant positions only; no identities or external accounts."""
    n=(result.get('constraints') or {}).get('people',1)
    return min(50,n) if type(n) is int and n>=2 else 0


def member_label(member):
    return '未分配' if member==0 else '共同办理' if member==-1 else f'同行者 {member}'


def _assignments(key):
    if not _path().exists():return {}
    try:
        with closing(_connect()) as db:return dict(db.execute('SELECT task,member FROM assignments WHERE edition=?',(key,)))
    except (sqlite3.Error,OSError) as e:raise ProgressError('暂时无法读取本机分工，不推断负责人。') from e


def assign(result,task,member):
    key=_key(result);n=members(result)
    if not n or type(member) is not int or not -1<=member<=n or not isinstance(task,str) or task not in {t['id'] for t in preparation.build(result)['tasks']}:
        raise ProgressError('请在当前正式多人行程中选择有效办理事项及匿名同行者。')
    # Store explicit zero rather than deleting it so transfer never overrides a
    # user who already cleared a destination edition's assignment.
    try:
        with closing(_connect()) as db,db:db.execute('INSERT INTO assignments VALUES(?,?,?) ON CONFLICT(edition,task) DO UPDATE SET member=excluded.member',(key,task,member))
    except (sqlite3.Error,OSError) as e:raise ProgressError('未能保存本机分工，请重试。') from e
    return read(result)


def read(result):
    key=_key(result);copy=deepcopy(result);it=copy['itinerary'];stored=_stored(key)
    active={t['id'] for t in preparation.build(copy)['tasks']};raw=it.get(preparation.CHECKED_KEY) or {}
    checked={k:True for k in active if isinstance(raw,dict) and raw.get(k) is True}
    for task,done in stored.items():
        if task in active:
            if done:checked[task]=True
            else:checked.pop(task,None)
    it[preparation.CHECKED_KEY]=checked
    q=preparation.build(copy);q['initialized']=bool(stored)
    n=members(result);q['member_count']=n
    if n:
        roles=_assignments(key)
        for task in q['tasks']:
            value=roles.get(task['id'],0);task['assignee']=value if type(value) is int and -1<=value<=n else 0
        q['assignment_summary']=[{'member':v,'label':member_label(v),'count':sum(t['assignee']==v for t in q['tasks'])} for v in (0,-1,*range(1,n+1))]
        q['assignment_summary']=[v for v in q['assignment_summary'] if v['member']==0 or v['count']]
    return q


def mark(result,task,done):
    key=_key(result)
    if type(done) is not bool or not isinstance(task,str) or task not in {t['id'] for t in preparation.build(result)['tasks']}:raise ProgressError('该事项不属于此正式版本，未改变任何标记。')
    try:
        with closing(_connect()) as db,db:db.execute('INSERT INTO marks VALUES(?,?,?) ON CONFLICT(edition,task) DO UPDATE SET done=excluded.done',(key,task,int(done)))
    except (sqlite3.Error,OSError) as e:raise ProgressError('未能保存本机自确认状态，请重试。') from e
    return read(result)


def migrate(result,task_ids,*,confirm=False):
    """Explicit import of old browser-only confirmations, never override shared state."""
    key=_key(result);active={t['id'] for t in preparation.build(result)['tasks']}
    if confirm is not True or not isinstance(task_ids,list) or len(task_ids)>len(active) or any(not isinstance(x,str) or x not in active for x in task_ids):raise ProgressError('旧浏览器标记未确认或不属于当前正式任务。')
    try:
        with closing(_connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM marks WHERE edition=? LIMIT 1',(key,)).fetchone():raise ProgressError('此版本已有跨端确认状态，请以最新状态为准，逐项重新确认。')
            db.executemany('INSERT OR IGNORE INTO marks VALUES(?,?,1)',[(key,task) for task in set(task_ids)])
    except (sqlite3.Error,OSError) as e:raise ProgressError('旧浏览器标记未能同步。') from e
    return read(result)


def _meaning(task):
    # Stable ID binds place/date/people. The actual instruction, booking links,
    # cost and policy also must be unchanged, even if an older ID did not encode
    # every field. due_label is relative to today's date, not the underlying task.
    return (tuple(task.get(k) for k in ('category','stage','title','when','due','detail','action','source_note')),
            tuple((x.get('label'),x.get('url')) for x in task.get('links') or []))


def transfer(original,revised):
    """Copy only unchanged semantic task IDs to a NEW edition; existing edits win."""
    oldkey,newkey=_key(original),_key(revised)
    if oldkey==newkey:return
    old=read(original);active={t['id']:t for t in preparation.build(revised)['tasks']};old_state={t['id']:t for t in old['tasks']}
    # Never infer a newly changed task from a similar title. Store explicit false
    # for all active nonmatching tasks if a previous mark existed.
    has_marks=old['initialized'] or any(t['done'] for t in old_state.values())
    old_roles=_assignments(oldkey) if members(original) and members(original)==members(revised) else {}
    if not has_marks and not old_roles:return
    try:
        with closing(_connect()) as db,db:
            if has_marks:db.executemany('INSERT OR IGNORE INTO marks VALUES(?,?,?)',[(newkey,task,int(bool(old_state.get(task) and old_state[task]['done'] and _meaning(old_state[task])==_meaning(active[task])))) for task in active])
            db.executemany('INSERT OR IGNORE INTO assignments VALUES(?,?,?)',[(newkey,task,member) for task,member in old_roles.items() if task in active and task in old_state and _meaning(old_state[task])==_meaning(active[task]) and -1<=member<=members(revised)])
    except (sqlite3.Error,OSError) as e:raise ProgressError('修订已保留，但未能同步未变化的行前确认。') from e


def snapshot(result,*,include_private=False,legacy_ids=None):
    """Applied to isolated download copies only. Sharing never exposes marks by default."""
    out=deepcopy(result);it=out.get('itinerary') or {};out['itinerary']=it
    if not include_private:
        it.pop(preparation.CHECKED_KEY,None);it['_preparation_hidden']=True
        for d in it.get('days') or []:
            for item in d.get('items') or []:item.pop('reserved',None);item.pop('done',None)
        return out
    it.pop('_preparation_hidden',None)
    if result.get('release_checked'):
        q=read(result);active={t['id'] for t in q['tasks']};checked={t['id']:True for t in q['tasks'] if t['done']}
        # Legacy clients explicitly choosing a private export before first sync
        # may supply their own valid task IDs; never persist or overwrite sidecar.
        if not q['initialized'] and legacy_ids is not None:checked={k:True for k in legacy_ids if k in active}
        it[preparation.CHECKED_KEY]=checked
    return out
