"""封面图加载对比：远程 Unsplash vs 本地 webp。

    .venv\\Scripts\\python.exe tools/image_bench.py [--n 8]

输出同一批图两种取法的耗时对比，用来核对「校园网下封面很慢」到底慢多少。
远程按浏览器实际的 900 宽直链下载，本地按运行时真实的「读文件 + base64」计算。
"""
from __future__ import annotations

import argparse
import base64
import io
import re
import statistics
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
COVERS = ROOT / "travel_agent" / "assets" / "covers"
REMOTE = "https://images.unsplash.com/{photo}?q=80&w=900&auto=format&fit=crop"


def photo_ids(n: int) -> list[str]:
    text = (ROOT / "app.py").read_text(encoding="utf-8")
    ids = sorted(set(re.findall(r"photo-\d{10,}-[0-9a-f]+", text)))
    return ids[:n]


def bench_remote(photos: list[str]) -> tuple[list[float], int]:
    times, bytes_total = [], 0
    for photo in photos:
        started = time.perf_counter()
        try:
            response = requests.get(REMOTE.format(photo=photo), timeout=60)
            response.raise_for_status()
            times.append(time.perf_counter() - started)
            bytes_total += len(response.content)
        except Exception as exc:  # noqa: BLE001
            print(f"  远程失败 {photo}: {type(exc).__name__}")
    return times, bytes_total


def bench_local(photos: list[str]) -> tuple[list[float], int]:
    times, bytes_total = [], 0
    for photo in photos:
        path = COVERS / f"{photo}.webp"
        started = time.perf_counter()
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        encoded = base64.b64encode(raw).decode("ascii")
        times.append(time.perf_counter() - started)
        bytes_total += len(encoded)
    return times, bytes_total


def report(label: str, times: list[float], size: int) -> None:
    if not times:
        print(f"{label}: 无可用数据")
        return
    print(f"{label}: {len(times)} 张，合计 {sum(times):.2f}s，"
          f"平均 {statistics.mean(times):.2f}s，最慢 {max(times):.2f}s，"
          f"数据量 {size / 1024:.0f} KB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=8)
    args = parser.parse_args()
    photos = photo_ids(args.n)
    print(f"样本：{len(photos)} 张封面\n")
    local_times, local_size = bench_local(photos)
    report("本地 webp（内联 base64）", local_times, local_size)
    remote_times, remote_size = bench_remote(photos)
    report("远程 Unsplash 900w", remote_times, remote_size)
    if local_times and remote_times:
        print(f"\n单张平均省 {statistics.mean(remote_times) - statistics.mean(local_times):.2f}s；"
              f"{len(photos)} 张一屏省下约 {sum(remote_times) - sum(local_times):.1f}s 等待"
              f"（本地是进程内读取，耗时按毫秒计，不再有外网往返）")


if __name__ == "__main__":
    main()
