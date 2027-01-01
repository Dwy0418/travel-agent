"""Local-only version/port identity, without reading credentials or killing processes."""
from __future__ import annotations
from hashlib import sha256
from importlib.metadata import PackageNotFoundError,version
from pathlib import Path
import json,re,socket,sys
from urllib.request import ProxyHandler,build_opener
from urllib.error import URLError,HTTPError

PRODUCT='suifeng-local-runtime-v1'
META=re.compile(rb'<meta name="suifeng-build" content="([0-9a-f]{64})">')

class RuntimeMismatch(RuntimeError):pass


def _text(path):
    raw=path.read_bytes()
    try:return raw.decode('utf-8-sig').replace('\r\r\n','\n').replace('\r\n','\n').replace('\r','\n').encode('utf8')
    except UnicodeDecodeError:return raw


def source_digest(root,wind_dir=None):
    """Canonical text hashes across CRLF/LF checkouts; excludes secrets, logs, venv and bundle."""
    root=Path(root).resolve();wind_dir=Path(wind_dir or root/'wind').resolve();files={}
    for name in ('app.py','local_start.py','local_bootstrap.py','requirements.txt'):
        p=root/name
        if p.is_file():files['root/'+name]=p
    for p in sorted((root/'travel_agent').glob('*.py')):files['travel_agent/'+p.name]=p
    for p in sorted(wind_dir.iterdir()):
        if p.is_file() and (p.suffix in ('.py','.js','.css') or p.name=='index.html'):files['wind/'+p.name]=p
    for name in ('editorial-seal.svg','editorial-seal.png','journal.css'):
        p=root/'travel_agent'/'assets'/name
        if p.is_file():files['travel_agent/assets/'+name]=p
    if not files:raise RuntimeMismatch('没有找到正式源码文件。')
    h=sha256()
    for label,p in sorted(files.items()):
        contents=_text(p);h.update(label.encode('utf8')+b'\0'+len(contents).to_bytes(8,'big')+contents)
    # Build catalog tests availability, not raw bytes, of the local artwork.
    cover_dir=root/'travel_agent'/'assets'/'covers'
    for p in sorted(cover_dir.glob('*.webp'),key=lambda q:q.name):h.update(b'cover\0'+p.name.encode('utf8')+b'\0')
    return h.hexdigest()


def requirements_versions(path,*,lookup=version):
    """The project uses exact pins; unsupported requirements require explicit pip resolution."""
    lines=Path(path).read_text('utf-8-sig').splitlines();expected={};actual={};unsupported=[]
    for raw in lines:
        line=raw.partition('#')[0].strip()
        if not line:continue
        match=re.fullmatch(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!\-]+)',line)
        if not match:unsupported.append(line);continue
        name,want=match.groups();expected[name]=want
        try:actual[name]=lookup(name)
        except PackageNotFoundError:actual[name]=None
    return {'expected':expected,'actual':actual,'unsupported':unsupported,'satisfied':bool(expected) and not unsupported and expected==actual}


def config_revision(root):
    """Notice edited local config without reading, hashing or disclosing secret contents."""
    stamps=[]
    for relative in ('.env','.streamlit/secrets.toml'):
        try:
            state=(Path(root)/relative).stat();stamps.append((relative,state.st_mtime_ns,state.st_size))
        except OSError:stamps.append((relative,None,None))
    return sha256(json.dumps(stamps,separators=(',',':')).encode()).hexdigest()


def manifest(root,wind_dir,bundle):
    root=Path(root);digest=source_digest(root,wind_dir);match=META.search(bundle)
    if not match or match.group(1).decode('ascii')!=digest:
        raise RuntimeMismatch('单文件界面与当前Python源码不匹配；请在项目目录明确运行 .venv\\Scripts\\python.exe wind\\wind.py --build 后再启动。原文件未自动覆盖。')
    requirements=requirements_versions(root/'requirements.txt')
    if not requirements['satisfied']:raise RuntimeMismatch('当前Python依赖版本与项目固定要求不符，请使用本机启动器核对。')
    dep=sha256(json.dumps(requirements['actual'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return {'product':PRODUCT,'source_sha256':digest,'bundle_sha256':sha256(bundle).hexdigest(),'python':sys.version,'dependency_sha256':dep,'config_revision':config_revision(root)}


def stamp_bundle(content,root,wind_dir):
    if '</head>' not in content:raise RuntimeMismatch('界面模板缺少head，未写入单文件。')
    if re.search(r'<meta\s+name=["\']suifeng-build["\']',content,re.I):raise RuntimeMismatch('界面模板已有版本标记，未覆盖。')
    return content.replace('</head>',f'<meta name="suifeng-build" content="{source_digest(root,wind_dir)}"></head>',1)


def compare_service(host,expected,*,opener=None):
    """No shell, no process control, no user secrets. Direct loopback only."""
    if not re.fullmatch(r'127\.0\.0\.1:\d{1,5}',host):raise RuntimeMismatch('只允许检查127.0.0.1本机服务。')
    opener=opener or build_opener(ProxyHandler({}))
    try:
        with opener.open('http://'+host+'/api/health',timeout=2) as response:
            if response.status!=200:return 'unknown'
            raw=response.read(8193)
            if len(raw)>8192:return 'unknown'
            value=json.loads(raw.decode('utf8'))
    except (URLError,HTTPError,OSError,ValueError,UnicodeError):return 'unknown'
    if not isinstance(value,dict) or value.get('product')!=PRODUCT:return 'unknown'
    return 'exact' if value==expected else 'stale'


def port_available(port):
    if type(port) is not int or not 1<=port<=65535:raise ValueError('端口必须为1至65535。')
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try:s.bind(('127.0.0.1',port))
        except OSError:return False
    return True
