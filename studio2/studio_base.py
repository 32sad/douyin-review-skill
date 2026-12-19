"""Private data root. The legacy installation and its cache are read-only here."""
from pathlib import Path
import os, sys, re, json, time, hashlib, subprocess, shutil, uuid, importlib.util, math
APP=Path(__file__).resolve().parent
BASE=APP.parent
DATA=APP/'data'
JOBS=DATA/'jobs'
MODELS=APP/'models2'
PY=BASE/'.venv/Scripts/python.exe'
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[k]='1'
os.environ.setdefault('OPENCV_LOG_LEVEL','ERROR')
sys.path.insert(0,str(BASE))
from filelock import FileLock,Timeout
from analyze import read,probe,stamp,identify
import public_video
spec=importlib.util.spec_from_file_location('_studio_public',BASE/'public_video.py')
fetcher=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetcher)
fetcher.CACHE=JOBS
ID=r'(?:[0-9]{15,22}|local-[a-f0-9]{24})'
MODES=('quick','edit','motion','story')
def job(key):
    if not re.fullmatch(ID,key):raise ValueError('无效作品编号')
    d=JOBS/key
    if any(link(p) for p in [d,JOBS,DATA]):raise ValueError('缓存目录不能为链接')
    return d

def link(p):
    return p.is_symlink() or (p.exists() and bool(getattr(p.lstat(),'st_file_attributes',0)&1024))
def write(p,s,binary=False):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name('.'+p.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        if binary:tmp.write_bytes(s)
        else:tmp.write_text(s,encoding='utf8',newline='')
        for n in range(12):
            try:tmp.replace(p);break
            except PermissionError:
                if n==11:raise
                time.sleep(.08)
    finally:tmp.unlink(missing_ok=True)
def save(p,obj):
    write(p,json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':')))
def load(p,default=None):
    return read(p) if p.is_file() else default
def run(*args):
    p=subprocess.run([str(BASE/'bin/ffmpeg.exe'),'-v','error','-nostdin','-protocol_whitelist','file,pipe','-threads','2','-filter_threads','1',*map(str,args)],capture_output=True,timeout=1500,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode:raise RuntimeError(p.stderr.decode('utf8','replace')[-380:] or '视频读取失败')
    return p.stdout
def process_setup():
    import ctypes
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),0x4000)
    import cv2
    cv2.setNumThreads(1)
def model(name):
    import onnxruntime as ort
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=2
    opt.inter_op_num_threads=1
    opt.add_session_config_entry('session.intra_op.allow_spinning','0')
    return ort.InferenceSession(str(MODELS/(name+'.onnx')),opt,providers=['CPUExecutionProvider'])
def touch(d):
    (d/'used').touch()
def mutex(d):
    return FileLock(str(d/'busy.lock'),timeout=0)
def statkey(p):
    s=p.stat()
    return [s.st_size,s.st_mtime_ns]
def source(d,local=None):
    key=d.name
    if key.startswith('local-'):
        p=local or Path(read(d/'source.json')['source'])
        if not p.is_file():raise ValueError('本地文件已移动，请重新指定路径')
        if p.is_relative_to(DATA):raise ValueError('请传入缓存外的原始文件或使用任务 ID')
        if not local and identify(str(p))[0]!=key:raise ValueError('本地素材已改变，请按路径重新分析')
        kind='本地原片';title=p.name
    else:
        old=BASE/'cache'/key
        if (d/'video.mp4').is_file() and (d/'public.json').is_file():
            p=d/'video.mp4';kind='2.0 下载'
        elif (old/'video.mp4').is_file() and (old/'public.json').is_file() and not link(old) and not link(old/'video.mp4'):
            p=old/'video.mp4';kind='只读复用 1.0'
        else:
            p=fetcher.download(key);kind='2.0 下载'
            save(d/'owned.json',{'video.mp4':statkey(p)})
        meta=read(p.parent/'public.json')
        if str(meta['id'])!=key:raise ValueError('缓存作品 ID 不匹配')
        title=meta['title']
    info=probe(p)
    if not local and not key.startswith('local-') and meta['page_seconds']-info['seconds']>max(4,meta['page_seconds']*.02):
        raise ValueError('公开视频不完整')
    result=dict(**info,id=key,title=title,kind=kind,source=str(p),signature=statkey(p))
    prior=load(d/'source.json',{})
    if not key.startswith('local-'):
        if prior.get('sha256') and prior.get('signature')==result['signature']:result['sha256']=prior['sha256']
        else:
            with p.open('rb') as f:result['sha256']=hashlib.file_digest(f,'sha256').hexdigest()
            if prior.get('sha256') and prior['sha256']!=result['sha256']:
                raise ValueError('视频版本已改变，请按新文件路径另行分析，历史报告已保留')
    save(d/'source.json',result)
    touch(d)
    return p,result

def config():
    opts=load(DATA/'policy.json',dict(days=3,cap_gib=5,enabled=True))
    if not (isinstance(opts['enabled'],bool) and 1<=opts['days']<=3650 and .01<=opts['cap_gib']<=4096):raise ValueError('缓存设置无效')
    return opts
def configure(days,cap_gib,enabled):
    if not (1<=days<=3650 and .01<=cap_gib<=4096 and isinstance(enabled,bool)):raise ValueError('保留 1–3650 天，容量 0.01–4096 GiB')
    save(DATA/'policy.json',dict(days=days,cap_gib=cap_gib,enabled=enabled))
    return config()
def pin(key,keep):
    d=job(key)
    if not (d/'source.json').exists():raise ValueError('未分析该作品')
    with mutex(d):
        if keep:write(d/'keep','protected')
        else:(d/'keep').unlink(missing_ok=True)
        touch(d)
    return dict(id=key,pinned=keep,scope='仅保护本工具下载的媒体；本地和 1.0 文件始终不清理')
def clean(apply=False,exclude='',force=False):
    """Only v2-owned media with a matching creation record. No recursive deletion."""
    if any(link(p) for p in [DATA,JOBS]):raise ValueError('不可使用重定向的缓存')
    JOBS.mkdir(exist_ok=True,parents=True)
    with FileLock(str(DATA/'clean.lock'),timeout=3):
        opts=config();now=time.time();total=0;skipped=0;items=[];candidates=[]
        for d in JOBS.iterdir():
            if not re.fullmatch(ID,d.name) or link(d) or not d.is_dir():continue
            try:
                owned=load(d/'owned.json',{})
                if link(d/'owned.json'):continue
                for name in ('speech.wav','video.mp4'):
                    p=d/name
                    if not p.is_file() or link(p):continue
                    sig=statkey(p);total+=sig[0]
                    if (name=='video.mp4' and not d.name.isdigit()) or owned.get(name)!=sig:skipped+=1;continue
                    if (d/'keep').exists() or d.name==exclude:skipped+=1;continue
                    last=max(p.stat().st_mtime,(d/'used').stat().st_mtime if (d/'used').exists() else 0)
                    candidates.append((name!='speech.wav',last,p,sig))
            except (OSError,ValueError,TypeError,AttributeError):skipped+=1
        left=total
        for media,last,p,sig in sorted(candidates):
            reason='临时音轨' if not media else '手动清理' if force else '过期' if now-last>opts['days']*86400 else '容量' if left>opts['cap_gib']*2**30 else ''
            if not reason:continue
            d=p.parent
            try:
                with mutex(d):
                    if (d/'keep').exists() or link(d) or link(p) or not p.is_file() or statkey(p)!=sig or load(d/'owned.json',{}).get(p.name)!=sig or ((d/'used').exists() and (d/'used').stat().st_mtime>last):
                        skipped+=1;continue
                    if apply:p.unlink()
                    left-=sig[0]
                    items.append(dict(id=d.name,name=p.name,bytes=sig[0],reason=reason))
            except (OSError,Timeout,ValueError):skipped+=1
        result=dict(applied=apply,policy=opts,before=total,remaining=left,bytes=total-left,items=items,protected_or_busy=skipped,over_cap=left>opts['cap_gib']*2**30,scope='仅 2.0 自行下载的视频与临时音轨。报告、笔记、外部文件和旧缓存保留')
        if apply and items:
            with (DATA/'cleanup.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(dict(at=now,**result),ensure_ascii=False)+'\n')
        return result
def maintain(exclude=''):
    try:
        if config()['enabled']:return clean(True,exclude)
    except Exception as ex:
        return {'warning':str(ex)[:250]}
