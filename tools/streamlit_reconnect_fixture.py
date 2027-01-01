"""Real app UI with a strictly synthetic local fixture. Never used in deployment."""
import sys,hashlib
from pathlib import Path
from datetime import date,timedelta
from unittest.mock import patch
import streamlit as st
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app
from test_streamlit_reconnect import FixtureStreamlitJob
from travel_agent import journal

# Any service request during this fixture is a bug; the job is synthetic.
with patch('requests.sessions.Session.request',side_effect=AssertionError('No external requests in Streamlit fixture')),\
     patch.object(app.config,'require_keys',return_value=False),\
     patch.object(app.config,'draft_only',return_value=False),\
     patch.object(app,'_PlanJob',FixtureStreamlitJob):
    app.apply_pending_constraints()
    app._restore_local_plan()
    st.caption("合成测试任务启动数: "+str(FixtureStreamlitJob.launches))
    st.caption("页面标记: "+hashlib.sha256(app._plan_owner().encode()).hexdigest()[:10])
    task=st.session_state.get('_agent_job')
    if task:
        app._render_plan_job(task)
        st.stop()
    if st.session_state.get('result'):
        st.success("合成正式行程已恢复: "+journal.edition_id(st.session_state['result']))
    if st.session_state.get('_form_hint'):st.info(st.session_state['_form_hint'])
    if st.session_state.get('f_city'):st.caption('保留测试目的地: '+str(st.session_state['f_city']))
    if st.button('开始合成规划',key='fixture_start'):
        st.session_state.pop('result',None)
        payload=dict(city='梅州',origin='梅州',local_only=True,days=2,people=2,rooms=1,budget=3000,
                     start_date=str(date.today()+timedelta(days=10)),request='梅州当地合成测试',idea='合成测试')
        if app._start_plan(payload['request'],payload):st.rerun()
