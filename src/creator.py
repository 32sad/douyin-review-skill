"""Resolve a public creator, inspect the visible Works tab and verify video dates."""
import re, time, sys, subprocess, uuid, os
from datetime import datetime,timezone,timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parent))
from public_video import CACHE, ROOT, checked, HEADERS, save_json, public
from analyze import read
import requests
from filelock import Timeout, FileLock
from comment_browser import edge,lock,sync_playwright
import style_batch as batch

TZ=timezone(timedelta(hours=8))
SITE='https://www.douyin.com'
HANDLE=r'[A-Za-z0-9_.-]{1,64}'
USER=r'/(?:share/)?user/([A-Za-z0-9_-]{5,180})/?'
VERIFICATION='网页要求验证。请用 visible=true 重新打开工具专用 Edge 并自行完成验证。'

def parse_source(value):
    text=value.strip().replace('https\\://','https://')
    if not 1<=len(text)<=4096:raise ValueError('请输入主页链接或抖音号')
    url=re.search(r'https?://[a-zA-Z0-9.:/_?&=~%+#-]+',text)
    if not url:
        h=re.fullmatch(r'(?:抖音号\s*[:：]?\s*|@)?('+HANDLE+r')',text)
        if not h or not re.search('[A-Za-z0-9]',h[1]):raise ValueError('请输入抖音号或抖音用户主页链接')
        return h[1],None
    target=url[0].replace('http://','https://',1)
    for _ in range(5):
        u=checked(target)
        m=re.fullmatch(USER,u.path)
        if m and u.hostname not in ('v.douyin.com',):return None,m[1]
        if not (u.hostname=='v.douyin.com' and re.fullmatch(r'/[a-zA-Z0-9_-]{3,40}/?',u.path)):break
        try:
            with requests.get('https://v.douyin.com'+u.path,headers=HEADERS,allow_redirects=False,stream=True,timeout=12) as r:
                if not r.is_redirect:break
                target=urljoin(target,r.headers['Location'])
        except requests.RequestException:raise ValueError('主页短链解析失败') from None
    raise ValueError('链接未指向抖音用户主页。单条作品请用 batch。')

def gate(p,visible):
    if '验证' in p.title() or any('/captcha/' in f.url for f in p.frames):
        if not visible:raise ValueError(VERIFICATION)
        p.bring_to_front()
        for _ in range(240):
            p.wait_for_timeout(1000)
            if '验证' not in p.title() and not any('/captcha/' in f.url for f in p.frames):return
        raise ValueError('等待人工验证超时')

def search(p,handle,visible):
    p.goto(SITE+'/search/'+handle+'?type=user',wait_until='domcontentloaded',timeout=50000)
    for _ in range(25 if not visible else 100):
        p.wait_for_timeout(800)
        gate(p,visible)
        rows=p.locator('a[href*="/user/"]').evaluate_all("""aa=>aa.filter(a=>a.getClientRects().length).map(a=>{
          let n=a;for(let i=0;i<7&&n;i++,n=n.parentElement){
            const w=document.createTreeWalker(n,NodeFilter.SHOW_TEXT);let s='';while(w.nextNode()&&s.length<800)s+=w.currentNode.textContent+' ';if(s.includes('抖音号'))return [a.href,s.slice(0,700)];
          }return [a.href,'']
        })""")
        matches=set()
        for href,label in rows:
            if label.count('抖音号')!=1:continue
            m=re.search(r'抖音号\s*[:：]?\s*('+HANDLE+r')',label)
            if not m or m[1].lower()!=handle.lower():continue
            try:u=checked(href)
            except ValueError:continue
            sid=re.fullmatch(USER,u.path)
            if sid:matches.add(sid[1])
        if len(matches)==1:return matches.pop()
        if len(matches)>1:raise ValueError('存在多个同号搜索结果，请粘贴明确的作者主页链接')
        if visible and re.fullmatch(USER,urlsplit(p.url).path):return re.fullmatch(USER,urlsplit(p.url).path)[1]
    raise ValueError('未搜到完全匹配的抖音号。请提供主页链接或使用 visible=true 在专用 Edge 登录后打开该主页。')

CARDS="""() => {
 const root=document.querySelector('[data-e2e="user-post-list"]') || document.querySelector('[data-e2e="user-post"]') || document;
 const cards=[];if(root===document)return cards;
 for(const a of root.querySelectorAll('a[href*="/video/"],a[href*="/note/"]')){
   if(!a.getClientRects().length || a.closest('aside,nav,header,[data-e2e*="recommend"]'))continue;
   const el=a.closest('li')||a;
   cards.push([a.href, (el.innerText||'').slice(0,400)]);
 }
 return cards;
}"""
def collect(p,sid,handle,count,visible):
    url=SITE+'/user/'+sid
    if p.url.split('?')[0].rstrip('/')!=url:
        p.goto(url,wait_until='domcontentloaded',timeout=50000)
    handle_found=None
    for _ in range(32 if not visible else 120):
        p.wait_for_timeout(700)
        gate(p,visible)
        body=p.locator('body').inner_text(timeout=5000)
        match=re.search(r'抖音号\s*[:：]?\s*('+HANDLE+r')',body)
        if match:
            handle_found=match[1]
            if handle and handle_found.lower()!=handle.lower():raise ValueError('主页抖音号与输入不一致，已停止')
        if handle_found and p.evaluate(CARDS):break
        if '私密账号' in body or '暂无作品' in body:raise ValueError('该主页没有可访问的公开作品')
    if not handle_found:raise ValueError('未能核对主页抖音号，请通过专用 Edge 检查登录或验证提示')
    landed=re.fullmatch(USER,checked(p.url).path)
    if not landed or landed[1]!=sid:raise ValueError('主页发生跳转，无法确认作者身份')
    ids={}; notes=set();stale=0
    for _ in range(8):
        gate(p,visible)
        before=len(ids)
        for href,label in p.evaluate(CARDS):
            try:u=checked(href)
            except ValueError:continue
            m=re.fullmatch(r'/(video|note)/(\d{15,22})/?',u.path)
            if not m:continue
            if m[1]=='note':notes.add(m[2]);continue
            ids[m[2]]=ids.get(m[2],False) or '置顶' in label.splitlines()[:3]
        if len(ids)>=count+3:break
        stale=stale+1 if len(ids)==before else 0
        if stale>=3:break
        p.mouse.move(710,575)
        p.mouse.wheel(0,1350)
        p.wait_for_timeout(1300)
    if not ids:raise ValueError('主页未展示可读的视频作品，请检查是否需要登录')
    return dict(url=url,handle=handle_found,sec_uid=sid,notes=len(notes),candidates=list(ids.items())[:count+6])

def discover(source,count,visible=False):
    handle,sid=parse_source(source)
    import hashlib
    if handle:
        cache=CACHE/'profiles'/(hashlib.sha256(handle.lower().encode()).hexdigest()+'.json')
        if cache.exists():
            saved=read(cache)
            if time.time()-saved['at']<86400 and re.fullmatch('[A-Za-z0-9_-]{5,180}',saved['sid']):sid=saved['sid']
    try:
        with lock(),sync_playwright() as pw:
            ctx=edge(pw,visible or not sid)
            try:
                p=ctx.pages[0] if ctx.pages else ctx.new_page()
                if not sid:sid=search(p,handle,visible)
                result=collect(p,sid,handle,count,visible)
                cache=CACHE/'profiles'/(hashlib.sha256(result['handle'].lower().encode()).hexdigest()+'.json')
                cache.parent.mkdir(exist_ok=True)
                save_json(cache,dict(sid=sid,at=time.time()))
                return result
            finally:ctx.close()
    except Timeout:raise RuntimeError('工具专用 Edge 正忙，请稍后再试') from None

def verify(profile,count,metadata=public):
    rows=[];excluded=[];seen=set();duplicates=0
    for vid,pin in profile['candidates']:
        if vid in seen:
            duplicates+=1
            continue
        seen.add(vid)
        try:
            meta=metadata(vid)[0]
            if meta['id']!=vid or meta.get('sec_uid')!=profile['sec_uid']:raise ValueError('作者身份不匹配')
            if not meta.get('created') or not meta.get('page_seconds'):raise ValueError('无法核实发布时间或视频时长')
            rows.append(dict(id=vid,title=meta['title'][:120],author=meta['author'],published=datetime.fromtimestamp(meta['created'],TZ).isoformat(timespec='seconds'),
                seconds=meta['page_seconds'],url=meta['url'],pinned=pin))
        except PermissionError:raise
        except Exception as e:excluded.append(dict(id=vid,reason=str(e)[:100]))
        if len(rows)>=count+3:break
    rows.sort(key=lambda r:(r['published'],r['id']),reverse=True)
    result={k:profile[k] for k in ('url','handle','notes')}
    result.update(videos=rows[:count],requested=count,checked=len(seen),duplicates=duplicates,excluded=excluded,
        older_pinned=[a['id'] for a in rows[count:] if a['pinned']],as_of=datetime.now(TZ).isoformat(timespec='seconds'))
    if not rows:raise ValueError('未能核实任何公开视频，已停止。'+(excluded[0]['reason'] if excluded else ''))
    return result



def browser_verify(profile,count):
    from public_video import HEADERS,prepared,parse_share
    from comment_browser import EDGE
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(EDGE),headless=True)
        try:
            c=browser.new_context(user_agent=HEADERS['User-Agent'],is_mobile=True,viewport={'width':390,'height':844},locale='zh-CN')
            page=c.new_page()
            page.route('**/*',lambda route: route.abort() if route.request.resource_type in ('media','image','font') else route.continue_())
            def metadata(vid):
                path=CACHE/vid/'public.json'
                if path.is_file() and (path.parent/'video.mp4').is_file():
                    meta=read(path)
                    if meta.get('created') and meta.get('sec_uid'):return meta,[]
                page.goto('https://www.iesdouyin.com/share/video/'+vid+'/',wait_until='domcontentloaded',timeout=25000)
                for _ in range(12):
                    if '验证' in page.title() or any('/captcha/' in f.url for f in page.frames):raise PermissionError('公开分享页需要验证，已停止')
                    try:
                        body=page.content()
                        if 'window._ROUTER_DATA' in body:break
                    except Exception:pass
                    page.wait_for_timeout(550)
                checked(page.url)
                data=parse_share(vid,body)
                if data[0].get('sec_uid')==profile['sec_uid']:
                    try:page.wait_for_selector('video[src],video source[src]',state='attached',timeout=3500)
                    except Exception:pass
                    media=page.locator('video').evaluate_all("vs=>vs.map(v=>v.currentSrc||v.src).filter(Boolean)")
                    urls=list(data[1])
                    for link in media:
                        u=urlsplit(link)
                        if u.scheme=='https' and u.hostname=='www.iesdouyin.com' and u.path.startswith('/aweme/v1/playwm/') and link not in urls:urls.append(link)
                    urls.sort(key=lambda url:urlsplit(url).hostname!='www.iesdouyin.com')
                    prepared[vid]=(data[0],urls)
                return data
            return verify(profile,count,metadata)
        finally:browser.close()


def worker(key):
    folder=batch.batchdir(key)
    status=folder/'status.json'
    state=read(status)
    src=folder/'profile-input.json'
    try:
        source=read(src)
        src.unlink()
        profile=discover(source,state['requested'],state['visible'])
        state['phase']='正在核对作品作者和日期'
        save_json(status,state)
        result=browser_verify(profile,state['requested'])
        state.update(profile=result,total=len(result['videos']))
        if state['list_only']:
            state['phase']='列表完成'
            save_json(status,state)
            return state
        state['phase']='主页已核实'
        save_json(status,state)
        save_json(folder/'input.json',[v['id'] for v in result['videos']])
        return batch.worker(key)
    except Exception as e:
        state.update(phase='失败',message=str(e)[:290] or type(e).__name__)
        save_json(status,state)
        return state
    finally:src.unlink(missing_ok=True)

def start(source,count=10,speech=False,visible=False,list_only=False,wait=False):
    if not 1<=count<=20:raise ValueError('count 必须为 1 到 20')
    if not isinstance(source,str) or not 1<=len(source.strip())<=4096:raise ValueError('请输入抖音号或主页链接')
    key='batch-'+uuid.uuid4().hex[:20]
    folder=batch.batchdir(key)
    folder.mkdir(parents=True)
    state=dict(id=key,phase='正在读取主页',requested=count,total=0,speech=speech,visible=visible,list_only=list_only,items=[],duplicates=0,errors=[])
    save_json(folder/'profile-input.json',source)
    save_json(folder/'status.json',state)
    if wait:return worker(key)
    subprocess.Popen([str(ROOT/'.venv/Scripts/python.exe'),'-I',str(ROOT/'creator.py'),key],cwd=ROOT,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    return state

def arguments(subs):
    p=subs.add_parser('profile',help='按主页或抖音号分析最近的公开视频，默认 10 条')
    p.add_argument('source')
    p.add_argument('--count',type=int,default=10)
    for name in ('speech','visible','list-only','background'):p.add_argument('--'+name,action='store_true')

def dispatch(a):
    return start(a.source,a.count,a.speech,a.visible,a.list_only,not a.background)

def register(m):
    from typing import Any
    @m.tool()
    def douyin_profile_start(source:str,count:int=10,speech:bool=False,visible:bool=False,list_only:bool=False)->dict[str,Any]:
        """按抖音用户主页、主页分享文案或精准抖音号，读取公开作品并分析最近 10 条视频。count 1..20。list_only 仅取作品清单，speech 附加语音转写，visible 打开工具专用 Edge 由本人验证。使用 douyin_batch_status 查询。"""
        return start(source,count,speech,visible,list_only)

if __name__=='__main__':worker(sys.argv[1])
