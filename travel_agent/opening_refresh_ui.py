"""Explicit, source-isolated public opening reference in Streamlit."""
import streamlit as st
from . import opening_refresh,execution,revisions

def render(result,day_no,index):
    if not result.get('release_checked'):return
    items=revisions.day_of(result['itinerary'],day_no).get('items') or []
    if not 0<=index<len(items) or items[index].get('type')!='attraction':return
    fp=execution.fingerprint(result);key=(fp,day_no,index)
    state=st.session_state.get('_opening_refresh') or {}
    if st.button('刷新公开营业时段',key=f'opening_{fp[:18]}_{day_no}_{index}',width='stretch',help='主动查询当前已验地点地图条目，不确认临时闭馆、预约或余票。'):
        try:
            with st.spinner('核对原地点与当前公开条目…'):report=opening_refresh.refresh(result,day_no,index)
        except opening_refresh.OpeningIssue as exc:st.warning(str(exc));return
        state={'key':key,'report':report};st.session_state['_opening_refresh']=state
    r=state.get('report') if state.get('key')==key else None
    if not r:return
    labels={'matches':'常规时段匹配','conflict':'参考时段冲突','notice':'条目含关闭提示','future':'远期不作推断','past':'不回推历史实况'}
    st.markdown('**'+r['name']+' · '+labels.get(r['status'],'没有可靠的新时段')+'**')
    clock=r['queried_at'].replace("T"," ");timing="当地查询" if r["requested"] else "查看时刻（未请求地图）"
    st.caption(f"计划 {r['date']} {r['scheduled']} · {timing} {clock} · {r['date_context']}")
    a,b=st.columns(2)
    a.caption('原计划公开参考');a.write(r['original_hours'] or '未列时段')
    b.caption(r['provider'] or ('本次未取得地图来源' if r['requested'] else '本次未请求地图'));b.write(r['fresh_hours'] or ('本次未取得新时段' if r['requested'] else '未请求新时段'))
    if r['status'] in ('conflict','notice'):st.warning(r['message'])
    else:st.info(r['message'])
    if r['match_meters'] is not None:st.caption(f"同名/已知别名与点位匹配：距离原位置 {r['match_meters']:g} 米。")
    if r.get('map_attempts'):st.caption('地图来源尝试：'+' → '.join(x['provider']+('：有返回' if x['ok'] else '：无可用返回') for x in r['map_attempts']))
    if r['original_address']:st.write('原计划地图地址：'+r['original_address'])
    if r['fresh_address'] and r['fresh_address']!=r['original_address']:st.write('本次地图条目地址：'+r['fresh_address'])
    if r['official_address']:st.write('主管机关公开机构地址：'+r['official_address'])
    if r['address_note']:st.warning(r['address_note'])
    st.write(r['suggestion'])
    if r['booking_note']:st.caption(r['booking_note'])
    for label,k in [('原地点精确地图','map_url'),('机构地址来源（非参观开放时段）','official_location_url'),('场馆开放公告','opening_url'),('预约入口','booking_url'),('预约渠道声明','booking_source'),('地图条目网站','source_website')]:
        if r[k]:st.markdown(f"[{label} ↗]({r[k]})")
    st.caption(r['note'])
