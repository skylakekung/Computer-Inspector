"""Focus mode on a real KDE wayland session: windows of other programs are minimized for some seconds and come back.
systemd-run --user --pipe --wait -q -p WorkingDirectory=$PWD python3 tests/kde_focus_test.py"""
import json, os, signal, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab, until, BUILD
from gi.repository import Gio, GLib
# what kwin itself says, through a script of the test's own
bus = Gio.bus_get_sync(Gio.BusType.SESSION); got = {}
bus.register_object("/T", Gio.DBusNodeInfo.new_for_xml('<node><interface name="ci.T"><method name="W"><arg type="s" direction="in"/></method></interface></node>').interfaces[0], lambda c, s, p, i, m, a, inv: (got.update(w=json.loads(a.unpack()[0])), inv.return_value(None)), None, None)
threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
def kw(path, iface, m, sig=None, *a):
    try: return bus.call_sync("org.kde.KWin", path, iface, m, GLib.Variant(sig, a) if sig else None, None, 0, 4000, None).unpack()
    except GLib.Error as e: return e.message
look = [0]
def kwin(do=""):
    look[0] += 1; k = look[0]; f = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False); un = lambda n: kw("/Scripting", "org.kde.kwin.Scripting", "unloadScript", "(s)", f"ci-test-look{n}")
    f.write("var l = workspace.windowList().filter(function (w) { return w.normalWindow || w.dialog; }); function of(a) { return l.filter(function (w) { return w.desktopFileName == a || w.caption == a; }); }\n" + do + f'\ncallDBus("{bus.get_unique_name()}", "/T", "ci.T", "W", JSON.stringify([{k}, l.map(function (w) {{ return [w.caption, w.minimized, w.desktopFileName, w.pid]; }})]));'); f.close()
    here = lambda: got.get("w", [0])[0] == k
    for t in range(6):                       # its number can be that of another script: again, with the next one
        n = kw("/Scripting", "org.kde.kwin.Scripting", "loadScript", "(ss)", f.name, f"ci-test-look{t}")[0]; kw(f"/Scripting/Script{n}", "org.kde.kwin.Script", "run")
        if until(here, .5): break
    [un(n) for n in range(t + 1)]; os.unlink(f.name); return got["w"][1] if here() else []
away = lambda t: next((w[1] for w in kwin() if w[0] == t), None)
loaded = lambda: kw("/Scripting", "org.kde.kwin.Scripting", "isScriptLoaded", "(s)", "computer-inspector-focus") == (True,)
WIN = '''
import gi, sys
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
def go(a):
    w = Gtk.ApplicationWindow(application=a, title=sys.argv[1], default_width=500, default_height=300); w.set_child(Gtk.Label(label=sys.argv[1])); w.present()
    if len(sys.argv) > 3: d = Gtk.Window(transient_for=w, title=sys.argv[3], modal=True, default_width=300, default_height=100); d.present()
a = Gtk.Application(application_id=sys.argv[2]); a.connect("activate", go); a.run([])
'''
ul = lambda n: kw("/Scripting", "org.kde.kwin.Scripting", "unloadScript", "(s)", n)
L = Lab("kfocus"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join})); procs = []; alog = lambda: open(L.tmp + "/a.log", errors="replace").read()
def agent():
    p = subprocess.Popen([os.path.join(BUILD, "agent"), "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", "PC", "--key-file", L.tmp + "/agent.key", "--no-autostart", "--no-web-setup"], stdout=open(L.tmp + "/a.log", "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL); L.procs.append(p); return p
def window(title, app, *more, **env): p = subprocess.Popen([sys.executable, "-c", WIN, title, app, *more], env={**os.environ, "GDK_BACKEND": "wayland", **env}, stderr=subprocess.DEVNULL); procs.append(p); return p
before = kwin(); print("       windows before:", len(before), "minimized:", sum(w[1] for w in before))
try:
    P = agent(); L.check("the agent joins", until(lambda: L.machine("PC"), 15)); time.sleep(1); L.check("it can hide windows", (L.machine("PC") or {}).get("focus") in ("", True, None) and "cannot" not in json.dumps(L.machine("PC").get("focus")), L.machine("PC").get("focus")); L.check("no script yet", not loaded())
    window("CI allowed", "ci.test.allowed"); window("CI other", "ci.test.other", "CI question"); window("CI x11", "ci.test.xeleven", GDK_BACKEND="x11")
    L.check("four test windows", until(lambda: {"CI allowed", "CI other", "CI question", "CI x11"} <= {w[0] for w in kwin()}, 10), kwin())
    r = L.call("/focus", {"id": "", "name": "test", "kind": "pc", "target": "PC", "apps": ["ci.test.allowed"], "sites": [], "mins": 5}); fid = (r[1] or {}).get("id"); print("      ", r)
    # kwin gives the next script the number of ci-b
    open(L.tmp + "/x.js", "w").write("var x = 1;"); ld = lambda n: kw("/Scripting", "org.kde.kwin.Scripting", "loadScript", "(ss)", L.tmp + "/x.js", n)[0]
    a, b = ld("ci-a"), ld("ci-b"); ul("ci-a"); c = ld("ci-c"); ul("ci-c"); print("       numbers of kwin's scripts:", a, b, c); L.check("the clash is there", b == c)
    r = L.call("/focus/run", {"id": fid, "on": True, "mins": 5}); t = time.time(); L.check("focus mode starts", r[0] == 200, r)
    L.check("others are minimized", until(lambda: away("CI other") and away("CI question") and away("CI x11"), 6), kwin()); print(f"       after {time.time() - t:.1f} s"); L.check("the allowed one stays", away("CI allowed") is False)
    kwin('of("CI other").forEach(function (w) { w.minimized = false; });'); time.sleep(.1); t = time.time(); L.check("opened again by the student: minimized again", until(lambda: away("CI other"), 4)); print(f"       within {time.time() - t:.1f} s")
    p = window("CI new", "ci.test.fresh"); L.check("a program started meanwhile too", until(lambda: away("CI new"), 8)); L.check("the panel and the desktop are left", "plasmashell" not in alog(), alog()[-300:])
    r = L.call("/focus/run", {"id": fid, "on": False}); L.check("the end: all are back", until(lambda: not any(away(x) for x in ("CI other", "CI question", "CI x11", "CI new")), 6), kwin())
    own = [w for w in kwin() if not w[0].startswith("CI ")]; L.check("the windows from before are as they were", sorted(w[1] for w in own) == sorted(w[1] for w in before), (before, own)); L.check("the script is taken out", until(lambda: not loaded(), 9)); L.check("the agent runs", P.poll() is None)
    L.call("/focus/run", {"id": fid, "on": True, "mins": 5}); L.check("a second time", until(lambda: away("CI other"), 6)); P.terminate(); P.wait(10); L.check("the agent stopped: they are back, the script is out", until(lambda: not away("CI other") and not away("CI x11"), 4) and not loaded())
finally:
    for p in L.procs:
        if p.poll() is None and p is not L.srv: p.terminate()
    for p in procs: p.terminate()
    time.sleep(1); ul("ci-b"); print("       windows after:", len(kwin()))
    print("agent:", *[l for l in alog().splitlines() if "ocus" in l][:14], sep="\n   ")
L.end()
