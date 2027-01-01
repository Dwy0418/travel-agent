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
     data=p.request.post(url+'/api/poll',data=json.dumps({'job':'smoke'}),headers=h).json();initial=data['plans'][0];old=initial['edition_id'];ref=initial['source_ref']
     p.evaluate('r=>{choices=r.plans;enter(choices[0],0)}',data);p.wait_for_function('plan.visit_progress!==null')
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
     assert not errors,errors;progress.close();b.close()
     forbidden.assert_not_called();assert not outbound,outbound
     print('Offline browser smoke PASS: desktop/mobile, strict advance/undo, original and revision saved independently, valid PDF download, duplicate-photo refusal UTF-8 409, requested four-variant progress, zero external requests; synthetic editions',old,edited)
   finally:server.shutdown();server.server_close();thread.join(timeout=5)
if __name__=='__main__':run()
