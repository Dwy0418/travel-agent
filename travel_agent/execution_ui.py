"""Streamlit controls for a confirmed traveler's actual-progress adjustment."""
from datetime import date,time

import streamlit as st

from . import execution, revisions, visit_progress


def render(result, day_no, picked, commit, undo):
    if not result.get("release_checked"):
        st.caption("实际进度重排仅用于正式放行的真实行程；示例或草稿不会被当作可执行订单。")
        return
    try:finished={x['index'] for x in visit_progress.active(result) if x['day']==day_no}
    except revisions.Conflict as exc:st.warning(str(exc));return
    rows=execution.options(result,day_no)
    all_rows=rows;rows=[(i,x) for i,x in rows if i not in finished]
    if not rows:
        st.caption("当前日期的所有安排已自行标记完成。")
        return
    s=st.session_state
    with st.expander("行中调整 · 提前或延误",expanded=True):
        st.caption("告诉随风你实际到哪了。保留已完成、原路线、必去地点、入住与固定班次，先预览后采用。原地图接驳和公开营业时段是参考，不是实时路况或预约确认。")
        selected_date=revisions.day_of(result["itinerary"],day_no).get("date")
        if selected_date!=date.today().isoformat():
            st.caption("所选日期不是今天，可预演调整；采用后才会更新该日计划。")
        a,b=st.columns([2,1])
        by_index=dict(rows)
        if s.get(f"execution_first_{day_no}") not in by_index:s.pop(f"execution_first_{day_no}",None)
        idx=a.selectbox("第一个还没完成的安排",list(by_index),
            format_func=lambda i:f"{by_index[i].get('start','')}  {by_index[i].get('name','')}",
            key=f"execution_first_{day_no}")
        ready=b.time_input("最早可开始 / 出发",value=picked if isinstance(picked,time) else time(9,0),step=60,
                           key=f"execution_ready_{day_no}")
        previous=[i for i,_ in all_rows if i<idx and i not in finished]
        confirmed=not previous or st.checkbox("我确认前面的事项均已完成或必须保持原安排",key=f"execution_prefix_{day_no}_{idx}")
        route=by_index[idx].get("route") or {}
        depart=False
        if route.get("from") and route.get("provider"):
            depart=st.radio("你现在的位置",["已到达所选地点",f"仍在原接驳起点：{route['from']}"],
                             horizontal=True,key=f"execution_location_{day_no}_{idx}").startswith("仍在")
        early=st.checkbox("有空档时尽量提前后续活动（不缩短游览，不延后任何事项）",key=f"execution_early_{day_no}",value=False)
        trim=st.checkbox("必要时允许缩短非必去景点（不少于 60 分钟）",key=f"execution_trim_{day_no}",value=False,disabled=early) and not early
        ready_text=ready.strftime("%H:%M")
        ident=(day_no,idx,ready_text,depart,trim,early)
        proposed=s.get("_execution_preview")
        if proposed and (proposed["fingerprint"]!=execution.fingerprint(result) or proposed.get("inputs")!=ident or not confirmed):
            s.pop("_execution_preview",None);proposed=None
        primary,back=st.columns([2,1])
        if primary.button("预览剩余行程",key=f"execution_preview_{day_no}",disabled=not confirmed,width="stretch",type="primary"):
            s.pop("_execution_preview",None);proposed=None
            try:
                proposed=execution.preview(result,day_no,idx,ready_text,from_previous=depart,allow_shorten=trim,prefer_early=early)
                proposed.pop("result",None)
                proposed["inputs"]=ident;s["_execution_preview"]=proposed
            except revisions.Conflict as exc:st.warning(str(exc))
        if s.get("_undo") and back.button("撤销上一步",key=f"execution_undo_{day_no}",width="stretch"):
            undo();st.rerun()
        if proposed:
            changes=proposed["changes"]
            if not changes:
                st.success("没有可安全提前的事项，保留原时间轴。" if early else "原来的空档足够，时间轴无需修改。")
            else:
                st.success(f"可行方案 · {len(changes)} 项时间变化 · 费用不变")
                st.caption(f"前序 {proposed['preserved']} 项保持；所有必去地点及固定入住/预约/返程不变。")
                for change in changes:
                    name,old,new=st.columns([2.2,1,1])
                    name.write(change["name"])
                    old.caption(change["old"])
                    new.markdown(f"**{change['new']}**")
                    if change["shortened"]:
                        name.caption(f"可选停留缩短 {change['shortened']} 分钟")
                yes,no=st.columns(2)
                if yes.button("采用这份时间轴",key=f"execution_apply_{day_no}",width="stretch",type="primary"):
                    try:new_result=execution.apply(result,proposed)
                    except revisions.Conflict as exc:st.warning(str(exc))
                    else:
                        commit(new_result,f"第 {day_no} 天已按实际进度调整 {len(changes)} 项时间，地点、费用、固定安排不变；可撤销。")
                        st.rerun()
                if no.button("保留原安排",key=f"execution_cancel_{day_no}",width="stretch"):
                    s.pop("_execution_preview",None);st.rerun()
