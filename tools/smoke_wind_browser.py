"""Run the production Wind browser offline with visibly synthetic UI fixtures.

No external API, real trip, account, order, or production photo is used.
Windows uses installed Edge; CI uses pinned Playwright Chromium headless shell.
"""
import os,sys,json,time,threading,hashlib,random
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from copy import deepcopy
from unittest.mock import patch
from PIL import Image,ImageDraw
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from test_first_use_wind import companion
from test_verified_swap import base
from travel_agent import journal,pdf_export
def run():
 with TemporaryDirectory(prefix='suifeng-browser-ci-') as tmp, patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp,'MAP_PROVIDER':'osm'}):
  r=base();assert not journal.release_problems(r)
  # Test-only geometric JPEGs, never actual photographs or travel suggestions.
  for i,(_,_,x) in enumerate(pdf_export.photo_locations(r['itinerary']['days'])):
   u=journal.image_url(x['journal_photo']);p=Path(tmp)/'photo_cache'/(hashlib.sha256(u.encode()).hexdigest()+'.jpg');p.parent.mkdir(exist_ok=True)
   rng=random.Random(810+i);im=Image.new('RGB',(960,640));d=ImageDraw.Draw(im)
   for yy in range(8):
    for xx in range(9):
     shade=rng.randrange(20,235);d.rectangle((xx*107,yy*80,(xx+1)*107,(yy+1)*80),fill=(shade,shade,shade))
   d.text((20,20),f'SYNTHETIC UI FIXTURE {i}',fill='white');im.save(p)
  w=companion();event=threading.Event();event.set();w.jobs['smoke']=(SimpleNamespace(finished=event,results=[r],result=r,error=None,variant_report=None),time.monotonic())
  bad=deepcopy(r)
  raw=next((Path(tmp)/'photo_cache').glob('*.jpg')).read_bytes()
  for i,(_,_,x) in enumerate(pdf_export.photo_locations(bad['itinerary']['days'])):
   u=f'https://example.test/duplicate-{i}.jpg';x.update(journal_photo=u,photos=[u]);(Path(tmp)/'photo_cache'/(hashlib.sha256(u.encode()).hexdigest()+'.jpg')).write_bytes(raw)
  assert not journal.release_problems(bad)
  w.jobs['bad-photos']=(SimpleNamespace(finished=event,results=[bad],result=bad,error=None,variant_report=None),time.monotonic())
  # All browser traffic is restricted to this test server; any service I/O fails.
  with patch('requests.sessions.Session.request',side_effect=AssertionError('External network forbidden in browser smoke')) as forbidden:
   server=w.create_server(0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();url='http://127.0.0.1:'+str(server.server_address[1]);h={'Origin':url,'Content-Type':'application/json'}
   try:
    with sync_playwright() as pw:
     b=pw.chromium.launch(headless=True,channel='msedge' if sys.platform=='win32' else None)
     outbound=[]
     def guard(route):
      u=route.request.url
      if u.startswith(url+'/') or u.startswith(('blob:','data:')):route.continue_()
      else:outbound.append(u);route.abort()
     def context(viewport):
      c=b.new_context(viewport=viewport,accept_downloads=True)
      c.route('**/*',guard)
      return c
     desktop=context({'width':1440,'height':1000});p=desktop.new_page();errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
     p.goto(url+'/');p.wait_for_function('live===true')
     # Explicit date boundary: the running HTTP endpoint cannot create a model
     # task for a missing, vague or expressly unconfirmed calendar date.
     from datetime import date,timedelta
     f=dict(idea="梅州两天，夏秋出游",city="梅州市",origin="梅州市",local_only=True,transport_mode="auto",days=2,people=2,rooms=1,budget=3000)
     with patch.object(w.base,"_PlanJob") as no_job:
      for extra in ({},{"start_date":"6–9月"},{"start_date":str(date.today()+timedelta(days=20)),"reference_date":True}):
       response=p.request.post(url+"/api/plan",headers=h,data=json.dumps(dict(f,**extra))).json()
       assert "具体且有效" in response["error"],response
      no_job.assert_not_called()
     # A replayed tentative scope or contradictory selected mode must not launch.
     cross=dict(idea="深圳坐高铁往返北京",city="北京市",origin="深圳市",transport_mode="high_speed",days=2,people=2,rooms=1,budget=3000,start_date=str(date.today()+timedelta(days=20)))
     with patch.object(w.base,"_PlanJob") as no_job:
      for extra in ({"scope_reference":True},{"transport_reference":True},{"transport_mode":"flight"}):
       response=p.request.post(url+"/api/plan",headers=h,data=json.dumps(dict(cross,**extra))).json()
       assert "仍是参考" in response["error"] or "统一出行方式" in response["error"],response
      no_job.assert_not_called()
     # Both explicit five-digit totals and item-specific prices must be parsed
     # into the actual budget field, not a truncated or hotel-only amount.
     for idea in ("深圳去北京2人，总预算10000元","酒店每晚500元，深圳去北京2人，预算10000元"):
      money=p.request.post(url+"/api/parse",headers=h,data=json.dumps({"idea":idea})).json()
      assert money["budget"]==10000,money
     # Public booking policy in a synthetic local-only request, not an itinerary,
     # stock query or official order. The actual browser renders backend data.
     policy=p.request.post(url+'/api/prepare',headers=h,data=json.dumps(dict(city="北京",origin="北京",start="2027-09-05",people=1,budget=1000,context={"local_only":True},status="ok",days=[dict(date="2027-09-05",items=[dict(name="故宫博物院",type="attraction",address="景山前街4号",lng=116.394,lat=39.918,start="09:00",end="10:00",cost=60,cost_basis="confirmed",reserved="09:00")])]))).json()
     ticket=next(t for t in policy["tasks"] if t["title"]=="故宫博物院")
     assert ticket["booking_window"]["availability"]=="not_checked" and not ticket["done"]
     rendered=p.evaluate("""t=>{const el=document.createElement('div');el.innerHTML=prepTaskRow(t);return {text:el.innerText,links:Array.from(el.querySelectorAll('a')).map(a=>a.href),checked:el.querySelector('input[type=checkbox]').checked}}""",ticket)
     assert "2027-08-29 20:00" in rendered["text"] and "未实时查目标日期" in rendered["text"] and not rendered["checked"],rendered
     assert ticket["booking_window"]["source"] in rendered["links"],rendered
     assert p.evaluate("q=>prepTaskPrintLines({preparation:q}).some(t=>t.includes('2027-08-29 20:00'))",policy)
     # DOM presentation uses the same production rights markup, with no identity
     # field, no persistent selected categories and a real local text download.
     original_storage=p.evaluate("JSON.stringify(localStorage)")
     p.evaluate("""q=>{const e=document.createElement('section');e.id='qaRightsFixture';e.innerHTML=rightsMarkup(q);document.body.appendChild(e);e.querySelectorAll('[data-rights-topic]').forEach(x=>x.onchange=()=>rightsUpdate(q))}""",policy)
     p.locator('#qaRightsFixture summary').click()
     assert p.locator('#prepRightsDownload').is_disabled()
     p.locator('#qaRightsFixture [value=family]').check()
     assert "故宫未成年人参观" in p.locator('#prepRightsResult').inner_text()
     assert "故宫长者票" not in p.locator('#prepRightsResult').inner_text()
     assert p.locator('#prepRightsResult a[href*="young.dpm.org.cn"]').count()==1
     with p.expect_download(timeout=15000) as right_download:p.locator('#prepRightsDownload').click()
     check=right_download.value.path().read_text(encoding='utf8')
     assert "故宫未成年人参观" in check and "故宫长者票" not in check and len(check.splitlines())>=6,check
     assert p.evaluate("JSON.stringify(localStorage)")==original_storage
     p.locator('#qaRightsFixture [value=family]').uncheck()
     assert p.locator('#prepRightsDownload').is_disabled() and p.locator('#prepRightsResult').inner_text()==""
     p.evaluate("document.getElementById('qaRightsFixture').remove()")
     # Test production preparation-calendar HTTP export and actual browser download
     # with an isolated synthetic accepted source, not a real reservation/account.
     from datetime import date,timedelta
     from test_calendar_export import booking_fixture
     cal=booking_fixture();target=(date.today()+timedelta(days=40)).isoformat()
     cal["constraints"]["start_date"]=target;cal["itinerary"]["days"][0]["date"]=target
     calref={"id":"calendar-booking-fixture","fingerprint":"f"*64}
     with patch("travel_agent.wind_execution.source",return_value=cal),patch("travel_agent.journal.release_problems",return_value=[]):
      presentation=w.present(cal,reference=None);presentation["source_ref"]=calref
      # Render only this disposable fixture, bypassing unrelated actual routing.
      p.evaluate("r=>{plan=r;renderPrep()}",presentation)
      p.locator("#prepReminderDownload").wait_for()
      before=p.evaluate("JSON.stringify(localStorage)")
      with p.expect_download(timeout=15000) as cal_file:p.locator("#prepReminderDownload").click()
      ics=cal_file.value.path().read_bytes()
      assert ics.startswith(b"BEGIN:VCALENDAR") and ics.count(b"BEGIN:VEVENT")==2,ics[:80]
      assert ics.count(b"BEGIN:VALARM")==1 and b"DTSTART;VALUE=DATE" in ics and b"T120000Z" in ics
      assert p.evaluate("JSON.stringify(localStorage)")==before
     stale=p.request.get(url+"/api/preparation_calendar?reference=unknown&fingerprint="+"f"*64)
     assert stale.status==409,stale.status


     data=p.request.post(url+'/api/poll',data=json.dumps({'job':'smoke'}),headers=h).json();initial=data['plans'][0];old=initial['edition_id'];ref=initial['source_ref']
     p.evaluate('r=>{choices=r.plans;enter(choices[0],0)}',data);p.wait_for_function('plan.visit_progress!==null')
     p.locator('[data-a=fit]').click();p.get_by_text('你的要求，如何落实',exact=True).wait_for()
     assert "预算参考余量" in p.locator('#sheet').inner_text()
     assert "独立午间休息" in p.locator('#sheet').inner_text()
     assert "未列不等于满足" in p.locator('#sheet').inner_text()
     p.locator('#sheet [data-a=close]').click()

     # Real browser executes the same grouping helper used by the hotel panel.
     groups=p.evaluate("""()=>{const h={name:'合成门店',type:'hotel',address:'测试门牌',lng:1,lat:2,hotel_quality:{state:'verified',url:'https://example.test/fixture'}};return hotelGroups({days:[{date:'2027-01-01',items:[h]},{date:'2027-01-02',items:[h]},{date:'2027-01-03',items:[{...h,lng:2}]}]}).map(g=>g.rows.length)}""")
     assert groups==[2,1],groups
     p.locator('[data-a=save]').click();p.wait_for_function("document.body.innerText.includes('已保存浏览器副本及本机正式原件')")
     p.locator('[data-a="stop:3"]').click();p.locator('#sheet [data-a=close]').click()
     p.locator('[data-a=adjust]:visible').first.click();p.locator('#verifiedDelay [name=ready]').fill('14:00');p.locator('#verifiedDelay [name=from_previous]').check();p.locator('#verifiedDelay [name=prefix]').check();p.locator('#verifiedDelay [name=early]').check();assert p.locator('#verifiedDelay [name=shorten]').is_disabled()
     p.locator('#verifiedDelay button').click();p.locator('#adoptVerified').wait_for();assert '14:15–15:15' in p.locator('#verifiedPreview').inner_text()
     p.locator('#adoptVerified').click();p.wait_for_function('plan.edition_id!=='+json.dumps(old));edited=p.evaluate('plan.edition_id')
     p.locator('[data-a=save]').click();p.wait_for_function("document.body.innerText.includes('已保存浏览器副本及本机正式原件')")
     p.locator('[data-a=export]').click();p.locator('#includePrivatePrep').wait_for();assert not p.locator('#includePrivatePrep').is_checked()
     with p.expect_download(timeout=30000) as download:p.locator('#sheet [data-a=download]').click()
     pdf=download.value.path().read_bytes();assert pdf.startswith(b'%PDF-')
     for endpoint,code,part in [('missing',404,'不在本机'),('bad-photos',409,'图片清晰度')]:
      failed=p.request.get(url+'/api/pdf?job='+endpoint);assert failed.status==code,(failed.status,failed.text());assert part in failed.json()['error'],failed.text()
     p.locator('#sheet [data-a=close]').click()
     p.locator('[data-a=undo]').click();p.wait_for_function('plan.edition_id==='+json.dumps(old));assert p.evaluate('plan.source_ref.fingerprint')==ref['fingerprint']
     assert not errors,errors;desktop.close()
     mobile=context({'width':390,'height':844});p=mobile.new_page();p.on('pageerror',lambda e:errors.append(str(e)));p.goto(url+'/');p.wait_for_function('live===true')
     p.locator('[data-a=mine]:visible').first.click();p.locator('#localShelf .shelf-card').first.wait_for()
     print('Fresh mobile browser: two separately saved formal fixture editions',flush=True)
     assert p.locator('#localShelf .shelf-card').count()==2
     card=p.locator('#localShelf .shelf-card').filter(has_text=edited);card.locator('[data-a^=localOpen]').click();p.wait_for_function('plan && plan.edition_id==='+json.dumps(edited))
     p.locator('[data-a=fit]').click();p.get_by_text('你的要求，如何落实',exact=True).wait_for()
     assert p.locator('#sheet').evaluate("e=>e.scrollWidth<=e.clientWidth+2")
     p.locator('#sheet [data-a=close]').click()
     p.get_by_role('button',name='查看行前总览 →',exact=True).click();p.locator('#prepRights').wait_for()
     assert p.locator('#prepReminderDownload').count()==0
     p.locator('#prepRights summary').click();assert p.locator('#prepRightsDownload').is_disabled()
     p.locator('#prepRights [value=senior]').check()
     assert "尚无足够匹配的官方权益依据" in p.locator('#prepRightsResult').inner_text()
     assert p.locator('#prepRights').evaluate("e=>e.scrollWidth<=e.clientWidth+2")
     p.locator('[data-a=trip]:visible').last.click();p.locator('[data-a="stop:3"]').wait_for()
     p.locator('[data-a="stop:3"]').click();p.locator('#sheet [data-a=close]').click();p.locator('[data-a=adjust]:visible').first.click();assert p.locator('#verifiedDelay').is_visible()
     assert not errors,errors;mobile.close()
     invalid=context({'width':390,'height':844});p=invalid.new_page();p.on('pageerror',lambda e:errors.append(str(e)));p.goto(url+'/');p.wait_for_function('live===true')
     data=p.request.post(url+'/api/poll',data=json.dumps({'job':'bad-photos'}),headers=h).json();p.evaluate('r=>{choices=r.plans;enter(choices[0],0)}',data);p.wait_for_function('plan.visit_progress!==null')
     p.locator('[data-a=export]').click();p.locator('#sheet [data-a=download]').click();p.get_by_text('未通过成稿校验：',exact=False).first.wait_for()
     assert not errors,errors;invalid.close()
     # Targeted isolated loading UI contract: no Agent job is started; only these
     # two local API calls are fulfilled with explicit synthetic progress.
     progress=context({'width':390,'height':844});p=progress.new_page();p.on('pageerror',lambda e:errors.append(str(e)))
     p.goto(url+'/');p.wait_for_function('live===true')
     p.route(url+'/api/plan',lambda route:route.fulfill(json={'job':'synthetic-progress'}))
     p.route(url+'/api/poll',lambda route:route.fulfill(json={'progress':'合成测试进度','count':1}))
     p.evaluate("Object.assign(form,{multi:true,variant_count:4,days:2,city:'梅州'});void generate()")
     p.get_by_text('已处理 1 / 4 套',exact=False).first.wait_for()
     assert not errors,errors;progress.close()
     # Reload uses the real authenticated-to-loopback owner/attachment handlers.
     # Only the model job itself is synthetic; no real network/model call starts.
     from test_wind_reconnect import FakeJob
     resumed=context({'width':390,'height':844});p=resumed.new_page();p.on('pageerror',lambda e:errors.append(str(e)))
     p.goto(url+'/');p.wait_for_function('live===true')
     with patch.object(w.config,'llm_candidates',return_value=[True]),patch.object(w.base,'_PlanJob',side_effect=FakeJob) as launch:
      def start_browser_job():
       p.evaluate("Object.assign(form,{idea:'梅州当地两天',city:'梅州',origin:'梅州',local_only:true,transport_mode:'auto',start_date:tomorrow(),days:2,people:2,rooms:1,budget:3000,multi:false});void generate()")
       p.get_by_text('合成规划进度',exact=False).first.wait_for()
       return p.evaluate('paused.job')
      key=start_browser_job();owner=p.evaluate('paused.client');old_attachment=p.evaluate('attachment')
      p.reload();p.get_by_text('合成规划进度',exact=False).first.wait_for()
      assert p.evaluate('paused.job')==key and p.evaluate('paused.client')==owner
      assert p.evaluate('attachment')!=old_attachment and launch.call_count==1
      stale=p.request.post(url+'/api/detach',data=json.dumps({'client':owner,'job':key,'attachment':old_attachment}),headers=h).json()
      assert stale['detached'] is False
      # A separately opened tab offers explicit resume; it must not steal
      # the still-active tab until the traveler actually chooses that action.
      previous=p;fresh=resumed.new_page();fresh.on('pageerror',lambda e:errors.append(str(e)));fresh.goto(url+'/');fresh.wait_for_function('live===true')
      assert not fresh.evaluate('autoReconnect') and not fresh.evaluate('loading')
      attached=previous.evaluate('attachment')
      assert w.attachments[key]==attached and launch.call_count==1
      fresh.locator('[data-a=mine]:visible').first.click();fresh.locator('[data-a=resume]').click()
      fresh.get_by_text('合成规划进度',exact=False).first.wait_for()
      assert fresh.locator('#reconnectBadge').is_visible()
      assert fresh.evaluate('paused.job')==key and launch.call_count==1
      previous.get_by_text('原任务在另一页面继续',exact=False).first.wait_for()
      assert fresh.evaluate("read('paused',null).attachment===attachment")
      stale_cancel=previous.request.post(url+'/api/cancel',data=json.dumps({'client':owner,'job':key,'attachment':attached}),headers=h).json()
      assert stale_cancel['code']=='JOB_SUPERSEDED'
      previous.close();p=fresh
      assert p.evaluate("read('paused',null).attachment===attachment")
      job=w.jobs[key][0];job.results=[deepcopy(r)];job.finished.set()
      p.wait_for_function('plan && plan.edition_id==='+json.dumps(old));assert launch.call_count==1
      # An explicit cancel clears recoverability; a reload does not launch again.
      second=start_browser_job();job2=w.jobs[second][0]
      p.locator('[data-a=cancel]').click();p.wait_for_function("paused && paused.status==='已暂停'")
      p.wait_for_function("!loading")
      assert job2.cancelled.wait(3);p.reload();p.wait_for_function('live===true')
      assert launch.call_count==2 and p.evaluate("paused.status==='已暂停'")
      # Test a lease expiring after a sent detach, without a 30s sleep.
      third=start_browser_job();owner3=p.evaluate('paused.client');job3=w.jobs[third][0];p.close()
      with w.lock:
       w.detached_clients[owner3]=time.monotonic()-1
       w.last_seen[third]=time.monotonic()-w.ORPHAN_SECONDS-1
      w._sweep_jobs();assert job3.cancelled.is_set()
      p=resumed.new_page();p.on('pageerror',lambda e:errors.append(str(e)));p.goto(url+'/');p.wait_for_function('live===true')
      if not p.evaluate('autoReconnect'):
       p.locator('[data-a=mine]:visible').first.click();p.locator('[data-a=resume]').click()
      p.get_by_text('刚才的规划已暂停、失效或不在本机服务中。',exact=False).first.wait_for()
      assert launch.call_count==3 and p.evaluate("paused.status==='已暂停'")
     assert not errors,errors;resumed.close()
     # Real form guard and source guide; no model job for explicit food allergy.
     dietary=context({'width':390,'height':844});p=dietary.new_page();p.on('pageerror',lambda e:errors.append(str(e)));p.goto(url+'/');p.wait_for_function('live===true')
     with patch.object(w.base,'_PlanJob') as no_job:
      p.evaluate("Object.assign(form,{idea:'梅州两天，海鲜过敏',dietary:'海鲜过敏',city:'梅州',origin:'梅州',local_only:true,transport_mode:'auto',start_date:tomorrow(),days:2,people:2,rooms:1,budget:3000,multi:false});confirmPlan()")
      p.locator('[data-a=foodSafetyGuide]').click();p.get_by_text('饮食安全 · 逐店核对',exact=True).wait_for()
      p.get_by_text('官方资料',exact=True).click()
      assert p.locator('a[href*="scjgj.xinjiang.gov.cn"]').count()==1
      assert p.get_by_text('不能确认时不要将该处当成已落实的餐食',exact=False).count() or p.get_by_text('不能确认时不要将该处当作已落实的餐食',exact=False).count()
      p.locator('[data-a=backConfirm]').click();p.locator('#confirm button.cta.wide').click()
      p.get_by_text('暂不发布正式餐厅行程',exact=False).first.wait_for()
      no_job.assert_not_called()
     assert not errors,errors;dietary.close()
     # Explicit already-booked hotel form: default hides private fields; empty
     # address blocks before any model task (synthetic field values only).
     stay_ctx=context({'width':390,'height':844});p=stay_ctx.new_page();p.on('pageerror',lambda e:errors.append(str(e)));p.goto(url+'/');p.wait_for_function('live===true')
     with patch.object(w.base,'_PlanJob') as no_job:
      p.evaluate("Object.assign(form,{idea:'梅州两天',city:'梅州',origin:'梅州',local_only:true,transport_mode:'auto',start_date:tomorrow(),days:2,people:2,rooms:1,budget:3000,multi:false});confirmPlan()")
      assert p.locator('#confirmedHotelFields').is_hidden()
      p.locator('[name=confirmed_hotel]').check()
      assert p.locator('#confirmedHotelFields').is_visible()
      p.locator('[name=confirmed_hotel_name]').fill('测试酒店（东山店）')
      p.locator('[name=confirmed_hotel_address]').fill('梅州')
      p.locator('[name=confirmed_hotel_nightly]').fill('480.5')
      p.locator('#confirm button.cta.wide').click()
      p.get_by_text('准确门店名称与详细地址',exact=False).first.wait_for()
      no_job.assert_not_called()
     assert not errors,errors;stay_ctx.close()
     # Real accessibility selection and local export, no personal preference
     # write, actual model, external network or false release of a route.
     for viewport in ({"width":1440,"height":1000},{"width":390,"height":844}):
      access=context(viewport);p=access.new_page();p.on("pageerror",lambda e:errors.append(str(e)));p.goto(url+"/");p.wait_for_function("live===true")
      with patch.object(w.base,"_PlanJob") as no_job:
       p.evaluate("Object.assign(form,{idea:'北京一日，故宫，须全程无障碍',city:'北京',origin:'北京',local_only:true,transport_mode:'auto',strict_accessibility:true,start_date:tomorrow(),days:1,people:2,rooms:1,budget:1000,multi:false});confirmPlan()")
       p.locator("[data-a=accessGuide]").click();p.get_by_text("无障碍出行 · 官方核对",exact=True).wait_for()
       assert p.locator("#accessFocus input:checked").count()==0
       p.locator("#accessFocus [value=toilet]").check();p.locator("#accessFocus [value=communication]").check()
       assert p.locator("[data-a=accessDownload]").is_disabled()
       p.locator("[data-a=accessFocus]").click()
       p.get_by_text("我的本次核对重点 · 待本人确认",exact=True).wait_for()
       assert p.locator("#accessFocus input:checked").count()==2
       assert p.evaluate("!Object.hasOwn(form,'accessibility_needs') && !JSON.stringify(localStorage).includes('communication')")
       assert p.locator("#sheet").evaluate("e=>e.scrollWidth<=e.clientWidth+2")
       with p.expect_download(timeout=15000) as download:p.locator("[data-a=accessDownload]").click()
       text=download.value.path().read_text(encoding="utf8")
       assert "无障碍卫生间" in text and "听觉 / 视觉信息辅助" in text and "非该项证明" in text and "不是可执行行程" in text
       p.locator("[data-a=backConfirm]").click();p.locator("[data-a=accessGuide]").click()
       p.get_by_text("无障碍出行 · 官方核对",exact=True).wait_for()
       assert p.locator("#accessFocus input:checked").count()==0
       p.locator("[data-a=backConfirm]").click();p.locator("#confirm button.cta.wide").click()
       p.get_by_text("无障碍证据核对表",exact=False).first.wait_for()
       no_job.assert_not_called()
      access.close()
     assert not errors,errors;b.close()
     forbidden.assert_not_called();assert not outbound,outbound
     print('Offline browser smoke PASS: desktop/mobile, strict advance/undo, original and revision saved independently, valid PDF download, duplicate-photo refusal UTF-8 409, requested four-variant progress, real same-task reload/multitab/cancel/expiry, official reference booking window render (no stock or order), private rights selection/export and independent reference-calendar download, verified-fit evidence on desktop/mobile, explicit date/scope preflight with no job, correct five-digit overall budget parser, explicit allergy and accessibility focus/export preflight, zero external requests; synthetic editions',old,edited)
   finally:server.shutdown();server.server_close();thread.join(timeout=5)
if __name__=='__main__':run()
