from copy import deepcopy
from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import patch
from travel_agent import calendar_export


def fixture(city='北京市',origin='北京市',day='2027-01-07',items=None,legs=None):
    """Synthetic time-zone test data; no actual flight/booking claim."""
    rows=items if items is not None else [dict(name='美术馆',type='attraction',start='10:00',end='12:00'),dict(name='行程交通费用预算',type='transport',cost=200),dict(name='午餐',type='food',start='12:15',end='13:00')]
    return {'constraints':{'city':city,'origin':origin,'start_date':day,'people':2,'budget':800},'itinerary':{'days':[{'day':1,'date':day,'items':rows}],'long_haul':{'legs':legs or []}}}


def uids(b):return [line for line in b.splitlines() if line.startswith(b'UID:')]


class CalendarExport(TestCase):
    def test_utc_stable_version_and_no_accounting_events(self):
        r=fixture();before=deepcopy(r);a=calendar_export.build(r);b=calendar_export.build(r)
        self.assertEqual(uids(a),uids(b));self.assertEqual(r,before)
        self.assertEqual(a.count(b'BEGIN:VEVENT'),2);self.assertIn(b'DTSTART:20270107T020000Z',a);self.assertIn(b'DTEND:20270107T040000Z',a)
        self.assertNotIn('行程交通费用预算'.encode(),a);self.assertIn(b'STATUS:TENTATIVE',a);self.assertIn(b'TRANSP:TRANSPARENT',a);self.assertNotIn(b'BEGIN:VALARM',a)
        self.assertTrue(all(len(line)<=75 for line in a.splitlines()))
        changed=deepcopy(r);changed['itinerary']['days'][0]['items'][0]['name']='博物院';self.assertTrue(set(uids(a)).isdisjoint(uids(calendar_export.build(changed))))
        changed=deepcopy(r);changed['itinerary']['days'][0]['items'][0]['start']='10:15';self.assertTrue(set(uids(a)).isdisjoint(uids(calendar_export.build(changed))))
        r['itinerary']['_preparation_checked']={'test':True};self.assertEqual(uids(a),uids(calendar_export.build(r)))

    def test_cross_timezone_explicit_and_duration_unique_arrival(self):
        item=dict(name='测试往返交通',type='transport',long_haul='outbound',start='20:00',end='17:00',arrival_date='2027-01-07') # Tokyo to New York, date unchanged locally
        r=fixture('纽约','东京',items=[item],legs=[dict(direction='outbound',arrival_date='2027-01-07',departure_time='20:00',arrival_time='17:00')]);ics=calendar_export.build(r)
        self.assertIn(b'DTSTART:20270107T110000Z',ics);self.assertIn(b'DTEND:20270107T220000Z',ics)
        r['itinerary']['long_haul']['legs']=[]
        with self.assertRaisesRegex(calendar_export.CalendarError,'班次来源'):calendar_export.build(r)
        item.pop('arrival_date');r['itinerary']['long_haul']['legs']=[dict(direction='outbound',duration_min=660,departure_time='20:00',arrival_time='17:00')]
        self.assertEqual(uids(ics),uids(calendar_export.build(r)))
        r['itinerary']['long_haul']['legs']=[]
        with self.assertRaisesRegex(calendar_export.CalendarError,'跨日或跨时区缺少'):calendar_export.build(r)
        item.update(start='23:00',end='03:00',arrival_date='2027-01-08');r=fixture('上海市','北京市',items=[item],legs=[dict(direction='outbound',arrival_date='2027-01-08',departure_time='23:00',arrival_time='03:00')]);ics=calendar_export.build(r)
        self.assertIn(b'DTSTART:20270107T150000Z',ics);self.assertIn(b'DTEND:20270107T190000Z',ics)
        item.pop('arrival_date');r['itinerary']['long_haul']['legs']=[dict(direction='outbound',duration_min=240,departure_time='23:00',arrival_time='03:00')];self.assertIn(b'DTEND:20270107T190000Z',calendar_export.build(r))

    def test_unknown_zone_reference_dst_and_invalid_time_refuse(self):
        with self.assertRaisesRegex(calendar_export.CalendarError,'时区'):calendar_export.build(fixture('未识别城市'))
        r=fixture();r['itinerary']['long_haul']['future_reference']=True
        with self.assertRaisesRegex(calendar_export.CalendarError,'参考日期'):calendar_export.build(r)
        r=fixture('纽约','纽约','2027-11-07',[dict(name='DST测试',type='attraction',start='01:30',end='02:30')]);
        with self.assertRaisesRegex(calendar_export.CalendarError,'夏令时'):calendar_export.build(r)
        r=fixture(items=[dict(name='未确认航班',type='transport',long_haul='outbound')])
        with self.assertRaisesRegex(calendar_export.CalendarError,'完整明确'):calendar_export.build(r)
        r=fixture();r['itinerary']['days'][0]['items'][0]['end']=''
        with self.assertRaisesRegex(calendar_export.CalendarError,'完整明确'):calendar_export.build(r)
        r=fixture();r['itinerary']['days'][0]['items'][2]['start']='11:30'
        with self.assertRaisesRegex(calendar_export.CalendarError,'重叠'):calendar_export.build(r)


def booking_fixture():
    # Synthetic plan with exact public-policy identity, not an actual booking.
    items=[
      dict(name="去程：深圳→北京（高铁）",type="transport",long_haul="outbound",long_haul_mode="high_speed",transport="high_speed",start="07:00",end="08:00",cost=100,cost_basis="confirmed"),
      dict(name="故宫博物院",type="attraction",address="景山前街4号",lng=116.394,lat=39.918,start="09:00",end="10:00",cost=60,cost_basis="confirmed"),
      dict(name="故宫博物院",type="attraction",address="景山前街4号",lng=116.394,lat=39.918,start="10:15",end="11:00",cost=60,cost_basis="confirmed"),
      dict(name="返程：北京→深圳（高铁）",type="transport",long_haul="inbound",long_haul_mode="high_speed",transport="high_speed",start="15:00",end="16:00",cost=100,cost_basis="confirmed")]
    r=fixture("北京市","深圳市","2027-09-05",items=items)
    r["release_checked"]=True;r["status"]="ok";r["_local_id"]="calendar-booking-fixture";r["itinerary"]["long_haul"]["mode"]="high_speed"
    return r


class PreparationCalendar(TestCase):
    def test_reference_calendar_time_zone_all_day_alarm_once_per_window(self):
        from travel_agent import preparation
        r=booking_fixture();before=deepcopy(r)
        now=datetime(2027,8,1,tzinfo=timezone.utc)
        with patch("travel_agent.journal.release_problems",return_value=[]):
            a=calendar_export.build_preparation_reminders(r,now=now)
            b=calendar_export.build_preparation_reminders(r,now=datetime(2027,8,2,tzinfo=timezone.utc))
            self.assertEqual(uids(a),uids(b))
            self.assertEqual(r,before)
            self.assertEqual(a.count(b"BEGIN:VEVENT"),2)
            self.assertIn(b"DTSTART;VALUE=DATE:20270822",a)
            self.assertIn(b"DTEND;VALUE=DATE:20270823",a)
            self.assertIn(b"DTSTART:20270829T120000Z",a)
            self.assertEqual(a.count(b"BEGIN:VALARM"),1)
            self.assertIn(b"TRIGGER:-PT15M",a)
            self.assertTrue(all(len(line)<=75 for line in a.splitlines()))
            self.assertTrue(a.endswith(b"END:VCALENDAR\r\n"))
            self.assertIn(b"METHOD:PUBLISH",a);self.assertNotIn(b"ATTENDEE",a);self.assertNotIn(b"ORGANIZER",a)
            changed=deepcopy(r);changed["constraints"]["budget"]=9999
            self.assertEqual(uids(a),uids(calendar_export.build_preparation_reminders(changed,now=now)))
            tasks=preparation.build(r)["tasks"]
            done=[t for t in tasks if (t.get("booking_window") or {}).get("label")=="12306"]
            self.assertEqual(len(done),2)
            for t in done:preparation.mark(r,t["id"],True)
            c=calendar_export.build_preparation_reminders(r,now=now)
            self.assertEqual(c.count(b"BEGIN:VEVENT"),1);self.assertNotIn(b"DTSTART;VALUE=DATE",c)
            self.assertEqual(uids(c),[x for x in uids(a) if x in uids(c)])
            self.assertNotIn("已自行确认".encode(),c)
            late=calendar_export.build_preparation_reminders(r,now=datetime(2027,8,29,11,50,tzinfo=timezone.utc))
            self.assertIn(b"DTSTART:20270829T120000Z",late);self.assertNotIn(b"BEGIN:VALARM",late)
            with self.assertRaisesRegex(calendar_export.CalendarError,"没有尚未确认"):
                calendar_export.build_preparation_reminders(r,now=datetime(2027,8,29,12,1,tzinfo=timezone.utc))

    def test_reject_unreleased_assumed_date_unknown_and_closed_windows(self):
        r=booking_fixture();now=datetime(2027,8,1,tzinfo=timezone.utc)
        with patch("travel_agent.journal.release_problems",return_value=[]):
            for flag in ("draft","example"):
                v=deepcopy(r);v[flag]=True
                with self.assertRaisesRegex(calendar_export.CalendarError,"正式校验"):
                    calendar_export.build_preparation_reminders(v,now=now)
            for flag in ("reference_date","future_reference"):
                v=deepcopy(r);v["constraints"][flag]=True
                with self.assertRaisesRegex(calendar_export.CalendarError,"参考日期"):
                    calendar_export.build_preparation_reminders(v,now=now)
            v=deepcopy(r);v["itinerary"]["long_haul"]["future_reference"]=True
            with self.assertRaisesRegex(calendar_export.CalendarError,"参考日期"):
                calendar_export.build_preparation_reminders(v,now=now)
            v=deepcopy(r);v["release_checked"]=False
            with self.assertRaisesRegex(calendar_export.CalendarError,"正式校验"):
                calendar_export.build_preparation_reminders(v,now=now)
            v=deepcopy(r);v["itinerary"]["days"][0]["items"]=[dict(name="未证实景区",type="attraction",start="09:00",end="10:00",needs_booking=True,cost=20,cost_basis="confirmed")]
            with self.assertRaisesRegex(calendar_export.CalendarError,"没有尚未确认"):
                calendar_export.build_preparation_reminders(v,now=now)
            with self.assertRaisesRegex(calendar_export.CalendarError,"时区"):
                calendar_export.build_preparation_reminders(r,now=datetime(2027,8,1))


    def test_streamlit_preparation_calendar_download_display(self):
        from streamlit.testing.v1 import AppTest
        from tempfile import TemporaryDirectory
        import os
        src = """import app
from datetime import date,timedelta
from unittest.mock import patch
from test_calendar_export import booking_fixture
r=booking_fixture()
target=(date.today()+timedelta(days=40)).isoformat()
r["constraints"]["start_date"]=target
r["itinerary"]["days"][0]["date"]=target
with patch("travel_agent.journal.release_problems",return_value=[]):
    app.render_preparation(r)
"""
        with TemporaryDirectory() as temp,patch.dict(os.environ,{"TRAVEL_AGENT_DATA":temp}):
            a=AppTest.from_string(src,default_timeout=15).run()
            self.assertFalse(a.exception,[x.value for x in a.exception])
            self.assertTrue(any(x.proto.label=="下载预约参考提醒（.ics）" for x in a.get("download_button")))
            self.assertTrue(any("不代表0点起售" in str(x.value) for x in a.caption))
