"""Reproducible pre-model acceptance of distinct traveler needs, not fake itineraries."""
from datetime import date,timedelta
import math
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from travel_agent import agent, config, profile, tools
from app import parse_plan_text
from test_first_use_wind import companion
import test_planner

CASES={
 'student':('从广州出发坐高铁去梅州玩2天，1人，总预算800元，预算紧，省钱优先，想去中国客家博物馆',dict(city='梅州市',people=1,days=2,budget=800,transport_mode='high_speed',rooms=1,budget_style='省钱优先')),
 'work':('深圳飞北京往返2天，2人，人均2500元，时间优先，每天活动最多5小时',dict(city='北京市',people=2,days=2,budget=5000,transport_mode='flight',rooms=1,transport_priority='时间优先',max_daily_hours=5)),
 'older':('去乌鲁木齐玩2天，2人，总预算3200元，仅规划当地，带老人，轻松慢游，每天步行最多3公里，午休45分钟，每天活动最多7小时，酒店干净禁烟',dict(city='乌鲁木齐市',people=2,days=2,budget=3200,rooms=1,local_only=True,pace='轻松慢游',max_walk_km=3,min_rest_minutes=45,max_daily_hours=7)),
 'strict':('仅规划当地，去北京2天，2人，预算2500元，全程无障碍，需要轮椅通行',dict(city='北京市',people=2,days=2,budget=2500,rooms=1,local_only=True,strict_accessibility=True)),
 'comfort':('深圳飞乌鲁木齐往返8天，2人，人均8000元，当地租SUV自驾北疆环线，品质酒店，酒店新一点干净',dict(city='乌鲁木齐市',people=2,days=8,budget=16000,rooms=1,transport_mode='flight',hotel_style='品质酒店',local_self_drive=True)),
 'party':('从广州出发坐高铁去北京玩3天，5人，人均3000元，朋友结伴，舒适优先，住宿希望双床房',dict(city='北京市',people=5,days=3,budget=15000,rooms=3,transport_mode='high_speed',budget_style='舒适优先')),
}


def assert_payload(test,p,expected):
    for key,value in expected.items():
        if key=='local_only':
            test.assertEqual(p['city'],p['origin']);continue
        test.assertEqual(p.get(key),value,(key,p.get(key),value))


class ParseWithoutNeedlessMapLookup(TestCase):
    def test_explicit_base_city_does_not_wait_for_other_landmarks(self):
        with patch.object(config,'map_ready',return_value=True),patch.object(tools,'geocode',side_effect=AssertionError('explicit city needs no remote place lookup')) as geocode:
            self.assertEqual(parse_plan_text(CASES['student'][0])['city'],'梅州市')
            self.assertEqual(parse_plan_text('去杭州玩3天，想去上海外滩')['city'],'杭州市')
            geocode.assert_not_called()
        with patch.object(config,'map_ready',return_value=True),patch.object(tools,'geocode',return_value={'success':True,'city':'梅州市'}) as geocode:
            self.assertEqual(parse_plan_text('想去客家文化博物馆附近')['city'],'梅州市')
            geocode.assert_called_once()


class CrossEntryWind(TestCase):
    def setUp(self):
        data=TemporaryDirectory();self.addCleanup(data.cleanup)
        env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':data.name});env.start();self.addCleanup(env.stop)
    def make_form(self,text):
        w=companion();found=w.handle('parse',{'idea':text});people=found['people'];budget=round(found.get('per_person',0)*people) if found.get('per_person') else found['budget'];return {
            **found,'idea':text,'origin':found.get('origin',''),'start_date':str(date.today()+timedelta(days=5)),
            'rooms':math.ceil(people/2),'budget':budget,'budget_custom':True,'transport_mode':found.get('transport_mode','auto')}

    def test_matrix_validates_exact_definitions_without_any_agent_call(self):
        w=companion()
        with patch.object(w.base,'_PlanJob') as job:
            for label,(text,expected) in CASES.items():
                with self.subTest(case=label):
                    form=self.make_form(text);assert_payload(self,form,{k:v for k,v in expected.items() if k in ('days','people','budget','rooms')})
                    if label=='strict':
                        error=w.handle('validate',form)['error'];self.assertIn('无障碍',error)
                        report=w.handle('accessibility',form)['report'];self.assertTrue(any(row['sources'] for row in report['rows']));self.assertTrue(all('ask' in row for row in report['rows']))
                        continue
                    self.assertEqual(w.handle('validate',form),{'ready':True})
                    p=w.payload(form);c=agent.build_constraints({**p,'request':text})
                    if expected.get('local_only'):self.assertTrue(p['local_only'])
                    assert_payload(self,c,expected)
                    if label=='comfort':self.assertIn('卫生干净',c['hotel_requirements']);self.assertIn('较新',c['hotel_requirements'])
                    if label=='older':self.assertIn('禁烟',c['hotel_requirements'])
                    if label=='party':self.assertIn('双床房',c['hotel_requirements'])
            job.assert_not_called()

    def test_explicit_zero_not_silently_dropped_and_invalid_value_blocks(self):
        w=companion();form=self.make_form(CASES['older'][0]);form.update(max_walk_km=0,min_rest_minutes=0,max_daily_hours=6)
        self.assertIn('核对并应用',w.handle('validate',form)['error'])
        form['needs_reviewed']=True
        p=w.payload(form);c=agent.build_constraints({**p,'request':form['idea']})
        self.assertEqual((c['max_walk_km'],c['min_rest_minutes'],c['max_daily_hours']),(0,0,6))
        for val in (-1,99,'bad'):
            self.assertIn('活动限制',w.handle('validate',{**form,'max_daily_hours':val})['error'])
        self.assertEqual(profile.infer_needs('我是大学生或上班族，想旅游'),{})
        self.assertEqual(profile.infer_needs('带爸妈旅游，不指定步行和午休'),{})


class CrossEntryStudio(TestCase):
    setUp=test_planner.Interface.setUp
    click=test_planner.Interface.click
    def check_case(self,label):
        text,expected=CASES[label];a=self.a
        a.text_area(key='f_idea').set_value(text).run()
        with patch.object(config,'require_keys',return_value=[]),patch.object(agent.TravelAgent,'run_two_stage',side_effect=agent.AgentError('矩阵只验收正式入口条件，不生成虚拟计划')) as run:
            self.click('trip_go')
            if label=='strict':
                run.assert_not_called();self.assertIn('无障碍',a.session_state['_form_hint']);return
            self.assertTrue(run.called,label);p=run.call_args.args[1];c=agent.build_constraints({**p,'request':text})
            if expected.get('local_only'):self.assertTrue(p['local_only'])
            assert_payload(self,c,expected)
            if label=='comfort':self.assertIn('卫生干净',c['hotel_requirements']);self.assertIn('较新',c['hotel_requirements'])
            if label=='party':self.assertIn('双床房',c['hotel_requirements'])
            if label=='older':self.assertIn('禁烟',c['hotel_requirements'])
    def test_student(self):self.check_case('student')
    def test_work(self):self.check_case('work')
    def test_older(self):self.check_case('older')
    def test_strict(self):self.check_case('strict')
    def test_comfort(self):self.check_case('comfort')
    def test_party(self):self.check_case('party')

    def test_per_person_budget_rescales_until_explicit_total_override(self):
        a=self.a;text,_=CASES['party'];a.text_area(key='f_idea').set_value(text).run()
        self.assertEqual(a.session_state['f_budget'],15000);self.assertEqual(a.session_state['f_rooms'],3)
        a.number_input(key='f_people').set_value(7).run()
        self.assertEqual(a.session_state['f_budget'],21000);self.assertEqual(a.session_state['f_rooms'],4)
        a.number_input(key='f_budget').set_value(20000).run();a.number_input(key='f_people').set_value(8).run()
        self.assertEqual(a.session_state['f_budget'],20000);self.assertEqual(a.session_state['f_rooms'],4)
