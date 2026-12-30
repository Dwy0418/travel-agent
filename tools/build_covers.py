"""把 Unsplash 封面图下载成本地 webp（一次性构建脚本）。

校园网访问 images.unsplash.com 实测单张 6 秒起，卡片一屏就要等几十秒。这里把
app.py 里用到的图预先抓下来、压成 webp 放进 travel_agent/assets，运行时走 base64
内联，不再发外网请求。

用法（项目根目录）：
    .venv\\Scripts\\python.exe tools/build_covers.py            # 补缺失的图
    .venv\\Scripts\\python.exe tools/build_covers.py --force     # 全部重下

两档尺寸：
    covers/  720 宽，卡片封面用（一屏 4-6 张，合计约 2-3 MB）
    bg/     1440 宽，只抓首页会用到的那几座城市 + 全国池的整屏背景
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
from pathlib import Path

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app.py"
OUT = ROOT / "travel_agent" / "assets"
COVER_W, COVER_Q = 720, 68
BG_W, BG_Q = 1440, 64
HEADERS = {"User-Agent": "travel-agent/1.0 (local asset build)"}
TIMEOUT = 60


def _ids(text: str) -> list[str]:
    return sorted(set(re.findall(r"photo-\d{10,}-[0-9a-f]+", text)))


def _bg_subset(text: str) -> list[str]:
    """只挑首页会用到的整屏背景：BG_NATIONAL_KEYS + BG_CITY_KEYS 里列到的卡片图。"""
    keys: list[str] = []
    for pattern in (r"^BG_NATIONAL_KEYS = (\[.*?^\])", r"^BG_CITY_KEYS[^=]*= (\{.*?^\})"):
        match = re.search(pattern, text, re.S | re.M)
        if match:
            keys.extend(re.findall(r'"([a-z0-9]{2,8})"', match.group(1)))
    photo_of_key = dict(re.findall(r'"([a-z0-9]{2,8})":\s*_img\("(photo-[^"]+)"\)', text))
    return sorted({photo_of_key[k] for k in keys if k in photo_of_key})


def _download(photo: str, width: int, quality: int, target: Path, force: bool) -> tuple[bool, int]:
    if target.exists() and not force and target.stat().st_size > 1024:
        return False, target.stat().st_size
    url = f"https://images.unsplash.com/{photo}?q=90&w={width}&auto=format&fit=crop"
    for attempt in range(3):
        try:
            response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            response.raise_for_status()
            image = Image.open(io.BytesIO(response.content)).convert("RGB")
            buffer = io.BytesIO()
            image.save(buffer, "WEBP", quality=quality, method=6)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(buffer.getvalue())
            return True, len(buffer.getvalue())
        except Exception as exc:  # noqa: BLE001 - 单张失败不影响整批
            if attempt == 2:
                print(f"  跳过 {photo}（{type(exc).__name__}）")
                return False, 0
            time.sleep(2 + attempt * 2)
    return False, 0


def build(group: str, photos: list[str], width: int, quality: int, force: bool) -> None:
    folder = OUT / group
    got = skipped = failed = 0
    total = 0
    started = time.time()
    for index, photo in enumerate(photos, 1):
        written, size = _download(photo, width, quality, folder / f"{photo}.webp", force)
        total += size
        if written:
            got += 1
        elif size:
            skipped += 1
        else:
            failed += 1
        if index % 10 == 0 or index == len(photos):
            print(f"  {group}: {index}/{len(photos)}（新下 {got}，已有 {skipped}，失败 {failed}）")
    print(f"{group} 完成：{got} 张新图，{total / 1024 / 1024:.2f} MB，用时 {time.time() - started:.0f}s")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="已有文件也重下")
    args = parser.parse_args()
    text = APP.read_text(encoding="utf-8")
    covers = _ids(text)
    backgrounds = _bg_subset(text)
    print(f"封面 {len(covers)} 张（{COVER_W}px），整屏背景 {len(backgrounds)} 张（{BG_W}px）")
    build("covers", covers, COVER_W, COVER_Q, args.force)
    build("bg", backgrounds, BG_W, BG_Q, args.force)
    library = json.loads((ROOT / "bg_library.json").read_text(encoding="utf-8"))
    print(f"提示：bg_library.json 里另有 {sum(len(v) for v in library.values())} 张整屏图未本地化，"
          "运行时按原尺寸走远程，命中过就在本地图片缓存里留一份。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
