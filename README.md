# Miqat

**Free Forever · Open Source · Zero Tracking**

*Prayer-Anchored Focus & Content Guard for Linux*

Miqat is a native **PyQt6** desktop scheduler that shifts your daily routine automatically with prayer times across the seasons—while keeping fixed commitments (like university or work) pinned in place. It includes a prayer-aware Focus Timer, KWin Pre-Lock Workspaces, a 3-layer Content Guard with Calm Gate, and an optional local-only browser extension.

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
  - *Layer 3*: Bundled **Manifest V3 Miqat Guard** browser extension (v2.1.0 — hides/replaces sensitive media overlays on X/Twitter and removes the "Show" button) with an opt-in, token-authenticated `127.0.0.1:48731` desktop bridge for Focus-Tab blocking, live prayer status, Shorts usage sync, and Strict Cooldown sync.
  - *Calm Gate*: Soothing 4-2-6 breathing + slow pentatonic color-tone cool-down challenge (native Qt6 + Web Audio in the browser extension) required before weakening protection, tracking **Urges Overcome**.
- **🎮 Game Guard (Steam & Epic Games Blocker / Regulator)** *(v2.1.0)*: Monitors running game launchers and titles via `/proc` with a strict false-positive allowlist (browsers, editors, terminals, Miqat), supporting **Off**, **Hard Block**, and **Daily Budget & Schedule** modes (Focus Lock, pre-prayer buffer, and quiet hours), Flatpak-aware termination, dry-run detection testing, and Calm Gate protection against weakening rules or extending budgets.
- **📱 Short-Form Video Regulator (YouTube Shorts, Instagram Reels, TikTok, Facebook Reels)** *(v2.1.0)*: Built into the Miqat Guard extension (v2.1.0) with per-platform **Hide**, **Budget**, and **Off** modes, shared daily watch-time budget with grayscale warning at 80%, Focus Lock and pre-prayer curfews synced over the local desktop bridge, live desktop usage readout, and Calm Gate challenges before weakening limits or granting `+10 min` extensions.
- **In-App Auto-Updater with Rollback**: Checks GitHub Releases (`033A/miqat`), verifies all 13 managed modules with `py_compile` before swapping, creates automatic backups, and supports 1-click rollback without touching your user data.

---

## Quick Install (Linux)

```bash
curl -fsSL https://raw.githubusercontent.com/033A/miqat/main/install.sh | bash
```

Supports **Fedora (`dnf`)**, **Ubuntu / Debian (`apt`)**, **Arch (`pacman`)**, and **openSUSE (`zypper`)**.

### Miqat Guard Browser Extension (v2.1.0)

Pre-built Manifest V3 packages are attached to every [GitHub Release](https://github.com/033A/miqat/releases/latest), or can be generated directly inside **🛡️ Content Guard → Generate / Update Extension**:

- **Chrome / Edge / Brave / Chromium**: `miqat-guard-chromium-v2.1.0.zip`
- **Firefox**: `miqat-guard-firefox-v2.1.0.zip`

The extension works standalone with zero tracking and never phones home. See [`PRIVACY.md`](PRIVACY.md) for the full store-ready privacy policy.

---

## Usage

```bash
~/.local/bin/miqat.py
```

---

## Migrating from `amman-schedule`

Upgrading from the legacy `amman-schedule` name is **zero-data-loss**:

- Your existing schedule, history, notes, streaks, and settings are never deleted or overwritten by `install.sh`.
- If `~/.local/share/amman-schedule/` already exists, Miqat preserves and migrates your existing data automatically.
- `install.sh` replaces legacy desktop launchers (`amman-schedule.desktop`) with `miqat.desktop` while leaving your data directories untouched.

---

## Privacy

Miqat and the Miqat Guard browser extension collect **zero** personal data, analytics, or telemetry. Read the full policy in [`PRIVACY.md`](PRIVACY.md).

---

## Uninstall

```bash
rm -f ~/.local/bin/{miqat.py,focus_lock.py,scheduler_engine.py,timeline_ui.py,content_blocker.py,miqat-guard-helper.py,updater.py,location_prayer.py,i18n.py,calm_gate.py,bridge_server.py,package_extension.py,game_guard.py}
rm -f ~/.local/share/applications/miqat.desktop ~/.config/autostart/miqat.desktop
```

User data under `~/.local/share/miqat/` (and any legacy `~/.local/share/amman-schedule/`) is left intact unless you delete it manually.
