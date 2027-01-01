from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import road_atlas,pdf_export
from test_airport_gateway import fixture,measure,evidence,g

def source():
    itinerary,c=fixture();itinerary=g.install(itinerary,c,measure,evidence());c.update(local_self_drive=True,coordinate_system='GCJ-02')
    for d in itinerary['days']:
        for x in d['items']:
            if x.get('type')=='hotel':x.update(query_city='乌鲁木齐市',coordinate_system='GCJ-02',address='示例酒店公开地址')
    r={'constraints':c,'itinerary':itinerary,'release_checked':True}
    # Explicit synthetic profile: tests only layout/provenance and never a model.
    a={'formal':True,'daily':[{'day':n,'title':f'第{n}天','drive_km':5.5 if n!=2 else None,'drive_minutes':10 if n!=2 else None,'drive_partial':n==2} for n in range(1,4)],'drive_km':None,'known_drive_km':11,'drive_minutes':None,'known_drive_minutes':20,'mixed_segments':1}
    return r,a

class ActualRoadAtlas(TestCase):
    def test_exact_terminal_and_repeated_stay_distinct_near_symbols(self):
        r,profile=source();before=deepcopy(r);a=road_atlas.build(r,profile=profile)
        self.assertEqual(r,before);self.assertEqual(len(a['nodes']),2);self.assertEqual(a['nodes'][0]['days'],[1,2])
        self.assertEqual(a['days'][2]['anchor']['kind'],'terminal')
        self.assertIn('北航站楼',a['days'][2]['anchor']['name'])
        self.assertIn('coordinate=gaode',a['days'][2]['anchor']['map_url'])
        self.assertIn('不代表实际租车交接柜台',a['days'][2]['anchor']['note'])
        self.assertEqual(a['edges'],[(1,2)])
        self.assertEqual(len(a['missing_days']),0)
        self.assertIsNone(a['drive_minutes']);self.assertIn('混合接驳未拆',a['days'][1]['drive_label'])
        self.assertTrue(all(n['label'] for n in a['nodes']))

    def test_missing_anchor_never_connects_over_gap_and_no_fake_draft(self):
        r,profile=source()
        for x in r['itinerary']['days'][1]['items']:
            if x.get('type')=='hotel':x.pop('coordinate_system',None);x.pop('query_city',None)
        a=road_atlas.build(r,profile=profile);self.assertEqual(a['missing_days'],[2]);self.assertEqual(a['edges'],[])
        self.assertIsNone(a['days'][1]['anchor'])
        r['release_checked']=False;self.assertIsNone(road_atlas.build(r,profile=profile))

    def test_close_and_repeated_coordinate_labels_do_not_overlap(self):
        nodes=[{'id':1,'region':'附近酒店','lng':87.48,'lat':43.92,'days':[1,7]},
               {'id':2,'region':'北航站楼','lng':87.48001,'lat':43.92001,'days':[8]},
               {'id':3,'region':'较远锚点','lng':86,'lat':44.5,'days':[2]}]
        road_atlas._layout(nodes);self.assertNotEqual((nodes[0]['draw_x'],nodes[0]['draw_y']),(nodes[1]['draw_x'],nodes[1]['draw_y']))
        self.assertNotEqual((nodes[0]['x'],nodes[0]['y']),(nodes[0]['draw_x'],nodes[0]['draw_y']))
        self.assertEqual(nodes[0]['days'],[1,7])
        for i,a in enumerate(nodes):
            for b in nodes[i+1:]:
                if a['label'] and b['label']:
                    def box(n):return tuple(n['label'][k] for k in ('x','y','w','h'))
                    self.assertFalse(road_atlas._overlap(box(a),box(b)))

    def test_pdf_and_live_share_same_marker_data(self):
        r,profile=source();a=road_atlas.build(r,profile=profile)
        pdf=pdf_export._ItineraryPDF('地图示例')
        with patch.object(road_atlas,'build',return_value=a):
            pdf_export._route_atlas(pdf,{'days':r['itinerary']['days']},r)
        self.assertEqual(pdf.page_no(),1);data=bytes(pdf.output())
        self.assertGreaterEqual(data.count(b'https://uri.amap.com/marker'),3)

    def test_offline_markup_and_streamlit_use_same_atlas_without_script(self):
        from streamlit.testing.v1 import AppTest
        r,profile=source();a=road_atlas.build(r,profile=profile)
        with patch.object(road_atlas,'build',return_value=a):
            text=road_atlas.html(r)
            self.assertIn('id="route-atlas"',text);self.assertIn('type="checkbox"',text)
            self.assertNotIn('<script',text);self.assertNotIn('<iframe',text)
            self.assertIn('近邻符号避让',text)
            for row in a['days']:
                self.assertIn(f'#travel-day-{row["day"]}',text);self.assertIn(row['anchor']['name'],text)
                self.assertIn(row['anchor']['map_url'].replace('&','&amp;'),text)
            t=AppTest.from_string("import app,streamlit as st\napp.render_route_atlas(st.session_state['r'])",default_timeout=20)
            t.session_state['r']=r;t.run();self.assertFalse(t.exception)
            self.assertTrue(any('j-atlas-svg' in m.value for m in t.markdown))
        r['release_checked']=False;self.assertEqual(road_atlas.html(r),'')
