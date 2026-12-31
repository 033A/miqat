# Contributing to Miqat

Thank you for contributing to **Miqat**.

## Running Locally & Testing

Miqat uses only the Python standard library and PyQt6 (no third-party Python or JS runtime dependencies).

Before opening a pull request, please verify:

```bash
# Syntax check all 14 Python modules
python3 -m py_compile \
  miqat.py miqat-guard-helper.py focus_lock.py scheduler_engine.py \
  timeline_ui.py content_blocker.py updater.py location_prayer.py \
  i18n.py calm_gate.py bridge_server.py package_extension.py \
  game_guard.py ui_theme.py

# Run full unit & offscreen UI test suite
TMP_HOME=$(mktemp -d)
HOME="$TMP_HOME" QT_QPA_PLATFORM=offscreen python3 test_miqat.py -v
rm -rf "$TMP_HOME"

# Verify MV3 extension packaging and CSP checks
python3 package_extension.py --dist /tmp/miqat-dist --no-mirror
```

If you add or change UI strings, update all 7 supported languages in `i18n.py` (`en`, `ar`, `de`, `tr`, `fr`, `id`, `ur`).

## Contributor License & Relicensing Terms

The upstream Miqat Linux desktop codebase is licensed under the **GNU General Public License v3.0 (GPL-3.0)** (see [`LICENSE`](LICENSE)).

By submitting a pull request, patch, issue snippet, or other contribution to this repository, you agree that you grant the project author (**Ahmed Al-Khatib / 033A**) a perpetual, worldwide, non-exclusive, irrevocable, royalty-free copyright and patent license to use, reproduce, modify, distribute, and **relicense or dual-license** your contribution under any terms — including for official mobile/Android releases and app store distributions.

You retain copyright to your original contribution.

## Trademark & Branding Notice

The **Miqat** name, wordmark, and emblem (`miqat.svg` and derived icons) remain reserved to the author (**Ahmed Al-Khatib / 033A**).

You are welcome to fork and modify the source code under GPLv3, provided that third-party forks and redistributed builds use a distinct application name and icon so users are not confused with official Miqat releases.
