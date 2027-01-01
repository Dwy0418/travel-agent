"""Explicit skip preview for the exact released Streamlit departure/day."""
import streamlit as st
from . import verified_skip,execution,revisions,validator,visit_progress

def render(result,day_no,index,commit):
    if not result.get('release_checked'):return
    day=revisions.day_of(result['itinerary'],day_no);items=day['items']
    if not 0<=index<len(items):return
    x=items[index]
    if x.get('type')!='attraction' or x.get('cost_basis')!='free' or x.get('needs_booking') or validator.required_place(x,result['constraints']) or revisions.fixed(x):return
    try:
        if visit_progress.completed(result,day_no,index):return
    except revisions.Conflict:return
    fp=execution.fingerprint(result);key=(fp,day_no,index);scope=f'{fp[:16]}_{day_no}_{index}'
    if not st.checkbox('取消这处可选免费景点（先核对实际接驳）',key='skip_enable_'+scope):return
    st.caption('保留其他安排和原预算上限；不假设旧车费退回，不自动缩短其他停留。')
    choice=st.radio('直达交通方式',['same','walking'],format_func=lambda v:'沿用原下一站接驳' if v=='same' else '明确选择步行',horizontal=True,key='skip_mode_'+scope)
    confirmed=st.checkbox('确认未游览、无需退票且可从原上一站出发，前序安排已完成或保留',key='skip_confirm_'+scope)
    cap=st.checkbox('总参考费用不增加',key='skip_cap_'+scope)
    args=(key,choice,cap);state=st.session_state.get('_skip_preview') or {}
    if st.button('预览取消与新实测接驳',key='skip_preview_'+scope,disabled=not confirmed,width='stretch'):
        try:
            with st.spinner('测量前后地点的实际接驳…'):q=verified_skip.preview(result,day_no,index,choice=choice,budget_locked=cap,confirm_progress=confirmed)
        except revisions.Conflict as exc:st.warning(str(exc));st.session_state.pop('_skip_preview',None);return
        state={'inputs':args,'proposal':q};st.session_state['_skip_preview']=state
    q=state.get('proposal') if state.get('inputs')==args else None
    if not q:return
    s=q['summary'];leg=s['route']
    st.success(f"已验可取消「{s['name']}」· 原游览 {s['old_slot']}，其他时刻不动")
    st.write(f"{s['from']} → {s['to']} · {leg['minutes']} 分钟 / {leg['distance_m']/1000:.2f} 公里（{leg['provider']} 地图参考）")
    st.caption(f"前序安排保留至 {s['earliest_depart']}；最迟建议 {s['latest_depart']} 出发，下一站仍 {s['next_start']}。空档自行安排，不自动新增地点。")
    st.caption(f"全程参考 ¥{s['total']:g}，变化 {s['delta']:+g} 元；原交通预算不扣减，新预留非付款或退款。")
    yes,no=st.columns(2)
    if yes.button('确认取消并保留原件',key='skip_apply_'+scope,disabled=not confirmed,width='stretch'):
        try:new=verified_skip.apply(result,q,confirm_progress=True)
        except revisions.Conflict as exc:st.warning(str(exc))
        else:
            if commit(new,f"已取消可选景点「{s['name']}」，实测直达 {leg['minutes']} 分钟，其他安排不变；原件可撤销恢复。") is not False:st.session_state.pop('_skip_preview',None);st.rerun()
    if no.button('保留原计划',key='skip_decline_'+scope,width='stretch'):
        st.session_state.pop('_skip_preview',None);st.rerun()
