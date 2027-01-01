"""Source-backed local companion revisions: client projections are never evidence."""
from __future__ import annotations

from copy import deepcopy
import secrets
import threading
import time

from . import active_schedule, execution, journal, revisions, store


class SourceUnavailable(revisions.Conflict):
    pass


_guard=threading.RLock()
_pending={}


def archive(result, *, parent=None):
    """Persist the actual formal result in the existing bounded local history.

    Each adopted revision has a fresh ID. No mutation of the old record and no
    trust in a browser's projected itinerary or client-supplied price.
    """
    if not result.get('release_checked') or journal.release_problems(result):
        raise SourceUnavailable('未通过正式校验，不能保存为可重排的旅行手册。')
    original=deepcopy(result)
    original.pop('_local_id',None)
    original.pop('_wind_ref',None)
    params={'entry':'wind'}
    if parent:params['revision_of']=parent['id']
    with _guard:
        ok,_=store.push_history(original,params)
        row=store.history_get(original.get('_local_id','')) if ok else None
    if not row:
        raise SourceUnavailable('正式原件未能保存到本机历史；可保留当前浏览记录，但不能进行严格重排。')
    restored=store.restore_result(row)
    if not restored.get('release_checked'):
        raise SourceUnavailable('本机原件未通过当前正式校验，请重新规划。')
    return {'id':row['id'],'fingerprint':execution.fingerprint(restored)}


def source(reference):
    if not isinstance(reference,dict):
        raise SourceUnavailable('这份浏览记录没有可验证的本机正式原件；请重新打开正式行程或重新规划。')
    key=str(reference.get('id') or '')
    fingerprint=str(reference.get('fingerprint') or '')
    if not key or len(key)>80 or len(fingerprint)!=64:
        raise SourceUnavailable('缺少本机正式行程版本，不能只根据页面上的时刻猜测。')
    for row in (store.get_trip(key),store.history_get(key)):
        if not row:continue
        result=store.restore_result(row)
        if result.get('release_checked') and execution.fingerprint(result)==fingerprint:
            return result
    raise SourceUnavailable('正式原件已更新、超出本机历史范围或缺失；请重新打开最新正式行程。未改动原计划。')


def _prepared(reference,request):
    result=source(reference)
    day_no=int(request['day']);index=int(request['index'])
    day=revisions.day_of(result['itinerary'],day_no)
    items=day['items']
    if not 0<=index<len(items):raise revisions.Conflict('请选择首个尚未完成的活动。')
    if index and any(not active_schedule._accounting(x) for x in items[:index]) and request.get('prefix_confirmed') is not True:
        raise revisions.Conflict('请先确认所选活动以前的安排已完成或保持固定。未改动原计划。')
    marks=request.get('marks') or []
    if not isinstance(marks,list) or len(marks)>len(items):raise ValueError('invalid marks')
    seen=set()
    for mark in marks:
        i=mark.get('index')
        if type(i) is not int or not 0<=i<len(items) or i in seen:raise ValueError('invalid mark position')
        seen.add(i);item=items[i]
        if mark.get('done') is True:
            if i==index:raise revisions.Conflict('所选活动已标记完成；请改选首个未完成活动。')
            item['locked']=True
        # A browser can add user-confirmed locks/reservations, never release a
        # fixed airline, hotel, or already locked/known appointment from source.
        if mark.get('locked') is True:item['locked']=True
        if mark.get('reserved') is True:item['reserved']=True
    return result, day_no,index


def preview(reference,request):
    original,day_no,index=_prepared(reference,request)
    p=execution.preview(original,day_no,index,str(request['ready_at']),
                         from_previous=request.get('from_previous') is True,
                         allow_shorten=request.get('allow_shorten') is True)
    if not p['changes']:
        return {'changes':[],'preserved':p['preserved']}
    token=secrets.token_urlsafe(24)
    lean={k:v for k,v in p.items() if k!='result'}
    now=time.monotonic()
    with _guard:
        for key,(deadline,*_) in list(_pending.items()):
            if deadline<now:_pending.pop(key,None)
        while len(_pending)>=40:_pending.pop(next(iter(_pending)))
        _pending[token]=(now+600,deepcopy(reference),deepcopy(request),lean)
    return {'token':token,'changes':p['changes'],'preserved':p['preserved']}


def apply(reference,token):
    with _guard:
        record=_pending.pop(str(token),None)
    if not record or record[0]<time.monotonic() or record[1]!=reference:
        raise revisions.Conflict('预览已失效或行程版本已经变化，请重新预览。未修改原计划。')
    _,_,request,p=record
    original,_,_=_prepared(reference,request)
    result=execution.apply(original,p)
    if journal.release_problems(result):raise revisions.Conflict('调整未通过正式校验，保留原计划。')
    new_reference=archive(result,parent=reference)
    result['_local_id']=new_reference['id']
    return result,new_reference

def keep(reference):
    """Explicit save pins the exact formal reference in shared local saved trips."""
    result=source(reference)
    with _guard:
        existing=store.get_trip(reference['id'])
        if existing:
            current=store.restore_result(existing)
            if current.get('release_checked') and execution.fingerprint(current)==reference['fingerprint']:
                return {'saved':True}
            raise SourceUnavailable('本机已保存的同一版本已被其他页面更新；不会覆盖它。请重新打开最新正式行程。')
        ok,why=store.save_trip(result)
    if not ok:raise SourceUnavailable('未能额外保存正式原件：'+str(why or '本机空间不足')+'；原行程未修改。')
    return {'saved':True}


_photo_indexes={}


def photo(reference,day_no,index):
    """Serve the exact verified place photo, using the normal checked image cache.

    Browser requests never supply an arbitrary image URL or substitute stock art.
    The short bounded memo holds only validated photo pointers, not a mutable plan.
    """
    from . import pdf_export
    ref=(str((reference or {}).get('id') or ''),str((reference or {}).get('fingerprint') or ''))
    now=time.monotonic()
    with _guard:
        memo=_photo_indexes.get(ref)
        if not memo or memo[0]<now:
            result=source(reference)
            pointers={(di,ix):journal.image_url(it.get('journal_photo')) for di,d in enumerate(result['itinerary']['days'],1)
                      for ix,it in enumerate(d['items']) if it.get('photo_checked') and it.get('journal_photo')}
            for key,(deadline,_) in list(_photo_indexes.items()):
                if deadline<now:_photo_indexes.pop(key,None)
            while len(_photo_indexes)>=6:_photo_indexes.pop(next(iter(_photo_indexes)))
            memo=(now+120,pointers);_photo_indexes[ref]=memo
        url=memo[1].get((int(day_no),int(index)))
    return pdf_export._fetch_photo(url) if url else None
