from copy import deepcopy
from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import os
from travel_agent import weather_refresh,tools,wind_execution
from test_execution import released
from test_first_use_wind import companion


def prepared():
    r=released();r['constraints'].update(coordinate_system='GCJ-02')
    for di,d in enumerate(r['itinerary']['days']):
        for i,x in enumerate(d['items']):
            if x['type'] in ('attraction','hotel','food'):
                x.update(coordinate_system='GCJ-02',query_city='梅州市',lng=116.11+i*.001,lat=24.30+i*.001)
    return r

NOW=datetime(2027,1,1,16,30,tzinfo=timezone.utc)

def response(date='2027-01-06',zone='Asia/Shanghai',**kw):return {'success':True,'timezone':zone,'timezone_reported':True,'days':[dict(date=date,min_temp=5,max_temp=12,rain_prob=0,weathercode=3,**kw)]}

class OnDemandWeather(TestCase):
    def test_actual_point_conversion_local_date_and_plan_unchanged(self):
        r=prepared();original=deepcopy(r);calls=[]
        def fetch(lng,lat,days,**kw):calls.append((lng,lat,days,kw));return response()
        q=weather_refresh.refresh(r,1,fetch=fetch,now=NOW)
        self.assertEqual(r,original);self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][2:],(5,{'timezone_name':'Asia/Shanghai'}));self.assertNotEqual(calls[0][:2],(116.11,24.30))
        p=q['points'][0];self.assertEqual(p['date'],'2027-01-06');self.assertEqual(p['local_today'],'2027-01-02');self.assertEqual(p['phenomenon'],'阴');self.assertEqual(p['precip_probability_max'],0);self.assertGreaterEqual(len(p['covered']),2)
        self.assertIn('不确定具体游览时刻',p['message']);self.assertEqual(q['source_url'],'https://open-meteo.com/en/docs')

    def test_far_past_missing_timezone_or_date_are_not_sunny(self):
        r=prepared()
        with patch('travel_agent.tools.get_weather') as fetch:
            q=weather_refresh.refresh(r,1,now=datetime(2026,12,1,tzinfo=timezone.utc));self.assertEqual(q['points'][0]['status'],'out_of_range');self.assertNotIn('query_time',q['points'][0]);fetch.assert_not_called()
            q=weather_refresh.refresh(r,1,now=datetime(2027,1,9,tzinfo=timezone.utc));self.assertEqual(q['points'][0]['status'],'past');fetch.assert_not_called()
        for data in [response(date='2027-01-05'),response(zone='Asia/Urumqi'),{**response(),'timezone_reported':False},{'success':False}]:
            p=weather_refresh.refresh(r,1,fetch=lambda *a,**kw:data,now=NOW)['points'][0];self.assertEqual(p['status'],'unavailable');self.assertNotIn('phenomenon',p)
        with self.assertRaises(weather_refresh.WeatherIssue):weather_refresh.refresh({**r,'release_checked':False},1,now=NOW)

    def test_separate_areas_and_no_warning_claim(self):
        r=prepared();attrs=[x for x in r['itinerary']['days'][0]['items'] if x['type']=='attraction'];attrs[-1].update(query_city='广州市',lng=113.26,lat=23.12)
        data=response();data['days'][0].update(weathercode=95,rain_prob=80)
        calls=[]
        def fetch(*args,**kw):calls.append(args);return data
        q=weather_refresh.refresh(r,1,fetch=fetch,now=NOW);self.assertEqual(len(calls),2)
        for point in q['points']:
            self.assertEqual(point['phenomenon'],'雷暴');self.assertIn('不是官方预警',point['message']);self.assertIn('不代表道路关闭',point['message'])

    def test_companion_api_exact_source_and_opt_in(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);env=patch.dict(os.environ,{'TRAVEL_AGENT_DATA':tmp.name});env.start();self.addCleanup(env.stop)
        ref=wind_execution.archive(prepared());wind=companion()
        with patch('travel_agent.weather_refresh.refresh',return_value={'day':1}) as refresh:
            self.assertIn('error',wind.handle('weather_refresh',{'reference':{**ref,'fingerprint':'0'*64},'day':1}));refresh.assert_not_called()
            self.assertEqual(wind.handle('weather_refresh',{'reference':ref,'day':1}),{'day':1});refresh.assert_called_once()

    def test_forced_timezone_parameter_and_unknown_source(self):
        payload={'daily':{'time':['2027-01-06'],'weathercode':[3],'temperature_2m_min':[-5]}}
        with patch('travel_agent.tools._get_json',return_value=payload) as get:
            q=tools.get_weather(116,24,5,timezone_name='Asia/Shanghai')
            self.assertEqual(get.call_args.args[1]['timezone'],'Asia/Shanghai');self.assertFalse(q['timezone_reported'])
        r=prepared();data={'success':True,'timezone':'Asia/Shanghai','timezone_reported':True,'days':[{'date':'2027-01-06','min_temp':-5,'max_temp':None,'rain_prob':None,'weathercode':None}]}
        p=weather_refresh.refresh(r,1,fetch=lambda *a,**kw:data,now=NOW)['points'][0]
        self.assertEqual(p['status'],'forecast');self.assertIsNone(p['phenomenon']);self.assertIsNone(p['precip_probability_max']);self.assertIn('保暖',' '.join(p['suggestions']))

    def test_streamlit_no_automatic_forecast(self):
        from streamlit.testing.v1 import AppTest
        r=prepared();script="import streamlit as st\nfrom travel_agent import weather_refresh_ui\nweather_refresh_ui.render(st.session_state['result'],1)";app=AppTest.from_string(script,default_timeout=20);app.session_state['result']=r
        q=weather_refresh.refresh(r,1,fetch=lambda *a,**kw:response(),now=NOW)
        with patch('travel_agent.weather_refresh.refresh',return_value=q) as refresh:
            app.run();self.assertFalse(app.exception);refresh.assert_not_called()
            app.button[0].click().run();self.assertFalse(app.exception);refresh.assert_called_once();self.assertEqual(app.session_state['result'],r)
            app.run();refresh.assert_called_once()
