import os
import json, pathlib, re, shutil, subprocess, sys, time
from playwright.sync_api import sync_playwright
SP="/path/to/scratch"; F="/path/to/forgeAI"
PROJECT=pathlib.Path("/Users/Shared/demo-shop")
EXE="~/Library/Caches/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-mac-arm64/chrome-headless-shell"
FORBID=re.compile(os.environ.get("DEMO_FORBID","a^"),re.I)  # words that must never appear on screen; set DEMO_FORBID="word1|word2|..."
OUT=sys.argv[1] if len(sys.argv)>1 else f"{SP}/web_dry.mp4"
vd=pathlib.Path(SP)/"webvid"; shutil.rmtree(vd,ignore_errors=True)
shutil.rmtree(PROJECT,ignore_errors=True); shutil.copytree("/Users/Shared/.demo-shop-pristine",PROJECT)
INIT="""
window.addEventListener('DOMContentLoaded',()=>{
 const c=document.createElement('div');c.id='fcur';
 c.style.cssText='position:fixed;z-index:99999;width:18px;height:18px;border-radius:50%;background:rgba(255,255,255,.85);border:2px solid #e8844a;pointer-events:none;left:-40px;top:-40px;transform:translate(-50%,-50%);box-shadow:0 0 0 4px rgba(232,132,74,.25)';
 document.body.appendChild(c);
 const cap=document.createElement('div');cap.id='fcap';
 cap.style.cssText='position:fixed;z-index:99998;right:14px;bottom:20px;width:262px;padding:10px 14px;border-radius:12px;line-height:1.35;background:rgba(10,14,20,.94);color:#fff;font:600 15px system-ui;border:1px solid #e8844a;display:none';
 document.body.appendChild(cap);
 window.addEventListener('mousemove',e=>{c.style.left=e.clientX+'px';c.style.top=e.clientY+'px'},true);
});
window.__cap=t=>{const c=document.getElementById('fcap');if(!c)return;c.textContent=t;c.style.display=t?'block':'none'};
"""
marks=[]; leaks=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=EXE)
    ctx=b.new_context(viewport={"width":1440,"height":900},record_video_dir=str(vd),record_video_size={"width":1440,"height":900})
    ctx.add_init_script(INIT); page=ctx.new_page(); T0=time.time(); now=lambda: time.time()-T0
    def scan():
        t=page.inner_text("body"); m=FORBID.search(t)
        if m: leaks.append((round(now(),1),m.group(0),t[max(0,m.start()-40):m.end()+40].replace("\n"," ")))
    def cap(t): page.evaluate("t=>window.__cap&&window.__cap(t)",t); scan()
    def move(loc,steps=25):
        bx=loc.bounding_box(); x,y=bx["x"]+bx["width"]/2,bx["y"]+bx["height"]/2; page.mouse.move(x,y,steps=steps); page.wait_for_timeout(350); return x,y
    def click(loc): x,y=move(loc); page.mouse.click(x,y); page.wait_for_timeout(300)
    box=lambda: page.get_by_label("Message")
    card=page.get_by_role("group",name="Approval needed",exact=False)
    def ask(text): click(box()); box().type(text,delay=38); page.wait_for_timeout(400); box().press("Enter")
    def wait_for(fn,speed,limit=90):
        s=now(); k=0
        for _ in range(limit*4):
            if fn(): break
            page.wait_for_timeout(250); k+=1
            if k%8==0: scan()
        marks.append((s,now(),speed))
    idle=lambda: page.get_by_role("button",name="Send").count()>0 and card.count()==0
    try:
        page.goto("http://127.0.0.1:3010/"); page.wait_for_timeout(2500)
        cap("ForgeAI: a chat workspace with tools, on your own project"); page.wait_for_timeout(2200)
        cap("Pick any model from the chip"); click(page.get_by_role("button",name=re.compile("GPT-6|Luna",re.I)).first); page.wait_for_timeout(2300); scan()
        page.keyboard.press("Escape"); page.wait_for_timeout(500)
        # chat example
        cap("Ask in plain language. It runs real tools"); ask("Run the tests with python -m unittest and fix the failing one.")
        wait_for(lambda: card.count()>0, 7); scan(); page.wait_for_timeout(2500)
        cap("Edits ask first, with a diff"); page.wait_for_timeout(2800)
        click(page.get_by_role("button",name="More ways to allow")); page.wait_for_timeout(1300)
        cap("Allow once, or for the whole chat"); click(page.get_by_role("menuitem",name="Allow for this chat"))
        wait_for(idle,5); page.wait_for_timeout(2200)
        cap("Tests run again: fixed"); page.wait_for_timeout(2600)
        # safety
        cap("Deny anything you do not want"); ask("Overwrite README.md with just the title: # Demo Shop")
        wait_for(lambda: card.count()>0, 7); page.wait_for_timeout(2200)
        click(page.get_by_role("button",name="Deny",exact=True)); wait_for(idle,5); page.wait_for_timeout(1800)
        cap("Or Stop a reply at any time"); ask("Create notes.md with a short todo list")
        wait_for(lambda: card.count()>0, 7); page.wait_for_timeout(1200)
        click(page.get_by_role("button",name="Stop generating")); page.wait_for_timeout(1800)
        cap("The next message starts clean"); ask("Reply with just the word: ready")
        wait_for(idle,5); page.wait_for_timeout(2200)
        # control
        cap("Switch the default profile from Settings"); click(page.get_by_text("⚙ Settings")); page.wait_for_timeout(1500); scan()
        click(page.get_by_role("menuitemradio",name=re.compile("gpt-4o"))); page.wait_for_timeout(1500)
        if page.get_by_role("menuitemradio").count()==0: click(page.get_by_text("⚙ Settings")); page.wait_for_timeout(900)
        click(page.get_by_role("menuitemradio",name=re.compile("gpt-6-luna"))); page.wait_for_timeout(1500); scan()
        cap("Every chat is kept in the sidebar"); click(page.locator("aside button.btn-forge")); page.wait_for_timeout(2500)
        cap("ForgeAI"); page.wait_for_timeout(1800)
        total=now()
        res={"cart_fixed":"percent / 100" in (PROJECT/"shop/cart.py").read_text(),"readme_untouched":(PROJECT/"README.md").read_text()==(pathlib.Path("/Users/Shared/.demo-shop-pristine")/"README.md").read_text(),"notes_absent":not (PROJECT/"notes.md").exists()}
        print(res)
    finally:
        try: page.screenshot(path=f"{SP}/rec_last.png")
        except Exception: pass
        vp=page.video.path(); ctx.close(); b.close()
shutil.copy(vp,f"{SP}/web_raw.webm"); json.dump({"total":total,"marks":marks},open(f"{SP}/web_marks.json","w"))
segs=[];t=0
for s,e,sp in sorted(marks):
    if e-s<1.0: continue
    if s>t: segs.append((t,s,1))
    segs.append((s,e,sp)); t=e
segs.append((t,total+0.5,1))
fc=";".join(f"[0:v]trim={s:.2f}:{e:.2f},setpts=(PTS-STARTPTS)/{sp}[v{i}]" for i,(s,e,sp) in enumerate(segs))+";"+"".join(f"[v{i}]" for i in range(len(segs)))+f"concat=n={len(segs)}:v=1:a=0,fps=30,format=yuv420p[out]"
subprocess.run(["ffmpeg","-y","-loglevel","error","-i",f"{SP}/web_raw.webm","-filter_complex",fc,"-map","[out]","-c:v","libx264","-crf","20","-movflags","+faststart",OUT],check=True)
dur=float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",OUT],capture_output=True,text=True).stdout)
print("duration",round(dur,1),"| leaks:",leaks[:5])
