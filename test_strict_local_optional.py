from copy import deepcopy
from unittest import TestCase
from travel_agent import recovery, active_schedule as active, validator
from test_active_schedule import day,c,span


def measure(trial):
    physical=[it for it in trial["days"][0]["items"] if active._venue(it)]
    assert all(not it.get("route") and not it.get("route_minutes") for it in physical)
    for previous,item in zip(physical,physical[1:]):
        item.update(route_minutes=10,route={"from":previous["name"],"minutes":10,"mode":"driving","distance_m":400,"provider":"amap"})
    return 15,["simulated measured provider, test only"],[]


class StrictLocalOptional(TestCase):
    def plan(self):
        return {"days":[day(1,False)],"summary":"必去馆1与公园1","tips":["下午逛公园1","按时吃午餐"]}

    def test_only_optional_sight_removed_actual_schedule_rebuilt(self):
        plan=self.plan();before=deepcopy(plan)
        self.assertTrue(active.audit_day(plan["days"][0],c(1),0,1))
        out=recovery.trim_optional_local_day(plan,c(1),measure)
        self.assertIsNotNone(out)
        trial,route_cost,_,issues,name,_=out
        self.assertEqual(plan,before)
        self.assertEqual(name,"公园1")
        self.assertEqual(route_cost,15)
        self.assertFalse(issues)
        self.assertFalse(active.audit_day(trial["days"][0],c(1),0,1))
        self.assertLessEqual(span(trial["days"][0]),420)
        self.assertEqual([x["name"] for x in trial["days"][0]["items"]],["必去馆1","午餐1","真实独立休息","晚餐1"])
        for item in trial["days"][0]["items"]:
            old=next(x for x in before["days"][0]["items"] if x["name"]==item["name"])
            self.assertEqual(validator.parse_hm(old["end"])-validator.parse_hm(old["start"]),validator.parse_hm(item["end"])-validator.parse_hm(item["start"]))
            self.assertEqual(old["cost"],item["cost"])
        self.assertNotIn("公园1",trial["summary"])
        self.assertNotIn("下午逛公园1",trial["tips"])
        self.assertTrue(any("本版未安排" in text for text in trial["tips"]))

    def test_protected_or_crosscity_never_measures_removal(self):
        for flag in ("locked","reserved","needs_booking","_required_city_representative"):
            p=self.plan();p["days"][0]["items"][3][flag]=True
            self.assertIsNone(recovery.trim_optional_local_day(p,c(1),lambda _:self.fail("protected sight measured")))
        for cons in (c(1,request="必须逛公园1"),c(1,request="至少两个景点"),c(1,must_do="必去馆1、公园1"),c(1,origin="深圳市"),c(1,local_self_drive=True),c(1,edit_day=1)):
            self.assertIsNone(recovery.trim_optional_local_day(self.plan(),cons,lambda _:self.fail("protected configuration measured")))

    def test_unknown_route_or_overbudget_trial_leaves_original(self):
        p=self.plan();before=deepcopy(p)
        self.assertIsNone(recovery.trim_optional_local_day(p,c(1),lambda _: (0,[],["第1天路线未核实"])))
        def bad(trial):
            cost,notes,issues=measure(trial)
            trial["days"][0]["items"][-1]["route"]["provider"]="estimated"
            return cost,notes,issues
        self.assertIsNone(recovery.trim_optional_local_day(p,c(1),bad))
        self.assertIsNone(recovery.trim_optional_local_day(p,c(1,budget=1),measure))
        self.assertEqual(p,before)

    def test_already_feasible_stays_intact(self):
        p=self.plan();self.assertFalse(active.repair(p,c(1))["issues"])
        self.assertIsNone(recovery.trim_optional_local_day(p,c(1),lambda _:self.fail("already feasible measured")))
