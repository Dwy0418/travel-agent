"""Explicit one-transfer preview and commit, desktop planner."""
import streamlit as st
from . import verified_mode,execution,revisions,visit_progress,active_schedule,zh_labels

LABELS={"walking":"步行","driving":"驾车／打车参考","transit":"公共交通"}

def render(result,day_no,index,commit):
    if not result.get("release_checked"):return
    d=revisions.day_of(result["itinerary"],day_no);x=d["items"][index];rt=x.get("route") or {}
    if not active_schedule._venue(x) or rt.get("mode") not in verified_mode.MODES or x.get("locked") or x.get("reserved") or result["constraints"].get("local_self_drive"):return
    try:
        if visit_progress.completed(result,day_no,index):return
    except revisions.Conflict:return
    fp=execution.fingerprint(result);key=f'{fp[:16]}_{day_no}_{index}'
    if not st.checkbox("切换此站前的接驳方式（保留地点与时刻）",key="mode_enable_"+key):return
    st.caption("仅重新测量上一实际地点到本地点的接驳，不改任何停留、预约或住宿，也不代叫车、买票或假设退款。")
    mode=st.radio("新的接驳方式",[v for v in verified_mode.MODES if v!=rt["mode"]],format_func=lambda v:LABELS[v],key="mode_choice_"+key,horizontal=True)
    confirm=st.checkbox("确认还没有进行这段接驳，前序安排已完成或保留，能够从原上一站出发",key="mode_confirm_"+key)
    cap=st.checkbox("总参考费用不增加",key="mode_budget_"+key)
    args=(fp,day_no,index,mode,cap);cache=st.session_state.get("_mode_preview") or {}
    if st.button("测量新方式并预览",key="mode_preview_"+key,disabled=not confirm):
        try:
            with st.spinner("查询两个原地点的实测接驳…"):q=verified_mode.preview(result,day_no,index,mode,budget_locked=cap,confirm_progress=confirm)
        except revisions.Conflict as exc:st.warning(str(exc));st.session_state.pop("_mode_preview",None);return
        cache=dict(args=args,proposal=q);st.session_state["_mode_preview"]=cache
    q=cache.get("proposal") if cache.get("args")==args else None
    if not q:return
    s=q["summary"];leg=s["route"]
    st.success(f"{s['from_']} → {s['to']}：{LABELS[s['old_mode']]} {s['old_minutes']} 分钟 → {LABELS[leg['mode']]} {leg['minutes']} 分钟 / {leg['distance_m']/1000:.2f} 公里")
    if leg.get("summary"):st.text(leg["summary"]);st.caption(f"其中步行 {leg['walking_distance_m']/1000:.2f} 公里")
    st.caption(f"{leg['provider']} 地图参考 · 前序安排保留至 {s['earliest_depart']}，最迟建议 {s['latest_depart']} 出发，下一站仍 {s['next_start']}。非实时班次或安全保证。")
    st.caption(f"全程参考 ¥{s['total']:g}，变化 {s['delta']:+g} 元；旧交通预算不扣减，新预留非实付。")
    yes,no=st.columns(2)
    if yes.button("确认切换并保留原件",key="mode_apply_"+key,disabled=not confirm):
        try:new=verified_mode.apply(result,q,confirm_progress=True)
        except revisions.Conflict as exc:st.warning(str(exc))
        else:
            if commit(new,f"已切换「{s['to']}」之前的接驳为{LABELS[leg['mode']]}，与原安排时刻相容；原件可撤销。") is not False:st.session_state.pop("_mode_preview",None);st.rerun()
    if no.button("保留原计划",key="mode_decline_"+key):st.session_state.pop("_mode_preview",None);st.rerun()
