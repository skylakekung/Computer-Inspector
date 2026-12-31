"""The agent on a real GNOME or KDE wayland session: the desktop's question, small pictures, a screenshot, the full view,
mouse, wheel and keyboard into a window of its own. Run on that computer, signed in. The first run needs somebody who
answers the question; `--again` expects that nobody is asked any more."""
import json, os, struct, subprocess, sys, threading, time, io
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ""))
from lab import Lab, until
from ciproto import WS
import numpy as np
from PIL import Image
KEEP = os.path.expanduser("~/.cache/ci-portal-test"); os.makedirs(KEEP, exist_ok=True)
for l in subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True).stdout.splitlines():
    k, _, v = l.partition("=")
    if k in ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"): os.environ[k] = v
WIN = '''
import gi, json, sys
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk, GLib
out = open(sys.argv[1], "w")
def say(*a): out.write(json.dumps(a) + "\\n"); out.flush()
def go(app):
    w = Gtk.ApplicationWindow(application=app, title="Computer Inspector test"); w.set_child(Gtk.Label(label="Computer Inspector test: please do not touch the mouse or keyboard"))
    m = Gtk.EventControllerMotion(); m.connect("motion", lambda c, x, y: say("m", x, y)); m.connect("enter", lambda c, x, y: say("m", x, y)); w.add_controller(m)
    k = Gtk.EventControllerKey(); k.connect("key-pressed", lambda c, v, code, st: (say("k", Gdk.keyval_name(v), code - 8), True)[1]); w.add_controller(k)
    g = Gtk.GestureClick(button=0); g.connect("pressed", lambda g, n, x, y: say("b", g.get_current_button(), x, y)); w.add_controller(g)
    s = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES); s.connect("scroll", lambda c, x, y: (say("w", x, y), True)[1]); w.add_controller(s)
    w.fullscreen(); w.present()
    GLib.timeout_add(1200, lambda: say("size", w.get_width(), w.get_height(), w.is_active()))
    GLib.timeout_add_seconds(25, app.quit)
a = Gtk.Application(application_id="ci.test.window"); a.connect("activate", go); a.run([])
'''
again = "--again" in sys.argv
if not again:
    for f in ("agent.key", "agent.key.screen"):
        if os.path.exists(f"{KEEP}/{f}"): os.remove(f"{KEEP}/{f}")
L = Lab("portal"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join})); os.path.exists(KEEP + "/agent.key") and os.remove(KEEP + "/agent.key")
AG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "build", "agent")
def agent(*more):
    p = subprocess.Popen([AG, "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", "KDE-PC", "--key-file", KEEP + "/agent.key",
        "--no-autostart", "--no-web-setup", *more], stdout=open(L.tmp + "/agent.log", "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL); L.procs.append(p); return p
P = agent(); alog = lambda: open(L.tmp + "/agent.log", errors="replace").read()
try:
    L.check("the agent joins", until(lambda: L.machine("KDE-PC"), 20)); m = L.machine("KDE-PC") or {}
    if not m: print(alog()[-800:]); raise SystemExit(1)
    L.check("it offers the full view and control", m.get("remote") and m.get("input"), {k: m.get(k) for k in ("remote", "input", "thumb")})
    # ---- the small picture, which brings the question
    t0 = time.time(); shared = False
    def jpg():
        L.call("/thumbs", {"ids": ["KDE-PC"]}); s, _ = L.call("/thumb?id=KDE-PC"); return L.raw if s == 200 and L.raw[:2] == b"\xff\xd8" else None
    print("waiting for the answer on this computer ...", flush=True)
    while time.time() - t0 < (12 if again else 110) and "the desktop shares this screen" not in alog():
        jpg(); time.sleep(1)
        if "[share]" in alog() and "shares this screen" not in alog(): break
    took = time.time() - t0; L.check("the screen is shared" + (" without asking" if again else ""), "the desktop shares this screen" in alog(), alog()[-600:])
    print(f"      after {took:.1f} s; " + " | ".join(l for l in alog().splitlines() if "[share]" in l), flush=True)
    pic = [None]
    def got(): pic[0] = jpg() or pic[0]; return pic[0]
    L.check("a small picture", until(got, 12)); im = Image.open(io.BytesIO(pic[0])) if pic[0] else None
    if im: im.save(KEEP + "/thumb.png"); print("      ", im.size, "spread of brightness", round(float(np.asarray(im.convert("L")).std()), 1))
    # ---- a screenshot
    s, r = L.call("/shot", {"id": "KDE-PC", "tell": False}); sid = r and r.get("id")
    ok = until(lambda: (L.call("/shot/get", {"id": sid, "got": []})[1] or {}).get("pcs", {}).get("KDE-PC", {}).get("st") in ("ok", "done", "bad", "fail", "failed") or (L.call("/shot/pic", {"id": sid, "pc": "KDE-PC"}) and L.raw[:2] == b"\xff\xd8"), 10); print("       state", (L.call("/shot/get", {"id": sid, "got": []})[1] or {}).get("pcs")); L.call("/shot/pic", {"id": sid, "pc": "KDE-PC"})
    shot = Image.open(io.BytesIO(L.raw)) if L.raw[:2] == b"\xff\xd8" else None; L.check("a screenshot in full size", shot is not None, L.raw[:80]); 
    if shot: shot.save(KEEP + "/shot.png"); print("      ", shot.size)
    # ---- the full view
    v = WS("127.0.0.1", L.http, "/remote?id=KDE-PC", L.pin, headers=f"Cookie: {L.admin}\r\nOrigin: https://127.0.0.1:{L.http}\r\n"); v.binary = True
    wl, raw = threading.Lock(), v._send
    def one(op, data):                       # two threads write to it
        with wl: raw(op, data)
    v._send = one
    st, buf, cnt, lk = [], [], [0, 0, 0], threading.Lock()
    def read():
        while True:
            try: d = v.recv(1)
            except TimeoutError: continue
            except (OSError, ValueError): return
            if isinstance(d, str): st.append(json.loads(d)); continue
            if not d: continue
            mg, fl, w, h, seq = struct.unpack(">BBHHI", d[:10])
            with lk:
                if fl & 1: buf.clear()
                buf.append(d[10:]); cnt[0] += 1; cnt[1], cnt[2] = w, h
            v.send(json.dumps({"type": "ack", "seq": seq}))
    threading.Thread(target=read, daemon=True).start()
    t0 = time.time(); L.check("the full view starts", until(lambda: cnt[0] > 0, 8), st); print(f"       first picture after {time.time() - t0:.2f} s, {cnt[1]}x{cnt[2]}, ", next((x.get("why") for x in st if x.get("state") == "on"), st))
    def frame():
        time.sleep(.6)
        with lk: data = b"".join(buf); w, h = cnt[1], cnt[2]
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "h264", "-i", "-", "-f", "rawvideo", "-pix_fmt", "gray", "-"], input=data, capture_output=True).stdout; n = w * h
        return np.frombuffer(r[-n:], np.uint8).reshape(h, w) if len(r) >= n else None
    f = frame(); L.check("it can be decoded", f is not None and f.size > 0)
    if f is not None and f.size:
        Image.fromarray(f).save(KEEP + "/view.png")
        if shot: a = np.asarray(shot.convert("L").resize((160, 90)), float); b = np.asarray(Image.fromarray(f).resize((160, 90)), float); c = float(np.corrcoef(a.ravel(), b.ravel())[0, 1]); L.check("it shows the same as the screenshot", c > .9, round(c, 3))
    # ---- mouse, wheel, keyboard into the window
    log = L.tmp + "/win"; W = subprocess.Popen([sys.executable, "-c", WIN, log], stdout=subprocess.DEVNULL, stderr=open(L.tmp + "/win.err", "w")); L.procs.append(W)
    ev = lambda: [json.loads(x) for x in open(log)] if os.path.exists(log) else []
    until(lambda: any(e[0] == "size" for e in ev()), 8); size = next((e for e in ev() if e[0] == "size"), None); L.check("the test window is up", size, open(L.tmp + "/win.err").read()[-300:])
    if size:
        print("       window", size[1:]); lw, lh = size[1], size[2]; put = lambda *e: v.send(json.dumps({"type": "in", "e": list(e)}))
        v.send(json.dumps({"type": "ctl", "on": True})); until(lambda: any(x.get("state") == "control" for x in st), 4); far = []
        for x, y in ((8000, 8000), (32768, 32768), (60000, 32000), (10000, 60000), (60000, 60000)):
            n = len(ev()); put(["m", x, y]); until(lambda: any(e[0] == "m" for e in ev()[n:]), 2); time.sleep(.1); mv = [e for e in ev()[n:] if e[0] == "m"]
            far.append((round(mv[-1][1] - x * lw / 65535, 1), round(mv[-1][2] - y * lh / 65535, 1)) if mv else None)
        L.check("the pointer lands where the teacher points (within 2)", all(f and abs(f[0]) <= 2 and abs(f[1]) <= 2 for f in far), far); print("       off by", far)
        lost = 0
        for i in range(40):
            n = len(ev()); put(["m", 4000 + 1400 * i, 60000 - 1300 * i]); lost += not until(lambda: any(e[0] == "m" for e in ev()[n:]), 1)
        L.check("40 moves, none lost", lost == 0, lost)
        n = len(ev()); [put(["b", b, d]) for b in (0, 2) for d in (1, 0)]; until(lambda: sum(e[0] == "b" for e in ev()[n:]) >= 2, 3); L.check("left and right click", [e[1] for e in ev()[n:] if e[0] == "b"] == [1, 3], ev()[n:])
        n = len(ev()); put(["w", 0, -120]); time.sleep(.5); put(["w", 0, 240]); time.sleep(.6); w = [e[1:] for e in ev()[n:] if e[0] == "w"]; L.check("wheel: one down, two up", w and sum(e[1] for e in w[:1]) > 0 and sum(e[1] for e in w) < 0, w); print("       ", w)
        n = len(ev()); [put(["k", k, d]) for k in (0x1E, 0x30, 0x02, 0xE048) for d in (1, 0)]; until(lambda: sum(e[0] == "k" for e in ev()[n:]) >= 4, 3); L.check("keys a, b, 1, up", [e[2] for e in ev()[n:] if e[0] == "k"] == [30, 48, 2, 103], ev()[n:]); print("       ", [e[1] for e in ev()[n:] if e[0] == "k"])
        n = len(ev())
        for i in range(60): put(["k", 0x1E + i % 9, 1], ["k", 0x1E + i % 9, 0]); time.sleep(.02)
        until(lambda: sum(e[0] == "k" for e in ev()[n:]) >= 60, 4); time.sleep(.8); ks = [e[2] for e in ev()[n:] if e[0] == "k"]; L.check("60 quick keys: all of them, in order, none stays down", ks == [30 + i % 9 for i in range(60)], (len(ks), ks[-12:]))
        n = len(ev()); [put(["b", 0, 1], ["b", 0, 0]) or time.sleep(.03) for i in range(30)]; time.sleep(.8); L.check("30 quick clicks", sum(e[0] == "b" for e in ev()[n:]) == 30, sum(e[0] == "b" for e in ev()[n:]))
        c0, t0 = cnt[0], time.time()
        for i in range(60): put(["m", 5000 + i * 900, 30000]); time.sleep(.033)
        print(f"       {(cnt[0] - c0) / (time.time() - t0):.0f} pictures a second while the pointer moves"); g = frame(); g is not None and Image.fromarray(g).save(KEEP + "/view2.png")
        W.terminate(); W.wait(5)
    if "--turn" in sys.argv:
        env = dict(os.environ, QT_QPA_PLATFORM="wayland"); gnome = "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", ""); run = lambda *a: subprocess.run(a, env=env, capture_output=True, text=True, timeout=15)
        if gnome:                            # until the next sign-in only
            name = next(l.split("Monitor ")[1].split()[0] for l in run("gdctl", "show").stdout.splitlines() if "Monitor " in l); zoom = 1
            def turned(how):
                t = {"rotation.right": "90", "rotation.left": "270", "rotation.inverted": "180"}.get(how, "normal"); r = run("gdctl", "set", "--logical-monitor", "--primary", "--monitor", name, "--transform", t, "--scale", "1.25" if how.startswith("scale") else "1"); r.returncode and print("       gdctl:", (r.stderr or r.stdout).strip()[-200:])
        else:
            o = next(x for x in json.loads(run("kscreen-doctor", "-j").stdout)["outputs"] if x.get("enabled")); name, zoom = o["name"], o.get("scale", 1)
            def turned(how): run("kscreen-doctor", *([f"output.{name}.rotation.none"] if how.startswith("scale") else []), f"output.{name}.{how}" if how != "back" else f"output.{name}.rotation.none", *([f"output.{name}.scale.{zoom}"] if how == "back" else []))
        print("monitor", name)
        put = lambda *e: v.send(json.dumps({"type": "in", "e": list(e)}))
        try:
            for what, up in (("rotation.right", 1), ("rotation.left", 1), ("rotation.inverted", 0), ("scale.1.25", 0)):
                turned(what); time.sleep(3); want = (1080, 1920) if up else (1920, 1080)
                ok = until(lambda: (cnt[1], cnt[2]) == want and st and any(x.get("state") for x in st), 8); L.check(f"{what}: the view has the new shape", ok, (cnt[1:], st[-2:]))
                log2 = L.tmp + "/win-" + what; W = subprocess.Popen([sys.executable, "-c", WIN, log2], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); L.procs.append(W)
                ev = lambda: [json.loads(x) for x in open(log2)] if os.path.exists(log2) else []
                until(lambda: any(e[0] == "size" for e in ev()), 8); size = next((e for e in ev() if e[0] == "size"), None); far = []
                if size:
                    lw, lh = size[1], size[2]
                    for x, y in ((8000, 9000), (32768, 32768), (60000, 32000), (10000, 60000)):
                        n = len(ev()); put(["m", x, y]); until(lambda: any(e[0] == "m" for e in ev()[n:]), 2); time.sleep(.1); mv = [e for e in ev()[n:] if e[0] == "m"]
                        far.append((round(mv[-1][1] - x * lw / 65535, 1), round(mv[-1][2] - y * lh / 65535, 1)) if mv else None)
                n = len(ev()); [put(["k", 0x1E, d]) for d in (1, 0)]; time.sleep(.8); ks = [e[1] for e in ev()[n:] if e[0] == "k"]; L.check(f"{what}: one key", ks == ["a"], ks)
                W.terminate(); W.wait(5); L.check(f"{what}: the pointer lands right", far and all(f and abs(f[0]) <= 2 and abs(f[1]) <= 2 for f in far), (size, far)); print("       window", size and size[1:], "off by", far)
                time.sleep(1); f = frame(); ref = f"{L.tmp}/ref.png"; gnome or (run("spectacle", "-b", "-n", "-f", "-o", ref), until(lambda: os.path.exists(ref), 5)); f is not None and f.size and Image.fromarray(f).save(f"{KEEP}/{what}.png")
                c = -1
                if f is not None and f.size and os.path.exists(ref):
                    q = (90, 160) if up else (160, 90); a = np.asarray(Image.open(ref).convert("L").resize(q), float); b = np.asarray(Image.fromarray(f).resize(q), float); c = float(np.corrcoef(a.ravel(), b.ravel())[0, 1]); Image.fromarray(f).save(f"{KEEP}/{what}.png")
                gnome or L.check(f"{what}: upright, the same as the desktop's own screenshot", c > .9, round(c, 3)); pic[0] = None; until(got, 8); im = pic[0]; im = im and Image.open(io.BytesIO(im)); L.check(f"{what}: the small picture too", im and (im.size[1] > im.size[0]) == bool(up), im and im.size)
        finally:
            turned("back"); time.sleep(1)
    v.s.close()
    if "--no" in sys.argv:                   # refuse once, then allow, without control
        P.terminate(); P.wait(10); mark = len(alog()); os.path.exists(KEEP + "/agent.key.screen") and os.rename(KEEP + "/agent.key.screen", KEEP + "/kept"); P = agent("--no-control"); time.sleep(2); until(lambda: L.machine("KDE-PC") and L.machine("KDE-PC").get("remote"), 15)
        new = lambda: alog()[mark:]
        asked = time.time(); jpg(); until(lambda: jpg() is None and "[share]" in new(), 45); print(f"       answered after {time.time() - asked:.1f} s"); L.check("refused: nobody is viewed", "did not allow" in new(), new()[-400:]); n = new().count("[share]")
        time.sleep(4); [jpg() for _ in range(3)]; time.sleep(2); L.check("the small pictures do not ask again", new().count("[share]") == n)
        def look():
            w = WS("127.0.0.1", L.http, "/remote?id=KDE-PC", L.pin, headers=f"Cookie: {L.admin}\r\nOrigin: https://127.0.0.1:{L.http}\r\n"); end = time.time() + 7
            try:
                while time.time() < end:
                    try: d = w.recv(1)
                    except TimeoutError: continue
                    if isinstance(d, str) and json.loads(d).get("state") in ("on", "failed", "refused"): return json.loads(d)
            except (OSError, ValueError): pass
            finally: w.s.close()
        x = look(); print("the window is up again: please press SHARE", flush=True); print("      ", x); L.check("the full view asks again and says so", x and "has been asked" in x.get("why", ""), x)
        until(lambda: "shares this screen" in new(), 45); L.check("shared without the mouse and keyboard", "shares this screen (1 monitor(s))" in new(), new()[-400:]); x = look(); L.check("then the view opens", x and x.get("state") == "on", x)
        os.path.exists(KEEP + "/kept") and os.rename(KEEP + "/kept", KEEP + "/agent.key.screen")
    L.check("the agent is still running", P.poll() is None); print("agent:", *[l for l in alog().splitlines() if l.startswith("[")][-14:], sep="\n   ")
finally:
    for p in L.procs:
        if p.poll() is None: p.terminate()
    L.end()
