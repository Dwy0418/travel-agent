"""可预览的单日调整与换站候选。草稿只属于发起请求的那份行程。"""

from html import escape

import streamlit as st

from . import adjust, reroute, revisions, tools


def render(result, commit):
    s = st.session_state
    days = result["itinerary"].get("days") or []
    numbers = [int(x["day"]) for x in days if x.get("day") and adjust.timed(x)]
    if not numbers:
        return
    if s.get("_changes_id") != result.get("_local_id"):
        for key in ("adjust_day", "adjust_phrase", "_time_preview", "_time_error"):
            s.pop(key, None)
        s["_changes_id"] = result.get("_local_id")
    with st.container(key="reroute", border=True):
        cols = st.columns([1, 4], vertical_alignment="center")
        number = cols[0].selectbox(
            "要调整的日期",
            numbers,
            format_func=lambda n: f"第 {n} 天",
            key="adjust_day",
            label_visibility="collapsed",
        )
        active = revisions.day_of(result["itinerary"], number)
        line = []
        for _, item in adjust.timed(active):
            pinned = " · 固定" if revisions.fixed(item) else ""
            line.append(
                "<div><small>"
                + escape(str(item.get("start") or "待定"))
                + pinned
                + "</small><b>"
                + escape(str(item.get("name") or "待定"))
                + "</b></div>"
            )
        cols[1].markdown(
            '<div class="rvstops">' + "".join(line) + "</div>", unsafe_allow_html=True
        )
        st.markdown("#### 临时有变？")
        cols = st.columns([4, 1.15], vertical_alignment="center")
        text = cols[0].text_input(
            "调整要求",
            key="adjust_phrase",
            max_chars=150,
            placeholder="第一站晚到45分钟，下午不动",
            label_visibility="collapsed",
        )
        ask = cols[1].button(
            "预览调整", key="preview_change", type="primary", width="stretch"
        )

        def fill(value):
            s["adjust_phrase"] = value
            s["_auto_preview"] = True
            s.pop("_time_preview", None)

        with st.container(horizontal=True, gap="small", key="quick_adjust"):
            for i, (label, sentence) in enumerate(
                [
                    ("晚到 45 分钟，下午不动", "第一站晚到45分钟，下午不动"),
                    ("午餐多留半小时", "午餐多留30分钟"),
                    ("第一站推迟半小时", "第一站晚到30分钟"),
                ]
            ):
                st.button(
                    label,
                    key=f"quick_{i}",
                    on_click=fill,
                    args=(sentence,),
                    type="tertiary",
                )
        quick = s.pop("_auto_preview", False)
        if ask or quick:
            s.pop("_time_preview", None)
            s.pop("_swap_preview", None)
            if reroute.wants_swap(text):
                idx = reroute.target_index(active, text)
                if idx is None:
                    st.warning("请写明要换哪一站，例如「下午下雨，把景山公园换成室内」。")
                else:
                    try:
                        with st.spinner("核对候选、营业时间和站间通勤…"):
                            s["_swap_preview"] = dict(
                                reroute.candidates(result, number, idx, text=text),
                                source="text",
                            )
                    except revisions.Conflict as exc:
                        st.warning(str(exc))
            else:
                try:
                    with st.spinner("核对时间、停留和固定安排…"):
                        s["_time_preview"] = adjust.proposals(result, number, text)
                except revisions.Conflict as exc:
                    st.warning(str(exc))
        proposal = s.get("_time_preview")
        swap_here = s.get("_swap_preview")
        if (swap_here or {}).get("source") == "day":
            swap_here = None  # 从某天面板发起的候选就画在那一天里，避免同一份候选画两遍
        if not proposal:
            render_swap(result, swap_here, commit)
            return
        if (
            proposal["number"] != number
            or proposal["text"] != text
            or revisions.day_of(result["itinerary"], number) != proposal["source"]
        ):
            s.pop("_time_preview", None)
            return
        st.caption(
            "第 " + str(number) + " 天 · " + proposal["reason"] + "。尚未修改原行程。"
        )
        cards = st.columns(len(proposal["options"]))
        for i, option in enumerate(proposal["options"]):
            with cards[i]:
                rows = []
                for change in option["changes"]:
                    hint = (
                        f'少停留 {change["cut"]} 分钟' if change["cut"] else "调整时间"
                    )
                    rows.append(
                        f'<div class="rvrow"><b>{escape(change["name"])}</b><span>{hint}</span>'
                        f'<div><s>{change["before"]}</s>　→　<strong>{change["after"]}</strong></div></div>'
                    )
                st.markdown(
                    '<div class="rvcard"><b>'
                    + option["label"]
                    + "</b>"
                    + "".join(rows)
                    + "</div>",
                    unsafe_allow_html=True,
                )
                if st.button(
                    (
                        "采用建议"
                        if len(cards) == 1
                        else ("保留用餐时间" if i == 0 else "保留游览时间")
                    ),
                    key=f"accept_{i}",
                    width="stretch",
                ):
                    try:
                        new = adjust.apply(result, proposal, i)
                    except revisions.Conflict as exc:
                        st.warning(str(exc))
                    else:
                        commit(new, f"已更新第 {number} 天。其他日期和费用保持不变。")
                        s.pop("_time_preview", None)
                        st.rerun()
        st.caption(
            "保留原来的站间间隔、已锁定的时间和跨城班次。请另核对实际路况及未确认的开放时间。"
        )
        if st.button("保留原计划", key="discard_change"):
            s.pop("_time_preview", None)
            st.rerun()
        render_swap(result, swap_here, commit)


def render_swap(result, preview, commit):
    """换站候选：写明替换对象、理由、前后时间、交通与费用差，点采用才改行程。"""
    if not preview or preview.get("trip") != result.get("_local_id"):
        return
    s = st.session_state
    try:
        current = revisions.day_of(result["itinerary"], preview["number"])
    except revisions.Conflict:
        s.pop("_swap_preview", None)
        return
    items = current.get("items") or []
    pos = int(preview["index"])
    if not 0 <= pos < len(items) or str(items[pos].get("name") or "") != str(preview["target"]):
        s.pop("_swap_preview", None)
        return
    st.caption(
        f"第 {preview['number']} 天 · 把「{preview['target']}」"
        + ("换成室内或更合适的点" if preview.get("indoor_wanted") else "换一个")
        + f"（{preview.get('start')}–{preview.get('end')} 时段不变）。尚未修改原行程。"
    )
    for note in preview.get("notes") or []:
        st.caption(note)
    if not preview.get("candidates"):
        if preview.get("rejected"):
            with st.expander("为什么没有合适的"):
                for row in preview["rejected"]:
                    st.caption(f"· {row['name']}：{row['why']}")
        if st.button("不修改，保留原计划", key="swap_keep", width="stretch"):
            s.pop("_swap_preview", None)
            st.rerun()
        return

    cap = float((result.get("constraints") or {}).get("budget") or 0)
    total = float((result.get("budget") or {}).get("total") or 0)
    cards = st.columns(len(preview["candidates"]))
    for i, cand in enumerate(preview["candidates"]):
        with cards[i]:
            rows = []
            if cand.get("why"):
                rows.append("<div class='rvrow'><span>" + escape("、".join(cand["why"])) + "</span></div>")
            legs = cand.get("legs") or {}
            if legs.get("prev"):
                rows.append(f"<div class='rvrow'><span>上一站过来 {legs['prev']} 分钟</span></div>")
            if legs.get("next"):
                rows.append(f"<div class='rvrow'><span>到下一站 {legs['next']} 分钟</span></div>")
            if cand.get("cost"):
                label = cand["cost"]["label"]
                delta = cand.get("cost_delta")
                if delta is None:
                    money_line = f"门票 {label}（原价未知，预算仅新增这部分）"
                elif delta > 0:
                    money_line = f"门票 {label}，总价多 ¥{delta:g}"
                elif delta < 0:
                    money_line = f"门票 {label}，总价少 ¥{-delta:g}"
                else:
                    money_line = f"门票 {label}，总价不变"
                rows.append("<div class='rvrow'><span>" + escape(money_line) + "</span></div>")
            else:
                rows.append("<div class='rvrow'><span>价格待核实，沿用原估算</span></div>")
            if cand.get("verify"):
                rows.append(
                    "<div class='rvrow'><span>待核实：" + escape("、".join(cand["verify"])) + "</span></div>"
                )
            st.markdown(
                "<div class='rvcard'><b>" + escape(cand["name"]) + "</b>" + "".join(rows) + "</div>",
                unsafe_allow_html=True,
            )
            extra = (cand.get("cost_delta") or 0) if cand.get("cost") else 0
            over = bool(cap) and total + extra > cap
            if over:
                st.caption(f"采用后会超出预算 ¥{total + extra - cap:.0f}")
            if st.button(
                "仍要采用" if over else "采用这个",
                key=f"swap_use_{i}",
                width="stretch",
            ):
                try:
                    new = reroute.apply(result, preview, i)
                except revisions.Conflict as exc:
                    st.warning(str(exc))
                else:
                    message = f"已把「{preview['target']}」换成「{cand['name']}」，其他日期和站点不变。"
                    if cand.get("verify"):
                        message += " 待核实：" + "、".join(cand["verify"]) + "。"
                    commit(new, message)
                    s.pop("_swap_preview", None)
                    st.rerun()
    if preview.get("rejected"):
        with st.expander("没采用的候选"):
            for row in preview["rejected"]:
                st.caption(f"· {row['name']}：{row['why']}")
    if st.button("不修改，保留原计划", key="swap_discard", width="stretch"):
        s.pop("_swap_preview", None)
        st.rerun()
