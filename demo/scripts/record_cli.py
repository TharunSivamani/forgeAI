import sys
from h_cli import *
OUT=sys.argv[1] if len(sys.argv)>1 else f"{SP}/cli_dry.mp4"
shutil.rmtree(PROJECT,ignore_errors=True); shutil.copytree("/Users/Shared/.demo-shop-pristine",PROJECT)
r=Rec(f"{SP}/cli_home"); Q="Run this"
def wait_prompt(before,limit=150):
    for _ in range(limit*2):
        r.pump(0.5)
        if r.count("Run this")>before and "up/down" in r.text(): return True
    return False
def wait_idle(before,limit=150):
    for _ in range(limit*2):
        r.pump(0.5)
        if r.count("Done in")>before: return True
    return False
try:
    r.pump(4.5)
    r.cap("ForgeAI CLI: chat + tools in your terminal"); r.hold(2.4)
    r.cap("Type / for commands, with live suggestions"); r.type_("/prof",0.14); r.pump(0.6); print("suggestions shown:", "Switch LLM profile" in r.text()); r.hold(2.0)
    for _ in range(5): r.key("\x7f")
    r.cap("Ask in plain language"); done=r.count("Done in"); asks=r.count("Run this")
    r.send_line("Run the tests with python -m unittest and fix the failing one.",0.6)
    ok=wait_prompt(asks); r.hold(2.6)
    r.cap("Edits ask first, with a diff"); r.hold(2.4)
    r.key("\r"); r.pump(1.2); wait_idle(done); r.cap("Tests pass: fixed"); r.hold(2.6)
    r.cap("/last shows the full tool output"); r.send_line("/last",0.4); r.pump(1.2); r.hold(2.4)
    done=r.count("Done in"); asks=r.count("Run this")
    r.cap("Deny anything you do not want"); r.send_line("Overwrite README.md with just the title: # Demo Shop",0.5)
    wait_prompt(asks); r.hold(2.4); r.key("\x1b[B"); r.hold(0.6); r.key("\x1b[B"); r.hold(0.8); r.key("\r"); r.pump(1.0); wait_idle(done); r.hold(2.4)
    r.cap("Switch models any time"); r.send_line("/model",0.4); r.pump(2.0); r.hold(1.0); r.type_("luna",0.18); r.hold(2.2); r.key("\x1b"); r.pump(0.8)
    r.cap("Exit prints how to resume"); r.send_line("/exit",0.4); r.pump(2.0); r.hold(3.5)
finally:
    res={"cart_fixed":"percent / 100" in pathlib.Path(PROJECT,"shop/cart.py").read_text(),"readme_untouched":pathlib.Path(PROJECT,"README.md").read_text()==pathlib.Path("/Users/Shared/.demo-shop-pristine/README.md").read_text()}
    print(res,"| leaks:",r.leaks[:5])
r.render(OUT,fps_cap=0.1)
d=float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",OUT],capture_output=True,text=True).stdout)
print("duration",round(d,1),"frames",len(r.frames))
