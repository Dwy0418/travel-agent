"""Shared visit completion controls; the user's own record only."""
import streamlit as st
from . import visit_progress,journal

def render(result,day_no):
    if not result.get('release_checked'):return
    with st.expander('我的行中进度 · 自行记录',expanded=False):
        st.caption('仅记录你明确完成的事项；不会按时钟或定位判断已到达，不会修改正式行程或默认分享。')
        try:q=visit_progress.read(result)
        except visit_progress.VisitError as exc:st.warning(str(exc));return
        if st.session_state.get('_visit_save_warning'):st.warning(st.session_state['_visit_save_warning'])
        rows=[x for x in q['stops'] if x['day']==day_no]
        st.write(f"当天 {sum(x['done'] for x in rows)} / {len(rows)} 项 · 全程 {q['completed']} / {q['total']} 项")
        ed=journal.edition_id(result)
        for row in rows:
            a,b=st.columns([3,1],vertical_alignment='center');a.write(f"{row['start']} · {row['name']}"+(' · 已完成' if row['done'] else ''))
            if b.button('撤销完成' if row['done'] else '标记完成',key=f"visit_{ed}_{row['id']}",width='stretch'):
                try:visit_progress.mark(result,row['id'],not row['done'])
                except visit_progress.VisitError as exc:st.warning(str(exc))
                else:
                    st.session_state.pop(f'execution_first_{day_no}',None);st.session_state.pop('_execution_preview',None);st.session_state.pop('_swap_preview',None);st.session_state.pop('_time_preview',None);st.rerun()
