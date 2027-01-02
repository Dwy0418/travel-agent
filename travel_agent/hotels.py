"""Xotelo 公开目录和按日房价。城市标识只定位目录，价格始终按行程查询。"""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import timedelta

import requests

from . import config, osm_map, tools

BASE = "https://data.xotelo.com/api/"
# 仅缓存公开目的地标识。其他城市从 Wikidata 的 Tripadvisor ID 获取。
LOCATION_IDS = {"珠海": "g297418", "zhuhai": "g297418", "巴黎": "g187147", "paris": "g187147",
                # Tripadvisor 公开城市目录标识，不是房价。
                # https://www.tripadvisor.com/Hotels-g297466-Urumqi_Xinjiang_Uygur-Hotels.html
                # https://www.tripadvisor.com/Hotels-g303778-Turpan_Xinjiang_Uygur-Hotels.html
                "乌鲁木齐": "g297466", "urumqi": "g297466",
                "吐鲁番": "g303778", "turpan": "g303778",
                # https://cn.tripadvisor.com/Hotels-g635520-Meizhou_Guangdong-Hotels.html
                "梅州": "g635520", "meizhou": "g635520"}


def wikidata(field, *, title="", qid=""):
    if qid and not re.fullmatch(r"Q\d+", qid):
        return ""
    if not title and not qid:
        return ""
    params = {"ids": qid} if qid else {
        "sites": "zhwiki" if re.search(r"[\u4e00-\u9fff]", title) else "enwiki", "titles": title,
    }
    try:
        response = requests.get("https://www.wikidata.org/w/api.php", params=dict(
            params, action="wbgetentities", format="json", props="claims", redirects="yes"),
            headers={"User-Agent": "TravelAgent/1.0 (https://github.com/Dwy0418/travel-agent)"}, timeout=4)
        response.raise_for_status()
        entity = next(iter(response.json()["entities"].values()))
        for claim in entity["claims"].get(field, []):
            if claim["rank"] != "deprecated":
                return str(claim["mainsnak"]["datavalue"]["value"])
    except (requests.RequestException, ValueError, AttributeError, TypeError, KeyError, StopIteration):
        pass
    return ""


def _name(text):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKD", text or "").casefold())


def _catalog_rows(loc):
    """Retry the public hotel directory, keeping only a recent successful public catalog as fallback."""
    import json,time,os
    from . import store
    cached=store.data_dir()/"hotel_catalog"/(loc+".json")
    try:
        data=tools._get_json(BASE+"list",{"location_key":loc,"limit":100},timeout=(5,12),retries=1)
        rows=(data.get("result") or {}).get("list") or []
        if not data.get("error") and isinstance(rows,list) and rows:
            if not os.environ.get("CI"):
                try:
                    cached.parent.mkdir(parents=True,exist_ok=True);cached.write_text(json.dumps(rows,ensure_ascii=False),encoding="utf-8")
                except OSError:pass
            return rows
    except (tools.ToolError,AttributeError,TypeError):pass
    if not os.environ.get("CI"):
        try:
            if cached.is_file() and time.time()-cached.stat().st_mtime<86400:
                rows=json.loads(cached.read_text(encoding="utf-8"))
                if isinstance(rows,list):return rows
        except (OSError,ValueError):pass
    return []


def catalog(city, center, map_hotels):
    """只把目录中有精确坐标的酒店加入候选。同店名称和距离均吻合才合并地图信息。"""
    loc = LOCATION_IDS.get(city.strip().removesuffix("市").casefold()) or wikidata("P3134", title=city) or (wikidata("P3134", title=city.removesuffix("市")) if city.endswith("市") else "")
    if re.fullmatch(r"\d+", loc):
        loc = "g" + loc
    if not re.fullmatch(r"g\d+", loc):
        return []
    rows=_catalog_rows(loc)
    if not rows:return []
    from . import place_sources
    known={r["catalog_key"]:r for r in place_sources.RECORDS if r.get("catalog_key")}
    found = []
    overseas = config.is_overseas(city)
    for row in rows:
        try:
            key, name = row["key"], row["name"].strip()
            if not name or len(name) > 120 or not re.fullmatch(loc + r"-d\d+", key):
                continue
            lng, lat = float(row["geo"]["longitude"]), float(row["geo"]["latitude"])
            if not (-180 <= lng <= 180 and -90 <= lat <= 90):
                continue
            if not overseas:
                lng, lat = osm_map.wgs_to_gcj(lng, lat)
            distance = tools.haversine_m(*center, lng, lat)
            if distance > 15000:
                continue
            link = row.get("url") or ""
            if not re.fullmatch(r"https://www\.tripadvisor\.com/Hotel_Review-" + key + r"-Reviews[-\w.]*\.html", link):
                link = ""
            identity=known.get(key)
            if identity and name not in identity["names"]:continue
            existing = next((p for p in map_hotels
                             if (_name(name) in (_name(p["name"]), _name(p.get("name_en"))) or (identity and p["name"] in identity["names"]))
                             and (not identity or (p.get("hotel_key") in (None,"",key) and all(t in str(p.get("address") or "") for t in identity["address_tokens"])))
                             and tools.haversine_m(lng, lat, p["lng"], p["lat"]) <= 1000), None)
            if existing:
                existing["hotel_key"] = key
                existing["hotel_url"] = link
                continue
            if not identity and any(p.get("name") == name for p in map_hotels):
                continue
            found.append((distance, dict(name=name, lng=lng, lat=lat, type="hotel",
                                         hotel_key=key, hotel_url=link, price_source="Xotelo", address=city,
                                         open_time="", cost=None, photos=[])))
        except (TypeError, KeyError, AttributeError, ValueError, OverflowError):
            continue
    return [p for _, p in sorted(found, key=lambda pair: (pair[1]["hotel_key"] not in known,pair[0]))[:6]]


def _quote_live(poi, check_in, people, rooms):
    key = poi.get("hotel_key") or ""
    if not re.fullmatch(r"g\d+-d\d+", key):
        return None, "酒店目录未匹配该店"
    if not (1 <= rooms <= 8 and rooms <= people <= 32):
        return None, "入住人数或房间数超出可查范围"
    params = dict(hotel_key=key, chk_in=check_in.isoformat(),
                  chk_out=(check_in + timedelta(days=1)).isoformat(),
                  adults=people, rooms=rooms, currency="CNY")
    result = tools._get_json(BASE + "rates", params, timeout=10, retries=0)
    data = result.get("result") or {}
    if result.get("error") or any(data.get(k) != params[k] for k in ("chk_in", "chk_out", "currency")):
        return None, "酒店报价的日期或币种未通过核对"
    if any(k in data and str(data[k]) != str(params[k]) for k in ("hotel_key", "adults", "rooms")):
        return None, "酒店或入住条件不匹配"
    offers = []
    for deal in data.get("rates") or []:
        if not isinstance(deal, dict):
            continue
        rate = tools._to_float(deal.get("rate"))
        if rate and math.isfinite(rate) and rate > 0:
            offers.append((rate, str(deal.get("name") or "预订平台")[:45]))
    if not offers:
        return None, "该酒店当晚暂无可核对的房价"
    rate, vendor = min(offers)
    return rate, f"Xotelo · {vendor} · {check_in} 入住，{people} 位成人、{rooms} 间，每间每晚最低参考价，税费以结算为准"


def quote(poi,check_in,people,rooms):
    """Use a recent exact dated provider response only when the live network request fails.

    An explicit sold-out, invalid or mismatched response is never replaced with a stale rate.
    """
    import os,json,time,tempfile,hashlib
    from . import store
    key=poi.get("hotel_key") or ""
    if not re.fullmatch(r"g\d+-d\d+",key) or check_in is None or os.environ.get("CI"):
        return _quote_live(poi,check_in,people,rooms)
    token=f"{key}:{check_in.isoformat()}:{people}:{rooms}:CNY"
    path=store.data_dir()/"hotel_rate_cache"/(hashlib.sha256(token.encode()).hexdigest()+".json")
    try:
        result=_quote_live(poi,check_in,people,rooms)
    except tools.ToolError:
        try:
            cached=json.loads(path.read_text(encoding="utf-8"))
            value=float(cached["value"]);elapsed=time.time()-float(cached["time"])
            if cached.get("token")==token and 0<=elapsed<=1800 and math.isfinite(value) and value>0:
                return value,str(cached["label"])+" · 30分钟内已取得的公开参考报价（网络波动回退）"
        except (OSError,ValueError,TypeError,KeyError):pass
        raise
    if result[0] is not None:
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode="w",encoding="utf-8",suffix=".tmp") as fh:
                json.dump({"token":token,"value":result[0],"label":result[1],"time":time.time()},fh,ensure_ascii=False);name=fh.name
            os.replace(name,path)
        except OSError:pass
    return result
