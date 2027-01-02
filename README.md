# Miqat

**Free Forever · Open Source · Zero Tracking · Linux & Windows**

*Cross-platform adaptive scheduler, focus lock, and distraction guard built with PyQt6 and zero bloat.*

Miqat (`v2.3.0`) is a native **PyQt6** desktop scheduler that dynamically anchors your daily routine around your chosen rhythm—Islamic prayer times, science-based solar/circadian anchors, or custom fixed clock times—while keeping pinned commitments locked in place. It combines a 3-day schedule engine, portable `.json` presets, Calm Gate cognitive cool-down, system-level Content Guard, Game Guard, and the companion **Miqat Guard** Manifest V3 browser extension over a loopback-only authenticated bridge.

Zero external Python runtime dependencies beyond **PyQt6** (plus `tzdata` on Windows for full offline IANA DST timezones).

---

## 3 Daily Rhythm Modes

Switch rhythms live in **Settings** or during first-run onboarding—your tasks stay intact and automatically re-anchor:

1. **Prayer-Anchored Mode *(Default)*** — Fetches today's real prayer times (**Fajr, Dhuhr, Asr, Maghrib, Isha**) with IP auto-detection or OpenStreetMap city search, all **23 AlAdhan calculation methods**, Shafi/Hanafi Asr schools, high-latitude clamping (UK, Scandinavia, Canada), and an automatic offline DST-aware solar fallback.
2. **Circadian / Solar Mode** — Secular, science-based 5-anchor solar rhythm computed offline from your location: **Sunrise → Solar Noon → Afternoon Dip → Sunset → Wind-Down**.
3. **Fixed Clock Mode** — Five user-editable clock anchors with 1-click presets (**Early Bird**, **Standard**, **Night Owl**) for consistent non-solar schedules.

---

## 3-Day Schedule & Portable Presets

- **Three Day Profiles**: Separate schedules for **Work Days**, **Friday (Jumu'ah)** *(Prayer mode)*, and **Days Off**.
- **Flexible Work Week**: 1-click **Sun–Thu** or **Mon–Fri** presets plus custom weekday toggles.
- **Today Override**: Flip today to a Work Day or Day Off in 1 click without changing your weekly rule (automatically resets at midnight).
- **Floating vs. Fixed Tasks**: Anchor tasks relative to an anchor (`Fajr - 40m`), float them inside a window (`Asr → Maghrib`), or pin them to fixed clock times.
- **Smart Day-Filling Recommendations**: Detects dead gaps, anchor splits, and late-night drift with 1-click suggestions to rebalance today or permanently.
- **5 Built-In Starter Presets**: *Balanced Routine*, *University Student*, *Developer / Remote Worker*, *9-to-5 Worker*, and *Blank (Anchors Only)*.
- **Custom Presets & Export/Import**: Save custom 3-day schedules and share portable `.json` preset files across devices (ready for future mobile sync).
- **First-Run Onboarding**: Guided picker for new installs while existing users migrate seamlessly with zero data loss.

---

## Distraction Guard & Anti-Bypass Suite

- **🧘 Calm Gate** — Soothing 4-2-6 breathing ring plus a slow pentatonic color-and-tone echo challenge (native PyQt6 + Web Audio API in the browser extension) required before pausing guards, removing custom rules, extending budgets, or unlocking tamper locks. Tracks **Urges Overcome**.
- **🛡️ Content Guard** —
  - *System / Network Layer*: Managed hosts-file blocklist (`# MIQAT-BLOCK-START` ... `# MIQAT-BLOCK-END`) applied via `pkexec` on Linux (alongside NetworkManager family-safe DNS: `1.1.1.3` / CleanBrowsing + live leak & DoH detection) or elevated UAC PowerShell + `ipconfig /flushdns` on Windows.
  - *Domain, Search-Query & X/Twitter Filtering*: Curated adult/NSFW domain list (`mylust.com` and major tube/mirror/cam/NSFW sites), explicit search-query filtering (`?q=`, `?search=`, `?p=` including `footjob` and related explicit terms), and X/Twitter sensitive-media overlay + keyword blocking (strips the *"Show"* button and locks the sensitive-content setting OFF).
  - *Custom Blocklist Editor*: Adding custom domains or keywords is instant (syncs to hosts, KWin, and the extension bridge); removing or disabling any entry requires passing the **Calm Gate**.
- **🗂️ Tab-Only Enforcement** — Detecting a blocked domain, explicit search query, or exhausted short-form route closes **only the offending browser tab** (`chrome.tabs.remove` when multiple tabs are open) and navigates the last open tab safely to the Calm Gate page—**never** closing or killing Edge, Chrome, Chromium, Firefox, or Brave. Choose **Close Tab** *(default)* or **Show Calm Gate Page** right in the extension popup.
- **📱 Short-Form Video Regulator** — Built into Miqat Guard (`v2.3.0`) for **YouTube Shorts**, **Instagram Reels**, **TikTok**, and **Facebook Reels**: per-platform **Hide**, **Budget**, and **Off** modes, shared daily watch-time budget with 80% grayscale wind-down warning, Focus Lock & pre-prayer/pre-anchor curfews, SPA navigation interception without page reloads, and reliable **local-midnight rollover** across both desktop and extension.
- **🎮 Game Guard (Steam & Epic Games)** — Tracks and regulates Steam, Epic Games / Heroic, and custom game executables on **Linux** (`/proc` scan + Flatpak-aware `SIGTERM`/`SIGKILL`) and **Windows** (`tasklist /FO CSV /NH` + `taskkill /F /IM`), with strict allowlists protecting browsers, editors, terminals, and Miqat. Supports **Off**, **Hard Block**, and **Daily Budget & Schedule** modes (5m/1m warnings, Focus Lock, prayer/anchor buffers, quiet hours, and Calm Gate extensions).
- **🔒 Strict Tamper Lock & Watchdog** —
  - *Managed Browser Policies*: 1-click lock writing root-owned policies on Linux (`/etc/opt/edge/policies/managed/miqat_guard.json`, `/etc/opt/chrome/policies/managed/miqat_guard.json`, `/etc/firefox/policies/policies.json`) or HKLM Registry policies (`HKLM\SOFTWARE\Policies\Microsoft\Edge`, `HKLM\SOFTWARE\Policies\Google\Chrome`) plus Firefox `distribution\policies.json` on Windows. Unlocking **always** requires passing the 5-level **Calm Gate**.
  - *Desktop Anti-Bypass & Watchdog*: Closing the window minimizes to tray while Tamper Lock is active; quitting from the tray/menu requires passing the 5-level Calm Gate. Optional 1-click watchdog registers a `systemd --user` service (`Restart=always`, `RestartSec=2`) on Linux or a Windows Task Scheduler logon task + `HKCU\...\Run` entry on Windows.
- **⏱️ Focus Timer & KWin Pre-Lock Workspaces** *(KDE Plasma 6)* — Custom Work/Rest Pomodoro timer with *"Fit before Prayer/Anchor"* and a multi-workspace window locker via KWin D-Bus (never closes browser windows).
- **🔄 In-App Auto-Updater with Rollback** — Checks GitHub Releases (`033A/miqat`). On Linux source installs, syntax-checks all 15 managed modules with `py_compile` before atomic replacement and supports 1-click rollback. In frozen Windows `Miqat.exe` builds, downloads the latest release executable safely without touching `%APPDATA%\Miqat\data.json`.

---

## Design, Themes & Languages

- **6 Live Themes** *(zero restart, synced live to the Miqat Guard extension via `127.0.0.1:48731`)*:
  - *Nocturnal Emerald* (Dark Default)
  - *Warm Daylight* (Editorial Light)
  - *Frosted Aurora* (Twilight Glass Dark)
  - *Desert Dusk* (Warm Eye-Care Dark)
  - *Andalusian Cobalt* (Crisp Ceramic Light)
  - *OLED Stealth* (Pure AMOLED Black)
- **7 Languages with Full RTL Support**:
  - English (`en`), العربية (`ar` — RTL), Deutsch (`de`), Türkçe (`tr`), Français (`fr`), Bahasa Indonesia (`id`), and اردو (`ur` — RTL).

---

## Installation

### Linux (Python 3.10+ & PyQt6)

Clone the repository and run the installer:

```bash
git clone https://github.com/033A/miqat.git
cd miqat
./install.sh
```

Or install directly via `curl`:

```bash
curl -fsSL https://raw.githubusercontent.com/033A/miqat/main/install.sh | bash
```

Supports **Fedora (`dnf`)**, **Ubuntu / Debian (`apt`)**, **Arch (`pacman`)**, and **openSUSE (`zypper`)**. Launch from your app menu or run:

```bash
~/.local/bin/miqat.py
```

### Windows

**Option A — Standalone Executable *(Recommended)***

1. Download **`Miqat.exe`** (and optional `Miqat.exe.sha256`) from the latest [GitHub Release](https://github.com/033A/miqat/releases/latest).
2. Double-click `Miqat.exe` to launch.
   > **SmartScreen Note:** Because open-source community builds are not code-signed, Windows Defender SmartScreen may show *"Windows protected your PC"*. Click **More info → Run anyway** (you can verify the download against `Miqat.exe.sha256` first).

**Option B — Run from Source (Python 3.10+)**

```powershell
git clone https://github.com/033A/miqat.git
cd miqat
pip install PyQt6 tzdata
python miqat.py
```

### Miqat Guard Browser Extension (`v2.3.0`)

Pre-built Manifest V3 packages are attached to every [GitHub Release](https://github.com/033A/miqat/releases/latest), or can be generated directly inside **Content Guard → Generate / Update Extension**:

- **Chrome / Edge / Brave / Chromium**: `miqat-guard-chromium-v2.3.0.zip`
  - Unpack and load via `chrome://extensions` or `edge://extensions` → **Developer mode** → **Load unpacked**.
- **Firefox**: `miqat-guard-firefox-v2.3.0.zip`
  - Load temporarily via `about:debugging#/runtime/this-firefox` (or install signed AMO build when available).
- **iOS (Orion Browser)**: **Orion Browser** supports desktop Chrome and Firefox extensions on iOS—import the `.zip` package in Orion's Extensions settings to run Miqat Guard standalone on iPhone/iPad.

---

## Privacy & Local-First Architecture

Miqat is strictly local-first with **zero** accounts, analytics, ads, or telemetry:

- **Linux user data:** `~/.local/share/miqat/data.json`
- **Windows user data:** `%APPDATA%\Miqat\data.json`
- **Localhost bridge:** Loopback-only (`127.0.0.1:48731`) HTTP bridge hardened with `Host` DNS-rebinding checks, extension `Origin` allowlisting, CORS preflight/PNA support, and constant-time `X-Bridge-Token` authentication.
- **Zero-data-loss migration:** Upgrading from older versions (including legacy `amman-schedule` configs) preserves all tasks, history, streaks, tokens, and guard settings automatically.

See [`PRIVACY.md`](PRIVACY.md) for the full store-ready privacy policy.

---

## Roadmap

- **Native Android App (Google Play):** Prayer/circadian/fixed scheduling sharing the exact portable `.json` preset format, plus `AccessibilityService`-based app/browser blocking and Calm Gate cool-down.
- **iOS Companion:** Mobile schedule sync and Screen Time / Safari Web Extension integration alongside existing Orion Browser support.

---

## Uninstall

**Linux:**

```bash
rm -f ~/.local/bin/{miqat.py,focus_lock.py,scheduler_engine.py,timeline_ui.py,content_blocker.py,miqat-guard-helper.py,updater.py,location_prayer.py,i18n.py,calm_gate.py,bridge_server.py,package_extension.py,game_guard.py,ui_theme.py,platform_utils.py}
rm -f ~/.local/share/applications/miqat.desktop ~/.config/autostart/miqat.desktop ~/.local/share/icons/hicolor/scalable/apps/miqat.svg
```

**Windows:**

- Remove Browser Policy Lock & Watchdog inside **Content Guard** first (if enabled).
- Delete `Miqat.exe` (and optionally `%APPDATA%\Miqat\` if you want to erase local data).

User data under `~/.local/share/miqat/` or `%APPDATA%\Miqat\` is preserved unless removed manually.

---

## License & Contributions

Miqat is free and open-source software licensed under the **GNU General Public License v3.0 (GPL-3.0)**. See [`LICENSE`](LICENSE) for the full license text.

**Copyright © 2026 Ahmed Al-Khatib (`033A`)**

Official mobile builds (including Google Play / App Store releases) and the **Miqat** name and emblem are reserved to the author. Contributions (code, translations, bug reports) are welcome—please read [`CONTRIBUTING.md`](CONTRIBUTING.md) before opening a pull request.
