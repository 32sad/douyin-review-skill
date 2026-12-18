"""Windows installer for the local video review Skill. No automatic MCP config changes."""
import sys, shutil, hashlib, os, subprocess, argparse, venv, json, urllib.request
from pathlib import Path

here=Path(__file__).resolve().parent
name='douyin-video-analysis'
base=Path(os.environ['LOCALAPPDATA'])/'DouyinReviewKit'
py=base/'.venv/Scripts/python.exe'
targets={'codex':Path.home()/'.codex/skills'/name,'antigravity':Path.home()/'.gemini/config/skills'/name}
def model():
    dest=base/'model'
    dest.mkdir(exist_ok=True)
    rev='536b0662742c02347bc0e980a01041f333bce120'
    hashes={'config.json':'b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828',
        'model.bin':'3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671',
        'tokenizer.json':'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab',
        'vocabulary.txt':'34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913'}
    for file,sha in hashes.items():
        def ok(p):
            with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==sha
        final=dest/file
        if final.exists() and ok(final):continue
        print('正在下载并校验',file,flush=True)
        tmp=dest/(file+'.part')
        with urllib.request.urlopen('https://huggingface.co/Systran/faster-whisper-small/resolve/'+rev+'/'+file,timeout=90) as src,tmp.open('wb') as out:
            shutil.copyfileobj(src,out)
        if not ok(tmp):raise ValueError('模型文件校验失败 '+file)
        tmp.replace(final)

def cmd(*args):
    subprocess.run([str(py),'-I',*map(str,args)],check=True,cwd=base)
def main():
    p=argparse.ArgumentParser()
    p.add_argument('client',choices=['codex','antigravity','both'])
    p.add_argument('--speech',action='store_true',help='安装本地语音转写与 OCR，额外下载识别模型')
    a=p.parse_args()
    if sys.version_info[:2]!=(3,11) or sys.maxsize<=2**32:sys.exit('请使用 64 位 Python 3.11')
    dirs=list(targets.values()) if a.client=='both' else [targets[a.client]]
    for dest in dirs:
        if dest.exists() and not (dest/'.douyin-review-kit').exists():sys.exit('已有同名 Skill，请先核对并备份，未覆盖 '+str(dest))
    if base.exists() and not (base/'.review-kit').exists():sys.exit('同名目录已存在，未覆盖 '+str(base))
    bins={}
    for exe in ('ffmpeg.exe','ffprobe.exe'):
        options=[here/'bin'/exe,base/'bin'/exe]
        if shutil.which(exe):options.append(Path(shutil.which(exe)))
        bins[exe]=next((v for v in options if v.is_file()),None)
        if not bins[exe]:sys.exit('请安装 FFmpeg 并将 ffmpeg.exe 和 ffprobe.exe 加入 PATH，或放进解压目录下的 bin 文件夹')
    base.mkdir(parents=True,exist_ok=True)
    (base/'.review-kit').touch()
    (base/'bin').mkdir(exist_ok=True)
    for exe,src in bins.items():
        dst=base/'bin'/exe
        if src.resolve()!=dst.resolve():shutil.copy2(src,dst)
        subprocess.run([str(dst),'-version'],stdout=subprocess.DEVNULL,check=True)
    if not py.exists():venv.create(base/'.venv',with_pip=True)
    cmd('-m','pip','install','--disable-pip-version-check','-r',here/'requirements.txt')
    if a.speech:
        cmd('-m','pip','install','--disable-pip-version-check','-r',here/'speech.txt')
        model()
    for src in (here/'src').iterdir():
        if src.is_file() and src.suffix in {'.py','.html','.json','.mjs'}:shutil.copy2(src,base/src.name)
    cmd(base/'dy.py','--help')
    cmd('-c',"import numpy, PIL, mcp.server.fastmcp, playwright.sync_api")
    for dest in dirs:
        dest.mkdir(exist_ok=True,parents=True)
        (dest/'.douyin-review-kit').touch()
        shutil.copytree(here/name,dest,dirs_exist_ok=True)
        print('Skill 已安装',dest)
    entry={'command':str(py),'args':['-I',str(base/'dy.py'),'mcp']}
    (base/'mcp-entry.json').write_text(json.dumps({'douyin_tools':entry},indent=2),encoding='utf8')
    print('新开对话使用 Skill。可选 MCP 配置片段保存在',base/'mcp-entry.json')
if __name__=='__main__':main()
