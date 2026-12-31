"""update-helper.sh with a made-up service file, compiler and sudo: nothing is installed. python3 tests/update_helper_test.py"""
import os, pty, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); bad = 0; PIN = "ab12-" * 7 + "ab12"
UNIT = f"[Service]\nExecStart=/opt/computer-inspector/helper --host 192.168.1.6 --pin {PIN} --id pc-1\nRestart=on-failure\n"
PLIST = f"<array><string>/L/helper</string><string>--host</string><string>192.168.1.6</string><string>--pin</string><string>{PIN}</string><string>--id</string><string>pc-1</string></array>\n"
def check(n, ok, x=""):
    global bad; bad += not ok; print("ok   " if ok else "WRONG", n, "" if ok else x)
def run(*args, unit=UNIT, agent="", typed=None, uid=1000, build=0):
    d = tempfile.mkdtemp(prefix="ci-uh-"); b = d + "/bin"; os.mkdir(b); shutil.copy(ROOT + "/update-helper.sh", d)
    if unit is not None: open(d + "/unit", "w").write(unit)
    for n, body in {"id": f"echo {uid}", "ps": f"echo '/sbin/init'; echo '{agent}'", "cmake": f'echo "cmake $*" >> {d}/log; case "$*" in *--build*) exit {build};; esac', "sudo": f'echo "sudo $*" >> {d}/log'}.items(): open(f"{b}/{n}", "w").write("#!/bin/sh\n" + body + "\n"); os.chmod(f"{b}/{n}", 0o755)
    m = s = None
    if typed is not None: m, s = pty.openpty(); os.write(m, (typed + "\n").encode())
    r = subprocess.run(["/bin/sh", d + "/update-helper.sh", *args], env={**os.environ, "PATH": b + ":" + os.environ["PATH"], "CI_HELPER_UNIT": d + "/unit"}, stdin=s if s else subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    log = open(d + "/log").read().splitlines() if os.path.exists(d + "/log") else []; shutil.rmtree(d); [os.close(x) for x in (m, s) if x]
    return r.returncode, r.stdout + r.stderr, log
want = lambda host: f"sudo sh setup/helper.sh --server {host} --pin {PIN} --id pc-1 --helper build/helper"
AG = "/home/a/build/agent --host 192.168.1.68 --pin x"
c, t, log = run("--yes"); check("the settings of the installed one are kept", c == 0 and log[-1] == want("192.168.1.6"), (c, t, log)); check("built before that", any("--build build --target helper" in l for l in log[:-1]), log)
c, t, log = run("--yes", unit=PLIST); check("the same on a mac", c == 0 and log[-1] == want("192.168.1.6"), (c, t, log))
c, t, log = run("--server", "10.0.0.5", agent=AG); check("--server", c == 0 and log[-1] == want("10.0.0.5"), (c, t, log))
c, t, log = run(agent=AG, typed=""); check("Enter takes the agent's newer address", c == 0 and log[-1] == want("192.168.1.68") and "another address: 192.168.1.68" in t, (c, t, log))
c, t, log = run(agent=AG, typed="100.73.45.96"); check("a typed address", c == 0 and log[-1] == want("100.73.45.96"), (c, t, log))
c, t, log = run(typed=""); check("Enter without an agent keeps it", c == 0 and log[-1] == want("192.168.1.6"), (c, t, log))
c, t, log = run(agent="/home/a/build/agent --host 127.0.0.1 --pin x", typed=""); check("an agent beside the server: not its 127.0.0.1", log and log[-1] == want("192.168.1.6"), (c, t, log))
c, t, log = run("--yes", unit=None); check("not installed: said, nothing done", c == 1 and not log and "not installed" in t, (c, t, log))
c, t, log = run("--yes", unit="[Service]\nExecStart=/x\n"); check("unreadable settings: nothing done", c == 1 and not log, (c, t, log))
c, t, log = run("--yes", build=2); check("the build fails: the old one stays", c != 0 and not any(l.startswith("sudo") for l in log), (c, t, log))
c, t, log = run("--yes", uid=0); check("not as root", c == 1 and not log, (c, t, log))
print("all good" if not bad else f"{bad} wrong"); sys.exit(bool(bad))
