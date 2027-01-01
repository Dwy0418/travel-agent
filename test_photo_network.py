from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os,threading,time
from PIL import Image
from travel_agent import pdf_export as p

class PhotoNetwork(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        for key in ('_PHOTO_CACHE','_PHOTO_NEGATIVE','_PHOTO_PENDING'):
            q=patch.object(p,key,{});q.start();self.addCleanup(q.stop)
        data=BytesIO();Image.new('RGB',(1200,900),(135,165,181)).save(data,format='JPEG');self.jpeg=data.getvalue();self.count={};self.lock=threading.Lock();self.disconnected=threading.Event();owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                with owner.lock:owner.count[self.path]=owner.count.get(self.path,0)+1;count=owner.count[self.path]
                if self.path=='/flaky' and count==1:
                    self.send_response(503);self.send_header('Content-Length','0');self.end_headers();return
                if self.path=='/drip':
                    self.send_response(200);self.send_header('Content-Length',str(4096*60));self.end_headers()
                    try:
                        for i in range(60):self.wfile.write(b'x'*4096);self.wfile.flush();time.sleep(.07)
                    except (BrokenPipeError,ConnectionResetError,OSError):owner.disconnected.set()
                    return
                time.sleep(.12);self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(owner.jpeg)));self.end_headers();self.wfile.write(owner.jpeg)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.t=threading.Thread(target=self.server.serve_forever,daemon=True);self.t.start();self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown);self.base=f'http://127.0.0.1:{self.server.server_port}'

    def test_exact_url_singleflight_and_cached_priority(self):
        u=self.base+'/good'
        with ThreadPoolExecutor(max_workers=8) as pool:photos=list(pool.map(p._fetch_photo,[u]*8))
        self.assertTrue(all(x and x==photos[0] for x in photos));self.assertEqual(self.count['/good'],1)
        self.assertEqual(p.prefer_cached_photos([self.base+'/slow',u,u]),[u,self.base+'/slow'])
        self.assertEqual(p._fetch_photo(u),photos[0]);self.assertEqual(self.count['/good'],1)
        p._PHOTO_CACHE.clear();self.assertEqual(p._fetch_photo(u),photos[0]);self.assertEqual(self.count['/good'],1)

    def test_inflight_waiters_get_valid_exact_bytes_even_if_memory_evicted(self):
        u=self.base+'/evict'
        with patch.object(p,'_remember_photo',side_effect=lambda *_:None),ThreadPoolExecutor(max_workers=8) as pool:
            photos=list(pool.map(p._fetch_photo,[u]*8))
        self.assertTrue(all(x and x==photos[0] for x in photos));self.assertEqual(self.count['/evict'],1)

    def test_failure_cools_briefly_and_can_recover(self):
        u=self.base+'/flaky'
        with patch.object(p,'PHOTO_NEGATIVE_TTL',.2):
            with ThreadPoolExecutor(max_workers=6) as pool:self.assertEqual(list(pool.map(p._fetch_photo,[u]*6)),[None]*6)
            self.assertEqual(self.count['/flaky'],1);self.assertIsNone(p._fetch_photo(u));self.assertEqual(self.count['/flaky'],1)
            self.assertEqual(p.prefer_cached_photos([u,self.base+'/fresh']),[self.base+'/fresh',u]);time.sleep(.22)
            self.assertTrue(p._fetch_photo(u));self.assertEqual(self.count['/flaky'],2)

    def test_slow_drip_total_budget_and_response_closed(self):
        start=time.monotonic()
        with patch.object(p,'PHOTO_STREAM_LIMIT',.24):self.assertIsNone(p._fetch_photo(self.base+'/drip'))
        elapsed=time.monotonic()-start;self.assertLess(elapsed,1.5);self.assertTrue(self.disconnected.wait(1.5));self.assertEqual(self.count['/drip'],1)
        # Failure did not cache partial bytes or create a usable thumbnail.
        self.assertIsNone(p._read_cached_photo(self.base+'/drip'))

    def test_inventory_checks_exact_cached_image_before_slow_candidate(self):
        from travel_agent import agent,publication_inventory as inv,place_sources
        a=agent.TravelAgent(publication=True);a.state={};cached=self.base+'/cached'
        candidate=dict(name='合成景点',type='景点',lng=116.2,lat=24.4,query_city='梅州市',photos=[self.base+'/slow',cached]);p._remember_photo(cached,self.jpeg)
        with patch.object(a,'_attraction_pool',return_value=[candidate]),patch.object(a,'_poi_candidates',return_value=[('景点',candidate)]),patch.object(place_sources,'image',return_value=None),patch.object(p.http_clients,'get',side_effect=AssertionError('network not expected')) as net:
            photos,meals=inv.venue_inventory(a,{'city':'梅州市','self_arranged_meals':True,'people':2,'rooms':1},{})
        self.assertEqual(photos,{inv.key(candidate):cached});self.assertEqual(net.call_count,0);self.assertFalse(meals)

    def test_http_error_or_size_refusal_closes_response(self):
        from unittest.mock import Mock
        for code,chunks in [(503,[]),(200,[b'x'*101])]:
            resp=Mock(status_code=code,raw=None);resp.iter_content.return_value=iter(chunks)
            with patch.object(p.http_clients,'get',return_value=resp),patch.object(p,'PHOTO_MAX_BYTES',100):
                self.assertIsNone(p._fetch_photo(self.base+f'/fake{code}'))
            resp.close.assert_called_once()
