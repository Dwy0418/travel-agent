"""只在本机运行。交互输入仅在这次 Streamlit 进程中有效。"""

from getpass import getpass
import os
import sys
import warnings
import threading
import time
import urllib.request
from pathlib import Path
from getpass import GetPassWarning


def open_when_ready():
    # 只在本机 Windows 启动器中自动打开页面，避免首次启动出现邮箱提示。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(60):
        try:
            with opener.open("http://127.0.0.1:8501/_stcore/health",timeout=1) as r:
                if r.status == 200 and r.read(32).strip()==b"ok":
                    os.startfile("http://127.0.0.1:8501")
                    return
        except OSError:
            pass
        time.sleep(0.25)


def start():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    from travel_agent import config

    if not config.llm_candidates() and sys.stdin.isatty():
        print("本次可输入一个模型 API Key。输入不会显示或保存，直接回车可试用离线示例。")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            try:
                key = getpass("智谱 API Key（粘贴后按回车）> ").strip()
            except (GetPassWarning, EOFError):
                key = ""
        if key:
            config.ZHIPU_API_KEY = key
    if config.llm_candidates():
        print(
            "已配置模型，首次生成时按顺序连接。"
            + (
                "已配置高德，将使用地图工具。"
                if config.AMAP_KEY
                else "未配置高德，将生成市内草稿。"
            )
        )
    else:
        print("离线示例模式")
    from streamlit.web import cli

    sys.argv = [
        "streamlit",
        "run",
        str(root / "app.py"),
        "--server.address=127.0.0.1",
        "--server.headless=true",
        "--server.port=8501",
    ]
    if os.name == "nt":
        threading.Thread(target=open_when_ready, daemon=True).start()
    return cli.main()


if __name__ == "__main__":
    start()
