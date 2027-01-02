"""Explicitly skip one unvisited optional free sight with a verified direct leg.

No automatic removal, no refund inference, no replacement invented. All other
timed arrangements and the original edition remain intact.
"""
from copy import deepcopy
import re
from . import verified_swap as swap,active_schedule as sch,validator as v,journal,execution,tools,visit_progress,destinations,config

DIGITS={'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'十':10}

def _minimum(result,day_no):
    c=result['constraints'];days=result['itinerary']['days'];day=days[day_no-1]
    n_day=sum(x.get('type')=='attraction' for x in day.get('items') or [])
    total=sum(x.get('type')=='attraction' for d in days for x in d.get('items') or [])
    if n_day<=1:swap._reject('不能取消当天唯一的景点；需重新规划当天')
    minimum=max(1,int(sch.number(c.get('min_attractions'),1)));daily=max(1,int(sch.number(c.get('min_attractions_per_day'),1)))
    request=destinations.affirmative_text(str(c.get('request') or ''))
    pat=r'(?:至少|最少|必须(?:要)?|不少于|一定要)\s*(?:游览|参观|去|打卡|安排|逛)?\s*([一二两三四五六七八九十]|\d{1,2})\s*(?:个|处|站)?(?:景点|地方|景区)'
    for match in re.finditer(pat,request):
        count=int(match[1]) if match[1].isdigit() else DIGITS.get(match[1],1)
        prefix=request[max(0,match.start()-10):match.start()]
        if any(x in prefix for x in ('每天','每日','每一天')):daily=max(daily,count)
        else:minimum=max(minimum,count)
    # Explicit exact daily counts are also protected; do not interpret a maximum
    # (e.g. 每天只安排2个景点) as a minimum.
    exact=r'(?:每天|每日|每一天)\s*(?:安排|游览|参观|去|打卡|逛)?\s*([一二两三四五六七八九十]|\d{1,2})\s*(?:个|处|站)?(?:景点|地方|景区)'
    for match in re.finditer(exact,request):
        count=int(match[1]) if match[1].isdigit() else DIGITS.get(match[1],1)
        daily=max(daily,count)
    if total-1<minimum or n_day-1<daily:swap._reject('取消后会低于原明确要求的景点数量')

def _mode(nxt,choice):
    mode=(nxt.get('route') or {}).get('mode') if choice=='same' else choice
    if mode not in ('walking','driving','transit'):swap._reject('原接驳交通方式不明确，请选择有效的实测方式')
    if choice not in ('same','walking'):swap._reject('仅支持沿用原接驳方式或明确选择步行')
    return mode

def _apply(result,day_no,index,leg,mode,*,budget_locked=False):
    c,day,items,old,prev,nxt,ni,city,before,after,between=swap._context(result,day_no,index)
    _minimum(result,day_no)
    if old.get("cost_basis")!="free" or journal.price_pending(old) or sch.number(old.get("cost"),-1)!=0:swap._reject("仅可取消有明确免费依据、无需退款的可选景点")
    if not isinstance(leg,dict) or leg.get('from')!=prev['name'] or leg.get('mode')!=mode or not leg.get('provider') or leg.get('estimated') or sch.number(leg.get('minutes'))<=0 or sch.number(leg.get('distance_m'))<=0 or sch.number(leg.get('cost_yuan'),-1)<0:
        swap._reject('新的直达实测接驳不完整，不能按估算跳过景点')
    boundary=max([before,*[v.parse_hm(x['end']) for x in between]])
    arrival=v.parse_hm(nxt['start'])
    if boundary+leg['minutes']>arrival:swap._reject('保留午休和原下一站时间后，真实直达接驳仍放不进空档')
    candidate=deepcopy(result);itinerary=candidate['itinerary'];d=next(d for d in itinerary['days'] if int(d['day'])==day_no);rows=d['items']
    rows.pop(index);after_row=rows[ni-1];after_row['route']=deepcopy(leg);after_row['route_minutes']=leg['minutes'];after_row['transport']=mode
    oldname=str(old['name'])
    if oldname in str(after_row.get('note') or ''):
        after_row['note']=' · '.join(z.strip() for z in str(after_row['note']).split('·') if oldname not in z)
    if oldname in str(d.get('title') or ''):d['title']=journal.day_title(d)
    if oldname in str(itinerary.get('summary') or ''):
        itinerary['summary']='；'.join(f"第{d['day']}天："+"、".join(str(x['name']) for x in d['items'] if x.get('type')=='attraction') for d in itinerary['days'])
    itinerary['tips']=[t for t in itinerary.get('tips') or [] if oldname not in str(t)]
    if candidate.get('guide_tips'):candidate['guide_tips']=[t for t in candidate['guide_tips'] if oldname not in str(t)]
    candidate['map_sources']=list(dict.fromkeys([*(candidate.get('map_sources') or []),leg['provider']]))
    reserve=round(leg['cost_yuan'],2)
    if reserve:
        rows.append(dict(type='transport',name='取消景点新增直达交通预留',cost=reserve,cost_basis='estimated',budget_item='transport',auto_fixed=True,start='',end='',note='新实测直达参考车费；原交通预算未扣减，不代表已消费或退款'))
    walk=sum(v._park_walk_km(x) for x in rows if x.get('type')=='attraction')+sum(sch.number((x.get('route') or {}).get('distance_m'))/1000 for x in rows if (x.get('route') or {}).get('mode')=='walking')
    cap=sch.number(c.get('max_walk_km')) or (config.ELDER_WALK_KM_LIMIT if c.get('elder') or c.get('child') else 0)
    if cap and walk>cap+1e-6:swap._reject(f'步行参考合计 {walk:.1f} 公里超过 {cap:g} 公里')
    if c.get('indoor'):
        attrs=[x for d in itinerary['days'] for x in d['items'] if x.get('type')=='attraction']
        if len(attrs)>=2 and sum(v.is_indoor(x) for x in attrs)*2<len(attrs):swap._reject('取消会降低已要求的室内景点比例')
    from . import budget_intent
    candidate['budget']=tools.apply_cap(tools.summarize_cost(itinerary),budget_intent.effective_cap(c))
    prior=str((result.get('budget') or {}).get('route_note') or '').strip()
    candidate['budget']['route_note']='；'.join(dict.fromkeys(filter(None,(prior,'取消可选免费景点，保留原交通预算，新增直达参考预留不等于实际付款'))))
    if budget_locked and candidate['budget']['total']>journal.overview(result)['total']+1e-6:swap._reject('这条实际接驳会增加参考预算')
    faults=journal.release_problems(candidate)
    if faults:swap._reject('取消后仍未通过正式校验：'+'；'.join(faults[:2]))
    visit_progress.preserve(result,candidate)
    return candidate,{'name':oldname,'old_slot':f"{old['start']}–{old['end']}",'removed_minutes':v.parse_hm(old['end'])-v.parse_hm(old['start']),
                      'from':prev['name'],'to':nxt['name'],'next_start':nxt['start'],'earliest_depart':v.fmt_hm(boundary),
                      'latest_depart':v.fmt_hm(arrival-leg['minutes']),'route':deepcopy(leg),'reserve':reserve,
                      'total':journal.overview(candidate)['total'],'delta':round(journal.overview(candidate)['total']-journal.overview(result)['total'],2)}

def preview(result,day_no,index,*,choice='same',budget_locked=False,route=None,confirm_progress=False):
    if confirm_progress is not True:swap._reject('请确认未游览、无需退票，且能从原上一站出发')
    c,day,items,old,prev,nxt,ni,city,before,after,between=swap._context(result,day_no,index);_minimum(result,day_no)
    if old.get("cost_basis")!="free" or journal.price_pending(old) or sch.number(old.get("cost"),-1)!=0:swap._reject("仅可取消有明确免费依据、无需退款的可选景点")
    mode=_mode(nxt,choice);route=route or (lambda a,b,x,y,mode:tools.plan_route(a,b,x,y,mode=mode))
    leg=swap._leg(prev,nxt,mode,route)
    if not leg:swap._reject('没有可靠的前后站直达实测接驳，不根据距离猜测')
    _,summary=_apply(result,day_no,index,leg,mode,budget_locked=budget_locked)
    return {'fingerprint':execution.fingerprint(result),'day':day_no,'index':index,'choice':choice,'mode':mode,'leg':leg,'budget_locked':bool(budget_locked),'summary':summary}

def apply(result,proposal,*,confirm_progress=False):
    if confirm_progress is not True:swap._reject('请再次确认可选景点尚未游览且无需退票')
    if proposal.get('fingerprint')!=execution.fingerprint(result):swap._reject('原件或预览依据已变化，请重新预览')
    day,index=int(proposal['day']),int(proposal['index'])
    _,_,_,_,_,nxt,_,_,_,_,_=swap._context(result,day,index)
    if _mode(nxt,proposal.get('choice'))!=proposal.get('mode'):swap._reject('预览交通方式与原件不一致')
    result,_=_apply(result,day,index,proposal['leg'],proposal['mode'],budget_locked=bool(proposal['budget_locked']))
    return result
