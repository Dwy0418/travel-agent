from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import self_meals,food_safety,active_schedule,journal,tools,validator,preparation
from test_execution import released


class SelfMeals(TestCase):
    def context(self):
        r=released();c=r["constraints"]
        c.update(local_only=True,origin=c["city"],people=2,self_arranged_meals=True,self_meal_budget_pp_day=80,dietary="花生过敏",min_rest_minutes=45)
        return r,c

    def test_explicit_scope_and_budget_never_inferred(self):
        r,c=self.context();self.assertFalse(food_safety.blocker(c));self.assertFalse(self_meals.scope_issue(c))
        self.assertTrue(food_safety.blocker(dict(c,self_arranged_meals=False)))
        for patch_values in ({"local_self_drive":True},{"local_only":False,"origin":"成都"},{"self_meal_budget_pp_day":0},{"return_time":"13:00"},{"must_do":"一定要吃某餐厅"}):
            self.assertTrue(self_meals.scope_issue(dict(c,**patch_values)),patch_values)

    def test_wind_validates_explicit_local_scope_before_job(self):
        from test_first_use_wind import WindFirstUse
        t=WindFirstUse();t.setUp();w=t.wind
        form=dict(t.form,idea="乌鲁木齐当地一日游",origin="",local_only=True,transport_mode="auto",days=1,
                  dietary="花生过敏",self_arranged_meals=True,self_meal_budget_pp_day=80)
        with patch.object(w.base,"_PlanJob") as job:
            self.assertEqual(w.handle("validate",form),{"ready":True})
            self.assertTrue(w.payload(form)["self_arranged_meals"])
            self.assertEqual(w.payload(form)["self_meal_budget_pp_day"],80)
            self.assertIn("自主餐食",w.handle("validate",dict(t.form,self_arranged_meals=True,self_meal_budget_pp_day=80))["error"])
            job.assert_not_called()

    def test_canonical_meal_slots_budget_no_poi_and_no_duplicate_on_repair(self):
        r,c=self.context();raw=deepcopy(r["itinerary"])
        self_meals.ensure(r["itinerary"],c);once=deepcopy(r["itinerary"])
        self_meals.ensure(r["itinerary"],c);self.assertEqual(r["itinerary"],once)
        self.assertFalse(self_meals.audit(r))
        for d in r["itinerary"]["days"]:
            m=[x for x in d["items"] if x.get("self_arranged_meal")]
            self.assertEqual(len(m),2);self.assertEqual(sum(x["cost"] for x in m),160)
            self.assertFalse(any(x.get("type") in self_meals.FOOD_TYPES for x in d["items"]))
            self.assertTrue(all(x["type"]=="rest" and not x.get("lng") for x in m))
        self.assertEqual(tools.summarize_cost(r["itinerary"])["breakdown"]["food"],320)
        # Existing prior restaurant legs are not used as evidence after removal.
        self.assertNotEqual(raw,r["itinerary"])
        self.assertTrue(journal.release_problems(r))

    def test_meal_is_not_independent_midday_rest_and_direct_leg_needed(self):
        r,c=self.context();self_meals.ensure(r["itinerary"],c)
        for d in r["itinerary"]["days"]:
            d["items"][:]=[x for x in d["items"] if x["type"]!="rest" or x.get("self_arranged_meal")]
            physical=[x for x in d["items"] if x["type"] in ("attraction","hotel")]
            for a,b in zip(physical,physical[1:]):
                b["route_minutes"]=10;b["route"]={"from":a["name"],"provider":"amap","mode":"driving","minutes":10,"distance_m":900}
        faults=active_schedule.audit_day(r["itinerary"]["days"][0],c,0,2)
        self.assertTrue(any("独立午间休息" in x for x in faults),faults)
        r["budget"]=tools.summarize_cost(r["itinerary"])
        repair=active_schedule.repair(r["itinerary"],c)
        self.assertFalse(repair["issues"],repair)
        for d in r["itinerary"]["days"]:
            self.assertTrue(any(x["type"]=="rest" and not x.get("self_arranged_meal") for x in d["items"]))
        self.assertFalse(self_meals.audit(r))
        self.assertFalse(journal.release_problems(r))
        prep=preparation.build(r)
        self.assertTrue(any("落实自主餐食" in t["title"] for t in prep["tasks"]))

    def test_reject_injected_restaurant_or_fake_location(self):
        r,c=self.context();self_meals.ensure(r["itinerary"],c)
        meal=next(x for x in r["itinerary"]["days"][0]["items"] if x.get("self_arranged_meal"))
        meal["address"]="假地址";self.assertTrue(any("冒充实体地点" in x for x in self_meals.audit(r)))
        meal.pop("address");meal["cost"]-=1;self.assertTrue(any("额度不一致" in x for x in self_meals.audit(r)))
        meal["cost"]+=1;r["itinerary"]["days"][0]["items"].append({"type":"food","name":"不应推荐的餐馆"})
        self.assertTrue(any("不应推荐" in x for x in self_meals.audit(r)))
