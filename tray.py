#!/usr/bin/env python3
"""Tray icon for screen-blank. Right-click turns it on or off.

The check mark always shows what the service is really doing, even when it is
started or stopped some other way (for example from a terminal).
"""
import os
import sys

from gi.repository import Gio, GLib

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


class Tray:
    def __init__(self, service_bus=Gio.BusType.SYSTEM, unit="screen-blank.service"):
        self.unit = unit
        self.on = False
        self.busy = False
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


if __name__ == "__main__":
    tray = Tray()
    GLib.MainLoop().run()
