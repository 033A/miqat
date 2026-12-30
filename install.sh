#!/usr/bin/env bash
set -euo pipefail

REPO="${AMMAN_SCHEDULE_REPO:-033A/amman-schedule}"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"
MODULES=(
  "amman-schedule.py"
  "focus_lock.py"
  "scheduler_engine.py"
  "timeline_ui.py"
  "content_blocker.py"
  "amman-guard-helper.py"
  "updater.py"
  "location_prayer.py"
  "i18n.py"
  "calm_gate.py"
  "bridge_server.py"
  "package_extension.py"
)
EXECUTABLES=("amman-schedule.py" "amman-guard-helper.py" "package_extension.py")

info()  { printf "\033[1;36m==>\033[0m %s\n" "$*"; }
warn()  { printf "\033[1;33m[!]\033[0m %s\n" "$*"; }
error() { printf "\033[1;31m[x]\033[0m %s\n" "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || error "curl is required."
command -v tar  >/dev/null 2>&1 || error "tar is required."
command -v python3 >/dev/null 2>&1 || error "python3 is required."

if ! (python3 -c "import PyQt6" >/dev/null 2>&1 && command -v notify-send >/dev/null 2>&1); then
  info "Installing PyQt6 and libnotify..."
  if command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y python3-pyqt6 libnotify
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y python3-pyqt6 libnotify-bin
  elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm python-pyqt6 libnotify
  elif command -v zypper >/dev/null 2>&1; then
    sudo zypper install -y python3-qt6 libnotify-tools
  else
    warn "Unknown package manager. Please install PyQt6 and libnotify manually."
  fi
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

TAR_URL="$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" 2>/dev/null \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("tarball_url",""))' 2>/dev/null || true)"
[[ -n "$TAR_URL" ]] \vert{}\vert{} TAR_URL="https://github.com/${REPO}/archive/refs/heads/main.tar.gz"

info "Downloading from ${TAR_URL}..."
curl -fsSL "$TAR_URL" -o "$TMP_DIR/release.tar.gz"
tar -xzf "$TMP_DIR/release.tar.gz" -C "$TMP_DIR"

SRC_DIR="$(find "$TMP_DIR" -maxdepth 2 -name "amman-schedule.py" -printf "%h\n" | head -n1)"
[[ -n "$SRC_DIR" ]] || error "Could not locate amman-schedule.py inside archive."

info "Verifying Python syntax..."
for mod in "${MODULES[@]}"; do
  [[ -f "$SRC_DIR/$mod" ]] || error "Missing required module: $mod"
  python3 -m py_compile "$SRC_DIR/$mod"
done

info "Installing 12 modules to ${BIN_DIR}..."
mkdir -p "$BIN_DIR" "$APP_DIR" "$AUTOSTART_DIR"
for mod in "${MODULES[@]}"; do
  install -m 0644 "$SRC_DIR/$mod" "$BIN_DIR/$mod"
done
for exe in "${EXECUTABLES[@]}"; do
  chmod 0755 "$BIN_DIR/$exe"
done

cat << DESKTOP > "$APP_DIR/amman-schedule.desktop"
[Desktop Entry]
Name=Prayer-Anchored Schedule
Comment=Worldwide prayer-anchored daily schedule, focus lock & content guard
Exec=/usr/bin/python3 ${BIN_DIR}/amman-schedule.py
Icon=clock
Terminal=false
Type=Application
Categories=Utility;Office;
DESKTOP

sed 's|amman-schedule.py|amman-schedule.py --minimized|' \
  "$APP_DIR/amman-schedule.desktop" > "$AUTOSTART_DIR/amman-schedule.desktop"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
info "Installation complete! Launch from your app menu or run: ${BIN_DIR}/amman-schedule.py"
