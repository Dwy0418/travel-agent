"""本地行程与偏好存储：按版本号存 JSON，写入失败不破坏上一份可读存档。

个人数据放在用户目录（可用环境变量 TRAVEL_AGENT_DATA 改），不进项目源码与交付包。
只读写自己定义的 JSON 结构，不执行文件里的任何代码。
"""

from __future__ import annotations

import json
import hashlib
import os
import time
import uuid
from copy import deepcopy
from pathlib import Path

VERSION = 1
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PAYLOAD_BYTES = 20 * 1024 * 1024

#: 分享副本里一律抹掉的字段：私人备注、住址、票务与实时位置
PRIVATE_KEYS = ("note", "notes", "remark", "address", "home", "hotel_address",
                "ticket_no", "order_no", "phone", "lng", "lat", "loc", "_preparation_checked", "done", "visit_id", "visit_progress", "legacy_visits")
#: 行程里必须保留的可核对信息，导入时缺了就拒收
REQUIRED_DAY_KEYS = ("day", "items")


def data_dir() -> Path:
    """个人数据目录：默认用户目录下的 .travel-agent，可用 TRAVEL_AGENT_DATA 覆盖。"""
    raw = os.environ.get("TRAVEL_AGENT_DATA") or ""
    root = Path(raw) if raw else Path.home() / ".travel-agent"
    return root


def _path(name: str) -> Path:
    return data_dir() / name


def _read(name: str) -> dict:
    """读存档；文件坏了返回空结构，不抛异常，也不清掉坏文件（留给用户排查）。"""
    path = _path(name)
    try:
        if not path.exists() or path.stat().st_size > MAX_FILE_BYTES:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(name: str, data: dict) -> tuple[bool, str]:
    """原子写：先写临时文件再替换，失败时上一份存档仍然可读。"""
    root = data_dir()
    path = root / name
    tmp = root / (name + ".tmp")
    try:
        root.mkdir(parents=True, exist_ok=True)
        if path.exists():
            backup = root / (name + ".bak")
            try:
                backup.write_bytes(path.read_bytes())
            except OSError:
                pass
        encoded = json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8")
        if len(encoded) > MAX_FILE_BYTES:
            return False, "本地存档已达到 20MB 上限；请先导出并整理旧行程，原存档没有改动。"
        tmp.write_bytes(encoded)
        os.replace(tmp, path)
        return True, ""
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False, f"没写成存档：{exc}。上一份存档没有改动。"


def _trips() -> dict:
    data = _read("trips.json")
    trips = data.get("trips")
    if not isinstance(trips, list):
        trips = []
    data["version"] = int(data.get("version") or VERSION)
    data["trips"] = trips
    return data


def record_fingerprint(row):
    """Exact local saved record token for a displayed open/remove action."""
    return hashlib.sha256(json.dumps(row,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":")).encode()).hexdigest()


def list_trips() -> list[dict]:
    """已保存行程，新的在前；只返回预览需要的字段。"""
    from . import journal
    rows = []
    for trip in _trips()["trips"]:
        if not isinstance(trip,dict) or not isinstance(trip.get("id"),str):continue
        c = trip.get("constraints") or {};itinerary=trip.get("itinerary") or {}
        if not isinstance(c,dict) or not isinstance(itinerary,dict):continue
        days=itinerary.get("days") or []
        if not isinstance(days,list) or any(not isinstance(d,dict) or not isinstance(d.get("items") or [],list) or any(not isinstance(x,dict) for x in d.get("items") or []) for d in days):continue
        state=trip.get("result_state") or {}
        rows.append({
            "id": trip.get("id"),
            "record_fingerprint": record_fingerprint(trip),
            "name": trip.get("name") or f"{c.get('city','行程')} {c.get('days','')} 天",
            "city": c.get("city", ""),
            "days": c.get("days", 0),
            "start_date": c.get("start_date", ""),
            "people": c.get("people", 0),
            "total": (trip.get("budget") or {}).get("total"),
            "saved_at": trip.get("saved_at", ""),
            "version_of": trip.get("version_of"),
            "edition": journal.edition_id(trip) if isinstance(state,dict) and state.get("release_checked") is True else None,
            "route_title": journal.route_title(trip) if isinstance(state,dict) and state.get("release_checked") is True else None,
            "route_excerpt": list(dict.fromkeys(str(x.get("name")) for d in (trip.get("itinerary") or {}).get("days") or [] for x in d.get("items") or [] if x.get("type")=="attraction" and x.get("name")))[:6],
            "source": trip.get("source"),
            "recorded_release": isinstance(state,dict) and state.get("release_checked") is True,
            "locked": sum(1 for d in (trip.get("itinerary") or {}).get("days") or []
                          for it in d.get("items") or [] if it.get("locked")),
            "reserved": sum(1 for d in (trip.get("itinerary") or {}).get("days") or []
                            for it in d.get("items") or [] if it.get("reserved")),
        })
    return rows


def saved_records():
    """Trusted local explicit save records; never automatic generation history."""
    return deepcopy(_trips()["trips"])


def get_trip(trip_id: str) -> dict | None:
    for trip in _trips()["trips"]:
        if isinstance(trip,dict) and trip.get("id") == trip_id:
            return deepcopy(trip)
    return None


def _recorded_map_sources(result):
    """Use actual recorded providers only; never infer a source from today's configuration."""
    raw=result.get("map_sources") or []
    if isinstance(raw,str):raw=[raw]
    sources=[x for x in raw if isinstance(x,str) and x.strip()] if isinstance(raw,(tuple,list)) else []
    for day in (result.get("itinerary") or {}).get("days") or []:
        for item in day.get("items") or []:
            provider=(item.get("route") or {}).get("provider") or item.get("map_provider")
            if isinstance(provider,str) and provider.strip() and provider not in ("mapped_same_site","estimated","fallback"):
                sources.append(provider)
    return list(dict.fromkeys(sources))


def snapshot_fingerprint(result, params=None):
    """Precise history identity, excluding transient UI traces and rendered prose."""
    fields=("constraints","itinerary","budget","status","release_checked","example","draft","guide_tips","map_sources","map_notice","issues")
    payload=[result.get(key) for key in fields]+[params or {}]
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True,default=str,separators=(",",":")).encode("utf8")).hexdigest()


def _result_state(result: dict) -> dict:
    """Local provenance only; a foreign shared file cannot set this metadata."""
    from . import journal
    released = result.get("release_checked") is True and not journal.release_problems(result)
    return {"status": str(result.get("status") or "needs_adjustment"),
            "issues": deepcopy(result.get("issues") or []), "release_checked": released,
            "guide_tips": deepcopy(result.get("guide_tips") or []),
            "map_sources": _recorded_map_sources(result),
            "map_notice": str(result.get("map_notice") or "")}


def restore_result(trip: dict, *, render=True) -> dict:
    """Resume a local snapshot, rechecking its stored formal status without new bookings."""
    from . import agent, journal
    state = trip.get("result_state") or {}
    if not isinstance(state, dict):
        state = {}
    result = {"status": state.get("status") or "needs_adjustment",
              "itinerary": deepcopy(trip.get("itinerary") or {}),
              "constraints": deepcopy(trip.get("constraints") or {}),
              "budget": deepcopy(trip.get("budget") or {}), "trace": [],
              "issues": deepcopy(state.get("issues") or []), "_local_id": trip.get("id"),
              "example": trip.get("source") == "example",
              "draft": trip.get("source") == "draft",
              "guide_tips": deepcopy(state.get("guide_tips") or []),
              "map_sources": deepcopy(state.get("map_sources") or []),
              "map_notice": str(state.get("map_notice") or "")}
    result["map_sources"]=_recorded_map_sources(result)
    if state.get("release_checked") is True and not journal.release_problems(result):
        result["release_checked"] = True
    elif not result["example"]:
        result["draft"] = True
        result["release_checked"] = False
        notice = "这份存档没有当前有效的正式校验记录；作为草稿查看，不代表可直接执行。"
        if notice not in result["issues"]:
            result["issues"].append(notice)
    params=trip.get("params") or {}
    parent=trip.get("version_of") or (params.get("revision_of") if isinstance(params,dict) else None)
    if isinstance(parent,str) and parent:result["_version_of"]=parent
    if render:result["markdown"] = agent.render_markdown(result)
    return result


def save_revision(result: dict, name: str = "") -> tuple[bool, str]:
    """Explicitly save a separate local version without overwriting the existing one."""
    parent = get_trip(str(result.get("_local_id") or ""))
    if not parent:
        return False, "先保存原方案，再将当前修订另存为独立版本。"
    if all(result.get(key) == parent.get(key) for key in ("constraints", "itinerary", "budget")):
        return False, "当前方案没有变化，无需重复保存。"
    new = deepcopy(result)
    new.pop("_local_id", None)
    new["_version_of"] = parent["id"]
    label=(name or parent.get("name") or "行程").strip()
    if not label.endswith(" · 修订版"):label+=" · 修订版"
    ok, why = save_trip(new, label)
    if ok:
        if result.get("release_checked"):
            from . import preparation_progress
            try:preparation_progress.transfer(result,new)
            except preparation_progress.ProgressError as exc:why=str(exc)
        result["_local_id"] = new["_local_id"]
    return ok, why


def save_trip(result: dict, name: str = "") -> tuple[bool, str]:
    """保存当前行程；同 id 覆盖，保留锁定、预约与最近编辑时间。"""
    if not isinstance(result, dict) or not (result.get("itinerary") or {}).get("days"):
        return False, "这份行程还没有内容，先完成规划再保存。"
    data = _trips()
    trip_id = str(result.get("_local_id") or uuid.uuid4().hex)
    record = {
        "id": trip_id,
        "name": (name or "").strip() or f"{(result.get('constraints') or {}).get('city','行程')} 行程",
        "saved_at": time.strftime("%Y-%m-%d %H:%M"),
        "constraints": deepcopy(result.get("constraints") or {}),
        "itinerary": deepcopy(result.get("itinerary") or {}),
        "budget": deepcopy(result.get("budget") or {}),
        "source": "example" if result.get("example") else ("draft" if result.get("draft") else "model"),
        "result_state": _result_state(result),
    }
    prior = next((t for t in data["trips"] if t.get("id") == trip_id), {})
    version_of = result.get("_version_of") or prior.get("version_of")
    if version_of:
        record["version_of"] = version_of
    trips = [t for t in data["trips"] if t.get("id") != trip_id]
    data["trips"] = [record] + trips
    ok, why = _write("trips.json", data)
    if ok:
        result["_local_id"] = trip_id
    return ok, why or f"已保存到 {data_dir() / 'trips.json'}"


def update_preparation(trip_id: str, checked: dict, current: dict | None = None) -> tuple[bool, str]:
    """Save only the user's preparation marks for an existing saved trip.
    Unsaved/current trips still keep marks in history through push_history.
    """
    data = _trips()
    for trip in data["trips"]:
        if trip.get("id") == trip_id:
            if current is not None:
                def plan_only(itinerary):
                    return {k:v for k,v in (itinerary or {}).items() if k != "_preparation_checked"}
                if (plan_only(trip.get("itinerary")) != plan_only(current.get("itinerary"))
                        or trip.get("constraints") != current.get("constraints")):
                    return True, "当前修订尚未另存；完成标记保留在当前版本，不会改动原存档。"
            trip.setdefault("itinerary", {})["_preparation_checked"] = {
                k: True for k,v in checked.items() if isinstance(k,str) and v is True
            }
            return _write("trips.json", data)
    return True, ""


def rename_trip(trip_id: str, name: str) -> tuple[bool, str]:
    data = _trips()
    for trip in data["trips"]:
        if trip.get("id") == trip_id:
            trip["name"] = (name or "").strip() or trip.get("name", "行程")
            trip["saved_at"] = time.strftime("%Y-%m-%d %H:%M")
            return _write("trips.json", data)
    return False, "没找到这份存档。"


def duplicate_trip(trip_id: str, name: str = "") -> tuple[bool, str]:
    data = _trips()
    for trip in data["trips"]:
        if trip.get("id") == trip_id:
            copy = deepcopy(trip)
            copy["id"] = uuid.uuid4().hex
            copy.pop("version_of", None)
            copy["name"] = (name or "").strip() or (str(trip.get("name") or "行程") + " 副本")
            copy["saved_at"] = time.strftime("%Y-%m-%d %H:%M")
            data["trips"] = [copy] + data["trips"]
            return _write("trips.json", data)
    return False, "没找到这份存档。"


def delete_trip(trip_id: str, *, expected_fingerprint=None, expected_record=None) -> tuple[bool, str]:
    data = _trips()
    if expected_record is not None:
        current=next((t for t in data['trips'] if isinstance(t,dict) and t.get('id')==trip_id),None)
        if not current or record_fingerprint(current)!=expected_record:return False,"本机存档已变化，请刷新并重新确认；未删除。"
    if expected_fingerprint is not None:
        from . import execution
        old=next((t for t in data['trips'] if isinstance(t,dict) and t.get('id')==trip_id),None)
        if not old:return False,"这份本机存档已不在书架。"
        current=restore_result(old,render=False)
        if not current.get('release_checked') or execution.fingerprint(current)!=expected_fingerprint:return False,"本机原件已改变，请重新打开书架并确认要移除的版本；未删除。"
    left = [t for t in data["trips"] if not isinstance(t,dict) or t.get("id") != trip_id]
    if len(left) == len(data["trips"]):
        return False, "没找到这份存档。"
    data["trips"] = left
    return _write("trips.json", data)


def _strip(value, *, private: bool):
    """递归抹掉私人与不便分享的字段；地点名、时间、金额保留。"""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if private and str(key).lower() in PRIVATE_KEYS:
                continue
            out[key] = _strip(item, private=private)
        return out
    if isinstance(value, list):
        return [_strip(x, private=private) for x in value]
    return value


def share_payload(trip: dict, *, private: bool = True) -> dict:
    """导出副本：带版本号与生成时间；private=True 时默认隐藏私人与精确位置。"""
    body = {
        "app": "travel-agent",
        "version": VERSION,
        "kind": "share",
        "exported_at": time.strftime("%Y-%m-%d %H:%M"),
        "trip": _strip(deepcopy(trip), private=private),
    }
    for key in ("result_state", "version_of", "release_checked"):
        body["trip"].pop(key, None)
    if private:
        body["trip"]["name"] = str(trip.get("name") or "行程") + "（脱敏副本）"
        body["note"] = "已隐藏私人备注、精确坐标与住址；时间与地点用于核对，不含票务信息。"
    return body


def check_payload(data: object) -> tuple[bool, str, dict]:
    """校验导入文件：版本、大小、结构；不认识就拒收，绝不覆盖现有存档。"""
    if not isinstance(data, dict):
        return False, "文件内容不是行程副本。", {}
    if data.get("app") not in (None, "travel-agent"):
        return False, "这不是本应用导出的行程文件。", {}
    version = data.get("version")
    if not isinstance(version, int) or version > VERSION:
        return False, f"这份文件版本是 {version!r}，当前只认 {VERSION} 及更早的版本。", {}
    trip = data.get("trip") if "trip" in data else data
    if not isinstance(trip, dict):
        return False, "文件里没有行程内容。", {}
    itinerary = trip.get("itinerary")
    if not isinstance(itinerary, dict) or not isinstance(itinerary.get("days"), list) or not itinerary["days"]:
        return False, "文件里的行程没有可用日期。", {}
    for day in itinerary["days"]:
        if not isinstance(day, dict) or any(k not in day for k in REQUIRED_DAY_KEYS):
            return False, "文件里的行程结构不完整（缺日期或条目）。", {}
        if not isinstance(day.get("items"), list):
            return False, "文件里的行程条目格式不对。", {}
        for item in day["items"]:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                return False, "文件里有条目缺少地点名称。", {}
    return True, "", trip


def import_payload(text: str) -> tuple[bool, str, dict]:
    """导入副本文件：只做 JSON 解析与结构校验，不执行任何代码。"""
    if len(text.encode("utf-8", "ignore")) > MAX_PAYLOAD_BYTES:
        return False, "文件太大，超过 20MB 的行程副本不接收。", {}
    try:
        data = json.loads(text)
    except ValueError as exc:
        return False, f"文件不是合法 JSON：{exc}", {}
    ok, why, trip = check_payload(data)
    if not ok:
        return False, why, {}
    trip = deepcopy(trip)
    for key in ("result_state", "version_of", "release_checked"):
        trip.pop(key, None)
    trip["id"] = uuid.uuid4().hex
    trip["name"] = str(trip.get("name") or "导入的行程")
    trip["imported_at"] = time.strftime("%Y-%m-%d %H:%M")
    return True, "", trip


def add_trip(trip: dict) -> tuple[bool, str]:
    """把导入的副本放进存档，作为新的一份，不覆盖同名的原有行程。"""
    data = _trips()
    data["trips"] = [deepcopy(trip)] + data["trips"]
    return _write("trips.json", data)


PREF_FIELDS = ("enabled", "walk", "food", "budget", "people", "days", "companion",
               "budget_style", "hotel_style", "food_style", "transport_priority", "pace",
               "must_do", "hotel_requirements", "needs_enabled", "max_walk_km",
               "min_rest_minutes", "max_daily_hours", "strict_accessibility")


def prefs() -> dict:
    from . import profile
    data = _read("prefs.json")
    return {
        "needs_enabled": data.get("needs_enabled") is True,
        **profile.normalize_needs(data),
        "enabled": bool(data.get("enabled")),
        "walk": bool(data.get("walk")),
        "food": str(data.get("food") or ""),
        "budget": data.get("budget"),
        "people": data.get("people") or "",
        "days": data.get("days") or "",
        "companion": str(data.get("companion") or ""),
        "budget_style": data.get("budget_style") or "",
        "hotel_style": data.get("hotel_style") or "",
        "food_style": data.get("food_style") or "",
        "transport_priority": data.get("transport_priority") or "",
        "pace": data.get("pace") or "",
        "must_do": str(data.get("must_do") or ""),
        "hotel_requirements": str(data.get("hotel_requirements") or ""),
    }


def save_prefs(values: dict) -> tuple[bool, str]:
    from . import profile
    body = {"version": VERSION, **prefs(), **{k: v for k, v in (values or {}).items() if k in PREF_FIELDS}}
    body.update(profile.normalize_needs(body))
    body["needs_enabled"]=body.get("needs_enabled") is True
    return _write("prefs.json", body)


def clear_needs() -> tuple[bool, str]:
    """Forget operational constraints only; do not change the separate style profile."""
    from . import profile
    return save_prefs({"needs_enabled":False,**profile.NEED_DEFAULTS})


def clear_prefs() -> tuple[bool, str]:
    empty = {k: "" for k in PREF_FIELDS}
    from . import profile
    empty.update({"enabled": False, "walk": False, "budget": None,"needs_enabled":False,**profile.NEED_DEFAULTS})
    return _write("prefs.json", {"version": VERSION, **empty})


# ---------------------------------------------------------------------------
# 最近生成过的行程（历史记录）：刷新 / 关页面 / 重启后都还在，
# 与「已保存」分开——历史是自动留痕，保存是用户主动收藏。
# ---------------------------------------------------------------------------
HISTORY_LIMIT = 20


def history() -> list[dict]:
    """最近生成的行程，新的在前；只返回列表页需要的字段。"""
    data = _read("history.json")
    rows = data.get("trips")
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def history_get(trip_id: str) -> dict | None:
    for row in history():
        if row.get("id") == trip_id:
            return deepcopy(row)
    return None


def push_history(result: dict, params: dict | None = None) -> tuple[bool, str]:
    """把一次生成结果记进历史；同 id 覆盖，最多留 20 条。"""
    if not isinstance(result, dict) or not (result.get("itinerary") or {}).get("days"):
        return False, "这份行程还没有内容。"
    trip_id = str(result.get("_local_id") or uuid.uuid4().hex)
    result["_local_id"] = trip_id
    c = result.get("constraints") or {}
    row = {
        "id": trip_id,
        "saved_at": time.strftime("%Y-%m-%d %H:%M"),
        "name": f"{c.get('city', '行程')} {c.get('days', '')} 天",
        "constraints": deepcopy(c),
        "itinerary": deepcopy(result.get("itinerary") or {}),
        "budget": deepcopy(result.get("budget") or {}),
        "params": deepcopy(params or {}),
        "source": "example" if result.get("example") else ("draft" if result.get("draft") else "model"),
        "result_state": _result_state(result),
    }
    rows = ([row] + [r for r in history() if r.get("id") != trip_id])[:HISTORY_LIMIT]
    # Automatic history is bounded independently of explicit saved trips.
    # Retain the latest actual guide when older image-rich entries fill space.
    retained=[];size=64
    for entry in rows:
        serialized=json.dumps(entry,ensure_ascii=False,indent=1)
        # Embedding in the root list adds two indentation spaces per line.
        addition=len(serialized.encode("utf8"))+2*(serialized.count("\n")+1)+4
        if retained and size+addition>MAX_FILE_BYTES:break
        retained.append(entry);size+=addition
    return _write("history.json", {"version": VERSION, "trips": retained})


def delete_history(trip_id: str) -> tuple[bool, str]:
    rows = history()
    left = [r for r in rows if r.get("id") != trip_id]
    if len(left) == len(rows):
        return False, "历史里没有这一条。"
    return _write("history.json", {"version": VERSION, "trips": left})


def _jsonable(value):
    """Convert form values to the small JSON-safe set accepted by the store."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    iso = getattr(value, "isoformat", None)
    if callable(iso):
        try:
            return iso()
        except (TypeError, ValueError):
            return None
    if isinstance(value, (list, tuple)):
        items = [_jsonable(item) for item in value]
        return [item for item in items if item is not None]
    return None


def last_form() -> dict:
    data = _read("form.json")
    form = data.get("form")
    return form if isinstance(form, dict) else {}


def save_last_form(values: dict) -> tuple[bool, str]:
    """只留 JSON 能表达的标量；控件里的 date / time 统一转成 ISO 字符串。"""
    form = {str(k): _jsonable(v) for k, v in (values or {}).items() if str(k).startswith("f_")}
    form = {k: v for k, v in form.items() if v is not None and v != ""}
    if not form:
        return False, "没有可保存的条件。"
    return _write("form.json", {"version": VERSION, "form": form})
