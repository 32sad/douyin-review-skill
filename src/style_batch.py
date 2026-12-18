"""Local evidence for comparing short videos. No credentials or external AI API."""
import sys, re, os, subprocess, base64, html, uuid, statistics, math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from analyze import CACHE, ROOT, identify, read, save_json, process, run, probe, download, FileLock, stamp

def video(key):
    if not re.fullmatch(r'(?:[0-9]{15,22}|local-[a-f0-9]{24})',key):
        raise ValueError('需要作品 ID 或本地视频任务 ID')
    return CACHE/key

def batchdir(key):
    if not re.fullmatch('batch-[a-f0-9]{20}',key):raise ValueError('批次编号无效')
    return CACHE/'batches'/key

def sequence(key,start=0.,duration=2.):
    from PIL import Image,ImageDraw,ImageFont
    d=video(key)
    info=read(d/'source.json')
    if not (0<=start<info['seconds'] and .2<=duration<=8):
        raise ValueError('起点须在视频内，时长 0.2 至 8 秒')
    duration=min(duration,info['seconds']-start)
    cols,w,h=(4,252,448) if info['width']<info['height'] else (3,432,244)
    step=duration/12
    path=d/('motion-%.4f-%.4f.jpg'%(start,duration))
    if path.exists():return path
    vf=f"fps={1/step:.7f}:round=up,scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    data=run('ffmpeg','-ss',f'{start:.6f}','-i',info['source'],'-an','-map','0:v:0','-frames:v','12','-vf',vf,'-pix_fmt','rgb24','-f','rawvideo','pipe:1')
    size=w*h*3
    count=len(data)//size
    if not count:raise ValueError('该时间段无可读帧，尝试更早的起点')
    board=Image.new('RGB',(cols*(w+4),math.ceil(count/cols)*(h+30)),'#111c2b')
    draw=ImageDraw.Draw(board)
    font=ImageFont.truetype(os.path.join(os.environ.get('WINDIR',os.environ.get('SystemRoot','C:/Windows')),'Fonts','consola.ttf'),17)
    for i in range(count):
        x=i%cols*(w+4);y=i//cols*(h+30)
        board.paste(Image.frombytes('RGB',(w,h),data[i*size:(i+1)*size]),(x,y))
        draw.text((x+7,y+h+3),f"{i+1:02}   ~ {start+i*step:.3f} s",font=font,fill='#89e8dc')
    tmp=path.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    board.save(tmp,'JPEG',quality=90)
    tmp.replace(path)
    return path

def detect(src,seconds,vertical):
    import numpy as np
    w,h=(72,128) if vertical else (128,72)
    # Bound peak memory even for hour-long material.
    broad=[];local=[];n=busy=0;prev=None
    for begin in range(0,math.ceil(seconds),180):
        raw=run('ffmpeg','-ss',begin,'-i',src,'-t',min(180,seconds-begin),'-an','-map','0:v:0','-vf',f'fps=6,scale={w}:{h}','-pix_fmt','gray','-f','rawvideo','pipe:1')
        for i,f in enumerate(np.frombuffer(raw,dtype='uint8').reshape(-1,h,w)):
            now=f.astype('int16')
            if prev is not None:
                diff=np.abs(now-prev)
                ratio=float((diff>28).mean())
                t=begin+i/6
                n+=1;busy+=ratio>=.05
                if ratio>=.4:
                    if broad and t-broad[-1][2]<.5:
                        old=broad[-1]
                        broad[-1]=(*max((ratio,t),old[:2]),t)
                    else:broad.append((ratio,t,t))
                elif .012<=ratio<=.22:
                    local.append((float(diff.mean()),t))
            prev=now
    def pick(items,exclude):
        chosen=[]
        for _,t,*rest in sorted(items,reverse=True):
            if t>=2 and t<seconds-.5 and all(abs(t-p)>min(6,seconds/6) for p in chosen+exclude):
                chosen.append(round(t,3))
                if len(chosen)>=3:break
        return chosen
    peaks=pick(broad,[])
    return dict(samples=n+int(prev is not None),active_pct=round(100*busy/n,1) if n else None,
        broad_events=len(broad),broad_at=peaks,local_at=pick(local,peaks))

def inspect(key,path,speech):
    d=video(key)
    d.mkdir(exist_ok=True,parents=True)
    if speech:process(key,path)
    with FileLock(str(d/'job.lock'),timeout=60):
        src=path or download(key)
        meta=read(d/'public.json') if not path else dict(title=path.name,author='')
        info=probe(src)
        if not path and meta['page_seconds']-info['seconds']>max(4,meta['page_seconds']*.02):
            raise ValueError('播放时长不足，跳过该片')
        save_json(d/'source.json',dict(source=str(src),**info))
        seconds=min(info['seconds'],meta.get('page_seconds') or info['seconds'])
        vertical=info['width']<info['height']
        cache=d/'activity-v1.json'
        if not cache.exists():save_json(cache,detect(src,seconds,vertical))
        m=read(cache)
        line=dict(id=key,title=meta['title'][:95],author=meta.get('author',''),seconds=seconds,
            size=f"{info['width']}×{info['height']}",audio=info['audio'],**m)
        if speech and info['audio']:
            parts=read(d/'speech.json')['segments']
            line.update(segments=len(parts),opening=''.join(p['text'] for p in parts if p['start']<6)[:130],
                chars_min=round(sum(len(re.sub(r'\s','',p['text'])) for p in parts)*60/seconds))
        windows=[('开场',0)]
        if seconds>2.25:windows.append(('开场续帧',2))
        for label,arr,fallback in [('局部变化',m['local_at'],.42),('大范围变化',m['broad_at'],.74)]:
            t=(arr or [seconds*fallback])[0]
            s=round(min(max(0,t-1),max(0,seconds-2)),3)
            if all(abs(s-v)>=1 for _,v in windows):windows.append((label if arr else '片中抽样',s))
        end=max(0,round(seconds-2.2,3))
        if all(abs(end-v)>=1.5 for _,v in windows):windows.append(('收尾',end))
        line['strips']=[dict(label=label,start=t,image=str(sequence(key,t))) for label,t in windows]
        return line

def preview(key,t):
    d=video(key)
    path=d/f'silent-{t:.4f}.mp4'
    if not path.exists():
        src=read(d/'source.json')['source']
        tmp=path.with_suffix('.'+uuid.uuid4().hex+'.mp4')
        try:
            run('ffmpeg','-ss',t,'-i',src,'-t','2','-an','-sn','-map','0:v:0','-map_metadata','-1','-map_chapters','-1',
                '-vf','fps=24,scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1',
                '-vcodec','libx264','-preset','veryfast','-crf','24','-pix_fmt','yuv420p','-movflags','+faststart',tmp)
            tmp.replace(path)
        finally:tmp.unlink(missing_ok=True)
    return base64.b64encode(path.read_bytes()).decode('ascii')

def report(folder,state):
    esc=html.escape
    rows=state['items']
    body=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>视频审片台 · 动效与节奏</title><style>
body{margin:auto;max-width:1160px;padding:4vw;background:#0c1626;color:#e5eef9;font:16px/1.7 "Microsoft YaHei",sans-serif}
b,summary,a{color:#79e3d2}h1,h2{line-height:1.4}article{border-top:1px solid #39516c;padding:18px 0;margin-top:36px}
p{color:#b4c6de}small{letter-spacing:2px}summary{cursor:pointer;padding:15px;background:#192d44;border-radius:7px;margin:6px 0}img{display:block;width:100%;height:auto}
table{width:100%;text-align:left;border-collapse:collapse}td,th{border-bottom:1px solid #39516c;padding:10px 4px}a{text-decoration:none}
video{width:100%;max-height:410px;background:#080f19;border-radius:7px;display:block}
.clips{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:18px;margin-bottom:24px}
.clip b{display:block;margin-bottom:6px}.note{padding:16px 22px;border-left:4px solid #79e3d2;background:#17293c;margin:18px 0}
</style><small>VIDEO REVIEW　 /　 动效与节奏</small><h1>逐条看开场、局部变化与转场</h1>''']
    body.append(f"<b>成功 {len(rows)}　跳过重复 {state['duplicates']}　失败 {len(state['errors'])}</b><p>{esc(state['scope'])}</p>")
    profile=state.get('profile')
    if profile:
        by_id={a['id']:a for a in profile['videos']}
        body.append(f'<div class="note"><a href="{esc(profile["url"])}">抖音号 {esc(profile["handle"])}</a>　核对时间 {esc(profile["as_of"][:16].replace("T"," "))}（北京时间）<br>按发布时刻降序，已核对 {profile["checked"]} 项，识别到图文 {profile["notes"]} 条，未通过核对 {len(profile["excluded"])} 条，较早置顶 {len(profile["older_pinned"])} 条。仅统计可见作品。</div>')
        for a in profile['excluded']:body.append(f'<small>{esc(a["id"])} · {esc(a["reason"])}</small><br>')
    body.append('<table><tr><th>作品</th><th>时长</th><th>活跃占比</th><th>大变化段</th></tr>')
    for i,r in enumerate(rows,1):
        body.append(f'<tr><td><a href="#v{i}">{i:02}　{esc(r["title"][:26] if profile else (r["author"] or r["title"][:22]))}</a></td><td>{stamp(r["seconds"])}</td><td>{r["active_pct"] if r["active_pct"] is not None else "—"}%</td><td>{r["broad_events"]}</td></tr>')
    body.append('</table><p>每秒抽 6 帧。相邻帧灰度差超过 28 的像素占比达到 5% 计为活跃，达到 40% 计为大变化，间隔不足半秒合并。局部变化取 1.2% 至 22% 范围内变化突出的时刻。数字会受运镜、光照和主体运动影响，需看图核实。时间为近似秒数。</p>')
    for i,r in enumerate(rows,1):
        body.append(f'<article id="v{i}"><small>{i:02}　{esc(r["author"] or "本地文件")}　 /　{r["size"]}</small><h2>{esc(r["title"])}</h2>')
        if profile:
            item=by_id[r['id']]
            body.append(f'<a href="{esc(item["url"])}">打开作品　{esc(item["published"][:16].replace("T"," "))} {" · 置顶" if item["pinned"] else ""}</a>')
        if 'opening' in r:body.append(f'<p>开场机器转写（可能有误）　{esc(r["opening"])}　·　全片转写约 {r["chars_min"]} 字符/分钟</p>')
        body.append('<p>点击播放约 2 秒的静音循环片段。下方可展开连续帧，查看每一处变化。</p><div class="clips">')
        for clip in r['strips']:
            try:
                mp4=preview(r['id'],clip['start'])
                body.append(f'<div class="clip"><b>{clip["label"]}　{stamp(clip["start"])}</b><video controls loop muted playsinline preload="metadata" src="data:video/mp4;base64,{mp4}"></video></div>')
            except Exception:
                body.append('<p>短片生成失败，可查看下方连续帧。</p>')
        body.append('</div>')
        for j,s in enumerate(r['strips']):
            data=base64.b64encode(Path(s['image']).read_bytes()).decode('ascii')
            body.append(f'<details><summary>{s["label"]}　 /　{stamp(s["start"])} 起</summary><img loading="lazy" alt="从左至右按时间排序" src="data:image/jpeg;base64,{data}"></details>')
        body.append('</article>')
    for err in state['errors']:body.append(f'<p>第 {err["index"]} 条　{esc(err["reason"])}</p>')
    dest=folder/'审片台.html'
    dest.write_text(''.join(body)+'</html>',encoding='utf8')
    return str(dest)


def worker(key):
    folder=batchdir(key)
    f=folder/'status.json'
    state=read(f)
    seen=set()
    try:
        for i,source in enumerate(read(folder/'input.json'),1):
            state.update(phase='处理中',current=i)
            save_json(f,state)
            try:
                vid,path=identify(source.strip())
                if vid in seen:
                    state['duplicates']+=1
                    continue
                seen.add(vid)
                state['items'].append(inspect(vid,path,state['speech']))
            except Exception as exc:
                state['errors'].append(dict(index=i,reason=str(exc)[:230] or type(exc).__name__))
        rows=state['items']
        authors={}
        for r in rows:
            a=r['author'] or '本地未标注'
            authors[a]=authors.get(a,0)+1
        state.update(authors=authors,success=len(rows),scope='按作者分别归纳。昵称仅用于初筛，需核对身份。单条或同源剪辑只代表样片。')
        if len(authors)>1:state['scope']='本批包含不同作者或本地素材，请分组查看，不能合并为一位博主的风格。'
        if rows:state['median_seconds']=round(statistics.median(r['seconds'] for r in rows),2)
        if 'profile' in state:
            state['scope']='按公开分享页作者标识核实，并按实际发布时间选取最近可核实的作品。仅描述本次样本。'
        state['phase']='生成审片台'
        save_json(f,state)
        state['report']=report(folder,state)
        state['phase']='完成' if rows else '全部失败'
    except Exception as e:state.update(phase='失败',message=str(e)[:230])
    finally:
        save_json(f,state)
        (folder/'input.json').unlink(missing_ok=True)
    return state

def start(sources,speech=False,wait=False):
    if not isinstance(sources,list) or not 1<=len(sources)<=20 or not all(isinstance(s,str) and 0<len(s.strip())<=4096 for s in sources):
        raise ValueError('一次传 1 至 20 条独立作品链接、作品 ID 或本地视频路径')
    key='batch-'+uuid.uuid4().hex[:20]
    folder=batchdir(key)
    folder.mkdir(parents=True)
    state=dict(id=key,phase='排队',total=len(sources),speech=speech,items=[],duplicates=0,errors=[])
    save_json(folder/'input.json',sources)
    save_json(folder/'status.json',state)
    if wait:return worker(key)
    subprocess.Popen([str(ROOT/'.venv/Scripts/python.exe'),'-I',str(ROOT/'style_batch.py'),key],cwd=ROOT,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    return state

def arguments(subs):
    sub=subs.add_parser('batch')
    sub.add_argument('sources',nargs='+')
    sub.add_argument('--speech',action='store_true')
    sub.add_argument('--background',action='store_true')
    subs.add_parser('batch-status').add_argument('key')
    sub=subs.add_parser('motion')
    sub.add_argument('key')
    sub.add_argument('start',type=float)
    sub.add_argument('--duration',type=float,default=2)

def dispatch(a):
    if a.cmd=='batch':return start(a.sources,a.speech,not a.background)
    if a.cmd=='batch-status':return read(batchdir(a.key)/'status.json')
    return dict(image=str(sequence(a.key,a.start,a.duration)))

def register(m):
    from typing import Any
    from mcp.server.fastmcp import Image
    @m.tool()
    def douyin_batch_start(sources:list[str],speech:bool=False)->dict[str,Any]:
        """批量审片。1 至 20 条单作品分享链接、作品 ID 或本地视频绝对路径。默认快速画面模式，speech=true 另做口播、字幕采样及分镜。返回批次 id。"""
        return start(sources,speech)
    @m.tool()
    def douyin_batch_status(job_id:str)->dict[str,Any]:
        """传批次 id 查进度、作品 id、开场与变化时间、HTML 审片台。active_pct 是变化像素达 5% 的相邻样本占比。变化不等于动效或切镜。每条用 douyin_motion 看图。"""
        return read(batchdir(job_id)/'status.json')
    @m.tool()
    def douyin_motion(job_id:str,start:float=0,duration:float=2)->Image:
        """传单条作品任务 id、起点秒数、时长 0.2 至 8 秒。按时间顺序返回至多 12 幅等间隔画面，用于核实字幕进出、运镜、局部动画和转场。"""
        return Image(data=sequence(job_id,start,duration).read_bytes(),format='jpeg')

if __name__=='__main__':worker(sys.argv[1])
