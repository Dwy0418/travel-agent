"""本地封面/背景图：Unsplash 直链优先换成本地 webp 的内联 data URI。

校园网访问 images.unsplash.com 实测单张 6 秒左右，一屏 6 张卡就要等几十秒。
构建脚本 ``tools/build_covers.py`` 已把用到的图压成 webp 放进 ``assets/covers``
（卡片封面，720 宽）和 ``assets/bg``（整屏背景，1280 宽）。这里把它们读成
base64 内联进 HTML：不发外网请求，也不占额外的图片连接数。

图片只读一次，缓存在模块级字典里（模块只导入一次，跨 Streamlit rerun 有效）。
本地缺图时原样返回远程地址，功能不会因此断掉。
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
PHOTO = re.compile(r"photo-\d{10,}-[0-9a-f]+")
_CACHE: dict[str, str] = {}


def _read(group: str, photo: str) -> str:
    path = ASSETS / group / f"{photo}.webp"
    try:
        return "data:image/webp;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return ""


def uri(url: str, group: str = "covers") -> str:
    """把含 Unsplash photo id 的直链换成本地图；本地没有就返回原链接。"""
    match = PHOTO.search(str(url or ""))
    if not match:
        return url
    key = f"{group}/{match.group(0)}"
    if key not in _CACHE:
        _CACHE[key] = _read(group, match.group(0))
    return _CACHE[key] or url


def local_count(group: str = "covers") -> int:
    """本机已打包多少张：页面上的「本地图源」说明用它。"""
    try:
        return len(list((ASSETS / group).glob("*.webp")))
    except OSError:
        return 0
