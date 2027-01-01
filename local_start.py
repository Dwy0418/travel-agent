"""只在本机运行。交互输入仅在这次 Streamlit 进程中有效。"""

from getpass import getpass
import os
import sys
import warnings
import argparse
from pathlib import Path
from getpass import GetPassWarning


def start(argv=None):
    parser=argparse.ArgumentParser(description="随风本机规划器（仅127.0.0.1）")
    parser.add_argument("--port",type=int,default=8501)
    parser.add_argument("--no-open",action="store_true")
    args=parser.parse_args(argv)
    root = Path(__file__).resolve().parent
    os.chdir(root)
    from travel_agent import config,local_runtime
    try:
        if not local_runtime.port_available(args.port):
            print(f"本机端口 {args.port} 已被服务占用；不会打开身份不明的页面或终止进程。请关闭你自己的旧启动窗口，或选择空闲端口。",file=sys.stderr)
            return 2
    except ValueError as exc:
        print(str(exc),file=sys.stderr);return 2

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
                else "未配置高德；将按已配置地图来源尝试，正式验收标准不降低。"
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
        f"--server.headless={str(args.no_open).lower()}",
        "--browser.serverAddress=127.0.0.1",
        f"--browser.serverPort={args.port}",
        "--browser.gatherUsageStats=false",
        f"--server.port={args.port}",
    ]
    return cli.main()


if __name__ == "__main__":
    raise SystemExit(start())
