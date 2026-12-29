#!/usr/bin/env python3
"""Unit and offscreen UI smoke tests for Amman Prayer-Anchored Schedule."""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BIN_DIR = Path("/home/a033/.local/bin")
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import content_blocker as cb
import focus_lock as fl
import scheduler_engine as se
import timeline_ui as tu
import updater as upd


def _load_amman_module():
    spec = importlib.util.spec_from_file_location("amman_schedule_mod", BIN_DIR / "amman-schedule.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


AMMAN = _load_amman_module()


class TestSeasonalSolver(unittest.TestCase):
    def test_floating_tasks_shift_while_fixed_uni_stays_pinned(self):
        tasks = se.default_tasks()
        winter_mon = date(2026, 12, 21)
        summer_mon = date(2026, 6, 22)
        summer_sun = date(2026, 6, 21)

        p_winter = AMMAN.calc_amman_solar_fallback(winter_mon)
        p_summer_mon = AMMAN.calc_amman_solar_fallback(summer_mon)
        p_summer_sun = AMMAN.calc_amman_solar_fallback(summer_sun)

        s_winter = se.solve_day(winter_mon, p_winter, tasks)
        s_summer_mon = se.solve_day(summer_mon, p_summer_mon, tasks)
        s_summer_sun = se.solve_day(summer_sun, p_summer_sun, tasks)

        bw = {b["id"]: b for b in s_winter.blocks}
        bsm = {b["id"]: b for b in s_summer_mon.blocks}
        bss = {b["id"]: b for b in s_summer_sun.blocks}

        # Fixed University block stays locked at 06:30–13:00 (390..780)
        self.assertEqual((bw["uni"]["start"], bw["uni"]["end"]), (390, 780))
        self.assertEqual((bsm["uni"]["start"], bsm["uni"]["end"]), (390, 780))
        self.assertNotIn("uni", bss)  # Sunday is not a Mon/Wed uni day

        # Floating prayer-relative & prayer-window tasks shift significantly
        self.assertGreater(bw["fajr"]["start"] - bsm["fajr"]["start"], 60)
        self.assertGreater(bw["tahajjud"]["start"] - bsm["tahajjud"]["start"], 60)
        self.assertGreater(bsm["afternoon"]["start"] - bw["afternoon"]["start"], 30)
        self.assertGreater(bsm["isha"]["start"] - bw["isha"]["start"], 90)
        self.assertIn("sprech_pm", bw)
        self.assertEqual(bw["sprech_pm"]["mode"], "prayer_window")
        self.assertEqual(bw["uni"]["mode"], "fixed")

    def test_winter_fajr_collision_flagged(self):
        # Simulate late winter Fajr at 06:15 (375m) colliding with fixed 06:30 (390m) Uni block
        prayers = {
            "Fajr": 6 * 60 + 15,
            "Sunrise": 7 * 60 + 35,
            "Dhuhr": 12 * 60 + 30,
            "Asr": 15 * 60 + 0,
            "Maghrib": 17 * 60 + 15,
            "Isha": 18 * 60 + 40,
        }
        solved = se.solve_day(date(2026, 12, 21), prayers, se.default_tasks())
        self.assertTrue(len(solved.collisions) >= 1)
        bmap = {b["id"]: b for b in solved.blocks}
        self.assertTrue(bmap["uni"]["collision"])
        self.assertTrue(bmap["fajr"]["collision"] or bmap["shower"]["collision"])
        self.assertTrue(any("Collision" in badge for badge in solved.badges))


class TestRecommendations(unittest.TestCase):
    def test_dead_gap_730pm_task_moves_earlier(self):
        prayers = {
            "Fajr": 5 * 60 + 10,
            "Sunrise": 6 * 60 + 30,
            "Dhuhr": 12 * 60 + 25,
            "Asr": 15 * 60 + 0,
            "Maghrib": 17 * 60 + 15,
            "Isha": 18 * 60 + 40,
        }
        blocks = [
            {
                "id": "uni_study",
                "title": "Uni Studying",
                "desc": "",
                "cat": "uni",
                "start": 13 * 60,
                "end": 15 * 60,
                "focusable": True,
                "habit": "uni_study",
                "mode": "fixed",
                "flexible": False,
                "anchor_prayer": None,
                "offset_min": 0,
                "window": None,
                "priority": 1,
                "collision": False,
                "collision_with": [],
                "overridden": False,
                "duration_min": 120,
            },
            {
                "id": "sprech_video",
                "title": "SprechCard Video",
                "desc": "",
                "cat": "work",
                "start": 19 * 60 + 30,  # 7:30 PM
                "end": 20 * 60 + 30,
                "focusable": True,
                "habit": "sprechcard",
                "mode": "fixed",
                "flexible": True,
                "anchor_prayer": None,
                "offset_min": 0,
                "window": None,
                "priority": 1,
                "collision": False,
                "collision_with": [],
                "overridden": False,
                "duration_min": 60,
            },
        ]
        recs = se.generate_recommendations(blocks, prayers, bedtime=22 * 60 + 30)
        gap_recs = [r for r in recs if r.kind == "dead_gap" and r.task_id == "sprech_video"]
        self.assertEqual(len(gap_recs), 1)
        rec = gap_recs[0]
        self.assertEqual(rec.current_slot, (19 * 60 + 30, 20 * 60 + 30))
        self.assertLess(rec.suggested_slot[0], rec.current_slot[0])
        self.assertEqual(rec.suggested_slot[1] - rec.suggested_slot[0], 60)

        # Verify apply() for today and permanent
        data = {
            "tasks": [
                {
                    "id": "sprech_video",
                    "title": "SprechCard Video",
                    "desc": "",
                    "category": "work",
                    "duration_min": 60,
                    "days_of_week": [0, 1, 2, 3, 4, 5, 6],
                    "focusable": True,
                    "habit_key": "sprechcard",
                    "mode": "fixed",
                    "anchor_prayer": None,
                    "offset_min": 0,
                    "window": None,
                    "priority": 1,
                    "fixed_start": "19:30",
                    "fixed_end": "20:30",
                    "flexible": True,
                    "enabled": True,
                }
            ],
            "day_overrides": {},
        }
        today = date(2026, 12, 29)
        rec.apply(data, scope="today", target_date=today)
        self.assertIn(today.isoformat(), data["day_overrides"])
        self.assertIn("sprech_video", data["day_overrides"][today.isoformat()])
        # Permanent task still unchanged
        self.assertEqual(data["tasks"][0]["fixed_start"], "19:30")

        rec.apply(data, scope="permanent", target_date=today)
        t = data["tasks"][0]
        self.assertTrue(t["mode"] == "prayer_window" or t["fixed_start"] != "19:30")

    def test_prayer_split_detected(self):
        prayers = {
            "Fajr": 5 * 60,
            "Sunrise": 6 * 60 + 20,
            "Dhuhr": 12 * 60,
            "Asr": 15 * 60,
            "Maghrib": 17 * 60,
            "Isha": 18 * 60 + 30,
        }
        blocks = [
            {
                "id": "edit_vid",
                "title": "Edit Video",
                "desc": "",
                "cat": "work",
                "start": 16 * 60 + 50,  # Straddles Maghrib (17:00)
                "end": 17 * 60 + 50,
                "focusable": True,
                "habit": None,
                "mode": "fixed",
                "flexible": True,
                "anchor_prayer": None,
                "offset_min": 0,
                "window": None,
                "priority": 1,
                "collision": False,
                "collision_with": [],
                "overridden": False,
                "duration_min": 60,
            }
        ]
        recs = se.generate_recommendations(blocks, prayers, bedtime=22 * 60)
        self.assertTrue(any(r.kind == "prayer_split" and r.task_id == "edit_vid" for r in recs))

    def test_late_drift_detected(self):
        prayers = {
            "Fajr": 5 * 60,
            "Sunrise": 6 * 60 + 20,
            "Dhuhr": 12 * 60,
            "Asr": 15 * 60,
            "Maghrib": 17 * 60,
            "Isha": 18 * 60 + 30,
        }
        blocks = [
            {
                "id": "late_task",
                "title": "Late Task",
                "desc": "",
                "cat": "work",
                "start": 21 * 60 + 45,
                "end": 22 * 60 + 45,  # Past 22:00 bedtime
                "focusable": True,
                "habit": None,
                "mode": "fixed",
                "flexible": True,
                "anchor_prayer": None,
                "offset_min": 0,
                "window": None,
                "priority": 1,
                "collision": False,
                "collision_with": [],
                "overridden": False,
                "duration_min": 60,
            }
        ]
        recs = se.generate_recommendations(blocks, prayers, bedtime=22 * 60)
        self.assertTrue(any(r.kind == "late_drift" and r.task_id == "late_task" for r in recs))


class TestHostsParser(unittest.TestCase):
    def test_apply_idempotent_and_remove_preserves_other_entries(self):
        original = (
            "# Loopback entries; do not change.\n"
            "127.0.0.1   localhost localhost.localdomain\n"
            "::1         localhost\n"
            "192.168.1.50 nas.home\n"
        )
        first = cb.apply_hosts_block(original, ["example-adult.com", "https://www.test-x.org/page"])
        self.assertIn(cb.HOSTS_START_MARKER, first)
        self.assertIn(cb.HOSTS_END_MARKER, first)
        self.assertIn("0.0.0.0 example-adult.com", first)
        self.assertIn("0.0.0.0 www.example-adult.com", first)
        self.assertIn("0.0.0.0 test-x.org", first)
        self.assertIn("192.168.1.50 nas.home", first)

        # Idempotent re-apply replaces existing block cleanly with no duplicate markers
        second = cb.apply_hosts_block(first, ["other-blocked.net"])
        self.assertEqual(second.count(cb.HOSTS_START_MARKER), 1)
        self.assertEqual(second.count(cb.HOSTS_END_MARKER), 1)
        self.assertNotIn("example-adult.com", second)
        self.assertIn("0.0.0.0 other-blocked.net", second)
        self.assertIn("192.168.1.50 nas.home", second)

        active, domains = cb.parse_hosts_block_status(second)
        self.assertTrue(active)
        self.assertEqual(domains, ["other-blocked.net"])

        # Remove restores exact original text
        removed = cb.remove_hosts_block(second)
        self.assertEqual(removed, original)
        active_after, domains_after = cb.parse_hosts_block_status(removed)
        self.assertFalse(active_after)
        self.assertEqual(domains_after, [])


class TestMigrationAndStrictLock(unittest.TestCase):
    def test_backward_compatible_migration(self):
        legacy = {
            "days": {
                "2026-12-19": {
                    "done": {"fajr": True, "sprech_am": True},
                    "notes": {"fajr": "Masjid"},
                    "reflection": "Good day",
                    "focus_min": 26,
                }
            },
            "settings": {"pomo_work": 45, "notifications": True},
        }
        snapshot_days = json.loads(json.dumps(legacy["days"]))
        snapshot_settings = json.loads(json.dumps(legacy["settings"]))

        self.assertTrue(se.ensure_tasks_config(legacy))
        fl.ensure_workspace_config(legacy)
        self.assertTrue(cb.ensure_guard_config(legacy))

        self.assertEqual(legacy["days"], snapshot_days)
        self.assertEqual(legacy["settings"], snapshot_settings)
        self.assertIn("tasks", legacy)
        self.assertGreaterEqual(len(legacy["tasks"]), 10)
        self.assertIn("content_guard", legacy)
        self.assertIn("workplaces", legacy)

        # Second pass is a no-op
        self.assertFalse(se.ensure_tasks_config(legacy))
        self.assertFalse(cb.ensure_guard_config(legacy))

    def test_strict_cooldown_lock(self):
        now = datetime.now(timezone.utc)
        cfg = {"strict_mode": "cooldown", "cooldown_until": (now + timedelta(hours=2)).isoformat()}
        locked, rem = cb.is_strict_locked(cfg, now=now)
        self.assertTrue(locked)
        self.assertGreater(rem, 7000)

        expired = {"strict_mode": "cooldown", "cooldown_until": (now - timedelta(minutes=5)).isoformat()}
        locked2, rem2 = cb.is_strict_locked(expired, now=now)
        self.assertFalse(locked2)
        self.assertEqual(rem2, 0)


class TestGuardHelperAndDnsEval(unittest.TestCase):
    def test_helper_apply_hosts_verifies_markers(self):
        spec = importlib.util.spec_from_file_location("guard_helper_mod", BIN_DIR / "amman-guard-helper.py")
        helper = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(helper)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            hosts = tmp_dir / "hosts"
            hosts.write_text("127.0.0.1 localhost\n192.168.100.1 router.lan\n", encoding="utf-8")
            domains_file = tmp_dir / "domains.txt"
            domains_file.write_text("example-adult.com\ntest-block.org\n", encoding="utf-8")

            msg = helper.cmd_apply_hosts(str(domains_file), hosts_path=hosts)
            self.assertIn("verified", msg.lower())
            content = hosts.read_text(encoding="utf-8")
            self.assertIn(helper.HOSTS_START_MARKER, content)
            self.assertIn(helper.HOSTS_END_MARKER, content)
            self.assertIn("0.0.0.0 example-adult.com", content)
            self.assertIn("192.168.100.1 router.lan", content)

            rm_msg = helper.cmd_remove_hosts(hosts_path=hosts)
            self.assertIn("verified", rm_msg.lower())
            after = hosts.read_text(encoding="utf-8")
            self.assertNotIn(helper.HOSTS_START_MARKER, after)
            self.assertIn("192.168.100.1 router.lan", after)

    def test_helper_set_and_clear_dns_uses_uuid_and_con_up(self):
        import subprocess
        from unittest import mock

        spec = importlib.util.spec_from_file_location("guard_helper_mod2", BIN_DIR / "amman-guard-helper.py")
        helper = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(helper)

        uuid_val = "12345678-1234-5678-1234-567812345678"
        calls: list[list[str]] = []

        def fake_run(args: list[str]):
            calls.append(list(args))
            if args[:3] == ["-t", "-f", "UUID,DEVICE,TYPE"]:
                return subprocess.CompletedProcess(args, 0, f"{uuid_val}:wlp2s0:802-11-wireless\n", "")
            if args[:3] == ["-t", "-f", "UUID,NAME,DEVICE"]:
                return subprocess.CompletedProcess(args, 0, f"{uuid_val}:HomeWiFi:wlp2s0\n", "")
            return subprocess.CompletedProcess(args, 0, "", "")

        with mock.patch.object(helper, "_run_nmcli", side_effect=fake_run), mock.patch.object(
            helper, "_flush_dns_cache"
        ):
            msg_set = helper.cmd_set_dns("auto", "cloudflare_family")
            self.assertIn(uuid_val, msg_set)
            self.assertIn(["con", "mod", uuid_val, "ipv4.dns", "1.1.1.3 1.0.0.3", "ipv4.ignore-auto-dns", "yes", "ipv6.dns", "2606:4700:4700::1113 2606:4700:4700::1003", "ipv6.ignore-auto-dns", "yes"], calls)
            self.assertIn(["con", "up", uuid_val], calls)

            calls.clear()
            msg_clr = helper.cmd_clear_dns("HomeWiFi")
            self.assertIn(uuid_val, msg_clr)
            self.assertIn(["con", "mod", uuid_val, "ipv4.dns", "", "ipv4.ignore-auto-dns", "no", "ipv6.dns", "", "ipv6.ignore-auto-dns", "no"], calls)
            self.assertIn(["con", "up", uuid_val], calls)

    def test_parse_and_evaluate_live_dns_servers(self):
        unfiltered = cb._parse_nmcli_dev_show_dns("IP4.DNS[1]: 192.168.100.1\n")
        self.assertEqual(unfiltered, ["192.168.100.1"])
        self.assertEqual(cb._evaluate_dns_servers(unfiltered), (False, None, False))

        mixed = cb._parse_nmcli_dev_show_dns("IP4.DNS[1]:1.1.1.3\nIP4.DNS[2]:192.168.100.1\n")
        self.assertEqual(mixed, ["1.1.1.3", "192.168.100.1"])
        self.assertEqual(cb._evaluate_dns_servers(mixed), (False, "cloudflare_family", True))

        clean = cb._parse_nmcli_dev_show_dns("IP4.DNS[1]: 1.1.1.3\nIP4.DNS[2]: 1.0.0.3\n")
        self.assertEqual(clean, ["1.1.1.3", "1.0.0.3"])
        self.assertEqual(cb._evaluate_dns_servers(clean), (True, "cloudflare_family", False))


class TestUpdater(unittest.TestCase):
    def _make_tarball(self, path: Path, files: dict[str, str], top_dir: str = "amman-schedule-v1.1.0"):
        import io
        import tarfile

        with tarfile.open(path, "w:gz") as tf:
            for rel, content in files.items():
                raw = content.encode("utf-8")
                info = tarfile.TarInfo(name=f"{top_dir}/{rel}" if top_dir else rel)
                info.size = len(raw)
                tf.addfile(info, io.BytesIO(raw))

    def test_semver_comparison(self):
        self.assertTrue(upd.is_newer_version("v1.1.0", "1.0.0"))
        self.assertTrue(upd.is_newer_version("v1.0.10", "v1.0.2"))
        self.assertFalse(upd.is_newer_version("v1.0.0", "1.0.0"))
        self.assertFalse(upd.is_newer_version("0.9.9", "1.0.0"))
        self.assertTrue(upd.is_newer_version("v2.0.0-beta.1", "1.9.9"))
        self.assertEqual(upd.parse_version("v1.0.10"), (1, 0, 10))

    def test_github_release_payload_and_checker_mock(self):
        import urllib.error
        from unittest import mock

        payload = {
            "tag_name": "v1.2.3",
            "body": "Bug fixes and speedups",
            "html_url": "https://github.com/033A/amman-schedule/releases/tag/v1.2.3",
            "tarball_url": "https://api.github.com/repos/033A/amman-schedule/tarball/v1.2.3",
            "assets": [
                {
                    "name": "amman-schedule-1.2.3.tar.gz",
                    "browser_download_url": "https://github.com/033A/amman-schedule/releases/download/v1.2.3/amman-schedule-1.2.3.tar.gz",
                }
            ],
        }
        info = upd.parse_release_payload(payload)
        self.assertEqual(info.version, "1.2.3")
        self.assertTrue(info.download_url.endswith("amman-schedule-1.2.3.tar.gz"))

        payload_no_asset = dict(payload, assets=[])
        info2 = upd.parse_release_payload(payload_no_asset)
        self.assertEqual(info2.download_url, payload["tarball_url"])

        # Mocked UpdateChecker emitting update_available
        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(payload).encode("utf-8")

        checker = upd.UpdateChecker(repo="033A/amman-schedule", current_version="1.0.0")
        got_rel: list = []
        checker.update_available.connect(lambda r: got_rel.append(r))
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
            checker.run()
        self.assertEqual(len(got_rel), 1)
        self.assertEqual(got_rel[0].version, "1.2.3")

        # Mocked 404 fails gracefully without crashing
        checker404 = upd.UpdateChecker(repo="033A/amman-schedule", current_version="1.0.0")
        errs: list[str] = []
        checker404.check_failed.connect(lambda e: errs.append(e))
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.HTTPError("https://example", 404, "Not Found", {}, None),
        ):
            checker404.run()
        self.assertEqual(len(errs), 1)
        self.assertIn("404", errs[0])

    def test_atomic_install_backup_perms_and_data_untouched(self):
        import os
        import stat

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            app_dir = root / "share"
            backups_dir = app_dir / "backups"
            bin_dir.mkdir()
            app_dir.mkdir()

            data_json = app_dir / "data.json"
            data_json.write_text('{"marker": "keep-me"}', encoding="utf-8")

            (bin_dir / "amman-schedule.py").write_text("VER = '1.0.0'\n", encoding="utf-8")
            (bin_dir / "amman-guard-helper.py").write_text("HELPER = '1.0.0'\n", encoding="utf-8")
            (bin_dir / "scheduler_engine.py").write_text("ENGINE = '1.0.0'\n", encoding="utf-8")
            os.chmod(bin_dir / "amman-schedule.py", 0o755)
            os.chmod(bin_dir / "amman-guard-helper.py", 0o755)
            os.chmod(bin_dir / "scheduler_engine.py", 0o644)

            tar_path = root / "release.tar.gz"
            self._make_tarball(
                tar_path,
                {
                    "amman-schedule.py": "VER = '1.1.0'\n",
                    "amman-guard-helper.py": "HELPER = '1.1.0'\n",
                    "scheduler_engine.py": "ENGINE = '1.1.0'\n",
                },
            )

            installed, bdir = upd.install_from_tarball(
                tar_path, bin_dir=bin_dir, backups_dir=backups_dir, current_version="1.0.0"
            )
            self.assertEqual(set(installed), {"amman-schedule.py", "amman-guard-helper.py", "scheduler_engine.py"})
            self.assertTrue(bdir.is_dir())
            self.assertIn("1.1.0", (bin_dir / "amman-schedule.py").read_text(encoding="utf-8"))
            self.assertIn("1.0.0", (bdir / "amman-schedule.py").read_text(encoding="utf-8"))

            mode_main = stat.S_IMODE((bin_dir / "amman-schedule.py").stat().st_mode)
            mode_helper = stat.S_IMODE((bin_dir / "amman-guard-helper.py").stat().st_mode)
            mode_engine = stat.S_IMODE((bin_dir / "scheduler_engine.py").stat().st_mode)
            self.assertEqual(mode_main, 0o755)
            self.assertEqual(mode_helper, 0o755)
            self.assertEqual(mode_engine, 0o644)
            self.assertEqual(data_json.read_text(encoding="utf-8"), '{"marker": "keep-me"}')

            # Rollback restores v1.0.0 cleanly and preserves executable bits
            bname, restored = upd.rollback_last_update(bin_dir=bin_dir, backups_dir=backups_dir)
            self.assertEqual(bname, bdir.name)
            self.assertIn("amman-schedule.py", restored)
            self.assertIn("1.0.0", (bin_dir / "amman-schedule.py").read_text(encoding="utf-8"))
            self.assertEqual(stat.S_IMODE((bin_dir / "amman-schedule.py").stat().st_mode), 0o755)
            self.assertEqual(data_json.read_text(encoding="utf-8"), '{"marker": "keep-me"}')

    def test_broken_py_aborts_install_and_blocks_traversal(self):
        import py_compile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            backups_dir = root / "backups"
            bin_dir.mkdir()
            (bin_dir / "amman-schedule.py").write_text("VER = '1.0.0'\n", encoding="utf-8")

            bad_tar = root / "bad.tar.gz"
            self._make_tarball(
                bad_tar,
                {
                    "amman-schedule.py": "def broken(:\n",
                },
            )
            with self.assertRaises(py_compile.PyCompileError):
                upd.install_from_tarball(bad_tar, bin_dir=bin_dir, backups_dir=backups_dir)

            # Original untouched and no backup created
            self.assertEqual((bin_dir / "amman-schedule.py").read_text(encoding="utf-8"), "VER = '1.0.0'\n")
            self.assertFalse(upd.has_backup(backups_dir))

            # Path traversal entry rejected
            evil_tar = root / "evil.tar.gz"
            self._make_tarball(evil_tar, {"../../evil.py": "print('bad')\n"}, top_dir="")
            with self.assertRaises(RuntimeError):
                upd.install_from_tarball(evil_tar, bin_dir=bin_dir, backups_dir=backups_dir)

    def test_should_auto_check_interval(self):
        now = datetime.now(timezone.utc)
        self.assertTrue(upd.should_auto_check({"auto_check_updates": True, "last_update_check": None}, now=now))
        self.assertFalse(upd.should_auto_check({"auto_check_updates": False, "last_update_check": None}, now=now))
        recent = (now - timedelta(hours=2)).isoformat()
        old = (now - timedelta(hours=7)).isoformat()
        self.assertFalse(upd.should_auto_check({"auto_check_updates": True, "last_update_check": recent}, now=now))
        self.assertTrue(upd.should_auto_check({"auto_check_updates": True, "last_update_check": old}, now=now))


class TestOffscreenUISmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_season_slider_debounced_and_zero_rebuild_tick(self):
        from PyQt6.QtCore import QEventLoop, QTimer

        bar = tu.SeasonPreviewBar(date(2026, 3, 1))
        emitted: list[date] = []
        bar.date_selected.connect(lambda d: emitted.append(d))

        # Rapid slider scrubs should coalesce into a single emission after 120ms
        for doy in (10, 50, 120, 172):
            bar._slider.setValue(doy)
        self.assertEqual(len(emitted), 0)

        loop = QEventLoop()
        QTimer.singleShot(220, loop.quit)
        loop.exec()
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0], date(2026, 6, 21))

        # Zero-rebuild update_now preserves card widget instances
        prayers = AMMAN.calc_amman_solar_fallback(date(2026, 12, 21))
        solved = se.solve_day(date(2026, 12, 21), prayers, se.default_tasks())
        tl = tu.PrayerTimelineWidget()
        tl.set_day(solved, {"done": {}, "notes": {}}, now_min=400)
        ids_before = [id(c) for c in tl._block_cards]
        self.assertGreater(len(ids_before), 0)
        tl.update_now(401)
        tl.update_now(405)
        ids_after = [id(c) for c in tl._block_cards]
        self.assertEqual(ids_before, ids_after)
        bar.close()
        tl.close()

    def test_full_app_smoke_with_temp_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            orig_data = AMMAN.DATA_FILE
            orig_cache = AMMAN.CACHE_FILE
            orig_app_dir = AMMAN.APP_DIR
            AMMAN.APP_DIR = tmp_dir
            AMMAN.DATA_FILE = tmp_dir / "data.json"
            AMMAN.CACHE_FILE = tmp_dir / "prayer_cache.json"
            # Seed legacy data.json to verify migration on startup
            AMMAN.DATA_FILE.write_text(
                json.dumps({
                    "days": {"2026-12-20": {"done": {"fajr": True}, "notes": {}, "reflection": "", "focus_min": 15}},
                    "settings": {"pomo_work": 30},
                }),
                encoding="utf-8",
            )
            win = None
            try:
                win = AMMAN.AmmanScheduleApp()
                # Avoid network requests during test
                win._fetch_prayers_async = lambda d: None
                self.assertEqual(win.tabs.count(), 6)
                self.assertEqual(win.tabs.tabText(5), "🛡️ Content Guard")
                self.assertIsNotNone(win.update_banner)
                self.assertIsNotNone(win.txt_update_repo)
                self.assertIsNotNone(win.chk_auto_update)
                self.assertIsNotNone(win.btn_check_update)
                self.assertIsNotNone(win.btn_rollback_update)

                # Switch between Winter and Summer dates via SeasonPreviewBar
                win._load_date(date(2026, 12, 21))
                w_fajr = next(b["start"] for b in win.current_blocks if b["id"] == "fajr")
                w_uni = next(b for b in win.current_blocks if b["id"] == "uni")

                win._load_date(date(2026, 6, 22))
                s_fajr = next(b["start"] for b in win.current_blocks if b["id"] == "fajr")
                s_uni = next(b for b in win.current_blocks if b["id"] == "uni")

                self.assertGreater(w_fajr - s_fajr, 60)
                self.assertEqual((w_uni["start"], w_uni["end"]), (390, 780))
                self.assertEqual((s_uni["start"], s_uni["end"]), (390, 780))

                # Construct TaskEditorDialog & RecommendationBanner cleanly
                dlg = tu.TaskEditorDialog(None, parent=win)
                new_t = dlg.get_task_dict()
                self.assertIn("id", new_t)
                self.assertIn("mode", new_t)
                dlg.close()

                # Check migration persisted to temp data.json
                saved = json.loads(AMMAN.DATA_FILE.read_text(encoding="utf-8"))
                self.assertIn("tasks", saved)
                self.assertIn("content_guard", saved)
                self.assertIn("2026-12-20", saved["days"])
            finally:
                if win is not None:
                    win.ticker.stop()
                    win._startup_update_timer.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                AMMAN.APP_DIR = orig_app_dir
                AMMAN.DATA_FILE = orig_data
                AMMAN.CACHE_FILE = orig_cache


if __name__ == "__main__":
    unittest.main()
