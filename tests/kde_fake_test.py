"""KDE's lock and focus mode against stand-ins for kwin, its lock screen and logind, on a bus of their own. Linux with node and PyGObject.
dbus-run-session -- python3 tests/kde_fake_test.py <focus driver> <agent>      (g++ -std=c++17 tests/kde/focus_driver.cpp agent/focus_kwin.cpp $(pkg-config --cflags --libs gio-2.0) -pthread)"""
import json, os, signal, subprocess, sys, threading, time
from gi.repository import Gio, GLib
HERE = os.path.dirname(os.path.abspath(__file__)); DRV, AGENT = sys.argv[1:3]; bad = 0; os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
def check(what, ok, more=""): global bad; bad += not ok; print(("ok    " if ok else "WRONG ") + what + (f"  [{more}]" if more != "" and not ok else ""), flush=True)
def until(f, s=5):
    end = time.time() + s
    while time.time() < end:
        if f(): return True
        time.sleep(.02)
    return False
conn = lambda: Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
def own(c, name, on=True): c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName" if on else "ReleaseName", GLib.Variant("(su)", (name, 4)) if on else GLib.Variant("(s)", (name,)), None, 0, 2000, None)
def serve(c, path, xml, f):
    for i in Gio.DBusNodeInfo.new_for_xml(f"<node>{xml}</node>").interfaces: c.register_object(path, i, lambda c, who, p, i, m, a, inv: inv.return_value(f(m, a.unpack())), None, None)
m = lambda n, i="", o="": f'<method name="{n}">' + "".join(f'<arg type="{t}" direction="in"/>' for t in i) + "".join(f'<arg type="{t}" direction="out"/>' for t in o) + "</method>"
class KWin:
    def __init__(self, plasma="6", clash=0):
        self.c, self.node, self.log, self.mins, self.text, self.failed, self.plasma, self.calls, self.clash, self.names = conn(), None, [], {}, None, 0, plasma, [], clash, {}
        serve(self.c, "/Scripting", '<interface name="org.kde.kwin.Scripting">' + m("isScriptLoaded", "s", "b") + m("loadScript", "ss", "i") + m("unloadScript", "s", "b") + "</interface>", self.scripting)
        for k in range(6): serve(self.c, f"/Scripting/Script{k}" if plasma == "6" else f"/{k}", '<interface name="org.kde.kwin.Script">' + m("run") + "</interface>", lambda n, a, k=k: self.run(k))
        own(self.c, "org.kde.KWin")
    def scripting(self, n, a):
        self.log.append(n)
        if n == "isScriptLoaded": return GLib.Variant("(b)", (self.text is not None,))
        if n == "loadScript":
            if a[1] in self.names: return GLib.Variant("(i)", (-1,))
            self.path = a[0]; self.names[a[1]] = len(self.names); self.text = open(a[0]).read(); return GLib.Variant("(i)", (self.names[a[1]],))
        had = self.names.pop(a[0], None) is not None
        if not self.names: self.text = None; self.kill()
        return GLib.Variant("(b)", (had,))
    def run(self, k):
        if k < self.clash: return None           # the number of somebody else's script
        self.node = subprocess.Popen(["node", HERE + "/kde/fake_kwin.js", self.path, self.plasma], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True); threading.Thread(target=self.read, args=(self.node,), daemon=True).start()
    def tell(self, o, node=None):
        try: p = node or self.node; p.stdin.write(json.dumps(o) + "\n"); p.stdin.flush()
        except (OSError, ValueError, AttributeError): pass
    def read(self, node):
        for l in node.stdout:
            d = json.loads(l)
            if "min" in d: self.mins[d["min"]] = d["on"]
            else:
                name, path, iface, meth, arg = d["call"]; self.calls.append(name)
                def done(c, r, node=node):
                    try: self.tell({"reply": c.call_finish(r).unpack()[0]}, node)
                    except GLib.Error as e: self.failed += 1; self.err = e.message
                self.c.call(name, path, iface, meth, GLib.Variant("(s)", (arg,)), None, 0, 25000, None, done)
    def kill(self):
        if self.node: self.node.kill(); self.node.wait(); self.node = None
    def crash(self): self.kill(); self.text = None; self.names = {}; own(self.c, "org.kde.KWin", False); self.c.close_sync(None)
threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
def driver():
    p = subprocess.Popen([DRV], env=dict(os.environ, XDG_CURRENT_DESKTOP="KDE", WAYLAND_DISPLAY="wayland-9"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True); p.first = p.stdout.readline().strip(); return p
def do(p, s): p.stdin.write(s + "\n"); p.stdin.flush(); return p.stdout.readline().strip()[2:]
ids = lambda s: [x.split(",")[0][8] for x in s.split(";") if x]
U = lambda n: f"{{0000000{n}-aaaa-bbbb-cccc-000000000000}}"
p = driver(); check("no kwin: not offered", p.first == "none"); p.stdin.close(); p.wait(5)
for plasma in ("6", "5"):
    K = KWin(plasma); p = driver(); check(f"plasma {plasma}: offered", p.first == "here"); check("no script while nobody asks", "loadScript" not in K.log)
    w = do(p, "list"); check("the windows, without panels", ids(w) == ["1", "2", "4", "5"], w); check("with program and names", w.startswith(U(1) + ",101,game,org.test.game;"), w); check("the script's file is gone", not os.path.exists(K.path))
    do(p, "hide " + U(1)); check("hidden", K.mins.get(U(1)) is True and ids(do(p, "list")) == ["2", "4", "5"]); K.tell({"back": U(1)}); time.sleep(.1); check("brought back by the student: seen", "1" in ids(do(p, "list")))
    do(p, "hide " + U(1)); do(p, "hide " + U(2)); do(p, "hide " + U(4)); check("one that cannot be minimized stays", ids(do(p, "list")) == ["4", "5"]); do(p, "show " + U(2)); do(p, "show " + U(1)); check("both back", ids(do(p, "list")) == ["1", "2", "4", "5"])
    t = time.time(); [do(p, "list") for _ in range(50)]; print(f"       {(time.time() - t) * 20:.1f} ms for one look")
    if plasma == "5": p.stdin.close(); p.wait(5); check("the agent ends: the script is taken out", K.text is None); K.crash(); break
    try: conn().call_sync(K.calls[0], "/ComputerInspector/Focus", "org.computerinspector.Focus", "Look", GLib.Variant("(s)", ("[]",)), None, 0, 2000, None); r = "answered"
    except GLib.Error as e: r = e.message
    check("another program is refused", "not for you" in r, r); check("and changes nothing", len(ids(do(p, "list"))) == 4)
    check("nobody asks for a while: the script is taken out", until(lambda: K.text is None, 9)); check("asked again: loaded again", len(ids(do(p, "list"))) == 4)
    K.crash(); check("kwin gone: no windows, no hang", do(p, "list") == ""); K = KWin(); check("kwin back: works again", len(ids(do(p, "list"))) == 4)
    p.send_signal(signal.SIGKILL); p.wait(); check("the agent killed: the script's call fails and it stays silent", until(lambda: K.failed == 1, 3)); p = driver(); check("the next agent takes its place", len(ids(do(p, "list"))) == 4); p.stdin.close(); p.wait(5); K.crash()
K = KWin(clash=2); p = driver(); check("two numbers taken by other scripts: works all the same", len(ids(do(p, "list"))) == 4); check("in the third try", len(K.names) == 3, K.names); p.stdin.close(); p.wait(5); check("all taken out", not K.names); K.crash()
# ---- the lock
S = {"on": False, "works": True, "locks": 0, "opens": 0, "hint": False}
def saver(n, a):
    if n == "Lock": S["locks"] += 1; S["works"] and threading.Timer(.3, lambda: S.update(on=True)).start(); return None
    return GLib.Variant("(b)", (S["on"],)) if n == "GetActive" else GLib.Variant("(b)", (False,))
def login(n, a):
    if n == "Unlock": S["opens"] += 1; S["on"] = False
    return None
c = conn(); serve(c, "/ScreenSaver", '<interface name="org.freedesktop.ScreenSaver">' + m("Lock") + m("GetActive", "", "b") + m("SetActive", "b", "b") + "</interface>", saver); own(c, "org.freedesktop.ScreenSaver")
serve(c, "/org/freedesktop/login1/session/auto", '<interface name="org.freedesktop.login1.Session">' + m("Unlock") + "</interface>", login); own(c, "org.freedesktop.login1")
def lock():
    p = subprocess.Popen([AGENT, "--lock-window", "words"], env=dict(os.environ, XDG_CURRENT_DESKTOP="KDE", WAYLAND_DISPLAY="wayland-9", XDG_SESSION_TYPE="wayland"), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True); t = time.time(); p.first = p.stdout.readline().strip(); p.took = time.time() - t; return p
p = lock(); check("kde locks", p.first == "ok" and S["on"], p.first); print(f"       after {p.took:.1f} s")
for k in (1, 2): S["on"] = False; t = time.time(); check(f"the student signs in ({k}): locked again", until(lambda: S["on"], 3)); print(f"       after {time.time() - t:.1f} s")
time.sleep(.5); n = S["locks"]; time.sleep(1); check("locked once is enough", S["locks"] == n); p.stdin.close(); p.wait(5); check("the teacher unlocks", not S["on"] and S["opens"] == 1); time.sleep(.6); check("and it stays open", not S["on"])
S["on"] = True; n = S["opens"]; p = lock(); p.stdin.close(); p.wait(5); check("the student's own lock is left", p.first == "ok" and S["on"] and S["opens"] == n); S["on"] = False
p = lock(); p.terminate(); p.wait(5); check("ended politely: unlocked", not S["on"]); S["works"] = False; p = lock(); check("kde does not lock: said so in time", p.first.startswith("no kde did not lock") and p.took < 3, (p.first, p.took)); p.wait(5)
print("all good" if not bad else f"{bad} wrong"); sys.exit(bad > 0)
