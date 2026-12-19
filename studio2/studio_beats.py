"""Evidence selection for editorial review. No inferred identities or invented plot facts."""
from collections import Counter
import re
from bisect import bisect_right, bisect_left
def key(s):return re.sub(r'[\W_]+','',s.lower())
def highlights(cues,shots,audio,total):
    text=[v for v in cues if v['kind'] in ('对白','聊天','屏幕') and not (v['kind']=='对白' and v.get('uncertain'))]
    order=sorted(text,key=lambda q:q['at'])
    cuts=[sh['start'] for sh in shots]
    ons=audio['onsets']
    cards=[];used=set()
    def add(v,label,why,priority,until=None,extra=None):
        t=v['at']
        if (t,key(v['text'])) in used:return
        used.add((t,key(v['text'])))
        j=bisect_right(cuts,t)-1;q=shots[max(j,0)]
        a=bisect_left(ons,max(0,t-1));b=bisect_right(ons,t+1)
        cards.append(dict(at=t,until=until,label=label,reason=why,priority=priority,kind=v['kind'],who=v['who'],text=v['text'],shot=q['n'],move=q['move'],nearby_onsets=b-a,**(extra or {})))
    # Repeated frames or OCR duplicates alone cannot establish repeated sends.
    seen=set()
    for v in order:
        if v['kind']!='聊天' or len(key(v['text']))<3:continue
        token=(v['who'],key(v['text']))
        if token in seen:continue
        qs=[q for q in order if q['kind']=='聊天' and q['who']==v['who'] and key(q['text'])==token[1] and 0<=q['at']-v['at']<=14]
        clocks=sorted(set(q['clock'] for q in qs))
        if len(clocks)<3:continue
        seen.add(token)
        add(v,'连续消息',f'同一句话在 {len(clocks)} 个不同聊天时刻出现。核对提示音密度与反应画面。',10,qs[-1]['at'],{'clocks':clocks})
    for v in order:
        if v['kind']=='聊天' and v.get('support',0)>1 and v['label'] in ('压力','反差'):
            add(v,'冲突线索' if v['label']=='压力' else '反差线索','聊天时间与正文在多处匹配，请核对前后消息和行动。',8)
    # Prefer a question followed by a new contradictory detail over a generic caption.
    pool=[v for v in order if len(key(v['text']))>=6 and not re.search(r'\?\w+=|https?://|\.net/|\.com/|点击|聊天记录|随时|正在思考|已完成|选择文件|弹出菜单|可能会出错|输入法设置|微软拼音',v['text'])]
    if pool:
        opening=[q for q in pool if q['at']<min(total*.2,15)]
        ending=[q for q in pool if q['at']>=max(total*.8,total-30)]
        if opening:
            v=max(opening,key=lambda q:4*(q['label']=='疑问')+2*(q['kind']!='屏幕')+min(len(q['text'])/10,2))
            add(v,'开场信息','观察前几个画面如何交代问题和背景。',9)
        if ending:
            v=max(ending,key=lambda q:2*(q['label'] in ('疑问','反差'))+min(len(q['text'])/10,2)+q['at']/total)
            add(v,'结尾信息','对照最后的停顿、画面与前文线索。',9)
    for v in pool:
        if v['label']=='疑问':
            after=[q for q in pool if 0.4<q['at']-v['at']<13 and q['label']=='反差' and key(q['text'])!=key(v['text'])]
            if after:
                q=after[0];add(q,'提问后出现反差信息','前文「'+v['text'][:55]+'」；检查是否真的回答了前问。',8,extra={'before':v['at']})
    for v in pool:
        if v['label'] in ('压力','反差','疑问') or (v['kind']=='聊天' and len(v['text'])>8):
            if not any(abs(q['at']-v['at'])<6 for q in cards):
                add(v,'回看'+v['label'] if v['label']!='内容' else '对话信息','由对白或屏幕文字定位，需结合画面确认。',5)
    for sh in shots[1:-1]:
        if sh['duration']<.65 and sh['transition'].get('confidence')=='高':
            near=[v for v in order if sh['start']<=v['at']<sh['end']]
            v=near[0] if near else dict(at=sh['start'],who='',text='回看短镜头中的物件或反应',kind='镜头')
            add(v,'短插入',f"候选镜长 {sh['duration']:.2f} 秒。核实画面是否引入新信息。",6,sh['end'])
    for x,y in audio['quiet']:
        if not .65<=y-x<=5:continue
        before=[v for v in pool if 0<x-v['at']<=2.3 and v['label']!='内容']
        if before:add(before[-1],'信息后停顿',f'随后低音量约 {y-x:.1f} 秒。请结合反应画面核实。',7,y)
    selected=[]
    for v in sorted(cards,key=lambda q:-q['priority']):
        if any(abs(t['at']-v['at'])<1.5 for t in selected):continue
        selected.append(v)
        if len(selected)>=min(36,max(6,round(total/15))):break
    return sorted(selected,key=lambda q:q['at'])
