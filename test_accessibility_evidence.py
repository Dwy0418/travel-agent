from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_planner
from travel_agent import accessibility_evidence as e,agent,config


class AccessibilityEvidence(TestCase):
    def test_rail_named_museum_actual_scope_never_certifies_chain(self):
        r=e.checklist(dict(city="北京市",origin="深圳市",transport_mode="high_speed",days=2,start_date="2027-02-01",
                           must_do="故宫、中国国家博物馆"))
        self.assertFalse(r["release_allowed"])
        rows={x["name"]:x for x in r["rows"]}
        rail=rows["铁路12306 · 特殊重点旅客服务"]
        self.assertIn("6小时",str(rail["known"]));self.assertIn("60分钟",str(rail["known"]))
        self.assertIn("不覆盖车站外接驳",str(rail["known"]))
        self.assertIn("6部",str(rows["中国国家博物馆"]["known"]))
        self.assertIn("未验证",rows["指定日期的具体房型与完整动线"]["matched"])
        self.assertIn("不是可执行行程",e.markdown(r))
        self.assertNotIn("乌鲁木齐天山国际机场",rows)

    def test_flight_hotel_exact_branch_without_availability(self):
        r=e.checklist(dict(city="乌鲁木齐市",origin="深圳市",transport_mode="flight",days=2,must_do="新疆维吾尔自治区博物馆"))
        rows={x["name"]:x for x in r["rows"]}
        self.assertIn("20辆",str(rows["乌鲁木齐天山国际机场"]["known"]))
        self.assertIn("17处",str(rows["乌鲁木齐天山国际机场"]["known"]))
        museum=rows["新疆维吾尔自治区博物馆"]
        self.assertEqual(museum["status"],"仅官方联系线索")
        self.assertIn("没有证明",str(museum["known"]))
        hotel=rows["乌鲁木齐会展中心希尔顿花园酒店"]
        self.assertIn("555号",str(hotel["known"]))
        self.assertIn("32英寸",str(hotel["known"]))
        self.assertIn("非房量保证",hotel["status"])
        self.assertIn("缺少对应证据",rows["实际航空公司及去返班次"]["status"])
        self.assertFalse(r["release_allowed"])
        wrong=e.checklist(dict(city="乌鲁木齐市",origin="深圳市",transport_mode="flight",days=2,hotel_requirements="乌鲁木齐高铁站希尔顿欢朋酒店卫星路店"))
        self.assertFalse(any(row["matched"]=="用户点名门店" for row in wrong["rows"]))
        for row in r["rows"]:
            for source in row["sources"]:
                self.assertTrue(source["url"].startswith("https://"))
                self.assertTrue(source["published"])
                self.assertEqual(source["checked"],e.CHECKED)
        self.assertTrue(all(isinstance(x.known,tuple) and isinstance(x.ask,tuple) for x in (*e.CATALOG,e.RAIL,e.AIRPORT)))

    def test_unknown_and_negated_venue_do_not_borrow_evidence(self):
        r=e.checklist(dict(city="深圳市",origin="深圳市",local_only=True,days=1,must_do="未知馆"))
        self.assertFalse(any(row["sources"] for row in r["rows"]))
        self.assertNotIn("住宿客房",str(r["rows"]))
        r=e.checklist(dict(city="北京市",origin="北京市",local_only=True,days=1,request="不去故宫，必须景点：未知馆"))
        self.assertFalse(any(row["name"]=="故宫博物院" for row in r["rows"]))
        self.assertIn("未知馆",e.markdown(r))
        self.assertFalse(r["release_allowed"])

    def test_real_agent_preflight_includes_source_but_still_stops(self):
        a=agent.TravelAgent()
        with patch.object(a,"_prefetch") as pf, self.assertRaisesRegex(agent.AgentError,"12306"):
            a.run("全程无台阶，故宫必去",{"city":"北京市","origin":"深圳市","transport_mode":"high_speed",
                                       "days":2,"strict_accessibility":True,"must_do":"故宫"})
        pf.assert_not_called()


class EvidenceInterface(TestCase):
    setUp=test_planner.Interface.setUp
    click=test_planner.Interface.click
    def test_production_page_shows_official_evidence_and_no_plan(self):
        a=self.a
        a.text_input(key="f_idea").set_value("从深圳去乌鲁木齐坐飞机玩2天，2个人，必须全程无障碍").run()
        a.text_input(key="f_must_do").set_value("新疆维吾尔自治区博物馆").run()
        a.checkbox(key="f_strict_accessibility").check().run()
        # If natural-language mode inference isn't supported, select it explicitly.
        modes=a.selectbox(key="f_transport_mode")
        option=next(x for x in modes.options if "飞机" in x)
        modes.select(option).run()
        self.assertFalse(a.exception)
        text=" ".join(str(x.value) for x in a.markdown)+" "+" ".join(str(x.value) for x in a.caption)
        self.assertIn("官方资料核对",text)
        self.assertIn("新疆自治区政府",text)
        self.assertIn("希尔顿",text)
        self.assertIn("完整链路尚未闭合",text)
        with patch.object(config,"require_keys",return_value=[]),patch.object(agent.TravelAgent,"run_two_stage") as run:
            self.click("trip_go")
            run.assert_not_called()
        self.assertIn("无障碍证据核对表",a.session_state["_form_hint"])
