"""Source-backed local companion revisions: client projections are never evidence."""
from __future__ import annotations

from copy import deepcopy
import secrets
import threading
import time

from . import active_schedule, execution, journal, revisions, store, preparation_progress, visit_progress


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
    if parent:visit_progress.preserve(source(parent),result)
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
    visit_progress.require_uncompleted(result,day_no,index)
    marks=request.get('marks') or []
    if not isinstance(marks,list) or len(marks)>len(items):raise ValueError('invalid marks')
    seen=set()
    for mark in marks:
        i=mark.get('index')
        if type(i) is not int or not 0<=i<len(items) or i in seen:raise ValueError('invalid mark position')
        seen.add(i);item=items[i]
        if mark.get('done') is True:
            if i>=index:raise revisions.Conflict('所选活动或其后有已标记完成的安排；请改选正确的实际进度。')
            # Earlier activities are intrinsically preserved. Never convert
            # private completion into a public formal 'locked' fact.
        # A browser can add user-confirmed locks/reservations, never release a
        # fixed airline, hotel, or already locked/known appointment from source.
        if mark.get('locked') is True:item['locked']=True
        if mark.get('reserved') is True:item['reserved']=True
    return result, day_no,index


def preview(reference,request):
    original,day_no,index=_prepared(reference,request)
    p=execution.preview(original,day_no,index,str(request['ready_at']),
                         from_previous=request.get('from_previous') is True,
                         allow_shorten=request.get('allow_shorten') is True,
                         prefer_early=request.get('prefer_early') is True)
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
    try:preparation_progress.transfer(original,result)
    except preparation_progress.ProgressError as exc:result['_prep_warning']=str(exc)
    try:visit_progress.transfer(original,result)
    except visit_progress.VisitError as exc:result['_visit_warning']=str(exc)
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
        # A revision's history records its actual parent, not a new generic trip.
        parent=(store.history_get(reference['id']) or {}).get('params') or {}
        if isinstance(parent,dict) and parent.get('revision_of'):result['_version_of']=parent['revision_of']
        ok,why=store.save_trip(result)
    if not ok:raise SourceUnavailable('未能额外保存正式原件：'+str(why or '本机空间不足')+'；原行程未修改。')
    return {'saved':True}


def saved_library():
    """List only explicit, currently valid, local formal originals. No writes."""
    stored=store.saved_records();history_parents={r.get('id'):(r.get('params') or {}).get('revision_of') for r in store.history() if isinstance(r,dict) and isinstance(r.get('params'),dict)}
    cards=[];omitted=0
    for row in stored:
        if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not 1<=len(row['id'])<=80:
            omitted+=1;continue
        if not isinstance(row.get('result_state'),dict) or not row['result_state'].get('release_checked'):
            omitted+=1;continue
        try:result=store.restore_result(row,render=False)
        except (ValueError,TypeError,KeyError,AttributeError):omitted+=1;continue
        if not result.get('release_checked'):
            omitted+=1;continue
        c=result.get('constraints') or {};v=journal.overview(result);key=row.get('id');parent=row.get('version_of') or history_parents.get(key)
        cards.append({'reference':{'id':key,'fingerprint':execution.fingerprint(result)},'edition':journal.edition_id(result),'title':journal.route_title(result) or c.get('city') or '旅行',
                      'name':row.get('name') or c.get('city') or '旅行','route_excerpt':list(dict.fromkeys(str(x.get('name')) for d in (result.get('itinerary') or {}).get('days') or [] for x in d.get('items') or [] if x.get('type')=='attraction' and x.get('name')))[:6],'city':c.get('city'),'start':c.get('start_date'),'date_label':journal.reference_date_label(result),'days':len(v['days']),'people':c.get('people'),
                      'total':v['total'],'cap':v['cap'],'saved_at':row.get('saved_at'),'providers':result.get('map_sources') or [],'parent_id':parent})
    by_id={card['reference']['id']:card for card in cards}
    for card in cards:
        parent=by_id.get(card['parent_id'])
        card['parent_edition']=parent['edition'] if parent else None
        card['parent_saved']=bool(parent)
    return {'saved':cards,'omitted':omitted}


def open_saved(reference):
    """Fetch the exact SAVED edition; history is not an alternative on a stale click."""
    if not isinstance(reference,dict) or not isinstance(reference.get('id'),str) or not 1<=len(reference['id'])<=80 or len(str(reference.get('fingerprint') or ''))!=64:
        raise SourceUnavailable('缺少要打开的本机正式书架版本。')
    row=store.get_trip(reference['id'])
    if not row:raise SourceUnavailable('该正式存档已不在本机已保存书架。请刷新列表。')
    try:result=store.restore_result(row)
    except (ValueError,TypeError,KeyError,AttributeError) as exc:raise SourceUnavailable('本机原件结构无法复核，请从主规划器整理；未打开其他版本。') from exc
    if not result.get('release_checked') or execution.fingerprint(result)!=reference['fingerprint']:
        raise SourceUnavailable('本机正式原件已调整，请刷新书架后选择最新版本；不打开其他历史副本冒充。')
    return result


def remove_saved(reference,*,confirm=False):
    if confirm is not True:raise SourceUnavailable('请明确确认只从本机已保存书架移除这份正式版本。')
    with _guard:
        open_saved(reference)
        ok,why=store.delete_trip(reference['id'],expected_fingerprint=reference['fingerprint'])
    if not ok:raise SourceUnavailable(why)
    return {'removed':True,'history_removed':False}

_photo_indexes={}
_editorial_covers={}


def cover_meta(result,reference):
    """Only cached, verified, independent route photograph; no browser URLs trusted."""
    from . import pdf_export
    key=(str(reference.get("id") or ""),str(reference.get("fingerprint") or ""))
    now=time.monotonic()
    with _guard:
        memo=_editorial_covers.get(key)
        if memo and memo[0]>now:cover=memo[1]
        else:
            cover=pdf_export.editorial_feature(result)
            for k,(deadline,_) in list(_editorial_covers.items()):
                if deadline<now:_editorial_covers.pop(k,None)
            while len(_editorial_covers)>=8:_editorial_covers.pop(next(iter(_editorial_covers)))
            _editorial_covers[key]=(now+120,cover)
    if not cover:return None
    from urllib.parse import quote
    return {"caption":cover[0],"source":cover[2],"url":"/api/photo?reference="+quote(key[0])+"&fingerprint="+quote(key[1])+"&day=0&index=-1"}



def photo(reference,day_no,index):
    """Serve the exact verified place photo, using the normal checked image cache.

    Browser requests never supply an arbitrary image URL or substitute stock art.
    The short bounded memo holds only validated photo pointers, not a mutable plan.
    """
    from . import pdf_export
    if int(day_no)==0 and int(index)==-1:
        result=source(reference)
        if not cover_meta(result,reference):return None
        key=(str(reference.get("id")),str(reference.get("fingerprint")))
        with _guard:
            cover=(_editorial_covers.get(key) or (0,None))[1]
        return cover[1] if cover else None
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

_swap_pending={}


def swap_preview(reference,request):
    """Verified same-city option only; client cannot supply candidates, prices or routes."""
    from . import verified_swap
    if request.get('confirm_progress') is not True:
        raise revisions.Conflict('请先确认所选景点尚未游览，且可以从原上一站按计划出发。')
    original,day_no,index=_prepared(reference,request)
    desired=str(request.get('desired') or '').strip()
    if len(desired)>18:raise revisions.Conflict('请输入简短、具体的同城景点名称，或留空查找附近替代项。')
    options=verified_swap.candidates(original,day_no,index,text=("希望室内景点" if request.get("indoor") is True else ""),desired_name=desired)
    locked=request.get('budget_locked') is True
    if locked:
        options['candidates']=[c for c in options['candidates'] if float(c.get('cost_delta') or 0)<=1e-6]
        options['budget_locked']=True
        if not options['candidates']:options['notes'].append('没有同时满足不增加全程参考预算的替代点。')
    response={k:deepcopy(options.get(k)) for k in ('target','number','start','end','notes','rejected','indoor_wanted','weather')}
    if not options.get('candidates'):
        response['candidates']=[];return response
    token=secrets.token_urlsafe(24);response['token']=token
    response['candidates']=[]
    for i,c in enumerate(options['candidates']):
        row=c['replacement']
        summary={k:deepcopy(c.get(k)) for k in ('name','slot','legs','why','ticket_delta','transport_reserve','cost_delta','result_total','cost','indoor')}
        summary.update(address=row.get('address'),open_time=row.get('open_time'),photo_credit=row.get('photo_credit'),photo_source=row.get('photo_source'),photo=f'/api/swap-photo?token={token}&candidate={i}')
        response['candidates'].append(summary)
    now=time.monotonic()
    with _guard:
        for key,(deadline,*_) in list(_swap_pending.items()):
            if deadline<now:_swap_pending.pop(key,None)
        while len(_swap_pending)>=16:_swap_pending.pop(next(iter(_swap_pending)))
        _swap_pending[token]=(now+600,deepcopy(reference),deepcopy(request),options)
    return response


def swap_photo(token,index):
    from . import pdf_export
    with _guard:
        record=_swap_pending.get(str(token))
        if not record or record[0]<time.monotonic():return None
        candidates=record[3]['candidates']
        if not 0<=index<len(candidates):return None
        item=candidates[index]['replacement']
        url=journal.image_url(item.get('journal_photo')) if item.get('photo_checked') is True else ''
    return pdf_export._fetch_photo(url) if url else None


def swap_apply(reference,token,index,*,confirm_progress=False):
    from . import verified_swap
    if confirm_progress is not True:raise revisions.Conflict('请确认所选景点尚未游览，且能从原上一站依计划出发。')
    with _guard:record=_swap_pending.pop(str(token),None)
    if not record or record[0]<time.monotonic() or record[1]!=reference:
        raise revisions.Conflict('换站预览已失效或原件版本已经变化，请重新预览。未修改原计划。')
    _,_,request,preview=record
    original,_,_=_prepared(reference,request)
    result=verified_swap.apply(original,preview,int(index),confirm_progress=True)
    if journal.release_problems(result):raise revisions.Conflict('换站未通过正式校验，保留原计划。')
    new_reference=archive(result,parent=reference);result['_local_id']=new_reference['id']
    try:preparation_progress.transfer(original,result)
    except preparation_progress.ProgressError as exc:result['_prep_warning']=str(exc)
    try:visit_progress.transfer(original,result)
    except visit_progress.VisitError as exc:result['_visit_warning']=str(exc)
    return result,new_reference



_skip_pending={}


def skip_preview(reference,request):
    from . import verified_skip
    if request.get("confirm_progress") is not True:raise revisions.Conflict("请确认所选可选景点未游览、无需退票且可从原上一站出发。")
    original,day_no,index=_prepared(reference,request)
    proposal=verified_skip.preview(original,day_no,index,choice=request.get("choice") or "same",budget_locked=request.get("budget_locked") is True,confirm_progress=True)
    token=secrets.token_urlsafe(24);now=time.monotonic()
    with _guard:
        for key,(deadline,*_) in list(_skip_pending.items()):
            if deadline<now:_skip_pending.pop(key,None)
        while len(_skip_pending)>=40:_skip_pending.pop(next(iter(_skip_pending)))
        _skip_pending[token]=(now+600,deepcopy(reference),deepcopy(request),proposal)
    return {"token":token,"summary":deepcopy(proposal["summary"])}


def skip_apply(reference,token,*,confirm_progress=False):
    from . import verified_skip
    if confirm_progress is not True:raise revisions.Conflict("请再次确认尚未游览且无需退票。")
    with _guard:record=_skip_pending.pop(str(token),None)
    if not record or record[0]<time.monotonic() or record[1]!=reference:raise revisions.Conflict("取消景点预览已失效或原件版本变化，请重新预览。")
    _,_,request,proposal=record
    original,_,_=_prepared(reference,request);result=verified_skip.apply(original,proposal,confirm_progress=True)
    if journal.release_problems(result):raise revisions.Conflict("取消景点未通过正式校验，保留原计划。")
    new_reference=archive(result,parent=reference);result["_local_id"]=new_reference["id"]
    try:preparation_progress.transfer(original,result)
    except preparation_progress.ProgressError as exc:result["_prep_warning"]=str(exc)
    try:visit_progress.transfer(original,result)
    except visit_progress.VisitError as exc:result["_visit_warning"]=str(exc)
    return result,new_reference


_mode_pending={}

def mode_preview(reference,request):
    from . import verified_mode
    if request.get("confirm_progress") is not True:raise revisions.Conflict("请确认尚未进行此段接驳且能从原上一站出发。")
    original,day_no,index=_prepared(reference,request)
    proposal=verified_mode.preview(original,day_no,index,request.get("mode"),budget_locked=request.get("budget_locked") is True,confirm_progress=True)
    token=secrets.token_urlsafe(24);now=time.monotonic()
    with _guard:
        for key,(deadline,*_) in list(_mode_pending.items()):
            if deadline<now:_mode_pending.pop(key,None)
        while len(_mode_pending)>=40:_mode_pending.pop(next(iter(_mode_pending)))
        _mode_pending[token]=(now+600,deepcopy(reference),deepcopy(request),proposal)
    return {"token":token,"summary":deepcopy(proposal["summary"])}

def mode_apply(reference,token,*,confirm_progress=False):
    from . import verified_mode
    if confirm_progress is not True:raise revisions.Conflict("请确认尚未进行此段接驳。")
    with _guard:record=_mode_pending.pop(str(token),None)
    if not record or record[0]<time.monotonic() or record[1]!=reference:raise revisions.Conflict("接驳预览已失效或原件变化，请重新预览。")
    _,_,request,proposal=record
    original,_,_=_prepared(reference,request);result=verified_mode.apply(original,proposal,confirm_progress=True)
    if journal.release_problems(result):raise revisions.Conflict("切换后仍未通过正式校验，保留原计划。")
    new_reference=archive(result,parent=reference);result["_local_id"]=new_reference["id"]
    try:preparation_progress.transfer(original,result)
    except preparation_progress.ProgressError as exc:result["_prep_warning"]=str(exc)
    try:visit_progress.transfer(original,result)
    except visit_progress.VisitError as exc:result["_visit_warning"]=str(exc)
    return result,new_reference
