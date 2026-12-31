"""Drawing on a real GNOME (or KDE) wayland session: the lines are over a full-screen wayland window, the mouse goes through
them, and they follow a turned and a zoomed monitor. Turns this screen and puts it back (normal, 100 %). The first time somebody must press Share.
systemd-run --user --pipe --wait -q -p WorkingDirectory=$PWD python3 tests/gnome_draw_test.py"""
import ast, json, os, struct, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab, until, BUILD; from ciproto import WS
import numpy as np
WIN = ast.literal_eval("'''" + open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "portal_real.py")).read().split("WIN = '''")[1].split("'''")[0] + "'''")
KEEP = os.path.expanduser("~/.cache/ci-draw-test"); os.makedirs(KEEP, exist_ok=True); GN = "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "")
L = Lab("gdraw"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join})); os.path.exists(KEEP + "/agent.key") and os.remove(KEEP + "/agent.key")
P = subprocess.Popen([os.path.join(BUILD, "agent"), "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", "PC", "--key-file", KEEP + "/agent.key", "--no-autostart",
    "--no-web-setup"], stdout=open(L.tmp + "/a.log", "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL); L.procs.append(P); alog = lambda: open(L.tmp + "/a.log", errors="replace").read()
run = lambda *a: subprocess.run(a, capture_output=True, text=True, timeout=15)
def turned(t="normal", z="1"):
    if not GN:
        o = next(x for x in json.loads(run("kscreen-doctor", "-j").stdout)["outputs"] if x.get("enabled")); run("kscreen-doctor", f"output.{o['name']}.rotation." + ("right" if t == "90" else "none"), f"output.{o['name']}.scale.{z}"); return
    name = next(l.split("Monitor ")[1].split()[0] for l in run("gdctl", "show").stdout.splitlines() if "Monitor " in l)
    r = run("gdctl", "set", "--logical-monitor", "--primary", "--monitor", name, "--transform", t, "--scale", z); r.returncode and print("gdctl:", (r.stderr or r.stdout)[-200:])
W, did = None, False
try:
    L.check("it offers drawing", until(lambda: (L.machine("PC") or {}).get("draw"), 15)); t = time.time()
    while time.time() - t < 90 and "[share]" not in alog(): L.call("/thumbs", {"ids": ["PC"]}); time.sleep(.3)
    if "the desktop shares" not in alog(): L.check("the screen is shared", False, alog()[-300:]); raise SystemExit
    print(f"       shared after {time.time() - t:.1f} s")
    v = WS("127.0.0.1", L.http, "/remote?id=PC", L.pin, headers=f"Cookie: {L.admin}\r\nOrigin: https://127.0.0.1:{L.http}\r\n"); v.binary = True
    lk, raw, bl, buf, c, st = threading.Lock(), v._send, threading.Lock(), [], [0, 0, 0], []
    def one(o, d):
        with lk: raw(o, d)
    v._send = one; put = lambda **m: v.send(json.dumps(m))
    def read():
        while True:
            try: d = v.recv(1)
            except (OSError, ValueError): return
            if isinstance(d, str): st.append(json.loads(d)); continue
            if not d: continue
            _, fl, w, h, seq = struct.unpack(">BBHHI", d[:10])
            with bl:
                if fl & 1: buf.clear()
                buf.append(d[10:]); c[:] = [c[0] + 1, w, h]
            try: put(type="ack", seq=seq)
            except OSError: return
    threading.Thread(target=read, daemon=True).start(); L.check("the view starts", until(lambda: c[0] > 2, 10), st)
    def frame(name):
        time.sleep(.9)
        with bl: data, w, h = b"".join(buf), c[1], c[2]
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "h264", "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], input=data, capture_output=True).stdout[-w * h * 3:]
        f = np.frombuffer(r, np.uint8).reshape(h, w, 3); from PIL import Image; Image.fromarray(f).save(f"{KEEP}/{name}.png"); return f
    def at(f, x, y): h, w = f.shape[:2]; X, Y = int(x * w / 10000), int(y * h / 10000); return [int(a) for a in f[max(0, Y - 1):Y + 2, max(0, X - 1):X + 2].reshape(-1, 3).mean(0)]
    red = lambda p: p[0] > 150 and p[1] < 110 and p[2] < 110
    blue = lambda p: p[2] > 130 and p[0] < 110
    log = L.tmp + "/w"; W = subprocess.Popen([sys.executable, "-c", WIN, log], env=dict(os.environ, GDK_BACKEND="wayland"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); ev = lambda: [json.loads(x) for x in open(log)] if os.path.exists(log) else []
    L.check("a full-screen wayland window", until(lambda: any(e[0] == "size" for e in ev()), 8), ev())
    put(type="draw", op="s", id=1, c="ff0000", w=12); put(type="draw", op="p", id=1, p=[2000, 3000, 8000, 3000]); put(type="draw", op="p", id=1, p=[8000, 8000])
    f = frame("lines"); pts = [(3000, 3000), (7000, 3000), (8000, 6000)]; L.check("the lines are over it, in place", all(red(at(f, *p)) for p in pts), ([at(f, *p) for p in pts], [x for x in st if x.get("state") == "draw"]))
    L.check("nothing else is covered", not red(at(f, 5000, 6500)) and abs(int(f[int(.65 * len(f)), 100].mean()) - int(f[int(.6 * len(f)), 100].mean())) < 12)
    put(type="ctl", on=True); time.sleep(.5); n = len(ev())
    for x, y in ((5000, 3000), (8000, 6000), (4000, 7000)): put(type="in", e=[["m", int(x * 6.5535), int(y * 6.5535)]]); time.sleep(.2); put(type="in", e=[["b", 0, 1], ["b", 0, 0]]); time.sleep(.3)
    if "mouse and keyboard" not in alog(): L.check("only viewing was allowed: the teacher is told", any(x.get("state") == "control" and x.get("why") == "view only" and not x["on"] for x in st), st[-4:])
    else: b = [e for e in ev()[n:] if e[0] == "b"]; L.check("clicks on the lines reach the window below", len(b) == 3, ev()[n:]); put(type="in", e=[["k", 30, 1], ["k", 30, 0]]); time.sleep(.3); L.check("the keyboard stays with it", any(e[:2] == ["k", "a"] for e in ev()[n:]))
    put(type="draw", op="s", id=2, c="0000ff", w=12); put(type="draw", op="p", id=2, p=[1000, 9000, 6000, 9000]); f = frame("two"); L.check("a second line", blue(at(f, 3000, 9000)) and red(at(f, 3000, 3000)), (at(f, 3000, 9000), at(f, 3000, 3000)))
    put(type="draw", op="u", id=2); f = frame("undo"); L.check("undo takes only that", not blue(at(f, 3000, 9000)) and red(at(f, 3000, 3000)))
    if True:
        did = True
        for what, a in (("turned right", ("90",)), ("zoomed to 125 %", ("normal", "1.25"))):
            turned(*a); time.sleep(3); f = frame(what.replace(" ", "-").replace("%", "")); L.check(f"{what}: the lines follow", all(red(at(f, *p)) for p in pts), (f.shape, [at(f, *p) for p in pts]))
        turned(); did = False; time.sleep(2.5)
    put(type="draw", op="c"); f = frame("clear"); L.check("clear takes all", not any(red(at(f, *p)) for p in pts)); put(type="draw", op="s", id=9, c="ff0000", w=12); put(type="draw", op="p", id=9, p=[2000, 3000, 8000, 3000]); f = frame("again"); L.check("a new line after that", red(at(f, 3000, 3000)) and not red(at(f, 8000, 6000)))
    put(type="draw", op="s", id=3, c="ff0000", w=12); put(type="draw", op="p", id=3, p=[2000, 3000, 8000, 3000]); time.sleep(.6); L.check("the drawing window runs", "--draw-window" in run("pgrep", "-af", "draw-window").stdout); v.s.close(); L.check("the view ends: the lines go", until(lambda: "agent --draw-window" not in run("pgrep", "-af", "agent --draw-window").stdout, 6)); L.check("the agent still runs", P.poll() is None)
finally:
    did and turned()
    if W: W.terminate()
    P.terminate(); print("agent:", *[l for l in alog().splitlines() if "[remote]" in l or "[share]" in l][-8:], sep="\n   ")
L.end()
