"""Pure scope/mode provenance for the planner, without silent route downgrade."""
from . import config,long_haul,natural

LOCAL_SENTINELS=("仅规划市内","市内","本地","仅规划当地")


def _same(a,b):
    a=str(a or "").strip().removesuffix("市")
    b=str(b or "").strip().removesuffix("市")
    return bool(a and b and a==b)


def details(raw, *, parsed=None):
    raw=raw or {};request=str(raw.get("request") or raw.get("idea") or "")
    parsed=parsed if parsed is not None else natural.extract_all(request)
    city=str(raw.get("city") or "").strip()
    origin=str(raw.get("origin") or "").strip() or str(parsed.get("origin") or "").strip()
    # Local words alone must not erase an already specified cross-city origin
    # (e.g. "深圳去北京，只玩市区" still needs the intercity travel).
    local=bool(raw.get("local_only") is True or origin in LOCAL_SENTINELS or _same(origin,city)
               or (not origin and natural.local_scope_intent(request.replace("只玩市区",""))))
    overseas=config.is_overseas(city)
    reference_scope=bool(raw.get("scope_reference") is True or (not local and (not origin or overseas)))
    origin_issue=""
    if raw.get("scope_reference") is True:
        origin_issue="请确认实际出发地或明确选择仅规划当地；当前出行范围仍是参考。"
    elif not local and not origin:
        origin_issue="请先选择实际出发地；已经在目的地的旅客请明确选择仅规划当地，不会默认省略往返。"
    elif not local and overseas:
        origin_issue="境外目前仅支持当地行程，不会把跨境往返假作已包含；请明确选择仅规划当地或调整目的地。"
    chosen=str(raw.get("transport_mode") or "").strip()
    selected=chosen if chosen in long_haul.MODE_LABELS else next(
        (code for code,label in long_haul.MODE_LABELS.items() if label==chosen),None)
    intent=natural.transport_intent(request,origin,city)
    mode=selected or (intent["mode"] if not local else None) or long_haul.DEFAULT_MODE
    mode_issue=""
    if not local:
        if raw.get("transport_reference") is True:
            mode_issue="往返交通方式仍未确认，请统一并选择实际方式。"
        elif intent["conflict"]:
            mode_issue="想法涉及不同跨城方式，目前只支持同一往返方式；请先统一去返方式。"
        elif chosen and selected is None:
            mode_issue="请选择支持的往返交通方式，不能默认改成高铁或其他方式。"
        elif chosen and intent["mode"] and selected!=intent["mode"]:
            mode_issue="想法写的是"+long_haul.mode_label(intent["mode"])+"，但所选往返方式不同；请统一确认。"
    return dict(origin=city if local or overseas else origin,local_only=local,
                scope_reference=reference_scope,transport_reference=bool(mode_issue),
                transport_mode=mode,local_drive_intent=bool(not overseas and (intent["local_self_drive"] or (local and intent["mode"]=="self_drive"))),
                issue=origin_issue or mode_issue)


def issue(raw, *, parsed=None):
    return details(raw,parsed=parsed)["issue"]
