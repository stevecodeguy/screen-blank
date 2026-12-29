#!/usr/bin/env python3
"""Tray icon for screen-blank. Right-click turns it on or off.

The check mark always shows what the service is really doing, even when it is
started or stopped some other way (for example from a terminal).

On AMD graphics the light can only be dimmed, so this also covers the built-in
screen with a black window while it is dark, and asks KDE to power the screen
off. KDE can only do that to all screens at once, so with a second monitor
plugged in, the black window is used alone.
"""
import ctypes
import glob
import os
import sys

import gi
from gi.repository import Gio, GLib

DARK_FLAG = "/run/screen-blank/dark"  # screen-blank.py makes this while dimmed

SYSTEMD = "org.freedesktop.systemd1"
WATCHER = "org.kde.StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
ITEM_PATH = "/StatusNotifierItem"
# Pictures live next to this file, so the desktop finds them without a re-login.
ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")

# There is no "Menu" entry on purpose: without one, the desktop passes a
# right-click straight to ContextMenu below.
ITEM_XML = """
<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconThemePath" type="s" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewIcon"/>
  <signal name="NewToolTip"/>
</interface></node>
"""


def log(text):
    print(text, file=sys.stderr, flush=True)


class Power:
    """Asks KDE to switch the screens off and on, one request at a time."""

    def __init__(self):
        self.want = self.now = True
        self.busy = False

    def set(self, on):
        self.want = on
        if self.busy or self.want == self.now:
            return
        self.now = on
        try:
            process = Gio.Subprocess.new(
                ["kscreen-doctor", "--dpms", "on" if on else "off"],
                Gio.SubprocessFlags.STDOUT_SILENCE)
        except GLib.Error as err:
            log(f"could not switch the screen's power: {err.message}")
            return
        self.busy = True
        process.wait_check_async(None, self.done)

    def done(self, process, result):
        self.busy = False
        try:
            process.wait_check_finish(result)
        except GLib.Error as err:
            log(f"could not switch the screen's power: {err.message}")
        self.set(self.want)  # it may have changed in the meantime


class Black:
    """A black window over the built-in screen, shown while DARK_FLAG exists."""

    def __init__(self, flag=DARK_FLAG):
        self.flag = flag
        self.allowed = True
        self.window = None
        self.power = Power()
        self.timer = 0
        self.tries = 0
        os.environ.setdefault("GSK_RENDERER", "cairo")  # no graphics chip needed
        ctypes.CDLL("libgtk4-layer-shell.so.0")  # must load before GTK does
        gi.require_version("Gtk", "4.0")
        gi.require_version("Gdk", "4.0")
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gdk, Gtk, Gtk4LayerShell
        self.Gdk, self.Gtk, self.Shell = Gdk, Gtk, Gtk4LayerShell
        if not Gtk.init_check() or not Gtk4LayerShell.is_supported():
            raise RuntimeError("this desktop does not support it")
        css = Gtk.CssProvider()
        # A hair short of solid, so the desktop keeps drawing what is behind it.
        css.load_from_string("window.screen-blank { background: rgba(0,0,0,0.996); }")
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.monitor = Gio.File.new_for_path(flag).monitor_file(Gio.FileMonitorFlags.NONE)
        self.monitor.connect("changed", lambda *_: self.update())
        self.update()

    def allow(self, allowed):
        self.allowed = allowed
        self.update()

    def update(self):
        dark = self.allowed and os.path.exists(self.flag)
        if dark and not self.window:
            self.show()
        elif not dark and self.window:
            self.window.destroy()
            self.window = None
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = 0
            self.power.set(True)

    def show(self):
        monitors = list(self.Gdk.Display.get_default().get_monitors())
        panel = next((m for m in monitors
                      if (m.get_connector() or "").startswith(("eDP", "LVDS", "DSI"))), None)
        if panel is None:
            return
        shell = self.Shell
        window = self.window = self.Gtk.Window()
        window.add_css_class("screen-blank")
        window.set_cursor_from_name("none")
        shell.init_for_window(window)
        shell.set_namespace(window, "screen-blank")
        shell.set_monitor(window, panel)
        shell.set_layer(window, shell.Layer.OVERLAY)
        shell.set_exclusive_zone(window, -1)  # cover panels too
        shell.set_keyboard_mode(window, shell.KeyboardMode.NONE)
        for edge in (shell.Edge.TOP, shell.Edge.BOTTOM, shell.Edge.LEFT, shell.Edge.RIGHT):
            shell.set_anchor(window, edge, True)
        window.present()
        if len(monitors) == 1:
            # Asking while the window is still appearing does not always work.
            self.tries = 5
            self.timer = GLib.timeout_add(300, self.power_off, panel.get_connector())

    def power_off(self, connector):
        """Ask, then keep checking: a click, for example, can light it again."""
        if self.tries and not self.power.busy and self.is_lit(connector):
            self.tries -= 1
            self.power.now = True  # whatever was asked before, it is lit
            self.power.set(False)
        self.timer = GLib.timeout_add(700, self.power_off, connector)
        return False

    @staticmethod
    def is_lit(connector):
        for path in glob.glob(f"/sys/class/drm/card*-{connector}/dpms"):
            with open(path) as f:
                return f.read().strip() == "On"
        return True


class Tray:
    def __init__(self, service_bus=Gio.BusType.SYSTEM, unit="screen-blank.service"):
        self.unit = unit
        self.on = False
        self.busy = False
        try:
            self.black = Black()
            self.black.allow(False)  # refresh() allows it once the timer is on
        except (OSError, ValueError, ImportError, RuntimeError) as err:
            self.black = None
            log(f"no black window: {err}")
        self.system = Gio.bus_get_sync(service_bus)
        self.session = Gio.bus_get_sync(Gio.BusType.SESSION)

        self.manager("Subscribe")  # ask systemd to announce changes
        self.unit_path = self.manager("LoadUnit", GLib.Variant("(s)", (unit,)))[0]
        self.system.signal_subscribe(
            SYSTEMD, "org.freedesktop.DBus.Properties", "PropertiesChanged",
            self.unit_path, None, Gio.DBusSignalFlags.NONE, lambda *_: self.refresh())

        self.session.register_object(
            ITEM_PATH, Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0],
            self.on_call, self.on_get, None)
        self.name = f"{ITEM}-{os.getpid()}-1"
        self.session.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "RequestName", GLib.Variant("(su)", (self.name, 0)), None, 0, -1)
        self.refresh()
        # Runs now, and again whenever the desktop panel restarts.
        Gio.bus_watch_name_on_connection(
            self.session, WATCHER, Gio.BusNameWatcherFlags.NONE, self.register, None)

    def manager(self, method, args=None):
        return self.system.call_sync(
            SYSTEMD, "/org/freedesktop/systemd1", f"{SYSTEMD}.Manager",
            method, args, None, 0, -1).unpack()

    def register(self, *_):
        self.session.call(
            WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (self.name,)), None, 0, -1)

    def refresh(self):
        state = self.system.call_sync(
            SYSTEMD, self.unit_path, "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (f"{SYSTEMD}.Unit", "ActiveState")), None, 0, -1).unpack()[0]
        on = state in ("active", "activating", "reloading")
        if on != self.on:
            self.on = on
            if self.black:
                self.black.allow(on)
            log(f"now {'on' if on else 'off'}")
            for signal in ("NewIcon", "NewToolTip"):
                self.session.emit_signal(None, ITEM_PATH, ITEM, signal, None)

    def toggle(self):
        if self.busy:
            return
        self.busy = True
        method = "StopUnit" if self.on else "StartUnit"
        log(f"right-click: {method}")
        self.system.call(
            SYSTEMD, "/org/freedesktop/systemd1", f"{SYSTEMD}.Manager", method,
            GLib.Variant("(ss)", (self.unit, "replace")), None, 0, -1, None, self.toggled)

    def toggled(self, bus, result):
        self.busy = False
        try:
            bus.call_finish(result)
        except GLib.Error as err:
            log(f"PROBLEM: {err.message}")
            self.notify("Could not switch the screen timer", err.message)
        self.refresh()

    def notify(self, title, text):
        self.session.call(
            "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications", "Notify",
            GLib.Variant("(susssasa{sv}i)", ("Screen timer", 0, "dialog-error",
                                             title, text, [], {}, -1)), None, 0, -1)

    def on_call(self, _conn, _sender, _path, _iface, method, _args, invocation):
        invocation.return_value(None)
        if method == "ContextMenu":  # the desktop's name for a right-click
            self.toggle()

    def on_get(self, _conn, _sender, _path, _iface, prop):
        title = "Screen timer: on" if self.on else "Screen timer: off"
        text = ("Screen goes dark after a few idle seconds. Right-click to turn off."
                if self.on else "Screen stays lit. Right-click to turn on.")
        return {
            "Category": GLib.Variant("s", "Hardware"),
            "Id": GLib.Variant("s", "screen-blank"),
            "Title": GLib.Variant("s", "Screen timer"),
            "Status": GLib.Variant("s", "Active"),
            "IconName": GLib.Variant("s", f"screen-blank-{'on' if self.on else 'off'}"),
            "IconThemePath": GLib.Variant("s", ICONS),
            "ToolTip": GLib.Variant("(sa(iiay)ss)", ("", [], title, text)),
            "ItemIsMenu": GLib.Variant("b", False),
        }[prop]


def test_black():
    """Turn the screen off for 3 seconds, for the installer's test."""
    try:
        black = Black(os.devnull)  # always exists, so it shows at once
    except (OSError, ValueError, ImportError, RuntimeError) as err:
        sys.exit(f"no black window: {err}")
    if not black.window:
        sys.exit("no black window: built-in screen not found")
    loop = GLib.MainLoop()
    GLib.timeout_add(3000, lambda: black.allow(False))
    GLib.timeout_add(4000, loop.quit)  # leaves time for the screen to come back
    loop.run()


if __name__ == "__main__":
    if sys.argv[1:] == ["test"]:
        test_black()
        sys.exit()
    tray = Tray()
    GLib.MainLoop().run()
