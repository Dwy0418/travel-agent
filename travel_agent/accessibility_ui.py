"""Concise accessibility evidence preflight; never presents a released guide."""
import streamlit as st

from . import accessibility_evidence as evidence


def render(constraints):
    with st.container(border=True,key="accessibility_preflight"):
        st.markdown("#### 无障碍出行 · 官方资料核对")
        choices=st.multiselect("本次我想重点核对（可选）",options=list(evidence.FOCUS),
                               format_func=lambda key:evidence.FOCUS[key][0],
                               key="accessibility_focus_choices",
                               help="只用于此页核对表，不保存为常用偏好，不发送给模型；无需填写病史或设备资料。")
        report=evidence.checklist({**constraints,"accessibility_needs":choices})
        st.warning("尚缺全链可达性证明，不能交付可直接执行的行程。下列是已查的部分资料与下一步核对事项，不是已预约、已选定的路线或房型。")
        st.caption("资料查阅："+report["checked_at"]+" · 非出行日设施核验 · 官方服务如需验证材料，请仅在对应平台办理；随风不收集病史、身份或证明材料。")
        if report["focus"]:
            st.markdown("**我的本次核对重点 · 以下仍需本人确认**")
            for item in report["focus"]:
                st.markdown(f"**{item['label']}**")
                if item["note"]:st.caption(item["note"])
                for action in item["actions"]:
                    st.write("□ "+action["chain"]+"："+action["ask"])
                    st.caption("相关资料线索（非该项证明）： "+"、".join(action["reference_names"]) if action["reference_names"] else "尚无对应资料；向实际服务方核对。")
            st.caption("所选重点仅在本机核对表中，下载后分享前请核对是否愿意公开。")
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
