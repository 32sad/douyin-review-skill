from studio_engine import *
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit
import secrets, mimetypes, webbrowser, threading
def library():
    rows=[]
    for d in JOBS.glob('*'):
        if not re.fullmatch(ID,d.name) or link(d) or not d.is_dir():continue
        try:
            for f in d.glob('state-*.json'):
                st=status(d.name,f.stem[6:])
                info=load(d/'source.json',{})
                st.setdefault('title',info.get('title',d.name)[:85])
                st.update(keep=(d/'keep').exists(),can_pin=info.get('kind')=='2.0 下载')
                rows.append(st)
        except Exception:continue
    return sorted(rows,key=lambda v:v.get('updated',0),reverse=True)
def action(v):
    k=v.get('key','');m=v.get('mode','story');x=v['action']
    if x=='library':return dict(rows=library(),cache=clean(),series=series_find())
    if x=='start':return start(v['source'],m,v.get('series',''),int(v.get('ep') or 0))
    if x=='open':
        d=job(k);touch(d);return payload(d,m)
    if x=='frames':
        return dict(jpg=base64.b64encode(filmstrip(k,float(v['start']),int(v['count']),float(v['step']))).decode('ascii'))
    if x=='stems':
        from studio_stems import analyze_stems
        process_setup()
        return analyze_stems(k,m,float(v['start']),float(v['duration']))
    if x=='track':
        obj=track(k,m,float(v['start']),float(v['duration']),v['box'],str(v.get('name','')).strip())
        return dict(**obj,code=Path(obj['remotion']).read_text(encoding='utf8'),jsx=Path(obj['ae']).read_text(encoding='utf8'))
    if x=='note':
        check_mode(m);n=annotate(k,float(v['at']),v['tag'],v['body'],v.get('ref'))
        render(job(k),m);return n
    if x=='series':return series_find(v['series'],v.get('q',''),int(v.get('offset',0)),80)
    if x=='pin':return pin(k,bool(v['keep']))
    if x=='config':return configure(int(v['days']),float(v['cap']),v['enabled'])
    if x=='preview':return clean(force=True)
    if x=='clean':
        if v.get('confirm')!='clear-media':raise ValueError('请确认范围')
        return clean(True,force=True)
    if x=='file':
        import tkinter as tk
        from tkinter.filedialog import askopenfilename
        root=tk.Tk();root.withdraw();root.attributes('-topmost',True)
        try:return {'path':askopenfilename(parent=root,title='选择本地视频',filetypes=[('视频文件','*.mp4 *.mov *.mkv *.m4v *.webm')])}
        finally:root.destroy()
    raise ValueError('未知操作')
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,data,kind='application/json; charset=utf-8',status=200):
        if isinstance(data,(list,dict)):data=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf8')
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)));self.end_headers()
        self.wfile.write(data)
    def end_headers(self):
        self.send_header('Cache-Control','private, no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; media-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        super().end_headers()
    def route(self):
        srv=self.server;route=urlsplit(self.path).path
        if self.headers.get('Host')!=srv.local or not route.startswith(srv.prefix):return None
        srv.last=time.monotonic()
        return route[len(srv.prefix):]
    def do_POST(self):
        if self.route()!='api' or self.headers.get('Origin')!='http://'+self.server.local or self.headers.get_content_type()!='application/json':
            return self.send_error(403)
        try:
            n=int(self.headers.get('Content-Length',-1))
            if not 0<n<=65536:raise ValueError('请求过长')
            data=json.loads(self.rfile.read(n));result=action(data);self.reply(result)
        except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):pass
        except Exception as ex:self.reply(dict(error=str(ex)[:350] or '任务忙，请稍后重试'),status=400)
    def do_GET(self):
        url=self.route()
        try:
            if url in ('','review'):
                return self.reply((APP/('library.html' if not url else 'review.html')).read_bytes(),'text/html; charset=utf-8')
            if url and url.startswith('media/'):
                d=job(url[6:]);info=read(d/'source.json');p=Path(info['source'])
                if p.suffix.lower() not in ('.mp4','.mkv','.mov','.m4v','.webm') or statkey(p)!=info['signature']:return self.send_error(404)
                if not d.name.startswith('local-') and p not in [d/'video.mp4',BASE/'cache'/d.name/'video.mp4']:return self.send_error(403)
                with p.open('rb') as f:
                    touch(d);size=p.stat().st_size;a=0;b=size-1;hdr=self.headers.get('Range')
                    if hdr:
                        mat=re.fullmatch(r'bytes=(\d*)-(\d*)',hdr.strip())
                        if not mat:return self.send_error(416)
                        a=int(mat[1]) if mat[1] else max(0,size-int(mat[2] or 0))
                        if mat[2] and mat[1]:b=min(b,int(mat[2]))
                        if not 0<=a<=b:return self.send_error(416)
                    self.send_response(206 if hdr else 200);self.send_header('Accept-Ranges','bytes')
                    if hdr:self.send_header('Content-Range',f'bytes {a}-{b}/{size}')
                    self.send_header('Content-Type',mimetypes.guess_type(str(p))[0] or 'video/mp4')
                    self.send_header('Content-Length',str(b-a+1));self.end_headers()
                    f.seek(a);remaining=b-a+1
                    while remaining:
                        block=f.read(min(remaining,262144))
                        if not block:break
                        self.wfile.write(block);remaining-=len(block)
                return
            self.send_error(404)
        except (ConnectionResetError,BrokenPipeError,ConnectionAbortedError):pass
        except (OSError,ValueError,KeyError):self.send_error(404)
def serve(show=True):
    maintain()
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as srv:
        srv.local='127.0.0.1:'+str(srv.server_port);srv.prefix='/'+secrets.token_urlsafe(24)+'/'
        addr='http://'+srv.local+srv.prefix
        if show:webbrowser.open(addr)
        elif sys.stdout:print(addr,flush=True)
        srv.timeout=30;srv.last=time.monotonic()
        while time.monotonic()-srv.last<10800:srv.handle_request()
