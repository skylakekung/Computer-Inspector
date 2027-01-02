"""The helper finds the server again when its address has changed: by the last one that worked, and by the one that an agent on
this computer wrote down. Only the server with the right pin counts. A real server, agent and helper; macOS and Linux."""
import os, shutil, socket, ssl, subprocess, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lab import Lab, until, BUILD
L = Lab("where"); T = L.tmp + "/told"; os.mkdir(T); ENV = {**os.environ, "CI_WHERE": T}; DEAD = L.port + 7; open(L.tmp + "/jk", "w").write('{"join_key": "%s"}' % L.join)
log = lambda n: open(f"{L.tmp}/{n}", errors="replace").read()
def go(prog, id, port, out, *more):
    if prog == "helper": open(L.tmp + "/h.join", "w").write(L.join); more = ("--key-file", L.tmp + "/h.key", "--join-file", L.tmp + "/h.join")
    else: more = ("--key-file", L.tmp + "/a.key", "--join-key-file", L.tmp + "/jk", "--no-autostart", "--no-view")
    p = subprocess.Popen([os.path.join(BUILD, prog), "--host", "127.0.0.1", "--port", str(port), "--pin", L.pin, "--id", id, *more], env=ENV, stdin=subprocess.DEVNULL, stdout=open(f"{L.tmp}/{out}", "a"), stderr=subprocess.STDOUT); L.procs.append(p); return p
def stop(p): p.terminate(); p.wait(15)
# what a student could leave there
f = lambda n: f"{T}/computer-inspector-server-{n}.txt"
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=x", "-days", "2", "-keyout", L.tmp + "/fk", "-out", L.tmp + "/fc"], capture_output=True)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(L.tmp + "/fc", L.tmp + "/fk"); fake = socket.create_server(("127.0.0.1", 0)); met = []
def lure():
    while True:
        try: s = fake.accept()[0]
        except OSError: return
        try: k = c.wrap_socket(s, server_side=True); met.append(k.recv(100)); k.close()
        except OSError: met.append(b"")
threading.Thread(target=lure, daemon=True).start()
os.mkfifo(f("1")); open(L.tmp + "/good", "w").write(f"127.0.0.1:{L.port}\n"); os.symlink(L.tmp + "/good", f("2")); open(f("3"), "wb").write(os.urandom(5000)); open(f("4"), "w").write("-oProxy=x:80\n"); open(f("5"), "w").write(f"127.0.0.1:{fake.getsockname()[1]}\n"); open(f("6"), "w").write("")
H = go("helper", "PC", DEAD, "h1"); until(lambda: met, 12); time.sleep(7)
L.check("junk, a link, a pipe and another server do not get it, and it goes on", H.poll() is None and met and "Signed in" not in log("h1") and "NOT connecting" in log("h1"), log("h1")[-500:])
L.check("the other server learns nothing", not any(met), met)
A = go("agent", "PC", L.port, "a1"); mine = f(os.getuid()); L.check("the agent writes down where it signed in", until(lambda: os.path.exists(mine), 15) and open(mine).read() == f"127.0.0.1:{L.port}\n", log("a1")[-300:])
L.check("the helper finds the server by that", until(lambda: "Signed in as the helper" in log("h1"), 20), log("h1")[-500:])
stop(H); stop(A)
for x in os.listdir(T): os.unlink(f"{T}/{x}")
H = go("helper", "PC", DEAD, "h2"); L.check("after a restart it remembers", until(lambda: "Signed in as the helper" in log("h2"), 10), log("h2")[-500:])
# the server moves while the helper runs
L.srv.terminate(); L.srv.wait(15); L.port += 2; L.http += 2; L.start(); t = time.time()
A = go("agent", "PC", L.port, "a2"); until(lambda: os.path.exists(mine), 15); L.check("the server moves: the helper follows", until(lambda: f"The server is at 127.0.0.1:{L.port}" in log("h2") and log("h2").count("Signed in as the helper") == 2, 50), log("h2")[-700:]); print(f"       after {time.time() - t:.0f} s")
fake.close(); L.end()
