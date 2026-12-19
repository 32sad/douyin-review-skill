"""In-shot motion events. Do not count local animation as another cut."""
from bisect import bisect_right,bisect_left
import math
def accents(s,text,audio):
    shots=s['shots'];cuts=[q['start'] for q in shots];times=s['times']
    events=[];ons=audio.get('onsets',[])
    def add(a,b,t,kind,body,**kw):
        j=bisect_left(ons,t)
        peak=min(ons[max(0,j-1):j+1],key=lambda v:abs(v-t),default=None)
        events.append(dict(start=a,end=b,at=t,kind=kind,text=body,shot=bisect_right(cuts,t),onset_ms=round((peak-t)*1000) if peak!=None else None,**kw))
    # Use moving energy, require multiple changed frames, permit one-frame holes.
    groups=[]
    for i,p in enumerate(s['change']):
        if not i:continue
        t=times[i]
        if p[1]<.027 or p[0]<2.4:continue
        k=bisect_right(cuts,t)
        if k>1 and abs(t-cuts[k-1])<.015:continue
        if not groups or t-times[groups[-1][-1]]>.10 or bisect_right(cuts,times[groups[-1][-1]])!=k:groups.append([])
        groups[-1].append(i)
    for g in groups:
        if len(g)<2 or len(g)>1 and times[g[-1]]-times[g[0]]>6:continue
        i=max(g,key=lambda i:s['change'][i][0]);ratio=s['change'][i][1]
        if ratio<.055:continue
        a=times[g[0]-1];b=times[g[-1]]
        kind='大范围运动' if ratio>=.23 else '局部运动'
        add(a,b,times[i],kind,'峰值变化面积约 {:.1f}% · {:.2f} 秒'.format(ratio*100,b-a),area=ratio)
    # Compare same OCR text, same shot, neighbouring detections. Ignore tiny watermarks.
    for tr in text['tracks']:
        pts=tr['points']
        if len(pts)<2 or len(tr['text'])<2 or tr.get('typed'):continue
        for p,q in zip(pts,pts[1:]):
            if not (0<q[0]-p[0]<1.35 and bisect_right(cuts,p[0])==bisect_right(cuts,q[0])):continue
            if min(p[3],q[3])<.045 or min(p[4],q[4])<.035:continue
            sx=q[3]/p[3];sy=q[4]/p[4]
            dx=q[1]+.5*q[3]-p[1]-.5*p[3];dy=q[2]+.5*q[4]-p[2]-.5*p[4]
            if abs(math.log(sx/sy))<.20 and abs(math.log(sx))>.16:
                add(p[0],q[0],q[0],'文字缩放候选','「'+tr['text']+'」文字框宽度约变为原来的 {:.0f}%'.format(sx*100),track=tr['id'],box=p[1:],to_box=q[1:])
            elif .08<math.hypot(dx,dy)<.6 and abs(math.log(sx))<.13:
                add(p[0],q[0],q[0],'文字位移候选','「'+tr['text']+'」文字框中心变化约 {:.0f} × {:.0f} px'.format(dx*s['wh'][0],dy*s['wh'][1]),track=tr['id'],box=p[1:],to_box=q[1:])
    return sorted(events,key=lambda v:v['start'])
