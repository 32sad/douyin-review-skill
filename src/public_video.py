"""Read a public Douyin share page and its advertised playback stream."""
import re, json, time, os
from pathlib import Path
from urllib.parse import urlsplit, urljoin, parse_qs
import requests

ROOT = Path(__file__).resolve().parent
CACHE = ROOT/'cache'
HEADERS={'User-Agent':'Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36'}
SITES={'www.douyin.com','www.iesdouyin.com','douyin.com','iesdouyin.com','v.douyin.com','m.douyin.com'}
CDNS=('douyinvod.com','zjcdn.com','douyin.com','bytecdn.cn','byteimg.com','douyincdn.com','snssdk.com','amemv.com','bytedance.com','douyinpic.com','bytevcloud.com')
LIMIT=1024**3

def checked(url,media=False,previous=None):
    p=urlsplit(url)
    h=p.hostname or ''
    good=(h in SITES) if not media else h=='www.iesdouyin.com' or any(h==a or h.endswith('.'+a) for a in CDNS)
    # Permit this HTTPS edge only on a direct redirect from the official playback CDN.
    if media and previous and previous.endswith('.douyinvod.com') and re.fullmatch(r'[a-z0-9]{6,48}\.v1d\.pkoplink\.com',h):
        good=True
    if not good or p.scheme!='https' or p.port not in (443,None) or p.username is not None or '\\' in url:
        raise ValueError('不支持该网址或跳转域名')
    return p

def fetch(url,media=False):
    previous=None
    for i in range(6):
        previous=checked(url,media,previous).hostname
        headers=HEADERS.copy()
        if media: headers.update({'Referer':'https://www.iesdouyin.com/','Range':'bytes=0-'})
        try:
            r=requests.get(url,headers=headers,stream=True,allow_redirects=False,timeout=(10,35))
        except requests.RequestException as e:
            raise RuntimeError('连接失败 '+type(e).__name__) from None
        if r.is_redirect:
            url=urljoin(url,r.headers['location'])
            r.close()
            continue
        if media and r.status_code==206:
            match=re.fullmatch(r'bytes 0-(\d+)/(\d+)',r.headers.get('Content-Range',''))
            if not match or int(match[1])+1!=int(match[2]):
                r.close()
                raise ValueError('播放资源不完整')
            return r
        if r.status_code!=200:
            r.close()
            raise RuntimeError(f'公开资源不可用 HTTP {r.status_code}')
        return r
    raise ValueError('跳转次数过多')

def resolve(source):
    source=source.strip().replace('https\\://','https://')
    if re.fullmatch('[0-9]{15,22}',source): return source
    mat=re.search(r'https?://[a-zA-Z0-9.:/_?&=~%+#-]+',source)
    if not mat: raise ValueError('请提供抖音分享链接或作品 ID')
    url=mat.group().replace('http://','https://',1)
    p=checked(url)
    if p.hostname=='v.douyin.com':
        if not re.fullmatch('/[A-Za-z0-9_-]{3,40}/?',p.path): raise ValueError('短链格式不正确')
        try:
            with requests.get('https://v.douyin.com'+p.path,headers=HEADERS,allow_redirects=False,stream=True,timeout=12) as r:
                p=checked(urljoin(url,r.headers.get('Location','')))
        except requests.RequestException:
            raise RuntimeError('抖音短链解析失败') from None
    m=re.search(r'/(?:share/)?video/([0-9]{15,22})(?:/|$)',p.path)
    if m:return m[1]
    vid=parse_qs(p.query).get('modal_id',[''])[0]
    if re.fullmatch('[0-9]{15,22}',vid):return vid
    raise ValueError('未识别到单条视频')

def public(vid):
    with fetch('https://www.iesdouyin.com/share/video/'+vid+'/') as r:
        body=r.raw.read(5*1024**2,decode_content=True).decode('utf8','replace')
    return parse_share(vid,body)

def parse_share(vid,body):
    try:
        data=json.JSONDecoder().raw_decode(re.split(r'window\._ROUTER_DATA\s*=\s*',body,1)[1])[0]
        item=next(a for page in data['loaderData'].values() if isinstance(page,dict)
            for a in page.get('videoInfoRes',{}).get('item_list',[]) if str(a['aweme_id'])==vid)
        return {'id':vid,'author':item['author']['nickname'],'title':item['desc'],
            'created':int(item.get('create_time') or 0),'sec_uid':item['author'].get('sec_uid',''),
            'url':'https://www.douyin.com/video/'+vid,'page_seconds':item['video']['duration']/1000},item['video']['play_addr']['url_list']
    except (StopIteration,IndexError,KeyError,TypeError,ValueError,AttributeError):
        raise ValueError('分享页没有可用的公开播放数据，请改用获授权的本地视频') from None

def save_json(path,val):
    tmp=path.with_suffix('.tmp'+str(os.getpid()))
    tmp.write_text(json.dumps(val,ensure_ascii=False,indent=2),encoding='utf8')
    for attempt in range(10):
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt==9:raise
            time.sleep(.03*(attempt+1))

# Only keep short-lived public playback URLs in this process.
prepared={}

def download(vid):
    d=CACHE/vid
    d.mkdir(exist_ok=True,parents=True)
    dest=d/'video.mp4'
    if dest.exists() and (d/'public.json').exists(): return dest
    meta,urls=prepared.pop(vid,None) or public(vid)
    if meta['page_seconds']>3600:raise ValueError('单条上限 60 分钟')
    tmp=d/('stream.'+str(os.getpid())+'.part')
    error='无公开播放地址'
    candidates=list(dict.fromkeys(urls[:3]))
    first=candidates[0] if candidates else None
    for url in candidates:
        try:
            with fetch(url,True) as r, tmp.open('wb') as f:
                length=int(r.headers['Content-Range'].split('/')[-1] if r.status_code==206 else r.headers.get('Content-Length','0'))
                if length>LIMIT:raise ValueError('超过 1 GiB 上限')
                start=time.monotonic()
                for buf in r.iter_content(256*1024):
                    if not f.tell() and b'ftyp' not in buf[:64]:raise ValueError('未返回 MP4 视频')
                    if f.tell()+len(buf)>LIMIT or time.monotonic()-start>600:raise ValueError('超出下载限制')
                    f.write(buf)
                if f.tell()<1024 or (length and f.tell()!=length):raise ValueError('视频数据不完整')
            save_json(d/'public.json',meta)
            tmp.replace(dest)
            return dest
        except requests.RequestException:
            error='下载中断'
        except (ValueError,RuntimeError) as e:
            error=str(e)
            if error=='不支持该网址或跳转域名' and first and url==first:
                # A public playback endpoint may select a different CDN. Never follow an untrusted redirect.
                candidates.append(first)
                first=None
        finally:tmp.unlink(missing_ok=True)
    raise RuntimeError(error)
