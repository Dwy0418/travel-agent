"""Concise accessibility evidence preflight; never presents a released guide."""
import streamlit as st

from . import accessibility_evidence as evidence


def render(constraints):
    report=evidence.checklist(constraints)
    with st.container(border=True,key="accessibility_preflight"):
        st.markdown("#### 无障碍出行 · 官方资料核对")
        st.warning("尚缺全链可达性证明，不能交付可直接执行的行程。下列是已查的部分资料与下一步核对事项，不是已预约、已选定的路线或房型。")
        st.caption("资料查阅："+report["checked_at"]+" · 非出行日设施核验 · 官方服务如需验证材料，请仅在对应平台办理；随风不收集病史、身份或证明材料。")
        last=None
        for row in report["rows"]:
            if row["chain"]!=last:
                st.markdown("**"+row["chain"]+"**");last=row["chain"]
            st.markdown(f"{row['name']} · {row['status']}")
            if row["matched"]!="未验证":st.caption(row["matched"])
            for text in row["known"]:st.write("公开资料："+text)
            for text in row["ask"]:st.caption("下一步："+text)
            if row["contact"]:st.caption("官方联系："+row["contact"])
            if row["sources"]:
                st.markdown(" · ".join(f"[{s['title']}]({s['url']})（{s['published']}）" for s in row["sources"]))
        st.download_button("下载证据核对表（非正式行程）",data=evidence.markdown(report).encode("utf-8"),
                           file_name="随风-无障碍资料核对表.md",mime="text/markdown",
                           key="accessibility_checklist_download",on_click="ignore",width="stretch")
