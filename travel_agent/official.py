"""读取地图提供的商家公开网页。只识别明确写出单位与计价口径的价格。"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import ssl
from statistics import median
from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3

from .hotels import wikidata

# 地图缺少官网或只提供首页时补充的官方深链接，不存价格。
PAGES = {
    ("珠海", "古元美术馆"): "https://www.zhuhai.gov.cn/xw/ztjj/zhszdlyxxgkzl/whjgxxgk/msggwgk/bszn/content/post_3900643.html",
    ("巴黎", "Trésor de Notre-Dame"): "https://www.notredamedeparis.fr/visiter/visiter-le-tresor/",
    ("珠海", "珠海博物馆"): "https://www.zhmuseum.org.cn/fuwu/canguanzixun",
    ("珠海", "珠海规划展览馆"): "https://www.zhghzlg.com/show.php?id=114",
    ("巴黎", "Au Bougnat"): "https://aubougnat.com/la-carte/",
    ("巴黎", "Conciergerie"): "https://www.paris-conciergerie.fr/visiter/informations-pratiques",
    ("巴黎", "Musée de Cluny"): "https://www.musee-moyenage.fr/informations-pratiques",
    ("巴黎", "Musée Gustave Moreau"): "https://musee-moreau.fr/fr/horaires-et-tarifs",
}
MAX_BYTES = 1_000_000


def safe_url(value):
    if not isinstance(value, str) or not value or len(value) > 1500 or re.search(r"""[\s\\<>"'()|\x00-\x1f]""", value):
        return ""
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if parts.scheme not in ("http", "https") or parts.port or "@" in parts.netloc:
            return ""
        if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host):
            return ""
        if host.endswith((".internal", ".localhost", ".local", ".invalid")):
            return ""
        return parts._replace(scheme="https", fragment="").geturl()
    except ValueError:
        return ""


def _site(url):
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _read(url):
    """仅访问经过校验的公网地址。连接固定 IP，TLS 仍核验域名。"""
    for _ in range(3):
        url = safe_url(url)
        if not url:
            return "", ""
        parts = urlsplit(url)
        host = parts.hostname
        addresses = [ipaddress.ip_address(r[4][0]) for r in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
        if not addresses or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses):
            return "", ""
        ip = min(addresses, key=lambda a: a.version)
        pool = urllib3.HTTPSConnectionPool(str(ip), port=443, server_hostname=host, assert_hostname=host,
                                          cert_reqs=ssl.CERT_REQUIRED, ca_certs=certifi.where())
        try:
            path = (parts.path or "/") + (("?" + parts.query) if parts.query else "")
            with pool.urlopen("GET", path, headers={"Host": host, "Accept-Encoding": "identity",
                              "User-Agent": "TravelAgent/1.0 (+https://github.com/Dwy0418/travel-agent)"},
                              retries=False, redirect=False, preload_content=False,
                              timeout=urllib3.Timeout(connect=3, read=4, total=6)) as response:
                if response.status in (301, 302, 303, 307, 308):
                    new = safe_url(urljoin(url, response.headers.get("Location", "")))
                    if not new or _site(new) != _site(url) or url == new:
                        return "", ""
                    url = new
                    continue
                content = response.headers.get("Content-Type", "").lower()
                if response.status != 200 or "text/html" not in content or response.headers.get("Content-Encoding", "identity") != "identity":
                    return "", ""
                raw = response.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    return "", ""
                encoding = "gb18030" if re.search(r"gbk|gb2312|gb18030", content) else "utf-8"
                return url, raw.decode(encoding, "replace")
        finally:
            pool.close()
    return "", ""


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.chunks, self.links = [], []
        self.skip = 0
        self.structured = []
        self.ld = False

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.ld = dict(attrs).get("type") == "application/ld+json"
        if tag in ("script", "style", "noscript", "template", "svg"):
            self.skip += 1
        if tag == "a" and not self.skip:
            self.links.append(dict(attrs).get("href") or "")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template", "svg"):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if self.ld and self.skip:
            self.structured.append(data)
        if not self.skip and data.strip():
            self.chunks.append(data.strip())


_MONEY = r"(?:(?:¥|￥|CNY|RMB|€|EUR|GBP|£)\s*\d+(?:[.,]\d{1,2})?(?![\d.,])|\d+(?:[.,]\d{1,2})?\s*(?:元|CNY|RMB|EUR|€|GBP|£))"
_FOOD = r"(?:人均(?:消费|价格|费用|餐费)?|每位价格|prix moyen(?: par personne)?|average (?:price|spend) per person)"
_TICKET = r"(?:成人(?:门票|票价|票)|全价票|tarif individuel|plein tarif|tarif plein|adult(?: admission| ticket)?s?|full price)"
_FREE = re.compile(r"免费向(?:社会)?(?:全体)?公众开放|(?:本馆|本展馆|博物馆|所有展区)(?:实行|常年|永久|向公众)?免费(?:开放|参观)|"
                   r"免费开放对象[：: ]*社会全体|(?:^|[。；\n])门票[：: ]*免费(?!给|对象|政策)|"
                   r"(?:entrée (?:libre et )?gratuite|free admission) (?:pour tous|for all)|"
                   r"accès au (?:mémorial|musée|monument) est gratuit(?: sans réservation)?(?=[.!]|$)", re.I)


def extract(text, kind):
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(\d+)€(\d\d)\b", r"\1.\2€", text)
    prefix = _FOOD if kind == "food" else _TICKET
    matches = list(re.finditer(prefix + r"\s*[:：\-]?\s*(" + _MONEY + ")", text, re.I))
    if kind == "food":
        matches.extend(re.finditer(r"(" + _MONEY + r")\s*(?:/人|/位|par personne|per person)\b", text, re.I))
    prices = set()
    for m in matches:
        before = text[max(0, m.start() - 24):m.start()]
        after = text[m.end():m.end() + 24]
        if re.search(r"团体|讲解|儿童|enfant|groupe|reduced|group|student|supplément|deposit|订金|定金", before, re.I):
            continue
        if re.match(r"\s*(?:起|至|[-~–—]|/小时|/团|儿童|per hour|par groupe|pour les|for children)", after, re.I):
            continue
        value = m[1].upper()
        currency = "EUR" if "€" in value or "EUR" in value else "GBP" if "£" in value or "GBP" in value else "CNY"
        number = float(re.search(r"\d+(?:[.,]\d{1,2})?", value)[0].replace(",", "."))
        if number > 0:
            prices.add((number, currency))
    if kind == "attraction" and _FREE.search(text):
        return None if prices else (0, "CNY")
    return next(iter(prices)) if len(prices) == 1 else None


def menu_reference(chunks):
    """有独立主菜栏目且至少三款时，用中位数做一人一份的点餐估算。"""
    start = re.compile(r"(?:plats(?: principaux)?|main courses?|mains|主菜|主食)", re.I)
    end = re.compile(r"(?:desserts?|boissons?|drinks?|fromages?|甜品|甜点|饮品|饮料)", re.I)
    inside, amounts, currencies = False, [], set()
    for chunk in chunks:
        if start.fullmatch(chunk):
            inside = True
        elif inside and end.fullmatch(chunk):
            if len(amounts) >= 3 and len(currencies) == 1:
                return median(amounts), currencies.pop()
            return None
        elif inside:
            if re.search(r"\+|supplément|pour \d|/kg|/100g|双人|每斤|时价|à partager|to share", chunk, re.I):
                return None
            if len(chunk) > 160:
                continue
            price = re.fullmatch(r"(?:[^\d€￥¥£]+?\s+)?(" + _MONEY + r")", chunk)
            if price:
                parsed = extract("人均 " + price[1], "food")
                if parsed:
                    amounts.append(parsed[0])
                    currencies.add(parsed[1])
    return None


def price_page(poi, city):
    return PAGES.get((city.removesuffix("市"), poi.get("name")))


def lookup(poi, city, kind):
    """最多读取两个页面。网页只参与规则解析，不发送给模型。"""
    direct = price_page(poi, city)
    menu = safe_url(poi.get("menu")) if kind == "food" else ""
    homepage = safe_url(poi.get("website"))
    queue = list(dict.fromkeys(filter(None, (direct, menu, homepage))))
    if not queue and poi.get("wikidata"):
        site = safe_url(wikidata("P856", qid=poi["wikidata"]))
        if site:
            queue.append(site)
    pattern = r"menu|carte|carta" if kind == "food" else r"tarif|informations-pratiques|admission|ticket|price|canguan"
    seen = set()
    reference = None
    while queue and len(seen) < 2:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            final, html = _read(url)
            if not html:
                continue
            page = Page()
            page.feed(html)
            price = extract(" ".join(page.chunks), kind)
            if price:
                return (*price, final, False)
            if kind == "food":
                # A separately priced individual main dish is a meal estimate, not average spend.
                main = menu_reference(page.chunks)
                if not main:
                    dishes = re.findall(r"\b(?:bent[oō]|bento)\s+sur place(?: ou à emporter)?\s+(\d+(?:[.,]\d{1,2})?)\s*€", " ".join(page.chunks),re.I)
                    if len(dishes)==1:
                        main = (float(dishes[0].replace(",",".")), "EUR")
                if main:
                    reference = (*main, final, True)
            for href in page.links:
                if re.search(pattern, href, re.I):
                    link = safe_url(urljoin(final, href))
                    if link and link not in seen and _site(link) == _site(final):
                        queue.append(link)
        except (urllib3.exceptions.HTTPError, OSError, ValueError, UnicodeError, AssertionError):
            continue
    return reference



def room_offer(poi, check_in, people, rooms):
    """Only accept a dated, occupancy-specific room offer from the property's own site."""
    homepage = safe_url(poi.get("website"))
    if not homepage or not check_in or rooms != 1:
        return None
    try:
        url, html = _read(homepage)
        page = Page()
        page.feed(html)
        for block in page.structured:
            data = json.loads(block)
            if not isinstance(data, dict):
                continue
            for room in data.get("@graph", [data]):
                if not isinstance(room, dict) or room.get("@type") != "HotelRoom":
                    continue
                occupancy = room.get("occupancy") or {}
                if not isinstance(occupancy, dict) or str(occupancy.get("value")) != str(people):
                    continue
                offers = room.get("offers") or []
                for offer in offers if isinstance(offers,list) else [offers]:
                    if not isinstance(offer,dict) or offer.get("availabilityStarts") != check_in.isoformat():
                        continue
                    if offer.get("availabilityEnds") != (check_in + timedelta(days=1)).isoformat():
                        continue
                    if offer.get("priceCurrency") in ("EUR","CNY","GBP") and float(offer.get("price",0)) > 0:
                        return offer["price"],offer["priceCurrency"],url
    except (urllib3.exceptions.HTTPError,OSError,ValueError,TypeError,KeyError,OverflowError):
        return None
    return None
