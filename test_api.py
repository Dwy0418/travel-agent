"""检查当前配置的地图、天气和智谱模型接口是否真实可用。"""
from __future__ import annotations

from travel_agent import config, llm, tools


def main() -> int:
    print(f"模型：{config.ZHIPU_MODEL}　地图：{config.map_provider()}")
    missing = config.require_keys()
    if missing:
        print("缺少配置：" + "、".join(missing))
        return 2

    failed = 0
    geo = tools.geocode("梅州市")
    print("地名解析：", "通过" if geo.get("success") else geo.get("error"))
    if not geo.get("success"):
        failed += 1

    poi = tools.search_poi("梅州市", "博物馆", 3)
    print("地点搜索：", "通过" if poi.get("success") else poi.get("error"))
    if not poi.get("success"):
        failed += 1

    if geo.get("success"):
        route = tools.plan_route(geo["lng"], geo["lat"], geo["lng"] + .02,
                                 geo["lat"] + .02, "driving")
        print("驾车路线：", "通过" if route.get("success") else route.get("error"))
        if not route.get("success"):
            failed += 1
        weather = tools.get_weather(geo["lng"], geo["lat"], 2)
        print("天气：", "通过" if weather.get("success") else weather.get("error"))
        if not weather.get("success"):
            failed += 1

    try:
        reply, _usage = llm.chat([{"role": "user", "content": "请回复：你好"}], max_tokens=20)
        ok = bool(reply.get("content") or reply.get("tool_calls"))
        print("智谱模型：", "通过" if ok else "响应为空")
        failed += not ok
    except Exception as exc:  # noqa: BLE001
        print("智谱模型：", f"失败（{type(exc).__name__}）")
        failed += 1

    print("结果：", "全部通过" if not failed else f"{failed} 项失败")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
