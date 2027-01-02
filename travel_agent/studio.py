"""首页组件。编辑状态和已生成行程只存放在当前 Streamlit 会话中。"""

from __future__ import annotations

import base64
import hashlib
from datetime import date, time as clock, timedelta
from html import escape
from pathlib import Path

import streamlit as st

from . import natural, agent, config, long_haul, profile, regions, store, tools, voice

ASSETS = Path(__file__).parent / "assets"
LOCAL = "仅规划市内"
ORIGINS = list(dict.fromkeys(c for cities in regions.PROVINCE_CITIES.values() for c in cities))
# 标题、封面、分日示例。示例只供试用，不作为模型已查到的地点和报价。
ROUTES = {
    "北京市-2": (
        "北京慢游",
        "bj1",
        "带父母看古都",
        [
            ("前门大街", "北京坊"),
            ("故宫博物院", "景山公园"),
            ("北海公园", "什刹海"),
            ("天坛公园", "返程前休息"),
        ],
    ),
    "杭州市-2": ("杭州茶山漫步", "hz2", "龙井村与九溪", [("龙井村", "九溪十八涧"), ("曲院风荷", "平湖秋月")]),
    "成都市-1": (
        "成都寻味",
        "cd1",
        "熊猫、盖碗茶与火锅",
        [("成都大熊猫繁育研究基地", "文殊院"), ("人民公园", "宽窄巷子")],
    ),
    "大理市-1": (
        "大理环洱海",
        "dl1",
        "古城与湖畔风光",
        [("大理古城", "三月街"), ("喜洲古镇", "海舌公园"), ("双廊古镇", "玉几岛")],
    ),
}


@st.cache_data(show_spinner=False)
def image_uri(name):
    data = (ASSETS / (name + ".webp")).read_bytes()
    return "data:image/webp;base64," + base64.b64encode(data).decode("ascii")


def styles():
    st.html(ASSETS / "studio.css")


def go(where):
    s = st.session_state
    s["page"] = where
    s["_city_open"] = s["_poi_open"] = s["_open_detail"] = ""
    s["_home_shown"] = 0


def _open_login():
    st.session_state["_login_open"] = True


def _logout():
    st.session_state.pop("_user", None)
    st.session_state.pop("_nick", None)


def nav(page, me: str | None = None):
    current = "dest" if page in ("poi", "city", "filter") else page
    with st.container(key="trip_nav"):
        cols = st.columns([3.2, 1, 1, 1, 1.4], vertical_alignment="center")
        with cols[0]:
            st.markdown(
                """<div class="brandline"><svg viewBox="0 0 42 42" aria-hidden="true">
            <rect x="1" y="1" width="40" height="40" rx="13" fill="#087462"/>
            <path d="M7 25 21 10l5.8 7.5L30 14l6 11-14-6-4 5z" fill="#fffdf5"/>
            <circle cx="31" cy="10" r="3.3" fill="#ffb16e"/>
            <path d="M7 29q6-3 14 0t14 0" stroke="#fcf7ed" fill="none" stroke-width="2"/>
            </svg>旅游规划助手</div>""",
                unsafe_allow_html=True,
            )
        for col, (key, label) in zip(
            cols[1:4],
            [("home", "行程规划"), ("dest", "目的地"), ("recent", "我的行程")],
        ):
            with col:
                st.button(
                    label,
                    key="top_" + key,
                    on_click=go,
                    args=(key,),
                    type="primary" if current == key else "tertiary",
                    width="stretch",
                )
        with cols[4]:
            if me is None:
                st.button("登录", key="top_login", on_click=_open_login,
                          type="tertiary", width="stretch")
            else:
                st.button(f"👤 {me} · 退出", key="top_me", on_click=_logout,
                          type="tertiary", width="stretch")


def hero():
    st.markdown(
        f'<div class="lake" id="sec-top" style="background-image:url({image_uri("lake")})">'
        '<div class="lake-shade"></div><div class="lake-text">'
        '<div class="hero-kicker"><span></span>自由出发 · 安心规划</div>'
        '<h1>去有风的地方，<br>把日子过慢一点。</h1>'
        "<p>住哪里、吃什么、怎么走，按你的喜好安排。</p>"
        '<div class="hero-traits"><span>免登录开始</span><i></i><span>费用状态看得见</span><i></i><span>不自动下单</span></div>'
        '</div><div class="hero-note"><span>PLAN LESS</span><b>把心思留给风景</b></div></div>',
        unsafe_allow_html=True,
    )


def apply_idea(parse, city_to_region):
    s = st.session_state
    text = s.get("f_idea", "").strip()
    s.pop("_selected_route", None)
    if not text:
        return
    found = parse(text)
    if found.get("city"):
        s["f_city"] = found["city"]
        s["f_country"], s["f_province"] = city_to_region(found["city"])
    if found.get("origin"):
        s["f_origin"] = found["origin"]
        s["f_origin_confirmed"]=True
    if natural.local_scope_intent(text):
        s["f_origin"] = LOCAL
        s["f_origin_confirmed"]=True
    if found.get("transport_mode") in long_haul.MODE_LABELS:
        s["f_transport_mode"]=long_haul.MODE_LABELS[found["transport_mode"]]
    if found.get("start"):
        s["f_start"] = found["start"]
    if found.get("days"):
        s["f_days"] = int(found["days"])
    elif found.get("end") and found.get("start"):
        s["f_days"] = (found["end"] - found["start"]).days + 1
    if found.get("people"):
        s["f_people"] = int(found["people"])
    if found.get("per_person"):
        s["f_per_person_target"]=float(found["per_person"])
        s["f_budget"] = round(found["per_person"] * s["f_people"])
        s["f_budget_custom"] = True
    elif found.get("budget"):
        s["f_per_person_target"]=None
        s["f_budget"] = round(found["budget"])
        s["f_budget_custom"] = True
    for key, value in {**profile.infer(text), **profile.infer_needs(text)}.items():
        s["f_" + key] = value
        mark_preference_touched("f_" + key)
    s.pop("_form_hint", None)


def confirm_origin_choice():
    s=st.session_state
    s["f_origin_confirmed"]=bool(s.get("f_origin"))
    if s.get("f_origin")==LOCAL:s.pop("_origin_scope_conflict",None)
    s.pop("_form_hint",None)


def apply_scenario_suggestions():
    """明确采用时只补齐未修改的默认项，不覆盖已有预算/具体偏好。"""
    s = st.session_state
    defaults = {**profile.DEFAULTS, **profile.NEED_DEFAULTS}
    for key, value in profile.scenarios_suggestions(s.get("f_scenarios") or []).items():
        widget_key = "f_" + key
        if key == "budget_style" and s.get("f_budget_custom"):
            continue
        if s.get(widget_key, defaults.get(key)) == defaults.get(key) and widget_key not in (s.get("_preference_touched") or []):
            s[widget_key] = value
    s["_scenario_applied"] = True


def _saved_needs_into_form(*, initial=False):
    """Fill missing/untouched fields from the explicitly enabled local archive."""
    s=st.session_state;saved=store.prefs()
    current_text=profile.infer_needs(s.get("f_idea",""))
    touched=set(s.get("_preference_touched") or [])
    applied=[]
    for key,value in profile.normalize_needs(saved).items():
        widget="f_"+key
        if widget in touched or s.get(widget,profile.NEED_DEFAULTS[key])!=profile.NEED_DEFAULTS[key]:
            continue
        if key in current_text:
            if initial:s[widget]=current_text[key]
            continue
        if saved.get("needs_enabled") and value!=profile.NEED_DEFAULTS[key]:
            s[widget]=value;applied.append(key)
    return applied


def save_common_needs():
    s=st.session_state
    values=profile.normalize_needs({key:s.get("f_"+key) for key in profile.NEED_DEFAULTS})
    ok,why=store.save_prefs({"needs_enabled":True,**values})
    s["_common_needs_notice"]="已保存本机常用限制；新行程会自动补充，当前设置始终优先。" if ok else why


def fill_common_needs():
    applied=_saved_needs_into_form()
    st.session_state["_common_needs_notice"]="已补入未设置的常用限制。" if applied else "当前没有需要补入的限制；已明确填写的条件保持不变。"


def clear_common_needs():
    ok,why=store.clear_needs()
    st.session_state["_common_needs_notice"]="已清除本机常用限制；本次已经填写的条件不变。" if ok else why


def mark_preference_touched(key):
    s = st.session_state
    s["_preference_touched"] = list(set(s.get("_preference_touched") or []) | {key})


def mark_budget_custom():
    st.session_state["f_budget_custom"] = True
    st.session_state["f_per_person_target"]=None


def sync_party_budget():
    s=st.session_state
    if s.get("f_per_person_target"):
        s["f_budget"]=round(float(s["f_per_person_target"])*int(s["f_people"]))


def mark_rooms_custom():
    st.session_state["f_rooms_custom"] = True


def _revive_form_value(key: str, value):
    """磁盘里存的是 ISO 字符串，日期 / 时间控件要的是对象，按控件类型还原。"""
    if key in ("f_start", "f_end") and isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    if key == "f_return_time" and isinstance(value, str):
        try:
            return clock.fromisoformat(value)
        except ValueError:
            return None
    return value


def _persist_form(form: dict) -> None:
    """条件改一次就落一次盘：刷新、关页面、换浏览器回来都还在。

    只在内容真的变了才写，避免每次 rerun 都碰磁盘。
    """
    global _LAST_FORM
    if form == _LAST_FORM:
        return
    ok, _ = store.save_last_form(form)
    if ok:
        _LAST_FORM = dict(form)


_LAST_FORM: dict = {}


_VOICE_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font:13px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#22312e}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
button{cursor:pointer;border:1px solid #cfe0da;background:#f4faf7;color:#0f7a63;
  border-radius:999px;padding:6px 14px;font-size:13px}
button.rec{background:#e8452c;border-color:#e8452c;color:#fff}
button:disabled{opacity:.45;cursor:not-allowed}
#out{margin-top:8px;padding:8px 10px;background:#f6f8f7;border-radius:8px;min-height:34px;
  color:#3a4a46;white-space:pre-wrap}
</style></head><body>
<div class="row">
  <button id="mic">🎙 点一下开始说</button>
  <button id="fill" disabled>填入旅行想法</button>
  <span id="tip" style="color:#7b8a86">识别在浏览器里进行，说完会自动填进去</span>
</div>
<div id="out">还没有开始录音</div>
<script>
(function(){
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  var mic = document.getElementById('mic'), out = document.getElementById('out');
  var fillBtn = document.getElementById('fill'), tip = document.getElementById('tip');
  var text = '', rec = null;
  function say(s){ out.textContent = s; }
  function push(text){
    // 1) 直接写进主页面那个「旅行想法」输入框（同源 iframe，允许访问 parent）
    try{
      var p = window.parent, input = p.document.querySelector('textarea[aria-label="旅行想法"],input[aria-label="旅行想法"]');
      if(input){
        var proto=input.tagName==='TEXTAREA'?p.HTMLTextAreaElement.prototype:p.HTMLInputElement.prototype;
        var setter = Object.getOwnPropertyDescriptor(proto,'value').set;
        input.focus(); setter.call(input, text);
        input.dispatchEvent(new p.Event('input',{bubbles:true}));
        input.dispatchEvent(new p.Event('change',{bubbles:true}));
        input.blur();
        tip.textContent = '已填入，看看对不对';
        return true;
      }
    }catch(e){}
    // 2) 兜底：写 Cookie，页面下次刷新 / 操作时由后端领走
    try{
      window.parent.document.cookie = 'ta_voice=' + encodeURIComponent(text) + ';path=/;max-age=120;SameSite=Lax';
      tip.textContent = '已暂存，点页面任意按钮即可填入';
      return false;
    }catch(e){ say('填入失败，请用下面的录音上传'); return false; }
  }
  fillBtn.onclick = function(){ if(text) push(text); };
  if(!SR){
    mic.disabled = true;
    say('这个浏览器不支持实时语音识别，请用下面的「录音上传转写」');
    return;
  }
  rec = new SR();
  rec.lang = 'zh-CN'; rec.interimResults = true; rec.continuous = false;
  rec.onstart = function(){ mic.classList.add('rec'); mic.textContent = '🔴 正在听…'; say('请说：从哪出发、去哪、几天、几个人、预算'); };
  rec.onresult = function(e){
    var t = '';
    for(var i=0;i<e.results.length;i++){ t += e.results[i][0].transcript; }
    text = t.trim(); say(text || '…'); fillBtn.disabled = !text;
  };
  rec.onerror = function(e){
    var map = {'not-allowed':'麦克风权限被拒绝','service-not-allowed':'浏览器语音服务不可用',
               'network':'连不上浏览器语音服务','no-speech':'没有听到声音'};
    say('识别失败：' + (map[e.error] || e.error) + '。可以改用下面的录音上传');
  };
  rec.onend = function(){
    mic.classList.remove('rec'); mic.textContent = '🎙 再说一次';
    if(text){ push(text); }
  };
  mic.onclick = function(){
    text = ''; fillBtn.disabled = true; say('准备录音…');
    try{ rec.start(); }catch(e){ say('麦克风启动失败：' + e.message); }
  };
})();
</script></body></html>"""


def _voice_fill(text: str) -> None:
    """按钮回调：控件实例化之前写 f_idea，Streamlit 才允许。"""
    st.session_state["f_idea"] = (text or "").strip()[:800]
    st.session_state["_form_hint"] = "已填入语音识别结果，确认或改一下再开始规划。"


def voice_panel() -> None:
    """首页输入卡下的语音入口：浏览器实时识别 + 录音上传转写。"""
    with st.expander("🎙 用语音说需求 · 可选", expanded=False):
        ready = voice.status()
        try:
            frame = getattr(st, "iframe", None)
            if callable(frame):
                try:
                    frame(_VOICE_HTML, height=170)
                except TypeError:
                    import streamlit.components.v1 as components

                    components.html(_VOICE_HTML, height=170)
            else:
                import streamlit.components.v1 as components

                components.html(_VOICE_HTML, height=170)
        except Exception:  # noqa: BLE001 - 组件不可用不影响录音上传这条主路
            st.caption("实时识别组件没能加载，请用下面的录音上传。")

        st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)
        audio = st.audio_input("录音上传（30 秒内）", key="voice_audio")
        if audio is not None:
            data = audio.getvalue()
            digest = hashlib.sha1(data).hexdigest()
            if st.session_state.get("_voice_hash") != digest:
                with st.spinner("正在把录音转成文字…"):
                    st.session_state["_voice_result"] = voice.transcribe(data)
                st.session_state["_voice_hash"] = digest
            result = st.session_state.get("_voice_result") or {}
            if result.get("success"):
                st.text_input("识别结果（可先改再填入）", value=str(result.get("text") or ""),
                              key="voice_text")
                st.button("填入旅行想法", key="voice_fill", type="primary",
                          on_click=_voice_fill,
                          args=(st.session_state.get("voice_text") or result.get("text"),))
                engine = {"glm-asr": "智谱 GLM-ASR（云端，准确度高）",
                          "vosk": "本机离线小模型（免费、不出网，口音和地名容易出错，请核对）"}
                st.caption("识别引擎：" + engine.get(str(result.get("provider")), str(result.get("provider")))
                           + f" · 音频 {result.get('seconds', 0)} 秒")
            else:
                st.warning(str(result.get("error") or "识别失败，请重试"))
        if not (ready["cloud"] or ready["offline"]):
            st.caption("当前没有可用的转写服务：未配置智谱 Key，也没装离线模型。")


def planner(*, cities, parse, city_to_region, modes, defaults, missing):
    s = st.session_state
    # 上次填的条件先带回来（只对回访的浏览器；新访客从干净表单开始）
    if not s.get("_form_restored"):
        s["_form_restored"] = True
        if s.get("_returning_visitor"):
            for key, value in store.last_form().items():
                if key in s:
                    continue
                restored = _revive_form_value(key, value)
                if restored is not None:
                    s[key] = restored
                    if key[2:] in profile.DEFAULTS or (key[2:] in profile.NEED_DEFAULTS and restored!=profile.NEED_DEFAULTS[key[2:]]):
                        mark_preference_touched(key)
    if not s.get("_common_needs_initialized"):
        s["_common_needs_initialized"]=True
        _saved_needs_into_form(initial=True)
    for name in ("idea", "people", "days", "budget"):
        s.setdefault("f_" + name, defaults[name])
    s.setdefault("f_start", date.today() + timedelta(days=1))
    s.setdefault("f_transport_mode", long_haul.MODE_LABELS[long_haul.DEFAULT_MODE])
    s.setdefault("f_origin", None)
    s.setdefault("f_origin_confirmed",bool(s.get("f_origin") and s.get("f_origin")!=LOCAL))
    if s.get("f_origin")==LOCAL and not s.get("f_origin_confirmed"):
        # Old form cache could contain the old implicit local default.
        if natural.local_scope_intent(s.get("f_idea")):
            s["f_origin_confirmed"]=True
        else:s["f_origin"]=None
    s.setdefault("f_budget_custom", False)
    s.setdefault("f_rooms_custom", False)
    for key, value in profile.DEFAULTS.items():
        s.setdefault("f_" + key, value)
    s.setdefault("f_dietary", "")
    s.setdefault("f_flight_reference_only",False)
    s.setdefault("f_flight_budget_cap",0.0)
    s.setdefault("f_confirmed_hotel",False)
    s.setdefault("f_confirmed_hotel_name","")
    s.setdefault("f_confirmed_hotel_address","")
    s.setdefault("f_confirmed_hotel_nightly",0.0)
    s.setdefault("f_self_arranged_meals",False)
    s.setdefault("f_self_meal_budget_pp_day",80.0)
    s.setdefault("f_must_do", "")
    s.setdefault("f_hotel_requirements", "")
    s.setdefault("f_scenarios", [])
    for key, value in profile.NEED_DEFAULTS.items():
        s.setdefault("f_" + key, value)
    s["f_scenarios"] = [name for name in s["f_scenarios"] if name in profile.SCENARIOS]
    if not s["f_rooms_custom"]:
        s["f_rooms"] = max(1, (int(s["f_people"] or 2) + 1) // 2)
    if not s["f_budget_custom"]:
        s["f_budget"] = profile.suggested_budget(
            s["f_budget_style"], int(s["f_people"] or 2), int(s["f_days"] or 2)
        )
    if s.get("f_city") not in cities:
        s["f_city"] = None
    if s.get("f_origin") not in ORIGINS + [LOCAL]:
        s["f_origin"] = None
    overseas_dest = config.is_overseas(s.get("f_city") or "")
    if overseas_dest and s.get("f_origin") not in (LOCAL, None):
        s["_origin_scope_conflict"]="境外目前只规划当地行程，不含从"+str(s["f_origin"])+"出发的跨境交通。请选择「仅规划市内」明确确认范围。"
        s["f_origin"]=None
        s["f_origin_confirmed"]=False
    elif not overseas_dest:s.pop("_origin_scope_conflict",None)
    from_text = parse(s["f_idea"], allow_lookup=False) if s["f_idea"] else {}
    local = s.get("f_origin") == LOCAL or bool(s.get("f_city") and s.get("f_city") == s.get("f_origin"))
    # AppTest、粘贴大数字、分享链接都可能绕过前端范围校验。
    for k, lo, hi in (("f_days", 1, 10), ("f_people", 1, 999999), ("f_budget", 200, 9999999)):
        number = int(s.get(k) or 0)
        if not lo <= number <= hi:
            s[k] = min(hi, max(lo, number))
            s["_adjusted_input"] = True
            s["_form_hint"] = "有一项超出范围，请核对天数（1–10 天）、人数和总预算（至少 200 元）。"
    if not isinstance(s["f_start"], date) or s["f_start"] < date.today():
        s["f_start"] = date.today()
        s["_adjusted_input"] = True
        s["_form_hint"] = "出发日期已过，请重新确认日期。"

    with st.container(key="trip_form"):
        with st.container(key="trip_prompt"):
            st.markdown('<div class="trip-compose-label">告诉随风你的旅行想法 <span>自动整理 · 随时可以手动修改</span></div>',unsafe_allow_html=True)
            st.text_area(
                "旅行想法",key="f_idea",
                placeholder="例如：从广州出发，带爸妈去北京玩 4 天，预算 6500 元，少走路。",
                label_visibility="collapsed",height=84,max_chars=800,
                on_change=apply_idea,args=(parse,city_to_region),
            )
        with st.container(key="trip_fields"):
            cols = st.columns([1.2, 1.15, 1.4, 0.8, 0.73, 1.1, 1.2], gap="small")
            with cols[0]:
                st.selectbox("出发地", [LOCAL] if overseas_dest else [LOCAL] + ORIGINS, index=None, key="f_origin", placeholder="出发城市 / 当地",on_change=confirm_origin_choice)
            with cols[1]:
                dest = st.selectbox("目的地", cities, index=None, key="f_city", placeholder="想去哪")
            with cols[2]:
                d = st.date_input("出发日期", min_value=date.today(), format="YYYY/MM/DD", key="f_start")
            with cols[3]:
                length = st.selectbox(
                    "天数", list(range(1, 11)), format_func=lambda x: f"{x} 天", key="f_days"
                )
            with cols[4]:
                people = st.number_input("人数", min_value=1, max_value=999999, step=None, key="f_people",on_change=sync_party_budget)
            with cols[5]:
                cap = st.number_input(
                    "总预算（元）", min_value=200, max_value=9999999, step=None, key="f_budget",
                    on_change=mark_budget_custom,
                )
            with cols[6]:
                if local:
                    st.text_input("往返大交通", value="仅市内", key="city_only", disabled=True)
                    s["f_transport_mode"] = s["f_transport_mode"]
                else:
                    st.selectbox(
                        "往返大交通", [long_haul.MODE_LABELS[x] for x in modes], key="f_transport_mode"
                    )
        if not local and s.get("f_transport_mode")==long_haul.MODE_LABELS["flight"]:
            st.checkbox("接受公开航班时刻参考（未确认目标日期或出票）",key="f_flight_reference_only",
                        help="仅支持已有公开航线证据的深圳往返乌鲁木齐；不代订或保证目标日期航班。")
            if s.get("f_flight_reference_only"):
                st.number_input("全团往返机票参考预算上限（元）",min_value=0.0,max_value=1_000_000.0,step=100.0,key="f_flight_budget_cap")
                st.caption("这是你确认的机票税费预算上限；实际航班、票价和库存尚未锁定。机场地面接驳单独预留。")
        voice_panel()
        access_context={"city":s.get("f_city"),"origin":s.get("f_origin"),"local_only":local,
                        "days":int(length),"start_date":d.isoformat(),"transport_mode":s.get("f_transport_mode"),
                        "request":s.get("f_idea",""),"must_do":s.get("f_must_do",""),
                        "hotel_requirements":s.get("f_hotel_requirements","")}
        with st.expander("按我的习惯安排 · 可选", expanded=bool(s.get("f_strict_accessibility") or "无障碍" in (from_text.get("hard") or []))):
            st.caption("先准备旅行需求，不必透露年龄、职业、收入或病史。场景只是建议，可组合、可跳过。")
            saved_needs=store.prefs()
            if saved_needs.get("needs_enabled"):
                st.markdown("**本机常用出行限制**")
                st.caption(profile.needs_summary(saved_needs)+"。只补未设置项，本次条件优先。")
                common=st.columns(2)
                common[0].button("补入常用限制",key="fill_common_needs",on_click=fill_common_needs,width="stretch")
                common[1].button("清除常用限制",key="clear_common_needs",on_click=clear_common_needs,width="stretch")
            if s.get("_common_needs_notice"):st.caption(s["_common_needs_notice"])
            st.multiselect("这次更在意什么？", list(profile.SCENARIOS), key="f_scenarios",
                           placeholder="可选多个场景")
            suggestions = profile.scenarios_suggestions(s.get("f_scenarios") or [])
            if suggestions:
                labels = {"budget_style": "消费", "pace": "节奏", "hotel_style": "住宿",
                          "food_style": "餐饮", "transport_priority": "交通",
                          "max_walk_km": "单日步行估算上限（公里）", "min_rest_minutes": "中午休息（分钟）"}
                st.caption("建议：" + " · ".join(f"{labels.get(k, k)} {v}" for k, v in suggestions.items())
                           + "。组合时冲突项由你决定，已填的个性化条件不会覆盖。")
                st.button("采用建议，补齐默认项", key="apply_scenarios", on_click=apply_scenario_suggestions)
            if s.get("_scenario_applied"):
                st.caption("已应用可兼容建议，下方条件均可自由修改。")
            row = st.columns(3)
            with row[0]:
                st.selectbox("消费档次", profile.BUDGET_STYLES, key="f_budget_style", on_change=mark_preference_touched, args=("f_budget_style",))
            with row[1]:
                st.selectbox("住宿偏好", profile.HOTEL_STYLES, key="f_hotel_style", on_change=mark_preference_touched, args=("f_hotel_style",))
            with row[2]:
                st.selectbox("吃饭偏好", profile.FOOD_STYLES, key="f_food_style", on_change=mark_preference_touched, args=("f_food_style",))
            row = st.columns([1, 3])
            with row[0]:
                st.number_input("房间数", min_value=1, max_value=100, step=1,
                                key="f_rooms", on_change=mark_rooms_custom)
            with row[1]:
                st.text_input("住宿硬要求", key="f_hotel_requirements",
                              placeholder="例如：电梯、禁烟、两张床、近地铁", max_chars=100)
            row = st.columns(2)
            with row[0]:
                st.selectbox("市内交通优先考虑", profile.TRANSPORT_PRIORITIES, key="f_transport_priority", on_change=mark_preference_touched, args=("f_transport_priority",))
            with row[1]:
                st.selectbox("旅行节奏", profile.PACES, key="f_pace", on_change=mark_preference_touched, args=("f_pace",))
            limits = st.columns(3)
            with limits[0]:
                st.number_input("单日步行估算上限（公里）", min_value=0.0, max_value=30.0, step=0.5,
                                key="f_max_walk_km", help="0 表示按默认节奏；计入景区估算与已查点间步行，并非实测路程。",
                                on_change=mark_preference_touched, args=("f_max_walk_km",))
            with limits[1]:
                st.number_input("中午至少休息（分钟）", min_value=0, max_value=180, step=15,
                                key="f_min_rest_minutes", help="0 表示按默认节奏；指定后排入实际休息条目。",
                                on_change=mark_preference_touched, args=("f_min_rest_minutes",))
            with limits[2]:
                st.number_input("每日活动时长上限（小时）", min_value=0.0, max_value=12.0, step=0.5,
                                key="f_max_daily_hours", help="0 表示按默认时长；含游览、餐饮及市内接驳。",
                                on_change=mark_preference_touched, args=("f_max_daily_hours",))
            st.checkbox("硬需求：全程无台阶 / 无障碍通行", key="f_strict_accessibility",
                        help="只有真实可达性证据才能满足。目前没有完整证据时不会生成冒充可执行的行程。",
                        on_change=mark_preference_touched,args=("f_strict_accessibility",))
            st.button("保存以上限制为我的常用值",key="save_common_needs",on_click=save_common_needs,width="stretch",
                      help="只在明确点击后保存四项操作性限制到本机；不保存个人身份或病史，不变更原消费偏好。")
            st.text_input("忌口或饮食要求", key="f_dietary", placeholder="例如：素食、不吃辣、花生过敏", max_chars=80)
            from . import food_safety,self_meals,confirmed_stay
            st.checkbox("我已确认同城全程住宿及房费",key="f_confirmed_hotel")
            if s.get("f_confirmed_hotel"):
                st.text_input("酒店准确门店名称",key="f_confirmed_hotel_name",max_chars=100)
                st.text_input("酒店详细地址",key="f_confirmed_hotel_address",max_chars=160)
                st.number_input("每晚全部房间合计（元）",min_value=0.0,max_value=100000.0,step=0.1,key="f_confirmed_hotel_nightly")
                st.caption(confirmed_stay.NOTICE+" 不填写订单号、住客姓名或预约凭证；仅支持同城完整多日非自驾。")
            st.checkbox("本次自行安排餐食（不推荐餐厅）",key="f_self_arranged_meals",
                        help="显式选择后仅保留午晚餐时间及预算预留，不证实餐食或过敏原安全；目前支持同城全日非自驾行程。")
            if s.get("f_self_arranged_meals"):
                st.number_input("日人均自主餐食预算（元）",min_value=1.0,max_value=10000.0,step=10.0,key="f_self_meal_budget_pp_day")
                st.caption(self_meals.NOTICE)
            food_context={"dietary":s.get("f_dietary"),"request":s.get("f_idea"),"city":s.get("f_city"),"origin":s.get("f_origin"),"local_only":local,
                          "self_arranged_meals":s.get("f_self_arranged_meals") is True,"self_meal_budget_pp_day":s.get("f_self_meal_budget_pp_day")}
            food_report=food_safety.report(food_context)
            if food_report["required"]:
                with st.container(key="food_safety_guide"):
                    st.markdown("#### 饮食安全 · 逐店核对表")
                    st.warning(food_report["reason"])
                    st.caption(food_report["scope"]+" · 资料查阅 "+food_report["checked_at"])
                    for row in food_report["rows"]:
                        st.markdown("**"+row["title"]+"**")
                        st.write(row["ask"])
                    for source in food_report["sources"]:
                        st.markdown(f"[{source['title']}]({source['url']})")

            st.text_input("一定要安排", key="f_must_do", placeholder="例如：看日落、吃客家菜、住在老城区", max_chars=120)
            access_context["must_do"]=s.get("f_must_do","")
            if s.get("f_strict_accessibility") or "无障碍" in (from_text.get("hard") or []):
                from . import accessibility_ui
                accessibility_ui.render(access_context)
            s.setdefault("f_multi", False)
            st.checkbox(
                "生成多套正式方案对比", key="f_multi",
                help="只保留共同核心条件、通过正式验收且具有实质差异的方案；同标题不同色不凑数。",
            )
            if s.get("f_multi"):
                st.selectbox("选择候选方案数量（增加模型和地图调用）",[2,3,4],index=1,key="f_variant_count")
                st.caption("仅运行你选的候选次数；正式失败或实际路线重复时如实说明不足，不自动追加模型调用。")
        if overseas_dest:
            st.caption(
                "海外目的地：地点与路线来自 OpenStreetMap / Geoapify，公交地铁班次来自 Transitous"
                "（当地公开时刻表，覆盖有限）；查不到班次的段落按估算并标注，票价以当地为准。"
            )
        if s["f_budget_custom"] and s["f_budget_style"] in ("舒适优先", "品质奢华") and cap < profile.suggested_budget(s["f_budget_style"], int(people), int(length)) * .6:
            st.caption("你填写的预算低于该消费档次的参考范围。本次会优先守住预算，并说明无法同时满足的部分。")
        s["f_end"] = d + timedelta(days=length - 1)
        # 到离时间（可选）：勾了才算得出「最晚几点离开上一站」，不勾就不占版面
        with st.container(key="trip_arrive_depart"):
            s.setdefault("f_has_return", False)
            s.setdefault("f_return_time", clock(17, 0))
            s.setdefault("f_station_buffer", 60)
            s.setdefault("f_transfer_minutes", 40)
            rows = st.columns([1.1, 1, 0.9, 0.9, 2.2], gap="small")
            with rows[0]:
                has_return = st.checkbox(
                    "已知返程时间", key="f_has_return", help="勾选后才核对末日来不来得及赶车；返程班次不会自动改"
                )
            if has_return:
                with rows[1]:
                    st.time_input("返程时刻", step=300, key="f_return_time")
                with rows[2]:
                    st.number_input("提前到站", min_value=0, max_value=180, step=5, key="f_station_buffer")
                with rows[3]:
                    st.number_input("到车站分钟", min_value=0, max_value=180, step=5, key="f_transfer_minutes")
                with rows[4]:
                    st.caption("例：17:00 返程、提前 60 分钟到站、接驳 40 分钟 → 最晚 15:20 离开上一站")
        if dest:
            s["f_country"], s["f_province"] = city_to_region(dest)
        # One action after the traveler can review what natural language and
        # preferences really filled. No unconfirmed departure is silently local.
        origin=s.get("f_origin") if s.get("f_origin_confirmed") else None
        missing_fields=[x for x in ("出发地" if not origin else "", "目的地" if not dest else "") if x]
        trip_line=(("当地市内（不含往返）" if local and origin else str(origin))+" → "+str(dest)) if origin and dest else "尚需确认"+"、".join(missing_fields)
        budget_origin=(f"按人均 ¥{s['f_per_person_target']:,.0f} 的总预算" if s.get("f_per_person_target") else "你的总预算" if s.get("f_budget_custom") else "参考总预算")
        logistics=f"{d:%Y-%m-%d} · {length}天 / {people}人 · {budget_origin} ¥{cap:,.0f}"
        preferences=" · ".join([s["f_budget_style"],*([s["f_hotel_style"]+"住宿"] if length>1 else []),s["f_food_style"]+"餐饮",s["f_transport_priority"],s["f_pace"]])
        if length>1 and s.get("f_hotel_requirements"):preferences+=" · 住宿条件："+str(s["f_hotel_requirements"])
        limits=[]
        if from_text.get("local_self_drive"):limits.append("当地租车／自驾")
        if s.get("f_max_walk_km"):limits.append(f"步行≤{s['f_max_walk_km']:g}km/日")
        if s.get("f_min_rest_minutes"):limits.append(f"午休≥{s['f_min_rest_minutes']}分钟")
        if s.get("f_max_daily_hours"):limits.append(f"活动≤{s['f_max_daily_hours']:g}小时/日")
        if s.get("f_strict_accessibility"):limits.append("无障碍硬需求")
        explicit_mode=from_text.get("transport_mode")
        selected_mode=next((k for k,v in long_haul.MODE_LABELS.items() if v==s.get("f_transport_mode")),"")
        transport_conflict=""
        if from_text.get("transport_conflict") and not local:
            transport_conflict="旅行想法涉及不同的跨城方式，目前只支持同一往返交通方式；请把去返方式统一后再规划。"
        elif explicit_mode and not local and explicit_mode!=selected_mode:
            transport_conflict="想法写的是"+long_haul.MODE_LABELS[explicit_mode]+"，下拉选择为"+str(s.get("f_transport_mode"))+"；请统一出行方式后再开始。"
        elif explicit_mode and local and origin:
            st.caption("想法含跨城交通，但你已选择仅规划当地段；本次不会计入往返。")
        if transport_conflict:st.markdown('<div class="trip_hint">'+escape(transport_conflict)+"</div>",unsafe_allow_html=True)
        if s.get("_origin_scope_conflict"):st.markdown('<div class="trip_hint">'+escape(s["_origin_scope_conflict"])+"</div>",unsafe_allow_html=True)
        with st.container(key="trip_review"):
            left,right=st.columns([4,1.2],vertical_alignment="center")
            with left:
                st.markdown(f'<div class="trip-review-kicker">确认本次旅行</div><div class="trip-review-title">{escape(trip_line)}</div><div class="trip-review-detail">{escape(logistics)}</div><div class="trip-review-preferences">{escape(preferences+(" · "+" · ".join(limits) if limits else ""))}</div>',unsafe_allow_html=True)
            with right:
                start=st.button("生成草稿" if config.draft_only() else "开始规划",key="trip_go",type="primary",width="stretch")
        if start:
            s.pop("_form_hint", None)
            absent = [
                x for x in ("目的地" if not dest else "", "出发地" if not origin else "") if x
            ]
            if absent:
                s["_form_hint"] = "还差" + "和".join(absent) + "。已在当地？出发地可选「仅规划市内」。"
            elif transport_conflict:
                s["_form_hint"]=transport_conflict
            elif s.get("_adjusted_input"):
                s.pop("_adjusted_input", None)
                s["_form_hint"] = "部分输入超出允许范围，请确认自动调整后的值，再点击开始规划。"
            elif s.get("f_strict_accessibility") or "无障碍" in (from_text.get("hard") or []):
                from . import accessibility_evidence
                s["_form_hint"] = accessibility_evidence.blocker(access_context)
            elif (food_block:=food_safety.blocker(food_context)):
                s["_form_hint"]=food_block
            elif not missing:
                s["_run_now"] = True
                st.rerun()
            else:
                s["_form_hint"] = "当前没有连接规划服务。可在下方打开示例行程，体验时间调整和导出。"
        if s.get("_form_hint"):
            st.markdown(
                '<div class="trip_hint">' + escape(s["_form_hint"]) + "</div>", unsafe_allow_html=True
            )
        if config.draft_only():
            st.caption("已选择智谱 · 未连接地图服务，仅生成市内参考草稿，费用不含住宿和交通。")
    # Widget keys disappear on pages that don't render them. Retain the draft separately.
    # 场景及无障碍开关不写入自动历史；仅用户主动保存常用限制时才持久化。
    s["_form_draft"] = {k: s[k] for k in list(s) if k.startswith("f_")}
    _persist_form({k:v for k,v in s["_form_draft"].items()
                   if k not in ("f_scenarios", "f_strict_accessibility")})


def open_detail(card):
    """整卡点击进详情：先看图文与实拍，再在详情里决定要不要套用这条路线。"""
    st.session_state["_open_detail"] = str(card.get("key") or "")


def choose_template(card):
    s = st.session_state
    s["_pending_preset"] = card
    s.pop("_form_hint", None)
    go("home")


def cards(find, demo_fn, missing, featured=None):
    s = st.session_state
    preset_id = s.get("_selected_route")
    selected = next((c for c in featured if c["key"] == preset_id), None)
    if selected:
        if preset_id in ROUTES:
            label, _, _, days = ROUTES[preset_id]
        else:
            city = selected["payload"].get("city") or ""
            n = int(selected["payload"].get("days") or 2)
            label = selected["title"]
            days = [(f"{city}经典景点", "午餐与休息") for _ in range(n)]
        with st.container(key="trip_example"):
            h, c = st.columns([3, 1], vertical_alignment="center")
            h.markdown(f"**{label} · 原路线参考**")
            if c.button("打开示例行程", key="use_example", width="stretch"):
                demo_fn(find(preset_id))
            for n, pair in enumerate(days, 1):
                st.markdown(
                    f'<div class="trip_pair"><b>第 {n} 天</b>{pair[0]}　·　{pair[1]}</div>',
                    unsafe_allow_html=True,
                )
            st.caption("示例使用原路线的天数和人数。点击上方「开始规划」，按修改后的条件生成新行程。")
    featured = featured or []
    with st.container(key="trip_pickhead"):
        title, action = st.columns([4, 1], vertical_alignment="center")
        title.markdown(
            '<div class="trip_heading">本月热门路线</div>'
            '<div class="trip_sub">按月轮换 · 随季节推荐</div>',
            unsafe_allow_html=True,
        )
        action.button(
            "全部路线", key="more_routes", on_click=go, args=("filter",), type="tertiary", width="stretch"
        )
    with st.container(key="trip_cards"):
        st.markdown(
            "<style>.route-detail{font-size:12px;font-weight:700;color:#0F8A72;margin:2px 0 6px}</style>",
            unsafe_allow_html=True,
        )
        cols = st.columns(max(1, len(featured)))
        for i, col, item in zip(range(len(featured)), cols, featured):
            days = int((item["payload"] or {}).get("days") or 0)
            src = item.get("img") or ""
            with col, st.container(key="route_feat_" + str(i)):
                st.markdown(
                    f'<div class="route-card hot">'
                    f'<div class="routephoto" style="background-image:url({src})">'
                    f"<span>{days} 天 {max(days-1, 0)} 晚</span>"
                    f'<em class="route-badge">🔥 本月热门</em></div>'
                    f'<div class="routename">{item["title"]}</div>'
                    f'<div class="routeline">{item["desc"]}</div>'
                    '<div class="routeavg">套用后按出行日期重新核价</div>'
                    "<div class='route-detail'>👁 点卡片看详情</div></div>",
                    unsafe_allow_html=True,
                )
                # 这排卡片的按钮被 CSS 铺满整张卡（透明度 0），所以点卡片=进详情，
                # 套用改由详情弹窗里的「套用路线并修改条件」完成，和「发现路线」保持一致
                st.button(
                    "看详情 · " + item["title"],
                    key="choose_feat_" + str(i),
                    on_click=open_detail,
                    args=(item,),
                    width="stretch",
                )
    if missing:
        with st.expander("试用模式 · 查看配置说明"):
            st.warning("缺少密钥。通过启动器连接智谱可生成草稿，另配腾讯位置服务或高德 Web 服务 Key 可查询地点与路线。")
            st.caption("选择一条热门路线，再点击「打开示例行程」可离线体验。")


def sample(card, start):
    """可操作的离线示例，使用独立标识，不冒充实时规划。"""
    p = dict(card["payload"])
    if card["key"] in ROUTES:
        title, _, _, pairs = ROUTES[card["key"]]
    else:
        title = card["title"]
        n = int(p.get("days") or 2)
        city = p.get("city") or ""
        pairs = [(f"{city}经典景点", "午餐与休息") for _ in range(n)]
    p.update(start_date=start.isoformat(), days=len(pairs), origin=p["city"])
    p["preferences"] = "、".join(p.get("preferences") or [])
    from . import budget_intent
    c = agent.build_constraints(p)
    days = []
    for i, (a, b) in enumerate(pairs):
        items = []
        for name, kind, t0, t1, price in (
            (a, "attraction", "09:30", "11:30", 40),
            ("午餐与休息", "food", "12:00", "13:30", 55),
            (b, "rest" if "休息" in b else "attraction", "14:30", "16:00", 0),
        ):
            items.append(
                dict(
                    name=name,
                    type=kind,
                    start=t0,
                    end=t1,
                    cost=price * c["people"],
                    note="体验数据，时间和花费仅供演示。",
                    transport="",
                    open_time="",
                )
            )
        days.append(
            dict(
                day=i + 1,
                date=(start + timedelta(days=i)).isoformat(),
                items=items,
                weather_note="未查询天气",
            )
        )
    it = dict(
        city=c["city"],
        days=days,
        summary=title + " · 离线示例。仅演示市内安排，未查询天气、票务、开放时间和交通。",
        tips=[],
    )
    result = dict(
        status="ok",
        constraints=c,
        itinerary=it,
        example=True,
        issues=[],
        iterations=0,
        tool_calls=0,
        elapsed=0,
        trace=[],
        budget=tools.apply_cap(tools.summarize_cost(it), budget_intent.effective_cap(c)),
    )
    result["markdown"] = agent.render_markdown(result)
    return result
