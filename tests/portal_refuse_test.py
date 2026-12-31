"""A desktop portal that refuses: the agent must accept it, not ask again for the small pictures, and ask once more for the
full view. dbus-run-session -- python3 tests/portal_refuse_test.py, in a KDE or GNOME wayland session"""
import json, os, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lab import Lab, until, BUILD; from ciproto import WS
import gi; from gi.repository import Gio, GLib
XML = "<node>" + "".join(f'<interface name="org.freedesktop.portal.{n}"><property name="version" type="u" access="read"/>{p}<method name="CreateSession"><arg type="a{{sv}}" direction="in"/><arg type="o" direction="out"/></method>{m}</interface>' for n, p, m in (
    ("ScreenCast", '<property name="AvailableSourceTypes" type="u" access="read"/><property name="AvailableCursorModes" type="u" access="read"/>', '<method name="SelectSources"><arg type="o" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>'),
    ("RemoteDesktop", '<property name="AvailableDeviceTypes" type="u" access="read"/>', '<method name="SelectDevices"><arg type="o" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method><method name="Start"><arg type="o" direction="in"/><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>'))) + "</node>"
starts, seen = [], []
def call(c, who, path, iface, name, args, inv):
    a = args.unpack(); opt = a[-1]; me = who[1:].replace(".", "_"); req = f"/org/freedesktop/portal/desktop/request/{me}/{opt['handle_token']}"; seen.append((name, opt)); inv.return_value(GLib.Variant("(o)", (req,)))
    code, res = 0, {}
    if name == "CreateSession": res = {"session_handle": GLib.Variant("s", f"/org/freedesktop/portal/desktop/session/{me}/{opt['session_handle_token']}")}
    if name == "Start": starts.append(time.time()); code = 1
    GLib.timeout_add(150 if name == "Start" else 5, lambda: c.emit_signal(who, req, "org.freedesktop.portal.Request", "Response", GLib.Variant("(ua{sv})", (code, res))) and False)
def serve():
    c = Gio.bus_get_sync(Gio.BusType.SESSION); n = Gio.DBusNodeInfo.new_for_xml(XML)
    for i in n.interfaces: c.register_object("/org/freedesktop/portal/desktop", i, call, lambda c, s, p, i, k: GLib.Variant("u", {"version": 2 if "Remote" in i else 5, "AvailableSourceTypes": 7, "AvailableCursorModes": 7, "AvailableDeviceTypes": 7}[k]), None)
    Gio.bus_own_name_on_connection(c, "org.freedesktop.portal.Desktop", Gio.BusNameOwnerFlags.NONE, None, None); GLib.MainLoop().run()
threading.Thread(target=serve, daemon=True).start(); time.sleep(.5)
L = Lab("refuse"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join})); env = dict(os.environ)       # the same desktop as this stand-in, or the agent starts it again (portal_stale_test.py)
P = subprocess.Popen([os.path.join(BUILD, "agent"), "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", "PC", "--key-file", L.tmp + "/agent.key", "--no-autostart", "--no-web-setup"], env=env, stdout=open(L.tmp + "/a.log", "a"), stderr=subprocess.STDOUT); L.procs.append(P)
L.check("the agent offers the view", until(lambda: L.machine("PC") and L.machine("PC").get("remote"), 15)); lg = lambda: open(L.tmp + "/a.log").read(); thumb = lambda: L.call("/thumbs", {"ids": ["PC"]})
until(lambda: thumb() and "[share]" in lg(), 10); L.check("the refusal is understood", "the student did not allow it" in lg(), lg()[-300:]); L.check("asked once", len(starts) == 1, len(starts))
o = dict((n, x) for n, x in seen); L.check("asks for monitors, keyboard and pointer, to be remembered", o["SelectSources"].get("types") == 1 and o["SelectSources"].get("multiple") and o["SelectDevices"].get("types") == 3 and o["SelectDevices"].get("persist_mode") == 2, seen)
t = time.time()
while time.time() - t < 8: thumb(); time.sleep(.4)
L.check("the small pictures do not ask again", len(starts) == 1, len(starts)); L.call("/thumb?id=PC"); L.check("no picture", L.raw[:2] != b"\xff\xd8")
def view():
    w = WS("127.0.0.1", L.http, "/remote?id=PC", L.pin, headers=f"Cookie: {L.admin}\r\nOrigin: https://127.0.0.1:{L.http}\r\n"); end = time.time() + 8
    try:
        while time.time() < end:
            m = w.recv(1)
            if isinstance(m, str) and json.loads(m).get("state") in ("on", "failed"): return json.loads(m)
    except (OSError, ValueError): pass
    finally: w.s.close()
x = view(); L.check("the full view asks once more, and the teacher is told why not", len(starts) == 2 and x and x["state"] == "failed" and "did not allow" in x.get("why", ""), (len(starts), x)); L.check("the agent still runs", P.poll() is None); L.end()
