"""Explicit live planning regression, opt-in (uses configured real map/model services).

python tools/verify_active_schedule_live.py meizhou
python tools/verify_active_schedule_live.py urumqi
"""
from __future__ import annotations
import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
import app
from travel_agent import active_schedule, journal, validator


def condition(case):
    if case=="meizhou":
        d=(date.today()+timedelta(days=5)).isoformat()
        request=f"{d}在梅州市内旅行2天，2人，总预算2500元，住一晚安静干净酒店，中国客家博物馆必去，单日步行最多3公里，中午休息至少45分钟，每天活动不超过7小时。"
        city,budget,hotel,style,must="梅州市",2500,"干净、安静","安静休息","中国客家博物馆"
    else:
        d=(date.today()+timedelta(days=6)).isoformat()
        request=f"{d}起在乌鲁木齐市内旅行2天，2人住一间房，总预算3200元，新疆维吾尔自治区博物馆必去，酒店干净、禁烟、交通方便。轻松慢游，单日步行最多3公里，中午独立休息至少45分钟，每天活动不超过7小时。"
        city,budget,hotel,style,must="乌鲁木齐市",3200,"干净、禁烟","交通方便","新疆维吾尔自治区博物馆"
        if case=="urumqi-focused":
            request+=" 每日只安排一个主要景点，午饭晚饭和午休照常，留充分接驳时间。"
    return request,dict(city=city,origin=city,local_only=True,days=2,people=2,rooms=1,budget=budget,
                        budget_custom=True,confirmed=True,start_date=d,pace="轻松慢游",transport_mode="high_speed",
                        transport_priority="少折腾",max_walk_km=3,min_rest_minutes=45,max_daily_hours=7,
                        must_do=must,food_style="本地特色",hotel_style=style,hotel_requirements=hotel)


def main(case,tag=""):
    request,payload=condition(case)
    stem=case+("-"+tag if tag else "")
    job=app._PlanJob(request,payload)
    original_trace=job.on_trace
    def trace(entry):
        original_trace(entry)
        line=str(entry.get("line") or "")
        if "活动上限" in line or "活动时长未能修复" in line or "步行硬上限" in line:
            print(line,flush=True)
    job.on_trace=trace
    job.start()
    while not job.finished.wait(15):
        print(job.live,flush=True)
    out=ROOT/"results"
    out.mkdir(exist_ok=True)
    if job.error:
        if job.result:
            # Explicitly diagnostic, never treat a refused draft as a publishable trip.
            (out/f"strict-active-{stem}-refused.json").write_text(json.dumps(job.result,ensure_ascii=False,default=str),encoding="utf-8")
        raise job.error
    r=job.result
    assert r["status"]=="ok" and r.get("release_checked") and not journal.release_problems(r)
    assert not r.get("issues")
    assert r["constraints"]["max_daily_hours"]==7 and r["constraints"]["max_walk_km"]==3
    assert r["constraints"]["min_rest_minutes"]==45
    details=[]
    for i,d in enumerate(r["itinerary"]["days"]):
        assert not active_schedule.audit_day(d,r["constraints"],i,2)
        times=[(validator.parse_hm(x.get("start")),validator.parse_hm(x.get("end"))) for x in d["items"] if x["type"] in active_schedule.ACTIVE]
        span=max(b for _,b in times)-min(a for a,_ in times)
        assert span<=420
        rest=max(min(validator.parse_hm(x["end"]),870)-max(validator.parse_hm(x["start"]),690)
                 for x in d["items"] if x["type"]=="rest")
        assert rest>=45
        details.append(dict(day=d["date"],span_minutes=span,independent_rest_minutes=rest,
                            rows=[(x.get("name"),x.get("start"),x.get("end"),x.get("route_minutes"),x.get("cost")) for x in d["items"]]))
    (out/f"strict-active-{stem}-accepted.json").write_text(json.dumps(r,ensure_ascii=False,default=str),encoding="utf-8")
    print(json.dumps(dict(status=r["status"],map_only_plan=r.get("map_only_plan"),release_checked=r["release_checked"],
                          budget=r["budget"]["total"],cap=r["constraints"]["budget"],map_sources=r.get("map_sources"),
                          issues=r["issues"],details=details,
                          repaired_trace=[x.get("line") for x in r.get("trace") or [] if "活动上限" in str(x.get("line"))]),ensure_ascii=False,indent=2))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",choices=["meizhou","urumqi","urumqi-focused"])
    parser.add_argument("--tag",default="",help="Optional safe run label to distinguish repeated actual tests")
    args=parser.parse_args()
    if args.tag and (not args.tag.isascii() or not args.tag.replace("-","").isalnum()):
        parser.error("tag must be ASCII letters, numbers or hyphens")
    main(args.case,args.tag)
