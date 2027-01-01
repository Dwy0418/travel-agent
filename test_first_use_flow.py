import time
import unittest
from unittest.mock import patch
from app import parse_plan_text
from travel_agent import agent, config, journal, studio
import test_planner


class NaturalTransport(unittest.TestCase):
    def test_explicit_flight_local_rental_and_budget(self):
        p=parse_plan_text('深圳飞乌鲁木齐往返2人，9月5日出发8天7晚，人均8000元，当地租SUV自驾北疆环线',allow_lookup=False)
        self.assertEqual((p['origin'],p['city'],p['transport_mode'],p['days'],p['people'],p['per_person']),('深圳市','乌鲁木齐市','flight',8,2,8000))
        self.assertTrue(p['local_self_drive'])
    def test_no_false_transport_and_conflicts(self):
        def parse(text):return parse_plan_text(text,allow_lookup=False)
        self.assertEqual(parse('从广州出发坐高铁去北京玩4天')['transport_mode'],'high_speed')
        self.assertEqual(parse('不坐飞机，坐高铁去北京')['transport_mode'],'high_speed')
        self.assertNotIn('transport_mode',parse('深圳去北京看飞机博物馆'))
        for text in ('深圳去北京，去程高铁返程飞机','深圳去北京，飞机或高铁都行'):
            self.assertEqual(set(parse(text)['transport_conflict']),{'flight','high_speed'})


class FirstUse(unittest.TestCase):
    setUp=test_planner.Interface.setUp
    click=test_planner.Interface.click
    def test_confirmation_and_exact_release_failure(self):
        a=self.a
        self.assertIsNone(a.session_state['f_origin'])
        a.text_area(key='f_idea').set_value('去乌鲁木齐玩8天，2人，人均8000元，少走路').run()
        with patch.object(config,'require_keys',return_value=[]),patch.object(agent.TravelAgent,'run_two_stage') as run:
            self.click('trip_go')
            run.assert_not_called()
        self.assertIn('还差出发地',a.session_state['_form_hint'])
        a.text_area(key='f_idea').set_value('深圳飞乌鲁木齐往返2人，9月5日出发8天7晚，人均8000元，当地租SUV自驾北疆环线').run()
        self.assertEqual((a.session_state['f_origin'],a.session_state['f_city'],a.session_state['f_budget'],a.session_state['f_days']),('深圳市','乌鲁木齐市',16000,8))
        self.assertEqual(a.session_state['f_transport_mode'],'飞机')
        a.selectbox(key='f_transport_mode').set_value('高铁/动车').run()
        with patch.object(config,'require_keys',return_value=[]),patch.object(agent.TravelAgent,'run_two_stage') as run:
            self.click('trip_go')
            run.assert_not_called()
        self.assertIn('统一出行方式',a.session_state['_form_hint'])
        a.selectbox(key='f_transport_mode').set_value('飞机').run()
        reason='本次未生成正式手册：实测接驳超过活动时间限制。'
        with patch.object(config,'require_keys',return_value=[]),patch.object(agent.TravelAgent,'run_two_stage',side_effect=journal.ReleaseError(reason)) as run:
            self.click('trip_go')
            self.assertTrue(run.called)
            for i in range(10):
                a.run()
                if reason in str((a.session_state['_form_hint'] if '_form_hint' in a.session_state else '')):break
                time.sleep(.1)
        self.assertIn(reason,a.session_state['_form_hint'])
        self.assertEqual(a.session_state['f_budget'],16000)
        self.assertEqual(a.session_state['f_origin'],'深圳市')
        self.assertEqual(a.session_state['f_city'],'乌鲁木齐市')
        self.assertFalse((a.session_state['result'] if 'result' in a.session_state else None))
