"""可预览的单日调整与换站候选。草稿只属于发起请求的那份行程。"""

import re
from html import escape

import streamlit as st

from . import adjust, reroute, revisions, tools

_ORDINAL = {"一": 0, "二": 1, "三": 2, "四": 3, "1": 0, "2": 1, "3": 2, "4": 3}
_CONFIRM = re.compile(r"确认采用|就按这个|就用这个|就用第|采用第|确认修改|就这样改|可以，?采用")
_UNDO = re.compile(r"撤销|撤回|回退|退回去")


def _negated_action(text: str) -> bool:
    return bool(re.search(r"(?:先|暂时|请|别|不要|不想|无需|不用|不必|别再|切勿|莫)\s*(?:不要|别|不|先)?\s*(?:确认|采用|修改|撤销|撤回|回退)", text))


def _pick_index(text: str) -> int | None:
    """从「第二个更合适」「就第二个」里取候选序号；说的是别的意思就返回 None。"""
    hit = re.search(r"第\s*([一二三四1-4])\s*(?:个|条|项|种)", str(text or ""))
    return _ORDINAL.get(hit[1]) if hit else None


def _day_mention(text: str) -> int | None:
    """句子里点了「第几天」就取出来；没提返回 None，认不出也返回 None。"""
    hit = re.match(r"\s*第\s*([0-9一二三四五六七八九十]{1,2})\s*天", str(text or ""))
    if not hit:
        return None
    val = hit[1]
    if val.isdecimal():
        return int(val)
    digits = "一二三四五六七八九十"
    if val == "十":
        return 10
    if val.startswith("十"):
        return 10 + digits.find(val[1]) + 1 if len(val) > 1 else 10
    if val.endswith("十"):
        return (digits.find(val[0]) + 1) * 10
    return digits.find(val) + 1 if val in digits else None


def _pending(result, number):
    """找出仍与这份行程、这一天对得上的待确认候选；换过行程就不再认旧候选。"""
    s = st.session_state
    swap = s.get("_swap_preview")
    if (
        swap
        and swap.get("trip") == result.get("_local_id")
        and swap.get("candidates")
        and int(swap.get("number") or 0) == number
    ):
        return "swap", swap
    prop = s.get("_time_preview")
    if prop and prop.get("number") == number and prop.get("options"):
        try:
            same = revisions.day_of(result["itinerary"], number) == prop["source"]
        except revisions.Conflict:
            same = False
        if same:
            return "time", prop
    return None, None


def _progress_key(preview):
    return f"swap_progress_{preview.get('number')}_{preview.get('index')}_{str(preview.get('fingerprint') or '')[:12]}"


def _apply_pick(result, kind, preview, index, commit):
    """按序号采用候选；序号越界或行程已变就重新追问，绝不套用旧候选。"""
    s = st.session_state
    try:
        if kind == "swap":
            cand = preview["candidates"][index]
            confirmed=bool(s.get(_progress_key(preview)))
            if preview.get("verified_swap") and not confirmed:
                st.warning("请先勾选确认尚未游览及可从原上一站出发。")
                return
            new = reroute.apply(result, preview, index,confirm_progress=confirmed)
            message = f"已把「{preview['target']}」换成「{cand['name']}」，其他日期和站点不变。"
            if cand.get("verify"):
                message += " 待核实：" + "、".join(cand["verify"]) + "。"
        else:
            new = adjust.apply(result, preview, index)
            message = f"已更新第 {preview['number']} 天。其他日期和费用保持不变。"
    except (revisions.Conflict, IndexError) as exc:
        st.warning(str(exc) or "这个序号没有对应候选，请重新预览一次。")
        s.pop("_swap_preview", None)
        s.pop("_time_preview", None)
        return
    commit(new, message)
    s.pop("_swap_preview", None)
    s.pop("_time_preview", None)
    st.rerun()


def render(result, commit, undo=None):
    """单日调整面板：一句话预览 → 说序号 / 确认采用 → 才真正改行程，可只撤销这一步。"""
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
            placeholder="要换哪个未游览地点？" if result.get("release_checked") else "第一站晚到45分钟，下午不动",
            label_visibility="collapsed",
        )
        ask = cols[1].button(
            "预览调整", key="preview_change", type="primary", width="stretch"
        )

        def fill(value):
            s["adjust_phrase"] = value
            s["_auto_preview"] = True
            s.pop("_time_preview", None)

        if result.get("release_checked"):
            st.caption("实际迟到、延长停留请用上方「行中调整」：先确认完成进度，再计算剩余安排。这里保留可验证的换站及撤销。")
        else:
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
            # 先认「第二个 / 确认采用 / 撤销刚才那步」这类接着上句说的短指令，
            # 它们不能当新请求清掉候选，否则用户刚挑的序号就丢了。
            kind, preview = _pending(result, number)
            pick = _pick_index(text)
            said_day = _day_mention(text)
            if said_day is not None and said_day != number:
                # 句子里点的是别的日期：先让用户切过去，绝不悄悄改错一天
                st.warning(f"你说的是第 {said_day} 天，先把上面的日期切到第 {said_day} 天再发一次。")
            elif _negated_action(text):
                st.info("已保留当前行程；没有执行修改或撤销。")
            elif _UNDO.search(text):
                s.pop("_time_preview", None)
                s.pop("_swap_preview", None)
                if undo:
                    undo()
                    st.rerun()
                st.info("现在没有可撤销的修改。")
            elif pick is not None:
                if not preview:
                    st.info("现在没有待确认的候选。先说清要改第几天哪一站，我再给候选。")
                elif pick >= len(preview.get("candidates") or preview.get("options") or []):
                    st.info("这次只有 "
                            + str(len(preview.get("candidates") or preview.get("options") or []))
                            + " 个候选，没到你说的那个序号。")
                else:
                    preview["pick"] = pick
                    s["_time_preview" if kind == "time" else "_swap_preview"] = preview
                    if _CONFIRM.search(text):
                        _apply_pick(result, kind, preview, pick, commit)
                    name = (preview.get("candidates") or preview.get("options"))[pick]
                    label = name.get("name") if isinstance(name, dict) else str(name)
                    st.info(f"已选第 {pick + 1} 个「{label}」。回「确认采用」我再改行程。")
            elif _CONFIRM.search(text):
                if not preview:
                    st.info("没有等你确认的候选，先说要改什么，我给方案。")
                else:
                    picked = preview.get("pick")
                    if picked is None:
                        total = len(preview.get("candidates") or preview.get("options") or [])
                        picked = 0 if total == 1 else None
                    if picked is None:
                        st.info("要第几个？说「第一个」或「第二个」，也可以直接点下面的按钮。")
                    else:
                        _apply_pick(result, kind, preview, int(picked), commit)
            else:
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
                                    budget_locked=bool(re.search(r"预算(?:也|都)?(?:别|不要|不能|不许|不)增加|不(?:要|能|许)?超(?:出)?预算|费用(?:别|不要|不能|不)增加", text)),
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
            or revisions.day_of(result["itinerary"], number) != proposal["source"]
        ):
            s.pop("_time_preview", None)
            return
        st.caption(
            "第 " + str(number) + " 天 · " + proposal["reason"] + "。尚未修改原行程。"
        )
        picked_time = proposal.get("pick")
        if picked_time is not None and 0 <= int(picked_time) < len(proposal["options"]):
            st.info(f"已选第 {int(picked_time) + 1} 个「{proposal['options'][int(picked_time)]['label']}」，回「确认采用」即可。")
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
                        "确认采用"
                        if picked_time == i
                        else (
                            "采用建议"
                            if len(cards) == 1
                            else ("保留用餐时间" if i == 0 else "保留游览时间")
                        )
                    ),
                    key=f"accept_{i}",
                    width="stretch",
                    type="primary" if picked_time == i else "secondary",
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
    verified=bool(preview.get("verified_swap"))
    st.caption(
        f"第 {preview['number']} 天 · 把「{preview['target']}」"
        + ("换成室内或更合适的点" if preview.get("indoor_wanted") else "换一个")
        + (f"（原 {preview.get('start')}–{preview.get('end')}，在前后空档内保留停留时长）。" if verified else f"（{preview.get('start')}–{preview.get('end')} 时段不变）。")
        + "尚未修改原行程。"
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

    from . import budget_intent
    cap = budget_intent.effective_cap(result.get("constraints") or {})
    total = float((result.get("budget") or {}).get("total") or 0)
    picked = preview.get("pick")
    if picked is not None and 0 <= int(picked) < len(preview["candidates"]):
        st.info(f"已选第 {int(picked) + 1} 个「{preview['candidates'][int(picked)]['name']}」，回「确认采用」即可。")
    confirmed=not verified or st.checkbox("我确认所选景点尚未游览，能从原上一站按计划出发；原先前序安排保持。",key=_progress_key(preview))
    if verified:
        st.caption("如果已晚出发，请先使用行中调整重排实际进度，再重新查换站候选。")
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
            if verified:
                a,b=cand["slot"]
                rows.append("<div class='rvrow'><span>新游览时段 "+escape(a+"–"+b)+"</span></div>")
                rows.append("<div class='rvrow'><span>新景点 "+escape(cand["cost"]["label"])+f"；新交通预留 ¥{cand['transport_reserve']:g}；全程参考 ¥{cand['result_total']:g}</span></div>")
            elif cand.get("cost"):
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
            budget_blocked = bool(preview.get("budget_locked")) and (
                cand.get("cost_delta") is None or cand["cost_delta"] > 0
            )
            if over:
                st.caption(f"采用后会超出预算 ¥{total + extra - cap:.0f}")
            if budget_blocked:
                st.caption("你要求预算不增加，此候选费用更高或价格未核实。")
            if st.button(
                ("确认采用" if picked == i else ("仍要采用" if over else "采用这个")),
                key=f"swap_use_{i}",
                width="stretch",
                type="primary" if picked == i else "secondary",
                disabled=budget_blocked or not confirmed,
            ):
                try:
                    new = reroute.apply(result, preview, i,confirm_progress=confirmed)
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
