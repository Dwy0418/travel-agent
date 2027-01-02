"""Released-plan explanation tests. All travel fixture schedules are synthetic."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from travel_agent import active_schedule,fit,journal,now,roadtrip_sources
from test_verified_swap import base
from test_hotel_quality import hotel_fixture


class FitReport(TestCase):
    def test_actual_final_route_budget_goals_comfort_and_drive_evidence(self):
        r=base();r["constraints"].update(hotel_requirements="希望干净、新一点",
            visit_targets=[{"name":"必去馆1"},{"name":"必去馆2"}],local_self_drive=True,_walk_evidence_v2=True)
        # Only one local map leg is explicitly marked self-drive. Ordinary
        # driving elsewhere in the synthetic plan must not be counted.
        rows=r["itinerary"]["days"][0]["items"]
        rows[3]["route"]["self_drive"]=True
        before=deepcopy(r)
        self.assertFalse(journal.release_problems(r))
        report=fit.build(r);out={x["label"]:x for x in report["rows"]}
        self.assertTrue(report["available"])
        self.assertEqual(r,before)
        self.assertEqual(out["出行范围"]["primary"],"2 天 · 2 人")
        self.assertIn("预算参考余量",out["预算上限"]["detail"])
        self.assertIn("实际预订和现场差价仍可能占用",out["预算上限"]["detail"])
        self.assertEqual(out["指定去处"]["primary"],"2 / 2 已列入")
        self.assertIn("必去馆2（第2天）",out["指定去处"]["detail"])
        self.assertEqual(out["当地自驾"]["primary"],"1 段明确自驾 · 0.9 公里")
        self.assertIn("园内参考与实测接驳步行合计",out["每日步行上限"]["detail"])
        self.assertIn("仅行程内",out["每日步行上限"]["detail"])
        self.assertEqual(out["独立午间休息"]["tone"],"supported")
        self.assertIn("45 分钟",out["独立午间休息"]["primary"])
        self.assertEqual(out["每日活动时长"]["tone"],"supported")
        self.assertIn("最长 7小时 / 上限 7小时",out["每日活动时长"]["primary"])
        self.assertIn("最长累计",out["每日活动时长"]["detail"])
        self.assertEqual(out["住宿品质"]["tone"],"limited")
        self.assertIn("0 / 1 家酒店有独立来源",out["住宿品质"]["primary"])
        self.assertNotIn("已按公开来源核对明确数字硬要求",out["住宿品质"]["detail"])
        offline=now.carry_on_html(r,include_photos=False)
        self.assertIn('id="fit"',offline)
        self.assertIn("你的要求，如何落实",offline)
        self.assertIn("预算参考余量",offline)
        self.assertIn("未列不等于满足",offline)
        self.assertFalse(fit.build(dict(r,draft=True))["available"])
        self.assertFalse(fit.build(dict(r,release_checked=False))["available"])
        r["constraints"]["visit_targets"].append({"name":"缺失地点"})
        self.assertFalse(fit.build(r)["available"])

    def test_hotel_source_rederived_and_forged_score_not_claimed(self):
        r=base();h=next(x for x in roadtrip_sources.HOTELS if x.get("clean") and x["year"]>=2024)
        store=hotel_fixture(h);hotel=next(x for x in r["itinerary"]["days"][0]["items"] if x["type"]=="hotel")
        hotel.update(store)
        r["constraints"].update(city=h["city"],origin=h["city"],hotel_requirements=f'卫生评分至少{h["clean"]}分，2024年以来开业')
        self.assertFalse(journal.release_problems(r),journal.release_problems(r))
        row=next(x for x in fit.build(r)["rows"] if x["label"]=="住宿品质")
        self.assertEqual(row["primary"],"1 / 1 家酒店有独立来源")
        self.assertIn(f'最低 {h["clean"]:.1f}/5',row["detail"])
        self.assertIn("已按公开来源核对明确数字硬要求",row["detail"])
        self.assertEqual(row["links"][0]["url"],h["url"])
        hotel["hotel_quality_evidence"]["cleanliness_5"]=0.1
        self.assertFalse(fit.build(r)["available"])
        r["constraints"]["hotel_requirements"]="优先干净"
        row=next(x for x in fit.build(r)["rows"] if x["label"]=="住宿品质")
        self.assertEqual(row["tone"],"limited")
        self.assertNotIn("0.1/5",row["detail"])

    def test_streamlit_cover_folds_evidence_card_and_explains_no_free_cash(self):
        from streamlit.testing.v1 import AppTest
        src="""import app
from unittest.mock import patch
from test_verified_swap import base
r=base()
with patch("travel_agent.pdf_export.editorial_feature",return_value=None):
    app.render_dashboard(r,r["itinerary"],r["itinerary"]["days"])
"""
        a=AppTest.from_string(src,default_timeout=15).run()
        self.assertFalse(a.exception,[x.value for x in a.exception])
        self.assertIn("你的要求，如何落实",[x.label for x in a.expander])
        shown=" ".join(str(x.value) for x in a.markdown)
        self.assertIn("预算参考余量",shown)
        self.assertIn("实际预订和现场差价仍可能占用",shown)
