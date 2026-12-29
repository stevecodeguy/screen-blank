# screen-blank

Turns your laptop screen's light off after 5 seconds without touching the
keyboard, mouse or touchpad. For Linux.

Only the light goes off. The desktop keeps running behind it, so downloads,
music, screenshots and browser tests carry on as normal.

- **Screen lit:** any key, mouse or touchpad use restarts the countdown.
- **Screen dark:** move the mouse or press the spacebar to light it again.
  Other keys do nothing, and nothing you press while it is dark is typed into
  an open window.
- **Tray icon:** right-click it to turn the timer on or off.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/stevecodeguy/screen-blank/main/install.sh | bash
```

Run it as yourself, not with `sudo`; it asks for your password when it needs it.
It blacks the screen out for 3 seconds as a test, and installs nothing unless
you say that worked.

To read the code first:

```sh
git clone https://github.com/stevecodeguy/screen-blank.git
cd screen-blank
bash install.sh
```

## Remove

```sh
curl -fsSL https://raw.githubusercontent.com/stevecodeguy/screen-blank/main/install.sh | bash -s uninstall
```

## What you need

- A laptop with Linux and systemd. Only the built-in screen is switched, not
  plugged-in monitors.
- Python 3.
- For the tray icon: KDE Plasma and PyGObject (`python-gobject` on Arch,
  `python3-gi` on Debian and Ubuntu). The timer works without it.

So far it has only been used on two laptops, one with Intel graphics and one with
AMD, both on CachyOS with KDE Plasma 6 on Wayland. The installer's screen test is there to catch laptops where it
doesn't work.

## Good to know

- **On AMD graphics it dims instead of switching off.** Those screens ignore the
  on/off switch, so brightness is set to zero and the tray program has KDE
  power the screen off. With a second monitor plugged in, the laptop screen is
  covered with a black window instead, which can leave a faint glow. This needs
  KDE and `gtk4-layer-shell`; without them a faint picture remains. Your old
  brightness comes back when the screen wakes. Screenshots and browser tests may
  not work while the screen is dark.
- **It does not lock your computer.** Anyone who moves the mouse sees your desktop.
- **It goes dark during videos too**, since you aren't touching anything. Turn it
  off from the tray icon while you watch.
- **It runs as root and reads your keyboard and mouse**, because that is how it
  knows you are there. It never stores or logs a key, and its service has no
  network and no access to home folders. It is one short file:
  [`screen-blank.py`](screen-blank.py).
- **On KDE, the installer turns off KDE's own dim and screen-off timers**, on
  mains and on battery, because this replaces them. Removing it puts them back.
- The installer lets your user, and nobody else, turn this one service on and
  off without a password. The tray icon uses that.

## Change the 5 seconds

Clone the project, change `IDLE_SECONDS` near the top of `screen-blank.py`, and
run `bash install.sh` again.

## Tests

```sh
python3 test_logic.py
```

This uses pretend devices, so it needs no root and leaves your screen alone.

## Licence

[MIT](LICENSE): use it, change it and share it freely.
