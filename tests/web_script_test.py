#!/usr/bin/env python3
"""Tests setup/web-filter.sh. Linux: in a network of its own, with the real nft and two made-up DNS servers (the filter and a
router); needs unshare, nft and ip, no root. macOS: with stand-ins for networksetup and launchctl. This computer's own DNS,
services and files stay as they are. Takes about a minute."""
import os, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time
ME = os.path.abspath(__file__); SH = os.path.join(os.path.dirname(ME), "..", "setup", "web-filter.sh"); MAC = sys.platform == "darwin"
A, B, ROUTER, PC = "10.99.0.1", "10.99.0.3", "10.99.0.9", "10.99.0.2"
def answer(q, kind):
    name, i = [], 12
    while q[i]: name.append(q[i + 1:i + 1 + q[i]].decode()); i += 1 + q[i]
    name = ".".join(name); end = i + 5; gone = kind == "filter" and name == "use-application-dns.net"
    ip = "9.9.9.9" if kind == "router" else A if name == "blocked.test" else "1.2.3.4"
    return q[:2] + bytes([0x81, 0x83 if gone else 0x80]) + struct.pack(">HHHH", 1, 0 if gone else 1, 0, 0) + q[12:end] + (b"" if gone else b"\xc0\x0c\0\1\0\1\0\0\0\1\0\4" + socket.inet_aton(ip))
class Dns:
    def __init__(self, ip, kind):
        self.u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.u.bind((ip, 53)); self.t = socket.create_server((ip, 53)); self.kind = kind; self.who = set()
        threading.Thread(target=self.udp, daemon=True).start(); threading.Thread(target=self.tcp, daemon=True).start()
    def udp(self):
        while True:
            try: q, a = self.u.recvfrom(2000)
            except OSError: return
            if not a: return
            self.who.add(a[0]); self.u.sendto(answer(q, self.kind), a)
    def tcp(self):
        while True:
            try: c, a = self.t.accept()
            except OSError: return
            r = answer(c.recv(2000)[2:], self.kind); c.sendall(struct.pack(">H", len(r)) + r); c.close()
def serve():                                 # the other end of the cable: told by lines what to do
    d = {}
    for l in sys.stdin:
        what, *r = l.split()
        if what == "on": d[r[0]] = Dns(r[0], r[1])
        elif what == "off":
            x = d.pop(r[0])
            for s in (x.u, x.t):
                try: s.shutdown(socket.SHUT_RDWR)
                except OSError: pass
                s.close()
            time.sleep(.3)
        print(*(sorted(d[r[0]].who) if what == "who" else ["ok"]), flush=True)
def query(name, to, tcp=False, v6=False):
    q = b"\x12\x34\1\0\0\1\0\0\0\0\0\0" + b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0\0\1\0\1"
    s = socket.socket(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM if tcp else socket.SOCK_DGRAM); s.settimeout(1.5)
    try:
        s.connect((to, 53)); s.sendall(struct.pack(">H", len(q)) + q if tcp else q); r = s.recv(2000); return socket.inet_ntoa(r[-4:])
    except OSError as e: return type(e).__name__
    finally: s.close()
bad = 0
def check(what, ok, more=""):
    global bad; bad += not ok; print(("ok    " if ok else "WRONG ") + what + (f"  [{more}]" if more != "" and not ok else ""), flush=True)
def till(f, s=15):
    end = time.time() + s
    while time.time() < end:
        if f(): return True
        time.sleep(.2)
    return False
def tool(d, name, text): open(f"{d}/{name}", "w").write("#!/bin/bash\n" + text); os.chmod(f"{d}/{name}", 0o755)
def files(r): return sorted(os.path.relpath(os.path.join(a, f), r) for a, _, fs in os.walk(r) for f in fs)
def main():
    T = os.path.realpath(tempfile.mkdtemp(prefix="ci-websh-")); R = T + "/root"; bin = T + "/bin"; os.makedirs(bin); os.mkdir(R); log = T + "/log"
    env = {**os.environ, "CI_ROOT": R, "CI_EVERY": "1", "PATH": bin + ":" + os.environ["PATH"] + ":/usr/sbin:/sbin", "LOG": log, "CT": T}
    run = lambda *a: subprocess.run(["bash", SH, *a], env=env, capture_output=True, text=True, timeout=60)
    # the service manager: starts what the service file says, ends it as systemd and launchd do
    start = 'setsid=; command -v setsid >/dev/null && setsid=setsid; $setsid "${c[@]}" >>$LOG 2>&1 </dev/null & echo $! >$CT/pid'; stop = '[ -f $CT/pid ] && { p=$(cat $CT/pid); rm $CT/pid; kill $p; while kill -0 $p 2>/dev/null; do sleep .1; done; }'
    if MAC: mac(T, R, bin, run, start, stop, log)
    else: linux(T, R, bin, run, start, stop, log)
    if os.path.exists(T + "/pid"): os.kill(int(open(T + "/pid").read()), signal.SIGTERM); time.sleep(1)
    shutil.rmtree(T, ignore_errors=True); print(f"{bad} wrong" if bad else "all good"); sys.exit(bool(bad))
def linux(T, R, bin, run, start, stop, log):
    sh = lambda c: subprocess.run(c, shell=True, check=True)
    far = subprocess.Popen(["unshare", "-n", "sh", "-c", f"echo up; exec {sys.executable} {ME} --serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True); far.stdout.readline()
    sh(f"ip link set lo up; ip link add a0 type veth peer name b0 netns {far.pid}; ip addr add {PC}/24 dev a0; ip -6 addr add fd99::2/64 dev a0 nodad; ip link set a0 up; ip route add default via {ROUTER}")
    sh(f"nsenter -t {far.pid} -n sh -c 'ip addr add {A}/24 dev b0; ip addr add {B}/24 dev b0; ip addr add {ROUTER}/24 dev b0; ip addr add 8.8.8.8/32 dev b0; ip link set b0 up; ip link set lo up'")
    def tell(x): far.stdin.write(x + "\n"); far.stdin.flush(); return far.stdout.readline().strip()
    tell(f"on {ROUTER} router"); tell("on 8.8.8.8 router")
    tool(bin, "systemctl", f'''echo "$@" >>$CT/asked; f=$CI_ROOT/etc/systemd/system/computer-inspector-web-filter.service
case "$1" in enable) read -ra c < <(sed -n 's/^ExecStart=//p' $f); {start};; disable) {stop}; true;; esac''')
    look = lambda n="a.test", to=ROUTER, **k: query(n, to, **k)
    r = run("--server", A); check("without the filter nothing is changed", r.returncode == 1 and not files(R), r.stdout + r.stderr)
    tell(f"on {A} router"); r = run("--server", A); check("nor with a DNS server that is no filter", r.returncode == 1 and not files(R), r.stdout); tell(f"off {A}")
    r = run("--server", PC); check("nor on the server's own computer", "own computer" in r.stdout and not files(R), r.stdout)
    for x in ("1.2.3", "1.2.3.400", "$(id)", ""): r = run("--server", x); check(f"nor with the address '{x}'", r.returncode == 1 and not files(R), r.stdout)
    os.makedirs(R + "/etc/firefox/policies"); ff = R + "/etc/firefox/policies/policies.json"; open(ff, "w").write('{"policies":{"Mine":1}}')
    tell(f"on {A} filter"); r = run("--server", A); check("it installs", r.returncode == 0 and "Done" in r.stdout, r.stdout + r.stderr); print("      ", files(R))
    check("policies of the school stay, and it says so", "Mine" in open(ff).read() and "by hand" in r.stdout, r.stdout)
    check("lookups at the router get to the filter", (look(), look("blocked.test")) == ("1.2.3.4", A), (look(), look("blocked.test")))
    check("also at another server, and over tcp", look("blocked.test", "8.8.8.8") == A and look("blocked.test", tcp=True) == A, (look("blocked.test", "8.8.8.8"), look("blocked.test", tcp=True)))
    check("the filter sees this computer's own address", tell(f"who {A}") == PC, tell(f"who {A}"))
    check("not over ipv6, nor encrypted (port 853)", look(to="fd99::1", v6=True) != "1.2.3.4" and "reject" in subprocess.run(["nft", "list", "ruleset"], capture_output=True, text=True).stdout)
    subprocess.run(["nft", "flush", "ruleset"]); check("a firewall that is loaded again does not end it", till(lambda: look("blocked.test") == A))
    tell(f"off {A}"); t = time.time(); check("the server goes: its own DNS again", till(lambda: look() == "9.9.9.9", 25), look()); print(f"       after {time.time() - t:.0f} s")
    tell(f"on {A} filter"); check("the server is back: the filter again", till(lambda: look("blocked.test") == A))
    tell(f"off {A}"); tell(f"on {A} router"); check("the address belongs to another DNS server now: not used", till(lambda: look("a.test") == "9.9.9.9" and not subprocess.run(["nft", "list", "ruleset"], capture_output=True, text=True).stdout, 25))
    tell(f"on {B} filter"); open(R + "/opt/computer-inspector/helper.key.server", "w").write(B + ":8080\n"); check("the address that the helper found", till(lambda: look("blocked.test") == A and tell(f"who {B}") == PC)); tell(f"off {B}"); tell(f"off {A}"); tell(f"on {A} filter")
    os.unlink(R + "/opt/computer-inspector/helper.key.server")
    r = run("--server", A, "--strict"); check("again, with --strict", r.returncode == 0 and till(lambda: look() == "1.2.3.4"), r.stdout); tell(f"off {A}"); time.sleep(12); check("then nothing opens without the server", look() not in ("1.2.3.4", "9.9.9.9"), look())
    tell(f"on {B} filter"); open(R + "/opt/computer-inspector/helper.key.server", "w").write(B + ":8080\n"); check("but the server is found at its new address", till(lambda: look("blocked.test") == A and tell(f"who {B}") == PC, 20), look()); os.unlink(R + "/opt/computer-inspector/helper.key.server")
    r = run("--undo"); check("--undo: its own DNS at once", r.returncode == 0 and look() == "9.9.9.9", r.stdout + r.stderr)
    left = subprocess.run(["nft", "list", "ruleset"], capture_output=True, text=True).stdout; check("and nothing is left", files(R) == ["etc/firefox/policies/policies.json"] and not left and "Mine" in open(ff).read(), (files(R), left))
    if bad: print(open(log).read()[-800:])
    far.stdin.close(); far.wait(5)
def mac(T, R, bin, run, start, stop, log):
    os.mkdir(T + "/dns"); put = lambda s, v: open(f"{T}/dns/{s}", "w").write(v); get = lambda s: open(f"{T}/dns/{s}").read()
    put("Wi-Fi", "1.1.1.1\n8.8.8.8\n"); put("USB 10/100 LAN".replace("/", ":"), ""); order = lambda *s: open(T + "/order", "w").write("An asterisk (*) denotes that a network service is disabled.\n" + "".join(f"({n}) {x}\n(Hardware Port: {x}, Device: {d})\n\n" for n, x, d in s))
    LAN = "USB 10:100 LAN"; order((1, LAN, "en5"), ("*", "Wi-Fi", "en0"), (3, "Some VPN", ""))
    tool(bin, "networksetup", '''f=$CT/dns/$2; case $1 in -listnetworkserviceorder) cat $CT/order;; -getdnsservers) [ -s "$f" ] && cat "$f" || echo "There aren't any DNS Servers set on $2.";;
-setdnsservers) s=$2; shift 2; if [ "$1" = empty ]; then : >"$CT/dns/$s"; else printf '%s\\n' "$@" >"$CT/dns/$s"; fi;; esac''')
    # an answer of the filter while the file says so; the real way to ask is checked on Linux and below
    for x in ("dscacheutil", "killall"): tool(bin, x, "exit 0")
    tool(bin, "launchctl", f'f=$CI_ROOT/Library/LaunchDaemons/computer-inspector-web-filter.plist\ncase $1 in bootstrap) plutil -lint "$f" >>$LOG || exit 1; n=$(plutil -extract ProgramArguments raw "$f"); c=(); for ((i=0;i<n;i++)); do c+=("$(plutil -extract ProgramArguments.$i raw "$f")"); done; {start};; bootout) {stop}; true;; esac')
    global SH; real = open(SH).read(); cut = real.index("# only the filter says"); end = real.index("services() {"); SH = T + "/web-filter.sh"
    open(SH, "w").write(real[:cut] + 'filter() { grep -qxF "$1" $CT/up 2>/dev/null; }\npasses() { filter "$1"; }\n' + real[end:])
    up = lambda *a: open(T + "/up", "w").write("".join(x + "\n" for x in a)); up()
    r = run("--server", A); check("without the filter nothing is changed", r.returncode == 1 and not files(R), r.stdout + r.stderr)
    up(A); r = run("--server", A); check("it installs", r.returncode == 0 and "Done" in r.stdout, r.stdout + r.stderr + (open(log).read() if os.path.exists(log) else "")); print("      ", files(R))
    both = lambda: (get("Wi-Fi"), get(LAN)); check("every network service asks the filter, also one that is off", till(lambda: both() == (A + "\n", A + "\n")), both())
    check("a vpn stays as it is", not os.path.exists(T + "/dns/Some VPN"))
    put("iPhone USB", ""); order((1, LAN, "en5"), (2, "Wi-Fi", "en0"), (3, "iPhone USB", "en6")); check("a network that is new, too", till(lambda: get("iPhone USB") == A + "\n"))
    put("Wi-Fi", "4.4.4.4\n"); check("changed by hand: set again", till(lambda: get("Wi-Fi") == A + "\n"))
    up(); check("the server goes: what each had before", till(lambda: both() == ("1.1.1.1\n8.8.8.8\n", "") and get("iPhone USB") == ""), both())
    up(A); check("the server is back: the filter again", till(lambda: both() == (A + "\n", A + "\n")))
    up(B); open(R + "/Library/ComputerInspector/helper.key.server", "w").write(B + ":8080\n"); check("the address that the helper found", till(lambda: both() == (B + "\n", B + "\n")), both()); os.unlink(R + "/Library/ComputerInspector/helper.key.server")
    d = lambda k: subprocess.run(["defaults", "read", R + "/Library/Preferences/org.mozilla.firefox", k], capture_output=True, text=True).stdout.strip()
    check("firefox's own secure dns is off", (d("DNSOverHTTPS__Enabled"), d("DNSOverHTTPS__Locked"), d("EnterprisePoliciesEnabled")) == ("0", "1", "1"))
    r = run("--undo"); check("--undo: what each had before", r.returncode == 0 and both() == ("1.1.1.1\n8.8.8.8\n", ""), (r.stdout + r.stderr, both()))
    check("and nothing is left", [f for f in files(R) if "firefox" not in f] == [] and not d("DNSOverHTTPS__Enabled") and not d("EnterprisePoliciesEnabled"), files(R))
    # the real way to ask, with this system's bash and dd, at a server beside this one
    SH = T + "/ask.sh"; u = Dns.__new__(Dns); u.u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.u.bind(("127.0.0.1", 0)); u.kind = "filter"; u.who = set(); threading.Thread(target=u.udp, daemon=True).start()
    open(SH, "w").write(real[:real.index("services() {")].replace("/53\"", f"/{u.u.getsockname()[1]}\"").replace("  own \"$1\" && return 1\n", "") + 'filter "$server" && passes "$server" && echo yes\n')
    r = run("--server", "127.0.0.1"); check("it knows the filter", "yes" in r.stdout, r.stdout + r.stderr); u.kind = "router"; r = run("--server", "127.0.0.1"); check("and a DNS server that is none", "yes" not in r.stdout, r.stdout)
if "--serve" in sys.argv: serve()
elif MAC or "--inside" in sys.argv: main()
else: sys.exit(subprocess.run(["unshare", "-rnm", sys.executable, ME, "--inside"]).returncode)
