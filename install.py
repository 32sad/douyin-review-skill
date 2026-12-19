"""镜读 2.0 | Windows installer. No account access or automatic MCP config changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request
import venv

here = Path(__file__).resolve().parent
name = 'douyin-video-analysis'
base = Path(os.environ['LOCALAPPDATA']) / 'DouyinReviewKit'
py = base / '.venv/Scripts/python.exe'
targets = {'codex': Path.home()/'.codex/skills'/name,
           'antigravity': Path.home()/'.gemini/config/skills'/name}


def matches(path, expected):
    if not path.is_file():
        return False
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest() == expected


def fetch(entry):
    rel = entry['dest']
    path = (base / rel).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError('非法模型路径')
    digest = entry['sha256']
    if matches(path, digest):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    stock = here / 'offline' / rel
    part = path.with_suffix(path.suffix + '.part')
    print('下载并校验', rel, flush=True)
    for attempt in range(3):
        try:
            if matches(stock, digest):
                shutil.copyfile(stock, part)
            else:
                with urllib.request.urlopen(entry['source'], timeout=100) as src, part.open('wb') as out:
                    shutil.copyfileobj(src, out, 1024*1024)
            if not matches(part, digest):
                raise ValueError('SHA-256 校验失败')
            part.replace(path)
            return
        except (OSError, ValueError) as exc:
            part.unlink(missing_ok=True)
            print('模型读取失败', rel, type(exc).__name__, flush=True)
            if attempt == 2:
                raise RuntimeError(f'请检查网络，或按“安装与分享.md”将原模型放入 offline/{rel} 后重试。') from None
            time.sleep(2 + attempt * 2)


def run(*args):
    subprocess.run([str(py), '-X', 'utf8', '-I', *map(str,args)], check=True, cwd=base)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('client', choices=[*targets, 'both', 'standalone'])
    parser.add_argument('--speech', action='store_true', help='增装剧情研究、语音识别、声组和分离声轨')
    args = parser.parse_args()
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 11) or sys.maxsize <= 2**32:
        sys.exit('请用 Windows 64 位及 Python 3.11 x64')
    dirs = list(targets.values()) if args.client == 'both' else ([] if args.client == 'standalone' else [targets[args.client]])
    for dest in dirs:
        if dest.exists() and not (dest / '.douyin-review-kit').is_file():
            sys.exit(f'检测到其他来源同名 Skill，未覆盖。可选 4 仅安装工作台。{dest}')
    if base.exists() and not (base/'.review-kit').is_file():
        sys.exit('检测到其他来源同名目录，未覆盖 '+str(base))
    bins = {}
    for exe in ('ffmpeg.exe','ffprobe.exe'):
        options = [here/'bin'/exe, base/'bin'/exe]
        found = shutil.which(exe)
        if found:
            options.append(Path(found))
        bins[exe] = next((x for x in options if x.is_file()), None)
        if not bins[exe]:
            sys.exit('请将 ffmpeg.exe 和 ffprobe.exe 加入 PATH 或放入解压后的 bin 文件夹。')
    base.mkdir(parents=True, exist_ok=True)
    (base/'.review-kit').touch()
    (base/'bin').mkdir(exist_ok=True)
    for exe,src in bins.items():
        dst = base/'bin'/exe
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        subprocess.run([str(dst), '-version'], stdout=subprocess.DEVNULL, check=True)
    print('[1/4] 创建或复用专用 Python 环境', flush=True)
    if not py.exists():
        venv.create(base/'.venv', with_pip=True)
    print('[2/4] 安装依赖', flush=True)
    requirements = ['-r', here/'requirements.txt']
    if args.speech:
        requirements.extend(['-r', here/'speech.txt'])
    run('-m','pip','install','--disable-pip-version-check','--only-binary=:all:',*requirements)
    print('[3/4] 准备模型，已通过校验的文件会跳过', flush=True)
    for entry in json.loads((here/'models.json').read_bytes()):
        if args.speech or not entry['optional']:
            fetch(entry)
    print('[4/4] 安装并验证工作台', flush=True)
    studio = base/'studio2'
    studio.mkdir(exist_ok=True)
    for folder, dest in [('src',base),('studio2',studio)]:
        for src in (here/folder).iterdir():
            if src.is_file() and src.suffix in {'.py','.html','.json','.mjs'}:
                shutil.copy2(src, dest/src.name)
    shutil.copy2(here/'open-studio.cmd', base/'open-studio.cmd')
    run(base/'dy.py', '--help')
    run(studio/'studio.py', '--help')
    run('-c','import av, cv2, rapidocr_onnxruntime, onnxruntime, numpy, PIL, mcp.server.fastmcp, playwright.sync_api')
    if args.speech:
        run('-c','import faster_whisper, kaldi_native_fbank, opencc')
    for dest in dirs:
        dest.mkdir(exist_ok=True, parents=True)
        (dest/'.douyin-review-kit').touch()
        shutil.copytree(here/name, dest, dirs_exist_ok=True)
        print('已安装 Skill', dest)
    entries = {key:{'command':str(py), 'args':['-X','utf8','-I',str(file),'mcp']}
               for key,file in [('douyin_tools',base/'dy.py'),('douyin_studio',studio/'studio.py')]}
    (base/'mcp-entry.json').write_text(json.dumps(entries,indent=2),encoding='utf8')
    print('安装成功。双击解压目录下的 open-studio.cmd 打开镜读 2.0。')
    print('可选 MCP 配置片段',base/'mcp-entry.json')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('安装未完成。',str(exc)[:400],file=sys.stderr)
        sys.exit(1)
