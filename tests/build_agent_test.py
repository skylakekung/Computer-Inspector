"""build-agent.sh with made-up package managers, compilers and desktops: nothing is installed or built.
python3 tests/build_agent_test.py"""
import os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); bad = 0
def check(n, ok, x=""):
    global bad; bad += not ok; print("ok   " if ok else "WRONG", n, "" if ok else x)
TOOLS = "c++ make cmake git pkg-config wayland-scanner".split(); ALL = "HAVE_WAYLAND_FEED HAVE_PORTAL HAVE_X11_FEED HAVE_PANGO HAVE_X11 HAVE_GIO".split()
def run(pm, *args, have=(), libs=False, parts=ALL, typed=None, fail=False, root=False):
    """libs: pkg-config knows them all. returns exit code, text, what was called"""
    d = tempfile.mkdtemp(prefix="ci-ba-"); b = d + "/bin"; os.mkdir(b); shutil.copy(ROOT + "/build-agent.sh", d)
    def stub(n, body): open(f"{b}/{n}", "w").write("#!/bin/sh\n" + body + "\n"); os.chmod(f"{b}/{n}", 0o755)
    for t in "sh sed grep dirname cat mkdir".split(): os.symlink(shutil.which(t), f"{b}/{t}")
    stub("uname", "echo Linux"); stub("nproc", "echo 4"); stub("awk", "echo 2"); stub("id", f"echo {0 if root else 1000}"); stub("systemctl", "exit 1"); stub("sudo", f'echo "sudo $*" >> {d}/log; exec "$@"')
    if pm: stub(pm, f'echo "{pm} $*" >> {d}/log; exit {int(fail)}')
    for t in have: stub(t, "exit 0")
    if "pkg-config" in have: stub("pkg-config", f"exit {0 if libs else 1}")
    stub("cmake", f'echo "cmake $*" >> {d}/log; mkdir -p build; printf "%s\\n" {" ".join(parts) or "none"} > build/agent-parts.txt') if "cmake" in have or args else None
    import pty; m = s = None
    if typed is not None: m, s = pty.openpty(); os.write(m, (typed + "\n").encode())
    r = subprocess.run(["/bin/sh", d + "/build-agent.sh", *args], env={"PATH": b}, stdin=s if s else subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    log = open(d + "/log").read().splitlines() if os.path.exists(d + "/log") else []; shutil.rmtree(d); [os.close(x) for x in (m, s) if x]
    return r.returncode, r.stdout + r.stderr, log
WANT = {"pacman": "ffmpeg libpipewire glib2 wayland pango libxtst", "apt-get": "libavcodec-dev libavutil-dev libpipewire-0.3-dev libglib2.0-dev libwayland-bin libxtst-dev", "dnf": "gcc-c++ pkgconfig(libavcodec) pkgconfig(libpipewire-0.3) pkgconfig(wayland-scanner)", "zypper": "gcc-c++ pkgconfig(libavcodec) pkgconfig(gio-unix-2.0) pkgconfig(xtst)"}
for pm, w in WANT.items():
    c, t, log = run(pm, "--yes"); inst = [l for l in log if l.startswith("sudo ")]
    got = inst[0].split() if inst else []; check(f"{pm}: everything is installed", c == 0 and len(inst) == 1 and set(w.split()) <= set(got), (c, t, log)); check(f"{pm}: each package once", len(got) == len(set(got)), got)
    check(f"{pm}: built after that", [l for l in log if l.startswith("cmake --build build --target agent -j 2")] and "yes  GNOME and KDE" in t, (t, log)); check(f"{pm}: no version in a name", ">=" not in " ".join(got), got)
c, t, log = run("dnf", "--check"); check("--check: says it, installs and builds nothing", c == 1 and not log and "'pkgconfig(libavcodec)'" in t, (c, t, log))
c, t, log = run("pacman", "--check", have=TOOLS, libs=True); check("--check with everything there", c == 0 and not log and "Everything needed" in t, (c, t, log))
c, t, log = run("pacman", have=TOOLS, libs=True); check("everything there: builds without asking", c == 0 and not any("pacman" in l for l in log) and any("SERVER_GUI=OFF" in l for l in log), (c, t, log))
c, t, log = run("pacman", have=TOOLS); check("nobody to ask: nothing installed", c == 1 and not log and "Nothing was installed" in t, (c, t, log))
c, t, log = run("pacman", have=TOOLS, typed="n"); check("answered no: nothing installed or built", c == 1 and not log, (c, t, log))
c, t, log = run("pacman", have=TOOLS, typed=""); check("Enter: installed and built", c == 0 and log and log[0].startswith("sudo pacman"), (c, t, log))
c, t, log = run("apt-get", "--yes", fail=True); check("installing fails: said, not built", c == 1 and "were not installed" in t and not any(l.startswith("cmake") for l in log), (c, t, log))
c, t, log = run("apt-get", "--yes", root=True); check("as root without sudo", c == 0 and not any(l.startswith("sudo") for l in log), (c, t, log))
c, t, log = run("", "--yes"); check("an unknown package manager: said", c == 1 and "not known" in t, (c, t, log))
c, t, log = run("pacman", have=TOOLS + ["gnome-shell", "kwin_wayland", "sway"], libs=True, typed=""); p = " ".join(log[:1])
check("the desktops' own programs", all(x in p for x in ("xdg-desktop-portal-gnome", "xdg-desktop-portal-kde", "grim", "xorg-xwayland")) and "ffmpeg" not in p and "GNOME KDE Sway" in t, (t, log)); check("GDM is named for the lock", "GDM" in t, t)
c, t, log = run("pacman", have=TOOLS, libs=True, parts=["HAVE_X11"]); check("a part missing after the build: an error", c == 1 and "no   GNOME and KDE" in t and "Built:" not in t, (c, t))
c, t, log = run("pacman", "--anyway", have=TOOLS, parts=["HAVE_X11"]); check("--anyway: built, and says what is not in it", c == 0 and "no   Hyprland" in t and "Built:" in t and not any("sudo" in l for l in log), (c, t, log))
c, t, log = run("pacman", "--what"); check("an unknown option", c == 1 and "Unknown option" in t, t)
print("all good" if not bad else f"{bad} wrong"); sys.exit(bool(bad))
