"""Local web companion to travel-agent; serves only the bundled page and API."""
import os, sys, json, secrets, threading, time, base64, webbrowser, hashlib, argparse, socket
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
SITE = HERE.parent / 'suifeng.html'
ROOT = Path(os.getenv('TRAVEL_AGENT_ROOT', str(HERE.parent))).resolve()
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
import app as base
from travel_agent import config, profile, covers, pdf_export, journal, preparation, natural, long_haul, agent, zh_labels, accessibility_evidence, wind_execution, revisions, navigation, expenses, calendar_export, now, comparison, weather_refresh, preparation_progress, local_runtime, visit_progress, road_atlas, opening_refresh, hotel_quality, food_safety, self_meals, safety_card, flight_sources, confirmed_stay
from rail import add_rail

# Bound repeated waits in the interactive local edition.
config.HTTP_RETRIES = min(config.HTTP_RETRIES, 1)
config.LLM_RETRIES = min(config.LLM_RETRIES, 1)
config.HTTP_TIMEOUT = min(config.HTTP_TIMEOUT, 8)

config.MAX_ITERATIONS = min(config.MAX_ITERATIONS, 6)

def cover_match(row):
    value=row.get('img') or ''
    return covers.PHOTO.search(getattr(value,'photo','') or str(value))

def project_covers():
    paths = {}
    for rows in base.CITY_CARDS.values():
        for row in rows:
            match = cover_match(row)
            if match:
                path = covers.ASSETS / 'covers' / (match[0] + '.webp')
                if path.is_file():
                    paths[match[0]] = path
    return paths

PHOTOS = project_covers()
def photo_id(row):
    match = cover_match(row)
    return match[0] if match and match[0] in PHOTOS else ''

def catalog():
    return [dict(city=city.removesuffix('市'),title=row['title'],desc=row['desc'],
                 days=row['payload'].get('days'), tags=row['payload'].get('preferences',[]),
                 request=row['payload'].get('request',''), stops=base._stops_of(row), photo=photo_id(row))
            for city,rows in base.CITY_CARDS.items() for row in rows]

def build():
    # The four source artworks are embedded verbatim; the browser displays the relevant photo regions.
    folder=Path.home()/'.codex'/'generated_images'/'01a29e08-cd83-72e1-8a5a-5502695fe459'
    ids=['2b31683d-a138-46ad-9214-4703a634663c','a459287a-3d7f-40dc-93cf-2bda21f76428',
         '0b641e15-0ae7-4b33-b839-f3009099e8b5','b88e32c7-d0dd-4194-bddd-b11af815ae3a']
    assets=[]
    for i,key in enumerate(ids):
        f=folder/('exec-'+key+'.png')
        selector = '.photo:before' if i == 0 else f'.c{i-1} .thumb,.c{i-1} .mapart:before'
        old_prefix = selector+'{background-image:url("data:image/png;base64,'
        selector += f',.pj-art{i-1}' if i else ''
        prefix = selector+'{background-image:url("data:image/png;base64,'
        if f.is_file():
            assets.append(prefix+base64.b64encode(f.read_bytes()).decode()+'")}')
        else:
            line=next(line for line in SITE.read_text('utf-8').splitlines() if line.startswith((prefix,old_prefix)))
            assets.append(prefix+line.split('base64,',1)[1])
    content=(HERE/'index.html').read_text('utf-8-sig')
    assets.append(':root{--editorial-mark:url('+journal.editorial_mark_uri(vector=True)+')}')
    content=content.replace('/*STYLES*/',(HERE/'wind.css').read_text('utf-8-sig')+'\n'+ '\n'.join(assets))
    data=json.dumps(catalog(),ensure_ascii=False).replace('<',r'\u003c')
    content=content.replace('/*SCRIPT*/','const routes='+data+';\nconst preferenceRates='+json.dumps(profile.SUGGESTED_PER_PERSON_DAY,ensure_ascii=False)+';\n'+(HERE/'wind.js').read_text('utf-8-sig')+'\n'+(HERE/'wind-prep.js').read_text('utf-8-sig'))
    content=local_runtime.stamp_bundle(content,ROOT,HERE)
    tmp=SITE.with_suffix('.html.building');tmp.write_text(content,encoding='utf-8');os.replace(tmp,SITE)
    print('Built',SITE, len(catalog()), 'routes,', len(PHOTOS),'local photos')

def take(d,keys):
    return {k:d[k] for k in keys.split() if k in d and isinstance(d[k],(str,float,int,bool))}

PREP_CONTEXT = "rooms local_only reference_date scope_reference transport_reference budget_reference transport_mode hotel_requirements hotel_style dietary max_walk_km min_rest_minutes max_daily_hours strict_accessibility self_arranged_meals self_meal_budget_pp_day"
PREP_ROW = "name start end type cost cost_basis price_pending price_source price_url schedule_url booking_url booking_note opening_url venue_url menu_url website address note open_time needs_booking booking_required long_haul long_haul_mode transport query_city roadtrip_rental lat lng self_arranged_meal user_confirmed_hotel"


def prepare_current_plan(p):
    """Rebuild the worklist after browser-side edits; local pure computation only."""
    c=take(p.get("context") or {},PREP_CONTEXT)
    c.update(city=str(p.get("city") or ""),origin=str(p.get("origin") or ""),people=int(p.get("people") or 1),
             budget=float(p.get("budget") or 0),start_date=str(p.get("start") or ""))
    source_days=p.get("days") or []
    if not isinstance(source_days,list) or len(source_days)>10:
        raise ValueError("invalid preparation days")
    days=[]
    for i,d in enumerate(source_days):
        items=d.get("items") or []
        if not isinstance(items,list) or len(items)>100:
            raise ValueError("invalid preparation items")
        days.append(dict(day=i+1,date=str(d.get("date") or ""),items=[take(x,PREP_ROW) for x in items]))
    c["days"]=len(days)
    itinerary=dict(days=days,long_haul={"mode":str(p.get("long_haul_mode") or "")},
                   _preparation_checked={k:True for k,v in (p.get("checked") or {}).items()
                                         if isinstance(k,str) and len(k)==24 and v is True})
    result=dict(constraints=c,itinerary=itinerary,status="needs_adjustment" if p.get("localEdited") else p.get("status"),
                issues=[str(v)[:200] for v in (p.get("issues") or [])[:30]],example=bool(p.get("demo")))
    return preparation.build(result)


def present(r, reference=None):
    c=r.get('constraints') or {}
    it=r.get('itinerary') or {}
    days=[]
    overview=journal.overview(r)
    for day_number,day in enumerate(it.get('days',[]),1):
        rows=[]
        for index,row in enumerate(day.get('items') or []):
            if not row.get('name'): continue
            x=take(row,'name start end type cost cost_basis price_pending price_source price_url venue_url menu_url website menu address note open_time locked reserved needs_booking transport route_minutes budget_item long_haul lat lng unit_price price_quantity price_currency schedule_url booking_url booking_note opening_url booking_required roadtrip_rental photo_credit photo_source gateway_action roadtrip_anchor long_haul_mode reference_budget_cap activity_buffer_before coordinate_system query_city self_arranged_meal user_confirmed_hotel')
            if row.get('type') in ('hotel','accommodation'):x['hotel_quality']=hotel_quality.public(row)
            x['source_index']=index
            x['navigation']=navigation.links_for(r,day_number-1,index)
            x['display_mode']=journal.item_mode(row)
            x['accounting_only']=journal.accounting(row)
            amount=journal.number(row.get('cost'))
            display=journal.price(row)
            label=('待核实' if journal.price_pending(row) else '预算上限' if '预算上限' in display else '估算' if '估算' in display else '免费' if display=='免费' else '¥0' if amount==0 else '本人确认房费' if row.get('user_confirmed_hotel') is True else '来源价格')
            x['source_price']={'amount':amount,'pending':journal.price_pending(row),'label':label,'display':display}
            x['route']=take(row.get('route') or {},'from mode minutes distance_m walking_distance_m driving_distance_m driving_minutes drive_rest_buffer_minutes scenic_shuttle estimated provider summary depart_at cross_city_access overnight_access from_previous_night self_drive')
            x['journal_photo']=str(row.get('journal_photo') or '')
            x['photo_checked']=bool(row.get('photo_checked'))
            if journal.image_url(x['journal_photo']):x['photo_key']=hashlib.sha256(x['journal_photo'].encode('utf8')).hexdigest()[:32]
            if reference and x['photo_checked'] and journal.image_url(x['journal_photo']):
                x['journal_photo']='/api/photo?reference='+quote(reference['id'])+'&fingerprint='+quote(reference['fingerprint'])+'&day='+str(day_number)+'&index='+str(index)
            x['photos'] = [url for url in row.get('photos') or [] if isinstance(url, str) and url.startswith('https://')][:4]
            rows.append(x)
        days.append(dict(items=rows,title=journal.day_title(day),note=day.get('weather_note') or '',date=day.get('date')))
    prep_warning=str(r.get('_prep_warning') or '')
    if reference and r.get('release_checked'):
        try:prep=preparation_progress.read({**r,'_local_id':reference['id']})
        except preparation_progress.ProgressError as exc:
            prep=preparation.build(preparation_progress.snapshot(r));prep_warning=str(exc)
    else:prep=preparation.build(r)
    visit_warning=str(r.get('_visit_warning') or '');visit=None
    if reference and r.get('release_checked'):
        try:visit=visit_progress.read({**r,'_local_id':reference['id']})
        except visit_progress.VisitError as exc:visit_warning=str(exc)
        for d in days:
            for x in d['items']:x.pop('done',None)
        for mark in (visit or {}).get('stops',[]):
            row=days[mark['day']-1]['items'][mark['index']];row.update(visit_id=mark['id'],done=mark['done'])
    editorial=wind_execution.cover_meta(r,reference) if reference and r.get('release_checked') else None
    profile=comparison.profile(r)
    atlas=road_atlas.build(r,profile=profile)
    from travel_agent import fit
    fit_report=fit.build(r,profile=profile)
    return dict(city=c.get('city') or it.get('city','目的地'), start=c.get('start_date') or date.today(),
                people=c.get('people',1),budget=overview['cap'],origin=c.get('origin',''),
                label=(r.get('variant') or {}).get('label','我的路线'),days=days,
                status=str(r.get('status') or ''),release_checked=bool(r.get('release_checked')),source_ref=reference,
                route_title=journal.route_title(r),cover_title=journal.cover_title(r),edition_id=journal.edition_id(r),date_label=journal.reference_date_label(r),editorial_cover=editorial,
                comparison=profile,route_atlas=atlas,fit=fit_report,hotel_quality=hotel_quality.summary(r),self_arranged_meals=self_meals.enabled(c),
                formal_budget={'total':overview['total'],'cap':overview['cap'],'pending':overview['pending'],'missing_stays':overview['missing_stays'],'caption':journal.budget_caption(overview)} if r.get('release_checked') else None,
                prep_context=take(c,PREP_CONTEXT),long_haul_mode=(it.get("long_haul") or {}).get("mode",""),
                preparation=prep,prep_warning=prep_warning,visit_progress=visit,visit_warning=visit_warning,
                tips=preparation.guide_tips(r)[:15],
                issues=[str(s) for s in r.get('issues') or []][:15],
                source='示例' if r.get('example') or r.get('source')=='example' else
                       '草稿' if r.get('draft') or r.get('source')=='draft' else '规划结果',
                sources=r.get('map_sources',[]), abroad=config.is_overseas(str(c.get('city',''))))

class FormIssue(ValueError):
    """A correctable input problem, safe to show without starting an agent."""


def payload(p):
    text=str(p.get('idea',''))[:500]
    d=base._idea_constraints(text)
    d.update({k:str(p.get(k) or '').strip()[:140] for k in
        'city origin transport_mode hotel_requirements budget_style hotel_style food_style transport_priority pace dietary must_do start_date'.split()})
    if d['city'] in ('新疆', '新疆维吾尔自治区'):
        d['city'] = '乌鲁木齐市'
    if not d['city']: raise FormIssue('请选择目的地。')
    if (day_issue:=agent.date_issue({'start_date':d.get('start_date'),'reference_date':p.get('reference_date')})):
        raise FormIssue(day_issue)
    if p.get('scope_reference') is True or p.get('transport_reference') is True:
        raise FormIssue('出发地或往返交通方式仍是参考，请统一确认实际出行范围。')
    explicit_local=p.get('local_only') is True or d['origin']=='仅规划市内'
    if not d['origin'] and not explicit_local:
        raise FormIssue('还差出发地。已在当地？请明确勾选「仅规划当地（不含往返）」。')
    if config.is_overseas(d['city']) and not explicit_local and d['origin']!=d['city']:
        raise FormIssue('境外目前仅规划当地行程，不包含跨境往返。请明确勾选仅当地后再开始。')
    if explicit_local or d['origin'].removesuffix('市')==d['city'].removesuffix('市'):
        d.update(origin=d['city'],local_only=True)
    parsed=base.parse_plan_text(text,allow_lookup=False)
    intent=natural.transport_intent(text,parsed.get('origin') or d['origin'],parsed.get('city') or d['city'])
    if not d.get('local_only'):
        if intent['conflict']:
            raise FormIssue('旅行想法涉及不同跨城方式，目前只支持同一往返交通方式；请统一去返方式。')
        if intent['mode'] and d['transport_mode']!=intent['mode']:
            raise FormIssue('想法写的是'+long_haul.MODE_LABELS[intent['mode']]+'，但所选往返方式不同；请统一出行方式后再开始。')
    if intent['local_self_drive']:d['local_self_drive']=True
    explicit_needs={}
    for key,cap in (('max_walk_km',30),('min_rest_minutes',180),('max_daily_hours',12)):
        if key not in p:continue
        try:value=float(p[key])
        except (TypeError,ValueError):raise FormIssue('活动限制须为实际数字，不能默认为不限。')
        if not 0<=value<=cap or key=='min_rest_minutes' and value!=int(value):
            raise FormIssue('活动限制超出允许范围，请检查步行、午休与活动时长。')
        explicit_needs[key]=value
    if 'strict_accessibility' in p:
        if type(p['strict_accessibility']) is not bool:raise FormIssue('请明确选择是否需要全程无障碍。')
        explicit_needs['strict_accessibility']=p['strict_accessibility']
    inferred_needs=profile.infer_needs(text)
    if p.get("needs_reviewed") is not True and any(k in inferred_needs and v!=inferred_needs[k] for k,v in explicit_needs.items()):
        raise FormIssue("想法中的活动硬要求与当前确认项不同，请进入偏好核对并应用本次限制，不会擅自取消。")
    d.update(profile.resolve_needs(explicit_needs,text))
    for k,m in [('days',10),('people',50),('rooms',50),('budget',100000000)]:
        v=int(p[k])
        if not 1<=v<=m: raise ValueError
        d[k]=v
    if d['rooms']>d['people']:raise ValueError
    if d.get('strict_accessibility') or '无障碍' in d.get('hard',[]):
        raise FormIssue(accessibility_evidence.blocker(d))
    if 'flight_reference_only' in p and type(p['flight_reference_only']) is not bool:raise FormIssue('请明确是否接受航班参考。')
    d['flight_reference_only']=p.get('flight_reference_only') is True
    d['flight_budget_cap']=p.get('flight_budget_cap') if d['flight_reference_only'] else 0
    if (flight_issue:=flight_sources.reference_issue(d)):raise FormIssue(flight_issue)
    if "confirmed_hotel" in p and type(p["confirmed_hotel"]) is not bool:raise FormIssue("请明确是否已经确认住宿。")
    d["confirmed_hotel"]=p.get("confirmed_hotel") is True
    if d["confirmed_hotel"]:
        for key in ("confirmed_hotel_name","confirmed_hotel_address"):d[key]=str(p.get(key) or "").strip()
        d["confirmed_hotel_nightly"]=p.get("confirmed_hotel_nightly")
        if (stay_issue:=confirmed_stay.scope_issue(agent.build_constraints(dict(d,request=text)))):raise FormIssue(stay_issue)
    if 'self_arranged_meals' in p and type(p['self_arranged_meals']) is not bool:raise FormIssue('请明确是否自行安排餐食。')
    d['self_arranged_meals']=p.get('self_arranged_meals') is True
    d['self_meal_budget_pp_day']=p.get('self_meal_budget_pp_day')
    if (scope_block:=self_meals.scope_issue(d)):raise FormIssue(scope_block)
    if (food_block:=food_safety.blocker({**d,'request':text})):raise FormIssue(food_block)
    if p.get('companion'):d['companions']=[str(p['companion'])[:20]]
    d.update(confirmed=True,request=text,budget_custom=p.get('budget_custom') is True,per_person=None)
    return d

jobs={}
owners={}
cancelled_clients={}
last_seen={}
job_requests={}
attachments={}
finished_seen={}
detached_clients={}
ORPHAN_SECONDS=15
RECONNECT_SECONDS=30
lock=threading.RLock()


def _remove_job(key,*,cancel=False):
    """Called under the job lock. Remove every reference to this exact task."""
    entry=jobs.pop(key,None)
    if entry and cancel:entry[0].cancelled.set()
    last_seen.pop(key,None);job_requests.pop(key,None);attachments.pop(key,None);finished_seen.pop(key,None)
    for client,owned in list(owners.items()):
        if owned==key:
            owners.pop(client,None);detached_clients.pop(client,None)
            if cancel:cancelled_clients[client]=time.monotonic()+120


def _sweep_jobs(now=None):
    """Expire detached/unattended running tasks, without touching finished results."""
    now=time.monotonic() if now is None else now
    with lock:
        for owner,deadline in list(cancelled_clients.items()):
            if deadline<now:cancelled_clients.pop(owner,None)
        for client,deadline in list(detached_clients.items()):
            if deadline>now:continue
            key=owners.get(client)
            if key in jobs:
                if not jobs[key][0].finished.is_set():
                    _remove_job(key,cancel=True);cancelled_clients[client]=now+120
            else:
                cancelled_clients[client]=now+120
            detached_clients.pop(client,None)
        for key,(job,started) in list(jobs.items()):
            if job.finished.is_set():
                if now-finished_seen.setdefault(key,now)>900:_remove_job(key)
            elif now-last_seen.get(key,now)>ORPHAN_SECONDS:
                _remove_job(key,cancel=True)


def _superseded_job():
    return {'error':'同一规划任务已经由另一个页面接回。此页不会重复启动或停止它。','code':'JOB_SUPERSEDED'}


def _expired_job():
    return {'error':'刚才的规划已暂停、失效或不在本机服务中。原旅行条件保留；重新开始需要再次确认。','code':'JOB_EXPIRED'}

def handle(op,p):
    if op=='food_safety':return {'report':food_safety.report(p)}
    if op=='accessibility':
        context=take(p,'city origin days people start_date transport_mode must_do hotel_requirements local_only')
        context['request']=str(p.get('idea') or '')[:500]
        context['accessibility_needs']=p.get('accessibility_needs')
        report=accessibility_evidence.checklist(context)
        return {'report':report,'markdown':accessibility_evidence.markdown(report)}
    if op in ('library_list','library_open','library_remove'):
        try:
            if op=='library_list':return wind_execution.saved_library()
            if op=='library_open':
                reference=p.get('reference');result=wind_execution.open_saved(reference);return {'plan':present(result,reference)}
            return wind_execution.remove_saved(p.get('reference'),confirm=p.get('confirm') is True)
        except revisions.Conflict as exc:return {'error':str(exc)}
    if op in ('visit_read','visit_mark'):
        try:
            result=wind_execution.source(p.get('reference'))
            if op=='visit_read':return visit_progress.read(result)
            return visit_progress.mark(result,p.get('stop'),p.get('done'))
        except (revisions.Conflict,visit_progress.VisitError) as exc:return {'error':str(exc)}
    if op in ('preparation_read','preparation_mark','preparation_migrate','preparation_assign'):
        try:
            result=wind_execution.source(p.get('reference'))
            if op=='preparation_read':return preparation_progress.read(result)
            if op=='preparation_mark':return preparation_progress.mark(result,p.get('task'),p.get('done'))
            if op=='preparation_assign':return preparation_progress.assign(result,p.get('task'),p.get('member'))
            return preparation_progress.migrate(result,p.get('tasks'),confirm=p.get('confirm') is True)
        except (revisions.Conflict,preparation_progress.ProgressError) as exc:return {'error':str(exc)}
    if op=='opening_refresh':
        try:return opening_refresh.refresh(wind_execution.source(p.get('reference')),p.get('day'),p.get('index'))
        except (opening_refresh.OpeningIssue,revisions.Conflict) as exc:return {'error':str(exc)}
    if op=='weather_refresh':
        try:return weather_refresh.refresh(wind_execution.source(p.get('reference')),p.get('day'))
        except (weather_refresh.WeatherIssue,revisions.Conflict) as exc:return {'error':str(exc)}
    if op=='safety_card':
        try:return safety_card.build(wind_execution.source(p.get('reference')),p.get('day'))
        except (ValueError,revisions.Conflict) as exc:return {'error':str(exc)}
    if op in ('ledger_read','ledger_add','ledger_delete','ledger_split'):
        try:
            result=wind_execution.source(p.get('reference'))
            if op=='ledger_read':return expenses.read(result)
            if op=='ledger_add':return expenses.add(result,record_id=p.get('record_id'),label=p.get('label'),amount=p.get('amount'),day=p.get('date'),category=p.get('category'))
            if op=='ledger_split':return expenses.split(result,p.get('record_id'),payer=p.get('payer'),participants=p.get('participants'))
            return expenses.delete(result,p.get('record_id'),confirm=p.get('confirm') is True)
        except (expenses.ExpenseError,revisions.Conflict) as exc:return {'error':str(exc)}
    if op in ('mode_preview','mode_apply'):
        try:
            if op=='mode_preview':return wind_execution.mode_preview(p.get('reference'),p.get('request') or {})
            result,ref=wind_execution.mode_apply(p.get('reference'),p.get('token'),confirm_progress=p.get('confirm_progress') is True)
            return {'plan':present(result,ref)}
        except revisions.Conflict as exc:return {'error':str(exc)}
    if op in ('skip_preview','skip_apply'):
        try:
            if op=='skip_preview':return wind_execution.skip_preview(p.get('reference'),p.get('request') or {})
            result,ref=wind_execution.skip_apply(p.get('reference'),p.get('token'),confirm_progress=p.get('confirm_progress') is True)
            return {'plan':present(result,ref)}
        except revisions.Conflict as exc:return {'error':str(exc)}
    if op in ('swap_preview','swap_apply'):
        try:
            if op=='swap_preview':return wind_execution.swap_preview(p.get('reference'),p.get('request') or {})
            result,ref=wind_execution.swap_apply(p.get('reference'),p.get('token'),p.get('candidate'),confirm_progress=p.get('confirm_progress') is True)
            return {'plan':present(result,ref)}
        except revisions.Conflict as exc:return {'error':str(exc)}
    if op in ('execution_preview','execution_apply','execution_save'):
        try:
            if op=='execution_preview':return wind_execution.preview(p.get('reference'),p.get('request') or {})
            if op=='execution_save':return wind_execution.keep(p.get('reference'))
            result,ref=wind_execution.apply(p.get('reference'),p.get('token'))
            return {'plan':present(result,ref)}
        except revisions.Conflict as exc:return {'error':str(exc)}
    if op=='prepare':
        return prepare_current_plan(p)
    if op=='parse':
        t=str(p.get('idea',''))[:500]
        found=base.parse_plan_text(t,allow_lookup=False)
        if not found.get('city') and found.get('province') == '新疆维吾尔自治区':
            found['city'] = '乌鲁木齐市'
            found['destination_note'] = '新疆范围很大，先以乌鲁木齐为落脚城市；想去伊犁或喀什，可在下方改成具体城市。'
        if found.get('start') and found.get('end') and not found.get('days'):
            found['days']=(found['end']-found['start']).days+1
        parsed={**take(found,'city days people budget origin per_person destination_note transport_mode local_self_drive'),**profile.infer(t),**profile.infer_needs(t),
                'transport_conflict':found.get('transport_conflict',[]),
                'local_only':natural.local_scope_intent(t),
                'start_date':str(found.get('start') or '')}
        companions = base.plain_companions(found.get('companions') or [])
        if len(companions)==1: parsed['companion']=companions[0]
        return parsed
    if op=='validate':
        try:payload(p)
        except FormIssue as exc:return {'error':str(exc)}
        return {'ready':True}
    if op in ('detach','resume'):
        client=str(p.get('client') or '')[:100]
        requested=str(p.get('job') or '')
        attachment=str(p.get('attachment') or '')[:100]
        if not client:return _expired_job() if op=='resume' else {'detached':False}
        with lock:
            now=time.monotonic();_sweep_jobs(now)
            key=owners.get(client)
            if client in cancelled_clients or (requested and key!=requested):
                return _expired_job() if op=='resume' else {'detached':False}
            if op=='detach':
                # A page can disappear just before its plan POST returns. A
                # pending lease preserves that exact owner, never launches work.
                if key and key not in jobs:return {'detached':False}
                if key and attachments.get(key) and attachments[key]!=attachment:return {'detached':False}
                if key and jobs[key][0].finished.is_set():return {'detached':True}
                if not key and len(detached_clients)>=100:return {'detached':False}
                deadline=now+RECONNECT_SECONDS
                detached_clients[client]=deadline
                if key:last_seen[key]=deadline-ORPHAN_SECONDS
                return {'detached':True,'grace_seconds':RECONNECT_SECONDS}
            if not key:
                return {'pending':True} if client in detached_clients else _expired_job()
            if key not in jobs:return _expired_job()
            if attachments.get(key) and not attachment:return _expired_job()
            if attachment:attachments[key]=attachment
            detached_clients.pop(client,None);last_seen[key]=now
            return {'job':key,'resumed':True,'finished':jobs[key][0].finished.is_set()}
    if op=='plan':
        try:d=payload(p)
        except FormIssue as exc:return {'error':str(exc)}
        count=p.get('variant_count',3) if p.get('multi') else 1
        if type(count) is not int or count not in (1,2,3,4) or p.get('multi') and count<2:return {'error':'请选择2、3或4套候选，避免额外重复调用。'}
        if not config.llm_candidates(): return {'error':'原项目还没有可用的模型配置。你可以先打开城市样册。'}
        with lock:
            client=str(p.get('client') or '')[:100]
            attachment=str(p.get('attachment') or '')[:100]
            now=time.monotonic()
            _sweep_jobs(now)
            if client and client in cancelled_clients:
                return _expired_job()
            signature=hashlib.sha256(json.dumps([d,count],sort_keys=True,ensure_ascii=False,default=str).encode('utf8')).hexdigest()
            prior=owners.get(client) if client else None
            if prior in jobs:
                if job_requests.get(prior)==signature:return {'job':prior,'resumed':True}
                return {'error':'当前任务标识已属于另一组条件，请重新确认旅行需求。'}
            for old_key,(old_job,_) in list(jobs.items()):
                if not old_job.finished.is_set():_remove_job(old_key,cancel=True)
            key=secrets.token_urlsafe(18)
            origin='仅规划市内' if d.get('local_only') else f"从{d['origin']}出发"
            rules=f"{origin}，目的地{d['city']}，{d['start_date']}开始，{d['days']}天，{d['people']}人，总预算{d['budget']}元。"
            req=rules
            if d['request']:
                req+='其他旅行想法（如有冲突，以已确认的日期、地点、人数、预算和偏好为准）'+d['request']
            job=base._PlanJob(req,d,variants=count)
            jobs[key]=(job,time.monotonic())
            last_seen[key]=detached_clients.get(client,now+ORPHAN_SECONDS)-ORPHAN_SECONDS
            job_requests[key]=signature
            if attachment:attachments[key]=attachment
            if client: owners[client]=key
            job.start()
            return {'job':key}
    if op in ('poll','cancel'):
        if op=='cancel':
            with lock:
                client=str(p.get('client') or '')[:100]
                key=owners.get(client) if client else p.get('job')
                if key in jobs and attachments.get(key) and attachments[key]!=str(p.get('attachment') or '')[:100]:
                    return _superseded_job()
                if client:cancelled_clients[client]=time.monotonic()+120
                if key and key in jobs:_remove_job(key,cancel=True)
                if client:
                    owners.pop(client,None);detached_clients.pop(client,None)
            return {'cancelled':True}
        with lock:
            now=time.monotonic();_sweep_jobs(now)
            key=p.get('job')
            if key not in jobs:return _expired_job()
            job,_=jobs[key]
            client=str(p.get('client') or '')[:100]
            if any(owned==key for owned in owners.values()) and owners.get(client)!=key:return _expired_job()
            if attachments.get(key) and attachments[key]!=str(p.get('attachment') or '')[:100]:return _superseded_job()
            if any(owned==key and owner in detached_clients for owner,owned in owners.items()):
                return {'error':'页面已离开，需先恢复原任务。','code':'JOB_DETACHED'}
            last_seen[key]=now + (600 if p.get('background') is True else 0)
        if not job.finished.is_set():
            stage=max(job.done.copy(),default=0)
            return dict(progress=job.live or base.PLAN_STAGES[stage][0],count=job.variant_done,
                        outline=[x.get('name') for d in ((job.outline or {}).get('itinerary') or {}).get('days', []) for x in d.get('items', []) if x.get('name')][:8])
        plans=[]
        for x in job.results or [job.result]:
            if not x or not x.get('release_checked') or journal.release_problems(x):continue
            with lock:
                if not x.get('_wind_ref'):
                    try:x['_wind_ref']=wind_execution.archive(x)
                    except wind_execution.SourceUnavailable:pass
            plans.append(present(x,x.get('_wind_ref')))
        if not plans:
            if isinstance(job.error,journal.ReleaseError):return {'error':str(job.error)}
            if isinstance(job.error,agent.AgentError):return {'error':'这次没能规划成功：'+zh_labels.friendly_error(job.error)}
            return {'error':'未能生成完整行程。请检查地图和模型服务，或修改旅行条件再试。'}
        report=getattr(job,'variant_report',None)
        if report:
            for plan in plans:plan['variant_report']=report
        return {'plans':plans,'comparison_context':comparison.cohort([p['comparison'] for p in plans]),'variant_report':report}
    raise ValueError

def stop_orphaned_jobs():
    while True:
        time.sleep(3)
        _sweep_jobs()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def send_data(self,content,mime):
        try:
            self.send_response(200)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Length',str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
            # Reload/closing can abort an in-flight heartbeat after its state
            # update; the exact task remains governed by its reconnect lease.
            return
    def send_problem(self,code,message):
        # HTTP status lines are ASCII/Latin-1. Localized explanation belongs in
        # UTF-8 JSON, never the reason phrase (otherwise the client disconnects).
        data=json.dumps({'error':str(message)},ensure_ascii=False).encode('utf8')
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers();return self.wfile.write(data)

    def do_GET(self):
        if self.headers.get('Host')!=host:return self.send_error(404)
        if self.path=='/api/health':
            runtime=getattr(self.server,'runtime_manifest',None)
            if not runtime:return self.send_error(503,'Runtime identity unavailable')
            return self.send_data(json.dumps(runtime).encode('utf8'),'application/json')
        if self.path.startswith('/cover/'):
            p=PHOTOS.get(self.path[7:])
            if not p or not p.is_file(): return self.send_error(404)
            return self.send_data(p.read_bytes(),'image/webp')
        if self.path.startswith('/api/swap-photo?'):
            return self.send_swap_photo()
        if self.path.startswith('/api/photo?'):
            return self.send_photo()
        if self.path.startswith('/api/html?'):
            return self.send_portable('html')
        if self.path.startswith('/api/ics?'):
            return self.send_portable('ics')
        if self.path.startswith('/api/preparation_calendar?'):
            return self.send_portable('preparation_calendar')
        if self.path.startswith('/api/pdf'):
            return self.send_pdf()
        if self.path!='/':return self.send_error(404)
        # Production server freezes the verified bundle at startup, so disk
        # rebuilds cannot pair a newer page with stale loaded Python modules.
        page=getattr(self.server,'site_snapshot',None)
        self.send_data(page if page is not None else SITE.read_bytes(),'text/html')

    def send_photo(self):
        qs=parse_qs(urlparse(self.path).query)
        try:
            ref={'id':(qs.get('reference') or [''])[0],'fingerprint':(qs.get('fingerprint') or [''])[0]}
            data=wind_execution.photo(ref,int((qs.get('day') or ['0'])[0]),int((qs.get('index') or ['-1'])[0]))
        except (ValueError,revisions.Conflict,TypeError,KeyError):data=None
        if not data:return self.send_error(404,'Verified place photograph unavailable')
        self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','private, max-age=300');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)

    def send_swap_photo(self):
        qs=parse_qs(urlparse(self.path).query)
        try:data=wind_execution.swap_photo((qs.get('token') or [''])[0],int((qs.get('candidate') or ['-1'])[0]))
        except (ValueError,TypeError,KeyError):data=None
        if not data:return self.send_error(404,'Verified replacement photograph unavailable')
        self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','private, max-age=120');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)

    def send_portable(self,kind):
        qs=parse_qs(urlparse(self.path).query)
        try:
            res=wind_execution.source({'id':(qs.get('reference') or [''])[0],'fingerprint':(qs.get('fingerprint') or [''])[0]})
            if kind=='html':
                private=qs.get('private')==['1'] or qs.get('prep')==['1']
                legacy=qs.get('checked',[])[:64] if qs.get('prep')==['1'] else None
                res=preparation_progress.snapshot(res,include_private=private,legacy_ids=legacy)
                data=now.carry_on_html(res,strict=True,today=date.today()).encode('utf8');mime='text/html; charset=utf-8';suffix='-离线旅行手册.html'
            elif kind=='preparation_calendar':
                res=preparation_progress.snapshot(res,include_private=True)
                data=calendar_export.build_preparation_reminders(res);mime='text/calendar; charset=utf-8';suffix='-预约参考提醒.ics'
            else:
                data=calendar_export.build(res);mime='text/calendar; charset=utf-8';suffix='-暂定行程.ics'
        except (revisions.Conflict,journal.ReleaseError,calendar_export.CalendarError,preparation_progress.ProgressError) as exc:
            data=json.dumps({'error':str(exc)},ensure_ascii=False).encode('utf8')
            self.send_response(409);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();return self.wfile.write(data)
        except Exception as exc:
            print('Portable export failed',type(exc).__name__)
            return self.send_error(500,'Portable export failed')
        city=(res.get('constraints') or {}).get('city') or '旅行'
        self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Disposition',f"attachment; filename*=UTF-8''{quote(city+suffix)}");self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(data)

    def send_pdf(self):
        qs=parse_qs(urlparse(self.path).query)
        reference=(qs.get('reference') or [''])[0]
        if reference:
            try:res=wind_execution.source({'id':reference,'fingerprint':(qs.get('fingerprint') or [''])[0]})
            except wind_execution.SourceUnavailable:return self.send_problem(409,'无法打开精确本机原件，请重新打开已保存的正式行程。')
        else:
            key=(qs.get('job') or [''])[0]
            try: vi=int((qs.get('variant') or ['0'])[0] or 0)
            except ValueError: vi=0
            with lock:
                entry=jobs.get(key)
            if not entry: return self.send_problem(404, '规划已不在本机内存，请重新打开正式原件。')
            jr=entry[0]
            res=(jr.results[vi] if jr.results and 0<=vi<len(jr.results) else jr.result)
        if not res or not res.get('release_checked'): return self.send_problem(409, '暂无通过验收的行程。')
        try:
            private=bool(reference and (qs.get('private')==['1'] or qs.get('prep')==['1']))
            legacy=qs.get('checked',[])[:64] if qs.get('prep')==['1'] else None
            res=preparation_progress.snapshot(res,include_private=private,legacy_ids=legacy)
            data=pdf_export.build_itinerary_pdf(res,strict=True)
        except (journal.ReleaseError,preparation_progress.ProgressError) as exc:
            return self.send_problem(409, '未通过成稿校验：'+str(exc))
        except Exception as exc:
            print('PDF failed', type(exc).__name__)
            return self.send_problem(500, 'PDF 生成失败，请重试。')
        city=((res.get('constraints') or {}).get('city') or (res.get('itinerary') or {}).get('city') or '行程')
        fname=f"{city}-私人旅行杂志.pdf"
        self.send_response(200)
        self.send_header('Content-Type','application/pdf')
        self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{quote(fname)}")
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(data)
    def do_POST(self):
        if (self.headers.get('Host')!=host or self.headers.get('Origin')!='http://'+host
            or self.headers.get('Content-Type')!='application/json' or not self.path.startswith('/api/')):
            return self.send_error(403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            limit=131072 if self.path=="/api/prepare" else 32768
            if not 0<size<=limit: raise ValueError
            obj=handle(self.path[5:],json.loads(self.rfile.read(size)))
            data=json.dumps(obj,default=str,allow_nan=False).encode()
        except (ValueError,TypeError,KeyError):
            data=json.dumps({'error':'请检查城市、出发日期、人数或房间数，必要时重新开始。'}).encode()
        except Exception as exc:
            print('Request failed',type(exc).__name__)
            data=json.dumps({'error':'暂时无法读取规划结果，请重试。'}).encode()
        self.send_data(data,'application/json')

class LoopbackServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can otherwise accept another live listener's port.
    allow_reuse_address=not hasattr(socket,'SO_EXCLUSIVEADDRUSE')
    def server_bind(self):
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


def create_server(port=8516,*,snapshot=None,identity=None):
    """Only loopback; tests may request an ephemeral independent port."""
    global host
    data=SITE.read_bytes() if snapshot is None else snapshot
    expected=local_runtime.manifest(ROOT,HERE,data) if identity is None else identity
    server=LoopbackServer(('127.0.0.1',port),Handler)
    host='127.0.0.1:'+str(server.server_address[1]);server.site_snapshot=data;server.runtime_manifest=expected
    return server


def cli(argv=None):
    global host
    parser=argparse.ArgumentParser(description='随风本机伴旅（仅127.0.0.1）')
    parser.add_argument('--build',action='store_true');parser.add_argument('--open',action='store_true');parser.add_argument('--check',action='store_true');parser.add_argument('--port',type=int,default=8516)
    args=parser.parse_args(argv)
    if args.build:
        try:build();return 0
        except (local_runtime.RuntimeMismatch,OSError,StopIteration) as exc:print('界面构建失败，未覆盖原文件：'+str(exc),file=sys.stderr);return 2
    if not 1<=args.port<=65535:
        print('端口必须为1至65535。',file=sys.stderr);return 2
    host='127.0.0.1:'+str(args.port)
    try:
        snapshot=SITE.read_bytes();identity=local_runtime.manifest(ROOT,HERE,snapshot)
    except (OSError,local_runtime.RuntimeMismatch) as exc:
        print(str(exc),file=sys.stderr,flush=True);return 2
    def existing():
        verdict=local_runtime.compare_service(host,identity)
        if verdict=='exact':
            print('本机同版本伴旅已在运行；源码、Python、界面与依赖版本一致。',flush=True)
            if args.open and not args.check:webbrowser.open('http://'+host+'/')
            return 0 if args.open or args.check else 2
        print('当前端口被'+('旧版随风服务' if verdict=='stale' else '未能确认身份的本机服务')+'占用。没有打开不匹配页面、没有终止进程；关闭你自己的旧启动窗口，或明确选择其他空闲端口再启动。',file=sys.stderr,flush=True)
        return 2
    if args.check:
        if not local_runtime.port_available(args.port):return existing()
        print('正式源码、界面与依赖版本一致；本机端口可用。未启动服务或打开浏览器。',flush=True);return 0
    if not local_runtime.port_available(args.port):return existing()
    try:server=create_server(args.port,snapshot=snapshot,identity=identity)
    except OSError:
        return existing()
    print('http://'+host+'/',flush=True)
    threading.Thread(target=stop_orphaned_jobs,daemon=True).start()
    if args.open:webbrowser.open('http://'+host+'/')
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
    return 0


if __name__=='__main__':raise SystemExit(cli())
