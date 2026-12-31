"""A sharing service left over from another desktop: the agent has it started again, then the student is asked. A bus of its own, so the
real service is not touched. In a GNOME or KDE wayland session: dbus-run-session -- python3 tests/portal_stale_test.py"""
import json, os, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gi.repository import Gio, GLib
A = '<arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>'; O = '<arg type="o" direction="in"/>'
XML = "<node>" + "".join(f'<interface name="org.freedesktop.portal.{n}"><property name="version" type="u" access="read"/>{p}<method name="CreateSession">{A}{m}</interface>' for n, p, m in (
    ("ScreenCast", '<property name="AvailableSourceTypes" type="u" access="read"/><property name="AvailableCursorModes" type="u" access="read"/>', f'<method name="SelectSources">{O}{A}'),
    ("RemoteDesktop", '<property name="AvailableDeviceTypes" type="u" access="read"/>', f'<method name="SelectDevices">{O}{A}<method name="Start">{O}<arg type="s" direction="in"/>{A}'))) + "</node>"
def portal(kind, log):
    """kind: right (the student refuses), refuses (CreateSession fails, as seen on GNOME with KDE's), empty (offers no screens)"""
    def call(c, who, path, iface, name, args, inv):
        opt = args.unpack()[-1]; me = who[1:].replace(".", "_"); req = f"/org/freedesktop/portal/desktop/request/{me}/{opt['handle_token']}"; print(name, file=open(log, "a")); inv.return_value(GLib.Variant("(o)", (req,)))
        code = 2 if kind != "right" else 1 if name == "Start" else 0; res = {"session_handle": GLib.Variant("s", f"/org/freedesktop/portal/desktop/session/{me}/{opt['session_handle_token']}")} if name == "CreateSession" and not code else {}
        GLib.timeout_add(20, lambda: c.emit_signal(who, req, "org.freedesktop.portal.Request", "Response", GLib.Variant("(ua{sv})", (code, res))) and False)
    c = Gio.bus_get_sync(Gio.BusType.SESSION); n = 0 if kind == "empty" else 7
    for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces: c.register_object("/org/freedesktop/portal/desktop", i, call, lambda c, s, p, i, k: GLib.Variant("u", {"version": 2, "AvailableSourceTypes": n, "AvailableCursorModes": n, "AvailableDeviceTypes": n}[k]), None)
    Gio.bus_own_name_on_connection(c, "org.freedesktop.portal.Desktop", Gio.BusNameOwnerFlags.NONE, None, None); GLib.MainLoop().run()
if sys.argv[1:2] == ["portal"]: portal(*sys.argv[2:4])
from lab import Lab, until, BUILD
L = Lab("stale"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join})); HERE = os.environ.get("XDG_CURRENT_DESKTOP") or "GNOME"; OTHER = "KDE" if HERE != "KDE" else "GNOME"
now, asked, after = [None], [], [("right", HERE)]; clog = L.tmp + "/calls"; calls = lambda: open(clog).read().split() if os.path.exists(clog) else []
def start(kind, desk):
    if now[0]: now[0].terminate(); now[0].wait()
    if kind: now[0] = subprocess.Popen([sys.executable, os.path.abspath(__file__), "portal", kind, clog], env=dict(os.environ, XDG_CURRENT_DESKTOP=desk)); L.procs.append(now[0])
def restart(c, who, path, iface, name, args, inv):
    asked.append(args.unpack())
    if not after[0]: return inv.return_dbus_error("org.freedesktop.systemd1.NoSuchUnit", "not found")
    start(*after[0]); inv.return_value(GLib.Variant("(o)", ("/job/1",)))
b = Gio.bus_get_sync(Gio.BusType.SESSION); b.register_object("/org/freedesktop/systemd1", Gio.DBusNodeInfo.new_for_xml('<node><interface name="org.freedesktop.systemd1.Manager"><method name="RestartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method></interface></node>').interfaces[0], restart, None, None)
Gio.bus_own_name_on_connection(b, "org.freedesktop.systemd1", Gio.BusNameOwnerFlags.NONE, None, None); threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
def case(title, first, then, want, times, late=None):
    asked.clear(); after[0] = then; open(clog, "w").close(); start(*first); time.sleep(.6); f = f"{L.tmp}/a{case.n}.log"; case.n += 1; print("       --", title)
    p = subprocess.Popen([os.path.join(BUILD, "agent"), "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", "PC", "--key-file", L.tmp + "/agent.key", "--no-autostart", "--no-web-setup"], env=dict(os.environ, XDG_CURRENT_DESKTOP=HERE), stdout=open(f, "w"), stderr=subprocess.STDOUT); L.procs.append(p)
    lg = lambda: open(f, errors="replace").read(); until(lambda: L.machine("PC") and L.machine("PC").get("status") != "offline" and "Signed in" in lg() or "Joined" in lg(), 15); end = time.time() + 14
    while time.time() < end and want not in lg():
        L.call("/thumbs", {"ids": ["PC"]}); time.sleep(.4)
        if late and time.time() > end - 11: start(*late); late = None
    L.check(want, want in lg(), [l for l in lg().splitlines() if "[s" in l]); L.check(f"started again {times} times", len(asked) == times and all(a == ("xdg-desktop-portal.service", "replace") for a in asked), asked); L.check("nothing about grim", "grim" not in lg()); p.terminate(); p.wait(10)
case.n = 0
case("refuses, as on the laptop", ("refuses", OTHER), ("right", HERE), "the student did not allow it", 1); L.check("the student was asked", calls().count("Start") == 1, calls())
case("offers nothing", ("empty", OTHER), ("right", "ubuntu:" + HERE), "the student did not allow it", 1)
case("the new one is wrong too: said, no endless restarts", ("refuses", OTHER), ("refuses", OTHER), f"still the one of {OTHER}: restart that computer", 1)
case("the right one that refuses is left alone", ("refuses", HERE), ("right", HERE), "refused to share the screen (CreateSession)", 0)
case("not ready at first: tried again later", ("empty", HERE), ("right", HERE), "the student did not allow it", 0, late=("right", HERE))
t = time.time(); case("it cannot be started again: tried as it is, at once", ("right", OTHER), None, "the student did not allow it", 1); print(f"       {time.time() - t:.1f} s")
L.end()
