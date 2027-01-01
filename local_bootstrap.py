"""Single entry point from the tracked launchers. Existing environment stays intact."""
from __future__ import annotations
import argparse,json,os,subprocess,sys
from hashlib import sha256
from pathlib import Path
from travel_agent import local_runtime


def ensure_dependencies(root,*,stamp=None,runner=subprocess.run,lookup=None):
    root=Path(root);req=root/'requirements.txt'
    if not req.is_file():raise local_runtime.RuntimeMismatch('缺少 requirements.txt，未启动。')
    stamp=Path(stamp) if stamp else Path(sys.prefix)/'suifeng-dependencies.json'
    digest=sha256(req.read_bytes()).hexdigest()
    check=lambda:local_runtime.requirements_versions(req,**({'lookup':lookup} if lookup else {}))
    status=check();installed=False
    if not status['satisfied']:
        if status['unsupported']:raise local_runtime.RuntimeMismatch('依赖文件含非固定版本，请先按项目要求核对；未自动安装未知依赖。')
        print('项目依赖有缺项或版本不符，将按固定版本安装。',flush=True)
        result=runner([sys.executable,'-m','pip','install','-r',str(req),'--disable-pip-version-check'],cwd=str(root),check=False)
        if result.returncode!=0:raise local_runtime.RuntimeMismatch('固定依赖安装失败，未启动。现有虚拟环境未重建。')
        installed=True;status=check()
        if not status['satisfied']:raise local_runtime.RuntimeMismatch('安装后仍有版本不符，未启动。')
    marker={'requirements_sha256':digest,'python':sys.version,'versions':status['actual']}
    try:previous=json.loads(stamp.read_text('utf8')) if stamp.is_file() else None
    except (OSError,ValueError):previous=None
    if marker!=previous:
        try:
            stamp.parent.mkdir(parents=True,exist_ok=True);tmp=stamp.with_suffix('.tmp');tmp.write_text(json.dumps(marker,ensure_ascii=False,indent=2),encoding='utf8');os.replace(tmp,stamp)
        except OSError as exc:raise local_runtime.RuntimeMismatch('依赖版本验证通过，但无法保存本机验证记录。') from exc
    return {'installed':installed,'marker':marker}


def main(argv=None):
    parser=argparse.ArgumentParser(description='随风本机启动器（不读取或打印API Key）')
    group=parser.add_mutually_exclusive_group();group.add_argument('--wind',action='store_true');group.add_argument('--app',action='store_true')
    parser.add_argument('--port',type=int);parser.add_argument('--no-open',action='store_true');parser.add_argument('--check',action='store_true');parser.add_argument('--build',action='store_true')
    args=parser.parse_args(argv);root=Path(__file__).resolve().parent
    try:
        if Path(sys.prefix).resolve()!=(root/'.venv').resolve():raise local_runtime.RuntimeMismatch('请使用项目启动器或项目 .venv 的 Python；不会向系统Python安装依赖。')
        if sys.version_info<(3,11):raise local_runtime.RuntimeMismatch('需要Python 3.11或更新；不会自动重建已有虚拟环境。')
        if args.check:
            if not local_runtime.requirements_versions(root/'requirements.txt')['satisfied']:raise local_runtime.RuntimeMismatch('当前依赖版本不符；检查模式不自动安装。')
            print('检查模式：依赖版本匹配，未安装或写入环境。',flush=True)
        else:
            status=ensure_dependencies(root);print('项目依赖版本已核对'+('并更新。' if status['installed'] else '；无需重复安装。'),flush=True)
        if args.build and not args.wind:raise local_runtime.RuntimeMismatch('构建单文件请使用 --wind --build。')
        if args.check and not args.wind:raise local_runtime.RuntimeMismatch('版本握手检查请使用 --wind --check。')
        port=args.port if args.port is not None else (8516 if args.wind else 8501)
        if not 1<=port<=65535:raise local_runtime.RuntimeMismatch('端口必须为1至65535。')
        script=root/('wind/wind.py' if args.wind else 'local_start.py');flags=['--port',str(port)]
        if args.wind:
            if args.build:flags.append('--build')
            elif args.check:flags.append('--check')
            elif not args.no_open:flags.append('--open')
        elif args.no_open:flags.append('--no-open')
        return subprocess.call([sys.executable,'-B','-X','utf8',str(script),*flags],cwd=str(root))
    except (local_runtime.RuntimeMismatch,OSError) as exc:
        print(str(exc),file=sys.stderr,flush=True);return 2


if __name__=='__main__':raise SystemExit(main())
