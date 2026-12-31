"""The note in the lock window that a computer cannot show the message: what the server passes on. --hold: the dashboard to look at"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lab import Lab
L = Lab("lnote"); H = lambda **k: {"locked": False, "thumb": True, **k}
for i, h in (("A-01", H(lock_mute="GNOME")), ("A-02", H(lock_mute="KDE")), ("A-03", H(lock_mute="")), ("A-04", H())): L.pc(i, head=h)
for i, w in (("A-01", "GNOME"), ("A-02", "KDE"), ("A-03", ""), ("A-04", "")): L.check(f"{i}: {w or 'can show it, or is not known'}", L.machine(i).get("lock_mute") == w, L.machine(i).get("lock_mute"))
if "--hold" in sys.argv: L.hold()
L.end()
