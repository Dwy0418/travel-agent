from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from base64 import b64decode
from PIL import Image
from travel_agent import pdf_export as p,journal,place_sources,wind_execution
from test_verified_swap import base

class EditorialDesign(TestCase):
    def setUp(self):
        self.cover=("赛里木湖独立资料照 · CatOnMars / CC BY 4.0",(place_sources.ASSETS/'cover_sayram.jpg').read_bytes(),"https://commons.wikimedia.org/wiki/File:DJI_-_Lake_Sayram_-_Lake_%26_Island_Drone_View.jpg")
        self.other=(place_sources.ASSETS/'cover_kanas.jpg').read_bytes()
        self.result=base()

    def test_shared_cover_rejects_duplicate_pixels_license_and_small_image(self):
        with patch.object(place_sources,'editorial_cover',return_value=self.cover):
            self.assertEqual(p.editorial_feature(self.result,photos={(0,0):('另一站',self.other)}),self.cover)
            self.assertIsNone(p.editorial_feature(self.result,photos={(0,0):('重复站',self.cover[1])}))
        with patch.object(place_sources,'editorial_cover',return_value=(self.cover[0],self.cover[1],'https://example.test/cover')):
            self.assertIsNone(p.editorial_feature(self.result,photos={}))
        from io import BytesIO
        b=BytesIO();Image.new('RGB',(300,200)).save(b,'JPEG')
        with patch.object(place_sources,'editorial_cover',return_value=(self.cover[0],b.getvalue(),self.cover[2])):
            self.assertIsNone(p.editorial_feature(self.result,photos={}))

    def test_interactive_cover_uses_only_cache_no_remote_fetch(self):
        result=deepcopy(self.result)
        for _,_,x in p.photo_locations(result['itinerary']['days']):
            x.update(photo_checked=True,journal_photo='https://example.test/checked.jpg',photo_source='https://example.test/source')
        with patch.object(place_sources,'editorial_cover',return_value=self.cover),patch.object(p,'_PHOTO_CACHE',{}),patch.object(p,'_read_cached_photo',return_value=None),patch.object(p.http_clients,'get') as remote:
            self.assertIsNone(p.editorial_feature(result));remote.assert_not_called()
        with patch.object(place_sources,'editorial_cover',return_value=self.cover),patch.object(p,'_PHOTO_CACHE',{}),patch.object(p,'_read_cached_photo',return_value=self.other),patch.object(p.http_clients,'get') as remote:
            self.assertEqual(p.editorial_feature(result),self.cover);remote.assert_not_called()

    def test_editable_vector_and_inkscape_rendered_seal_in_html(self):
        with Image.open(p.ASSET_DIR/'editorial-seal.png') as im:self.assertEqual(im.size,(512,512));self.assertEqual(im.mode,'RGBA')
        uri=journal.editorial_mark_uri(vector=True);self.assertIn(b'<svg',b64decode(uri.split(',',1)[1]));self.assertIn('data:image/svg+xml;base64',uri)
        text=journal.cover_html(self.result);self.assertIn('journal-edition-mark',text);self.assertNotIn('journal-editorial',text)
        from base64 import b64encode
        text=journal.cover_html(self.result,editorial=(self.cover[0],self.cover[2]),embedded='data:image/jpeg;base64,'+b64encode(self.cover[1]).decode('ascii'))
        self.assertIn('journal-editorial',text);self.assertIn('原图与许可',text);self.assertIn('CatOnMars',text)
