"""A turned monitor on Hyprland (wlr-screencopy and the virtual pointer), nested in a window"""
import ast, io, json, os, struct, subprocess, sys, threading, time, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lab import Lab, until, BUILD; from ciproto import WS
import numpy as np; from PIL import Image
WIN = ast.literal_eval("'''" + open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "portal_real.py")).read().split("WIN = '''")[1].split("'''")[0] + "'''")
run = f"/run/user/{os.getuid()}"; before = set(glob.glob(run + "/wayland-*")); L = Lab("wlr"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join}))
def test(turn):
    conf = L.tmp + f"/h{turn}.conf"; open(conf, "w").write(f"monitor=,1000x600@60,0x0,1,transform,{turn}\nmisc {{\n disable_hyprland_logo = false\n}}\nanimations {{\n enabled = false\n}}\n")
    env = dict(os.environ, WAYLAND_DISPLAY=os.environ.get("WAYLAND_DISPLAY", "wayland-1"), XDG_RUNTIME_DIR=run); env.pop("HYPRLAND_INSTANCE_SIGNATURE", None); had = set(glob.glob(run + "/wayland-*"))
    H = subprocess.Popen(["Hyprland", "-c", conf], env=env, stdout=open(L.tmp + f"/h{turn}.log", "w"), stderr=subprocess.STDOUT); L.procs.append(H)
    new = lambda: [x for x in glob.glob(run + "/wayland-*") if x not in had and not x.endswith(".lock")]
    if not until(new, 10): L.check(f"transform {turn}: hyprland starts", False, open(L.tmp + f"/h{turn}.log").read()[-400:]); return
    time.sleep(1.5); sig = max(glob.glob(run + "/hypr/*/"), key=os.path.getmtime).rstrip("/").split("/")[-1]; he = dict(env, HYPRLAND_INSTANCE_SIGNATURE=sig)
    hc = lambda *a: subprocess.run(["hyprctl", *a], env=he, capture_output=True, text=True).stdout.strip(); mon = json.loads(hc("monitors", "-j"))[0]
    if mon["transform"] != turn:
        r1 = hc("keyword", "monitor", f"{mon['name']},preferred,0x0,1,transform,{turn}"); time.sleep(.7)
        if json.loads(hc("monitors", "-j"))[0]["transform"] != turn: print("      ", r1[:120], "|", hc("eval", f"hl.monitor({{output='{mon['name']}', mode='preferred', position='0x0', scale=1, transform={turn}}})")[:160]); time.sleep(.7)
    mon = json.loads(hc("monitors", "-j"))[0]; L.check(f"transform {turn}: hyprland turned its monitor", mon["transform"] == turn, mon["transform"])
    e = dict(env, WAYLAND_DISPLAY=os.path.basename(new()[0]), XDG_CURRENT_DESKTOP="Hyprland", GDK_BACKEND="wayland"); i = f"HYP{turn}"
    P = subprocess.Popen([os.path.join(BUILD, "agent"), "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", i, "--key-file", L.tmp + f"/k{turn}", "--no-autostart", "--no-web-setup"], env=e, stdout=open(L.tmp + f"/a{turn}.log", "w"), stderr=subprocess.STDOUT); L.procs.append(P)
    until(lambda: L.machine(i) and L.machine(i).get("remote"), 12); v = WS("127.0.0.1", L.http, "/remote?id=" + i, L.pin, headers=f"Cookie: {L.admin}\r\nOrigin: https://127.0.0.1:{L.http}\r\n"); v.binary = True
    lk, raw = threading.Lock(), v._send
    def one(o, d):
        with lk: raw(o, d)
    v._send = one; buf, c = [], [0, 0, 0]
    def read():
        while True:
            try: d = v.recv(1)
            except (OSError, ValueError): return
            if not d or isinstance(d, str): continue
            _, fl, w, h, seq = struct.unpack(">BBHHI", d[:10])
            if fl & 1: buf.clear()
            buf.append(d[10:]); c[:] = [c[0] + 1, w, h]
            try: v.send(json.dumps({"type": "ack", "seq": seq}))
            except OSError: return
    threading.Thread(target=read, daemon=True).start(); until(lambda: c[0] > 3, 8); log = L.tmp + f"/w{turn}"
    W = subprocess.Popen([sys.executable, "-c", WIN, log], env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); L.procs.append(W); ev = lambda: [json.loads(x) for x in open(log)] if os.path.exists(log) else []
    until(lambda: any(x[0] == "size" for x in ev()), 8); size = next((x for x in ev() if x[0] == "size"), None); time.sleep(.5); far = []
    w, h = c[1:]; r = subprocess.run(["ffmpeg", "-v", "error", "-f", "h264", "-i", "-", "-f", "rawvideo", "-pix_fmt", "gray", "-"], input=b"".join(buf), capture_output=True).stdout[-w * h:]
    ref = subprocess.run(["grim", "-t", "png", "-"], env=e, capture_output=True).stdout; cc = -1
    if len(r) == w * h and w and ref:
        f = Image.fromarray(np.frombuffer(r, np.uint8).reshape(h, w)); g = Image.open(io.BytesIO(ref)).convert("L"); L.check(f"transform {turn}: same shape as grim", abs(g.size[0] - w) < 2 and abs(g.size[1] - h) < 2, (g.size, (w, h))); q = (w // 4, h // 4)
        cc = float(np.corrcoef(np.asarray(f.resize(q), float).ravel(), np.asarray(g.resize(q), float).ravel())[0, 1])
    if len(r) == w * h and w and ref:
        F, G = np.asarray(f), np.asarray(g); best = []
        for k in range(4):
            for m in (0, 1):
                A = np.rot90(F[:, ::-1] if m else F, k)
                if abs(A.shape[0] - G.shape[0]) < 2 and abs(A.shape[1] - G.shape[1]) < 2: q2 = (G.shape[1] // 4, G.shape[0] // 4); best.append((round(float(np.corrcoef(np.asarray(Image.fromarray(np.ascontiguousarray(A)).resize(q2), float).ravel(), np.asarray(g.resize(q2), float).ravel())[0, 1]), 3), f"mirror {m} then {k} quarter turns ccw"))
        print("       ours becomes grim's by", sorted(best)[-2:])
    L.check(f"transform {turn}: the same picture as grim", cc > .9, round(cc, 3))
    if size:
        v.send(json.dumps({"type": "ctl", "on": True})); time.sleep(.5)
        for x, y in ((8000, 9000), (32768, 32768), (10000, 60000), (60000, 50000)):
            n = len(ev()); v.send(json.dumps({"type": "in", "e": [["m", x, y]]})); until(lambda: any(a[0] == "m" for a in ev()[n:]), 1); time.sleep(.1); m = [a for a in ev()[n:] if a[0] == "m"]; far.append((round(m[-1][1] - x * size[1] / 65535, 1), round(m[-1][2] - y * size[2] / 65535, 1)) if m else None)
    L.check(f"transform {turn}: the pointer lands right", far and all(a and abs(a[0]) <= 2 and abs(a[1]) <= 2 for a in far), (size, far)); print("      ", c[1:], size and size[1:], far)
    for p in (W, P, H): p.terminate()
    for p in (W, P, H):
        try: p.wait(5)
        except subprocess.TimeoutExpired: p.kill()
for t in (1, 3, 6, 5): test(t)
L.end()
