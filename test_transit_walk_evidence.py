from copy import deepcopy
from unittest import TestCase
from travel_agent import walk_evidence,publication_routes,active_schedule,journal,validator
from test_verified_swap import base


class TransitWalkEvidence(TestCase):
    def test_legacy_remains_readable_new_missing_transit_walk_fails(self):
        r=base();x=r['itinerary']['days'][0]['items'][3];x['route']['mode']='transit';x['transport']='transit';self.assertFalse(journal.release_problems(r));self.assertEqual(walk_evidence.reference_summary(r),'')
        r['constraints']['_walk_evidence_v2']=True;r['constraints']['_local_transport_evidence']=True
        self.assertTrue(any('公交接驳缺少实际步行距离' in z for z in journal.release_problems(r)));self.assertEqual(walk_evidence.reference_summary(r),'')
        x['route']['walking_distance_m']=100;self.assertFalse(journal.release_problems(r));self.assertIn('园内参考与实测接驳步行合计',walk_evidence.reference_summary(r))
        x['route']['distance_m']=5000;x['route']['walking_distance_m']=4000
        self.assertTrue(any('超过 3 公里' in z for z in journal.release_problems(r)))
        x['route']['walking_distance_m']=9999;self.assertTrue(any('公交接驳缺少实际步行距离' in z for z in journal.release_problems(r)))

    def test_explicit_no_car_is_independent_hard_gate(self):
        r=base();r['constraints'].update(_local_transport_evidence=True,request='在当地全程公交及步行，不打车');self.assertTrue(walk_evidence.car_forbidden(r['constraints']));faults=journal.release_problems(r);self.assertTrue(any('实际市内接驳方式与原明确交通限制冲突' in z for z in faults))
        r['constraints']['request']='尽量公交，必要可打车';self.assertFalse(walk_evidence.car_forbidden(r['constraints']));self.assertFalse(journal.release_problems(r))

    def test_repair_includes_transit_walking_and_unknown_not_zero(self):
        plan=base()['itinerary'];d=plan['days'][0]['items'];a,b=d[1],d[3];pair=(0,a,b,'transit',(1,1),(2,2));cap={'max_walk_km':3}
        real=dict(success=True,map_provider='amap',mode='transit',distance_m=5000,walking_distance_m=3500,duration_sec=1600,cost_yuan=2)
        car=dict(success=True,map_provider='amap',mode='driving',distance_m=5000,duration_sec=500,cost_yuan=15)
        routes=[real];self.assertEqual(publication_routes.repair_walking_budget([pair],routes,plan,cap,lambda _:car),{0});self.assertEqual(routes[0]['mode'],'driving')
        unknown={k:v for k,v in real.items() if k!='walking_distance_m'};routes=[unknown];self.assertEqual(publication_routes.repair_walking_budget([pair],routes,plan,cap,lambda _:car),{0})
        routes=[unknown];self.assertEqual(publication_routes.repair_walking_budget([pair],routes,plan,{**cap,'request':'不打车'},lambda _:car),set());self.assertEqual(routes,[unknown]);self.assertIsNone(walk_evidence.meters(unknown))
        self.assertEqual(walk_evidence.meters({**real,'walking_distance_m':0}),0);self.assertIsNone(walk_evidence.meters({**real,'walking_distance_m':False}))
