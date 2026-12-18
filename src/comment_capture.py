"""Read only the comments rendered by the official web player. No private API calls."""
import json,os,re,time,hashlib,collections,sys
from datetime import datetime,timedelta,timezone
from urllib.parse import urlsplit
from pathlib import Path
from filelock import FileLock,Timeout
from comment_browser import edge,lock,sync_playwright
from public_video import CACHE,save_json,resolve,ROOT

TZ=timezone(timedelta(hours=8))

def now():
    return datetime.now(TZ).isoformat(timespec='seconds')

def directory(key):
    if not re.fullmatch('[0-9]{15,22}',key):raise ValueError('作品 ID 格式错误')
    path=CACHE/key/'comments'
    path.mkdir(exist_ok=True,parents=True)
    return path

def load(f,default=None):
    return json.loads(f.read_text(encoding='utf8')) if f.is_file() else default

def numeric(s):
    return str(s) if re.fullmatch('[1-9][0-9]{4,24}',str(s)) else ''

def clean(s):
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(s or '')).strip()

def anon(s):
    s=re.sub(r'(?<![0-9])1[3-9][0-9]{9}(?![0-9])','[手机号]',s)
    s=re.sub(r'[\w.+-]+@[\w.-]+\.\w+','[邮箱]',s)
    s=re.sub(r'@[^\s:：，。！?？]{1,48}', '@用户',s)
    s=re.sub(r'(?i)(微信号?|v信|加微|微信同号|vx|Q群|QQ号?)\s*[:：=]?\s*[a-z_0-9-]{5,}',r'\1[已隐去]',s)
    return s

def short_hash(source):
    return hashlib.sha256(source.encode()).hexdigest()[:16]

def scan_data(key,comment,meta,root=''):
    if not isinstance(comment,dict):return
    cid=numeric(comment.get('cid'))
    if not cid or str(comment.get('aweme_id') or key)!=key:return
    root=numeric(comment.get('reply_id')) or root or cid
    parent=numeric(comment.get('reply_to_reply_id')) or (root if root!=cid else '')
    user=comment.get('user') or {}
    sender=numeric(user.get('uid')) or user.get('sec_uid') or ''
    posted=comment.get('create_time')
    stamp=datetime.fromtimestamp(posted,TZ).strftime('%Y-%m-%d %H:%M:%S') if isinstance(posted,int) and 0<posted<4102444800 else None
    t=clean(comment.get('text'))
    media='图片' if comment.get('image_list') else ('表情包' if comment.get('sticker') else ('语音' if comment.get('audio') else ''))
    met={'id':cid,'root':root,'parent':parent,'posted':stamp,'text':anon(t),'media':media,
         'likes':comment.get('digg_count'),'expected':comment.get('reply_comment_total') if root==cid else None,
         'viewer':short_hash(key+':'+sender) if sender else '', 'author':bool(comment.get('is_author') or user.get('is_author'))}
    meta[cid]=met
    for rep in (comment.get('reply_comment') or []):scan_data(key,rep,meta,root)

# Use only nodes belonging to the current video comment list. Match rendered IDs
# to the text/like fields loaded by the website, never store request URLs or headers.
SCAN=r"""(box,known)=>{
 const getID=a=>a?.querySelector('[data-e2e="video-comment-more"] [id^="tooltip_"]')?.id.slice(8)||'';
 const item='[data-e2e="comment-item"]';
 const seen=new Set(known),rows=[];
 const parts=box.querySelectorAll(item);
 for(const x of parts){
  const cid=getID(x);
  if(!cid||seen.has(cid)||!x.getClientRects().length)continue;
  const info=x.querySelector('.comment-item-info-wrap');
  const root=getID(x.parentElement.closest(item));
  const content=info?.nextElementSibling;
  const likes=x.querySelector('.comment-item-stats-container p span')?.textContent;
  rows.push({cid,root,likes,author:/作者/.test((info?.innerText||'').split('\n').slice(1).join('')),text:content?.innerText||''});
 }
 const expand=[];
 // Douyin uses different controls below a preview reply and below a root.
 for(const el of box.querySelectorAll('.comment-reply-expand-btn span,.replyContainer span,.replyContainer + div span, .replyContainer + div div, .replyContainer div')){
  if(el.childElementCount || !el.textContent || el.textContent.length>22)continue;
  const label=el.textContent.replace(/\s/g,'');
  if(!/^(?:展开|查看|加载)(?:更多|剩余|其他)?(?:\d+条?)?(?:回复|条回复|更多)$/.test(label))continue;
  if(el.closest('.comment-item-info-wrap,.comment-item-info-wrap + div,.comment-item-stats-container,.comment-item-avatar,a,[contenteditable]'))continue;
  if(!el.getClientRects().length)continue;
  let top=el.closest(item);
  if(!top)continue;
  top=top.parentElement.closest(item)||top;
  const cid=getID(top);
  if(cid)expand.push([cid,label,top.querySelectorAll(item).length]);
 }
 for(const el of box.querySelectorAll('.comment-reply-expand-btn')){
  const top=el.closest(item);
  if(!top||!el.getClientRects().length)continue;
  const label=el.innerText.replace(/\s/g,'');
  if(/^(?:展开|查看|加载|更多)(?!.*收起).{0,20}(?:回复|条|更多)$/.test(label)){
   const cid=getID(top);
   if(cid&&!expand.some(a=>a[0]===cid))expand.push([cid,label,top.querySelectorAll(item).length]);
  }
 }
 return {rows,expand,gate:!!box.querySelector('.video-comment-cover'),tail:box.innerText.slice(-70),
    count:parts.length};
}"""

def counts(rows):
    main=sum(1 for a in rows if a['root']==a['id'])
    return {'unique':len(rows),'primary':main,'replies':len(rows)-main,'texts':sum(bool(a['text']) for a in rows)}

def grab(key,maximum=50,seconds=180,replies=True,visible=False,token='',reply_limit=5):
    if not 1<=maximum<=10000 or not 30<=seconds<=3600:raise ValueError('数量取 1 到 10000，时限取 30 到 3600 秒')
    if not 0<=reply_limit<=10000:raise ValueError('每层回复数需在 0 至 10000')
    replies=replies and reply_limit>0
    path=directory(key)
    prev=load(CACHE/key/'public.json',{})
    url='https://www.douyin.com/video/'+key
    run=token or datetime.now(TZ).strftime('%Y%m%d-%H%M%S-%f')
    if not re.fullmatch('[0-9-]{10,32}',run):raise ValueError('任务名无效')
    out=path/run
    out.mkdir(exist_ok=True)
    info={'id':key,'run':run,'url':url,'title':prev.get('title',''),'started':now(),'maximum':maximum,'seconds':seconds,
        'include_replies':replies,'reply_limit':reply_limit if replies else 0,'page_total':None,'first_total':None,'pages':0,'reply_pages':0,'expand_clicks':0,
        'dir':str(out),'phase':'启动网页','stop':'','last_batch':None}
    rows={}
    roots=set()
    per=collections.Counter()
    meta={}
    touched={}
    one_pass=set()
    server={'end':False,'blocked':False}
    start=time.monotonic()
    def checkpoint(phase):
        info.update(counts(rows.values()),phase=phase,updated=now())
        save_json(out/'capture.json',{'info':info,'rows':list(rows.values())})
        save_json(path/'status.json',info)
    def receive(response):
        u=urlsplit(response.url)
        if not (u.hostname=='www.douyin.com' or (u.hostname or '').endswith('.douyin.com')) or '/comment/list' not in u.path:return
        if response.status in (403,429):
            server['blocked']=True
            return
        try:
            body=response.json()
            if not isinstance(body,dict):return
            elems=body.get('comments') or []
            if any(str(c.get('aweme_id') or key)!=key for c in elems):return
            is_rep='reply' in u.path or bool(elems and numeric(elems[0].get('reply_id')))
            if body.get('status_code')!=0:return
            if not is_rep:
                info['pages']+=1
                tot=body.get('total')
                if isinstance(tot,int) and tot>=0:
                    if info['first_total'] is None:info['first_total']=tot
                    info['page_total']=tot
                server['end']=body.get('has_more')==0
                info['main_events']=info.get('main_events',0)+len(elems)
                info['folded_reported']=max(info.get('folded_reported',0),body.get('folded_comment_count') or 0)
            else:info['reply_pages']+=1
            for c in elems:
                scan_data(key,c,meta)
        except Exception:return
    def sync(exp):
        for v in exp['rows']:
            cid=numeric(v['cid'])
            if not cid or cid in rows:continue
            top=numeric(v['root']) or cid
            if top==cid:
                if len(roots)>=maximum:continue
                roots.add(cid)
            else:
                if not replies or top not in roots or per[top]>=reply_limit:continue
                per[top]+=1
            a=meta.get(cid,{}).copy()
            if not a:
                label=clean(v.get('likes'))
                a=dict(id=cid,root=top,parent=top if top!=cid else '',posted=None,text=anon(clean(v['text'])),
                    likes=int(label) if label.isdecimal() else None,media='',author=False,viewer='',expected=None)
                a['dom_only']=True
            if a['root']!=top:
                a['root']=top
                if top!=cid and not a['parent']:a['parent']=top
            a['author']=a['author'] or v['author']
            if not a['text'] and not a['media']:a['media']='非文字或未显示'
            rows[cid]=a
    with FileLock(str(path/'collect.lock'),timeout=0):
        checkpoint('启动网页')
        try:
            with lock(),sync_playwright() as pw:
                ctx=edge(pw,visible)
                try:
                    page=ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.on('response',receive)
                    page.set_default_timeout(5500)
                    page.goto(url,wait_until='domcontentloaded',timeout=50000)
                    box=page.locator('[data-e2e=comment-list]').first
                    box.wait_for(state='attached',timeout=38000)
                    page.mouse.move(500,575)
                    page.mouse.wheel(0,570)
                    page.locator('video').evaluate_all("vs=>vs.forEach(v=>v.pause())")
                    if not info['title']:info['title']=page.title()[:300]
                    checkpoint('等待首批评论')
                    last=time.monotonic()
                    saved=last
                    stale=0
                    while True:
                        if time.monotonic()-start>seconds:info['stop']='到达设置的时间上限';break
                        if (out/'stop').exists():info['stop']='用户停止';break
                        if urlsplit(page.url).path.rstrip('/')!='/video/'+key:info['stop']='网页离开目标视频';break
                        state=box.evaluate(SCAN,list(rows))
                        info['last_dom_count']=state['count']
                        info['dom_max']=max(state['count'],info.get('dom_max',0))
                        before=len(rows)
                        sync(state)
                        if len(rows)>before:
                            info['last_batch']=now()
                            stale=0
                            last=time.monotonic()
                        else:stale+=1
                        if time.monotonic()-saved>6 or (not before and rows):
                            checkpoint('采集评论及回复' if replies else '采集一级评论')
                            saved=time.monotonic()
                        if state['gate']:info['stop']='网页要求登录后继续';break
                        if len(rows)>=15000:info['stop']='到达单次总量上限';break
                        if server['blocked']:info['stop']='平台暂时限制请求';break
                        if page.locator('iframe[src*="captcha"], #captcha_container, #captcha-verify-container-main-page').filter(visible=True).count():
                            info['stop']='网页要求人工验证';break
                        todo=[a for a in state['expand'] if a[0] in roots and per[a[0]]<reply_limit and touched.get(tuple(a),0)<2 and a[0] not in one_pass] if replies else []
                        if todo:
                            cid,label,n=max(todo,key=lambda entry:rows[entry[0]].get('likes') or 0)
                            touched[(cid,label,n)]=touched.get((cid,label,n),0)+1
                            el=box.locator('#tooltip_'+cid).locator('xpath=ancestor::div[@data-e2e="comment-item"][1]').get_by_text(re.compile(r'^\s*'+r'\s*'.join(map(re.escape,label))+r'\s*$')).first
                            try:
                                if el.is_visible() and '收起' not in el.inner_text() and not el.evaluate("e=>!!e.closest('.comment-item-info-wrap,.comment-item-info-wrap + div,.comment-item-stats-container,a,[contenteditable]')"):
                                    el.click(timeout=2800)
                                    info['expand_clicks']+=1
                                    page.wait_for_timeout(1150)
                                    continue
                            except Exception:pass
                            if touched[(cid,label,n)]>=2:one_pass.add(cid)
                        if len(roots)>=maximum:
                            if replies and time.monotonic()-last<1.3:
                                page.wait_for_timeout(400)
                                continue
                            info['stop']='到达设置的一级评论上限'
                            break
                        if server['end'] and stale>=3 and time.monotonic()-last>4:info['stop']='网页已返回列表末尾';break
                        if time.monotonic()-last>(28 if rows else 40):
                            info['stop']='网页未再加载新评论' if rows else '网页未显示评论'
                            break
                        if state['count']:
                            box.locator('[data-e2e=comment-item]').last.evaluate("e=>e.scrollIntoView({block:'end',behavior:'instant'})")
                        page.mouse.move(530,650)
                        page.mouse.wheel(0,490 if stale<3 else 260)
                        if stale in (4,9,14):
                            page.mouse.wheel(0,-670)
                        if maximum<=100:
                            try:
                                box.locator('[data-e2e=comment-item]').nth(state['count']).wait_for(state='attached',timeout=1150)
                            except Exception:pass
                            page.wait_for_timeout(150)
                        else:page.wait_for_timeout(1350)
                    info['more_controls']=len(state['expand']) if 'state' in locals() else 0
                    info['end_observed']=server['end']
                finally:
                    ctx.close()
        except Timeout:
            info['stop']='专用 Edge 正忙，关闭登录窗口后重试'
        except Exception as exc:
            info['stop']='浏览器页面加载中断 '+type(exc).__name__
            if os.environ.get('DOUYIN_TEST_DIAG'):print(str(exc).splitlines()[0][:180],file=sys.stderr)
        info['finished']=now()
        info['max_per_thread']=max(per.values(),default=0)
        info['elapsed']=round(time.monotonic()-start,2)
        info['main_records_seen']=sum(v['root']==v['id'] for v in meta.values())
        info['reply_records_seen']=sum(v['root']!=v['id'] for v in meta.values())
        info['dom_fallback']=sum(bool(r.get('dom_only')) for r in rows.values())
        checkpoint('已采集' if rows else '未取得评论')
        return info

if __name__=='__main__':
    print(json.dumps(grab(resolve(sys.argv[1])),ensure_ascii=False))
