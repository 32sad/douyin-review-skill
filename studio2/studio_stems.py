"""Optional local music/voice analysis. Bounded, no permanent stem audio."""
from studio_base import *
from studio_audio import sound
import numpy as np
SR=44100
N=6144;HOP=1024;STEP=HOP*255
def infer(net,pcm):
    assert pcm.shape==(2,STEP)
    # Hann STFT, complex channels Lr Li Rr Ri. Reconstruct by normalized overlap-add.
    pad=np.pad(pcm,((0,0),(N//2,N//2)),mode='reflect')
    frames=np.lib.stride_tricks.sliding_window_view(pad,N,axis=-1)[:,::HOP]
    win=np.hanning(N+1)[:-1].astype('f')
    z=np.fft.rfft(frames*win,axis=-1)[:,:,:-1].transpose(0,2,1)
    inp=np.stack([z.real,z.imag],axis=1).reshape(1,4,N//2,256).astype('f')
    inp[:,:,:3]=0
    out=net.run(None,{'input':inp})[0][0]
    cmplx=out[::2]+1j*out[1::2]
    chunks=np.fft.irfft(cmplx.transpose(0,2,1),n=N,axis=-1)*win
    signal=np.zeros_like(pad);weight=np.zeros(signal.shape[1],dtype='f')
    for i in range(256):
        s=i*HOP
        signal[:,s:s+N]+=chunks[:,i]
        weight[s:s+N]+=win**2
    return 1.022*signal[:,N//2:-N//2]/np.maximum(1e-5,weight[N//2:-N//2])
def split(path,start,duration,onprogress=lambda x:None):
    if not (0<=start<3600 and .3<=duration<=120):raise ValueError('选取 0.3–120 秒分析')
    raw=run('-ss',start,'-i',path,'-map','0:a:0','-vn','-t',duration,'-ar',SR,'-ac',2,'-f','f32le','pipe:1')
    x=np.frombuffer(raw,dtype='<f4').reshape(-1,2).T.copy()
    if x.shape[1]<2000:raise ValueError('该时段没有足够音频')
    net=model('bed');y=np.empty_like(x)
    margin=HOP*16;stride=STEP-2*margin
    padded=np.pad(x,((0,0),(margin,STEP)),mode='constant')
    for i in range(0,x.shape[1],stride):
        count=min(stride,x.shape[1]-i)
        try:bed=infer(net,padded[:,i:i+STEP])
        except Exception as e:raise ValueError('本地分离失败 '+str(e)[:180]) from e
        y[:,i:i+count]=bed[:,margin:margin+count]
        onprogress((i+count)/x.shape[1])
    voice=x-y
    def measures(z):
        import av
        frame=av.AudioFrame.from_ndarray(np.ascontiguousarray(z,dtype='float32'),format='fltp',layout='stereo')
        frame.sample_rate=SR
        resampler=av.AudioResampler(format='s16',layout='mono',rate=16000)
        pcm=np.concatenate([f.to_ndarray().ravel() for f in resampler.resample(frame)+resampler.resample(None)])
        obj=sound(pcm)
        for k in ('onsets','beats'):obj[k]=[round(v+start,4) for v in obj[k]]
        obj['quiet']=[[round(v+start,4) for v in q] for q in obj['quiet']]
        obj['rms_db']=round(20*math.log10(max(1e-5,float(np.sqrt(np.mean(z*z))))),2)
        return obj
    return dict(start=start,end=round(start+x.shape[1]/SR,4),bed=measures(y),voice=measures(voice),mix=measures(x))
def analyze_stems(key,mode,start,duration):
    if not (MODELS/'bed.onnx').is_file():raise ValueError('分离声轨需要完整安装，请重跑 install.cmd 选 Y。')
    from studio_engine import check_mode
    d=job(key);check_mode(mode)
    with mutex(d):
        path,info=source(d)
        if not info['audio']:raise ValueError('无音轨')
        if start>=info['seconds']:raise ValueError('超出视频范围')
        duration=min(duration,info['seconds']-start)
        f=d/f'stems-{start:.4f}-{duration:.4f}.json'
        if f.is_file():return read(f)
        obj=split(path,start,duration)
        marks=read(d/('timeline-'+mode+'.json'))['shots'][1:]
        hits=[q['start'] for q in marks if start<=q['start']<obj['end']]
        obj['cuts']=hits
        for k in ('voice','bed','mix'):
            m=obj[k]
            m['cut_onsets']=[t for t in hits if any(abs(v-t)<.08 for v in m['onsets'])]
        obj['file']=str(f)
        save(f,obj);return obj
