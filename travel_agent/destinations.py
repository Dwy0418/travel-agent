"""用户点名的景点与跨城目的地。只提取肯定的明确去处，不猜行程。"""
from __future__ import annotations

import re

from . import regions

# 地图检索地理提示，不是候选坐标、门票或开放时间。真正 POI 仍需地图返回。
SIGHT_CITY_HINTS = {
    "天山天池": "阜康市", "喀纳斯": "布尔津县", "喀纳斯景区": "布尔津县", "喀纳斯湖": "布尔津县", "喀纳斯湖边观景台": "布尔津县",
    "禾木": "布尔津县", "禾木风景区": "布尔津县", "禾木景区": "布尔津县",
    "五彩滩": "布尔津县", "可可托海": "富蕴县", "可可托海景区": "富蕴县",
    "世界魔鬼城": "克拉玛依市", "乌尔禾魔鬼城": "克拉玛依市",
    "赛里木湖": "博乐市", "赛里木湖景区": "博乐市", "那拉提草原": "新源县",
    "独山子大峡谷": "克拉玛依市", "独山子大峡谷景区": "克拉玛依市",
    "可可托海风景区": "富蕴县", "可可苏里景区": "富蕴县", "可可苏里湖": "富蕴县",
    "六星街": "伊宁市", "六星街景区": "伊宁市", "汉家公主纪念馆": "伊宁市", "黑油山": "克拉玛依市",
    "乌伦古湖黄金海岸景区": "福海县", "可可托海国家矿山公园": "富蕴县", "可可托海国家矿山公园景区": "富蕴县",
}
_CITY_NAMES = {name.removesuffix("市"): name for cities in regions.PROVINCE_CITIES.values()
               for name in cities if name.endswith("市")}
_GO = r"(?:必须景点[：:]?|必去景点[：:]?|必须地点[：:]?|必去地点[：:]?|一定要去|必须要去|必须去|想要去|我想去|想去|必去|计划去|希望去|还要去|还想去|参观|游览|打卡|去)"
_STOP = re.compile(r"([，,。；;！!？?\n]|但是|不过|而是)")
_NEGATIVE = re.compile(r"^(?:我们|我|也|还|请|另外|同时|并且|务必|尽量|绝对|但|再|就|千万)*(?:不想去|不要|禁止|不去|不需要|无需|不用|不必|没必要|不考虑|不安排|不参观|别|避开|避免|排除|取消|拒绝|不能)\s*")
_NEGATIVE_ACTION = re.compile(r"^(?:硬塞|加入|安排|前往|参观|游览|打卡|去|进入)+")

_GENERIC = {"景点", "公园", "博物馆", "美术馆", "室内", "户外", "海边", "草原", "雪山",
            "古镇", "寺庙", "山", "附近", "市区", "市内", "郊区", "当地", "夜市", "商场"}
_SIGHT_SUFFIX = re.compile(r"(?:景区|景点|天池|水库|湖|山|峡谷|草原|古城|古镇|遗址|基地|寺|塔|宫|陵|博物馆|博物院|公园|乐园|纪念馆|动物园|美术馆|海滩|岛|瀑布|大峡谷|老街|大桥|长城)$")


def _target(value, base):
    name = re.sub(r"^(?:也|还|再|顺便|然后|以及|和|及)*" + _GO, "", value.strip())
    name = re.sub(r"(?:玩(?:一|两|二|三|半|\d+)天|一日游|半日游|玩一下|看看|走走|打卡|游玩|旅游|玩)$", "", name).strip()
    if (not re.fullmatch(r"[\u4e00-\u9fff]{2,18}", name) or name in _GENERIC
            or any(word in name for word in ("相关", "地方", "之类", "附近", "一些", "几个", "适合", "人少", "好玩", "随便", "特色", "推荐"))):
        return None
    city = _CITY_NAMES.get(name.removesuffix("市"))
    if city:
        if city.removesuffix("市") == base.removesuffix("市"):
            return None
        return {"name": name.removesuffix("市"), "kind": "city", "city": city}
    if any(name.startswith(w) for w in ("吃", "住", "看", "体验", "尝", "拍", "逛", "不", "别", "少", "带", "想", "预算", "安排")):
        return None
    return {"name": name, "kind": "sight", "city": SIGHT_CITY_HINTS.get(name, base)}


def extract(request: str, must_do: str, base: str, *, explicit_only=False) -> list[dict]:
    """Recognize affirmative destinations, never infer a prohibited venue as a visit."""
    targets = []
    excluded = set()
    for text, explicit in ((str(request or ""), False), (str(must_do or ""), True)):
        continuing = False
        negative = False
        for clause in _STOP.split(text):
            if clause in ("。","；",";","！","!","？","?","\n","但是","不过","而是"):
                continuing=negative=False
                continue
            if clause in ("，",","):continue
            clause = clause.strip()
            if not clause:
                continue
            if "或者" in clause or "或" in clause:
                if not (_NEGATIVE.match(clause) or negative):
                    continuing = False
                    continue
            pieces = re.split(r"[、＋+]|(?:以及|和|及|或者|或)", clause)
            for piece in pieces:
                piece = piece.strip()
                neg = _NEGATIVE.match(piece)
                match = re.search(_GO, piece)
                if neg:
                    negative = True
                    continuing = False
                    body = _NEGATIVE_ACTION.sub("", piece[neg.end():])
                elif match and re.search(r"(?:不|别|不要|不想|不必|没必要|无需|不用|避开)\s*$", piece[:match.start()]):
                    negative = True
                    continuing = False
                    body = piece[match.end():]
                elif match:
                    negative = False
                    body = piece[match.end():]
                elif negative or explicit or continuing:
                    body = piece
                else:
                    continue
                target = _target(body, base)
                if negative:
                    if target:
                        excluded.add(target["name"])
                    # Negative context must never become an implicit affirmative list.
                    continue
                if target and (match or explicit or target["kind"] == "city" or target["name"] in SIGHT_CITY_HINTS or _SIGHT_SUFFIX.search(target["name"])):
                    continuing = True
                    if (explicit or not explicit_only) and not any(t["name"] == target["name"] for t in targets):
                        targets.append(target)
                else:
                    continuing = False
    return [t for t in targets if t["name"] not in excluded]

def affirmative_text(text: str) -> str:
    """Keep raw positive experiences while excluding prohibited list fragments."""
    result=[]
    negative=False
    for piece in re.split(r"[，,。；;！!？?、＋+\n]|但是|不过|而是",str(text or "")):
        piece=piece.strip()
        if not piece:
            continue
        if _NEGATIVE.match(piece):
            negative=True
        elif re.search(_GO,piece):
            negative=False
        if not negative:
            result.append(piece)
    return "、".join(result)


def matches(target: dict, item: dict) -> bool:
    if target.get("kind") == "city":
        # 仅使用来自地图查询范围的结构化城市标识，避免把同名餐厅当作跨城。
        return (str(item.get("query_city") or "").removesuffix("市")
                == str(target["city"]).removesuffix("市"))
    from . import geo_map
    return geo_map.matches_sight(target["name"], item)
