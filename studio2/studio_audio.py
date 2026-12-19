from studio_base import *
import numpy as np
from bisect import bisect_left
def transcribe(path,d,progress):
    from faster_whisper import WhisperModel
    from opencc import OpenCC
    simplify=OpenCC('t2s')
    engine=WhisperModel(str(BASE/'model'),device='cpu',compute_type='int8',cpu_threads=3,local_files_only=True)
    parts,info=engine.transcribe(str(path),word_timestamps=True,vad_filter=True,condition_on_previous_text=False,beam_size=3)
    seg=[];last=-1
    for p in parts:
        if int(p.end/10)!=last:
            progress('对白转写',min(1,p.end/max(1,info.duration)));last=int(p.end/10)
        def word(x):return simplify.convert(x) if info.language in ('zh','yue') else x
        words=[dict(text=word(w.word),start=round(w.start,3),end=round(w.end,3)) for w in p.words or []]
        if p.text.strip():
            seg.append(dict(start=round(p.start,3),end=round(p.end,3),text=word(p.text).strip(),words=words,uncertain=bool(p.avg_logprob<-1 or p.no_speech_prob>.55)))
    save(d/'dialogue.json',seg)
    write(d/'对白.srt','\ufeff'+''.join(f"{i}\n{stamp(x['start'],True)} --> {stamp(x['end'],True)}\n{x['text']}\n\n" for i,x in enumerate(seg,1)))
    return seg
def sound(x):
    # 20 ms Hann windows at a 10 ms hop; work in bounded blocks.
    n=320;hop=160
    if len(x)<n:x=np.pad(x,(0,n-len(x)))
    view=np.lib.stride_tricks.sliding_window_view(x,n)[::hop]
    flux=[];rms=[];last=np.zeros((1,n//2+1));w=np.hanning(n).astype('f')
    for i in range(0,len(view),2000):
        y=view[i:i+2000].astype('f')/32768
        rms.extend(np.sqrt(np.mean(y*y,axis=1)))
        spec=np.log1p(10*np.abs(np.fft.rfft(y*w)))
        flux.extend(np.maximum(0,np.diff(spec,axis=0,prepend=last)).mean(axis=1))
        last=spec[-1:]
    db=20*np.log10(np.maximum(rms,1e-5));f=np.asarray(flux)
    threshold=min(-36,max(-60,np.percentile(db,90)-26))
    indices=np.flatnonzero(np.diff(np.r_[0,(db<threshold).astype(int),0]))
    quiet=[[round(i*.01,2),round(j*.01,2)] for i,j in indices.reshape(-1,2).tolist() if j-i>=28]
    peaks=[];padded=np.pad(f,20)
    floor=max(.015,float(np.percentile(f,80))*.62)
    for i in np.flatnonzero((f>=floor)&(f>=np.roll(f,1))&(f>np.roll(f,-1))):
        if f[i]<1.45*np.median(padded[i:i+41])+floor*.35 or db[i]<threshold-3:continue
        if peaks and i-peaks[-1]<11:
            if f[i]>f[peaks[-1]]:peaks[-1]=int(i)
        else:peaks.append(int(i))
    bpm=None;beat=[];periodicity=0
    if len(f)>360 and len(peaks)>=6:
        y=np.maximum(0,f-np.median(f))
        size=1<<(2*len(y)-1).bit_length()
        ac=np.fft.irfft(abs(np.fft.rfft(y,size))**2,size)[:201];ac/=max(ac[0],1e-12)
        vals=[(ac[i]+.32*ac[2*i]-.025*abs(i-50)/50,i) for i in range(31,101)]
        _,lag=max(vals);periodicity=round(float(ac[lag]),3)
        if periodicity>=.12:
            bpm=round(6000/lag,1)
            phase=max(range(lag),key=lambda j:y[j::lag].sum())
            beat=[round((i+1)*.01,2) for i in range(phase,len(y),lag)]
    return dict(wave_db=[round(float(max(db[i:i+5])),1) for i in range(0,len(db),5)],wave_step=.05,
        quiet=quiet,quiet_db=round(float(threshold),1),onsets=[round((i+1)*.01,2) for i in peaks],
        bpm=bpm,periodicity=periodicity,beats=beat)
def voices(x,segments,progress):
    import kaldi_native_fbank as knf
    if not segments:return []
    cfg=knf.FbankOptions();cfg.frame_opts.dither=0.;cfg.frame_opts.samp_freq=16000;cfg.mel_opts.num_bins=80
    net=model('campplus');embeddings=[];turns=[]
    for i,s in enumerate(segments):
        if i%12==0:progress('说话声分组',i/len(segments))
        # A pause or a long sentence can contain more than one voice.
        parts=[];current=[]
        for word in s.get('words') or [s]:
            if current and (word['start']-current[-1]['end']>.38 or (word['end']-current[0]['start']>4.5 and s['end']-word['start']>1.05)):
                parts.append(current);current=[]
            current.append(word)
        if current:parts.append(current)
        for words in parts:
            a=words[0]['start'];b=words[-1]['end']
            turn=dict(start=a,end=b,text=''.join(w['text'] for w in words).strip(),voice='未分组',uncertain=s.get('uncertain',False))
            turns.append(turn)
            wave=x[max(0,int(16000*a)):int(16000*min(a+6,b))].astype('f')/32768
            if len(wave)<11200 or np.std(wave)<.002 or turn['uncertain']:continue
            fb=knf.OnlineFbank(cfg);fb.accept_waveform(16000,wave.tolist());fb.input_finished()
            feat=np.stack([fb.get_frame(j) for j in range(fb.num_frames_ready)])
            feat-=feat.mean(0)
            emb=net.run(None,{'x':feat[None].astype('f')})[0][0]
            emb=emb/max(1e-8,np.linalg.norm(emb))
            if np.isfinite(emb).all():embeddings.append((len(turns)-1,b-a,emb))
    # Seed on longer utterances, then compare short turns with all available references.
    prototypes=[];members=[];assigned={}
    for j,length,emb in sorted(embeddings,key=lambda x:-x[1]):
        if length<1.05:continue
        scores=[float(emb@(v/max(1e-8,np.linalg.norm(v)))) for v in prototypes]
        best=max(scores,default=-1)
        if best>=.58:
            idx=scores.index(best);prototypes[idx]+=emb;members[idx].append(j)
        elif best<.51 and len(prototypes)<24:
            idx=len(prototypes);prototypes.append(emb.copy());members.append([j])
        else:continue
        assigned[j]=idx
    labels={idx:'声组 %02d'%(rank+1) for rank,idx in enumerate(sorted(range(len(members)),key=lambda i:min(members[i])))}
    for j,length,emb in embeddings:
        votes=[]
        for idx,p in enumerate(prototypes):
            ref=p-emb if assigned.get(j)==idx else p
            votes.append((float(emb@(ref/max(1e-8,np.linalg.norm(ref)))),idx))
        votes.sort(reverse=True)
        if not votes:continue
        top,idx=votes[0]
        margin=top-(votes[1][0] if len(votes)>1 else 0)
        single=assigned.get(j)
        if single is not None and len(members[single])==1 and top<.55:
            turns[j].update(voice=labels[single],similarity=None,voice_uncertain=True)
        elif top>=.50 and margin>=.045:
            turns[j].update(voice=labels[idx],similarity=round(top,3),voice_uncertain=bool(length<1.05 or top<.58 or margin<.1))
        else:turns[j]['voice_uncertain']=True
    return turns
def audio(path,d,info,story,progress,refresh=False):
    if not info['audio']:return dict(wave_db=[],beats=[],quiet=[],onsets=[],bpm=None,turns=[])
    # Align with the container clock, including delayed audio tracks.
    wav=d/'speech.wav'
    if link(wav) or (wav.exists() and load(d/'owned.json',{}).get(wav.name)!=statkey(wav)):
        raise ValueError('临时音轨与未托管文件冲突')
    progress('声画对齐',0)
    try:
        run('-y','-copyts','-start_at_zero','-i',path,'-map','0:a:0','-vn','-af','aresample=16000:async=1:first_pts=0','-t',info['seconds'],'-ac',1,'-ar',16000,'-c:a','pcm_s16le',wav)
        save(d/'owned.json',{**load(d/'owned.json',{}),'speech.wav':statkey(wav)})
        import wave
        with wave.open(str(wav),'rb') as f:x=np.frombuffer(f.readframes(f.getnframes()),dtype='<i2')
        obj=None if refresh else load(d/'audio.json')
        if obj is None:
            obj=sound(x);save(d/'audio.json',obj)
        seg=None if refresh else load(d/'dialogue.json')
        if story and seg is None:
            progress('对白转写',0);seg=transcribe(wav,d,progress)
        turns=None if refresh else load(d/'turns.json')
        if seg is not None and turns is None:
            turns=voices(x,seg,progress);save(d/'turns.json',turns)
        return dict(**obj,turns=turns or [])
    finally:
        if wav.is_file() and not link(wav):wav.unlink(missing_ok=True)
def sync(shots,audio):
    def nearest(xs,t):
        i=bisect_left(xs,t)
        if xs:return round((min(xs[max(0,i-1):i+1],key=lambda v:abs(t-v))-t)*1000)
    for sh in shots:
        sh.update(onset_ms=nearest(audio['onsets'],sh['start']),beat_ms=nearest(audio['beats'],sh['start']))
