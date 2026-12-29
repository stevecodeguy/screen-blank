"""Runs the real program logic against fake devices and a fake light switch.

Usage: python3 test_logic.py    (no root needed; your real screen is not touched)
"""
import importlib.util, os, sys, tempfile, threading, time
sys.dont_write_bytecode = True
here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("sb", os.path.join(here, "screen-blank.py"))
sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb)

real = sb.list_devices()
print("real devices picked (True = keyboard only):", real)

scratch = tempfile.TemporaryDirectory()
d = scratch.name
sb.DEV_DIR, sb.BL_POWER = d, d + "/bl"
open(sb.BL_POWER, "w").write("0")
sb.IDLE_SECONDS, sb.RESCAN_SECONDS = 0.5, 0.3
for n in ("event1", "event2"): os.mkfifo(f"{d}/{n}")
kbd, mouse = (os.open(f"{d}/{n}", os.O_RDWR) for n in ("event1", "event2"))
sb.list_devices = lambda: {"event1": True, "event2": False}
held, grabs = set(), []
sb.grab = lambda fd, on: grabs.append(on) or True
sb.keys_held = lambda fd: bool(held)
def send(fd, t, c, v): os.write(fd, sb.EVENT.pack(0, 0, t, c, v))
b = sb.Blanker()
threading.Thread(target=b.run, daemon=True).start()
fails = 0
def check(what, ok):
    global fails; fails += not ok; print("PASS" if ok else "FAIL", what)
light = lambda: open(sb.BL_POWER).read()

time.sleep(.3); check("still lit before the time is up", light() == "0")
time.sleep(.5); check("dark after the idle time", light() == "4" and grabs == [True])
send(kbd, 1, 30, 1); send(kbd, 1, 30, 0); time.sleep(.1)
check("letter A does not wake it", light() == "4")
send(mouse, 1, 0x110, 1); send(mouse, 1, 0x110, 0); time.sleep(.1)
check("a click with no movement does not wake it", light() == "4")
held.add(57); send(kbd, 1, 57, 1); time.sleep(.1)
check("spacebar wakes it", light() == "0")
check("keyboard still held back until spacebar is let go", grabs[-1] is True)
held.clear(); send(kbd, 1, 57, 0); time.sleep(.1)
check("keyboard given back after spacebar is let go", grabs[-1] is False)
time.sleep(.7); check("dark again after idle", light() == "4")
send(mouse, 2, 0, 3); time.sleep(.1); check("mouse movement wakes it", light() == "0")
for _ in range(5): time.sleep(.2); send(kbd, 1, 30, 1); send(kbd, 1, 30, 0)
check("typing keeps it lit", light() == "0")
held.add(42); time.sleep(.9); check("never goes dark while a key is held", light() == "0" and grabs[-1] is False)
held.clear(); time.sleep(.8); check("dark once the key is released", light() == "4")
open(sb.BL_POWER, "w").write("0"); time.sleep(.35)
check("recovers if something else lights the screen", not b.dark)
print("failures:", fails); sys.exit(bool(fails))
