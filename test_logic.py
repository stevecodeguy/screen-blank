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

# AMD graphics: brightness is used instead of the on/off switch.
amd = d + "/amdgpu_bl1"; os.mkdir(amd)
put = lambda n, v: open(f"{amd}/{n}", "w").write(v)
level = lambda: open(amd + "/brightness").read()
put("bl_power", "0"); put("brightness", "400"); put("max_brightness", "1000")
sb.select.select = lambda *a: time.sleep(60) or ([], [], [])  # park the old timer
time.sleep(.5)
sb.BL_POWER, sb.SAVED_LEVEL = amd + "/bl_power", d + "/saved"
sb.DARK_FLAG = d + "/dark"
sb.set_light(sb.LIGHT_OFF)
check("AMD: dims to zero", level() == "0" and sb.get_light() == sb.LIGHT_OFF)
check("AMD: asks for the black window", os.path.exists(sb.DARK_FLAG))
sb.set_light(sb.LIGHT_OFF); sb.set_light(sb.LIGHT_ON)
check("AMD: old brightness comes back", level() == "400" and sb.get_light() == sb.LIGHT_ON)
check("AMD: black window goes away", not os.path.exists(sb.DARK_FLAG))
put("brightness", "700"); sb.set_light(sb.LIGHT_ON)
check("AMD: lighting a lit screen keeps its level", level() == "700")
sb.set_light(sb.LIGHT_OFF); sb.saved_level = None; sb.set_light(sb.LIGHT_ON)
check("AMD: level survives a crash", level() == "700")
put("brightness", "0"); sb.saved_level = None; os.remove(sb.SAVED_LEVEL); sb.set_light(sb.LIGHT_ON)
check("AMD: full brightness if no level was saved", level() == "1000")
check("AMD: on/off switch is left alone", open(amd + "/bl_power").read() == "0")
print("failures:", fails); sys.exit(bool(fails))
