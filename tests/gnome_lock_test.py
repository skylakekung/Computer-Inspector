"""The classroom lock on a real GNOME or KDE session: locks this screen several times and opens it again.
systemd-run --user --pipe --wait -q -p WorkingDirectory=$PWD python3 tests/gnome_lock_test.py   (not from ssh directly: logind would mean the ssh session)
Without GDM it only checks that the refusal says so."""
import json, os, signal, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab, until, BUILD
sh = lambda *a: subprocess.run(a, capture_output=True, text=True, timeout=10).stdout.strip()
SES = next(x for x in sh("loginctl", "show-user", str(os.getuid()), "-p", "Display", "--value").split()); print("session", SES, sh("loginctl", "show-session", SES, "-p", "Desktop", "-p", "Service").split())
KDE = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "")
hint = lambda: "true" in sh("busctl", "--user", "call", "org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", "GetActive") if KDE else sh("loginctl", "show-session", SES, "-p", "LockedHint", "--value") == "yes"
gdm = KDE or "true" in sh("busctl", "--system", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", "s", "org.gnome.DisplayManager")
L = Lab("glock"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join}))
def agent():
    p = subprocess.Popen([os.path.join(BUILD, "agent"), "--host", "127.0.0.1", "--port", str(L.port), "--pin", L.pin, "--join-key-file", L.tmp + "/join", "--id", "PC", "--key-file", L.tmp + "/agent.key",
        "--no-autostart", "--no-web-setup"], stdout=open(L.tmp + "/a.log", "a"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL); L.procs.append(p); return p
def order(a, **m): r = L.call("/control", {"id": "PC", "action": a, **m}); print("      ", a, r[0], json.dumps(r[1])[:200]); return r
try:
    P = agent(); L.check("the agent joins", until(lambda: L.machine("PC"), 15)); sh("loginctl", "unlock-session", SES); time.sleep(1); L.check("open at first", not hint())
    if not gdm:
        r = order("lock"); L.check("refused, and GDM is named", r[0] != 200 and "GDM" in json.dumps(r[1]), r); time.sleep(2); L.check("not shown as locked", not (L.machine("PC") or {}).get("locked")); L.check("the agent still runs", P.poll() is None)
    else:
        t = time.time(); r = order("lock", text="test"); L.check("locks", r[0] == 200 and until(hint, 3), r); print(f"       after {time.time() - t:.1f} s"); L.check("the dashboard shows it", until(lambda: L.machine("PC").get("locked"), 5))
        L.check("the teacher is told that the message is not shown", (r[1] or {}).get("notext") == ["PC"], r); time.sleep(2)
        for k in (1, 2, 3):
            sh("loginctl", "unlock-session", SES); L.check(f"opened as with the password ({k})", until(lambda: not hint(), 3)); t = time.time(); L.check("locks again", until(hint, 5)); print(f"       after {time.time() - t:.1f} s"); time.sleep(1.5)
        L.check("stays locked", hint()); order("unlock"); L.check("the teacher unlocks", until(lambda: not hint(), 4)); time.sleep(2); L.check("stays open", not hint()); time.sleep(1)
        order("lock"); L.check("locks a second time", until(hint, 4)); P.send_signal(signal.SIGKILL); P.wait(); L.check("the agent killed: the screen opens", until(lambda: not hint(), 6)); time.sleep(1.5); L.check("and stays open", not hint())
        P = agent(); L.check("the agent back: locked again", until(hint, 15)); order("unlock"); L.check("and unlocked", until(lambda: not hint(), 5)); time.sleep(2.2)
        sh("loginctl", "lock-session", SES); L.check("locked by the student", until(hint, 4)); time.sleep(1); order("lock"); time.sleep(1.5); order("unlock"); time.sleep(2); L.check("the student's own lock is left", hint())
finally:
    for p in L.procs:
        if p.poll() is None: p.terminate()
    time.sleep(1.5); sh("loginctl", "unlock-session", SES); time.sleep(1); print("screen open at the end:", not hint())
L.end()
