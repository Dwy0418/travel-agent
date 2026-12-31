"""Keep domestic API sockets direct and reusable without changing system proxy settings."""
from urllib.parse import urlsplit
import os, threading
import requests
from . import config

_local=threading.local()
_DOMESTIC_HOSTS={"restapi.amap.com","apis.map.qq.com","store.is.autonavi.com","open.bigmodel.cn","images.bthhotels.com","dimg04.c-ctrip.com","aos-comment.amap.com","ak-d.tripcdn.com"}

def direct_for(url):
    try: host=urlsplit(url).hostname
    except ValueError: return False
    # Honor explicit network configuration; disable automatic Windows proxy discovery
    # only for the known domestic services when no proxy was explicitly supplied.
    explicit=any(os.environ.get(k) for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy"))
    return bool(config.DOMESTIC_DIRECT and not explicit and host in _DOMESTIC_HOSTS)

def _session():
    s=getattr(_local,"domestic",None)
    if s is None:
        s=requests.Session()
        s.trust_env=False
        _local.domestic=s
    return s

def get(url,**kwargs):
    return _session().get(url,**kwargs) if direct_for(url) else requests.get(url,**kwargs)

def post(url,**kwargs):
    return _session().post(url,**kwargs) if direct_for(url) else requests.post(url,**kwargs)
