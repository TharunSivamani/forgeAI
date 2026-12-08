"""CLI recording harness: drives the real forgeai in a pty, renders frames, guards against leaks."""
import os, pathlib, re, shutil, subprocess, time
import pexpect, pyte
from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageDraw, ImageFont
SP="/path/to/scratch"; ROOT="/path/to/forgeAI"
PROJECT="/Users/Shared/demo-shop"; COLS,ROWS=110,34
FORBID=re.compile(os.environ.get("DEMO_FORBID","a^"),re.I)  # words that must never appear on screen; set DEMO_FORBID="word1|word2|..."
def dotenv():
    out={}
    for line in open(f"{ROOT}/.env"):
        line=line.strip()
        if line and not line.startswith("#") and "=" in line:
            k,v=line.split("=",1); out[k.strip()]=v.strip().strip('"').strip("'")
    return out
CFG='/Users/Shared/demo-forgeai-cfg'; HOME='/Users/Shared/demo-forgeai-home'
class Rec:
    def __init__(self,home=None):
        home=HOME; shutil.rmtree(home,ignore_errors=True); shutil.rmtree(CFG,ignore_errors=True); shutil.copytree(f'{SP}/ui_cfg',CFG)
        pathlib.Path(CFG,'llm','active.json').write_text('{"profile": "gpt-6-luna"}')
        env=dict(os.environ,**dotenv(),FORGE_HOME=home,FORGEAI_CONFIG=CFG,TERM="xterm-256color",PYTHONPATH=ROOT,USER="demo",LOGNAME="demo",LANG="en_US.UTF-8",SANDBOX_BACKEND="local")
        self.screen=pyte.Screen(COLS,ROWS); self.stream=pyte.Stream(self.screen)
        self.c=pexpect.spawn(f"{ROOT}/.venv/bin/forgeai",[],cwd=PROJECT,env=env,dimensions=(ROWS,COLS),encoding="utf-8",timeout=5)
        self.frames=[]; self.caption=""; self.T0=time.time(); self.leaks=[]
    def snap(self):
        s=self.screen
        return (self.caption,tuple(tuple((ch.data,ch.fg,ch.bg,ch.bold,ch.reverse) for ch in (s.buffer[y][x] for x in range(COLS))) for y in range(ROWS)),(s.cursor.x,s.cursor.y,s.cursor.hidden))
    def text(self): return "\n".join("".join(ch.data for ch in (self.screen.buffer[y][x] for x in range(COLS))) for y in range(ROWS))
    def pump(self,t=0.3):
        end=time.time()+t
        while time.time()<end:
            try:
                d=self.c.read_nonblocking(65536,timeout=0.05); self.stream.feed(d)
                if "\x1b[6n" in d: self.c.send(f"\x1b[{self.screen.cursor.y+1};{self.screen.cursor.x+1}R")
            except pexpect.TIMEOUT: pass
            except pexpect.EOF: break
            s=self.snap()
            if not self.frames or self.frames[-1][0]!=s:
                self.frames.append([s,time.time()-self.T0,0.0])
                m=FORBID.search(self.text())
                if m:
                    line=[l for l in self.text().split('\n') if FORBID.search(l)][0].strip()
                    self.leaks.append((round(time.time()-self.T0,1),m.group(0),line[:110]))
    def hold(self,sec): self.pump(0.1); self.frames[-1][2]+=sec
    def cap(self,t): self.caption=t; self.pump(0.05)
    def count(self,s): return self.text().count(s)
    def wait_for(self,s,start=0,n=150):
        for _ in range(n*5):
            self.pump(0.2)
            if self.text().count(s)>start: return True
        return False
    def type_(self,s,delay=0.045):
        for ch in s: self.c.send(ch); self.pump(delay)
    def key(self,k): self.c.send(k); self.pump(0.25)
    def send_line(self,s,hold_after=0.5): self.type_(s); self.hold(hold_after); self.key("\r")
    def wait_done(self,before,n=150):
        return self.wait_for("Done in",start=before,n=n) or self.wait_for("Stopped after",start=0,n=1)
    def render(self,out,fps_cap=0.45):
        PAL={"default":None,"black":"#1c2128","red":"#ff6b6b","green":"#7ee787","brown":"#e3b341","blue":"#79c0ff","magenta":"#d2a8ff","cyan":"#56d4dd","white":"#e6edf3","brightblack":"#8b949e","brightred":"#ff8f8f","brightgreen":"#9be9a8","brightbrown":"#f2cc60","brightblue":"#a5d6ff","brightmagenta":"#e2c5ff","brightcyan":"#8be9f0","brightwhite":"#ffffff"}
        BG="#0d1117"; FG="#c9d1d9"
        def col(v,d):
            if v=="default": return d
            if v in PAL: return PAL[v] or d
            if len(v)==6:
                try: int(v,16); return "#"+v
                except ValueError: pass
            return d
        FS=18; M="/System/Library/Fonts/Menlo.ttc"
        main=ImageFont.truetype(M,FS); bold=ImageFont.truetype(M,FS,index=1); cm=TTCollection(M).fonts[0].getBestCmap()
        fall=[ImageFont.truetype("/System/Library/Fonts/Apple Symbols.ttf",FS),ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Unicode.ttf",FS)]
        fcm=[TTFont("/System/Library/Fonts/Apple Symbols.ttf").getBestCmap(),TTFont("/System/Library/Fonts/Supplemental/Arial Unicode.ttf").getBestCmap()]
        SUB={'⏺':'●','⎿':'└'}
        cw=main.getlength("M"); lh=int(FS*1.25); PADX,PADY,CAPH=24,16,56
        Wd=int(COLS*cw+2*PADX)//2*2; Ht=int(ROWS*lh+2*PADY+CAPH)//2*2
        def ff(ch,b):
            if ord(ch) in cm: return bold if b else main
            for f,m in zip(fall,fcm):
                if ord(ch) in m: return f
            return main
        fdir=pathlib.Path(SP)/"cli_frames"; shutil.rmtree(fdir,ignore_errors=True); fdir.mkdir()
        lines=[]
        for i,(sn,t,extra) in enumerate(self.frames):
            cp,rows,(cx,cy,hid)=sn; im=Image.new("RGB",(Wd,Ht),BG); d=ImageDraw.Draw(im)
            if cp:
                d.rounded_rectangle((PADX,10,Wd-PADX,10+CAPH-14),radius=10,fill="#161b22",outline="#e8844a")
                d.text((PADX+16,10+(CAPH-14)/2),cp,font=bold,fill="#ffffff",anchor="lm")
            y0=CAPH+PADY
            for y,row in enumerate(rows):
                for x,(g,fg,bg,b,rev) in enumerate(row):
                    f=col(fg,FG); k=col(bg,BG)
                    if rev: f,k=k,f
                    if k!=BG: d.rectangle((PADX+x*cw,y0+y*lh,PADX+(x+1)*cw,y0+(y+1)*lh),fill=k)
                    g=SUB.get(g,g)
                    if g.strip(): d.text((PADX+x*cw,y0+y*lh),g,font=ff(g,b),fill=f)
            if not hid and cy<ROWS: d.rectangle((PADX+cx*cw,y0+cy*lh+lh-3,PADX+(cx+1)*cw,y0+(cy+1)*lh),fill="#e8844a")
            p=fdir/f"f{i:05d}.png"; im.save(p)
            nxt=self.frames[i+1][1] if i+1<len(self.frames) else t+1
            lines.append(f"file '{p}'\nduration {max(min(nxt-t,fps_cap)+extra,0.04):.3f}")
        lines.append(f"file '{fdir}/f{len(self.frames)-1:05d}.png'")
        (pathlib.Path(SP)/"cli_concat.txt").write_text("\n".join(lines))
        subprocess.run(["ffmpeg","-y","-loglevel","error","-f","concat","-safe","0","-i",f"{SP}/cli_concat.txt","-vf","fps=30,format=yuv420p","-c:v","libx264","-crf","20","-movflags","+faststart",out],check=True)
