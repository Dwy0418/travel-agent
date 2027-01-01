"""Deterministic strict active-day recovery and fail-closed final day gate."""
from copy import deepcopy
import unittest

from travel_agent import active_schedule as s, validator, revisions, long_haul, journal


def venue(name,kind,start,end,previous=None,minutes=15,mode="driving",distance=900,**kw):
    x=dict(type=kind,name=name,start=start,end=end,open_time="09:00-21:00",lng=116.11,lat=24.31,
           cost=25 if kind!="attraction" else 0,cost_basis="estimated" if kind!="attraction" else "free",
           transport=mode)
    if kind=="attraction":x["walk_km"]=0.8
    if previous is not None:
        x.update(route_minutes=minutes,route={"from":previous,"minutes":minutes,"mode":mode,
                                              "distance_m":distance,"provider":"amap"})
    x.update(kw)
    return x


def day(n=1, hotel=True):
    x=venue("必去馆"+str(n),"attraction","09:00","11:00",open_time="09:00-17:00")
    a=venue("午餐"+str(n),"food","12:00","13:00",x["name"],mode="walking",distance=500)
    rest=dict(type="rest",name="真实独立休息",start="13:00",end="13:45",cost=0,cost_basis="free")
    b=venue("公园"+str(n),"attraction","14:30","15:30",a["name"],minutes=15)
    c=venue("晚餐"+str(n),"food","18:00","19:00",b["name"],minutes=15)
    items=[x,a,rest,b,c]
    if hotel:items.append(venue("门店酒店"+str(n),"hotel","19:30","20:00",c["name"],minutes=15,cost=220))
    return dict(day=n,date=f"2027-01-{n+5:02d}",items=items)


def c(days=2,**extra):
    return dict(city="梅州市",origin="梅州市",start_date="2027-01-06",days=days,max_daily_hours=7,daily_hours=7,
                min_rest_minutes=45,max_walk_km=3,complete_meals=True,must_do="必去馆1、必去馆2",_publication=True,budget=3000) | extra


def span(day):
    ts=[(validator.parse_hm(x["start"]),validator.parse_hm(x["end"])) for x in day["items"] if x["type"] in s.ACTIVE]
    return max(y for x,y in ts)-min(x for x,y in ts)


class ActiveSchedule(unittest.TestCase):
    def test_two_day_meals_rest_verified_legs_hotel_and_budget(self):
        plan=dict(days=[day(1,True),day(2,False)])
        before=deepcopy(plan)
        repaired=s.repair(plan,c())
        self.assertFalse(repaired["issues"],repaired)
        self.assertEqual(repaired["solved"],[1,2])
        self.assertGreater(repaired["changed"],0)
        for i,(old,new) in enumerate(zip(before["days"],plan["days"])):
            self.assertLessEqual(span(new),420)
            self.assertFalse(s.audit_day(new,c(),i,2))
            self.assertEqual([x["name"] for x in old["items"]],[x["name"] for x in new["items"]])
            for o,n in zip(old["items"],new["items"]):
                self.assertEqual(o["cost"],n["cost"])
                self.assertEqual(o.get("route"),n.get("route"))
                self.assertEqual(o.get("walk_km"),n.get("walk_km"))
                self.assertEqual(validator.parse_hm(o["end"])-validator.parse_hm(o["start"]),
                                 validator.parse_hm(n["end"])-validator.parse_hm(n["start"]))
                if o["type"]=="hotel":self.assertEqual((o["start"],o["end"]),(n["start"],n["end"]))
            rest=next(x for x in new["items"] if x["type"]=="rest")
            park=next(x for x in new["items"] if x["name"].startswith("公园"))
            self.assertGreaterEqual(validator.parse_hm(park["start"])-validator.parse_hm(rest["end"]),15)
            dinner=next(x for x in new["items"] if x["name"].startswith("晚餐"))
            self.assertGreaterEqual(validator.parse_hm(dinner["start"]),960)
        self.assertEqual(s.repair(plan,c())["changed"],0)

    def test_missing_rest_added_only_if_route_gap_fits(self):
        d=day(1,False);d["items"].pop(2);plan={"days":[d]}
        r=s.repair(plan,c(1))
        self.assertFalse(r["issues"],r)
        rests=[x for x in d["items"] if x["type"]=="rest"]
        self.assertEqual(len(rests),1)
        self.assertGreaterEqual(validator.parse_hm(rests[0]["end"])-validator.parse_hm(rests[0]["start"]),45)
        self.assertFalse(s.audit_day(d,c(1),0,1))

    def test_optional_visit_may_shorten_but_required_and_fixed_do_not(self):
        d=day(1,False)
        d["items"][0]["end"]="11:30"  # 150-minute mandatory visit
        d["items"][3]["start"]="14:00";d["items"][3]["end"]="16:00"
        before=deepcopy(d)
        r=s.repair({"days":[d]},c(1))
        self.assertFalse(r["issues"],r)
        q=next(x for x in d["items"] if x["name"]=="必去馆1")
        self.assertEqual(validator.parse_hm(q["end"])-validator.parse_hm(q["start"]),150)
        opt=next(x for x in d["items"] if x["name"]=="公园1")
        self.assertGreaterEqual(validator.parse_hm(opt["end"])-validator.parse_hm(opt["start"]),60)
        self.assertLess(validator.parse_hm(opt["end"])-validator.parse_hm(opt["start"]),120)
        self.assertEqual(len(d["items"]),len(before["items"]))
        self.assertEqual(opt["cost"],before["items"][3]["cost"])

    def test_impossible_locked_boundary_refuses_atomic(self):
        d=day(1,False)
        d["items"][0]["reserved"]="09:00-11:00"
        d["items"][4]["locked"]=True
        original=deepcopy(d)
        r=s.repair({"days":[d]},c(1))
        self.assertTrue(r["issues"],r)
        self.assertEqual(d,original)
        self.assertFalse(r["solved"])

    def test_cross_city_measured_access_and_fixed_outbound_return(self):
        d=day(1,False)
        first=d["items"][0]
        first["route_minutes"]=120
        first["route"]={"from":"前夜酒店","minutes":120,"mode":"driving","distance_m":102000,
                        "cross_city_access":True,"depart_at":"07:00","provider":"amap"}
        out=dict(type="transport",name="去程：车次",long_haul="outbound",start="07:00",end="08:30",cost=120,activity_buffer_after=30)
        back=dict(type="transport",name="返程：车次",long_haul="inbound",start="19:45",end="21:00",cost=120,activity_buffer_before=60)
        d["items"]=[out]+d["items"]+[back]
        r=s.repair({"days":[d]},c(1,max_daily_hours=8,daily_hours=8))
        self.assertFalse(r["issues"],r)
        self.assertEqual(d["items"][0],out);self.assertEqual(d["items"][-1],back)
        first=d["items"][1]
        self.assertGreaterEqual(validator.parse_hm(first["start"]),11*60)
        self.assertGreaterEqual(validator.parse_hm(first["start"])-validator.parse_hm(first["route"]["depart_at"]),120)
        self.assertLessEqual(validator.parse_hm(d["items"][-2]["end"]),18*60+45)
        self.assertFalse(s.audit_day(d,c(1,max_daily_hours=8,daily_hours=8),0,1))

    def test_impossible_early_return_does_not_delete_sights_or_meals(self):
        d=day(1,False)
        d["items"].append(dict(type="transport",name="返程：车次",long_haul="inbound",start="15:00",end="17:00",cost=100,activity_buffer_before=60))
        original=deepcopy(d)
        r=s.repair({"days":[d]},c(1))
        self.assertTrue(r["issues"]);self.assertEqual(d,original)
        faults,_=revisions.check_day(d,c(1))
        self.assertTrue(any("活动" in x or "接驳" in x for x in faults))

    def test_unknown_opening_and_unverified_leg_never_guessed(self):
        d=day(1,False);d["items"][1].pop("route");original=deepcopy(d)
        r=s.repair({"days":[d]},c(1))
        self.assertTrue(r["issues"]);self.assertEqual(d,original)
        d=day(1,False);d["items"][0]["open_time"]="";d["items"][4]["open_time"]=""
        original=deepcopy(d)
        r=s.repair({"days":[d]},c(1))
        self.assertTrue(r["issues"]);self.assertEqual(d,original)

    def test_explicit_walk_limit_not_falsified_and_route_issues_clear_only_resolved(self):
        d=day(1,False);d["items"][0]["walk_km"]=4
        original=deepcopy(d)
        r=s.repair({"days":[d]},c(1))
        self.assertTrue(any("步行" in x for x in r["issues"]));self.assertEqual(d,original)
        issues=["第1天「A→B」需要10分钟，交通时间不足","第1天「A→B」路线未核实",
                "第1天计入跨城接驳后总耗时约8.0小时，超过每日可用时间；请减少可选景点或改为合理过夜安排",
                "第2天「A→B」需要9分钟，交通时间不足"]
        self.assertEqual(s.remove_resolved_route_issues(issues,[1]),[issues[1],issues[3]])

    def test_longhaul_attach_strict_keeps_every_original_item(self):
        plan=dict(days=[day(1,True),day(2,False)])
        original=[[x["name"] for x in d["items"]] for d in plan["days"]]
        cons=c(origin="深圳市",transport_mode="high_speed",people=2)
        info=long_haul.apply(plan,cons,300)
        self.assertTrue(info)
        self.assertEqual(plan["days"][0]["items"][0]["long_haul"],"outbound")
        self.assertEqual(plan["days"][-1]["items"][-1]["long_haul"],"inbound")
        for old,d in zip(original,plan["days"]):
            self.assertEqual(old,[x["name"] for x in d["items"] if not x.get("long_haul")])
        self.assertIn("activity_buffer_after",plan["days"][0]["items"][0])
        self.assertIn("activity_buffer_before",plan["days"][-1]["items"][-1])

    def test_paused_subpoint_is_not_the_required_parent(self):
        from travel_agent import recovery
        d=day(1,False)
        d["items"][0]["name"]="中国客家博物馆取票处(暂停营业)"
        d["items"][1]["route"]["from"]=d["items"][0]["name"]
        original=deepcopy(d)
        q=s.repair({"days":[d]},c(1))
        self.assertTrue(q["issues"],q)
        self.assertEqual(d,original)
        p=dict(name="中国客家博物馆",lng=116.13,lat=24.31,address="东山大道2号",query_city="梅州市",open_time="09:00-17:00")
        cons=c(1,visit_targets=[dict(kind="sight",name="中国客家博物馆",city="梅州市")],request="必去中国客家博物馆")
        self.assertEqual(recovery.canonical_required_sights({"days":[d]},cons,[p]),1)
        self.assertEqual(d["items"][0]["name"],"中国客家博物馆")

    def test_known_return_time_not_silently_replaced(self):
        d=day(1,False)
        d["items"].append(dict(type="transport",name="返程：车次",long_haul="inbound",start="20:00",end="22:00",cost=100,activity_buffer_before=60))
        r=s.repair({"days":[d]},c(1,return_time="19:00"))
        self.assertTrue(any("已知班次不一致" in issue for issue in r["issues"]))
        self.assertEqual(d["items"][-1]["start"],"20:00")

    def test_manual_delay_cannot_move_user_reserved_appointment(self):
        d=day(1,False);d["items"][0]["reserved"]="09:00-11:00"
        r=dict(constraints=c(1),itinerary=dict(days=[d]))
        with self.assertRaises(revisions.Conflict):
            revisions.delay(r,1,0,15)

    def test_only_real_quoted_vehicle_route_replaces_excess_walking(self):
        from travel_agent import publication_routes
        d=day(1,False);plan={"days":[d]}
        a,b,_,z,meal=d["items"]
        pairs=[(0,a,b,"walking",(116.11,24.31),(116.12,24.32)),
               (0,b,z,"walking",(116.12,24.32),(116.13,24.33))]
        routes=[dict(success=True,mode="walking",distance_m=1600,duration_sec=1200,cost_yuan=0,map_provider="amap"),
                dict(success=True,mode="walking",distance_m=900,duration_sec=600,cost_yuan=0,map_provider="amap")]
        car=dict(success=True,mode="driving",distance_m=2000,duration_sec=480,cost_yuan=12,map_provider="amap")
        before=deepcopy(d)
        changed=publication_routes.repair_walking_budget(pairs,routes,plan,c(1),lambda pair:car)
        self.assertEqual(changed,{0})
        self.assertEqual(routes[0],car);self.assertEqual(routes[1]["distance_m"],900)
        self.assertEqual(d,before)

    def test_walking_budget_repair_refuses_unverified_or_forbidden_vehicle(self):
        from travel_agent import publication_routes
        d=day(1,False);plan={"days":[d]}
        a,b,*_=d["items"]
        pair=(0,a,b,"walking",(116.11,24.31),(116.12,24.32))
        walk=dict(success=True,mode="walking",distance_m=3500,duration_sec=2400,cost_yuan=0,map_provider="amap")
        for cons,quote,skip in [
            (c(1,request="全程步行，不打车"),dict(success=True,duration_sec=480,distance_m=4000,cost_yuan=15,map_provider="amap"),()),
            (c(1),dict(success=True,duration_sec=480,distance_m=4000,cost_yuan=0,map_provider="amap"),()),
            (c(1),dict(success=True,duration_sec=480,distance_m=4000,cost_yuan=15),()),
            (c(1),dict(success=True,duration_sec=480,distance_m=4000,cost_yuan=15,map_provider="amap",estimated=True),()),
            (c(1),dict(success=True,duration_sec=480,distance_m=4000,cost_yuan=15,map_provider="amap"),(0,)),
        ]:
            routes=[deepcopy(walk)]
            changed=publication_routes.repair_walking_budget([pair],routes,plan,cons,lambda _pair:quote,skip=skip)
            self.assertFalse(changed);self.assertEqual(routes,[walk])

    def test_redundant_unrequested_lunches_pruned_before_route_lookup(self):
        from travel_agent import recovery
        d=day(1,False)
        d["items"].insert(3,venue("模型多塞的午餐","food","13:15","14:00"))
        d["items"].insert(4,venue("点名餐厅","food","14:00","14:30"))
        q={"days":[d]}
        removed=recovery.limit_redundant_meals(q,c(1,request="必去馆1，点名餐厅"))
        self.assertIn("模型多塞的午餐",removed)
        self.assertFalse(any(x["name"]=="模型多塞的午餐" for x in d["items"]))
        self.assertTrue(any(x["name"]=="点名餐厅" for x in d["items"]))
        self.assertTrue(any(x["name"]=="晚餐1" for x in d["items"]))
        self.assertTrue(any(x["name"]=="必去馆1" for x in d["items"]))

    def test_final_release_gate_detects_stale_status(self):
        r=dict(status="ok",constraints=c(1),itinerary=dict(days=[day(1,False)]))
        faults=journal.release_problems(r)
        self.assertTrue(any("首末活动" in x for x in faults))


if __name__=="__main__":
    unittest.main()
