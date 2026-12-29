#!/usr/bin/env python3
"""Turn off the laptop screen's light after a few idle seconds.

Only the backlight is switched. The desktop keeps drawing, so programs that
take screenshots or test web pages are not affected.

AMD graphics ignore that switch. There the brightness is set to zero, and
tray.py has KDE power the screen off, which can affect such programs.

Screen lit:  any key, mouse or touchpad use restarts the countdown.
Screen dark: only mouse/touchpad movement or the spacebar lights it again.
             Keyboards are held back while dark, so blind typing (and the
             wake-up spacebar) never lands in an open window.
No keystroke is ever stored or logged.

screen-blank            run the timer (needs root)
screen-blank test       go dark for 3 seconds, then light up again
screen-blank light-on   just light the screen
"""
import fcntl
import glob
import os
import re
import select
import signal
import struct
import sys
import time

IDLE_SECONDS = 5
RESCAN_SECONDS = 5  # how often to look for newly plugged-in devices

BL_POWER = None  # the screen light's switch; find_backlight() fills this in
PROC_DEVICES = "/proc/bus/input/devices"
DEV_DIR = "/dev/input"

# AMD graphics ignore the on/off switch, so there the brightness is set to zero
# instead. The old level is also kept in a file, so that "light-on" can put it
# back after a crash. The service creates this folder.
SAVED_LEVEL = "/run/screen-blank/brightness"
saved_level = None
# Exists while dimmed: tells the tray program to cover the screen in black.
DARK_FLAG = "/run/screen-blank/dark"

LIGHT_ON, LIGHT_OFF = "0", "4"
EV_KEY, EV_REL, EV_ABS = 1, 2, 3
KEY_SPACE, BTN_TOUCH = 57, 0x14A
EVENT = struct.Struct("llHHi")  # time (2 numbers), type, code, value
EVIOCGRAB = 0x40044590
KEY_BYTES = 96
EVIOCGKEY = 0x80000000 | (KEY_BYTES << 16) | (0x45 << 8) | 0x18


def find_backlight():
    """Laptops with two graphics chips list several lights: prefer the one
    wired to the built-in panel."""
    found = sorted(glob.glob("/sys/class/backlight/*/bl_power"))
    if not found:
        sys.exit("No screen light found that this program can switch.")
    return min(found, key=lambda path: not re.search(
        r"-(eDP|LVDS|DSI)-", os.path.realpath(path)))


def read_text(path):
    with open(path) as f:
        return f.read().strip()


def write_text(path, value):
    with open(path, "w") as f:
        f.write(value)


def uses_brightness():
    return os.path.basename(os.path.dirname(BL_POWER)).startswith("amdgpu_bl")


def beside_switch(name):
    return os.path.join(os.path.dirname(BL_POWER), name)


def set_light(value):
    if uses_brightness():
        dim() if value == LIGHT_OFF else undim()
    else:
        write_text(BL_POWER, value)


def get_light():
    if uses_brightness():
        return LIGHT_OFF if read_text(beside_switch("brightness")) == "0" else LIGHT_ON
    return read_text(BL_POWER)


def dim():
    global saved_level
    level = read_text(beside_switch("brightness"))
    if level != "0":
        saved_level = level
        try:
            write_text(SAVED_LEVEL, level)
        except OSError:
            pass  # no folder when run by hand; the copy in memory still works
    write_text(beside_switch("brightness"), "0")
    try:
        write_text(DARK_FLAG, "")
    except OSError:
        pass


def undim():
    try:
        os.remove(DARK_FLAG)
    except OSError:
        pass
    # Already lit: leave the level alone, someone may have just changed it.
    if get_light() == LIGHT_ON:
        return
    level = saved_level
    if level is None:
        try:
            level = read_text(SAVED_LEVEL)
        except OSError:
            pass
    if not (level and level.isdigit() and int(level)):
        level = read_text(beside_switch("max_brightness"))
    write_text(beside_switch("brightness"), level)


def grab(fd, on):
    """Hold a keyboard back from every other program (or let it go)."""
    try:
        fcntl.ioctl(fd, EVIOCGRAB, 1 if on else 0)
        return True
    except OSError:
        return False


def keys_held(fd):
    try:
        return any(fcntl.ioctl(fd, EVIOCGKEY, bytes(KEY_BYTES)))
    except OSError:
        return False


def bitmap(text):
    """The kernel prints 64-bit hex words, highest first."""
    value = 0
    for word in text.split():
        value = (value << 64) | int(word, 16)
    return value


def list_devices():
    """Return {event name: is_keyboard_only} for real mice, touchpads, keyboards."""
    found = {}
    with open(PROC_DEVICES) as f:
        blocks = f.read().split("\n\n")
    for block in blocks:
        sysfs, handlers, bits = "", [], {}
        for line in block.splitlines():
            if line.startswith("S: Sysfs="):
                sysfs = line[9:]
            elif line.startswith("H: Handlers="):
                handlers = line[12:].split()
            elif line.startswith("B: "):
                key, _, val = line[3:].partition("=")
                bits[key] = bitmap(val)
        # Software-made devices (used by automation tools) must not wake the screen.
        if sysfs.startswith("/devices/virtual/input/"):
            continue
        event = next((h for h in handlers if h.startswith("event")), None)
        keys = bits.get("KEY", 0)
        pointer = bits.get("REL", 0) & 3 or (bits.get("ABS", 0) and keys >> BTN_TOUCH & 1)
        if event and (pointer or keys >> KEY_SPACE & 1):
            found[event] = not pointer
    return found


class Device:
    def __init__(self, name, keyboard):
        self.name = name
        self.keyboard = keyboard
        self.grabbed = False
        self.fd = os.open(os.path.join(DEV_DIR, name), os.O_RDONLY | os.O_NONBLOCK)

    def fileno(self):
        return self.fd

    def hold(self):
        if self.keyboard and not self.grabbed:
            self.grabbed = grab(self.fd, True)
            if not self.grabbed:
                print(f"PROBLEM: could not hold back keyboard {self.name}; "
                      "typing while dark will reach open windows",
                      file=sys.stderr, flush=True)

    def release(self):
        if self.grabbed:
            grab(self.fd, False)
            self.grabbed = False

    def read(self):
        """Return a list of (type, code, value), or None if the device is gone."""
        try:
            data = os.read(self.fd, EVENT.size * 64)
        except BlockingIOError:
            return []
        except OSError:
            return None
        if not data:
            return None
        usable = len(data) - len(data) % EVENT.size
        return [e[2:] for e in EVENT.iter_unpack(data[:usable])]


class Blanker:
    def __init__(self):
        self.devices = {}
        self.dark = False
        self.last = time.monotonic()
        self.next_scan = 0.0

    def drop(self, dev):
        self.devices.pop(dev.name, None)
        os.close(dev.fd)  # closing also lets go of a held keyboard

    def rescan(self):
        self.next_scan = time.monotonic() + RESCAN_SECONDS
        wanted = list_devices()
        for dev in list(self.devices.values()):
            if dev.name not in wanted:
                self.drop(dev)
        for name, keyboard in wanted.items():
            if name not in self.devices:
                try:
                    dev = self.devices[name] = Device(name, keyboard)
                except OSError as err:
                    print(f"could not open {name}: {err}", file=sys.stderr, flush=True)
                    continue
                kind = "keyboard" if keyboard else "mouse or touchpad"
                print(f"watching {name} ({kind})", file=sys.stderr, flush=True)
                if self.dark:
                    dev.hold()

    def go_dark(self):
        # Hold keyboards first, then check for a key still pressed. Taking the
        # keyboard mid-press would leave that key "stuck" for the desktop.
        for dev in self.devices.values():
            dev.hold()
        if any(keys_held(d.fd) for d in self.devices.values() if d.keyboard):
            for dev in self.devices.values():
                dev.release()
            self.last = time.monotonic()
            return
        self.dark = True
        set_light(LIGHT_OFF)

    def wake(self):
        self.dark = False
        self.last = time.monotonic()
        set_light(LIGHT_ON)
        self.release_idle_keyboards()

    def release_idle_keyboards(self):
        # Wait for key-up, so the wake-up spacebar is never typed anywhere.
        for dev in self.devices.values():
            if dev.grabbed and not keys_held(dev.fd):
                dev.release()

    def handle(self, dev, events):
        for etype, code, value in events:
            if etype not in (EV_KEY, EV_REL, EV_ABS):
                continue
            if not self.dark:
                self.last = time.monotonic()
            elif etype in (EV_REL, EV_ABS) and not dev.keyboard:
                self.wake()
            elif etype == EV_KEY and code == KEY_SPACE and value == 1:
                self.wake()
        if not self.dark:
            self.release_idle_keyboards()

    def step(self):
        now = time.monotonic()
        if now >= self.next_scan:
            self.rescan()
            # Something else lit the screen (for example, waking from sleep).
            if self.dark and get_light() == LIGHT_ON:
                self.wake()
        due = self.next_scan
        if not self.dark:
            due = min(due, self.last + IDLE_SECONDS)
        ready, _, _ = select.select(
            list(self.devices.values()), [], [], max(0, due - time.monotonic()))
        for dev in ready:
            events = dev.read()
            if events is None:
                self.drop(dev)
            else:
                self.handle(dev, events)
        # With no mouse or keyboard found, nothing could wake it: stay lit.
        if (not self.dark and self.devices
                and time.monotonic() - self.last >= IDLE_SECONDS):
            self.go_dark()

    def run(self):
        try:
            while True:
                self.step()
        finally:
            set_light(LIGHT_ON)


def test_light():
    try:
        set_light(LIGHT_OFF)
        time.sleep(3)
    finally:
        set_light(LIGHT_ON)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    if command not in ("run", "test", "light-on"):
        sys.exit(__doc__)
    BL_POWER = find_backlight()
    if command == "test":
        test_light()
    elif command == "light-on":
        set_light(LIGHT_ON)
    else:
        Blanker().run()
