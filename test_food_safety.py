from unittest import TestCase
from unittest.mock import patch
from datetime import date,timedelta
from travel_agent import food_safety,profile,journal
from travel_agent.agent import TravelAgent,AgentError
from test_execution import released
from test_first_use_wind import companion
import test_first_use_wind


class FoodSafety(TestCase):
    def test_explicit_allergy_not_ordinary_preference_or_nonfood(self):
        cases={"海鲜、花生过敏":{"海鲜过敏","花生过敏"},
               "对鸡蛋过敏，想吃客家菜":{"鸡蛋过敏"},
               "不能吃花生，因为我会过敏":{"花生过敏"},
               "医生要求严格无麸质":{"医学无麸质要求"},
               "食物过敏":{"食物过敏（具体食物尚未明确）"}}
        for text,expected in cases.items():self.assertEqual(set(food_safety.identify(text)),expected,text)
        for text in ("素食、不吃辣","不吃海鲜，不是过敏","没有海鲜过敏","花粉过敏但想吃海鲜","例如海鲜过敏","乳糖不耐受","无食物过敏"):
            self.assertFalse(food_safety.identify(text),text)
        self.assertNotIn("海鲜过敏",profile.infer("没有海鲜过敏").get("dietary",""))
        self.assertIn("花生过敏",profile.infer("对花生过敏").get("dietary",""))
        self.assertTrue(food_safety.identify("对红糖过敏",dietary=True))

    def test_official_guide_not_actual_venue_or_medical_claim(self):
        r=food_safety.report({"request":"海鲜过敏"})
        self.assertFalse(r["release_allowed"])
        self.assertGreaterEqual(len(r["sources"]),3);self.assertEqual(len(r["rows"]),4)
        self.assertIn("scjgj.xinjiang.gov.cn",r["sources"][0]["url"])
        self.assertIn("不能证明实际配料或交叉接触",food_safety.blocker({"dietary":"海鲜过敏"}))
        self.assertTrue(food_safety.report({"dietary":"素食"})["release_allowed"])

    def test_agent_and_wind_block_before_model_map_or_job(self):
        c=dict(city="梅州",origin="梅州",days=2,people=2,rooms=1,budget=3000,
               start_date=str(date.today()+timedelta(days=7)),dietary="花生过敏",confirmed=True)
        with patch('travel_agent.tools.search_poi') as lookup:
            with self.assertRaisesRegex(AgentError,"饮食安全条件"):TravelAgent(publication=True).run("梅州两天，花生过敏",c)
            lookup.assert_not_called()
        w=companion();t=test_first_use_wind.WindFirstUse();t.setUp();form={**t.form,"dietary":"海鲜过敏"}
        with patch.object(w.base,'_PlanJob') as job:
            for op in ('validate','plan'):
                self.assertIn("暂不发布正式餐厅行程",w.handle(op,form)["error"])
            job.assert_not_called()
        self.assertFalse(w.handle('food_safety',form)['report']['release_allowed'])

    def test_final_release_hard_gate_rejects_even_a_popular_restaurant(self):
        r=released();self.assertFalse(journal.release_problems(r))
        r["constraints"]["dietary"]="海鲜过敏"
        self.assertTrue(any("暂不发布正式餐厅行程" in s for s in journal.release_problems(r)))
        r["constraints"]["dietary"]="不吃辣"
        self.assertFalse(any("饮食安全条件" in s for s in journal.release_problems(r)))

    def test_streamlit_start_does_not_launch_when_food_allergy_explicit(self):
        import app
        from streamlit.testing.v1 import AppTest
        script="""import app, streamlit as st
from datetime import date,timedelta
payload=dict(city='梅州',origin='梅州',days=2,people=2,rooms=1,budget=3000,start_date=str(date.today()+timedelta(days=7)),request='梅州两天',dietary='花生过敏')
app._start_plan(payload['request'],payload)
st.write(st.session_state.get('_form_hint',''))
"""
        with patch.object(app.config,'require_keys',return_value=False),patch.object(app,'_PlanJob') as job:
            t=AppTest.from_string(script,default_timeout=30).run()
            self.assertFalse(t.exception);self.assertIn("暂不发布正式餐厅行程",t.markdown[0].value);job.assert_not_called()


class FoodSafetyStudio(TestCase):
    from test_planner import Interface
    setUp=Interface.setUp
    click=Interface.click

    def test_actual_studio_guide_and_block_before_job(self):
        from travel_agent import config,agent
        a=self.a
        a.text_area(key="f_idea").set_value("去梅州玩两天，海鲜过敏").run()
        a.selectbox(key="f_origin").set_value("仅规划市内").run()
        self.assertTrue(any("饮食安全 · 逐店核对表" in str(v.value) for v in a.markdown))
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage") as model:
            self.click("trip_go")
            model.assert_not_called()
        self.assertIn("暂不发布正式餐厅行程",a.session_state["_form_hint"])
