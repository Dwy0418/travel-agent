"""03 轮冒烟：首页能起、返程字段能落进约束、末日核对能在页面上出结论。"""

from __future__ import annotations

from travel_agent import agent, timeline


def main() -> None:
    c = agent.build_constraints(
        {"city": "杭州", "days": 3, "people": 2, "budget": 4000,
         "return_time": "17：00", "station_buffer": 60, "transfer_minutes": 40}
    )
    print("返程字段:", c["return_time"], c["station_buffer"], c["transfer_minutes"])
    assert c["return_time"] == "17:00"
    day = {"day": 3, "items": [{"name": "西湖", "type": "attraction", "start": "13:00", "end": "15:40"}]}
    got = timeline.check_day(day, c)
    print("末日核对:", got["status"], got["note"])
    assert got["status"] == "late" and got["shortage"] == 20

    bad = agent.build_constraints({"city": "杭州", "return_time": "看情况", "transfer_minutes": "未知"})
    print("非法输入:", repr(bad["return_time"]), bad["transfer_minutes"])
    assert bad["return_time"] == "" and bad["transfer_minutes"] is None
    assert timeline.deadline(bad)["status"] == "no_return"

    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(__import__("pathlib").Path(__file__).resolve().parents[1] / "app.py"), default_timeout=90).run()
    print("首页异常:", [str(e.value) for e in at.exception] or "无")
    assert not at.exception
    labels = [cb.label for cb in at.checkbox]
    print("首页复选框:", labels)
    assert any("返程" in x for x in labels), "返程入口没渲染出来"
    print("03 轮冒烟通过")


if __name__ == "__main__":
    main()

