from studio_base import *
import numpy as np, cv2 as cv, av
from collections import Counter,deque
from bisect import bisect_right

def decode(path,start=0,end=None,step=0,edge=384,accept=None):
    with av.open(str(path),options={'protocol_whitelist':'file,pipe'}) as c:
        v=c.streams.video[0];v.thread_count=2
        offset=float((c.start_time or 0)/av.time_base)
        if start>0:
            try:c.seek(int(max(0,start+offset-.2)/float(v.time_base)),stream=v,backward=True)
            except Exception:pass
        nxt=start
        for pic in c.decode(v):
            if pic.time is None:continue
            t=round(pic.time-offset,6)
            if end is not None and t>=end:break
            if t+1.e-5<nxt or (accept is not None and not accept(t)):continue
            ratio=min(1,edge/max(pic.width,pic.height)) if edge else 1
            bgr=pic.reformat(width=max(2,round(pic.width*ratio)),height=max(2,round(pic.height*ratio)),format='bgr24').to_ndarray()
            if pic.rotation:bgr=np.ascontiguousarray(np.rot90(bgr,round(pic.rotation/90)))
            yield t,bgr,(pic.width,pic.height) if abs(pic.rotation)!=90 else (pic.height,pic.width)
            if step:nxt+=max(1,math.floor((t-nxt)/step)+1)*step
def sampled(path,times,edge=1080):
    it=iter(sorted(set(times)));target=next(it,None)
    if target is None:return
    for t,bgr,wh in decode(path,max(0,target-.05),edge=edge,accept=lambda q:q+1e-5>=target):
        if t+1e-5<target:continue
        yield target,t,bgr
        while target is not None and t+1e-5>=target:target=next(it,None)
        if target is None:break
def jpeg(bgr,quality=84):
    return cv.imencode('.jpg',bgr,[cv.IMWRITE_JPEG_QUALITY,quality])[1].tobytes()
def r(x,n=3):return round(float(x),n)
def affine(a,b,box=None,mask=None,pts=None):
    h,w=a.shape
    if box is not None:
        x,y,X,Y=box
        mask=np.zeros_like(a);mask[y:Y,x:X]=255
    if pts is None:pts=cv.goodFeaturesToTrack(a,140,.009,5,mask=mask,blockSize=5)
    if pts is None or len(pts)<4:return None
    q,ok,err=cv.calcOpticalFlowPyrLK(a,b,pts,None,winSize=(19,19),maxLevel=3)
    valid=(ok.ravel()>0)&(err.ravel()<25)
    if valid.sum()<4:return None
    p0=pts[valid].reshape(-1,2);p1=q[valid].reshape(-1,2)
    m,ins=cv.estimateAffinePartial2D(p0,p1,method=cv.RANSAC,ransacReprojThreshold=1.8,maxIters=300)
    if m is None:return None
    rat=int(ins.sum())/len(pts)
    if rat<.17:return None
    z=math.hypot(m[0,0],m[1,0])
    if not .55<z<1.8:return None
    center=np.array([w/2,h/2] if box is None else [(x+X)/2,(y+Y)/2])
    delta=m[:,:2]@center+m[:,2]-center
    return m,rat,delta,z,math.degrees(math.atan2(m[1,0],m[0,0])),p1[ins.ravel()>0]
def movement(old,now,wh):
    h,w=old.shape
    trans=affine(old,now)
    if trans:
        m,conf,(x,y),z,rot,pts=trans
        aligned=cv.warpAffine(old,m,(w,h),borderMode=cv.BORDER_REPLICATE)
        diff=cv.absdiff(now,aligned)
        valid=cv.warpAffine(np.full_like(old,255),m,(w,h))
        diff[valid<252]=0
        span=np.ptp(pts,axis=0)/[w,h]
        conf*=min(1,np.prod(span)/.20)
    else:
        x=y=rot=conf=0.;z=1.;diff=cv.absdiff(now,old)
    hot=(diff>32).astype(np.uint8)
    amount=float(hot.mean())
    rect=None
    if .0008<amount<.36:
        contours=cv.findContours(cv.dilate(hot,np.ones((7,7),np.uint8)),cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]
        if contours:
            i,j,u,v=cv.boundingRect(max(contours,key=cv.contourArea))
            rect=[r(i/w),r(j/h),r(u/w),r(v/h)]
    return [r(x*wh[0]/w,2),r(y*wh[1]/h,2),r(z,5),r(rot,3),r(conf),r(amount,4),rect]
def label_motion(rows,wh):
    good=[v for v in rows if v[6]>=.36]
    label='纹理不足或变化复杂'
    if good:
        dx,dy,zoom,rot=np.array([[v[2],v[3],math.log(v[4]),v[5]] for v in good]).sum(axis=0)
        l=[]
        if abs(zoom)>.035:l.append('画面放大' if zoom>0 else '画面缩小')
        if abs(dx)>.04*wh[0]:l.append('景物右移' if dx>0 else '景物左移')
        if abs(dy)>.04*wh[1]:l.append('景物下移' if dy>0 else '景物上移')
        if abs(rot)>2.8:l.append('顺时针' if rot>0 else '逆时针')
        label=' · '.join(l) or ('局部变化' if max(v[7] for v in good)>.012 else '近静止')
    return label,r(len(good)/max(1,len(rows)),2)

def scan(path,info,mode,progress):
    step=.166666 if mode=='quick' else 0
    net=None if step else model('cuts')
    times=[];scores=[];many=[];colors=Counter();motion=[];pixels=[];tiny=[];start=0
    last=None;flowold=None;ft=0;last_report=-1;interval={'quick':.33,'edit':.1,'motion':0,'story':.125}[mode]
    def predict():
        batch=np.asarray(tiny[:100],np.float32)[None]
        a,b=net.run(None,{'input':batch})
        scores.extend(a.reshape(-1)[25:75].tolist());many.extend(b.reshape(-1)[25:75].tolist())
        del tiny[:50]
    for n,(t,bgr,wh) in enumerate(decode(path,step=step,edge=320 if mode!='motion' else 448)):
        if int(t/12)!=last_report:
            last_report=int(t/12);progress('镜头与光流',t/info['seconds'])
        times.append(t)
        if n>540000:raise ValueError('超过 54 万帧，建议分段分析')
        rgb=cv.resize(bgr,(48,27),interpolation=cv.INTER_AREA)[:,:,::-1].copy()
        if net:
            if n==0:tiny.extend([rgb]*25)
            tiny.append(rgb)
            if len(tiny)>=100:predict()
        if n%max(1,round((1 if step else 5)))==0:
            a=rgb[::3,::3].reshape(-1,3).astype(np.int32)//32
            colors.update((a@[64,8,1]).tolist())
        gray=cv.cvtColor(bgr,cv.COLOR_BGR2GRAY)
        small=cv.resize(bgr,(128,72),interpolation=cv.INTER_AREA)
        diff=cv.absdiff(small,last if last is not None else small)
        pixels.append([r(diff.mean(),2),r((diff.max(axis=2)>30).mean(),4),r(gray.mean(),1),r(gray.std(),1)])
        last=small
        if flowold is None or flowold.shape!=gray.shape:flowold=gray;ft=t
        elif t-ft>=interval-.0001:
            motion.append([ft,t,*movement(flowold,gray,wh)]);ft=t;flowold=gray
    if not times:raise ValueError('没有读到带时间戳的视频画面')
    if net:
        while len(scores)<len(times):
            tiny.extend([tiny[-1]]*(100-len(tiny)));predict()
    else:scores=[0]*len(times);many=scores[:]
    k=len(times)
    dt=float(np.median(np.diff(times))) if k>1 else info['seconds']
    if not step and times[-1]+max(.65,dt*3)<info['seconds']:
        progress('检测到尾段无画面',1)
    events,marks=boundaries(times,pixels,scores[:k],many[:k],step)
    shots=[];begins=[0]+sorted(marks);mi=0
    for j,i in enumerate(begins):
        a=times[i] if i else 0.;end=begins[j+1] if j+1<len(begins) else k
        b=times[end] if end<k else max(times[-1]+.00001,info['seconds'])
        rows=[]
        while mi<len(motion) and motion[mi][1]<b:
            if motion[mi][0]>=a:rows.append(motion[mi])
            mi+=1
        label,quality=label_motion(rows,wh)
        top=max((v for v in rows if v[8]),key=lambda v:v[7],default=None)
        peak=None if top is None else dict(at=top[1],box=top[8],ratio=top[7])
        shots.append(dict(n=j+1,start=a,end=b,duration=r(b-a,5),frame=i,transition=marks.get(i,{'type':'开场'}),move=label,coverage=quality,peak=peak,sample=times[(i+end-1)//2]))
    pal=[dict(hex='#%02x%02x%02x'%tuple(16+32*z for z in (c//64,(c//8)%8,c%8)),pct=r(100*num/colors.total(),1)) for c,num in colors.most_common(6)]
    return dict(wh=wh,frames=k,median_fps=r(1/max(dt,.00001)),last_frame=times[-1],mode=mode,shots=shots,events=events,palette=pal,
        motion=motion,motion_columns='from,to,dx_px,dy_px,scale,clockwise_deg,inlier,local_ratio,box_xywh_norm',times=times,
        change=pixels,change_columns='mean_absolute_rgb,area,gray_mean,gray_std',net=[r(v) for v in scores[:k]],gradual=[r(v) for v in many[:k]])
def boundaries(times,pixels,scores,many,step):
    a=np.array(pixels);d,area,light,spread=a.T
    k=len(times);marks={};events=[];blocked=set()
    # A brief full-screen exposure is one event, not two edits.
    i=0
    while i<k:
        if (light[i]>236 or light[i]<17) and spread[i]<12:
            j=i+1
            while j<k and abs(light[j]-light[i])<20 and spread[j]<15:j+=1
            bright=light[i]>200
            if i and j<k and times[j]-times[i]<=.28 and min(d[i],d[j])>35:
                events.append(dict(type='闪白' if bright else '闪黑',at=times[i],end=times[j],frame=i))
                blocked.update(range(i,j+1))
                if abs(light[i-1]-light[j])>40 or abs(spread[i-1]-spread[j])>23:
                    marks[j]=dict(type='闪白后变化' if bright else '闪黑后变化',confidence='待核')
            elif times[j-1]-times[i]>.16:
                events.append(dict(type='白场' if bright else '黑场',at=times[i],end=times[min(k-1,j)],frame=i))
            i=j
        else:i+=1
    candidates=[]
    for i in range(1,k):
        if i in blocked:continue
        score=scores[i-1]
        salient=d[i]>=max(16,2.6*max(d[i-1],d[i+1] if i+1<k else 0)) and area[i]>.29
        if (score>=.48 and score>=max(scores[max(0,i-2):min(k,i+1)])) or (salient and (step or d[i]>33 or score>.16)):
            lo=hi=i-1
            while lo and many[lo-1]>.44 and times[i]-times[lo]<1.8:lo-=1
            while hi<k-1 and many[hi+1]>.44 and times[hi]-times[i]<1.8:hi+=1
            gradual=hi-lo>=3 and many[i-1]>.44 and not salient
            if score<.48 and not step and not (d[i]>38 and area[i]>.49):continue
            mark=dict(type='渐变候选' if gradual else '硬切候选',score=r(score) if not step else None,confidence='高' if score>.79 and (salient or gradual) else '待核')
            if gradual:
                mark.update(begin=times[lo],finish=times[min(k-1,hi+1)])
                if min(light[lo:hi+1])<22 and min(spread[lo:hi+1])<13:mark['type']='淡黑候选'
                elif max(light[lo:hi+1])>235 and min(spread[lo:hi+1])<13:mark['type']='淡白候选'
            candidates.append((score+d[i]/320,i,mark))
    occupied=set()
    for _,i,m in sorted(candidates,reverse=True):
        if i in occupied or i in marks:continue
        marks[i]=m
        if 'begin' in m:occupied.update(range(bisect_right(times,m['begin'])-1,bisect_right(times,m['finish'])+1))
        else:occupied.update([i-1,i,i+1])
    return events,marks
