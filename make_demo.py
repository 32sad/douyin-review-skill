"""Create demo.mp4 (3s, 1280x720, 30fps) for the Jingdu 2.0 Windows release.
Only the original calibration drawing is included. No user footage or network.
Usage: python make_demo.py demo.mp4 [path/to/ffmpeg.exe]
"""
from pathlib import Path
import math
import os
import sys
import subprocess
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W,H=1280,720
INK='#112A37'
PAPER='#fff3d9'
RED='#df4029'
TEAL='#14657b'
FONTROOT=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
fontfile=next((FONTROOT/f for f in ['Source Han Serif SC Heavy (TrueType).ttf','simsun.ttc','msyhbd.ttc'] if (FONTROOT/f).is_file()),'simsun.ttc')


def motion(i):
    # Ease in, reach 160% and 230px, then give a small amount back.
    x=min(1,max(0,(i-8)/18))
    k=1-(1-x)**3*(3*x+1)
    y=min(1,max(0,(i-26)/10))
    return k-.067*y*y*(3-2*y)


def sky():
    x,y=np.meshgrid(np.arange(W)/W,np.arange(H)/H)
    r=np.random.default_rng(42)
    drift=.08*np.sin(8*x+3*y)+.09*np.sin(15*y-3*x)+.06*np.cos(22*x+18*y)
    pigment=(.2+.4*np.sin(3*y)+drift).clip(0,1)
    rgb=np.array([6,33,50])+pigment[...,None]*np.array([18,83,97])
    rgb+=r.normal(0,3,(H,W,1))
    surface=Image.fromarray(rgb.clip(0,255).astype('uint8'))
    d=ImageDraw.Draw(surface,'RGBA')
    for j in range(43):
        path=[(i,428+j*11+45*math.cos(i/184+j*.064)+28*math.sin(i/71+j*.13)+22*math.cos(i/55-j*.15)) for i in range(0,W+4,3)]
        d.line(path,fill=(159,227,217,55 if j%5 else 120),width=1 if j%5 else 2)
    for cx,cy,sz in [(108,137,7),(214,341,5),(1111,169,11),(1048,300,5),(1157,368,6),(115,266,3),(228,94,3)]:
        d.polygon([(cx,cy-sz*2),(cx+sz*.34,cy-sz*.3),(cx+sz*1.5,cy),(cx+sz*.34,cy+sz*.3),(cx,cy+sz*2),(cx-sz*.34,cy+sz*.3),(cx-sz*1.5,cy),(cx-sz*.34,cy-sz*.3)],fill=(255,231,176,235))
    for rad in (360,378,410):
        d.ellipse((640-rad,350-rad,640+rad,350+rad),outline=(255,247,207,42),width=1)
    for ang in range(0,360,3):
        x,y=math.sin(math.radians(ang)),math.cos(math.radians(ang))
        d.line((640+x*380,350+y*380,640+x*(394 if ang%15 else 408),350+y*(394 if ang%15 else 408)),fill=(214,243,240,83),width=1)
    shadow=Image.new('RGBA',(W,H))
    ImageDraw.Draw(shadow).rounded_rectangle((313,124,988,652),24,fill=(0,14,27,140))
    surface.paste((0,16,31),(0,0,W,H),shadow.filter(ImageFilter.GaussianBlur(24)).getchannel('A'))
    d.rounded_rectangle((312,104,968,616),radius=19,fill=PAPER)
    d.rounded_rectangle((328,120,952,600),radius=10,outline='#D6BA8B',width=2)
    d.line((366,194,590,194),fill='#D6BA8B',width=2)
    d.line((690,194,914,194),fill='#D6BA8B',width=2)
    d.ellipse((621,168,659,206),fill=RED)
    for v in range(3):
        d.line([(598+i,195+v*6+3*math.cos(i/6+v*.4)) for i in range(85)],fill=TEAL,width=3)
    for x in range(448,833,24):
        d.line((x,520,x,525+(4 if (x-448)%96==0 else 0)),fill='#ba987c',width=2)
    d.rounded_rectangle((448,494,832,500),radius=3,fill='#d0cbb8')
    return surface


@lru_cache(100)
def type_layer(size):
    f=ImageFont.truetype(str(fontfile),size*2)
    a,b,c,d=f.getbbox('起航')
    layer=Image.new('RGBA',(c-a+8,d-b+8))
    ImageDraw.Draw(layer).text((4-a,4-b),'起航',font=f,fill=INK)
    return layer.resize((layer.width//2,layer.height//2),Image.Resampling.LANCZOS)


def paint(back,i):
    k=motion(i)
    im=back.copy()
    title=type_layer(round(118*(1+.60*k)))
    im.paste(title,(640-title.width//2,331-title.height//2),title)
    x=round(523+230*k)
    d=ImageDraw.Draw(im)
    d.rounded_rectangle((448,494,x,500),radius=3,fill=TEAL)
    # The slider is a handmade origami boat with a pennant.
    d.polygon([(x-31,476),(x+29,476),(x+17,494),(x-16,494)],fill=TEAL)
    d.polygon([(x+2,440),(x-19,474),(x+15,474)],fill=RED)
    d.polygon([(x+2,440),(x-4,474),(x+15,474)],fill='#ed7951')
    d.line((x+2,438,x+2,422),fill=INK,width=3)
    d.polygon([(x+4,421),(x+26,428),(x+4,435)],fill=RED)
    d.ellipse((x-9,488,x+9,506),fill=RED,outline=PAPER,width=2)
    return im


def main(dest,ffmpeg):
    back=sky()
    proc=subprocess.Popen([ffmpeg,'-hide_banner','-loglevel','error','-n','-f','rawvideo','-s','1280x720','-pix_fmt','rgb24','-framerate','30','-i','pipe:0','-an','-c:v','libx264','-crf','14','-preset','fast','-threads','4','-pix_fmt','yuv420p','-movflags','+faststart',dest],stdin=subprocess.PIPE)
    with proc.stdin:
        for i in range(90):
            proc.stdin.write(paint(back,i).tobytes())
    if proc.wait():
        raise RuntimeError('FFmpeg render failed')


if __name__=='__main__':
    main(sys.argv[1] if len(sys.argv)>1 else 'demo.mp4',sys.argv[2] if len(sys.argv)>2 else 'ffmpeg')
