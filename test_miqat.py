#!/usr/bin/env python3
"""Unit and offscreen UI smoke tests for Miqat."""
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parent
BIN_DIR = _HERE if (_HERE / "miqat.py").is_file() else (Path.home() / ".local" / "bin")
if str(BIN_DIR) not in sys.path:
    sys.path.insert(0, str(BIN_DIR))

import bridge_server as bs
import calm_gate as cg
import content_blocker as cb
import focus_lock as fl
import game_guard as gg
import i18n
import location_prayer as lp
import package_extension as pkg
import platform_utils as pu
import scheduler_engine as se
import timeline_ui as tu
import ui_theme as ut
import updater as upd


def _load_miqat_module():
    spec = importlib.util.spec_from_file_location("miqat_mod", BIN_DIR / "miqat.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


MIQAT = _load_miqat_module()


class TestSeasonalSolver(unittest.TestCase):
    def test_floating_tasks_shift_while_fixed_uni_stays_pinned(self):
        student = se.get_starter_preset("student")
        assert student is not None
        tasks = student["day_profiles"]["work_day"]
        winter_mon = date(2026, 12, 21)
        summer_mon = date(2026, 6, 22)

        p_winter = MIQAT.calc_amman_solar_fallback(winter_mon)
        p_summer_mon = MIQAT.calc_amman_solar_fallback(summer_mon)

        s_winter = se.solve_day(winter_mon, p_winter, tasks, day_type="work_day")
        s_summer_mon = se.solve_day(summer_mon, p_summer_mon, tasks, day_type="work_day")

        bw = {b["id"]: b for b in s_winter.blocks}
        bsm = {b["id"]: b for b in s_summer_mon.blocks}

        # Fixed Lectures block stays locked at 08:30–12:30 (510..750)
        self.assertEqual((bw["lectures"]["start"], bw["lectures"]["end"]), (510, 750))
        self.assertEqual((bsm["lectures"]["start"], bsm["lectures"]["end"]), (510, 750))

        # Floating prayer-relative & prayer-window tasks shift significantly
        self.assertGreater(bw["fajr"]["start"] - bsm["fajr"]["start"], 60)
        self.assertGreater(bsm["study_pm"]["start"] - bw["study_pm"]["start"], 30)
        self.assertGreater(bsm["isha"]["start"] - bw["isha"]["start"], 90)
        self.assertIn("assignments", bw)
        self.assertEqual(bw["assignments"]["mode"], "prayer_window")
        self.assertEqual(bw["lectures"]["mode"], "fixed")

    def test_winter_fajr_collision_flagged(self):
        # Simulate late winter Fajr at 06:15 (375m) colliding with a fixed 06:30 (390m) morning shift
        prayers = {
            "Fajr": 6 * 60 + 15,
            "Sunrise": 7 * 60 + 35,
            "Dhuhr": 12 * 60 + 30,
            "Asr": 15 * 60 + 0,
            "Maghrib": 17 * 60 + 15,
            "Isha": 18 * 60 + 40,
        }
        tasks = list(se.default_tasks()) + [
            {
                "id": "early_shift",
                "title": "Early Shift",
                "desc": "",
                "category": "work",
                "duration_min": 240,
                "days_of_week": [0, 1, 2, 3, 4, 5, 6],
                "focusable": False,
                "habit_key": None,
                "mode": "fixed",
                "anchor_prayer": None,
                "offset_min": 0,
                "window": None,
                "priority": 1,
                "fixed_start": "06:30",
                "fixed_end": "10:30",
                "flexible": False,
                "enabled": True,
            }
        ]
        solved = se.solve_day(date(2026, 12, 21), prayers, tasks, day_type="work_day")
        self.assertTrue(len(solved.collisions) >= 1)
        bmap = {b["id"]: b for b in solved.blocks}
        self.assertTrue(bmap["early_shift"]["collision"])
        self.assertTrue(bmap["fajr"]["collision"] or bmap["morning_prep"]["collision"])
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
        self.assertEqual(cb.HOSTS_START_MARKER, "# MIQAT-BLOCK-START")
        self.assertEqual(cb.HOSTS_END_MARKER, "# MIQAT-BLOCK-END")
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

    def test_legacy_hosts_markers_replaced_and_removed(self):
        spec = importlib.util.spec_from_file_location("guard_helper_legacy_mod", BIN_DIR / "miqat-guard-helper.py")
        helper = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(helper)

        original = (
            "127.0.0.1 localhost\n"
            "10.0.0.5 dev.local\n"
        )
        legacy_text = (
            original
            + "\n"
            + "# AMMAN-SCHEDULE-BLOCK-START\n"
            + "0.0.0.0 legacy-adult.example\n"
            + "0.0.0.0 www.legacy-adult.example\n"
            + "# AMMAN-SCHEDULE-BLOCK-END\n"
        )

        # content_blocker parses legacy marker too
        has_blk, doms = cb.parse_hosts_block_status(legacy_text)
        self.assertTrue(has_blk)
        self.assertEqual(doms, ["legacy-adult.example"])

        # content_blocker apply strips legacy and writes MIQAT markers
        cb_applied = cb.apply_hosts_block(legacy_text, ["fresh-block.example"])
        self.assertNotIn("AMMAN-SCHEDULE-BLOCK-START", cb_applied)
        self.assertNotIn("AMMAN-SCHEDULE-BLOCK-END", cb_applied)
        self.assertNotIn("legacy-adult.example", cb_applied)
        self.assertIn("# MIQAT-BLOCK-START", cb_applied)
        self.assertIn("# MIQAT-BLOCK-END", cb_applied)
        self.assertIn("0.0.0.0 fresh-block.example", cb_applied)
        self.assertIn("10.0.0.5 dev.local", cb_applied)

        # content_blocker remove strips legacy block cleanly
        self.assertEqual(cb.remove_hosts_block(legacy_text), original)

        # Helper CLI cmd_apply_hosts / cmd_remove_hosts on temp hosts file
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            hosts = tmp_dir / "hosts"
            hosts.write_text(legacy_text, encoding="utf-8")
            domains_file = tmp_dir / "domains.txt"
            domains_file.write_text("fresh-block.example\n", encoding="utf-8")

            helper.cmd_apply_hosts(str(domains_file), hosts_path=hosts)
            after_apply = hosts.read_text(encoding="utf-8")
            self.assertNotIn("AMMAN-SCHEDULE-BLOCK-START", after_apply)
            self.assertNotIn("AMMAN-SCHEDULE-BLOCK-END", after_apply)
            self.assertIn("# MIQAT-BLOCK-START", after_apply)
            self.assertIn("# MIQAT-BLOCK-END", after_apply)
            self.assertIn("0.0.0.0 fresh-block.example", after_apply)
            self.assertIn("10.0.0.5 dev.local", after_apply)

            # Removing when both legacy and new markers exist clears both
            both = (
                after_apply
                + "\n# AMMAN-SCHEDULE-BLOCK-START\n"
                + "0.0.0.0 stray.example\n"
                + "# AMMAN-SCHEDULE-BLOCK-END\n"
            )
            hosts.write_text(both, encoding="utf-8")
            helper.cmd_remove_hosts(hosts_path=hosts)
            after_rm = hosts.read_text(encoding="utf-8")
            self.assertNotIn("MIQAT-BLOCK-START", after_rm)
            self.assertNotIn("AMMAN-SCHEDULE-BLOCK-START", after_rm)
            self.assertEqual(after_rm, original)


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

    def test_legacy_data_migration_and_update_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_dir = root / "amman-schedule"
            new_dir = root / "miqat"
            (legacy_dir / "calm_sounds").mkdir(parents=True)

            legacy_payload = {
                "days": {
                    "2026-12-20": {
                        "done": {"fajr": True, "isha": True},
                        "notes": {"fajr": "Dawn prayer"},
                        "reflection": "Steady focus",
                        "focus_min": 50,
                    }
                },
                "tasks": [{"id": "custom_task", "title": "Study Arabic", "mode": "fixed"}],
                "settings": {
                    "update_repo": "033A/amman-schedule",
                    "location": {
                        "city": "Istanbul",
                        "country": "Turkey",
                        "country_code": "TR",
                        "lat": 41.0082,
                        "lon": 28.9784,
                        "timezone": "Europe/Istanbul",
                        "method": 13,
                        "school": 0,
                        "high_lat_method": 3,
                    },
                },
            }
            legacy_data = legacy_dir / "data.json"
            legacy_data.write_text(json.dumps(legacy_payload, indent=2), encoding="utf-8")
            tone_file = legacy_dir / "calm_sounds" / "tone.wav"
            tone_file.write_bytes(b"RIFFdummywavdata")

            migrated = MIQAT.migrate_legacy_data(app_dir=new_dir, legacy_dir=legacy_dir)
            self.assertTrue(migrated)

            # New dir has all data intact + migrated update_repo + calm_sounds
            new_data = json.loads((new_dir / "data.json").read_text(encoding="utf-8"))
            self.assertEqual(new_data["days"], legacy_payload["days"])
            self.assertEqual(new_data["tasks"], legacy_payload["tasks"])
            self.assertEqual(new_data["settings"]["location"], legacy_payload["settings"]["location"])
            self.assertEqual(new_data["settings"]["update_repo"], "033A/miqat")
            self.assertEqual((new_dir / "calm_sounds" / "tone.wav").read_bytes(), b"RIFFdummywavdata")

            # Legacy folder and data remain untouched
            self.assertTrue(legacy_data.is_file())
            self.assertEqual(
                json.loads(legacy_data.read_text(encoding="utf-8"))["settings"]["update_repo"],
                "033A/amman-schedule",
            )

            # Repeat call is a no-op
            self.assertFalse(MIQAT.migrate_legacy_data(app_dir=new_dir, legacy_dir=legacy_dir))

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
        spec = importlib.util.spec_from_file_location("guard_helper_mod", BIN_DIR / "miqat-guard-helper.py")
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
            self.assertEqual(helper.HOSTS_START_MARKER, "# MIQAT-BLOCK-START")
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

        spec = importlib.util.spec_from_file_location("guard_helper_mod2", BIN_DIR / "miqat-guard-helper.py")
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
            self.assertIn(
                [
                    "con", "mod", uuid_val,
                    "ipv4.dns", "1.1.1.3 1.0.0.3",
                    "ipv4.ignore-auto-dns", "yes",
                    "ipv6.dns", "2606:4700:4700::1113 2606:4700:4700::1003",
                    "ipv6.ignore-auto-dns", "yes",
                ],
                calls,
            )
            self.assertIn(["con", "up", uuid_val], calls)

            calls.clear()
            msg_clr = helper.cmd_clear_dns("HomeWiFi")
            self.assertIn(uuid_val, msg_clr)
            self.assertIn(
                [
                    "con", "mod", uuid_val,
                    "ipv4.dns", "",
                    "ipv4.ignore-auto-dns", "no",
                    "ipv6.dns", "",
                    "ipv6.ignore-auto-dns", "no",
                ],
                calls,
            )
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
    def _make_tarball(self, path: Path, files: dict[str, str], top_dir: str = "miqat-v2.0.1"):
        import io
        import tarfile

        with tarfile.open(path, "w:gz") as tf:
            for rel, content in files.items():
                raw = content.encode("utf-8")
                info = tarfile.TarInfo(name=f"{top_dir}/{rel}" if top_dir else rel)
                info.size = len(raw)
                tf.addfile(info, io.BytesIO(raw))

    def test_miqat_updater_constants(self):
        self.assertEqual(upd.APP_VERSION, "2.3.0")
        self.assertEqual(upd.DEFAULT_GITHUB_REPO, "033A/miqat")
        self.assertEqual(len(upd.MANAGED_MODULES), 15)
        self.assertIn("miqat.py", upd.MANAGED_MODULES)
        self.assertIn("miqat-guard-helper.py", upd.MANAGED_MODULES)
        self.assertIn("game_guard.py", upd.MANAGED_MODULES)
        self.assertIn("ui_theme.py", upd.MANAGED_MODULES)
        self.assertIn("platform_utils.py", upd.MANAGED_MODULES)
        self.assertIn("miqat.py", upd.EXECUTABLE_MODULES)
        self.assertIn("miqat-guard-helper.py", upd.EXECUTABLE_MODULES)
        self.assertNotIn("amman-schedule.py", upd.MANAGED_MODULES)
        self.assertNotIn("amman-guard-helper.py", upd.MANAGED_MODULES)

    def test_semver_comparison(self):
        self.assertTrue(upd.is_newer_version("v2.1.0", "2.0.0"))
        self.assertTrue(upd.is_newer_version("v2.0.10", "v2.0.2"))
        self.assertFalse(upd.is_newer_version("v2.0.0", "2.0.0"))
        self.assertFalse(upd.is_newer_version("1.9.9", "2.0.0"))
        self.assertTrue(upd.is_newer_version("v3.0.0-beta.1", "2.9.9"))
        self.assertEqual(upd.parse_version("v2.0.10"), (2, 0, 10))

    def test_github_release_payload_and_checker_mock(self):
        import urllib.error

        payload = {
            "tag_name": "v2.2.3",
            "body": "Bug fixes and speedups",
            "html_url": "https://github.com/033A/miqat/releases/tag/v2.2.3",
            "tarball_url": "https://api.github.com/repos/033A/miqat/tarball/v2.2.3",
            "assets": [
                {
                    "name": "miqat-2.2.3.tar.gz",
                    "browser_download_url": "https://github.com/033A/miqat/releases/download/v2.2.3/miqat-2.2.3.tar.gz",
                }
            ],
        }
        info = upd.parse_release_payload(payload)
        self.assertEqual(info.version, "2.2.3")
        self.assertTrue(info.download_url.endswith("miqat-2.2.3.tar.gz"))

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

        checker = upd.UpdateChecker(repo="033A/miqat", current_version="2.0.0")
        got_rel: list = []
        checker.update_available.connect(lambda r: got_rel.append(r))
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
            checker.run()
        self.assertEqual(len(got_rel), 1)
        self.assertEqual(got_rel[0].version, "2.2.3")

        # Mocked 404 fails gracefully without crashing
        checker404 = upd.UpdateChecker(repo="033A/miqat", current_version="2.0.0")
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

            (bin_dir / "miqat.py").write_text("VER = '2.0.0'\n", encoding="utf-8")
            (bin_dir / "miqat-guard-helper.py").write_text("HELPER = '2.0.0'\n", encoding="utf-8")
            (bin_dir / "scheduler_engine.py").write_text("ENGINE = '2.0.0'\n", encoding="utf-8")
            os.chmod(bin_dir / "miqat.py", 0o755)
            os.chmod(bin_dir / "miqat-guard-helper.py", 0o755)
            os.chmod(bin_dir / "scheduler_engine.py", 0o644)

            tar_path = root / "release.tar.gz"
            self._make_tarball(
                tar_path,
                {
                    "miqat.py": "VER = '2.1.0'\n",
                    "miqat-guard-helper.py": "HELPER = '2.1.0'\n",
                    "scheduler_engine.py": "ENGINE = '2.1.0'\n",
                },
            )

            installed, bdir = upd.install_from_tarball(
                tar_path, bin_dir=bin_dir, backups_dir=backups_dir, current_version="2.0.0"
            )
            self.assertEqual(set(installed), {"miqat.py", "miqat-guard-helper.py", "scheduler_engine.py"})
            self.assertTrue(bdir.is_dir())
            self.assertIn("2.1.0", (bin_dir / "miqat.py").read_text(encoding="utf-8"))
            self.assertIn("2.0.0", (bdir / "miqat.py").read_text(encoding="utf-8"))

            if sys.platform != "win32":
                mode_main = stat.S_IMODE((bin_dir / "miqat.py").stat().st_mode)
                mode_helper = stat.S_IMODE((bin_dir / "miqat-guard-helper.py").stat().st_mode)
                mode_engine = stat.S_IMODE((bin_dir / "scheduler_engine.py").stat().st_mode)
                self.assertEqual(mode_main, 0o755)
                self.assertEqual(mode_helper, 0o755)
                self.assertEqual(mode_engine, 0o644)
            self.assertEqual(data_json.read_text(encoding="utf-8"), '{"marker": "keep-me"}')

            # Rollback restores v2.0.0 cleanly and preserves executable bits
            bname, restored = upd.rollback_last_update(bin_dir=bin_dir, backups_dir=backups_dir)
            self.assertEqual(bname, bdir.name)
            self.assertIn("miqat.py", restored)
            self.assertIn("2.0.0", (bin_dir / "miqat.py").read_text(encoding="utf-8"))
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE((bin_dir / "miqat.py").stat().st_mode), 0o755)
            self.assertEqual(data_json.read_text(encoding="utf-8"), '{"marker": "keep-me"}')

    def test_broken_py_aborts_install_and_blocks_traversal(self):
        import py_compile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            backups_dir = root / "backups"
            bin_dir.mkdir()
            (bin_dir / "miqat.py").write_text("VER = '2.0.0'\n", encoding="utf-8")

            bad_tar = root / "bad.tar.gz"
            self._make_tarball(bad_tar, {"miqat.py": "def broken(:\n"})
            with self.assertRaises(py_compile.PyCompileError):
                upd.install_from_tarball(bad_tar, bin_dir=bin_dir, backups_dir=backups_dir)

            # Original untouched and no backup created
            self.assertEqual((bin_dir / "miqat.py").read_text(encoding="utf-8"), "VER = '2.0.0'\n")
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


class TestLocationPrayer(unittest.TestCase):
    def test_solar_fallback_worldwide_and_high_latitude(self):
        cities = [
            ("Amman", 31.9539, 35.9106, "Asia/Amman", 23, date(2026, 6, 21)),
            ("London", 51.5074, -0.1278, "Europe/London", 3, date(2026, 6, 21)),
            ("Oslo", 59.9139, 10.7522, "Europe/Oslo", 3, date(2026, 6, 21)),
            ("Tokyo", 35.6762, 139.6503, "Asia/Tokyo", 3, date(2026, 3, 21)),
            ("New York Winter", 40.7128, -74.0060, "America/New_York", 2, date(2026, 1, 15)),
            ("New York Summer", 40.7128, -74.0060, "America/New_York", 2, date(2026, 7, 15)),
        ]
        results = {}
        for name, lat, lon, tz, method, d in cities:
            for hl in (1, 2, 3) if name == "Oslo" else (3,):
                p = lp.calc_solar_fallback(d, lat=lat, lon=lon, tz_name=tz, method=method, school=0, high_lat_method=hl)
                self.assertEqual(set(p.keys()), {"Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"})
                self.assertTrue(
                    0 <= p["Fajr"] < p["Sunrise"] < p["Dhuhr"] < p["Asr"] < p["Maghrib"] < p["Isha"] <= 1439,
                    f"{name} hl={hl}: invalid ordering {p}",
                )
            results[name] = p

        # DST check: New York Dhuhr shifts ~1h between Jan (EST) and Jul (EDT)
        self.assertGreater(results["New York Summer"]["Dhuhr"] - results["New York Winter"]["Dhuhr"], 40)

        # Shafi vs Hanafi Asr: Hanafi Asr is later
        shafi = lp.calc_solar_fallback(date(2026, 6, 21), 31.9539, 35.9106, "Asia/Amman", method=23, school=0)
        hanafi = lp.calc_solar_fallback(date(2026, 6, 21), 31.9539, 35.9106, "Asia/Amman", method=23, school=1)
        self.assertGreater(hanafi["Asr"] - shafi["Asr"], 45)

    def test_country_method_mapping_and_cache_keys(self):
        expected = {
            "JO": 23, "SA": 4, "US": 2, "CA": 2, "EG": 5, "TR": 13,
            "MY": 17, "ID": 20, "PK": 1, "IN": 1, "BD": 1, "FR": 12,
            "AE": 16, "KW": 9, "QA": 10, "SG": 11, "TN": 18, "DZ": 19,
            "MA": 21, "PT": 22, "RU": 14,
        }
        for cc, mid in expected.items():
            self.assertEqual(lp.method_for_country(cc), mid)
            self.assertEqual(lp.method_for_country(cc.lower()), mid)
        self.assertEqual(lp.method_for_country("ZZ"), 3)
        self.assertEqual(lp.method_for_country(None), 3)

        d = date(2026, 12, 29)
        amman_loc = dict(lp.DEFAULT_LOCATION)
        berlin_loc = {"lat": 52.52, "lon": 13.405, "method": 3, "school": 0}
        hanafi_loc = dict(amman_loc, school=1)
        k_amman = lp.prayer_cache_key(d, amman_loc)
        k_berlin = lp.prayer_cache_key(d, berlin_loc)
        k_hanafi = lp.prayer_cache_key(d, hanafi_loc)
        self.assertNotEqual(k_amman, k_berlin)
        self.assertNotEqual(k_amman, k_hanafi)


class TestI18n(unittest.TestCase):
    def tearDown(self):
        i18n.set_language("en")

    def test_all_7_languages_complete_and_rtl(self):
        import string

        codes = [c for c, _name, _rtl in i18n.SUPPORTED_LANGUAGES]
        self.assertEqual(set(codes), {"en", "ar", "de", "tr", "fr", "id", "ur"})
        en_dict = i18n.TRANSLATIONS["en"]
        en_keys = set(en_dict.keys())
        self.assertGreater(len(en_keys), 400)

        fmt = string.Formatter()
        def _placeholders(text: str) -> set[str]:
            return {fname for _lit, fname, _spec, _conv in fmt.parse(text) if fname is not None}

        for code in codes:
            self.assertIn(code, i18n.TRANSLATIONS)
            lang_dict = i18n.TRANSLATIONS[code]
            missing = en_keys - set(lang_dict.keys())
            extra = set(lang_dict.keys()) - en_keys
            self.assertEqual(missing, set(), f"Language '{code}' missing keys: {missing}")
            self.assertEqual(extra, set(), f"Language '{code}' extra keys: {extra}")
            self.assertEqual(lang_dict["app_title"], "{city} — Miqat")
            for k, v in lang_dict.items():
                self.assertTrue(isinstance(v, str) and v.strip(), f"Empty translation {code}.{k}")
                self.assertEqual(
                    _placeholders(v),
                    _placeholders(en_dict[k]),
                    f"Placeholder mismatch {code}.{k}: {v!r} vs {en_dict[k]!r}",
                )

        # Ensure non-English dicts do not accidentally copy English core UI/bento/preset strings
        core_keys = (
            "nav_timeline",
            "day_work",
            "bento_calm_title",
            "preset_balanced_name",
            "welcome_title",
            "btn_add_task",
            "cg_keep_guard",
        )
        for code in ("ar", "de", "tr", "fr", "id", "ur"):
            lang_dict = i18n.TRANSLATIONS[code]
            for k in core_keys:
                self.assertNotEqual(
                    lang_dict[k],
                    en_dict[k],
                    f"{code}.{k} must be translated, not copied from English",
                )

        self.assertTrue(i18n.is_rtl("ar"))
        self.assertTrue(i18n.is_rtl("ur"))
        for ltr in ("en", "de", "tr", "fr", "id"):
            self.assertFalse(i18n.is_rtl(ltr))

        # Fallback to en when a key is missing in active language
        i18n.set_language("ar")
        self.assertEqual(i18n.tr_prayer("Fajr"), i18n.TRANSLATIONS["ar"]["prayer_Fajr"])
        self.assertEqual(i18n.tr("nonexistent_key_xyz"), "nonexistent_key_xyz")

        # Starter presets localize cleanly while custom user tasks stay untouched
        en_balanced = None
        i18n.set_language("en")
        en_balanced = se.get_starter_preset("balanced")
        self.assertIsNotNone(en_balanced)
        en_first_title = en_balanced["day_profiles"]["work_day"][0]["title"]

        i18n.set_language("ar")
        ar_balanced = se.get_starter_preset("balanced")
        self.assertIsNotNone(ar_balanced)
        ar_first_title = ar_balanced["day_profiles"]["work_day"][0]["title"]
        self.assertNotEqual(ar_first_title, en_first_title)

        i18n.set_language("de")
        de_balanced = se.get_starter_preset("balanced")
        self.assertIsNotNone(de_balanced)
        de_first_title = de_balanced["day_profiles"]["work_day"][0]["title"]
        self.assertNotEqual(de_first_title, en_first_title)

        custom_task = {"id": "custom_1", "title": "My Personal Goal", "desc": "Keep exact"}
        self.assertEqual(se.localize_task(custom_task)["title"], "My Personal Goal")

        # Confirm new modules are registered for auto-update
        self.assertIn("location_prayer.py", upd.MANAGED_MODULES)
        self.assertIn("i18n.py", upd.MANAGED_MODULES)


class TestXGuardExtension(unittest.TestCase):
    def test_install_x_guard_extension_modes(self):
        import re

        with tempfile.TemporaryDirectory() as tmp:
            ext_dir = Path(tmp) / "miqat-guard-extension"
            out = cb.install_x_guard_extension(mode="hide_post", target_dir=ext_dir, calm_levels=5)
            self.assertEqual(out, ext_dir)

            expected_files = (
                "manifest.json",
                "background.js",
                "content.js",
                "popup.html",
                "popup.css",
                "popup.js",
                "calm_gate.html",
                "calm_gate.css",
                "calm_gate.js",
                "focus_blocked.html",
                "focus_blocked.css",
                "focus_blocked.js",
                "shorts_regulator.js",
                "shorts_blocked.html",
                "shorts_blocked.css",
                "shorts_blocked.js",
                "icons/icon16.png",
                "icons/icon48.png",
                "icons/icon128.png",
            )
            for fname in expected_files:
                fpath = ext_dir / fname
                self.assertTrue(fpath.is_file(), f"Missing extension file: {fname}")
                self.assertGreater(fpath.stat().st_size, 0, f"Empty extension file: {fname}")

            manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["manifest_version"], 3)
            self.assertEqual(manifest["name"], "Miqat Guard — X Sensitive Media Blocker & Calm Gate")
            self.assertEqual(cb.X_GUARD_EXT_VERSION, "2.3.0")
            self.assertEqual(manifest["version"], cb.X_GUARD_EXT_VERSION)
            self.assertNotIn("update_url", manifest)
            self.assertEqual(manifest["action"]["default_popup"], "popup.html")
            self.assertIn("storage", manifest["permissions"])
            self.assertIn("alarms", manifest["permissions"])
            self.assertIn("tabs", manifest["optional_permissions"])
            self.assertIn("http://127.0.0.1/*", manifest["optional_host_permissions"])
            self.assertNotIn("http://127.0.0.1:48731/*", manifest["optional_host_permissions"])
            self.assertEqual(manifest["background"]["service_worker"], "background.js")
            self.assertEqual(manifest["background"]["scripts"], ["background.js"])
            matches = manifest["content_scripts"][0]["matches"]
            self.assertIn("https://x.com/*", matches)
            self.assertIn("https://twitter.com/*", matches)
            shorts_matches = manifest["content_scripts"][1]["matches"]
            for pat in (
                "https://*.youtube.com/*",
                "https://*.instagram.com/*",
                "https://*.tiktok.com/*",
                "https://*.facebook.com/*",
            ):
                self.assertIn(pat, shorts_matches)
            self.assertEqual(manifest["content_scripts"][1]["js"], ["ext_i18n.js", "shorts_regulator.js"])
            shorts_js = (ext_dir / "shorts_regulator.js").read_text(encoding="utf-8")
            for dom in ("youtube.com", "instagram.com", "tiktok.com", "facebook.com"):
                self.assertIn(f'HOST.endsWith(".{dom}")', shorts_js)
                self.assertNotIn(f'HOST === "www.{dom}"', shorts_js)
                self.assertNotIn(f'HOST === "m.{dom}"', shorts_js)
            self.assertEqual(manifest["browser_specific_settings"]["gecko"]["id"], "miqat-guard@033a.github.io")

            # Strict MV3 CSP checks: zero inline <script> body & zero inline on*= handlers
            for html_name in ("popup.html", "calm_gate.html", "focus_blocked.html", "shorts_blocked.html"):
                html = (ext_dir / html_name).read_text(encoding="utf-8")
                self.assertIsNone(
                    re.search(r"\bon[a-z]+\s*=", html, re.IGNORECASE),
                    f"Inline event handler found in {html_name}",
                )
                for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.IGNORECASE | re.DOTALL):
                    attrs, body = m.group(1), m.group(2).strip()
                    self.assertIn("src=", attrs.lower(), f"Inline script without src in {html_name}")
                    self.assertEqual(body, "", f"Non-empty inline script body in {html_name}")
                self.assertNotIn("https://cdn.", html.lower())

            js_hide = (ext_dir / "content.js").read_text(encoding="utf-8")
            self.assertIn('const MODE = "hide_post"', js_hide)
            self.assertIn("chrome.storage.onChanged", js_hide)
            self.assertIn("sensitiveMediaWarning", js_hide)
            self.assertIn("محتوى للبالغين", js_hide)
            self.assertIn("/settings/content_you_see", js_hide)
            self.assertIn("this profile may include potentially sensitive content", js_hide)

            bg_js = (ext_dir / "background.js").read_text(encoding="utf-8")
            self.assertIn("resume_x_guard", bg_js)
            self.assertIn("chrome.alarms.onAlarm", bg_js)
            self.assertIn("chrome.runtime.onUpdateAvailable", bg_js)
            self.assertIn("pendingUpdateVersion", bg_js)
            self.assertIn("chrome.runtime.reload", bg_js)
            self.assertIn("isCalmGateOpen", bg_js)
            self.assertIn("miqat_calm_gate_closed", bg_js)
            self.assertIn("BRIDGE_POLL_NOW", bg_js)
            self.assertIn("http://127.0.0.1/*", bg_js)
            self.assertIn("storedTok !== localTok", bg_js)

            popup_html = (ext_dir / "popup.html").read_text(encoding="utf-8")
            self.assertIn('id="updatePill"', popup_html)
            self.assertIn('id="updateBtn"', popup_html)

            ext_i18n_js_chk = (ext_dir / "ext_i18n.js").read_text(encoding="utf-8")
            popup_js = (ext_dir / "popup.js").read_text(encoding="utf-8")
            self.assertIn("pendingUpdateVersion", popup_js)
            self.assertIn("desktopStatus.extension_version", popup_js)
            self.assertIn("update_reload", popup_js)
            self.assertIn("Reload Extension for v", ext_i18n_js_chk)
            self.assertIn("chrome.runtime.reload", popup_js)
            self.assertIn("http://127.0.0.1/*", popup_js)
            self.assertIn("BRIDGE_POLL_NOW", popup_js)
            self.assertIn("local_config.json", popup_js)
            self.assertIn("sync_err_perm", popup_js)
            self.assertIn("sync_err_401", popup_js)
            self.assertIn("sync_err_403", popup_js)
            self.assertIn("sync_err_reach", popup_js)
            self.assertIn("Browser permission denied", ext_i18n_js_chk)
            self.assertIn("Invalid token (401)", ext_i18n_js_chk)
            self.assertIn("Blocked by CORS/Host (403)", ext_i18n_js_chk)
            self.assertIn("Cannot reach 127.0.0.1:", ext_i18n_js_chk)

            import shutil
            import subprocess
            node_bin = shutil.which("node")
            if node_bin:
                for js_name in (
                    "ext_i18n.js",
                    "background.js",
                    "content.js",
                    "popup.js",
                    "calm_gate.js",
                    "focus_blocked.js",
                    "shorts_regulator.js",
                    "shorts_blocked.js",
                ):
                    subprocess.run([node_bin, "--check", str(ext_dir / js_name)], check=True)

            calm_js = (ext_dir / "calm_gate.js").read_text(encoding="utf-8")
            self.assertIn("AudioContext", calm_js)
            self.assertIn("visibilitychange", calm_js)
            self.assertIn("cg_try_again", calm_js)
            self.assertIn("Take a breath", ext_i18n_js_chk)

            status_hide = cb.get_x_guard_status(ext_dir)
            self.assertTrue(status_hide["installed"])
            self.assertEqual(status_hide["mode"], "hide_post")
            self.assertEqual(status_hide["missing"], [])

            cb.install_x_guard_extension(mode="replace_badge", target_dir=ext_dir)
            js_badge = (ext_dir / "content.js").read_text(encoding="utf-8")
            self.assertIn('const MODE = "replace_badge"', js_badge)
            self.assertIn("Adult / Sensitive Media Blocked by Miqat Guard", js_badge)
            status_badge = cb.get_x_guard_status(ext_dir)
            self.assertEqual(status_badge["mode"], "replace_badge")

            # Missing file detection
            (ext_dir / "popup.js").unlink()
            incomplete = cb.get_x_guard_status(ext_dir)
            self.assertFalse(incomplete["installed"])
            self.assertIn("popup.js", incomplete["missing"])

            with self.assertRaises(ValueError):
                cb.install_x_guard_extension(mode="invalid_mode", target_dir=ext_dir)

            # Verify default config migration sets x_guard_mode
            cfg_data: dict = {}
            self.assertTrue(cb.ensure_guard_config(cfg_data))
            self.assertEqual(cfg_data["content_guard"]["x_guard_mode"], "hide_post")

    def test_shorts_regulator_fb_routes_and_storage_key_parity(self):
        import shutil
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            ext_dir = Path(tmp) / "miqat-guard-extension"
            cb.install_x_guard_extension(mode="hide_post", target_dir=ext_dir)
            shorts_js = (ext_dir / "shorts_regulator.js").read_text(encoding="utf-8")
            popup_js = (ext_dir / "popup.js").read_text(encoding="utf-8")
            bg_js = (ext_dir / "background.js").read_text(encoding="utf-8")

            # Exact storage key parity across shorts_regulator.js, popup.js, background.js
            shared_keys = (
                "shortsConfig",
                "shortsUsage",
                "date",
                "youtube_shorts",
                "instagram_reels",
                "tiktok",
                "facebook_reels",
                "bonusMin",
                "blockedToday",
                "dailyBudgetMin",
            )
            for key in shared_keys:
                self.assertIn(key, shorts_js, f"Missing key {key} in shorts_regulator.js")
                self.assertIn(key, popup_js, f"Missing key {key} in popup.js")
                self.assertIn(key, bg_js, f"Missing key {key} in background.js")

            # Facebook Reels broadened detection + 5s / pagehide / visibilitychange flush + MV3 redirect safety
            for token in (
                "isFacebookReelViewerActive",
                "/share/r",
                "videoHeight > v.videoWidth",
                "[aria-label*='Reel' i]",
                "[role='dialog']",
                "flushUsageToStorage",
                "unsavedTicks >= 2",
                "pagehide",
                "visibilitychange",
                "setInterval(handleUrlChange, 1000)",
                "miqat_shorts_usage_sync",
                "currententrychange",
                "SPA_URL_CHANGED",
                "short videos",
                "create story",
                "what's on your mind",
                "SHORTS_REDIRECT",
                "window.location.replace",
                "mountBlockVeil",
                "pauseAndMuteAllVideos",
                "if (!document.body)",
                "DOMContentLoaded",
                'console.debug.apply(console, args)',
                '"[Miqat Shorts]"',
            ):
                self.assertIn(token, shorts_js, f"Missing {token!r} in shorts_regulator.js")

            # ext_i18n.js included in required files, manifest, and defines all 7 languages + RTL
            manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertIn("ext_i18n.js", cb.X_GUARD_REQUIRED_FILES)
            ext_i18n_path = ext_dir / "ext_i18n.js"
            self.assertTrue(ext_i18n_path.is_file())
            ext_i18n_js = ext_i18n_path.read_text(encoding="utf-8")
            for code in ('"en"', '"ar"', '"de"', '"tr"', '"fr"', '"id"', '"ur"'):
                self.assertIn(code, ext_i18n_js)
            self.assertIn("Hide Active • {count} blocked", ext_i18n_js)
            self.assertIn("{used} used • {left} left", ext_i18n_js)
            self.assertIn('document.documentElement.dir = RTL[next] ? "rtl" : "ltr"', ext_i18n_js)
            for cs in manifest.get("content_scripts", []):
                self.assertEqual(cs["js"][0], "ext_i18n.js")

            # web_accessible_resources exposes ext_i18n.js + shorts_blocked assets for all 4 wildcard origins
            war = manifest.get("web_accessible_resources")
            self.assertIsInstance(war, list)
            self.assertGreaterEqual(len(war), 1)
            war_entry = war[0]
            for res in ("ext_i18n.js", "shorts_blocked.html", "shorts_blocked.css", "shorts_blocked.js"):
                self.assertIn(res, war_entry["resources"])
            for pat in (
                "https://*.youtube.com/*",
                "https://*.instagram.com/*",
                "https://*.tiktok.com/*",
                "https://*.facebook.com/*",
            ):
                self.assertIn(pat, war_entry["matches"])

            # background.js handles SHORTS_REDIRECT and top-level SPA tab interception
            self.assertIn("SHORTS_REDIRECT", bg_js)
            self.assertIn("chrome.tabs.update(sender.tab.id", bg_js)
            self.assertIn("chrome.tabs.onUpdated.addListener", bg_js)
            self.assertIn("handleShortsSpaNavigation", bg_js)
            self.assertIn("SPA_URL_CHANGED", bg_js)
            self.assertIn("chrome.tabs.update(tabId,", bg_js)

            # popup.js uses localized templates + blockedToday counter
            self.assertIn("shorts_hide_active", popup_js)
            self.assertIn("blockedToday", popup_js)
            self.assertIn("shorts_budget_pill", popup_js)

            # Default shortsConfig values match identically across all 3 scripts
            for snippet in (
                'youtube_shorts: "hide"',
                'instagram_reels: "hide"',
                'tiktok: "hide"',
                'facebook_reels: "hide"',
                "dailyBudgetMin: 15",
            ):
                self.assertIn(snippet, shorts_js)
                self.assertIn(snippet, popup_js)
                self.assertIn(snippet, bg_js)

            node_bin = shutil.which("node")
            if node_bin:
                # Directly evaluate Facebook host + route matching including exact failing URL
                probe = r"""
const directRe = /^\/reels?(\/|$)/;
const shareRe = /^\/share\/r(\/|$)/;
const classifyHost = (h) => {
  if (h === "youtube.com" || h.endsWith(".youtube.com")) return "youtube_shorts";
  if (h === "instagram.com" || h.endsWith(".instagram.com")) return "instagram_reels";
  if (h === "tiktok.com" || h.endsWith(".tiktok.com")) return "tiktok";
  if (h === "facebook.com" || h.endsWith(".facebook.com")) return "facebook_reels";
  return "";
};
const isFbDirect = (p) => directRe.test(p) || shareRe.test(p);
const failingUrl = new URL("https://web.facebook.com/reel/1728616698614999");
if (classifyHost(failingUrl.hostname.toLowerCase()) !== "facebook_reels") {
  throw new Error("Expected facebook_reels for " + failingUrl.href);
}
if (!isFbDirect(failingUrl.pathname.toLowerCase())) {
  throw new Error("Expected short-form match for " + failingUrl.pathname);
}
const mustMatch = ["/reel", "/reel/", "/reel/12345", "/reels", "/reels/", "/reels/abc", "/share/r/xyz123"];
const mustNotMatch = ["/", "/messages/t/123", "/marketplace", "/groups/12345", "/watch", "/videos/999"];
for (const p of mustMatch) {
  if (!isFbDirect(p)) throw new Error("Expected match: " + p);
}
for (const p of mustNotMatch) {
  if (isFbDirect(p)) throw new Error("Unexpected match: " + p);
}
"""
                subprocess.run([node_bin, "-e", probe], check=True)


class TestCalmGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_calm_wav_generation(self):
        import wave

        with tempfile.TemporaryDirectory() as tmp:
            paths = cg.ensure_calm_sounds(Path(tmp))
            expected_keys = {"pad_0", "pad_1", "pad_2", "pad_3", "pad_4", "reset", "complete"}
            self.assertEqual(set(paths.keys()), expected_keys)
            for key, p in paths.items():
                self.assertTrue(p.is_file(), f"Missing sound file for {key}")
                self.assertGreater(p.stat().st_size, 1000)
                with wave.open(str(p), "rb") as wf:
                    self.assertEqual(wf.getnchannels(), 1)
                    self.assertEqual(wf.getsampwidth(), 2)
                    self.assertGreater(wf.getframerate(), 0)
                    self.assertGreater(wf.getnframes(), 1000)

    def test_calm_gate_sequence_validation_and_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            dlg = cg.CalmGateDialog(levels=3, sound_dir=Path(tmp))
            dlg.set_muted(True)
            try:
                self.assertEqual(dlg.stack.currentIndex(), 0)
                dlg.start_echo_stage()
                self.assertEqual(dlg.stack.currentIndex(), 1)
                self.assertEqual(dlg.current_level, 1)

                # Level 1 = 3-step sequence
                dlg._sequence = [0, 2, 4]
                dlg._input_pos = 0
                dlg._input_locked = False
                # Wrong tap gently resets current level
                res = dlg.handle_pad_input(1, autoplay_next=False)
                self.assertEqual(res, "wrong")
                self.assertEqual(dlg._input_pos, 0)
                self.assertIn("take a breath", dlg.lbl_echo_status.text().lower())

                # Correct Level 1 advances to Level 2 (4 steps)
                self.assertEqual(dlg.handle_pad_input(0, autoplay_next=False), "correct")
                self.assertEqual(dlg.handle_pad_input(2, autoplay_next=False), "correct")
                self.assertEqual(dlg.handle_pad_input(4, autoplay_next=False), "level_up")
                self.assertEqual(dlg.current_level, 2)
                self.assertEqual(len(dlg._sequence), 4)

                # Complete Level 2 -> Level 3 (5 steps)
                dlg._sequence = [1, 3, 2, 0]
                dlg._input_pos = 0
                for pad in dlg._sequence[:-1]:
                    self.assertEqual(dlg.handle_pad_input(pad, autoplay_next=False), "correct")
                self.assertEqual(dlg.handle_pad_input(dlg._sequence[-1], autoplay_next=False), "level_up")
                self.assertEqual(dlg.current_level, 3)
                self.assertEqual(len(dlg._sequence), 5)

                # Complete Level 3 -> enters Stage 3 Self-Control Checkpoint
                dlg._sequence = [4, 3, 2, 1, 0]
                dlg._input_pos = 0
                for pad in dlg._sequence[:-1]:
                    self.assertEqual(dlg.handle_pad_input(pad, autoplay_next=False), "correct")
                self.assertEqual(dlg.handle_pad_input(dlg._sequence[-1], autoplay_next=False), "complete")
                self.assertEqual(dlg.stack.currentIndex(), 2)
                self.assertFalse(dlg.btn_proceed_unlock.isEnabled())

                # Distinct results for Keep Guard vs Unlock
                dlg.done(cg.RESULT_KEPT_GUARD)
                self.assertEqual(dlg.result(), cg.RESULT_KEPT_GUARD)
                self.assertEqual(cg.RESULT_KEPT_GUARD, 2)
                self.assertEqual(cg.RESULT_UNLOCK, 1)
            finally:
                dlg._stop_all_timers()
                dlg.deleteLater()

    def test_guard_config_persists_calm_gate_and_urges(self):
        data: dict = {}
        self.assertTrue(cb.ensure_guard_config(data))
        cfg = data["content_guard"]
        self.assertTrue(cfg["calm_gate_enabled"])
        self.assertEqual(cfg["calm_gate_levels"], 5)
        self.assertEqual(cfg["urges_defeated"], 0)

        cfg["calm_gate_levels"] = 99
        cfg["urges_defeated"] = 4
        self.assertTrue(cb.ensure_guard_config(data))
        self.assertEqual(cfg["calm_gate_levels"], 7)
        self.assertEqual(cfg["urges_defeated"], 4)

        self.assertIn("calm_gate.py", upd.MANAGED_MODULES)


class TestBridgeServer(unittest.TestCase):
    def test_security_and_endpoints(self):
        import http.client

        token = "a" * 32
        state = {"urges": 0}

        def get_status():
            return {
                "app_version": upd.APP_VERSION,
                "city": "Amman",
                "now_block": {"title": "Deep Work", "ends_in_min": 25},
                "next_prayer": {"name": "Asr", "time": "3:15 PM", "in_min": 40},
                "focus_lock": {"active": False, "labels": [], "allowed_titles": [], "remaining_sec": 0},
                "guard": {"strict_locked": False, "strict_until_epoch": 0, "calm_levels": 5, "urges_defeated": state["urges"]},
            }

        def inc_urge():
            state["urges"] += 1
            return state["urges"]

        srv = bs.LocalBridgeServer(token=token, status_provider=get_status, port=0, on_urge_defeated=inc_urge)
        self.assertTrue(srv.start(), f"Bridge failed to start: {srv.last_error}")
        try:
            port = srv.bound_port
            self.assertGreater(port, 0)

            def req(method, path, headers=None, body=None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                conn.request(method, path, body=body, headers=headers or {})
                resp = conn.getresponse()
                data = resp.read().decode("utf-8")
                hdrs = {k.lower(): v for k, v in resp.getheaders()}
                conn.close()
                return resp.status, hdrs, data

            # Missing & wrong token -> 401
            st, _, _ = req("GET", "/api/v1/status", {"Host": f"127.0.0.1:{port}"})
            self.assertEqual(st, 401)
            st, _, _ = req("GET", "/api/v1/status", {"Host": f"127.0.0.1:{port}", "X-Bridge-Token": "wrong"})
            self.assertEqual(st, 401)

            # Bad Host header -> 403
            st, _, _ = req("GET", "/api/v1/status", {"Host": "evil.com:1234", "X-Bridge-Token": token})
            self.assertEqual(st, 403)

            # Bad web Origin -> 403
            st, _, _ = req("GET", "/api/v1/status", {"Host": f"127.0.0.1:{port}", "Origin": "https://evil.com", "X-Bridge-Token": token})
            self.assertEqual(st, 403)

            # Extension Origin CORS preflight -> 204 (unauthenticated, PNA enabled)
            st, hdrs, _ = req("OPTIONS", "/api/v1/status", {"Host": f"127.0.0.1:{port}", "Origin": "chrome-extension://abcdef"})
            self.assertEqual(st, 204)
            self.assertEqual(hdrs.get("access-control-allow-origin"), "chrome-extension://abcdef")
            self.assertEqual(hdrs.get("access-control-allow-headers"), "X-Bridge-Token, Content-Type")
            self.assertEqual(hdrs.get("access-control-allow-private-network"), "true")

            # Valid GET /api/v1/status -> 200
            st, hdrs, raw = req("GET", "/api/v1/status", {"Host": f"127.0.0.1:{port}", "Origin": "moz-extension://xyz", "X-Bridge-Token": token})
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("access-control-allow-origin"), "moz-extension://xyz")
            payload = json.loads(raw)
            self.assertEqual(payload["city"], "Amman")
            self.assertEqual(payload["extension_version"], cb.X_GUARD_EXT_VERSION)
            self.assertIn("lang", payload)
            self.assertIn("theme", payload)
            self.assertIn(payload["theme"], ut.THEMES)
            self.assertIn("anchor_mode", payload)
            self.assertIn(payload["anchor_mode"], lp.ANCHOR_MODES)
            self.assertEqual(payload["guard"]["urges_defeated"], 0)

            # Valid POST /api/v1/urge-defeated -> 200 + increments counter
            st, _, raw = req("POST", "/api/v1/urge-defeated", {"Host": f"127.0.0.1:{port}", "X-Bridge-Token": token}, body="{}")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw), {"ok": True, "urges_defeated": 1})
            self.assertEqual(state["urges"], 1)
        finally:
            srv.stop()


class TestPackageExtension(unittest.TestCase):
    def test_miqat_store_zips_and_gecko_id(self):
        import re
        import zipfile

        secret = "deadbeef" * 4
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src_ext"
            dist = root / "dist"
            # Generate local unpacked build WITH a pairing token to prove packager strips it
            cb.install_x_guard_extension(mode="hide_post", target_dir=src, local_bridge_token=secret)
            self.assertTrue((src / "local_config.json").is_file())

            result = pkg.package_all_stores(
                source_dir=src,
                dist_dir=dist,
                mirror_dir=None,
                forbidden_tokens=[secret],
            )
            cr_zip = Path(result["chromium"])
            ff_zip = Path(result["firefox"])
            self.assertEqual(cr_zip.name, "miqat-guard-chromium-v2.3.0.zip")
            self.assertEqual(ff_zip.name, "miqat-guard-firefox-v2.3.0.zip")
            self.assertTrue(cr_zip.is_file())
            self.assertTrue(ff_zip.is_file())

            for label, zpath in (("chromium", cr_zip), ("firefox", ff_zip)):
                with zipfile.ZipFile(zpath, "r") as zf:
                    names = set(zf.namelist())
                    self.assertNotIn("local_config.json", names)
                    for icon in ("icons/icon16.png", "icons/icon48.png", "icons/icon128.png"):
                        self.assertIn(icon, names)
                        self.assertTrue(zf.read(icon).startswith(pkg.PNG_SIGNATURE))
                    for n in names:
                        if n.endswith((".json", ".js", ".html", ".css")):
                            txt = zf.read(n).decode("utf-8")
                            self.assertNotIn(secret, txt)
                            if n.endswith(".html"):
                                self.assertIsNone(re.search(r"\bon[a-z]+\s*=", txt, re.I))
                                for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", txt, re.I | re.S):
                                    self.assertIn("src=", m.group(1).lower())
                                    self.assertEqual(m.group(2).strip(), "")
                    mf = json.loads(zf.read("manifest.json").decode("utf-8"))
                    self.assertEqual(mf["manifest_version"], 3)
                    self.assertEqual(mf["name"], "Miqat Guard — X Sensitive Media Blocker & Calm Gate")
                    self.assertEqual(mf["version"], cb.X_GUARD_EXT_VERSION)
                    self.assertNotIn("update_url", mf)
                    if label == "chromium":
                        self.assertEqual(mf["background"], {"service_worker": "background.js"})
                        self.assertNotIn("browser_specific_settings", mf)
                    else:
                        self.assertEqual(mf["background"], {"scripts": ["background.js"]})
                        gecko = mf["browser_specific_settings"]["gecko"]
                        self.assertEqual(gecko["id"], "miqat-guard@033a.github.io")
                        self.assertEqual(gecko["strict_min_version"], "121.0")
                        self.assertEqual(gecko["data_collection_permissions"]["required"], ["none"])
                        self.assertNotIn("update_url", gecko)

            # Custom update_url in manifest.json must fail store validation gate
            bad_mf_path = src / "manifest.json"
            bad_mf = json.loads(bad_mf_path.read_text(encoding="utf-8"))
            bad_mf["update_url"] = "https://example.com/updates.xml"
            bad_mf_path.write_text(json.dumps(bad_mf), encoding="utf-8")
            (src / "local_config.json").unlink(missing_ok=True)
            with self.assertRaises(RuntimeError) as ctx:
                pkg.validate_extension_dir(src)
            self.assertIn("update_url", str(ctx.exception))

            self.assertIn("bridge_server.py", upd.MANAGED_MODULES)
            self.assertIn("package_extension.py", upd.MANAGED_MODULES)
            self.assertIn("package_extension.py", upd.EXECUTABLE_MODULES)


class TestOffscreenUISmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_day_type_bar_and_zero_rebuild_tick(self):
        bar = None
        tl = None
        try:
            bar = tu.DayTypeBar("work_day")
            picked: list[str] = []
            overrides: list[object] = []
            bar.day_type_selected.connect(lambda dt: picked.append(dt))
            bar.today_override_changed.connect(lambda ov: overrides.append(ov))

            bar._buttons["friday"].click()
            bar._buttons["day_off"].click()
            self.assertEqual(picked, ["friday", "day_off"])

            ov_idx = bar.cmb_override.findData("day_off")
            bar.cmb_override.setCurrentIndex(ov_idx)
            self.assertEqual(overrides, ["day_off"])

            # set_state must not emit signals
            bar.set_state("work_day", "work_day", None, "work_day")
            self.assertEqual(picked, ["friday", "day_off"])
            self.assertEqual(overrides, ["day_off"])

            # Zero-rebuild update_now preserves card widget instances
            prayers = MIQAT.calc_amman_solar_fallback(date(2026, 12, 21))
            solved = se.solve_day(date(2026, 12, 21), prayers, se.default_tasks(), day_type="work_day")
            tl = tu.PrayerTimelineWidget()
            tl.set_day(solved, {"done": {}, "notes": {}}, now_min=400)
            ids_before = [id(c) for c in tl._block_cards]
            self.assertGreater(len(ids_before), 0)
            tl.update_now(401)
            tl.update_now(405)
            ids_after = [id(c) for c in tl._block_cards]
            self.assertEqual(ids_before, ids_after)
        finally:
            if bar is not None:
                bar.close()
                bar.deleteLater()
            if tl is not None:
                tl.close()
                tl.deleteLater()
            self.app.processEvents()

    def test_full_app_smoke_with_temp_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            orig_data = MIQAT.DATA_FILE
            orig_cache = MIQAT.CACHE_FILE
            orig_app_dir = MIQAT.APP_DIR
            orig_legacy = MIQAT.LEGACY_APP_DIR
            orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "miqat-guard-extension"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            # Seed legacy data.json to verify migration on startup
            MIQAT.DATA_FILE.write_text(
                json.dumps({
                    "days": {"2026-12-20": {"done": {"fajr": True}, "notes": {}, "reflection": "", "focus_min": 15}},
                    "settings": {"pomo_work": 30, "bridge_port": 0, "update_repo": "033A/amman-schedule"},
                }),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                    self.assertEqual(win.tabs.count(), 6)
                    self.assertEqual(win._build_bridge_status()["extension_version"], cb.X_GUARD_EXT_VERSION)
                    self.assertIsNotNone(win.update_banner)
                    self.assertIsNotNone(win.txt_update_repo)
                    self.assertEqual(win.txt_update_repo.text(), "033A/miqat")
                    self.assertIn("Free Forever", win.lbl_tagline.text())
                    self.assertIn("Open Source", win.lbl_tagline.text())
                    self.assertIsNotNone(win.chk_auto_update)
                    self.assertIsNotNone(win.btn_check_update)
                    self.assertIsNotNone(win.btn_rollback_update)
                    self.assertIsNotNone(win.cmb_method)
                    self.assertIsNotNone(win.cmb_school)
                    self.assertIsNotNone(win.cmb_high_lat)
                    self.assertIsNotNone(win.cmb_language)
                    self.assertIsNotNone(win.guard_tab.cmb_x_mode)
                    self.assertIsNotNone(win.guard_tab.btn_gen_x_ext)
                    self.assertIsNotNone(win.guard_tab.btn_open_x_ext)
                    self.assertIsNotNone(win.guard_tab.lbl_urges_badge)
                    self.assertIsNotNone(win.guard_tab.chk_calm_gate)
                    self.assertIsNotNone(win.guard_tab.sp_calm_levels)
                    self.assertIsNotNone(win.guard_tab.btn_test_calm_gate)
                    self.assertIsNotNone(win.guard_tab.btn_copy_token)
                    self.assertIsNotNone(win.guard_tab.btn_rotate_token)
                    self.assertIsNotNone(win.guard_tab.btn_package_zips)
                    self.assertIsNotNone(win.guard_tab.chk_shorts_curfew)
                    self.assertIsNotNone(win.guard_tab.lbl_shorts_usage)
                    self.assertIsNotNone(win.game_guard)
                    self.assertIsNotNone(win.game_guard_card)
                    self.assertIsNotNone(win.prayer_arc)
                    self.assertIsNotNone(win.bento_calm_gate)
                    self.assertIsNotNone(win.bento_game_guard)
                    self.assertIsNotNone(win.bento_shorts)
                    self.assertIsNotNone(win.lbl_sidebar_bridge)
                    self.assertIsNotNone(win.lbl_sidebar_urges)
                    self.assertIsNotNone(win.guard_tab.layer3_card)
                    status_snap = win._build_bridge_status()
                    self.assertIn("prayer_curfew_active", status_snap)
                    self.assertIn("shorts_policy", status_snap)
                    self.assertEqual(status_snap["extension_version"], "2.3.0")

                    # Dynamic city title & RTL switching
                    win._apply_new_location({
                        "city": "Berlin", "country": "Germany", "country_code": "DE",
                        "lat": 52.52, "lon": 13.405, "timezone": "Europe/Berlin", "method": 3,
                    })
                    self.assertEqual(win.windowTitle(), "Berlin — Miqat")
                    i18n.set_language("ar")
                    i18n.apply_qt_layout_direction(win, "ar")
                    from PyQt6.QtCore import Qt
                    self.assertEqual(win.layoutDirection(), Qt.LayoutDirection.RightToLeft)
                    i18n.set_language("en")
                    i18n.apply_qt_layout_direction(win, "en")

                    # Verify 3-day-type UI & removal of SeasonPreviewBar
                    self.assertFalse(hasattr(win, "season_bar"))
                    self.assertIsNotNone(win.day_type_bar)
                    self.assertIsNotNone(win.btn_presets)
                    self.assertEqual(len(win.work_day_checks), 7)
                    self.assertFalse(win.should_show_first_run())

                    # Switch between Work Days, Friday, and Days Off profiles
                    win._on_day_type_selected("friday")
                    self.assertEqual(win.viewing_day_type, "friday")
                    self.assertTrue(any(b["id"] == "jumuah" for b in win.current_blocks))

                    win._on_day_type_selected("day_off")
                    self.assertEqual(win.viewing_day_type, "day_off")
                    self.assertGreater(len(win.current_blocks), 0)

                    # Today override flips active day type without touching weekly work_days
                    orig_work_days = list(win.data["schedule_config"]["work_days"])
                    win._on_today_override_changed("day_off")
                    self.assertEqual(win.data["schedule_config"]["today_override"]["day_type"], "day_off")
                    self.assertEqual(win.data["schedule_config"]["work_days"], orig_work_days)
                    win._on_today_override_changed(None)
                    self.assertIsNone(win.data["schedule_config"]["today_override"]["day_type"])

                    # Construct FirstRunWelcomeDialog, PresetsManagerDialog & TaskEditorDialog cleanly
                    w_dlg = tu.FirstRunWelcomeDialog(win.today_prayers, parent=win)
                    self.assertEqual(w_dlg.list_presets.count(), 5)
                    w_dlg._btn_mon_fri.click()
                    self.assertEqual(w_dlg.selected_work_days(), se.WORK_WEEK_PRESETS["mon_fri"])
                    w_dlg.close()
                    w_dlg.deleteLater()

                    p_dlg = tu.PresetsManagerDialog(win.data, win.today_prayers, parent=win)
                    self.assertEqual(p_dlg.list_builtin.count(), 5)
                    p_dlg.close()
                    p_dlg.deleteLater()

                    dlg = tu.TaskEditorDialog(None, parent=win, day_type="friday")
                    new_t = dlg.get_task_dict()
                    self.assertIn("id", new_t)
                    self.assertIn("mode", new_t)
                    dlg.close()

                    # Check migration persisted to temp data.json
                    saved = json.loads(MIQAT.DATA_FILE.read_text(encoding="utf-8"))
                    self.assertIn("tasks", saved)
                    self.assertIn("day_profiles", saved)
                    self.assertEqual(set(saved["day_profiles"].keys()), {"work_day", "friday", "day_off"})
                    self.assertIn("schedule_config", saved)
                    self.assertTrue(saved["first_run_complete"])
                    self.assertIn("content_guard", saved)
                    self.assertIn("2026-12-20", saved["days"])
                    self.assertEqual(saved["settings"]["update_repo"], "033A/miqat")
            finally:
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache

    def test_live_language_switching_and_rtl(self):
        from PyQt6.QtCore import Qt

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            orig_data = MIQAT.DATA_FILE
            orig_cache = MIQAT.CACHE_FILE
            orig_app_dir = MIQAT.APP_DIR
            orig_legacy = MIQAT.LEGACY_APP_DIR
            orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "miqat-guard-extension"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({"first_run_complete": True, "settings": {"bridge_port": 0, "language": "en"}}),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                    win.set_app_language("ar", save=False)
                    self.assertEqual(win.layoutDirection(), Qt.LayoutDirection.RightToLeft)
                    self.assertIn(i18n.TRANSLATIONS["ar"]["nav_timeline"], win._nav_buttons[0].text())
                    self.assertIn(i18n.TRANSLATIONS["ar"]["day_work"], win.day_type_bar._buttons["work_day"].text())
                    self.assertEqual(win.bento_calm_gate._lbl_title.text(), i18n.TRANSLATIONS["ar"]["bento_calm_title"])
                    self.assertEqual(win._build_bridge_status()["lang"], "ar")

                    win.set_app_language("de", save=False)
                    self.assertEqual(win.layoutDirection(), Qt.LayoutDirection.LeftToRight)
                    self.assertIn(i18n.TRANSLATIONS["de"]["nav_timeline"], win._nav_buttons[0].text())
                    self.assertIn(i18n.TRANSLATIONS["de"]["day_work"], win.day_type_bar._buttons["work_day"].text())
                    self.assertEqual(win.bento_calm_gate._lbl_title.text(), i18n.TRANSLATIONS["de"]["bento_calm_title"])
                    self.assertEqual(win._build_bridge_status()["lang"], "de")

                    win.set_app_language("en", save=False)
                    self.assertEqual(win.layoutDirection(), Qt.LayoutDirection.LeftToRight)
                    self.assertEqual(win._build_bridge_status()["lang"], "en")
            finally:
                i18n.set_language("en")
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache

    def test_auto_sync_local_extension_upgrades_and_preserves_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            orig_data = MIQAT.DATA_FILE
            orig_cache = MIQAT.CACHE_FILE
            orig_app_dir = MIQAT.APP_DIR
            orig_legacy = MIQAT.LEGACY_APP_DIR
            orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
            ext_dir = tmp_dir / "miqat-guard-extension"
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = ext_dir
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({"days": {}, "settings": {"bridge_port": 0, "notifications": False}}),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()

                # Missing extension dir -> no-op
                self.assertFalse(win._auto_sync_local_extension(ext_dir=ext_dir, notify=False))

                # Seed older v1.2.0 extension + custom local_config.json token/port
                ext_dir.mkdir(parents=True)
                (ext_dir / "manifest.json").write_text(
                    json.dumps({"manifest_version": 3, "version": "1.2.0", "name": "Old Guard"}),
                    encoding="utf-8",
                )
                saved_token = "c0ffee01" * 4
                (ext_dir / "local_config.json").write_text(
                    json.dumps({"bridge_token": saved_token, "bridge_port": 49123}),
                    encoding="utf-8",
                )

                self.assertTrue(win._auto_sync_local_extension(ext_dir=ext_dir, notify=False))
                upgraded_mf = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(upgraded_mf["version"], cb.X_GUARD_EXT_VERSION)
                preserved_cfg = json.loads((ext_dir / "local_config.json").read_text(encoding="utf-8"))
                self.assertEqual(preserved_cfg["bridge_token"], saved_token)
                self.assertEqual(preserved_cfg["bridge_port"], 49123)
                self.assertIn(
                    f"auto-updated to v{cb.X_GUARD_EXT_VERSION}",
                    win.guard_tab.lbl_x_ext_status.text(),
                )
                # Repeat run is a no-op once versions match
                self.assertFalse(win._auto_sync_local_extension(ext_dir=ext_dir, notify=False))
            finally:
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache

    def test_stop_background_threads_detaches_slow_thread_without_abort(self):
        import threading
        from PyQt6.QtCore import QEvent, QThread

        started_evt = threading.Event()
        release_evt = threading.Event()

        class _SlowThread(QThread):
            def run(self):
                started_evt.set()
                release_evt.wait(timeout=3.0)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            orig_data = MIQAT.DATA_FILE
            orig_cache = MIQAT.CACHE_FILE
            orig_app_dir = MIQAT.APP_DIR
            orig_legacy = MIQAT.LEGACY_APP_DIR
            orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "miqat-guard-extension"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({"days": {}, "settings": {"bridge_port": 0}}),
                encoding="utf-8",
            )
            win = None
            dummy = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                dummy = _SlowThread(parent=win)
                win._track_thread(dummy, "_fetch_thread")
                dummy.start()
                self.assertTrue(started_evt.wait(timeout=2.0))

                win.stop_background_threads(timeout_ms=30)
                self.assertIn(dummy, MIQAT._DETACHED_BG_THREADS)
                win.game_guard.shutdown()
                win.bridge_server.stop()
                win.guard_tab.shutdown()
                win.tray.hide()
                win._force_quit = True
                win.close()
                win.deleteLater()
                win = None
                self.app.processEvents()

                self.assertIn(dummy, MIQAT._DETACHED_BG_THREADS)
                release_evt.set()
                self.assertTrue(dummy.wait(1500))
                self.app.processEvents()
                self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.app.processEvents()
                self.assertNotIn(dummy, MIQAT._DETACHED_BG_THREADS)
            finally:
                release_evt.set()
                if dummy is not None:
                    try:
                        if dummy.isRunning():
                            dummy.wait(1500)
                    except RuntimeError:
                        pass
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache


class TestGameGuard(unittest.TestCase):
    def test_process_classification_and_zero_false_positives(self):
        data: dict = {}
        self.assertTrue(gg.ensure_game_guard_config(data))
        cfg = data["game_guard"]
        cfg["block_steam"] = True
        cfg["block_epic"] = True
        cfg["custom_keywords"] = ["RocketLeague", "Fortnite"]

        # Steam signatures
        m_steam = gg.classify_process(1001, "steam", "/usr/bin/steam", cfg, self_pid=9999)
        self.assertIsNotNone(m_steam)
        self.assertEqual(m_steam["category"], "steam")
        self.assertIsNone(m_steam["flatpak_id"])

        m_reaper = gg.classify_process(1002, "reaper", "reaper SteamLaunch AppId=252950", cfg, self_pid=9999)
        self.assertIsNotNone(m_reaper)
        self.assertEqual(m_reaper["category"], "steam")

        m_pv = gg.classify_process(1003, "pressure-vessel", "/home/u/.steam/pressure-vessel/bin/pv", cfg, self_pid=9999)
        self.assertIsNotNone(m_pv)
        self.assertEqual(m_pv["category"], "steam")

        m_sflat = gg.classify_process(
            1004, "bwrap", "flatpak run com.valvesoftware.Steam", cfg, self_pid=9999
        )
        self.assertIsNotNone(m_sflat)
        self.assertEqual(m_sflat["flatpak_id"], gg.STEAM_FLATPAK_ID)

        m_sgame = gg.classify_process(
            1005, "wine64-preloader", "/home/u/.local/share/Steam/steamapps/common/Game/game.exe", cfg, self_pid=9999
        )
        self.assertIsNotNone(m_sgame)
        self.assertEqual(m_sgame["category"], "steam")

        # Epic signatures
        m_heroic = gg.classify_process(2001, "heroic", "/opt/Heroic/heroic", cfg, self_pid=9999)
        self.assertIsNotNone(m_heroic)
        self.assertEqual(m_heroic["category"], "epic")

        m_leg = gg.classify_process(2002, "legendary", "python3 /usr/bin/legendary launch Sugar", cfg, self_pid=9999)
        self.assertIsNotNone(m_leg)
        self.assertEqual(m_leg["category"], "epic")

        m_egl = gg.classify_process(
            2003, "EpicGamesLaunch", "C:\\Program Files\\Epic Games\\Launcher\\EpicGamesLauncher.exe", cfg, self_pid=9999
        )
        self.assertIsNotNone(m_egl)
        self.assertEqual(m_egl["category"], "epic")

        m_eflat = gg.classify_process(
            2004, "bwrap", "flatpak run com.heroicgameslauncher.hgl", cfg, self_pid=9999
        )
        self.assertIsNotNone(m_eflat)
        self.assertEqual(m_eflat["flatpak_id"], gg.HEROIC_FLATPAK_ID)

        # Custom executable keyword
        m_custom = gg.classify_process(3001, "RocketLeague", "Z:\\games\\RocketLeague.exe", cfg, self_pid=9999)
        self.assertIsNotNone(m_custom)
        self.assertEqual(m_custom["category"], "custom")

        # False-positive allowlist (browsers, editors, terminals, Miqat itself, kernel/self)
        self.assertIsNone(gg.classify_process(4001, "firefox", "/usr/lib/firefox/firefox https://store.steampowered.com", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4002, "chromium-browse", "/usr/bin/chromium --app=https://epicgames.com", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4003, "code", "/usr/share/code/code /home/u/steamapps/common/notes.md", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4004, "kate", "/usr/bin/kate /home/u/Epic Games/todo.txt", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4005, "konsole", "/usr/bin/konsole -e vim RocketLeague", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4006, "bash", "/bin/bash -c echo steam heroic Fortnite", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4007, "python3", "python3 /home/u/.local/bin/miqat.py", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(4008, "gnome-software", "/usr/bin/gnome-software --search rare", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(9999, "steam", "/usr/bin/steam", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(1, "steam", "/usr/bin/steam", cfg, self_pid=9999))
        self.assertIsNone(gg.classify_process(5000, "steam", "", cfg, self_pid=9999))

    def test_budget_midnight_reset_and_curfew_policy(self):
        data: dict = {}
        gg.ensure_game_guard_config(data)
        cfg = data["game_guard"]
        prayers = {"Fajr": 300, "Dhuhr": 750, "Asr": 930, "Maghrib": 1065, "Isha": 1150}

        # Off mode never blocks
        d_off = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 12, 0), prayers=prayers, focus_lock_active=True)
        self.assertFalse(d_off.should_block)

        # Hard block always blocks
        cfg["mode"] = "hard_block"
        d_hard = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 12, 0), prayers=prayers, focus_lock_active=False)
        self.assertTrue(d_hard.should_block)
        self.assertEqual(d_hard.reason, "hard_block")

        # Schedule & budget mode
        cfg["mode"] = "schedule_and_budget"
        cfg["daily_budget_min"] = 30
        cfg["usage_date"] = "2026-06-01"
        cfg["used_seconds"] = 600
        cfg["block_quiet_hours"] = True
        cfg["quiet_start_min"] = 23 * 60
        cfg["quiet_end_min"] = 5 * 60

        # Open window with remaining budget
        d_ok = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 14, 0), prayers=prayers, focus_lock_active=False)
        self.assertFalse(d_ok.should_block)
        self.assertEqual(d_ok.remaining_sec, 1200)

        # Focus Lock blocks
        d_focus = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 14, 0), prayers=prayers, focus_lock_active=True)
        self.assertTrue(d_focus.should_block)
        self.assertEqual(d_focus.reason, "focus_lock")

        # Pre-prayer buffer (15m before Dhuhr 12:30 -> 12:15) blocks
        d_prayer = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 12, 20), prayers=prayers, focus_lock_active=False)
        self.assertTrue(d_prayer.should_block)
        self.assertIn("prayer", d_prayer.reason)

        # Overnight quiet hours wrap-around (01:00) blocks
        self.assertTrue(gg.is_in_quiet_hours(60, 23 * 60, 5 * 60))
        self.assertFalse(gg.is_in_quiet_hours(12 * 60, 23 * 60, 5 * 60))
        d_quiet = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 1, 0), prayers=prayers, focus_lock_active=False)
        self.assertTrue(d_quiet.should_block)
        self.assertEqual(d_quiet.reason, "quiet_hours")

        # Exhausted budget blocks
        cfg["used_seconds"] = 1800
        d_empty = gg.evaluate_game_policy(cfg, now_dt=datetime(2026, 6, 1, 14, 0), prayers=prayers, focus_lock_active=False)
        self.assertTrue(d_empty.should_block)
        self.assertEqual(d_empty.reason, "budget_exhausted")

        # Midnight rollover resets used_seconds and bonus_minutes_today
        cfg["bonus_minutes_today"] = 15
        cfg["warned_5m_date"] = "2026-06-01"
        cfg["warned_1m_date"] = "2026-06-01"
        self.assertTrue(gg.reset_daily_usage_if_needed(cfg, "2026-06-02"))
        self.assertEqual(cfg["used_seconds"], 0)
        self.assertEqual(cfg["bonus_minutes_today"], 0)
        self.assertEqual(cfg["warned_5m_date"], "")
        self.assertEqual(cfg["warned_1m_date"], "")
        self.assertFalse(gg.reset_daily_usage_if_needed(cfg, "2026-06-02"))

    def test_terminate_game_processes_stubbed(self):
        cmds: list[list[str]] = []
        kills: list[tuple[int, int]] = []
        scheduled: list[tuple[list[int], int]] = []

        matches = [
            {"pid": 111, "comm": "bwrap", "cmdline": "flatpak run com.valvesoftware.Steam", "category": "steam", "label": "Steam", "flatpak_id": gg.STEAM_FLATPAK_ID},
            {"pid": 222, "comm": "steam", "cmdline": "/usr/bin/steam", "category": "steam", "label": "Steam", "flatpak_id": None},
        ]
        actions = gg.terminate_game_processes(
            matches,
            is_windows=False,
            run_cmd=lambda c, **_kw: cmds.append(list(c)),
            kill_fn=lambda pid, sig: kills.append((pid, sig)),
            schedule_sigkill_fn=lambda pids, delay_ms: scheduled.append((list(pids), delay_ms)),
        )
        self.assertTrue(len(actions) >= 2)
        self.assertIn(["flatpak", "kill", gg.STEAM_FLATPAK_ID], cmds)
        self.assertEqual(len(kills), 2)
        self.assertEqual(len(scheduled), 1)
        self.assertEqual(scheduled[0][1], 3000)


class TestBridgeShortsUsage(unittest.TestCase):
    def test_shorts_usage_endpoint_auth_validation_and_sanitization(self):
        import http.client

        token = "b" * 32
        received: list[dict] = []

        def on_shorts(payload: dict) -> dict:
            received.append(dict(payload))
            return dict(payload)

        srv = bs.LocalBridgeServer(
            token=token,
            status_provider=lambda: {
                "app_version": upd.APP_VERSION,
                "prayer_curfew_active": True,
                "shorts_policy": {"block_during_focus": True, "block_before_prayer": True},
            },
            port=0,
            on_shorts_usage=on_shorts,
        )
        self.assertTrue(srv.start(), f"Bridge failed to start: {srv.last_error}")
        try:
            port = srv.bound_port

            def req(method, path, headers=None, body=None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                conn.request(method, path, body=body, headers=headers or {})
                resp = conn.getresponse()
                raw = resp.read().decode("utf-8")
                conn.close()
                return resp.status, raw

            # Missing/wrong token -> 401
            st, _ = req("POST", "/api/v1/shorts-usage", {"Host": f"127.0.0.1:{port}"}, body="{}")
            self.assertEqual(st, 401)
            st, _ = req(
                "POST",
                "/api/v1/shorts-usage",
                {"Host": f"127.0.0.1:{port}", "X-Bridge-Token": "wrong"},
                body="{}",
            )
            self.assertEqual(st, 401)

            # Malformed JSON / non-object JSON -> 400
            for bad_body in ("not-json", "[1,2,3]", ""):
                st, raw = req(
                    "POST",
                    "/api/v1/shorts-usage",
                    {"Host": f"127.0.0.1:{port}", "X-Bridge-Token": token},
                    body=bad_body,
                )
                self.assertEqual(st, 400)
                self.assertEqual(json.loads(raw)["error"], "invalid_json")

            # Valid payload sanitizes fields and triggers callback
            today_iso = date.today().isoformat()
            st, raw = req(
                "POST",
                "/api/v1/shorts-usage",
                {"Host": f"127.0.0.1:{port}", "X-Bridge-Token": token},
                body=json.dumps({
                    "date": today_iso,
                    "youtube_shorts": 125.9,
                    "instagram_reels": True,
                    "tiktok": -10,
                    "facebook_reels": 999999,
                }),
            )
            self.assertEqual(st, 200)
            resp_json = json.loads(raw)
            self.assertTrue(resp_json["ok"])
            self.assertEqual(
                resp_json["usage"],
                {
                    "date": today_iso,
                    "youtube_shorts": 125,
                    "instagram_reels": 0,
                    "tiktok": 0,
                    "facebook_reels": 86400,
                    "bonusMin": 0,
                    "blockedToday": 0,
                },
            )
            self.assertEqual(len(received), 1)

            # GET /api/v1/status includes prayer_curfew_active, shorts_policy, extension_version
            st, raw = req(
                "GET",
                "/api/v1/status",
                {"Host": f"127.0.0.1:{port}", "X-Bridge-Token": token},
            )
            self.assertEqual(st, 200)
            status = json.loads(raw)
            self.assertTrue(status["prayer_curfew_active"])
            self.assertEqual(
                status["shorts_policy"],
                {"block_during_focus": True, "block_before_prayer": True},
            )
            self.assertEqual(status["extension_version"], "2.3.0")
        finally:
            srv.stop()


class TestMiqatDesignSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_exact_design_tokens_in_theme_qss_and_extension_css(self):
        expected = [
            "#093624",
            "#111622",
            "#1A2130",
            "#212A3C",
            "#E6C252",
            "#00E599",
            "#124E35",
            "#EF4444",
            "#F59E0B",
        ]
        qss = ut.build_app_qss().upper()
        for hex_col in expected:
            self.assertIn(hex_col, qss, f"Missing {hex_col} in build_app_qss()")

        popup_css = cb.build_x_guard_popup_css().upper()
        calm_css = cb.build_x_guard_calm_gate_css().upper()
        shorts_css = cb.build_x_guard_shorts_blocked_css().upper()
        focus_css = cb.build_x_guard_focus_blocked_css().upper()
        for css_name, css_text in [
            ("popup.css", popup_css),
            ("calm_gate.css", calm_css),
            ("shorts_blocked.css", shorts_css),
            ("focus_blocked.css", focus_css),
        ]:
            for core_col in ("#093624", "#111622", "#1A2130", "#E6C252", "#00E599"):
                self.assertIn(core_col, css_text, f"Missing {core_col} in {css_name}")

    def test_svg_icons_and_export(self):
        app_icon = ut.create_miqat_app_icon()
        self.assertFalse(app_icon.isNull())
        for name in (
            "timeline",
            "focus_lock",
            "content_guard",
            "game_guard",
            "shorts_regulator",
            "settings",
            "Fajr",
            "Dhuhr",
            "Asr",
            "Maghrib",
            "Isha",
        ):
            pm = ut.get_pixmap(name, 20)
            self.assertFalse(pm.isNull(), f"Null pixmap for {name}")
            ic = ut.get_icon(name, 20)
            self.assertFalse(ic.isNull(), f"Null icon for {name}")

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "icons" / "miqat.svg"
            res = ut.export_app_icon_svg(out)
            self.assertEqual(res, out)
            self.assertTrue(out.is_file())
            txt = out.read_text(encoding="utf-8")
            self.assertIn("<svg", txt)
            self.assertIn("#E6C252", txt)

    def test_bento_widgets_and_arc_zero_rebuild_update(self):
        prayers = {"Fajr": 322, "Sunrise": 400, "Dhuhr": 711, "Asr": 878, "Maghrib": 1013, "Isha": 1098}
        arc = tu.CelestialPrayerArcWidget()
        arc.resize(800, 150)
        arc.set_state(prayers, 950, {"city": "Amman", "country": "Jordan", "lat": 31.95}, live=True, is_today=True)
        arc.update_now(955)
        self.assertEqual(arc._now_min, 955)

        calm = tu.CalmGateBentoCard()
        calm.update_state(urges_count=3, strict_locked=True, strict_rem_text="23h left")
        self.assertIn("3", calm.lbl_urges.text())
        self.assertIn("Active", calm.lbl_strict.text())
        calm.stop_animation()

        gg_card = tu.GameGuardBentoCard()
        gg_card.update_state(
            cfg={"mode": "schedule_and_budget", "daily_budget_min": 60, "block_steam": True, "block_epic": True},
            status={"used_seconds": 42 * 60, "budget_sec": 60 * 60, "remaining_sec": 18 * 60, "should_block": True, "reason": "focus_lock"},
        )
        self.assertIn("42m / 60m", gg_card.lbl_summary.text())

        shorts_card = tu.ShortsRegulatorBentoCard()
        shorts_card.update_state(
            usage={"youtube_shorts": 312, "instagram_reels": 195, "tiktok": 0, "facebook_reels": 164},
            bridge_running=True,
            bridge_port=48731,
            daily_budget_min=15,
        )
        self.assertIn("Connected", shorts_card.lbl_bridge_pill.text())

        for w in (arc, calm, gg_card, shorts_card):
            w.deleteLater()
        self.app.processEvents()

    def test_six_themes_registry_qss_and_icons(self):
        required_keys = {
            "id", "name_key", "sidebar", "sidebar_active", "sidebar_text",
            "bg", "card", "surface", "border", "primary", "accent",
            "floating_bg", "floating_border", "danger", "warning",
            "text", "text_secondary", "text_muted", "is_light",
        }
        self.assertEqual(len(ut.THEME_ORDER), 6)
        self.assertEqual(len(ut.THEMES), 6)
        self.assertEqual(ut.resolve_theme_id("nonexistent_theme"), "nocturnal_emerald")
        self.assertEqual(ut.resolve_theme_id(None), "nocturnal_emerald")

        orig_tid = ut.get_active_theme_id()
        try:
            for tid in ut.THEME_ORDER:
                pal = ut.get_theme(tid)
                self.assertTrue(required_keys.issubset(pal.keys()), f"Missing keys in {tid}")
                qss = ut.build_qss(tid).upper()
                self.assertTrue(len(qss) > 500)
                self.assertIn(pal["bg"].upper(), qss, f"bg missing in QSS for {tid}")
                self.assertIn(pal["primary"].upper(), qss, f"primary missing in QSS for {tid}")
                ic = ut.get_icon("timeline", size=18, theme_id=tid)
                self.assertFalse(ic.isNull(), f"Null icon for {tid}")
                svg = ut.build_app_icon_svg(tid)
                self.assertIn("<svg", svg)
                self.assertIn(pal["primary"], svg)
        finally:
            ut.set_active_theme(orig_tid)

    def test_extension_six_theme_css_and_theme_helper(self):
        for css_name, css_fn in (
            ("popup.css", cb.build_x_guard_popup_css),
            ("calm_gate.css", cb.build_x_guard_calm_gate_css),
            ("focus_blocked.css", cb.build_x_guard_focus_blocked_css),
            ("shorts_blocked.css", cb.build_x_guard_shorts_blocked_css),
        ):
            css_text = css_fn()
            for tid in ut.THEME_ORDER:
                self.assertIn(f'[data-theme="{tid}"]', css_text, f"Missing {tid} in {css_name}")

        popup_html = cb.build_x_guard_popup_html()
        self.assertIn('id="themeSelect"', popup_html)
        for tid in ut.THEME_ORDER:
            self.assertIn(f'value="{tid}"', popup_html)

        ext_js = cb.build_x_guard_ext_i18n_js()
        self.assertIn("global.MiqatTheme", ext_js)
        self.assertIn("getPillStyle", ext_js)
        self.assertIn("resolveTheme", ext_js)
        self.assertIn("applyTheme", ext_js)

        import re
        m = re.search(r"const DICTS = (\{.*?\n\});", ext_js, re.S)
        self.assertIsNotNone(m, "DICTS block not found in ext_i18n.js")
        dicts = json.loads(m.group(1))
        self.assertEqual(set(dicts.keys()), {"en", "ar", "de", "tr", "fr", "id", "ur"})
        en_keys = set(dicts["en"].keys())
        theme_keys = {
            "theme_lbl",
            "theme_nocturnal_emerald",
            "theme_warm_daylight",
            "theme_frosted_aurora",
            "theme_desert_dusk",
            "theme_andalusian_cobalt",
            "theme_oled_stealth",
        }
        self.assertTrue(theme_keys.issubset(en_keys))
        for lang, d in dicts.items():
            self.assertEqual(set(d.keys()), en_keys, f"Key mismatch in ext_i18n {lang}")

    def test_live_apply_theme_all_six_themes_offscreen(self):
        from unittest import mock

        orig_app_dir = MIQAT.APP_DIR
        orig_legacy = MIQAT.LEGACY_APP_DIR
        orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
        orig_data = MIQAT.DATA_FILE
        orig_cache = MIQAT.CACHE_FILE
        orig_tid = ut.get_active_theme_id()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "no_ext"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({"days": {}, "settings": {"bridge_port": 0, "notifications": False}}),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                    for tid in ut.THEME_ORDER:
                        applied = win.apply_theme(tid, save=True)
                        self.assertEqual(applied, tid)
                        self.assertEqual(win.data["theme"], tid)
                        self.assertEqual(ut.get_active_theme_id(), tid)
                        saved = json.loads(MIQAT.DATA_FILE.read_text(encoding="utf-8"))
                        self.assertEqual(saved["theme"], tid)
                        self.assertEqual(win._build_bridge_status()["theme"], tid)
                    win.apply_theme("nocturnal_emerald", save=True)
            finally:
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                ut.set_active_theme(orig_tid)
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache


class TestThreeDayTypesAndPresets(unittest.TestCase):
    def test_day_type_resolution_and_today_override_rollover(self):
        # Known dates in Dec 2026: Mon=21, Tue=22, Wed=23, Thu=24, Fri=25, Sat=26, Sun=27
        mon, fri, sat, sun = date(2026, 12, 21), date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 27)

        sc_st = {"work_days": se.WORK_WEEK_PRESETS["sun_thu"], "today_override": {"date": None, "day_type": None}}
        self.assertEqual(se.resolve_day_type(sun, sc_st), ("work_day", False))
        self.assertEqual(se.resolve_day_type(mon, sc_st), ("work_day", False))
        self.assertEqual(se.resolve_day_type(fri, sc_st), ("friday", False))
        self.assertEqual(se.resolve_day_type(sat, sc_st), ("day_off", False))

        sc_mf = {"work_days": se.WORK_WEEK_PRESETS["mon_fri"], "today_override": {"date": None, "day_type": None}}
        self.assertEqual(se.resolve_day_type(mon, sc_mf), ("work_day", False))
        # Friday always maps to "friday" unless explicitly overridden
        self.assertEqual(se.resolve_day_type(fri, sc_mf), ("friday", False))
        self.assertEqual(se.resolve_day_type(sat, sc_mf), ("day_off", False))
        self.assertEqual(se.resolve_day_type(sun, sc_mf), ("day_off", False))

        # Today override applies only on matching date and clears on rollover
        data: dict = {"schedule_config": sc_st}
        se.ensure_tasks_config(data)
        se.set_today_override(data, "day_off", target_date=mon)
        self.assertEqual(se.resolve_day_type(mon, data["schedule_config"]), ("day_off", True))
        self.assertEqual(se.resolve_day_type(date(2026, 12, 22), data["schedule_config"]), ("work_day", False))
        self.assertTrue(se.clear_stale_today_override(data, today=date(2026, 12, 22)))
        self.assertIsNone(data["schedule_config"]["today_override"]["day_type"])

    def test_starter_presets_global_custom_crud_and_json_roundtrip(self):
        presets = se.get_starter_presets()
        self.assertEqual([p["id"] for p in presets], ["balanced", "student", "developer", "nine_to_five", "blank"])
        forbidden = ("sprechcard", "amman", "rocket league")
        for p in presets:
            for dt in se.DAY_TYPES:
                self.assertIn(dt, p["day_profiles"])
                self.assertGreater(len(p["day_profiles"][dt]), 0)
            blob = json.dumps(p).lower()
            for term in forbidden:
                self.assertNotIn(term, blob, f"Preset {p['id']} leaked personal term '{term}'")

        data: dict = {"days": {"2026-12-20": {"done": {"fajr": True}, "notes": {}, "reflection": "", "focus_min": 10}}}
        se.ensure_tasks_config(data)
        self.assertFalse(data["first_run_complete"] is False)  # existing history -> skip onboarding

        dev = se.get_starter_preset("developer")
        assert dev is not None
        se.apply_preset(data, dev)
        self.assertEqual(data["schedule_config"]["active_preset_id"], "developer")
        self.assertTrue(any(t["id"] == "code_am" for t in data["day_profiles"]["work_day"]))
        self.assertIn("2026-12-20", data["days"])

        saved = se.save_custom_preset(data, "My Deep Week", "Custom test preset")
        self.assertIn(saved["id"], data["custom_presets"])
        exported = se.export_preset_json(saved, work_days=[6, 0, 1, 2, 3])
        imported = se.import_preset_json(exported)
        self.assertEqual(imported["name"], "My Deep Week")
        self.assertEqual(imported["work_days"], [6, 0, 1, 2, 3])
        self.assertEqual(
            [t["id"] for t in imported["day_profiles"]["work_day"]],
            [t["id"] for t in saved["day_profiles"]["work_day"]],
        )

        with self.assertRaises(ValueError):
            se.import_preset_json("not valid json")
        with self.assertRaises(ValueError):
            se.import_preset_json(json.dumps({"name": "Bad"}))

        self.assertTrue(se.delete_custom_preset(data, saved["id"]))
        self.assertNotIn(saved["id"], data["custom_presets"])
        self.assertFalse(se.delete_custom_preset(data, "nonexistent"))

    def test_zero_data_loss_migration_vs_brand_new_install(self):
        # Brand-new empty install -> first_run_complete is False
        fresh: dict = {"days": {}, "settings": {}}
        self.assertTrue(se.ensure_tasks_config(fresh))
        self.assertFalse(fresh["first_run_complete"])
        self.assertEqual(set(fresh["day_profiles"].keys()), {"work_day", "friday", "day_off"})
        self.assertFalse(se.ensure_tasks_config(fresh))

        # Legacy install with custom tasks, history, tokens, guard settings
        legacy = {
            "days": {"2026-12-19": {"done": {"custom_1": True}, "notes": {"custom_1": "kept"}, "reflection": "ok", "focus_min": 30}},
            "tasks": [{"id": "custom_1", "title": "My Custom Task", "mode": "fixed", "fixed_start": "10:00", "fixed_end": "11:00"}],
            "settings": {"bridge_token": "tok123"},
            "content_guard": {"urges_defeated": 7},
            "game_guard": {"mode": "hard_block"},
            "workplaces": [{"id": "wp1", "name": "Code", "apps": ["code"]}],
        }
        self.assertTrue(se.ensure_tasks_config(legacy))
        self.assertTrue(legacy["first_run_complete"])
        self.assertEqual(legacy["day_profiles"]["work_day"][0]["id"], "custom_1")
        self.assertGreater(len(legacy["day_profiles"]["friday"]), 0)
        self.assertGreater(len(legacy["day_profiles"]["day_off"]), 0)
        self.assertEqual(legacy["settings"]["bridge_token"], "tok123")
        self.assertEqual(legacy["content_guard"]["urges_defeated"], 7)
        self.assertEqual(legacy["game_guard"]["mode"], "hard_block")
        self.assertEqual(legacy["workplaces"][0]["id"], "wp1")
        self.assertIn("2026-12-19", legacy["days"])
        # Idempotent second call
        self.assertFalse(se.ensure_tasks_config(legacy))


class TestRepoLegalDocs(unittest.TestCase):
    def test_license_contributing_and_readme_present(self):
        repo_dir = Path.home() / "projects" / "miqat"
        if not repo_dir.is_dir():
            repo_dir = BIN_DIR
        lic_path = repo_dir / "LICENSE"
        contrib_path = repo_dir / "CONTRIBUTING.md"
        readme_path = repo_dir / "README.md"
        if not lic_path.is_file():
            self.skipTest("Repo legal files not alongside standalone live test copy")

        lic = lic_path.read_text(encoding="utf-8")
        self.assertIn("GNU GENERAL PUBLIC LICENSE", lic)
        self.assertIn("Version 3, 29 June 2007", lic)
        self.assertIn("Copyright (C) 2026 Ahmed Al-Khatib (033A)", lic)

        contrib = contrib_path.read_text(encoding="utf-8")
        self.assertIn("033A", contrib)
        self.assertIn("relicense", contrib.lower())
        self.assertIn("Android", contrib)
        self.assertIn("Miqat", contrib)

        readme = readme_path.read_text(encoding="utf-8")
        self.assertIn("GPL", readme)
        self.assertIn("CONTRIBUTING.md", readme)


class TestAnchorModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        i18n.set_anchor_mode("prayer")
        i18n.set_language("en")

    def test_circadian_five_anchors_strict_chronological_order(self):
        cases = [
            ("Amman", 31.9539, 35.9106, "Asia/Amman", date(2026, 6, 21)),
            ("Amman", 31.9539, 35.9106, "Asia/Amman", date(2026, 12, 21)),
            ("London", 51.5074, -0.1278, "Europe/London", date(2026, 6, 21)),
            ("Oslo", 59.9139, 10.7522, "Europe/Oslo", date(2026, 6, 21)),
            ("Oslo", 59.9139, 10.7522, "Europe/Oslo", date(2026, 12, 21)),
        ]
        for city, lat, lon, tz, target_d in cases:
            anc = lp.calc_circadian_anchors(target_d, lat, lon, tz)
            a1, a2, a3, a4, a5 = (
                anc["Fajr"],
                anc["Dhuhr"],
                anc["Asr"],
                anc["Maghrib"],
                anc["Isha"],
            )
            self.assertEqual(anc["Sunrise"], a1)
            self.assertTrue(
                0 <= a1 < a2 < a3 < a4 < a5 <= 1439,
                f"Bad ordering for {city} {target_d}: {anc}",
            )
            expected_noon = round((a1 + a4) / 2.0)
            self.assertLessEqual(abs(a2 - expected_noon), 1)
            self.assertLess(a3, a4)
            self.assertLessEqual(a5, 1439)

    def test_fixed_anchor_presets_and_normalization(self):
        early = lp.calc_fixed_anchors(lp.FIXED_ANCHOR_PRESETS["early_bird"])
        std = lp.calc_fixed_anchors(lp.FIXED_ANCHOR_PRESETS["standard"])
        owl = lp.calc_fixed_anchors(lp.FIXED_ANCHOR_PRESETS["night_owl"])

        self.assertEqual(early["Fajr"], 5 * 60 + 30)
        self.assertEqual(early["Isha"], 20 * 60 + 30)
        self.assertEqual(std["Fajr"], 7 * 60)
        self.assertEqual(std["Dhuhr"], 12 * 60 + 30)
        self.assertEqual(owl["Fajr"], 9 * 60)
        self.assertEqual(owl["Isha"], 23 * 60 + 30)

        # Malformed or out-of-order inputs safely clamp to strict ascending order
        messy = lp.calc_fixed_anchors(
            {
                "anchor_1": "20:00",
                "anchor_2": "08:00",
                "anchor_3": "bad",
                "anchor_4": "18:00",
                "anchor_5": "23:55",
            }
        )
        vals = [messy["Fajr"], messy["Dhuhr"], messy["Asr"], messy["Maghrib"], messy["Isha"]]
        self.assertEqual(vals, sorted(vals))
        self.assertEqual(len(set(vals)), 5)

        # Existing installs default to 'prayer' and migration is idempotent
        legacy: dict = {"days": {"2026-01-01": {}}}
        self.assertTrue(lp.ensure_anchor_config(legacy))
        self.assertEqual(legacy["anchor_mode"], "prayer")
        self.assertEqual(legacy["fixed_anchors"], lp.DEFAULT_FIXED_ANCHORS)
        self.assertFalse(lp.ensure_anchor_config(legacy))

    def test_day_type_resolution_by_anchor_mode(self):
        fri = date(2026, 12, 25)  # Friday
        sc_mf = {"work_days": se.WORK_WEEK_PRESETS["mon_fri"], "today_override": {"date": None, "day_type": None}}
        sc_st = {"work_days": se.WORK_WEEK_PRESETS["sun_thu"], "today_override": {"date": None, "day_type": None}}

        self.assertEqual(se.resolve_day_type(fri, sc_mf, anchor_mode="prayer"), ("friday", False))
        self.assertEqual(se.resolve_day_type(fri, sc_mf, anchor_mode="circadian"), ("work_day", False))
        self.assertEqual(se.resolve_day_type(fri, sc_mf, anchor_mode="fixed"), ("work_day", False))
        self.assertEqual(se.resolve_day_type(fri, sc_st, anchor_mode="circadian"), ("day_off", False))

        # Leftover friday override is ignored in secular modes
        sc_ov = {"work_days": se.WORK_WEEK_PRESETS["mon_fri"], "today_override": {"date": fri.isoformat(), "day_type": "friday"}}
        self.assertEqual(se.resolve_day_type(fri, sc_ov, anchor_mode="circadian"), ("work_day", False))

    def test_live_anchor_mode_switch_and_bridge_payload_offscreen(self):
        from unittest import mock

        orig_app_dir = MIQAT.APP_DIR
        orig_legacy = MIQAT.LEGACY_APP_DIR
        orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
        orig_data = MIQAT.DATA_FILE
        orig_cache = MIQAT.CACHE_FILE
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "no_ext"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({"days": {}, "settings": {"bridge_port": 0, "notifications": False}}),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                    orig_task_ids = [t["id"] for t in win.data["day_profiles"]["work_day"]]

                    # Default existing install -> prayer mode, Friday tab visible
                    self.assertEqual(win.anchor_mode(), "prayer")
                    self.assertFalse(win.day_type_bar._buttons["friday"].isHidden())

                    # Switch to circadian -> Friday hidden, tasks preserved, secular bridge names
                    win.set_anchor_mode("circadian", save=True)
                    self.assertEqual(win.data["anchor_mode"], "circadian")
                    self.assertEqual(win.prayer_arc._anchor_mode, "circadian")
                    self.assertTrue(win.day_type_bar._buttons["friday"].isHidden())
                    self.assertEqual([t["id"] for t in win.data["day_profiles"]["work_day"]], orig_task_ids)
                    self.assertEqual(i18n.tr_anchor("Fajr"), "Sunrise")
                    self.assertEqual(i18n.tr_anchor("Maghrib"), "Sunset")
                    self.assertIn("Circadian", win._lbl_sched_title.text())
                    payload_circ = win._build_bridge_status()
                    self.assertEqual(payload_circ["anchor_mode"], "circadian")
                    if payload_circ["next_prayer"]:
                        self.assertIn(
                            payload_circ["next_prayer"]["name"],
                            {"Sunrise", "Solar Noon", "Afternoon Dip", "Sunset", "Wind-Down"},
                        )

                    # Switch to fixed -> Friday hidden, fixed panel visible, tasks preserved
                    win.set_anchor_mode("fixed", save=True)
                    self.assertEqual(win.data["anchor_mode"], "fixed")
                    self.assertEqual(win.prayer_arc._anchor_mode, "fixed")
                    self.assertTrue(win.day_type_bar._buttons["friday"].isHidden())
                    self.assertFalse(win._fixed_anchors_panel.isHidden())
                    self.assertEqual([t["id"] for t in win.data["day_profiles"]["work_day"]], orig_task_ids)
                    payload_fix = win._build_bridge_status()
                    self.assertEqual(payload_fix["anchor_mode"], "fixed")
                    if payload_fix["next_prayer"]:
                        self.assertIn(
                            payload_fix["next_prayer"]["name"],
                            {"Morning", "Midday", "Afternoon", "Evening", "Wind-Down"},
                        )

                    # FirstRunWelcomeDialog switches cleanly between modes
                    w_dlg = tu.FirstRunWelcomeDialog(win.today_prayers, parent=win, location=win._location())
                    w_dlg.set_anchor_mode("circadian")
                    self.assertEqual(w_dlg.selected_anchor_mode(), "circadian")
                    self.assertEqual(w_dlg.selected_work_days(), se.WORK_WEEK_PRESETS["mon_fri"])
                    self.assertFalse(w_dlg.preview_tabs.isTabVisible(w_dlg.preview_tabs.indexOf(w_dlg._preview_lists["friday"])))
                    w_dlg.close()
                    w_dlg.deleteLater()

                    # Switch back to prayer -> Friday restored, saved to disk
                    win.set_anchor_mode("prayer", save=True)
                    self.assertFalse(win.day_type_bar._buttons["friday"].isHidden())
                    self.assertEqual(json.loads(MIQAT.DATA_FILE.read_text(encoding="utf-8"))["anchor_mode"], "prayer")
            finally:
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache


class TestContentGuardHardening(unittest.TestCase):
    """Tests for expanded blocklist, search-query filter, custom gating, policies, watchdog, quit gate."""

    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_mylust_and_footjob_blocked_and_benign_allowed(self):
        self.assertIn("mylust.com", cb.DEFAULT_ADULT_DOMAINS)
        self.assertIn("footjob", cb.DEFAULT_NSFW_KEYWORDS)

        for target in ("mylust.com", "www.mylust.com", "https://sub.mylust.com/video/123"):
            blocked, dom = cb.is_blocked_domain(target)
            self.assertTrue(blocked, f"Expected domain blocked: {target}")
            self.assertEqual(dom, "mylust.com")
            b2, reason, matched = cb.match_blocked_url_or_query(target)
            self.assertTrue(b2)
            self.assertEqual(reason, "domain")
            self.assertEqual(matched, "mylust.com")

        for url in (
            "https://www.google.com/search?q=footjob",
            "https://duckduckgo.com/?q=foot+job+video",
            "https://search.yahoo.com/search?p=foot%20job",
            "https://www.bing.com/search?q=foot-job",
            "https://x.com/search?q=footjob&src=typed_query",
        ):
            b, reason, matched = cb.match_blocked_url_or_query(url)
            self.assertTrue(b, f"Expected query blocked: {url}")
            self.assertEqual(reason, "search_query")
            self.assertIn(matched, ("footjob", "foot job"))

        for benign in (
            "https://www.google.com/search?q=python+tutorial",
            "https://example.com/search?p=amman+weather",
            "https://github.com/033A/miqat",
        ):
            b, reason, matched = cb.match_blocked_url_or_query(benign)
            self.assertFalse(b, f"Unexpected false positive on {benign}: {reason}/{matched}")

    def test_custom_domain_and_keyword_add_instant_remove_gated(self):
        from unittest import mock

        data = {}
        cb.ensure_guard_config(data)
        saves = []
        tab = cb.ContentGuardTab(data=data, on_save=lambda: saves.append(1), embed_layer3=False)
        try:
            # Adding domain & keyword is instant (does NOT invoke CalmGateDialog)
            with mock.patch.object(cb, "CalmGateDialog") as gate_cls:
                tab.txt_domain.setText("bad-custom.example")
                tab._add_domain()
                tab.txt_keyword.setText("customfetish")
                tab._add_keyword()
                gate_cls.assert_not_called()
            self.assertIn("bad-custom.example", data["content_guard"]["custom_domains"])
            self.assertIn("customfetish", data["content_guard"]["custom_keywords"])

            # Removing domain or keyword with RESULT_KEPT_GUARD cancels and increments urges_defeated
            tab.lst_domains.setCurrentRow(0)
            tab.lst_keywords.setCurrentRow(0)
            fake_keep = mock.MagicMock()
            fake_keep.exec.return_value = cb.RESULT_KEPT_GUARD
            with mock.patch.object(cb, "CalmGateDialog", return_value=fake_keep) as gate_cls:
                tab._remove_domain()
                tab._remove_keyword()
                self.assertEqual(gate_cls.call_count, 2)
            self.assertIn("bad-custom.example", data["content_guard"]["custom_domains"])
            self.assertIn("customfetish", data["content_guard"]["custom_keywords"])
            self.assertEqual(data["content_guard"]["urges_defeated"], 2)

            # Removing with RESULT_UNLOCK succeeds
            fake_unlock = mock.MagicMock()
            fake_unlock.exec.return_value = cb.RESULT_UNLOCK
            with mock.patch.object(cb, "CalmGateDialog", return_value=fake_unlock):
                tab._remove_domain()
                tab._remove_keyword()
            self.assertNotIn("bad-custom.example", data["content_guard"]["custom_domains"])
            self.assertNotIn("customfetish", data["content_guard"]["custom_keywords"])
        finally:
            tab.shutdown()
            tab.deleteLater()
            self.app.processEvents()

    def test_managed_browser_policy_builders_and_helper_roundtrip(self):
        edge = cb.build_edge_policy(extension_id="a" * 32)
        self.assertIn("edge://extensions", edge["URLBlocklist"])
        self.assertEqual(edge["ExtensionSettings"]["a" * 32]["installation_mode"], "force_installed")

        chrome = cb.build_chrome_policy(extension_id="b" * 32)
        self.assertIn("chrome://extensions", chrome["URLBlocklist"])
        self.assertEqual(chrome["ExtensionSettings"]["b" * 32]["installation_mode"], "force_installed")

        ff_lock = cb.build_firefox_policy(extension_id="miqat-guard@033a.github.io")
        self.assertTrue(ff_lock["policies"]["BlockAboutAddons"])
        self.assertTrue(ff_lock["policies"]["ExtensionSettings"]["miqat-guard@033a.github.io"]["locked"])

        ff_force = cb.build_firefox_policy(
            extension_id="miqat-guard@033a.github.io",
            install_url="https://addons.mozilla.org/firefox/downloads/latest/miqat-guard/addon.xpi",
        )
        self.assertEqual(
            ff_force["policies"]["ExtensionSettings"]["miqat-guard@033a.github.io"]["installation_mode"],
            "force_installed",
        )

        # Roundtrip through helper preserving unrelated Firefox policy keys
        import importlib.util

        helper_path = BIN_DIR / "miqat-guard-helper.py"
        spec = importlib.util.spec_from_file_location("miqat_guard_helper_test", helper_path)
        helper_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper_mod)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            paths = {
                "edge": tmp_dir / "edge" / "miqat_guard.json",
                "chrome": tmp_dir / "chrome" / "miqat_guard.json",
                "firefox": tmp_dir / "firefox" / "policies.json",
            }
            paths["firefox"].parent.mkdir(parents=True, exist_ok=True)
            paths["firefox"].write_text(
                json.dumps({"policies": {"DisableTelemetry": True, "ExtensionSettings": {"other@ext": {"installation_mode": "allowed"}}}}),
                encoding="utf-8",
            )
            bundle = {"edge": edge, "chrome": chrome, "firefox": ff_lock}
            written = helper_mod.apply_browser_policies(bundle, paths=paths)
            self.assertEqual(set(written), {"edge", "chrome", "firefox"})
            self.assertTrue(paths["edge"].is_file())
            self.assertTrue(paths["chrome"].is_file())
            ff_after = json.loads(paths["firefox"].read_text(encoding="utf-8"))
            self.assertTrue(ff_after["policies"]["DisableTelemetry"])
            self.assertIn("other@ext", ff_after["policies"]["ExtensionSettings"])
            self.assertTrue(ff_after["policies"]["BlockAboutAddons"])
            self.assertIn("miqat-guard@033a.github.io", ff_after["policies"]["ExtensionSettings"])

            st = cb.get_browser_policy_status(
                edge_path=paths["edge"],
                chrome_path=paths["chrome"],
                firefox_path=paths["firefox"],
            )
            self.assertTrue(st["any_active"])
            self.assertEqual(set(st["active_browsers"]), {"Edge", "Chrome", "Firefox"})

            removed = helper_mod.remove_browser_policies(paths=paths)
            self.assertEqual(set(removed), {"edge", "chrome", "firefox"})
            self.assertFalse(paths["edge"].exists())
            self.assertFalse(paths["chrome"].exists())
            ff_restored = json.loads(paths["firefox"].read_text(encoding="utf-8"))
            self.assertTrue(ff_restored["policies"]["DisableTelemetry"])
            self.assertNotIn("BlockAboutAddons", ff_restored["policies"])
            self.assertNotIn("miqat-guard@033a.github.io", ff_restored["policies"]["ExtensionSettings"])
            self.assertIn("other@ext", ff_restored["policies"]["ExtensionSettings"])

    def test_watchdog_service_unit_install_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc_path = cb.get_watchdog_service_path(home=Path(tmp))
            unit = cb.build_watchdog_service_unit(python_exe="/usr/bin/python3", script_path="/home/u/.local/bin/miqat.py")
            self.assertIn("Restart=always", unit)
            self.assertIn("RestartSec=2", unit)
            self.assertIn("/home/u/.local/bin/miqat.py", unit)

            ok, _msg = cb.install_watchdog_service(service_path=svc_path, run_systemctl=False)
            self.assertTrue(ok)
            self.assertTrue(svc_path.is_file())
            self.assertTrue(cb.get_watchdog_status(service_path=svc_path)["installed"])

            ok_rm, _msg_rm = cb.remove_watchdog_service(service_path=svc_path, run_systemctl=False)
            self.assertTrue(ok_rm)
            self.assertFalse(svc_path.exists())
            self.assertFalse(cb.get_watchdog_status(service_path=svc_path)["installed"])

    def test_tamper_lock_blocks_close_and_gates_quit(self):
        from unittest import mock
        from PyQt6.QtGui import QCloseEvent

        orig_app_dir = MIQAT.APP_DIR
        orig_legacy = MIQAT.LEGACY_APP_DIR
        orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
        orig_data = MIQAT.DATA_FILE
        orig_cache = MIQAT.CACHE_FILE
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "no_ext"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({
                    "days": {},
                    "settings": {"bridge_port": 0, "notifications": False, "minimize_to_tray": False},
                    "content_guard": {"tamper_lock_enabled": True, "calm_gate_enabled": False},
                }),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                    self.assertTrue(win.is_tamper_lock_active())

                    # closeEvent must ignore close and minimize to tray even with minimize_to_tray=False
                    ev = QCloseEvent()
                    win.closeEvent(ev)
                    self.assertFalse(ev.isAccepted())

                    # _quit_app must ALWAYS invoke 5-level CalmGateDialog even when calm_gate_enabled=False
                    fake_keep = mock.MagicMock()
                    fake_keep.exec.return_value = cb.RESULT_KEPT_GUARD
                    with (
                        mock.patch.object(cb, "CalmGateDialog", return_value=fake_keep) as gate_cls,
                        mock.patch.object(MIQAT.QApplication, "quit") as mock_quit,
                    ):
                        win._quit_app()
                        gate_cls.assert_called_once()
                        self.assertGreaterEqual(gate_cls.call_args.kwargs.get("levels", 0), 5)
                        mock_quit.assert_not_called()

                    # _build_bridge_status exposes custom lists & tamper_lock_enabled
                    win.data["content_guard"]["custom_domains"] = ["custom.example"]
                    win.data["content_guard"]["custom_keywords"] = ["badterm"]
                    snap = win._build_bridge_status()
                    self.assertEqual(snap["guard"]["custom_domains"], ["custom.example"])
                    self.assertEqual(snap["guard"]["custom_keywords"], ["badterm"])
                    self.assertTrue(snap["guard"]["tamper_lock_enabled"])
            finally:
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache

    def test_extension_js_blocks_mylust_and_footjob_in_node(self):
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("node not installed")
        bg = cb.build_x_guard_background_js()
        cs = cb.build_x_guard_content_js()
        self.assertIn("mylust.com", bg)
        self.assertIn("footjob", bg)
        self.assertIn("footjob", cs)
        self.assertIn("evaluateTabForContentBlock", bg)
        self.assertIn("scanSearchQuery", cs)

        # Extract pure matching helpers from background.js and test directly in Node
        js_harness = bg.split("function enforceFocusLockOnActiveTab")[0]
        script = (
            "const chrome = { storage: { local: { get: () => {}, set: () => {} }, onChanged: { addListener: () => {} } }, "
            "runtime: { getURL: (p) => 'chrome-extension://id/' + p, onInstalled: { addListener: () => {} }, onStartup: { addListener: () => {} }, onMessage: { addListener: () => {} }, onUpdateAvailable: { addListener: () => {} } }, "
            "alarms: { create: () => {}, onAlarm: { addListener: () => {} } }, "
            "tabs: { update: () => {}, onUpdated: { addListener: () => {} }, onActivated: { addListener: () => {} }, onRemoved: { addListener: () => {} } } };\n"
            + js_harness
            + "\nconst r1 = matchBlockedUrlOrQuery('https://www.mylust.com/videos/1', [], []);\n"
            + "const r2 = matchBlockedUrlOrQuery('https://www.google.com/search?q=footjob', [], []);\n"
            + "const r3 = matchBlockedUrlOrQuery('https://duckduckgo.com/?q=foot+job', [], []);\n"
            + "const r4 = matchBlockedUrlOrQuery('https://example.com/search?q=python+docs', [], []);\n"
            + "const r5 = matchBlockedUrlOrQuery('https://custom-site.test/home', ['custom-site.test'], []);\n"
            + "console.log(JSON.stringify({ r1, r2, r3, r4, r5 }));\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out["r1"]["reason"], "domain")
        self.assertEqual(out["r1"]["value"], "mylust.com")
        self.assertEqual(out["r2"]["reason"], "search_query")
        self.assertEqual(out["r2"]["value"], "footjob")
        self.assertEqual(out["r3"]["reason"], "search_query")
        self.assertIsNone(out["r4"])
        self.assertEqual(out["r5"]["reason"], "domain")
        self.assertEqual(out["r5"]["value"], "custom-site.test")


class TestShortsDailyRollover(unittest.TestCase):
    """Verify midnight local-date rollover across bridge, desktop app, bento UI, and extension JS."""

    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_bridge_resets_stale_yesterday_shorts_payload(self):
        import http.client
        from datetime import timedelta

        today_iso = date.today().isoformat()
        yesterday_iso = (date.today() - timedelta(days=1)).isoformat()
        token = "c" * 32
        received: list[dict] = []

        srv = bs.LocalBridgeServer(
            token=token,
            status_provider=lambda: {"app_version": upd.APP_VERSION},
            port=0,
            on_shorts_usage=lambda p: (received.append(dict(p)) or dict(p)),
        )
        self.assertTrue(srv.start(), f"Bridge failed to start: {srv.last_error}")
        try:
            port = srv.bound_port
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request(
                "POST",
                "/api/v1/shorts-usage",
                body=json.dumps({
                    "date": yesterday_iso,
                    "youtube_shorts": 450,
                    "instagram_reels": 300,
                    "tiktok": 120,
                    "facebook_reels": 900,
                    "bonusMin": 10,
                    "blockedToday": 7,
                }),
                headers={"Host": f"127.0.0.1:{port}", "X-Bridge-Token": token},
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            conn.close()
            self.assertEqual(resp.status, 200)
            payload = json.loads(raw)
            self.assertEqual(
                payload["usage"],
                {
                    "date": today_iso,
                    "youtube_shorts": 0,
                    "instagram_reels": 0,
                    "tiktok": 0,
                    "facebook_reels": 0,
                    "bonusMin": 0,
                    "blockedToday": 0,
                },
            )
            self.assertEqual(received[0], payload["usage"])
        finally:
            srv.stop()

    def test_miqat_load_status_tick_and_bento_reset_stale_shorts_usage(self):
        from datetime import timedelta
        from unittest import mock

        today_iso = date.today().isoformat()
        yesterday_iso = (date.today() - timedelta(days=1)).isoformat()
        stale = {
            "date": yesterday_iso,
            "youtube_shorts": 500,
            "instagram_reels": 400,
            "tiktok": 300,
            "facebook_reels": 900,
            "bonusMin": 10,
            "blockedToday": 5,
        }
        expected_fresh = {
            "date": today_iso,
            "youtube_shorts": 0,
            "instagram_reels": 0,
            "tiktok": 0,
            "facebook_reels": 0,
            "bonusMin": 0,
            "blockedToday": 0,
        }

        orig_app_dir = MIQAT.APP_DIR
        orig_legacy = MIQAT.LEGACY_APP_DIR
        orig_ext_dir = MIQAT.X_GUARD_EXT_DIR
        orig_data = MIQAT.DATA_FILE
        orig_cache = MIQAT.CACHE_FILE
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            MIQAT.APP_DIR = tmp_dir
            MIQAT.LEGACY_APP_DIR = tmp_dir / "no_legacy"
            MIQAT.X_GUARD_EXT_DIR = tmp_dir / "no_ext"
            MIQAT.DATA_FILE = tmp_dir / "data.json"
            MIQAT.CACHE_FILE = tmp_dir / "prayer_cache.json"
            MIQAT.DATA_FILE.write_text(
                json.dumps({
                    "days": {},
                    "settings": {"bridge_port": 0, "notifications": False},
                    "content_guard": {"shorts_usage_today": dict(stale)},
                }),
                encoding="utf-8",
            )
            win = None
            try:
                with (
                    mock.patch.object(MIQAT.GlobalPrayerFetcher, "start", lambda self: None),
                    mock.patch.object(MIQAT.UpdateChecker, "start", lambda self: None),
                    mock.patch.object(MIQAT.LocationAutoDetector, "start", lambda self: None),
                    mock.patch.object(MIQAT.CitySearcher, "start", lambda self: None),
                ):
                    win = MIQAT.MiqatApp()
                    # _load_data reset yesterday's shorts_usage_today immediately
                    self.assertEqual(win.data["content_guard"]["shorts_usage_today"], expected_fresh)

                    # Re-inject stale usage and verify _build_bridge_status resets it
                    win.data["content_guard"]["shorts_usage_today"] = dict(stale)
                    win._build_bridge_status()
                    self.assertEqual(win.data["content_guard"]["shorts_usage_today"], expected_fresh)

                    # Re-inject stale usage and verify _on_tick resets and saves it
                    win.data["content_guard"]["shorts_usage_today"] = dict(stale)
                    win._on_tick()
                    self.assertEqual(win.data["content_guard"]["shorts_usage_today"], expected_fresh)
                    disk = json.loads(MIQAT.DATA_FILE.read_text(encoding="utf-8"))
                    self.assertEqual(disk["content_guard"]["shorts_usage_today"], expected_fresh)

                    # Stale bridge callback cannot overwrite today with yesterday's counts
                    stored = win._record_shorts_usage_from_bridge(dict(stale))
                    self.assertEqual(stored, expected_fresh)
                    self.assertEqual(win.data["content_guard"]["shorts_usage_today"], expected_fresh)

                    # Bento card defensively renders 00:00 if handed a stale dict
                    win.bento_shorts.update_state(dict(stale), bridge_running=True, bridge_port=48731)
                    for lbl in win.bento_shorts._plat_labels.values():
                        self.assertEqual(lbl.text(), "00:00")
            finally:
                if win is not None:
                    win.stop_background_threads()
                    win.game_guard.shutdown()
                    win.bridge_server.stop()
                    win.guard_tab.shutdown()
                    win.tray.hide()
                    win._force_quit = True
                    win.close()
                    win.deleteLater()
                self.app.processEvents()
                MIQAT.APP_DIR = orig_app_dir
                MIQAT.LEGACY_APP_DIR = orig_legacy
                MIQAT.X_GUARD_EXT_DIR = orig_ext_dir
                MIQAT.DATA_FILE = orig_data
                MIQAT.CACHE_FILE = orig_cache

    def test_extension_js_rollover_helpers_in_node(self):
        import re
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("node not installed")

        bg = cb.build_x_guard_background_js()
        sr = cb.build_x_guard_shorts_regulator_js()
        pop = cb.build_x_guard_popup_js()

        def _extract_js_fn(src: str, name: str) -> str:
            idx = src.find(f"function {name}(")
            self.assertGreaterEqual(idx, 0, f"Missing function {name}")
            brace_start = src.find("{", idx)
            depth = 0
            for pos in range(brace_start, len(src)):
                if src[pos] == "{":
                    depth += 1
                elif src[pos] == "}":
                    depth -= 1
                    if depth == 0:
                        return src[idx : pos + 1]
            self.fail(f"Unclosed braces for function {name}")

        self.assertIn("shorts_daily_rollover", bg)
        for name, src in (("background.js", bg), ("shorts_regulator.js", sr), ("popup.js", pop)):
            self.assertNotIn("toISOString", src, f"{name} must not use toISOString for daily keys")
            self.assertIn("function getLocalDateKey()", src, f"{name} missing getLocalDateKey")
            self.assertIn("function normalizeUsageForToday(", src, f"{name} missing normalizeUsageForToday")

            fn_key = _extract_js_fn(src, "getLocalDateKey")
            fn_norm = _extract_js_fn(src, "normalizeUsageForToday")

            probe = (
                fn_key
                + "\n"
                + fn_norm
                + "\nconst today = getLocalDateKey();\n"
                + 'const stale = normalizeUsageForToday({ date: "2020-01-01", youtube_shorts: 100, instagram_reels: 200, tiktok: 300, facebook_reels: 900, bonusMin: 10, blockedToday: 5 });\n'
                + "const fresh = normalizeUsageForToday({ date: today, facebook_reels: 42, bonusMin: 5, blockedToday: 3 });\n"
                + "console.log(JSON.stringify({ today, stale, fresh }));\n"
            )
            proc = subprocess.run(["node", "-e", probe], capture_output=True, text=True, check=True)
            out = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(
                out["stale"],
                {
                    "date": out["today"],
                    "youtube_shorts": 0,
                    "instagram_reels": 0,
                    "tiktok": 0,
                    "facebook_reels": 0,
                    "bonusMin": 0,
                    "blockedToday": 0,
                },
                f"Stale rollover failed in {name}",
            )
            self.assertEqual(out["fresh"]["date"], out["today"])
            self.assertEqual(out["fresh"]["facebook_reels"], 42)
            self.assertEqual(out["fresh"]["bonusMin"], 5)
            self.assertEqual(out["fresh"]["blockedToday"], 3)


class TestTabOnlyBlocking(unittest.TestCase):
    """Verify offending tab closes safely without ever killing browser windows/processes."""

    def test_close_blocked_tab_safely_in_node(self):
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("node not installed")

        bg = cb.build_x_guard_background_js()
        self.assertIn("CLOSE_THIS_TAB", bg)
        self.assertIn("SHORTS_REDIRECT", bg)
        self.assertIn('"close_tab"', bg)
        self.assertIn("recordContentBlockStats", bg)

        pop_html = cb.build_x_guard_popup_html()
        pop_js = cb.build_x_guard_popup_js()
        self.assertIn('id="blockActionSelect"', pop_html)
        self.assertIn('value="close_tab"', pop_html)
        self.assertIn('value="calm_gate"', pop_html)
        self.assertIn("blockActionSelect", pop_js)

        def _extract_js_fn(src: str, name: str) -> str:
            idx = src.find(f"function {name}(")
            self.assertGreaterEqual(idx, 0, f"Missing function {name}")
            brace_start = src.find("{", idx)
            depth = 0
            for pos in range(brace_start, len(src)):
                if src[pos] == "{":
                    depth += 1
                elif src[pos] == "}":
                    depth -= 1
                    if depth == 0:
                        return src[idx : pos + 1]
            self.fail(f"Unclosed braces for function {name}")

        fn_close = _extract_js_fn(bg, "closeBlockedTabSafely")
        probe = (
            "function runScenario(tabsList) {\n"
            "  const removed = [];\n"
            "  const updated = [];\n"
            "  const chrome = {\n"
            "    runtime: { lastError: null, getURL: (p) => 'chrome-extension://id/' + p },\n"
            "    tabs: {\n"
            "      query: (_q, cb) => cb(tabsList),\n"
            "      remove: (id) => { removed.push(id); return Promise.resolve(); },\n"
            "      update: (id, props) => { updated.push({ id, props }); },\n"
            "    },\n"
            "  };\n"
            + fn_close
            + "\n  closeBlockedTabSafely(42, 10, 'chrome-extension://id/calm_gate.html');\n"
            "  return { removed, updated };\n"
            "}\n"
            "console.log(JSON.stringify({\n"
            "  multi: runScenario([{ id: 1 }, { id: 42 }, { id: 99 }]),\n"
            "  single: runScenario([{ id: 42 }]),\n"
            "}));\n"
        )
        proc = subprocess.run(["node", "-e", probe], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out["multi"]["removed"], [42])
        self.assertEqual(out["multi"]["updated"], [])
        self.assertEqual(out["single"]["removed"], [])
        self.assertEqual(out["single"]["updated"][0]["id"], 42)
        self.assertIn("calm_gate.html", out["single"]["updated"][0]["props"]["url"])

    def test_desktop_guards_never_kill_or_close_browser_windows(self):
        guard = cb.KWinContentGuard()
        for act in ("close", "minimize"):
            js = guard._build_js(["pornhub", "footjob"], action=act)
            self.assertNotIn("closeWindow", js, f"KWinContentGuard({act}) must never call closeWindow")
            self.assertNotIn("pkill", js)
            self.assertNotIn("SIGKILL", js)

        for proc in ("msedge", "microsoft-edge", "chrome", "google-chrome", "chromium", "firefox", "brave"):
            self.assertTrue(cb.is_browser_process(proc), f"Expected browser detected: {proc}")
            self.assertTrue(fl.is_browser_window_class(proc), f"Expected focus_lock browser detected: {proc}")

        fl_src = (BIN_DIR / "focus_lock.py").read_text(encoding="utf-8")
        self.assertNotIn("closeWindow", fl_src)
        self.assertNotIn("pkill", fl_src)


class TestWindowsCrossPlatformSupport(unittest.TestCase):
    """Windows-mocked unit tests runnable on both Linux and windows-latest CI."""

    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_platform_paths_and_subprocess_kwargs(self):
        win_data = pu.get_data_dir(
            platform_override="win32",
            env={"APPDATA": r"C:\Users\Ali\AppData\Roaming"},
        )
        self.assertEqual(str(win_data).replace("\\", "/"), "C:/Users/Ali/AppData/Roaming/Miqat")

        linux_data = pu.get_data_dir(platform_override="linux", home=Path("/home/ali"))
        self.assertEqual(linux_data, Path("/home/ali/.local/share/miqat"))

        win_hosts = pu.get_hosts_path(platform_override="win32", env={"SystemRoot": r"C:\Windows"})
        self.assertEqual(
            str(win_hosts).replace("\\", "/"),
            "C:/Windows/System32/drivers/etc/hosts",
        )
        self.assertEqual(pu.get_hosts_path(platform_override="linux"), Path("/etc/hosts"))

        win_kw = pu.get_subprocess_kwargs(platform_override="win32")
        self.assertIn("creationflags", win_kw)
        self.assertEqual(pu.get_subprocess_kwargs(platform_override="linux"), {})

        auto_cmd = pu.get_autostart_command(
            frozen=True,
            executable=r"C:\Apps\Miqat.exe",
            platform_override="win32",
        )
        self.assertIn("Miqat.exe", auto_cmd)
        self.assertIn("--minimized", auto_cmd)

    def test_windows_game_guard_tasklist_csv_and_taskkill(self):
        cfg = {}
        gg.ensure_game_guard_config(cfg)
        cfg["game_guard"]["custom_keywords"] = ["rocketleague"]

        sample_csv = (
            '"steam.exe","4120","Console","1","45,120 K"\n'
            '"EpicGamesLauncher.exe","5100","Console","1","82,000 K"\n'
            '"RocketLeague.exe","6200","Console","1","900,000 K"\n'
            '"msedge.exe","1234","Console","1","120,000 K"\n'
            '"chrome.exe","2345","Console","1","110,000 K"\n'
            '"firefox.exe","3456","Console","1","90,000 K"\n'
            '"code.exe","4567","Console","1","200,000 K"\n'
            '"Miqat.exe","5678","Console","1","55,000 K"\n'
        )
        matches = gg.parse_tasklist_csv(sample_csv, cfg["game_guard"], self_pid=9999)
        found_names = {m["comm"].lower() for m in matches}
        self.assertEqual(found_names, {"steam.exe", "epicgameslauncher.exe", "rocketleague.exe"})

        cmds: list[list[str]] = []
        actions = gg.terminate_game_processes(
            matches,
            is_windows=True,
            run_cmd=lambda c, **_kw: cmds.append(list(c)),
        )
        self.assertIn(["taskkill", "/F", "/IM", "steam.exe"], cmds)
        self.assertIn(["taskkill", "/F", "/IM", "EpicGamesLauncher.exe"], cmds)
        self.assertIn(["taskkill", "/F", "/IM", "RocketLeague.exe"], cmds)
        self.assertEqual(len(actions), 3)

    def test_windows_hosts_registry_policies_and_watchdog_builders(self):
        hosts_ps1 = cb.build_windows_hosts_script(
            "apply",
            domains_file=Path(r"C:\Temp\domains.txt"),
            hosts_path=Path(r"C:\Windows\System32\drivers\etc\hosts"),
        )
        self.assertIn(cb.HOSTS_START_MARKER, hosts_ps1)
        self.assertIn("ipconfig /flushdns", hosts_ps1)

        bundle = {
            "edge": cb.build_edge_policy(extension_id="a" * 32),
            "chrome": cb.build_chrome_policy(extension_id="b" * 32),
            "firefox": cb.build_firefox_policy(),
        }
        reg_cmds = cb.build_windows_registry_policy_commands(bundle, remove=False)
        self.assertTrue(any(cb.WIN_EDGE_POLICY_KEY in c and "ExtensionSettings" in c for c in reg_cmds))
        self.assertTrue(any(cb.WIN_CHROME_POLICY_KEY in c and "ExtensionSettings" in c for c in reg_cmds))
        self.assertTrue(any(c[2].endswith(r"\URLBlocklist") and "edge://extensions" in c for c in reg_cmds))
        for c in reg_cmds:
            if "ExtensionSettings" in c:
                val = c[c.index("/d") + 1]
                self.assertNotIn("\n", val)
                self.assertIsInstance(json.loads(val), dict)

        rm_cmds = cb.build_windows_registry_policy_commands(None, remove=True)
        self.assertTrue(any(c[:3] == ["reg", "delete", cb.WIN_EDGE_POLICY_KEY] for c in rm_cmds))

        pol_ps1 = cb.build_windows_policy_ps1(bundle, remove=False)
        self.assertIn("policies.json", pol_ps1)

        wd_add = pu.build_windows_watchdog_commands(True, command=r'"C:\Apps\Miqat.exe" --minimized')
        wd_del = pu.build_windows_watchdog_commands(False)
        self.assertEqual(wd_add[0][0], "schtasks")
        self.assertIn("/Create", wd_add[0])
        self.assertIn("/Delete", wd_del[0])

    def test_updater_windows_exe_asset_and_frozen_mode(self):
        import io

        rel = upd.parse_release_payload({
            "tag_name": "v2.4.0",
            "body": "Windows exe release",
            "html_url": "https://github.com/033A/miqat/releases/tag/v2.4.0",
            "tarball_url": "https://api.github.com/repos/033A/miqat/tarball/v2.4.0",
            "assets": [
                {
                    "name": "Miqat.exe",
                    "browser_download_url": "https://github.com/033A/miqat/releases/download/v2.4.0/Miqat.exe",
                }
            ],
        })
        self.assertTrue(rel.windows_exe_url.endswith("/Miqat.exe"))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            data_file = tmp_dir / "data.json"
            data_file.write_text('{"keep": true}', encoding="utf-8")

            class _FakeResp(io.BytesIO):
                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            exe_path = upd.download_windows_exe(
                rel,
                dest_dir=tmp_dir / "updates",
                urlopen_fn=lambda _req, timeout=60: _FakeResp(b"MZfake-exe-bytes"),
            )
            self.assertTrue(exe_path.is_file())
            self.assertEqual(exe_path.read_bytes(), b"MZfake-exe-bytes")
            self.assertEqual(json.loads(data_file.read_text(encoding="utf-8")), {"keep": True})

    def test_export_app_icon_ico_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = ut.export_app_icon_ico(Path(tmp) / "miqat.ico")
            self.assertTrue(out.is_file())
            raw = out.read_bytes()
            self.assertGreater(len(raw), 100)
            self.assertEqual(raw[:4], b"\x00\x00\x01\x00")


if __name__ == "__main__":
    unittest.main()
