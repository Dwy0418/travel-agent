"""Scoped, official identity distinctions for umbrella museum campuses."""
import re

HAKKA_MAIN_NAMES=("中国客家博物馆","广东中国客家博物馆","客家博物馆")
HAKKA_MAIN_ALTERNATE="广东中国客家博物馆主馆"
HAKKA_LOCATION="https://www.kjbwg.cn/zwgk/gk/jtlx/index.htm"
HAKKA_STRUCTURE="https://www.kjbwg.cn/zwgk/gk/jggk/index.htm"

def main_alias(name):
    normalized=re.sub(r"[\s()（）·-]", "", str(name or ""))
    return normalized.removesuffix("主馆") in HAKKA_MAIN_NAMES

def match(keyword, poi):
    """None: no scoped rule. False: not the requested main exhibition venue."""
    if not main_alias(keyword):
        return None
    if not main_alias(poi.get("name")):
        return False
    region=str(poi.get("query_city") or "")
    if region and not any(token in region for token in ("梅州","梅江")):
        return False
    address=str(poi.get("address") or "")
    if any(token in address for token in ("恩元第","黄遵宪","人境庐","荣禄第","东山小溪唇")):
        return False
    number=re.search(r"东山大道\s*(\d+)\s*号",address)
    return not number or number.group(1)=="2"
