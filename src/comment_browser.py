"""Dedicated Edge profile for user-controlled Douyin web sign-in. No cookie export."""
import os,sys,time,re
from pathlib import Path
from filelock import FileLock,Timeout
from playwright.sync_api import sync_playwright
from public_video import ROOT,resolve,save_json

PROFILE=Path(os.environ['LOCALAPPDATA'])/'DouyinReviewKit'/'CommentsEdge'
# Some stdio MCP clients only pass a minimal Windows environment.
drive=Path(os.environ.get('SystemRoot','C:/Windows')).anchor
locations=[Path(os.environ[x]) for x in ('ProgramFiles(x86)','ProgramFiles','LOCALAPPDATA') if os.environ.get(x)]
locations.extend([Path(drive)/'Program Files (x86)',Path(drive)/'Program Files'])
EDGE=next((p for base in locations if base.is_absolute() and (p:=base/'Microsoft/Edge/Application/msedge.exe').is_file()),None)
EVENT=ROOT/'cache'/'web_login.json'

def edge(pw,visible):
    if not EDGE:raise RuntimeError('找不到 Microsoft Edge')
    PROFILE.mkdir(parents=True,exist_ok=True)
    c=pw.chromium.launch_persistent_context(str(PROFILE),executable_path=str(EDGE),
        headless=not visible,locale='zh-CN',accept_downloads=False,
        viewport=None if visible else dict(width=1400,height=940),
        no_viewport=visible,args=['--mute-audio','--disable-notifications'])
    return c

def lock():
    EVENT.parent.mkdir(exist_ok=True)
    return FileLock(str(EVENT.with_suffix('.lock')),timeout=1)

def login(key):
    def log(s):
        save_json(EVENT,{'phase':s,'updated':time.time()})
    try:
        with lock(),sync_playwright() as pw:
            log('正在启动')
            ctx=edge(pw,True)
            p=ctx.pages[0] if ctx.pages else ctx.new_page()
            try:
                p.goto('https://www.douyin.com/video/'+resolve(key),wait_until='domcontentloaded',timeout=55000)
                p.bring_to_front()
                try:
                    btn=p.get_by_text('登录',exact=True).filter(visible=True).first
                    btn.wait_for(timeout=20000)
                    if not p.get_by_text(re.compile('扫码登录|使用抖音.*扫一扫')).filter(visible=True).count():
                        btn.click(timeout=3500)
                except Exception:pass
                log('等待用户在专用 Edge 登录，完成后关闭窗口')
                until=time.monotonic()+900
                while time.monotonic()<until and ctx.pages and not p.is_closed():
                    p.wait_for_timeout(1200)
                    try:
                        p.locator('video').evaluate_all("vs=>vs.forEach(v=>v.pause())")
                    except Exception:
                        if p.is_closed():break
                        continue
            except Exception:
                if ctx.pages and not p.is_closed():raise
            finally:
                try:ctx.close()
                except Exception:pass
                log('专用窗口已关闭，可测试实际可见内容')
    except Timeout:raise RuntimeError('专用浏览器正在使用中') from None

if __name__=='__main__':login(sys.argv[1])
