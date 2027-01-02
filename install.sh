#!/usr/bin/env bash
set -euo pipefail

REPO="${MIQAT_REPO:-033A/miqat}"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"
MODULES=(
  "miqat.py"
  "focus_lock.py"
  "scheduler_engine.py"
  "timeline_ui.py"
  "content_blocker.py"
  "miqat-guard-helper.py"
  "updater.py"
  "location_prayer.py"
  "i18n.py"
  "calm_gate.py"
  "bridge_server.py"
  "package_extension.py"
  "game_guard.py"
  "ui_theme.py"
  "platform_utils.py"
)
EXECUTABLES=("miqat.py" "miqat-guard-helper.py" "package_extension.py")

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
[[ -n "$TAR_URL" ]] || TAR_URL="https://github.com/${REPO}/archive/refs/heads/main.tar.gz"

info "Downloading from ${TAR_URL}..."
curl -fsSL "$TAR_URL" -o "$TMP_DIR/release.tar.gz"
tar -xzf "$TMP_DIR/release.tar.gz" -C "$TMP_DIR"

SRC_DIR="$(find "$TMP_DIR" -maxdepth 2 -name "miqat.py" -printf "%h\n" | head -n1)"
[[ -n "$SRC_DIR" ]] || error "Could not locate miqat.py inside archive."

info "Verifying Python syntax..."
for mod in "${MODULES[@]}"; do
  [[ -f "$SRC_DIR/$mod" ]] || error "Missing required module: $mod"
  python3 -m py_compile "$SRC_DIR/$mod"
done

info "Installing ${#MODULES[@]} modules to ${BIN_DIR}..."
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
mkdir -p "$BIN_DIR" "$APP_DIR" "$AUTOSTART_DIR" "$ICON_DIR"
for mod in "${MODULES[@]}"; do
  install -m 0644 "$SRC_DIR/$mod" "$BIN_DIR/$mod"
done
for exe in "${EXECUTABLES[@]}"; do
  chmod 0755 "$BIN_DIR/$exe"
done
python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import ui_theme; ui_theme.export_app_icon_svg()' "$BIN_DIR" || true

cat << DESKTOP > "$APP_DIR/miqat.desktop"
[Desktop Entry]
Name=Miqat
Comment=Free Forever · Open Source · Prayer-Anchored Focus & Content Guard
Exec=/usr/bin/python3 ${BIN_DIR}/miqat.py
StartupWMClass=miqat
Icon=miqat
Terminal=false
Type=Application
Categories=Utility;Office;
DESKTOP

sed 's|miqat.py|miqat.py --minimized|' \
  "$APP_DIR/miqat.desktop" > "$AUTOSTART_DIR/miqat.desktop"

# Remove legacy desktop launchers without touching user data directories.
rm -f "$APP_DIR/amman-schedule.desktop" "$AUTOSTART_DIR/amman-schedule.desktop"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
info "Installation complete! Launch Miqat from your app menu or run: ${BIN_DIR}/miqat.py"
