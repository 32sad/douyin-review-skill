from studio_vision import *
from studio_geometry import find_panel
import csv,io
def parse_box(box):
    if isinstance(box,str):box=[float(q) for q in box.split(',')]
    if len(box)!=4 or not all(isinstance(q,(float,int)) and math.isfinite(q) and 0<=q<=1 for q in box):raise ValueError('区域为 0–1 的左、上、宽、高')
    x,y,w,h=box
    if min(w,h)<.012 or x+w>1.0001 or y+h>1.0001:raise ValueError('区域超界或太小')
    return box
def table(columns,rows):
    fp=io.StringIO();cw=csv.writer(fp)
    cw.writerow(columns)
    for row in rows:
        cw.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@','\t','\r')) else v for v in row])
    return '\ufeff'+fp.getvalue()
def fit_curve(rows):
    if len(rows)<4:return dict(label='样本不足')
    pts=np.array([[v['x'],v['y'],v['scale_pct']*2] for v in rows])
    axis=int(np.argmax(np.ptp(pts,axis=0)));a=pts[:,axis];span=np.ptp(a)
    desc=dict(axis=['水平','垂直','缩放'][axis],range=r(span/(2 if axis==2 else 1),2))
    if span<3.6 or (axis==2 and span<4):return dict(**desc,label='近静止')
    if abs(a[-1]-a[0])<span*.25:return dict(**desc,label='往返或振荡')
    y=(a-a[0])/(a[-1]-a[0]);t=np.array([v['at'] for v in rows]);t=(t-t[0])/max(.000001,t[-1]-t[0])
    shapes={'线性':t,'先慢后快':t*t,'先快后慢':1-(1-t)**2,'缓入缓出':t*t*(3-2*t)}
    names={k:r(np.sqrt(np.mean((v-y)**2))) for k,v in shapes.items()}
    winner=min(names,key=names.get)
    over=r(max(0,y.max()-1)*100,1)
    return dict(**desc,label='越过终点后回落' if over>=4 else winner if names[winner]<.14 else '复合变化',overshoot_pct=over,normalized_rmse=names[winner])
def trace(path,start,duration,box,stop=()):
    box=parse_box(box);x,y,w,h=box
    if not (0<=start<3600 and .05<=duration<=15):raise ValueError('时间段应为 0.05 到 15 秒')
    out=[];reason='区间结束';origin=None;prev=None;conf=[];step=0
    for t,bgr,wh in decode(path,start,start+duration,edge=1120):
        if len(out)>=1500:reason='达到 1500 帧';break
        img=cv.cvtColor(bgr,cv.COLOR_BGR2GRAY);H,W=img.shape
        if origin is None:
            origin=[(x+w/2)*W,(y+h/2)*H]
            cx,cy=origin;z=1.;rot=0;quality=1.
            rect=[round(x*W),round(y*H),min(W,round((x+w)*W)),min(H,round((y+h)*H))]
            a,b,c,e=rect
            if min(c-a,e-b)<8:raise ValueError('框选区域像素过少，请扩大范围')
            panel=find_panel(img,rect)
            if panel:
                initial=panel;rect=panel['rect'];a,b,c,e=rect
                cx,cy=panel['center'];origin=[cx,cy]
            patch=img[b:e,a:c].copy()
            patch_std=patch.std()
            if patch_std<3:raise ValueError('首帧区域缺少纹理，请框住可辨识图案或换起点')
            bg_x=bg_y=0.;bg_z=1.;bg_ok=True
            method='外框' if panel else '首帧'
        else:
            if any(prev_t<cut<=t for cut in stop):reason='碰到镜头边界';break
            if prev.shape!=img.shape:reason='尺寸变化';break
            a,b,c,e=rect
            tr=affine(prev,img,rect) if not panel else None
            mask=np.full_like(img,255);mask[b:e,a:c]=0
            global_tr=affine(prev,img,mask=mask)
            if global_tr and global_tr[1]>=.35:
                m=global_tr[0];p=m[:,:2]@np.array([origin[0]+bg_x,origin[1]+bg_y])+m[:,2]
                bg_x,bg_y=p[0]-origin[0],p[1]-origin[1];bg_z*=global_tr[3]
            elif cv.absdiff(img,prev)[mask>0].size>0 and cv.absdiff(img,prev)[mask>0].mean()<1.5:pass
            else:bg_ok=False
            if panel:
                found=find_panel(img,rect,panel)
                if not found:reason='外框被遮挡或离开画面';break
                cx,cy=found['center'];z=math.sqrt(found['area']/initial['area'])
                rot+=(found['angle']-panel['angle']+45)%90-45
                panel=found;quality=found['iou'];method='外框'
            elif tr and tr[1]>=.34 and .74<tr[3]<1.32:
                m,quality,_,scale,angle,pts=tr
                cx,cy=m[:,:2]@np.array([cx,cy])+m[:,2];rot+=angle;z*=scale
                method='光流'
                if abs(z-1)<.018 and abs(rot)<1.2:
                    left=max(0,round(cx-patch.shape[1]/2)-6);top=max(0,round(cy-patch.shape[0]/2)-6)
                    crop=img[top:top+patch.shape[0]+12,left:left+patch.shape[1]+12]
                    if np.all(np.array(crop.shape)>=patch.shape):
                        best=cv.minMaxLoc(cv.matchTemplate(crop,patch,cv.TM_CCOEFF_NORMED))
                        if best[1]>.94:
                            cx=left+best[3][0]+patch.shape[1]/2;cy=top+best[3][1]+patch.shape[0]/2
                            z=1.;rot=0.;method='光流校准'
            else:
                # Local template fallback for low-texture titles and icons.
                margin=max(32,int(max(H,W)*.12));left=max(0,a-margin);top=max(0,b-margin)
                area=img[top:e+margin,left:c+margin]
                best=(-1,None)
                for scale in (z,z*.95,z*1.05):
                    if not .2<=scale<=6:continue
                    tmp=cv.resize(patch,None,fx=scale,fy=scale)
                    if min(tmp.shape)<5 or np.any(np.array(tmp.shape)>area.shape):continue
                    v=cv.minMaxLoc(cv.matchTemplate(area,tmp,cv.TM_CCOEFF_NORMED))
                    if v[1]>best[0]:best=(v[1],(v[3][0]+left+tmp.shape[1]/2,v[3][1]+top+tmp.shape[0]/2,scale))
                if best[0]<.71:reason='目标丢失或变形';break
                quality=best[0];cx,cy,z=best[1];method='模板'
            if not (.1<z<8 and 0<cx<W and 0<cy<H):reason='离开画面或失跟';break
            rect=panel['rect'] if panel else [max(0,int(cx-w*W*z/2)),max(0,int(cy-h*H*z/2)),min(W,math.ceil(cx+w*W*z/2)),min(H,math.ceil(cy+h*H*z/2))]
        dx=(cx-origin[0])*wh[0]/W;dy=(cy-origin[1])*wh[1]/H
        out.append(dict(at=t,x=r(cx*wh[0]/W,2),y=r(cy*wh[1]/H,2),dx=r(dx,2),dy=r(dy,2),scale_pct=r(z*100,2),angle=r(rot,2),
            local_dx=r(dx-bg_x*wh[0]/W,2) if bg_ok else None,local_dy=r(dy-bg_y*wh[1]/H,2) if bg_ok else None,local_scale_pct=r(z/bg_z*100,2) if bg_ok else None,quality=r(quality,2),method=method))
        prev=img;prev_t=t
    if not out:raise ValueError('指定区间没有帧')
    return dict(start=start,duration=duration,box=box,wh=wh,curve=fit_curve(out),stop=reason,rows=out,anchor='卡片外框' if panel else '区域特征')
def export_track(d,obj):
    tag='track-'+hashlib.sha256(json.dumps([obj.get('mode'),obj['start'],obj['duration'],obj['box']]).encode()).hexdigest()[:12]
    prev=load(d/(tag+'.json'),{})
    if prev.get('name') and not obj.get('name'):obj['name']=prev['name']
    out=d/(tag+'.csv');rows=obj['rows']
    write(out,table(list(rows[0]),[list(v.values()) for v in rows]))
    data=[[v['at']-rows[0]['at'],v['dx'],v['dy'],v['scale_pct'],v['angle']] for v in rows]
    # A data-only Remotion utility. Preserve original PTS, no guessed composition rate.
    write(d/(tag+'.ts'),"""// Source pixels, origin at the first tracked frame. Set transformOrigin to the subject centre.
import {interpolate} from 'remotion';
const keys = """+json.dumps(data)+""";
export function trackedStyle(frame:number,fps:number) {
  const val=(i:number)=>keys.length===1?keys[0][i]:interpolate(frame/fps,keys.map(k=>k[0]),keys.map(k=>k[i]),{extrapolateLeft:'clamp',extrapolateRight:'clamp'});
  return {transform: 'translate('+val(1)+'px,'+val(2)+'px) rotate('+val(4)+'deg) scale('+val(3)/100+')'};
}
""")
    # AE imports only the numeric data onto a newly created helper null; never alter an existing layer.
    keys=[[round(v['at']-rows[0]['at'],6),v['x'],v['y'],v['scale_pct'],v['angle']] for v in rows]
    jsx="""(function () {
  var c = app.project.activeItem;
  if (!(c instanceof CompItem)) { alert("Select a composition."); return; }
  var pts = """+json.dumps(keys)+""";
  var w = """+str(int(obj['wh'][0]))+""", h = """+str(int(obj['wh'][1]))+""";
  var base = c.time;
  app.beginUndoGroup("Jingdu - new tracking null");
  try {
    var layer = c.layers.addNull(); layer.name="Jingdu Motion";
    var tr = layer.property("ADBE Transform Group");
    for (var i=0; i<pts.length; i++) {
      var p=pts[i], t=base+p[0];
      tr.property("ADBE Position").setValueAtTime(t,[p[1]*c.width/w,p[2]*c.height/h]);
      tr.property("ADBE Scale").setValueAtTime(t,[p[3],p[3]]);
      tr.property("ADBE Rotate Z").setValueAtTime(t,p[4]);
    }
  } finally { app.endUndoGroup(); }
})();
"""
    write(d/(tag+'.jsx'),jsx)
    obj.update(ae=str(d/(tag+'.jsx')),csv=str(out),remotion=str(d/(tag+'.ts')),file=tag+'.json')
    save(d/obj['file'],obj)
    return obj
