#!/bin/bash
# Installs screen-blank. Run it as yourself; it asks for your password when needed.
#
#   bash install.sh              test the screen, then install
#   bash install.sh uninstall    remove it and put KDE's old screen timers back
set -euo pipefail

SOURCE=https://github.com/stevecodeguy/screen-blank/archive/refs/heads/main.tar.gz
APP=$HOME/.local/share/screen-blank
USER_UNITS=$HOME/.config/systemd/user
KDE_BEFORE=$APP/kde-before
RULE=/etc/polkit-1/rules.d/49-screen-blank.rules
tmp=

stop() { echo "$*" >&2; exit 1; }

has_kde() { command -v kwriteconfig6 >/dev/null && command -v kreadconfig6 >/dev/null; }

kde_reload() {
  for call in reparseConfiguration refreshStatus; do
    busctl --user call org.kde.Solid.PowerManagement /org/kde/Solid/PowerManagement \
      org.kde.Solid.PowerManagement "$call" >/dev/null 2>&1 ||
      { echo "Note: KDE will pick up its new settings at your next login."; return 0; }
  done
}

# KDE's own timers do a full screen-off, which needs a second key press to undo.
# screen-blank replaces them, so turn them off and remember what they were.
kde_timers_off() {
  local profile key save=
  # On a re-install the timers are already off: that is not the "before" state.
  [ -e "$KDE_BEFORE" ] || [ "$1" = yes ] || { save=1; : > "$KDE_BEFORE"; }
  for profile in AC Battery; do
    for key in TurnOffDisplayWhenIdle DimDisplayWhenIdle; do
      [ -z "$save" ] || echo "$profile $key $(kreadconfig6 --file powerdevilrc \
        --group "$profile" --group Display --key "$key")" >> "$KDE_BEFORE"
      kwriteconfig6 --file powerdevilrc --group "$profile" --group Display --key "$key" false
    done
  done
  kde_reload
}

kde_timers_back() {
  local profile key value
  for profile in AC Battery; do
    for key in TurnOffDisplayWhenIdle DimDisplayWhenIdle; do
      value=
      [ ! -e "$KDE_BEFORE" ] ||
        value=$(awk -v p="$profile" -v k="$key" '$1 == p && $2 == k { print $3 }' "$KDE_BEFORE")
      # Nothing saved means it was never set, so go back to KDE's default.
      if [ -n "$value" ]; then set -- "$value"; else set -- --delete ""; fi
      kwriteconfig6 --file powerdevilrc --group "$profile" --group Display --key "$key" "$@"
    done
  done
  kde_reload
}

uninstall() {
  [ -e /etc/systemd/system/screen-blank.service ] || [ -e "$KDE_BEFORE" ] ||
    stop "screen-blank is not installed."
  systemctl --user disable --now screen-blank-tray.service 2>/dev/null || true
  rm -f "$USER_UNITS/screen-blank-tray.service"
  systemctl --user daemon-reload || true
  sudo bash -s "$RULE" <<'ROOT'
systemctl disable --now screen-blank.service 2>/dev/null
rm -f "$1" /etc/systemd/system/screen-blank.service /usr/local/bin/screen-blank
rm -rf /run/screen-blank
systemctl daemon-reload
ROOT
  ! has_kde || kde_timers_back
  rm -f "$KDE_BEFORE" "$APP/tray.py" "$APP"/icons/hicolor/scalable/apps/screen-blank-{on,off}.svg
  # Only removes folders that are now empty.
  rmdir -p --ignore-fail-on-non-empty "$APP/icons/hicolor/scalable/apps" 2>/dev/null || true
  echo "Removed."
}

install_all() {
  local here answer cover= was_installed=no was_running=no

  command -v systemctl >/dev/null || stop "This needs a Linux system that uses systemd."
  [ -x /usr/bin/python3 ] || stop "Please install Python 3 first."
  compgen -G "/sys/class/backlight/*/bl_power" >/dev/null ||
    stop "No built-in screen light found. This only works on laptop screens."

  # Use the files next to this script, or fetch them if it was piped from the web.
  here=
  [ -z "${BASH_SOURCE[0]:-}" ] || here=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
  if [ -z "$here" ] || [ ! -f "$here/screen-blank.py" ]; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    echo "Downloading..."
    curl -fsSL "$SOURCE" | tar -xz -C "$tmp" --strip-components=1
    here=$tmp
  fi

  [ ! -e /etc/systemd/system/screen-blank.service ] || was_installed=yes
  ! systemctl is-active --quiet screen-blank.service || was_running=yes

  echo "First, a test: the screen should go black for 3 seconds, then come back."
  sudo -v
  [ $was_running = no ] || sudo systemctl stop screen-blank.service
  sleep 2
  answer=n
  # AMD screens can only be dimmed, so the tray program turns the picture off as well.
  if compgen -G "/sys/class/backlight/amdgpu_bl*" >/dev/null; then
    /usr/bin/python3 "$here/tray.py" test || echo "Without it, a faint picture will remain." &
    cover=$!
  fi
  if sudo /usr/bin/python3 -I "$here/screen-blank.py" test; then
    [ -z "$cover" ] || wait "$cover" || true
    # The keyboard, even when this script itself arrives through a pipe.
    read -rp "Did the screen go dark enough and come back? [y/N] " answer </dev/tty || answer=n
  fi
  case "$answer" in
    y|Y|yes|Yes|YES) ;;
    *)
      [ $was_running = no ] || sudo systemctl start screen-blank.service
      stop "Nothing was installed. This screen can't be switched this way."
      ;;
  esac

  sudo bash -s "$here" "$RULE" "$(id -un)" <<'ROOT'
set -eu
install -o root -g root -m 755 "$1/screen-blank.py" /usr/local/bin/screen-blank
install -o root -g root -m 644 "$1/screen-blank.service" /etc/systemd/system/screen-blank.service
if [ -d "$(dirname "$2")" ]; then
  # Lets this one user start and stop this one service, and nothing else.
  cat > "$2" <<RULE
polkit.addRule(function(action, subject) {
    var verb = action.lookup("verb");
    if (action.id == "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") == "screen-blank.service" &&
        (verb == "start" || verb == "stop") &&
        subject.user == "$3") {
        return polkit.Result.YES;
    }
});
RULE
  chmod 644 "$2"
else
  echo "Note: the tray icon will ask for your password each time."
fi
systemctl daemon-reload
systemctl enable screen-blank.service
systemctl restart screen-blank.service
ROOT

  mkdir -p "$APP/icons/hicolor/scalable/apps" "$USER_UNITS"
  ! has_kde || kde_timers_off $was_installed

  if /usr/bin/python3 -I -c 'from gi.repository import Gio' 2>/dev/null; then
    install -m 644 "$here/tray.py" "$APP/tray.py"
    install -m 644 "$here"/icons/hicolor/scalable/apps/*.svg "$APP/icons/hicolor/scalable/apps/"
    install -m 644 "$here/screen-blank-tray.service" "$USER_UNITS/screen-blank-tray.service"
    systemctl --user daemon-reload
    systemctl --user enable screen-blank-tray.service
    systemctl --user restart screen-blank-tray.service
    echo "Right-click the screen icon in the tray to turn the timer on or off."
  else
    echo "Note: no tray icon, because PyGObject is missing (python-gobject or python3-gi)."
    echo "Install that and run this again to get the icon."
  fi

  sleep 1
  systemctl is-active --quiet screen-blank.service ||
    stop "PROBLEM: the timer did not start. See: journalctl -u screen-blank.service"
  echo "Done. Leave the mouse and keyboard alone for 5 seconds to see it work."
}

# Everything is in functions so a half-finished download never runs half a script.
main() {
  [ "$(id -u)" != 0 ] || stop "Please run this as yourself, without sudo."
  command -v sudo >/dev/null || stop "This needs sudo."
  case "${1:-}" in
    "") install_all ;;
    uninstall) uninstall ;;
    *) stop "Usage: bash install.sh [uninstall]" ;;
  esac
}
main "$@"
