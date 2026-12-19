from studio_vision import *
from difflib import SequenceMatcher
def ocr_engine():
    from rapidocr_onnxruntime import RapidOCR
    return RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1,det_limit_side_len=960,det_limit_type='max',use_cls=False)
def textrows(engine,img):
    h,w=img.shape[:2];rows,_=engine(img);out=[]
    for pts,s,score in rows or []:
        s=s.strip()
        if score<.69 or not s or (len(s)==1 and score<.93):continue
        p=np.array(pts);x,y=p.min(axis=0);X,Y=p.max(axis=0)
        # Contrasting pixels in the OCR rectangle approximate the ink colour.
        block=img[max(0,int(y)):int(Y)+1,max(0,int(x)):int(X)+1].reshape(-1,3)
        if len(block)<2:continue
        bg=np.median(block,axis=0);dist=np.linalg.norm(block-bg,axis=1)
        ink=np.median(block[dist>=np.percentile(dist,87)],axis=0)
        out.append(dict(text=s[:350],score=r(score,2),box=[r(x/w),r(y/h),r((X-x)/w),r((Y-y)/h)],color='#%02x%02x%02x'%tuple(ink[::-1].astype(int))))
    return out
def choose(s):
    t=np.asarray(s['times']);a=np.asarray(s['change'])
    length=t[-1];targets={0,len(t)-1}
    # Wait for text to settle, retain short inserts and revisit static desktop scenes.
    interval=max(.85,length/460)
    if s['mode']=='motion':interval=max(.52,length/500)
    if s['mode']=='edit':interval=max(3.0,length/180)
    for shot in s['shots']:
        targets.add(min(len(t)-1,int(np.searchsorted(t,shot['sample']))))
    base=0;acc=0.;slots=[]
    for i,at in enumerate(t):
        acc+=min(.2,a[i,1])+min(.1,a[i,0]*.002)
        if at-t[base]<interval:continue
        if acc>.012 or at-t[base]>4.2:
            lo=max(0,int(np.searchsorted(t,at-min(interval*.55,.46))))
            pick=i-int(np.argmin(a[lo:i+1,0][::-1]))
            slots.append((acc,pick));acc=0.;base=i
    cap=650 if s['mode']=='story' else 450 if s['mode']=='motion' else 210
    if len(targets)>cap:
        targets=set(sorted(targets)[i] for i in np.linspace(0,len(targets)-1,cap).astype(int))
    occupied=set()
    def bucket(i):return int(t[i]/max(.22,interval*.32))
    for i in targets:occupied.add(bucket(i))
    for val,i in sorted(slots,reverse=True):
        if len(targets)>=cap:break
        if not any(b in occupied for b in [bucket(i)-1,bucket(i),bucket(i)+1]):
            targets.add(i);occupied.add(bucket(i))
    return sorted(float(t[i]) for i in targets)
def keytext(x):return re.sub(r'[\s\W_]+','',x.lower())
def track_text(samples,wh):
    tracks=[];active={};recent={};canonical={}
    for idx,frame in enumerate(samples):
        now=frame['at'];seen=set();fresh=[];lines=frame['lines']
        for row in lines:
            s=row['text'];k=keytext(s);x,y,w,h=row['box']
            if not k:continue
            choices=[]
            for n,last in active.items():
                if n in seen or idx-last>2:continue
                tr=tracks[n];old=keytext(tr['text']);xx,yy,ww,hh=tr['points'][-1][1:]
                delta=abs(y-yy)+abs(x-xx)
                if k==old and delta<.68:
                    # Do not turn a lower-third caption into a center title of the same wording.
                    if min(y,yy)<.63 and max(y,yy)>.77 and abs(y-yy)>.27:continue
                    if now-tr['points'][-1][0]>4.8:continue
                    choices.append((delta,n))
                elif delta<.09 and min(len(k),len(old))>=3 and (k.startswith(old) or old.startswith(k) or SequenceMatcher(None,k,old).ratio()>.85):choices.append((.12+delta,n))
            if choices:
                n=min(choices)[1];tr=tracks[n]
                if len(k)>len(keytext(tr['text'])):tr['text']=s;tr['typed']=True
            else:
                n=len(tracks);tr=dict(id=n+1,text=s,start=now,color=row['color'],points=[],typed=False);tracks.append(tr)
            if len(k)>1 and now-recent.get(k,-100)>12 and not re.search(r'抖音|^dream[pb]ig|^InternetExplorer|^回收站$|^网上邻居$|^我的电脑$',s,re.I):
                fresh.append(s)
            recent[k]=now
            tr['end']=now;tr['points'].append([now,x,y,w,h]);active[n]=idx;seen.add(n)
            row['track']=n+1
        active={i:v for i,v in active.items() if v>=idx-1}
        frame['new']=fresh
    for tr in tracks:
        pts=tr['points'];a,b=pts[0],pts[-1];dx=r((b[1]-a[1])*wh[0],1);dy=r((b[2]-a[2])*wh[1],1)
        labels=[]
        if tr['typed']:labels.append('逐字变化候选')
        if len(pts)>1 and abs(dy)>wh[1]*.04:labels.append('下移' if dy>0 else '上移')
        if len(pts)>1 and abs(dx)>wh[0]*.04:labels.append('右移' if dx>0 else '左移')
        if abs(b[4]-a[4])>max(.012,a[4]*.22):labels.append('字号变化候选')
        tr.update(samples=len(pts),dx=dx,dy=dy,kind=' · '.join(labels) or ('单次采到' if len(pts)==1 else '位置稳定'),subtitle=bool(a[2]>.64 and abs(a[1]+a[3]*.5-.5)<.17))
    return tracks
def faces(net,img):
    h,w=img.shape[:2];ratio=480/max(h,w)
    small=cv.resize(img,(round(w*ratio),round(h*ratio)))
    H,W=small.shape[:2];net.setInputSize((W,H))
    _,arr=net.detect(small)
    return [] if arr is None else [dict(box=[r(x/W),r(y/H),r(u/W),r(v/H)],score=r(line[-1],2)) for line in arr for x,y,u,v in [line[:4]] if v/H>.055]
def read_screen(path,s,d,progress):
    targets=choose(s);engine=ocr_engine()
    # Load bytes so OpenCV does not have to decode a non-ASCII Windows home path.
    detector=cv.FaceDetectorYN.create('onnx',np.frombuffer((MODELS/'yunet.onnx').read_bytes(),dtype=np.uint8),np.empty(0,dtype=np.uint8),(480,270),.78,.3,40)
    samples=[];begins=[v['start'] for v in s['shots']];count=0;prev=[]
    folder=d/('evidence-'+s['mode']);folder.mkdir(exist_ok=True)
    memo=folder/'samples.jsonl';done={}
    if memo.exists():
        for row in memo.read_text(encoding='utf8').splitlines():
            try:
                a=json.loads(row);done[a['at']]=a
            except ValueError:pass
    with memo.open('a',encoding='utf8') as stream:
        for i,(target,t,img) in enumerate(sampled(path,targets,1280)):
            if i%6==0:progress('全屏识字和人物定位',i/len(targets))
            shot=bisect_right(begins,t)
            if t in done:frame=done[t]
            else:
                found=faces(detector,img)
                frame=dict(at=t,shot=shot,faces=found,lines=textrows(engine,img))
                stream.write(json.dumps(frame,ensure_ascii=False)+'\n');stream.flush()
            cur=frame['faces'];used=set()
            for f in cur:
                x,y,w,h=f['box']
                opts=[(abs(x-X)+abs(y-Y)+abs(w-U)+abs(h-V),g['track']) for g in prev for X,Y,U,V in [g['box']] if g['track'] not in used]
                if opts and min(opts)[0]<.30 and samples[-1]['shot']==shot and t-samples[-1]['at']<3:
                    f['track']=min(opts)[1]
                else:count+=1;f['track']=count
                used.add(f['track'])
            prev=cur
            samples.append(frame)
    tracks=track_text(samples,s['wh'])
    return dict(samples=samples,tracks=tracks,face_tracks=count)
