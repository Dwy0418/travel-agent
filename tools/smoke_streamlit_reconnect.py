"""Headless real Streamlit/Edge reload regression using only synthetic work."""
import os,sys,socket,time,subprocess,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]

def run():
    with tempfile.TemporaryDirectory(prefix="suifeng-streamlit-reconnect-",ignore_cleanup_errors=True) as tmp:
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env={**os.environ,'TRAVEL_AGENT_DATA':tmp,'MAP_PROVIDER':'osm','PYTHONUTF8':'1','PYTHONPATH':str(ROOT)}
        args=[sys.executable,'-m','streamlit','run',str(ROOT/'tools'/'streamlit_reconnect_fixture.py'),
              '--server.address=127.0.0.1',f'--server.port={port}','--server.headless=true','--browser.gatherUsageStats=false']
        log=Path(tmp)/'service.log'
        with log.open('wb') as handle:
            proc=subprocess.Popen(args,cwd=ROOT,env=env,stdout=handle,stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
            try:
                for _ in range(100):
                    if proc.poll() is not None:raise RuntimeError('fixture startup failed')
                    try:
                        with socket.create_connection(('127.0.0.1',port),timeout=.25):break
                    except OSError:time.sleep(.2)
                else:raise RuntimeError('fixture not listening')
                url=f'http://127.0.0.1:{port}'
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True,channel='msedge' if sys.platform=='win32' else None)
                    ctx=browser.new_context(viewport={'width':1360,'height':900})
                    # All outbound browser requests are blocked, including fonts/telemetry.
                    ctx.route('**/*',lambda route:route.continue_() if route.request.url.startswith((url,'ws://127.0.0.1:'+str(port),'blob:','data:')) else route.abort())
                    p=ctx.new_page();p.goto(url)
                    start=p.get_by_role('button',name='开始合成规划');start.wait_for(timeout=45000)
                    old=p.get_by_text('页面标记:',exact=False).inner_text()
                    start.click();p.get_by_text('合成测试规划正在执行',exact=False).first.wait_for(timeout=30000)
                    p.wait_for_function("document.cookie.includes('suifeng_job_')")
                    assert 'sf_job=1' in p.url and 'suifeng_job_' not in p.url
                    # The public URL marker alone cannot read another browser's job.
                    stranger=browser.new_context();other=stranger.new_page();other.goto(url+'/?sf_job=1')
                    other.get_by_text('原任务已不在本机服务中',exact=False).first.wait_for(timeout=30000)
                    assert other.get_by_text('合成测试任务启动数: 1',exact=True).count()==1
                    stranger.close()
                    p.reload();p.get_by_text('已接回原规划任务',exact=False).first.wait_for(timeout=30000)
                    new=p.get_by_text('页面标记:',exact=False).inner_text();assert old!=new,(old,new)
                    assert p.get_by_text('合成测试任务启动数: 1',exact=True).count()==1
                    p.get_by_text('合成正式行程已恢复:',exact=False).wait_for(timeout=45000)
                    assert p.get_by_text('合成测试任务启动数: 1',exact=True).count()==1
                    print('Streamlit actual reload: fresh session, same job, one launch, finished formal fixture; URL-only stranger denied',flush=True)
                    # Another tab shares this local cookie but does not auto
                    # seize a running task without the resume marker/action.
                    p.get_by_role('button',name='开始合成规划').click()
                    p.get_by_text('合成测试规划正在执行',exact=False).first.wait_for(timeout=30000)
                    p.wait_for_function("document.cookie.includes('suifeng_job_')")
                    other=ctx.new_page();other.goto(url)
                    other.get_by_role('button',name='接回原规划').wait_for(timeout=30000)
                    assert other.get_by_text('合成测试任务启动数: 2',exact=True).count()==1
                    other.get_by_role('button',name='接回原规划').click()
                    other.get_by_text('已接回原规划任务',exact=False).first.wait_for(timeout=30000)
                    p.get_by_text('原任务已在其他页面接回',exact=False).first.wait_for(timeout=30000)
                    # Click the actual visible progress-card control, not the native
                    # Streamlit relay button briefly visible during a rerun.
                    cancel=other.locator('[data-ci-cancel="1"]:visible')
                    cancel.click(timeout=15000)
                    other.get_by_role('button',name='开始合成规划').wait_for(timeout=30000)
                    assert other.get_by_text('合成测试任务启动数: 2',exact=True).count()==1
                    p.close();p=other
                    print('Streamlit explicit transfer to second tab and cancel: two total fixture launches, no restart',flush=True)
                    # A third fixture is deliberately slow. Close its only UI,
                    # allow the real 30-second server watchdog to expire it.
                    p.get_by_role('button',name='开始合成规划').click()
                    p.get_by_text('合成测试规划正在执行',exact=False).first.wait_for(timeout=30000)
                    p.wait_for_function("document.cookie.includes('suifeng_job_')")
                    p.close()
                    time.sleep(34)
                    p=ctx.new_page();p.goto(url+'/?sf_job=1')
                    p.get_by_text('原任务已停止，旅行条件已保留',exact=False).first.wait_for(timeout=30000)
                    assert p.get_by_text('合成测试任务启动数: 3',exact=True).count()==1
                    assert p.get_by_text('保留测试目的地: 梅州',exact=True).count()==1
                    print('Streamlit real watchdog expiry: conditions restored, no automatic fourth launch',flush=True)
                    ctx.close();browser.close()
            except Exception:
                print(log.read_text(encoding='utf-8',errors='replace')[-4000:],flush=True)
                raise
            finally:
                if sys.platform=='win32' and proc.poll() is None:
                    # venv launcher may own a child Python; terminate only this
                    # test's known spawned process tree, not unrelated services.
                    subprocess.run(['taskkill','/PID',str(proc.pid),'/T','/F'],
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,timeout=10)
                else:proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)

if __name__=='__main__':run()
