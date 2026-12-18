import subprocess, json, os, re, math, time, hashlib
from pathlib import Path
from public_video import ROOT,CACHE,download,resolve,save_json,LIMIT
from filelock import FileLock

def run(program,*args):
    p=subprocess.run([str(ROOT/'bin'/f'{program}.exe'),'-nostdin' if program=='ffmpeg' else '-hide_banner','-protocol_whitelist','file,pipe','-v','error',*map(str,args)],capture_output=True,timeout=900,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode:raise ValueError(p.stderr.decode('utf8','replace')[-450:])
    return p.stdout

def identify(source):
    if re.match(r'^[a-zA-Z]:[\\/]',source):
        p=Path(source).resolve(strict=True)
        if not re.match(r'^[a-zA-Z]:[\\/]',str(p)) or p.suffix.lower() not in {'.mp4','.mov','.webm','.mkv','.m4v'} or not p.is_file() or ':' in str(p)[2:]:
            raise ValueError('仅支持本机视频文件')
        if p.stat().st_size>LIMIT:raise ValueError('上限 1 GiB')
        with p.open('rb') as f: return 'local-'+hashlib.file_digest(f,'sha256').hexdigest()[:24],p
    return resolve(source),None

def probe(src):
    j=json.loads(run('ffprobe','-show_entries','format=duration:stream=codec_type,width,height','-of','json',src))
    v=next((i for i in j['streams'] if i['codec_type']=='video'),None)
    if not v:raise ValueError('无视频轨')
    duration=float(j['format']['duration'])
    if not 0<duration<=3600 or v['width']*v['height']>35000000:raise ValueError('上限 60 分钟、3500 万像素')
    return dict(seconds=round(duration,3),width=v['width'],height=v['height'],audio=any(i['codec_type']=='audio' for i in j['streams']))

def stamp(sec,srt=False):
    msec=round(sec*1000);s,ms=divmod(msec,1000);m,s=divmod(s,60);h,m=divmod(m,60)
    if srt:return f'{h:02}:{m:02}:{s:02},{ms:03}'
    return f'{60*h+m:02}:{s:02}.{ms//100}'

def transcribe(src,d,progress):
    if not (ROOT/'model/model.bin').is_file():
        raise ValueError('尚未安装语音组件。用 batch 快审，或在安装目录运行 py -3.11 install.py 对应客户端 --speech')
    from faster_whisper import WhisperModel
    wav=d/'speech.wav'
    run('ffmpeg','-y','-i',src,'-map','0:a:0','-vn','-ac','1','-ar','16000',wav)
    model=WhisperModel(str(ROOT/'model'),device='cpu',compute_type='int8',cpu_threads=min(os.cpu_count() or 4,8),local_files_only=True)
    title=read(d/'public.json')['title'] if (d/'public.json').exists() else src.stem
    terms=list(dict.fromkeys(re.findall(r'[A-Za-z][A-Za-z0-9._-]{1,22}',title)))[:10]
    zh=bool(re.search('[一-龥]',title))
    prompt=('以下是简体中文的语音转写。' if zh else '')+' '.join(terms)
    from opencc import OpenCC
    simplify=OpenCC('t2s')
    items,info=model.transcribe(str(wav),beam_size=3,vad_filter=True,condition_on_previous_text=False,language=None,initial_prompt=prompt or None)
    parts=[]
    for part in items:
        line=part.text.strip()
        if info.language=='zh':line=simplify.convert(line)
        if not line:continue
        parts.append(dict(start=round(part.start,3),end=round(part.end,3),text=line))
        if len(parts)%8==1:progress('转写 '+stamp(part.end))
    srt=''.join(f"{i}\n{stamp(x['start'],True)} --> {stamp(x['end'],True)}\n{x['text']}\n\n" for i,x in enumerate(parts,1))
    (d/'captions.srt').write_text(srt,encoding='utf-8-sig')
    (d/'transcript.txt').write_text('\n'.join(f"[{stamp(x['start'])}] {x['text']}" for x in parts),encoding='utf8')
    save_json(d/'speech.json',dict(language=info.language,segments=parts))

def read(path):
    return json.loads(path.read_text(encoding='utf8'))

def status(d,phase):
    save_json(d/'status.json',dict(id=d.name,phase=phase,updated=time.time()))


def frame(src,t):
    return run('ffmpeg','-ss',str(round(t,3)),'-i',src,'-map','0:v:0','-frames:v','1','-vf',"scale='min(1280,iw)':-2",'-q:v','3','-f','image2pipe','-c:v','mjpeg','pipe:1')

def visuals(src,d,info):
    from PIL import Image,ImageDraw,ImageFont,ImageOps
    secs=info['seconds']
    cuts=run('ffmpeg','-i',src,'-an','-vf',r"fps=6,scale=256:-2,select=gt(scene\,0.30),metadata=print:file=-",'-f','null','NUL').decode('ascii','ignore')
    changes=[float(v) for v in re.findall(r'pts_time:([0-9.]+)',cuts)]
    n=min(30,max(4,math.ceil(secs/3)))
    times={round(t,2) for t in [0,1,3,6,10,secs-4,secs-1]+[i*secs/n for i in range(1,n)] if 0<=t<secs}
    for t in changes:
        if len(times)>=48:break
        if t+0.25<secs and min(abs(s-t) for s in times)>min(2,secs/25):times.add(round(t+0.25,2))
    entries=[]
    (d/'frames').mkdir(exist_ok=True)
    for t in sorted(times):
        data=frame(src,t)
        if not data:continue
        file=f'frames/{len(entries)+1:03}.jpg'
        (d/file).write_bytes(data)
        entries.append(dict(time=t,file=file))
    if not entries: raise ValueError('无法提取视频帧')
    vertical=info['height']>info['width']
    w,h,cols=(270,450,4) if vertical else (480,270,3)
    font=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',19)
    sheets=[]
    for start in range(0,len(entries),12):
        page=entries[start:start+12]
        canvas=Image.new('RGB',(cols*w,math.ceil(len(page)/cols)*(h+32)),'#121820')
        draw=ImageDraw.Draw(canvas)
        for i,e in enumerate(page):
            with Image.open(d/e['file']) as im:
                thumb=ImageOps.contain(im,(w-4,h-4))
                x,y=i%cols*w,i//cols*(h+32)
                canvas.paste(thumb,(x+(w-thumb.width)//2,y+(h-thumb.height)//2))
                draw.text((x+10,y+h+3),f"{start+i+1:02}   {stamp(e['time'])}",font=font,fill='#8bece1')
        sheets.append(f'board-{len(sheets)+1}.jpg')
        canvas.save(d/sheets[-1],quality=89)
    save_json(d/'visuals.json',dict(frames=entries,boards=sheets,scene_candidates=changes))

def process(key,local=None):
    d=CACHE/key
    d.mkdir(parents=True,exist_ok=True)
    with FileLock(str(d/'job.lock'),timeout=2):
        try:
            if (d/'result.json').exists():return read(d/'result.json')
            status(d,'读取本地文件' if local else '获取公开视频')
            src=local or download(key)
            meta={'id':key,'title':src.name} if local else read(d/'public.json')
            info=probe(src)
            if not local and meta['page_seconds']-info['seconds']>max(4,meta['page_seconds']*.02):
                raise ValueError('播放片段比页面标注短，无法确认完整性')
            save_json(d/'source.json',dict(source=str(src),**info))
            if not (d/'visuals.json').exists():
                status(d,'检测画面变化并抽帧')
                visuals(src,d,info)
            vis=read(d/'visuals.json')
            if info['audio'] and not (d/'speech.json').exists():
                status(d,'载入本地语音模型')
                transcribe(src,d,lambda phase:status(d,phase))
            sp=read(d/'speech.json') if info['audio'] else {'language':None,'segments':[]}
            note=''
            if sp['language'] in ('zh','yue') and sp['segments'] and not (d/'screen.json').exists():
                try:
                    status(d,'核对画面文字')
                    screen_lines(src,d,lambda phase:status(d,phase))
                except Exception as exc:note='画面文字采样失败，语音与关键帧可用 '+type(exc).__name__
            result={'screen_samples':len(read(d/'screen.json')) if (d/'screen.json').exists() else 0,'note':note,**meta,**info,'phase':'完成','folder':str(d),'frames':len(vis['frames']),'boards':vis['boards'],
                    'scene_candidates':len(vis['scene_candidates']),'language':sp['language'],'segments':len(sp['segments']),
                    'captions':str(d/'captions.srt') if info['audio'] else None,
                    'transcript':str(d/'transcript.txt') if info['audio'] else None}
            save_json(d/'result.json',result)
            status(d,'完成')
            return result
        except Exception as e:
            status(d,'失败 '+str(e)[:350])
            raise


def screen_lines(src,d,progress):
    """Independent visual evidence: bottom-centre text at sampled speech times."""
    import av
    from rapidocr_onnxruntime import RapidOCR
    parts=read(d/'speech.json')['segments']
    if not parts:return
    times=[(i,(p['start']+p['end'])/2) for i,p in enumerate(parts)]
    times=times[::max(1,math.ceil(len(times)/300))]
    engine=RapidOCR(intra_op_num_threads=4,inter_op_num_threads=1,det_limit_side_len=736,det_limit_type='max',use_cls=False)
    it=iter(times)
    i,t=next(it)
    lines={}
    with av.open(str(src),options={'protocol_whitelist':'file,pipe'}) as container:
        stream=container.streams.video[0]
        stream.thread_type='AUTO'
        start=(stream.start_time or 0)*float(stream.time_base)
        for pic in container.decode(stream):
            if pic.time is None or pic.time-start<t:continue
            if i%20==0:progress('核对画面文字 '+stamp(t))
            w,h=pic.width,pic.height
            crop=pic.to_ndarray(format='bgr24')[int(h*.76):int(h*.995),int(w*.08):int(w*.92)].copy()
            rows,_=engine(crop)
            options=[(sum(p[1] for p in pts),text) for pts,text,score in (rows or [])
                if score>=.85 and abs(sum(p[0] for p in pts)/4-crop.shape[1]/2)<crop.shape[1]*.15 and len(text)>1]
            if options:lines[str(i)]={'at':round(pic.time-start,2),'text':max(options)[1]}
            try:i,t=next(it)
            except StopIteration:break
    save_json(d/'screen.json',lines)
