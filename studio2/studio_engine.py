from studio_base import *
from studio_story import *
from bisect import bisect_right,bisect_left
import statistics,base64
def check_mode(mode):
    if mode not in MODES:raise ValueError('模式 quick / edit / motion / story')
    return mode
def result_path(d,mode):return d/('result-'+check_mode(mode)+'.json')
def status(key,mode):
    d=job(key)
    obj=load(d/('state-'+check_mode(mode)+'.json'),dict(phase='未开始',mode=mode,id=key))
    if obj['phase']=='完成':
        obj=load(result_path(d,mode),obj)
        info=read(d/'source.json')
        p=Path(info['source'])
        obj['media_available']=p.is_file() and statkey(p)==info['signature']
    elif obj['phase'] not in ('未开始','失败') and time.time()-obj.get('updated',0)>120:
        try:
            with mutex(d):
                if obj['phase']!='排队' or time.time()-obj['updated']>21600:obj.update(phase='中断',message='请再次启动，已完成的阶段会复用')
        except Timeout:pass
    return obj
def set_state(d,mode,phase,pct=0,message=''):
    save(d/('state-'+check_mode(mode)+'.json'),dict(id=d.name,mode=mode,phase=phase,pct=pct,updated=time.time(),message=message))
def spawn(args):
    return subprocess.Popen([str(PY),'-X','utf8','-I',str(APP/'studio.py'),*args],cwd=APP,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW|subprocess.BELOW_NORMAL_PRIORITY_CLASS)
def resolve_source(x):
    if re.fullmatch(ID,x.strip()):return x.strip(),None
    return identify(x.strip())
def start(x,mode='story',series='',episode=0,refresh=False,wait=False):
    check_mode(mode)
    if mode=='story' and not ((MODELS/'campplus.onnx').is_file() and (BASE/'model/model.bin').is_file()):
        raise ValueError('剧情研究需要完整安装。请重跑 install.cmd 选 Y，或改用动效研究。')
    key,local=resolve_source(x);d=job(key);d.mkdir(parents=True,exist_ok=True)
    if series and (mode!='story' or not 1<=episode<=10000 or len(series)>100):raise ValueError('连续剧请用 story 模式并指定集号')
    with FileLock(str(d/'start.lock'),timeout=5):
        if series:
            with database() as db:
                prior=db.execute('SELECT job FROM episodes WHERE series=? AND ep=?',(series,episode)).fetchone()
                if prior and prior['job']!=key:raise ValueError('该系列集号已使用，请核对集号')
        st=status(key,mode)
        if st['phase']=='完成' and not refresh and st['media_available'] and (not local or str(local)==read(d/'source.json')['source']):
            touch(d)
            if series:attach(key,series,episode)
            maintain(key)
            return st
        if st['phase'] not in ('完成','未开始','失败','中断') and not (st['phase']=='排队' and time.time()-st['updated']>21600):
            return st
        set_state(d,mode,'排队')
        opts=[key,mode,str(local or ''),series,str(episode),'yes' if refresh else 'no']
        if not wait:
            try:spawn(['worker',*opts])
            except Exception as ex:
                set_state(d,mode,'失败',message=str(ex));raise
            return status(key,mode)
    return worker(*opts)
def worker(key,mode,local,series,episode,refresh):
    check_mode(mode);d=job(key)
    try:
        # Serialize heavy work, not report or cache reads.
        with FileLock(str(DATA/'analysis.lock'),timeout=21600),FileLock(str(d/'busy.lock'),timeout=120):
            process_setup()
            set_state(d,mode,'读取素材',1)
            if local and identify(local)[0]!=key:raise ValueError('排队后原文件有变化')
            before=load(d/'source.json',{})
            path,info=source(d,Path(local) if local else None)
            out=analyze(path,info,d,mode,refresh=='yes')
            if series:attach(key,series,int(episode))
            touch(d);save(result_path(d,mode),out);set_state(d,mode,'完成',100)
    except Exception as e:
        import traceback
        write(d/('failure-'+check_mode(mode)+'.log'),traceback.format_exc())
        set_state(d,mode,'失败',message=str(e)[:350] or type(e).__name__)
        raise
    finally:maintain(key)
    return out
def analyze(path,info,d,mode,refresh):
    from studio_vision import scan
    from studio_audio import audio,sync
    from studio_text import read_screen
    last_pct=1
    def stage(base,weight):
        def update(name,pct):
            nonlocal last_pct
            last_pct=max(last_pct,round(base+min(1,max(0,pct))*weight,1))
            set_state(d,mode,name,last_pct)
        return update
    vfile=d/('vision-'+mode+'.json')
    s=None if refresh else load(vfile)
    if s is None:
        s=scan(path,info,mode,stage(2,36));save(vfile,s)
    set_state(d,mode,'声画时间轴',39)
    if (d/'audio.json').exists() and (mode!='story' or (d/'turns.json').exists()) and not refresh:
        au=read(d/'audio.json')
        au['turns']=load(d/'turns.json',[]) if mode=='story' else []
    else:
        au=audio(path,d,info,mode=='story',stage(39,15),refresh)
    if mode!='story':au['turns']=[]
    sync(s['shots'],au)
    text=dict(samples=[],tracks=[],face_tracks=0)
    if mode!='quick':
        tf=d/('text-'+mode+'.json')
        if refresh and (d/('evidence-'+mode)/'samples.jsonl').is_file():
            # Ignore the previous memo on explicit re-analysis.
            write(d/('evidence-'+mode)/'samples.jsonl','')
        text=None if refresh else load(tf)
        if text is None:
            text=read_screen(path,s,d,stage(54,39));save(tf,text)
    set_state(d,mode,'整理剧情与镜头',94)
    story=compose(text,au,s['shots'],info['seconds']) if mode=='story' else dict(cues=[],chapters=[],chat_names={},voices={})
    if mode=='story':
        save(d/'story.json',story);index_story(d.name,story)
    return deliver(d,path,mode,info,s,au,text,story)
def thumbs(path,d,mode,shots):
    from studio_vision import sampled,jpeg
    sub=d/('thumbs-'+mode);sub.mkdir(exist_ok=True)
    stride=max(1,math.ceil(len(shots)/600))
    which={v['sample']:v for v in shots[::stride]}
    for t,v in which.items():v['thumb']=sub.name+'/'+str(v['n'])+'.jpg'
    todo=[t for t,v in which.items() if not (d/v['thumb']).is_file()]
    if todo:
        for target,t,img in sampled(path,todo,edge=276):
            write(d/which[target]['thumb'],jpeg(img,81),True)
def deliver(d,path,mode,info,s,au,text,story):
    from studio_track import table
    shots=s['shots'];secs=info['seconds'];cuts=len(shots)-1
    thumbs(path,d,mode,shots)
    for sh in shots:
        samples=[f for f in text['samples'] if f['shot']==sh['n']]
        h=max((v['box'][3] for f in samples for v in f['faces']),default=0)
        sh['framing']='未观察到清晰人脸' if not h else '脸部特写候选' if h>.44 else '近景候选' if h>.23 else '中远景候选'
        sh['words']=[q for f in samples for q in f['new'] if len(q)>3 and not NOISE.search(q)][:4]
        if sh.get('thumb') and not (d/sh['thumb']).exists():sh.pop('thumb')
    metrics=dict(shot_count=len(shots),cuts=cuts,median_seconds=round(statistics.median(x['duration'] for x in shots),2),mean_seconds=round(secs/len(shots),2),
        cuts_per_minute=round(60*cuts/secs,2),opening_cuts=sum(i['start']<3 for i in shots[1:]),high=sum(i['transition'].get('confidence')=='高' for i in shots),
        near_onset=sum(v.get('onset_ms') is not None and abs(v['onset_ms'])<=80 for v in shots[1:]),
        bpm=au['bpm'],ocr_frames=len(text['samples']),text_tracks=len(text['tracks']),face_tracks=text['face_tracks'],turns=len(au['turns']),clues=len(story['cues']),highlights=len(story.get('highlights',[])))
    name='拉片-'+mode
    report=d/(name+'.html')
    out=dict(version='2.0',id=d.name,phase='完成',pct=100,mode=mode,title=info['title'][:110],kind=info['kind'],seconds=secs,frames=s['frames'],sample_fps=s['median_fps'],**metrics,folder=str(d),report=str(report),csv=str(d/(name+'.csv')),updated=time.time())
    from studio_accents import accents
    effects=accents(s,text,au)
    out['effects']=len(effects)
    write(d/('动效片段-'+mode+'.csv'),table(['开始秒','结束秒','定位秒','镜号','检测','证据','声音偏移ms'],[[v['start'],v['end'],v['at'],v['shot'],v['kind'],v['text'],v['onset_ms']] for v in effects]))
    obj=dict(summary=out,effects=effects,shots=shots,events=s['events'],palette=s['palette'],audio=au,story=story,wh=s['wh'])
    save(d/('timeline-'+mode+'.json'),obj)
    write(d/(name+'.csv'),table(['镜号','起点秒','终点秒','时长秒','分析帧序号(0起)','转场候选','模型分数','画面运动','可靠采样占比','景别估计','最近声音起点偏移ms','最近拍点偏移ms','屏幕摘录'],
        [[sh['n'],sh['start'],sh['end'],sh['duration'],sh['frame'],sh['transition']['type'],sh['transition'].get('score'),sh['move'],sh['coverage'],sh['framing'],sh['onset_ms'],sh['beat_ms'],' / '.join(sh['words'])] for sh in shots]))
    if mode!='quick':
        write(d/('文字轨迹-'+mode+'.csv'),table(['编号','内容','首次采样秒','末次采样秒','样本数','特征','水平差px','垂直差px','字色估计','字幕候选'],
               [[v[k] for k in ('id','text','start','end','samples','kind','dx','dy','color','subtitle')] for v in text['tracks']]))
    if mode=='story':
        write(d/'重点段落.csv',table(['秒','镜头','类型','原文','依据','运动'],[[v['at'],v['shot'],v['label'],v['text'],v['reason'],v['move']] for v in story.get('highlights',[])]))
        write(d/'剧情线索.csv',table(['秒','证据源','标记候选','说话人候选','屏幕时钟','原文'],[[v['at'],v['kind'],v['label'],v['who'],v.get('clock',''),v['text']] for v in story['cues']]))
    set_state(d,mode,'构建交互报告',98)
    render(d,mode)
    return out
def payload(d,mode,portable=False):
    check_mode(mode)
    obj=read(d/('timeline-'+mode+'.json'));s=read(d/('vision-'+mode+'.json'))
    info=read(d/'source.json')
    path=Path(info['source'])
    uri=path.as_uri() if path.is_file() and statkey(path)==info['signature'] else ''
    obj.update(notes=notes(d.name),times=s['times'],media=uri if portable else 'media/'+d.name,mode=mode)
    txt=load(d/('text-'+mode+'.json'),{'tracks':[]})
    obj['texts']=[{k:v[k] for k in ('id','text','start','end','samples','kind','color','subtitle','dx','dy')} for v in txt['tracks']]
    obj['layers']=[]
    for f in sorted(d.glob('track-*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:24]:
        if link(f) or not re.fullmatch('track-[0-9a-f]{12}.json',f.name):continue
        v=read(f)
        if v.get('mode')==mode and v['rows']:
            proof=d/('proof-%.5f-%.5f.jpg'%(v['start'],v['duration']))
            if proof.is_file() and not link(proof) and not any(t.get('start')==v['start'] and t.get('proof') for t in obj['layers']):
                v['proof']='data:image/jpeg;base64,'+base64.b64encode(proof.read_bytes()).decode('ascii')
            obj['layers'].append({k:v[k] for k in ('file','anchor','curve','start','duration','box','rows','stop','name','proof') if k in v})
    obj['flow']=[[a[1],a[2],a[3],a[4],a[6],a[7]] for a in s['motion']]
    for sh in obj['shots']:
        if sh.get('thumb'):
            p=d/sh['thumb']
            if p.exists():sh['thumb']='data:image/jpeg;base64,'+base64.b64encode(p.read_bytes()).decode('ascii')
            else:sh.pop('thumb')
    return obj
def render(d,mode,dest=None):
    obj=payload(d,mode,True)
    safe=json.dumps(obj,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    html=(APP/'review.html').read_text(encoding='utf8').replace('/*PAYLOAD*/null',safe)
    out=dest or d/('拉片-'+mode+'.html');write(out,html)
    return str(out)
def query(key,mode,section='shots',offset=0,limit=30,start=0.,end=3601.,contains=''):
    d=job(key);check_mode(mode)
    if not (0<=offset and 1<=limit<=150 and 0<=start<end):raise ValueError('检查分页与时间范围')
    if section in ('motion','changes'):
        s=read(d/('vision-'+mode+'.json'))
        if section=='motion':rows=[dict(zip(s['motion_columns'].split(','),v)) for v in s['motion']]
        else:rows=[dict(at=t,frame=i,net_last=s['net'][i],gradual=s['gradual'][i],difference=s['change'][i][0]) for i,t in enumerate(s['times'])]
    elif section in ('samples','tracks'):rows=load(d/('text-'+mode+'.json'),{'tracks':[],'samples':[]})[section]
    elif section=='notes':rows=notes(key)
    else:
        obj=read(d/('timeline-'+mode+'.json'))
        if section in ('shots','events','palette','effects'):rows=obj.get(section,[])
        elif section in ('cues','chapters','highlights'):rows=obj['story'].get(section,[])
        elif section=='turns':rows=obj['audio']['turns']
        elif section in ('beats','onsets','quiet'):rows=[dict(at=v[0],end=v[1]) if isinstance(v,list) else dict(at=v) for v in obj['audio'][section]]
        else:raise ValueError('无此数据表')
    def matches(v):
        a=v.get('start',v.get('at',v.get('from',0)));b=v.get('end',v.get('to',a))
        return (a<end and (b>start or a>=start)) and (not contains or contains.lower() in json.dumps(v,ensure_ascii=False).lower())
    rows=[v for v in rows if matches(v)]
    return dict(id=key,mode=mode,section=section,total=len(rows),rows=rows[offset:offset+limit])
def track(key,mode,start,duration,box,name=''):
    from studio_track import trace,export_track
    d=job(key);check_mode(mode)
    with mutex(d):
        p,info=source(d)
        marks=[x['start'] for x in read(d/('timeline-'+mode+'.json'))['shots'][1:] if x['transition']['confidence']=='高']
        timestamps=read(d/('vision-'+mode+'.json'))['times']
        i=max(0,bisect_right(timestamps,start+.00001)-1)
        anchor=timestamps[i] if mode!='quick' and 0<=start<info['seconds'] else start
        result=trace(p,anchor,duration,box,marks)
        result['mode']=mode
        if name:result['name']=name[:22]
        proof=d/('proof-%.5f-%.5f.jpg'%(anchor,duration))
        if not proof.exists():
            try:write(proof,strip_from(p,info,anchor,6,max(.001,(result['rows'][-1]['at']-anchor)/5)),True)
            except (OSError,ValueError):pass
        exported=export_track(d,result)
        render(d,mode)
        return exported
def filmstrip(key,start,count=10,step=0.):
    from studio_vision import decode,jpeg,cv,np
    if not (0<=start<3600 and 1<=count<=24 and 0<=step<=30):raise ValueError('连续帧 1–24 张，步长 0–30 秒')
    d=job(key)
    with mutex(d):
        p,info=source(d)
        return strip_from(p,info,start,count,step)
def strip_from(p,info,start,count,step):
        from studio_vision import decode,jpeg,cv,np
        images=[]
        for t,bgr,wh in decode(p,start,step=step,edge=1080 if count==1 else 406):
            if count==1:return jpeg(bgr,94)
            tile=cv.copyMakeBorder(bgr,0,32,0,0,cv.BORDER_CONSTANT,value=(30,23,14))
            cv.putText(tile,f'{t:.4f} s',(7,len(tile)-9),cv.FONT_HERSHEY_SIMPLEX,.55,(185,225,118),1,cv.LINE_AA)
            images.append(tile)
            if len(images)>=count:break
        if not images:raise ValueError('没有画面，起点可能超出范围')
        cols=min(4 if info['height']>info['width'] else 3,len(images))
        images.extend([np.zeros_like(images[0])]*((-len(images))%cols))
        return jpeg(np.vstack([np.hstack(images[i:i+cols]) for i in range(0,len(images),cols)]),91)
