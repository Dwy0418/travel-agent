from copy import deepcopy
from unittest import TestCase
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
from travel_agent import comparison,journal
from test_execution import released,cross_city

class ActualComparison(TestCase):
    def test_recorded_driving_excludes_buffer_mixed_shuttle_not_inferred(self):
        route={'provider':'amap','mode':'driving','minutes':145,'distance_m':180000,'summary':'含途中安全停车休息预留15分钟'}
        self.assertEqual(comparison._route_metric({'route':route})['drive_minutes'],130)
        mixed={**route,'scenic_shuttle':True,'driving_distance_m':120000}
        m=comparison._route_metric({'route':mixed});self.assertEqual(m['drive_m'],120000);self.assertIsNone(m['drive_minutes']);self.assertTrue(m['mixed'])
        self.assertEqual(comparison._route_metric({'route':{**mixed,'driving_minutes':95}})['drive_minutes'],95)
        self.assertEqual(comparison._route_metric({'route':{**route,'mode':'transit'}})['drive_minutes'],0)
        self.assertIsNone(comparison._route_metric({'route':{**route,'estimated':True}}))
        g={'gateway_action':'drive_to_airport','gateway_route':{'provider':'amap','minutes':10,'buffer_minutes':15,'distance_m':5000}}
        self.assertEqual(comparison._route_metric(g)['drive_minutes'],10);self.assertEqual(comparison._route_metric(g)['total_minutes'],25)

    def test_formal_metrics_and_distinct_hard_context(self):
        r=released();r["constraints"].update(people=2,rooms=1);copy=deepcopy(r);p=comparison.profile(r)
        self.assertEqual(r,copy);self.assertTrue(p['formal']);self.assertEqual(p['total'],journal.overview(r)['total']);self.assertEqual(p['per_person'],round(p['total']/r['constraints']['people'],2));self.assertEqual(p['days'],2)
        q=comparison.profile(deepcopy(r));self.assertTrue(comparison.cohort([p,q])['comparable'])
        q['base']['budget']=1;self.assertIn('预算上限',comparison.cohort([p,q])['differences'])
        q=deepcopy(p);q['goals']=[{'name':'其他路线','matched':True}];self.assertTrue(comparison.cohort([p,q])['route_goals_differ'])
        broken=deepcopy(r);broken['release_checked']=False;bad=comparison.profile(broken);self.assertIsNone(bad['total']);self.assertFalse(comparison.cohort([p,bad])['comparable'])

    def test_actual_cross_city_recorded_road_only(self):
        r=cross_city();q=comparison.profile(r);self.assertTrue(q['formal']);self.assertEqual(q['max_drive_day'],2);self.assertGreaterEqual(q['drive_minutes'],120)
        self.assertEqual(q['hotel_switches'],0);self.assertEqual(q['longest_stay'],1);self.assertEqual(q['rest_minutes'],45)
        # Flight/rail timetable must not be tallied as a driving leg.
        self.assertLess(q['drive_minutes'],300)

    def test_pick_preserves_session_originals(self):
        from streamlit.testing.v1 import AppTest
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        first,second=released(),released();first['variant']={'label':'第一套'};second['variant']={'label':'第二套'}
        a=AppTest.from_string("import app,streamlit as st\nif st.session_state.get('_plan_choices'):app._render_plan_choices(st.session_state['_plan_choices'])\nelse:st.caption(st.session_state['result']['variant']['label'])",default_timeout=20)
        a.session_state['_plan_choices']=[first,second];a.run();self.assertFalse(a.exception);a.button(key='pick_variant_0').click().run();self.assertFalse(a.exception);self.assertEqual(a.session_state['result']['variant']['label'],'第一套');self.assertEqual(len(a.session_state['_comparison_archive']),2)
        selected=a.session_state['result'];selected['itinerary']['days'][0]['items'][0]['name']='修改副本';self.assertNotEqual(a.session_state['_comparison_archive'][0]['itinerary']['days'][0]['items'][0]['name'],'修改副本')
