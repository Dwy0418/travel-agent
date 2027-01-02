"""Overall money parsing, explicit tolerance, independent hard-cap checks."""
from datetime import date,timedelta
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import agent,budget_intent,journal,natural,preparation,validator
from test_verified_swap import base
from test_first_use_wind import companion


class BudgetIntent(TestCase):
    def make(self,text,**changes):
        p=dict(city="乌鲁木齐市",origin="深圳市",days=8,people=2,budget=10000,transport_mode="flight",
               start_date="2027-08-01",request=text)
        p.update(changes)
        return agent.build_constraints(p)

    def test_five_digits_units_and_explicit_total_not_unit_hotel_price(self):
        cases={"总预算10000元":10000,"预算上限10000":10000,"预算不超过10000元":10000,
               "酒店每晚500元，预算10000元":10000,"总预算10000元，全家吃饭500元":10000,
               "全程预算1.6万元":16000,"预算一万五千":15000,"预算1万5千":15000,
               "预算10,000元":10000,"预算一共5000元":5000}
        for text,value in cases.items():
            with self.subTest(text=text):
                parsed=natural.extract_budget(text)
                self.assertEqual(parsed["budget"],value);self.assertIsNone(parsed["per_person"])
        self.assertIsNone(natural.extract_budget("机票预算3000元，酒店每晚500元")["budget"])
        self.assertEqual(natural.extract_budget("人均10,000元"),{"per_person":10000.0,"budget":None})
        self.assertEqual(natural.extract_budget("人均1.6万"),{"per_person":16000.0,"budget":None})
        self.assertIsNone(natural.extract_budget("每人每天200元")["per_person"])
        self.assertIsNone(natural.extract_budget("每人每天200元")["budget"])
        self.assertEqual(natural.extract_budget("预算4000元，预算改成4600元")["budget"],4600)
        self.assertIsNone(natural.extract_budget("总预算一万5000元")["budget"])

    def test_north_loop_duration_flex_never_expands_hard_budget_and_people_counts(self):
        hard=self.make("北疆自驾环线8天左右，总预算不超过10000元")
        self.assertEqual(hard["days"],8);self.assertEqual(hard["budget"],10000)
        self.assertEqual(hard["budget_hard_cap"],10000);self.assertEqual(hard["budget_target"],10000)
        for count in (1,2,3,4):
            c=self.make("北疆自驾环线8天左右，人均8000元",people=count)
            self.assertEqual(c["budget"],8000*count)
            self.assertEqual(c["budget_hard_cap"],8000*count)
        self.assertEqual(self.make("北疆自驾环线8天，人均8000左右")["budget"],16800)
        flex=self.make("北疆自驾环线8天，总预算10000左右")
        self.assertEqual(flex["budget_target"],10000);self.assertEqual(flex["budget"],10500)
        self.assertIsNone(flex["budget_hard_cap"])
        hardapprox=self.make("北疆自驾环线8天，预算最多10000左右")
        self.assertEqual(hardapprox["budget"],10000);self.assertEqual(hardapprox["budget_hard_cap"],10000)
        hard2=self.make("北疆自驾环线8天，预算10000左右，最高不能超过10000元")
        self.assertEqual(hard2["budget"],10000);self.assertEqual(hard2["budget_hard_cap"],10000)
        confirmed=self.make("北疆自驾环线8天，人均8000左右",budget=15500,confirmed=True)
        self.assertEqual(confirmed["budget"],15500);self.assertEqual(confirmed["budget_hard_cap"],15500)
        # A separately user-given cap/target is authoritative, not a second uplift.
        explicit=self.make("北疆自驾环线8天，总预算10000左右",budget=10200,budget_target=10000,confirmed=True)
        self.assertEqual(explicit["budget"],10200);self.assertEqual(explicit["budget_hard_cap"],10200)

    def test_conflicting_group_or_invalid_budget_blocks_before_expensive_calls(self):
        b=dict(city="梅州市",origin="梅州市",local_only=True,days=2,start_date=str(date.today()+timedelta(days=20)))
        for p,message in ((dict(b,request="梅州两天，人均8000元"),"同行人数"),
                          (dict(b,people=2,request="人均8000元，总预算10000元"),"超过明确总预算"),
                          (dict(b,people=2,request="预算10000元，预算12000元"),"多个不同预算"),
                          (dict(b,people=2,request="总预算0元"),"大于零"),
                          (dict(b,people=2,request="总预算一万5000元"),"无法完整识别")):
            a=agent.TravelAgent(publication=True)
            with patch.object(a,"_seed_city") as seed,patch.object(a,"_prefetch") as prefetch,patch.object(a,"_call_llm") as llm:
                with self.assertRaisesRegex(agent.AgentError,message):a.run_two_stage(p["request"],p)
                seed.assert_not_called();prefetch.assert_not_called();llm.assert_not_called()
            self.assertTrue(agent.build_constraints(p)["budget_reference"])
        p=dict(b,people=2,budget=10000,confirmed=True,request="原来说人均8000元")
        self.assertEqual(agent.build_constraints(p)["budget"],10000)
        self.assertEqual(budget_intent.issue(p),"")

    def test_hard_cap_independent_of_mutated_budget_in_planning_and_final_release(self):
        r=base()
        # The fake fixture totals 320; deliberately enlarge the mutable planner
        # budget to demonstrate the independent hard cap still rejects 100.
        r["constraints"]["budget"]=9999;r["constraints"]["budget_hard_cap"]=100
        before=deepcopy(r)
        faults=validator.validate(r["itinerary"],r["constraints"],router=lambda *a,**k:{"success":False})
        self.assertTrue(any("超过用户设定的 100 元预算" in f for f in faults),faults)
        self.assertTrue(any("预算硬上限" in f for f in journal.release_problems(r)))
        self.assertEqual(journal.overview(r)["cap"],100)
        self.assertTrue(any("超出已设总预算" in f for f in preparation.build(r)["blockers"]))
        self.assertEqual(r,before)

    def test_both_interface_parsers_and_user_total_override(self):
        import app
        w=companion()
        for raw in ("深圳去北京2人，总预算10000元","酒店每晚500元，深圳去北京2人，预算10000元"):
            main=app.parse_plan_text(raw,allow_lookup=False)
            side=w.handle("parse",{"idea":raw})
            self.assertEqual(main["budget"],10000);self.assertEqual(side["budget"],10000)
        form=dict(idea="深圳飞乌鲁木齐8天左右，2人，总预算不超过10000元",city="乌鲁木齐市",
                  origin="深圳市",transport_mode="flight",days=8,people=2,rooms=1,budget=10000,start_date=str(date.today()+timedelta(days=30)))
        d=w.payload(form)
        d["request"]=form["idea"]
        c=agent.build_constraints(d)
        self.assertEqual(c["budget"],10000);self.assertEqual(c["budget_hard_cap"],10000)
