from studio_base import *
from collections import Counter,defaultdict
from difflib import SequenceMatcher
import sqlite3,contextlib
NOISE=re.compile(r'抖音|[音号]：.{1,10}\d{2,}|[a-zA-Z]{4,}\d{3,}|腾讯QQ|群/校|最近联系人|消息模式|最后登录|我的好|我的群|聊天记录|陌生人|[回复]Claude|Claude可能会|正在使用工具|已思考|^(开启|发送|关闭|文件|帮助|窗口|正在输入|菜单|重试|传文件|联系人|Microsoft|Office|Internet|Media\s*Player|fficeWord|手机好友|Windows|Explorer|StartSmart|Nero)',re.I)
def keytext(s):return re.sub(r'[\s\W_]+','',s.lower())
def cue(s):
    if re.search(r'是不是|能不能|有没有|会不会|可不可以',s):return '疑问'
    if re.search(r'原来|居然|竟然|没想到|反而|真相|其实|明明|不是.{1,20}是|根本|不对劲|不可能',s):return '反差'
    if re.search(r'之前|必须|不然|否则|危险|不要|只能|明天|超时|换锁|消失|别动|倒计时|来不及',s):return '压力'
    if re.search(r'[?？]|谁|为什么|怎么|在哪|哪[个里年]|难道|到底|是否|[吗呢]$',s):return '疑问'
    if re.search(r'\d{3,}|密码|线索|协议|地址|文件|名单|空白|证据|日期|号码|时间|名字',s):return '细节'
    return '内容'
def compose(screen,audio,shots,seconds):
    events=[];names=Counter();last={};matches=set();all_rows=screen['samples']
    for turn in audio['turns']:
        if turn['end']-turn['start']<.8 and len(keytext(turn['text']))<=3 and len(audio['turns'])<3:
            turn['uncertain']=True
        events.append(dict(at=turn['start'],end=turn['end'],kind='对白',label=cue(turn['text']),text=turn['text'],who=turn['voice'],uncertain=turn['uncertain'] or turn.get('voice_uncertain',False)))
    # A name and an HH:MM:SS header must sit above the matching chat line.
    chat=defaultdict(list)
    for f in all_rows:
        rows=f['lines'];at=f['at']
        for head in rows:
            m=re.fullmatch(r'\s*([\u4e00-\u9fffA-Za-z0-9_]{1,12}?)\s*(\d{1,2}[:：]\d{2}[:：]\d{2})',head['text'])
            if not m:continue
            x,y,w,h=head['box']
            msg=sorted([q for q in rows if y+.45*h<q['box'][1]<y+2.15*h and -.015<q['box'][0]-x<.075],key=lambda q:q['box'][1])
            if not msg:continue
            body=msg[0];s=body['text']
            if (len(s)==1 and s.isascii()) or NOISE.search(s) or re.search(r'\d+[:：]\d{2}[:：]\d{2}',s):continue
            who,clock=m.groups()
            if who.isdigit() or x>.80 or len(who)<2 and head['score']<.95:continue
            clock=clock.replace('：',':')
            chat[clock].append((at,who,s,f['shot'],head['score']+body['score'],x))
    for clock,entries in chat.items():
        # A cropped window can show the same timestamp with a truncated nickname.
        groups=[]
        for record in entries:
            t,who,s,sh,confidence,x=record
            for group in groups:
                a,n,b,*_=group[0]
                if abs(t-a)<180 and ((n==who and abs(t-a)<7) or keytext(s)==keytext(b) or (min(len(s),len(b))>=4 and (s.startswith(b) or b.startswith(s) or SequenceMatcher(None,s,b).ratio()>.72))):
                    group.append(record);break
            else:groups.append([record])
        for group in groups:
            votes=Counter((n,s) for _,n,s,*_ in group)
            t,n,s,sh,conf,x=max(group,key=lambda q:(min(5,votes[q[1],q[2]])+q[4]+min(4,len(q[1]))*.7+min(30,len(q[2]))*.08,-q[0]))
            t,_,_,sh,_,_=next((item for item in group if keytext(item[2])==keytext(s)),group[0])
            declared={item[1] for item in group}
            variants=[item for item in declared if item.endswith(n) and len(item)>len(n)]
            if len(variants)==1:n=variants[0]
            names[n]+=1
            events.append(dict(at=t,kind='聊天',label=cue(s),who=n,text=s,clock=clock,shot=sh,uncertain=True,support=len(group)))
            last[keytext(s)]=t
    candidates=[n for n in names if len(n)>=3 and names[n]>=2]
    for e in events:
        if e['kind']=='聊天':
            n=e['who'];aliases=[k for k in candidates if n!=k and k.endswith(n)]
            if len(aliases)==1:
                e['possible_alias']=aliases[0]
    plain=[]
    for f in all_rows:
        t=f['at']
        for s in f['new']:
            clean=s.replace(' ','')
            k=keytext(clean)
            if len(k)<4 or NOISE.search(clean) or re.search(r'^(回复?Clau|使用了\d个工具|.{0,2}群[（(]\d|.{0,3}人[（(]\d|[Q@].{2,6}$)|^(标准|工具栏|网络邻居|有人上线|刷新列表|发送文件)',clean,re.I) or re.search(r'\d+[:：]\d{2}[:：]\d{2}',clean):continue
            if not re.search(r'[\u4e00-\u9fff]{2,}|[a-zA-Z]{3,}.*\s|\d{4}',s):continue
            if k in last and (t-last[k]<70 or last[k]<0):continue
            if any(keytext(v['text'])==k for v in audio['turns'] if abs(v['start']-t)<5):continue
            q=next((q for q in f['lines'] if q['text']==s),None)
            if q and q['score']<.78:continue
            event=dict(at=t,kind='屏幕',label=cue(s),text=s,who='',shot=f['shot'],uncertain=True)
            # Coalesce progressive typing. The timestamp always refers to the actually shown line.
            for old in reversed(plain[-18:]):
                if t-old['at']>4.5:continue
                ok=keytext(old['text'])
                if len(ok)>3 and (k.startswith(ok) or (k[:4]==ok[:4] and SequenceMatcher(None,k,ok).ratio()>.75)):
                    if len(k)>=len(ok) or k.startswith(ok[:4]) and q and q['score']>=.99:old.update(event)
                    break
            else:plain.append(event)
            last[k]=t
    accepted=[]
    for v in plain:
        k=keytext(v['text'])
        if any(k in keytext(q['text']) and 0<=v['at']-q['at']<36 for q in accepted[-32:]):continue
        accepted.append(v)
    events.extend(accepted)
    for a,b in audio['quiet']:
        if b-a>=.7:events.append(dict(at=a,end=b,kind='听感',who='',text=f'低音量持续 {b-a:.2f} 秒',label='停顿'))
    for sh in shots:
        if sh['duration']<.8:
            events.append(dict(at=sh['start'],end=sh['end'],kind='镜头',who='',text=f"短镜头 {sh['duration']:.2f} 秒，检查是否有插入线索",label='插入',shot=sh['n']))
    events.sort(key=lambda v:v['at'])
    chapters=[];limit=max(12,min(45,seconds/10));current=[]
    for sh in shots:
        if current and (sh['end']-current[0]['start']>limit*1.2 or (sh['start']-current[0]['start']>=limit*.55 and '淡' in sh['transition']['type'])):
            chapters.append([current[0]['start'],current[-1]['end']]);current=[]
        current.append(sh)
    if current:chapters.append([current[0]['start'],current[-1]['end']])
    blocks=[]
    for a,b in chapters:
        n=math.ceil((b-a)/(limit*1.55))
        for j in range(n):
            lo=a+(b-a)*j/n;hi=a+(b-a)*(j+1)/n
            group=[v for v in events if lo<=v['at']<hi]
            weights={'反差':7,'压力':6,'疑问':5,'细节':4,'内容':2,'插入':1,'停顿':0}
            pick=sorted(group,key=lambda e:weights[e['label']]+min(len(e['text']),30)/30+(e['kind']=='聊天')*2,reverse=True)[:3]
            blocks.append(dict(start=round(lo,4),end=round(hi,4),part='开场' if lo==0 else '收尾' if abs(hi-seconds)<.01 else '片中',examples=sorted(pick,key=lambda e:e['at'])))
    from studio_beats import highlights
    return dict(highlights=highlights(events,shots,audio,seconds),cues=events,chapters=blocks,chat_names=dict(names),voices=dict(Counter(x['voice'] for x in audio['turns'])))
@contextlib.contextmanager
def database():
    DATA.mkdir(exist_ok=True,parents=True)
    con=sqlite3.connect(DATA/'series.sqlite3',timeout=12)
    con.row_factory=sqlite3.Row
    try:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS episodes(series TEXT,ep INTEGER,job TEXT,title TEXT,PRIMARY KEY(series,ep));
        CREATE TABLE IF NOT EXISTS cues(job TEXT,at REAL,kind TEXT,who TEXT,tag TEXT,body TEXT);
        CREATE INDEX IF NOT EXISTS cue_job ON cues(job,at);
        CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, job TEXT,at REAL,tag TEXT,body TEXT,ref INTEGER,created REAL);
        """)
        with con:yield con
    finally:con.close()
def index_story(key,story):
    with database() as db:
        db.execute('DELETE FROM cues WHERE job=?',(key,))
        db.executemany('INSERT INTO cues VALUES(?,?,?,?,?,?)',[(key,v['at'],v['kind'],v['who'],v['label'],v['text']) for v in story['cues']])
def attach(key,series,episode):
    if not 1<=episode<=10000 or not 1<=len(series.strip())<=100:raise ValueError('输入系列名和正整数集号')
    d=job(key);f=d/'story.json'
    if not f.exists():raise ValueError('先完成剧情分析')
    title=read(d/'source.json')['title']
    with database() as db:
        old=db.execute('SELECT job FROM episodes WHERE series=? AND ep=?',(series,episode)).fetchone()
        if old and old['job']!=key:raise ValueError('集号已被其他作品使用，请核对顺序')
        db.execute('INSERT OR IGNORE INTO episodes VALUES(?,?,?,?)',(series,episode,key,title))
    return dict(series=series,episode=episode,id=key)
TAGS=('人物','关系','世界观','伏笔','回收','反转','疑点','事实','推测','镜头','动效','更正','备注')
def annotate(key,at,tag,body,ref=None):
    d=job(key);info=read(d/'source.json')
    if not (0<=at<=info['seconds'] and tag in TAGS and 0<len(body.strip())<=3000):raise ValueError('检查时间码、标签与笔记内容')
    with database() as db:
        if ref and not db.execute('SELECT 1 FROM notes WHERE id=?',(ref,)).fetchone():raise ValueError('引用编号不存在')
        cur=db.execute('INSERT INTO notes(job,at,tag,body,ref,created) VALUES(?,?,?,?,?,?)',(key,at,tag,body,ref,time.time()))
        return dict(note=cur.lastrowid,id=key,at=at,tag=tag,body=body,ref=ref)
def notes(key):
    job(key)
    with database() as db:return [dict(r) for r in db.execute('SELECT id,at,tag,body,ref FROM notes WHERE job=? ORDER BY at,id',(key,))]
def series_find(series='',q='',offset=0,limit=60):
    if not (0<=offset and 1<=limit<=200):raise ValueError('分页范围无效')
    with database() as db:
        if not series:return [dict(v) for v in db.execute('SELECT series,count(*) AS episodes FROM episodes GROUP BY series')]
        eps=[dict(v) for v in db.execute('SELECT ep,job,substr(title,1,68) AS title FROM episodes WHERE series=? ORDER BY ep',(series,))]
        sql="""SELECT e.ep,n.job,n.at,'笔记' AS kind,'' AS who,n.tag,n.body,n.id,n.ref
           FROM episodes e JOIN notes n ON n.job=e.job WHERE e.series=? AND instr(n.body||n.tag,?)>0
           UNION ALL SELECT e.ep,c.job,c.at,c.kind,c.who,c.tag,c.body,NULL,NULL
           FROM episodes e JOIN cues c ON e.job=c.job WHERE e.series=? AND instr(c.body||c.who||c.tag,?)>0"""
        args=(series,q,series,q)
        count=db.execute('SELECT count(*) FROM ('+sql+')',args).fetchone()[0]
        hits=[dict(v) for v in db.execute(sql+' ORDER BY 1,3 LIMIT ? OFFSET ?',(*args,limit,offset))]
        open_threads=[dict(v) for v in db.execute("""SELECT n.id,e.ep,n.at,n.body FROM notes n JOIN episodes e ON n.job=e.job WHERE e.series=? AND n.tag IN ('伏笔','疑点') AND NOT EXISTS(SELECT 1 FROM notes m JOIN episodes f ON f.job=m.job WHERE m.ref=n.id AND m.tag='回收' AND f.series=e.series) ORDER BY e.ep,n.at""",(series,))]
        return dict(episodes=eps,total=count,hits=hits,open_threads=open_threads)
