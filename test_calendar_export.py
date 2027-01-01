from copy import deepcopy
from unittest import TestCase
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
