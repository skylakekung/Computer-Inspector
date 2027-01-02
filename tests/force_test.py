"""agent --force: ends other agents of this account and nothing else. It would end real ones too, so it only runs where there are none,
or with --really. Linux, in a process space of its own: unshare -Urpf --mount-proc python3 tests/force_test.py"""
import json, os, shutil, signal, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lab import Lab, until, BUILD
if "--really" not in sys.argv and subprocess.run(["pgrep", "-x", "agent"], capture_output=True).stdout: sys.exit("An agent runs here. It would be ended: see the first lines of this file.")
L = Lab("force"); open(L.tmp + "/join", "w").write(json.dumps({"join_key": L.join})); EXE = os.path.join(BUILD, "agent"); n = [0]
def agent(id, *more, exe=EXE, key=None, pin=True, join=True):
    n[0] += 1; f = f"{L.tmp}/a{n[0]}.log"; p = subprocess.Popen([exe, "--host", "127.0.0.1", "--port", str(L.port), *(["--pin", L.pin] if pin else []), *(["--join-key-file", L.tmp + "/join"] if join else []), "--id", id, "--key-file", f"{L.tmp}/{key or id}.key", "--no-autostart", "--no-web-setup", "--no-view", *more], stdout=open(f, "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    p.log = lambda: open(f, errors="replace").read(); L.procs.append(p); return p
online = lambda id: until(lambda: (L.machine(id) or {}).get("status") not in (None, "offline"), 15)
def ends(p, s=10):
    try: return p.wait(s)
    except subprocess.TimeoutExpired: return None
os.mkdir(L.tmp + "/o"); other = L.tmp + "/o/agent-2"; shutil.copy(EXE, other); decoy = L.tmp + "/agent"; shutil.copy(shutil.which("sleep"), decoy)
if sys.platform == "darwin": subprocess.run(["codesign", "-f", "-s", "-", decoy], capture_output=True)
D = subprocess.Popen([decoy, "300"]); L.procs.append(D)
A = agent("PC"); L.check("the first agent is online", online("PC"))
B = agent("PC"); L.check("another one without --force ends, and names it", ends(B) == 4 and "--force" in B.log() and A.poll() is None, B.log())
B = agent("PC", "--force", pin=False); L.check("no pin: says so, ends nobody", ends(B) == 2 and "--pin is missing" in B.log() and A.poll() is None, B.log())
B = agent("PC9", "--force", join=False); L.check("no key: says so, ends nobody", ends(B) == 2 and "has not joined" in B.log() and A.poll() is None, B.log())
C = agent("PC2", exe=other); L.check("one from another folder, with another name and key", online("PC2"))
os.unlink(other)                                           # as after a new build
t = time.time(); B = agent("PC", "--force"); L.check("--force: both are ended", ends(A) is not None and ends(C) is not None, (A.poll(), C.poll(), B.log())); print(f"       after {time.time() - t:.1f} s")
L.check("they ended by themselves", A.returncode == 0 and C.returncode == 0, (A.returncode, C.returncode)); L.check("the new one signs in", until(lambda: L.machine("PC")["status"] != "offline", 15) and B.poll() is None, B.log()); L.check("the other computer is shown as offline", until(lambda: L.machine("PC2")["status"] == "offline", 40), L.machine("PC2")); print(f"       after {time.time() - t:.1f} s"); L.check("the new one is still connected then", L.machine("PC")["status"] != "offline" and B.poll() is None, L.machine("PC")); L.check("another program called agent goes on", D.poll() is None)
os.kill(B.pid, signal.SIGSTOP); t = time.time(); E = agent("PC", "--force"); L.check("one that hangs is made to end", ends(B, 12) == -signal.SIGKILL, B.poll()); print(f"       after {time.time() - t:.1f} s"); time.sleep(1); L.check("and the new one runs", E.poll() is None and until(lambda: L.machine("PC")["status"] != "offline", 15), E.log())
E.terminate(); L.check("ends", ends(E) is not None); L.check("and says whom it ended", E.log().count("Ended another agent") == 1, E.log()[:600]); L.end()
