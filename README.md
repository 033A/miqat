# Prayer-Anchored Schedule (`amman-schedule`)

A native **PyQt6** desktop scheduler for Linux that shifts your daily routine automatically with prayer times across the seasons—while keeping fixed commitments (like university or work) pinned in place.

Zero external Python dependencies beyond PyQt6.

---

## Features

- **Worldwide Prayer-Anchored Timeline**: IP auto-detection or OpenStreetMap city search, all **23 AlAdhan calculation methods**, Shafi/Hanafi Asr schools, high-latitude clamping (UK, Scandinavia, Canada), and an offline DST-aware solar fallback.
- **Floating vs. Fixed Tasks**: Anchor tasks relative to prayers (`Fajr - 40m`), float them inside prayer windows (`Asr → Maghrib`), or pin them to fixed clock times. Preview seasonal shifts across the year with the **Season Preview** slider.
- **Smart Day-Filling Recommendations**: Detects dead gaps, prayer splits, and late-night drift with 1-click suggestions to move tasks for today or permanently.
- **7 Languages + Native RTL**: English, العربية (RTL), Deutsch, Türkçe, Français, Bahasa Indonesia, and اردو (RTL).
- **Focus Timer + KWin Pre-Lock Workspaces** *(KDE Plasma 6)*: Custom Work/Rest Pomodoro timer with **"Fit before Prayer"** and a Discord-style multi-workspace window locker via KWin D-Bus.
- **3-Layer Content Guard + Calm Gate**:
  - *Layer 1*: Family-safe DNS (`1.1.1.3` / CleanBrowsing via `nmcli`) + managed `/etc/hosts` blocklist via `pkexec`, with live leak and browser DoH detection.
  - *Layer 2*: Active KWin window-caption guard with strict cooldown unlock.
  - *Layer 3*: Bundled **Manifest V3 X/Twitter Sensitive Media Guard** browser extension (hides/replaces adult media overlays and removes the "Show" button) with a secure `127.0.0.1` desktop bridge for Focus-Tab blocking, live prayer status, and Strict Cooldown sync.
  - *Calm Gate*: Soothing 4-2-6 breathing + slow pentatonic color-tone cool-down challenge (native Qt6 + Web Audio in the browser extension) required before weakening protection, tracking **Urges Overcome**.
- **In-App Auto-Updater**: Checks GitHub Releases, verifies new modules with `py_compile` before swapping, creates automatic backups, and supports 1-click rollback without touching `data.json`.

---

## Quick Install (Linux)

~~~bash
curl -fsSL https://raw.githubusercontent.com/033A/amman-schedule/main/install.sh | bash
~~~

Supports **Fedora (`dnf`)**, **Ubuntu / Debian (`apt`)**, **Arch (`pacman`)**, and **openSUSE (`zypper`)**.

### X Guard Browser Extension

Pre-built Manifest V3 packages (`x-guard-chromium-*.zip` for Chrome/Edge/Brave and `x-guard-firefox-*.zip` for Firefox) are attached to every [GitHub Release](https://github.com/033A/amman-schedule/releases/latest), or can be generated directly inside **🛡️ Content Guard → Generate / Update Extension**.

---

## Usage

~~~bash
~/.local/bin/amman-schedule.py
~~~

## Uninstall

~~~bash
rm -f ~/.local/bin/{amman-schedule.py,focus_lock.py,scheduler_engine.py,timeline_ui.py,content_blocker.py,amman-guard-helper.py,updater.py,location_prayer.py,i18n.py,calm_gate.py,bridge_server.py,package_extension.py}
rm -f ~/.local/share/applications/amman-schedule.desktop ~/.config/autostart/amman-schedule.desktop
~~~
