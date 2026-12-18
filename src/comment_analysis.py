"""Deterministic first pass. Raw data never becomes a formula, prompt or program."""
import re,collections,unicodedata,math
from pathlib import Path
from comment_capture import load,counts,save_json,CACHE,now
from collections import Counter
TOPICS=[
 ('声音与配音',r'音色|音频|音效|配音|声音|口型|音画|人声|语音|背景音|声画|中文发音|英文发音|说话|说中文|没声音|变声','同一段画面，原声、补音效和后配音的差别','保留同一画面，分三遍播放，把音效和人声分开讲。'),
 ('额度与费用',r'额度|上限|每[周天日月]|一周|封顶|[一两\d]天.*[次个条]|token|词元|免费吗|多少钱|花钱|价格|收费|氪金|付费|付钱|订阅|积分|要钱|[只才]有.{0,5}亿|能用多久|会员|贵不贵','额度怎么查，实际能用多少次','按账号和测试日期展示使用前后的余额，解释哪些情况会变化。'),
 ('画布与素材管理',r'画布|画板|节点|绑定图片|画图板|素材管理|工作流|连线','从空白画布到第一个可复用工程','从新建、导入、连线演示到重新打开工程，保留失败界面。'),
 ('人物与画面一致性',r'统一性|一致[性]?|人物.{0,12}(?:变|不|固定)|角色.{0,8}(?:变|不|固定)|改.{0,3}背景|背景.{0,6}(?:变|改)|换脸|跑脸|变脸|三视图|参考图|人物长相','人物或背景总在变，哪一步最有用','固定提示词和场景，只更换参考图或首帧，用并排画面对照。'),
 ('生成与报错',r'无法生成|生成不|不能生成|禁用|限制|不支持|地区|区域|封号|失败|报错|转圈|加载不|卡在|卡住|用不了|不成功|不能用|打不开|一直卡|不能做|生成不了|不可用|没法用|被禁|视频生成|生成视频|做不了|无法使用|网络问题|出错|生不[了成]|[不没]能.{0,3}生[成图]|为什么.{0,8}生成','看懂报错提示，先排查哪一步','分开演示页面加载、功能可用性和生成错误，标明何时需要官方支持。'),
 ('下载与导出',r'下载|怎么下|如何下|导出|保存|水印|下不了|怎么下载|找不到文件|看不了|看不到视频|没法下','从安装到保存成片，两个“下载”别混淆','区分客户端下载和成片导出，在不同设备上标出入口和保存位置。'),
 ('注册与登录',r'登录|登陆|注册|验证码|账号|帐号|账号|绑定|手机号|开通|邮箱|登不|实名','第一次使用，卡在注册还是登录','按设备分支演示官方入口，列出常见错误、可用条件和求助入口。'),
 ('设备与入口',r'安卓|苹果|手机|电脑|平板|网页|客户端|windows|win端|ios|mac版|iphone|app|网址|链接|哪里打开|在哪[里用]|怎么进|在哪里|找不到|入口|哪[个里]软件|全是英文|中文版','手机和电脑的入口分别在哪里','分屏标注设备、产品全名和菜单路径，说明语言与版本差别。'),
 ('长视频与衔接',r'长视频|时长|尾帧|转场|衔接|拼接|连贯|[0-9一二三四五六七八九十几]+[秒分]|分镜|续写|首帧','相邻两段怎么衔接才不跳','展示两个原片段，再对比直接剪接和参考尾帧的结果。'),
 ('画质与效果',r'画质|分辨率|高清|清晰度|模糊|[48]k视频|失真|画面糊|马赛克','导出前后，画质到底损失在哪里','保持素材相同，对照生成预览、下载原片和发布后的局部。'),
 ('提示词与教程',r'提示词|提示语|提升词|提示辞|提词|提示[稿字]|prompt|指令|教程|文档|教学|求资料|求模[板版]|教程|skill|脚本|口令|反推|看不清','把一条可复制的提示词从头拆开','先给成品，再公开可复制文本，逐项替换并展示失败示例。'),
 ('选购与对比',r'哪个好|值得[买吗]|哪[一款个].{0,8}好|怎么选|区别|区别在|对比|推荐哪|平替|性价比','同一个任务，两种方案怎么选','固定输入，比较成本、耗时和最终效果，写清适合谁。'),
 ('操作求助',r'怎么|如何|咋|为什么|哪[里个]|求助|请问|教教|教我|求教|为啥|帮忙|怎么办|[?？]','观众最常卡住的那一步','从问题原话定位场景，给出一个可以复现的操作和验证动作。')]
GUIDES={k:(idea,what) for k,pat,idea,what in TOPICS}
GUIDES.update({'网络与地区':('服务是否在当地可用','用官方可用地区说明和页面提示解释使用条件，列出当地可用的替代选择。'),'资料请求':('想要的资料去哪找','把拿到资料后的第一步做成短演示，附可直接复制的例子。'),
               '其他具体反馈':('从一条具体反馈做实测','先复述问题，再用可复现步骤验证。')})
def norm(t):
    return re.sub(r'[\W_]+','',re.sub(r'\[[^\]]{1,28}\]','',unicodedata.normalize('NFKC',t).casefold()).replace('@用户',''))
def matches(p,t):
    return bool(re.search(p,t,re.I))
def cue(t):
    return matches(r'怎么|如何|为什么|哪[里个]|什么|为啥|啥|[？?]|求[教助解]|能不能|[吗呢嘛么]$|可不可以|有没有|请问|谁能|教教|想知道|咋|帮我|怎么办|多少|是不是|要不要|哪儿|是否|怎样|谁会|多久|懂的|能否|需要|求问|想要|看不[清了]|不了|不了解|求[分教带]|找不到|卡[在住]|失败|限制|没[有法]|太[差难]|不行|不支持|禁用|解决|登不|不能|打不开|报错|有问题|无法注册|注册都下不来|登不上|还是变原样|统一性不行|单条可以|视频可以生成30|成技能包|老变|不成功|反复|被禁|有偿|help|how (to|do)|where can',t)
def feeling(t):
    bad=matches(r'太[难差贵慢卡]|离谱|垃圾|[太好]复杂|这么复杂|不满意|看不[懂清了]|不行|差劲|踩坑|太坑|骗人|假的|无语|[不没]好用|失望|别扭|恶心|[讨厌]烦|害怕|难用|头疼|坑[死人]|不对|又崩|烦死|白生成|那么糊|不靠谱|摧残|[太好]麻烦|服了|难受|老变|夸大|难看|不如|[气烦]死|无效|浪费|太烂|崩溃|不推荐|[并也]不[好错]|[不难]太好|(?<!不)难[搞学]|bad|useless',t)
    good=matches(r'谢谢|感谢|感恩|给力|(?<![不没])好用|厉害|太棒|优秀|[很真太]强|牛[啊逼哇]|赞了|不错|良心|学会了|[太真]好[啦了]|喜欢|真好|支持博主|讲得好|讲的好|解决了|成功了|有帮助|有用|清楚明白|受益|很棒|感谢分享|牛[掰批]|[顶绝]了|good|thanks|great',t)
    if matches('只要不让.{0,9}其他都很好|只要不让.{0,10}其他都很棒|不行.{0,9}搞定',t):return '褒贬并存'
    if bad and good:return '褒贬并存'
    if bad:return '负向表达'
    if good:return '正向表达'
    if matches(r'困惑|疑惑|为什么|为啥|求助|救救|卡在|怎么办|怎么回事|不懂|不成功|不会|不明白|没搞懂|登不|不能用|失败|解决不了|搞不|[哭😭]|求救',t):return '受阻或困惑'
    return '未见明确情绪'

def label(row,keyword):
    t=row['text'].strip()
    z=norm(t)
    role='作者' if row['author'] else '观众'
    topics=[]
    code=bool(re.search(r'(?<![A-Za-z0-9])[A-Z0-9]{6}(?![A-Za-z0-9])',t)) and not re.search(r'(?i)prompt|google|thanks|please|canvas',t) and bool(re.search('邀|拉满|注册|互助|亿|[A-Z0-9]*[0-9]',t))
    code=code or bool(re.search(r'(?i)(?<![a-z0-9])(?=[a-z0-9]{0,5}[0-9])(?=[a-z0-9]{0,5}[a-z])[a-z0-9]{6}(?![a-z0-9])',t))
    code=code or matches('互填|互助|互刷|互点|互邀|互换|用我的|帮填|求填|还[差剩].{0,6}[人个]|新鲜出炉|你十亿|各[得领].{0,5}亿|新鲜的码|刚注册[的好啦了，。 ]*$|(?<!怎么)填我的|求互|我的[码馬]|领[取]?[0-9一二三四五六七八九十]{1,3}亿',t)
    if keyword and norm(keyword)=='muse':
        code=code or bool(re.search(r'(?<![A-Za-z0-9])[A-Z]{6}(?![A-Za-z0-9])',t)) and not matches(r'prompt|google|thanks|please|canvas',t)
        code=code or matches('拉满.{0,4}(?:300|三百)|互相填',t)
        code=code or matches('互相填|帮拉满|拉满.{0,6}亿|帮忙点点|^热乎的|^新鲜的|帮我拉满|刚好.{0,5}个|你填我|互换码|互相帮|剩\\d+次',t)
        code=code or bool(re.fullmatch('[a-zA-Z0-9]{6}',z) and z not in ('thanks','prompt','please','好东西','canvas','google'))
    ask=cue(t)
    promo=matches(r'\[群聊\]|[进加]群|粉丝群|[卖出售]号|有成品号|代[充开注]|出售|接单|私聊我|来我主页|找我[买拿]|联系我|[+加]我|私我|可代|[出卖].{0,3}账号',t) and not matches('怎么进群|群在哪里|怎么加群',t)
    simple=bool(keyword and z in (norm(keyword),norm(keyword)*2,norm(keyword)*3))
    request=matches('求|麻烦|分享|需要|发我|领[取一下]|求求|蹲|[求给]一[个份]|在哪拿|怎么拿|拿到|想要|可以给|来[一个份]|资料|文档|教程|提示词|提升词|skill|prompt|链接',t)
    docs=matches(r'提示词|提升词|提示[语辞]|提词|skill|技能包|prompt|口令|文档|模板|资料|整合包|教程|指令|懒人包',t)
    if row['author']:kind='作者发言'
    elif not t:kind='非文字'
    elif simple:kind='口令留言'
    elif matches('我帮你注册|帮忙注册$|看我教程|看我主页|点我头像|代注册',t) and not matches('怎么|能否|[吗？?]',t):kind='推广或引流'
    elif matches(r'^[0-9][.、].{1,25}\s',t) and len(t)>85 and not matches('[?？]|请问',t):kind='其他讨论'
    elif matches('^先只改|^可以试试|^你只需要|^你可以|^建议你|^把.{0,25}就可以',t) and not matches('[?？]',t):kind='经验分享'
    elif len(t)>210 and not matches('？|怎么|使用失败|请问',t):kind='其他讨论'
    elif matches(r'^(?:可帮吗|好心人呢|帮我吗|帮我一下|帮帮我|求求了|跪求)[？?。!！]*$',t):kind='简短求助'
    elif promo:kind='推广或引流'
    elif code and not matches('怎么[用填]|邀请码.{0,6}[?？]|不能生成|失败|不成功|不生效|不能用|为什么|登不上|用不了|报错',t):kind='邀请码或互助'
    elif matches('^@用户[:：]',t) and len(t)>30:kind='引用或转述'
    elif keyword and norm(keyword) in z and len(z)<12 and matches(r'我需要$|求求|已关注|谢谢分享$',t) and not docs:kind='口令相关互动'
    elif not z:kind='表情或符号'
    else:
        for name,pat,_,_ in TOPICS:
            if name=='操作求助' and topics:continue
            if matches(pat,t):topics.append(name)
        if matches(r'翻墙|梯子|🪜|网络环境|地域限制',t):topics=['网络与地区']
        if matches('提示词.*糊|看不清.{0,6}提示词|提示词.{0,6}看不清',t):topics=['提示词与教程']
        if ('画布与素材管理' in topics or '人物与画面一致性' in topics) and '提示词与教程' in topics:
            topics.remove('提示词与教程')
        if matches(r'生成.{0,5}看不了|导出不了|生成.{0,6}下不了',t):topics=['下载与导出']
        if matches('看不清|提示词.{0,5}糊',t) and docs:topics=['提示词与教程']
        if matches('登不上|登录不上|登录不进|注册不|无法注册|注册都下不来',t):topics=['注册与登录']
        if matches('技能包|整合包|skill',t):topics=['提示词与教程']
        if matches('对话和统一性|人物老变',t) and '人物与画面一致性' not in topics:topics.append('人物与画面一致性')
        if matches('(?:单条|视频).{0,6}30[sS]',t):topics=['长视频与衔接']
        if docs and request and not matches('为什么|怎么写|怎么弄|配音|反推|生成不|报错|失败|无法|糊|看不清|被禁|解决不了|在哪.{0,4}使用',t):
            kind='资料请求'
        elif topics and (ask or feeling(t) in ('负向表达','受阻或困惑','褒贬并存') or matches('希望|建议|求问|弄不|不成功|没法|只[能有]|卡死|不让|不可以|没[有法]|拒绝|不一致',t)):
            kind='具体问题或反馈'
        elif request and not matches('谢谢分享|感谢分享|求求|求求求',t) and matches('求分享|求资料|想要|求发|求.{0,4}分享|求[一1]份|发我|求个|求链接',t):
            kind='资料请求'
        elif ask or feeling(t) in ('负向表达','褒贬并存'):
            kind='具体问题或反馈'
        elif keyword and norm(keyword) in z and len(z)<10:kind='口令相关互动'
        else:kind='其他讨论'
        if kind=='资料请求' and topics==['操作求助']:topics=[]
        if kind=='资料请求' and not topics:topics=['资料请求']
        if kind=='具体问题或反馈' and not topics:topics=['其他具体反馈']
    return {'role':role,'kind':kind,'topic':topics[0] if topics else '','topics':topics,
        'emotion':feeling(t) if kind not in ('非文字','口令留言','表情或符号') else '未见明确情绪',
        'question':bool(matches(r'怎么|咋|请问|哪里|哪儿|谁[能会]|怎样|为什么|为啥|有没有|能不能|如何|是否|[？?]|[嘛吗呢]$|what|how (to|can)',t))}


DEMAND={'具体问题或反馈','资料请求'}
def people(rows):
    return len(set(r['viewer'] for r in rows if r.get('viewer')))

def popular(a):
    return (a['likes'] if a['likes'] is not None else -1, a['responses'],-a['no'])

def keyword_for(rows,title,given):
    if given=='-':return ''
    if given:return given.strip()[:40]
    terms=Counter(norm(r['text']) for r in rows if not r['author'])
    for word,num in terms.most_common(12):
        if len(word)>1 and len(word)<15 and word in norm(title) and num>=max(4,len(rows)*.025):
            return word
    return ''

def assemble(capture,keyword='',earlier=None):
    info=capture['info'].copy()
    incoming=capture['rows']
    info['last_run_records']=len(incoming)
    info['previous_records']=0
    info['overlap']=0
    by_id={}
    if earlier:
        assert earlier['info']['id']==info['id']
        for x in earlier['rows']:by_id[x['id']]=x
        info['previous_records']=len(by_id)
        info['since']=earlier['info'].get('since') or earlier['info']['started']
        info['previous_run']=earlier['info']['run']
        info['overlap']=sum(x['id'] in by_id for x in incoming)
    for x in incoming:by_id[x['id']]=x
    rows=[r.copy() for r in by_id.values()]
    info.update(counts(rows))
    current={a['id'] for a in incoming}
    ref={a['id']:i+1 for i,a in enumerate(rows)}
    identities={}
    keyword=keyword_for(rows,info['title'],keyword)
    info['keyword']=keyword
    replies=Counter(a['root'] for a in rows if a['id']!=a['root'])
    answers=Counter(a['root'] for a in rows if a['author'] and a['id']!=a['root'])
    repeated=Counter()
    for r in rows:
        r.update(label(r,keyword))
        r['no']=ref[r['id']]
        r['thread']=ref.get(r['root'])
        r['target']=ref.get(r['parent'])
        r['level']='一级' if r['root']==r['id'] else '楼中楼'
        r['responses']=replies[r['id']]
        r['answered']=bool(answers[r['root']])
        r['latest']=r['id'] in current
        r['person']=identities.setdefault(r['viewer'],f'V{len(identities)+1:04}') if r['viewer'] else ''
        if r['text']:repeated[norm(r['text'])]+=1
    for r in rows:r['similar']=repeated[norm(r['text'])] if r['text'] and norm(r['text']) else 0
    audience=[a for a in rows if not a['author']]
    direct=[a for a in audience if a['kind'] in DEMAND]
    high=sorted([a for a in audience if a['likes'] and a['likes']>0],key=popular,reverse=True)
    groups=collections.defaultdict(list)
    for a in direct:groups[a['topic']].append(a)
    ideas=[]
    for name,sub in groups.items():
        examples=sorted(sub,key=lambda a:(a['question'],a['kind']=='具体问题或反馈',a['likes'] or 0,15<len(a['text'])<70,len(a['text'])),reverse=True)
        selected=[];seen=set()
        for a in examples:
            if norm(a['text']) in seen:continue
            selected.append(a['no'])
            seen.add(norm(a['text']))
            if len(selected)==4:break
        idea,how=GUIDES[name]
        ideas.append({'topic':name,'people':people(sub),'comments':len(sub),'questions':sum(r['question'] for r in sub),
                      'likes':sum((r['likes'] or 0) for r in sub),'examples':selected,'idea':idea,'method':how,
                      'phrases':len({norm(a['text']) for a in sub})})
    ideas.sort(key=lambda z:(-z['people'],-z['comments'],z['topic']))
    info.update({'viewers':people(audience),'audience':len(audience),'author_count':len(rows)-len(audience),
      'unknown_speakers':sum(not r['viewer'] for r in rows),'no_like_count':sum(r['likes'] is None for r in rows),
      'no_parent':sum(r['level']=='楼中楼' and r['target'] is None for r in rows),
      'threads_with_replies':len(replies),'signals':len(direct),'signal_viewers':people(direct),
      'images_only':sum(not a['text'] and a['media']=='图片' for a in rows),
      'positive_likes':len(high),'maximum_likes':max((a['likes'] for a in audience if a['likes'] is not None),default=None),
      'kinds':dict(Counter(a['kind'] for a in rows).most_common()),'emotions':dict(Counter(a['emotion'] for a in audience).most_common()),
      'signal_emotions':dict(Counter(a['emotion'] for a in direct).most_common()),'hot':[r['no'] for r in high[:20]]})
    return {'info':info,'rows':rows,'ideas':ideas}

def view(r):
    return {k:r.get(k) for k in ('no','person','level','thread','target','role','text','media','posted','likes','responses','answered','kind','topic','topics','question','emotion','similar','latest')}

def query(data,offset=0,limit=30,order='likes',scope='all',contains='',min_likes=0,thread=0,topic='',emotion='',kind=''):
    if offset<0 or not 1<=limit<=150 or min_likes<0:raise ValueError('offset 和 min_likes 非负，limit 在 1 至 150 之间')
    if scope not in ('all','audience','primary','replies','signals','questions','author','issues'):raise ValueError('scope 参数无效')
    def fits(a):
        if scope=='audience' and a['author']:return False
        if scope=='primary' and a['level']!='一级':return False
        if scope=='replies' and a['level']!='楼中楼':return False
        if scope=='signals' and a['kind'] not in DEMAND:return False
        if scope=='issues' and a['kind']!='具体问题或反馈':return False
        if scope=='questions' and (not a['question'] or a['author']):return False
        if scope=='author' and not a['author']:return False
        if thread and a['thread']!=thread:return False
        if topic and topic!=a['topic']:return False
        if emotion and a['emotion']!=emotion:return False
        if kind and a['kind']!=kind:return False
        return (not min_likes or (a['likes'] or 0)>=min_likes) and contains.casefold() in a['text'].casefold()
    filtered=[a for a in data['rows'] if fits(a)]
    keys={'likes':popular,'newest':lambda a:a['posted'] or '','replies':lambda a:a['responses'],'original':lambda a:-a['no']}
    if order not in keys:raise ValueError('order 参数无效')
    filtered.sort(key=keys[order],reverse=True)
    return {'id':data['info']['id'],'run':data['info']['run'],'total':len(filtered),'offset':offset,
            'people':people(filtered),'rows':[view(a) for a in filtered[offset:offset+limit]]}
