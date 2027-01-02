from copy import deepcopy
from unittest import TestCase
from travel_agent import expenses, journal, revisions, verified_mode
from test_planner import trip,slot,items_of
from test_verified_swap import base

class InTripBudget(TestCase):
    def test_day_replacement_never_crosses_explicit_hard_cap_even_if_cheaper(self):
        initial=trip([slot("10:00","11:00",cost=10100)])
        initial["constraints"].update(budget=10500,budget_hard_cap=10000)
        initial["budget"]={"total":10100}
        candidate=deepcopy(initial)
        items_of(candidate)[0]["cost"]=10050
        with self.assertRaisesRegex(revisions.Conflict,"预算硬上限"):
            revisions.merge_day(initial,candidate,1)
        items_of(candidate)[0]["cost"]=10000
        updated=revisions.merge_day(initial,candidate,1)
        self.assertEqual(updated["budget"]["cap"],10000)
        self.assertEqual(updated["budget"]["total"],10000)
        self.assertEqual(items_of(initial)[0]["cost"],10100)

    def test_ledger_reports_effective_cap_without_changing_records(self):
        original=base(); original["constraints"].update(budget=10500,budget_hard_cap=10000)
        record=dict(id="a",day="2027-01-01",category="food",label="测试",cents=1000100)
        result=expenses._summary(original,[record])
        self.assertEqual(result["budget_cap"],10000)
        self.assertEqual(result["recorded_total"],10001)
        self.assertEqual(result["unrecorded_cap"],-1)
        updated=deepcopy(original);updated["constraints"].pop("budget_hard_cap")
        self.assertEqual(expenses._summary(updated,[record])["budget_cap"],10500)
        self.assertEqual(result["entries"][0]["amount"],10001)

    def test_mode_change_refuses_extra_fare_above_hard_cap(self):
        r=base()
        for day in r["itinerary"]["days"]:
            for item in day["items"]:
                if item.get("lng") is not None:item["coordinate_system"]="GCJ-02"
        total=journal.overview(r)["total"]
        r["constraints"].update(budget=total+100,budget_hard_cap=total+2)
        q=dict(success=True,mode="transit",duration_sec=600,cost_yuan=2,distance_m=1000,
               summary="合成测试线路",walking_distance_m=100,estimated=False,map_provider="amap")
        with self.assertRaisesRegex(revisions.Conflict,"预算"):
            verified_mode.preview(r,1,3,"transit",lookup=lambda *a:q,confirm_progress=True)



    def test_swap_and_skip_refuse_new_fares_above_hard_cap(self):
        from travel_agent import verified_skip
        from test_verified_skip import leg
        from test_verified_swap import call
        r=base()
        total=journal.overview(r)["total"]
        r["constraints"].update(budget=total+100,budget_hard_cap=total+5)
        with self.assertRaisesRegex(revisions.Conflict,"预算"):
            verified_skip.preview(r,2,3,route=leg,confirm_progress=True)
        preview=call(r)
        self.assertFalse(preview["candidates"])
        self.assertTrue(any("预算" in str(x) for x in preview["rejected"]))
