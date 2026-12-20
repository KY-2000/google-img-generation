from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import stock_batch_manager
from stock_pipeline.cron_runner import (
    DEFAULT_CRON_REMIX_INSTRUCTION,
    resolve_generation_dispatch,
    resolve_target_platforms,
    run_cron_job,
)
from stock_pipeline.cron_scheduler import (
    GENERATION_METHODS,
    PLATFORM_TARGETS,
    REMIX_MODES,
    RESEARCH_MODES,
    TASK_TYPES,
    CronJob,
    LinuxCrontabBackend,
    MacOSLaunchdBackend,
    WindowsTaskSchedulerBackend,
    build_linux_cron_lines,
    build_macos_plist_dict,
    build_windows_register_script,
    compute_next_run,
    delete_cron_job,
    format_schedule_summary,
    format_task_type_short,
    get_os_scheduler_backend,
    load_cron_jobs,
    merge_linux_crontab,
    parse_times,
    upsert_cron_job,
    windows_task_name,
)
import tools.run_scheduled_job as run_job_cli


def _completed(rc: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr=stderr)


class FakeOSBackend(WindowsTaskSchedulerBackend):
    engine_name = "Fake OS Scheduler"

    def __init__(self):
        super().__init__(run_cmd=lambda *_a, **_kw: _completed())
        self.synced: dict[str, CronJob] = {}
        self.removed: list[str] = []

    def sync_job(self, root: Path, job: CronJob) -> tuple[bool, str]:
        if job.enabled:
            self.synced[job.id] = CronJob.from_dict(job.to_dict())
            return True, f"fake synced {job.id}"
        self.synced.pop(job.id, None)
        self.removed.append(job.id)
        return True, f"fake disabled {job.id}"

    def remove_job(self, root: Path, job_id: str) -> tuple[bool, str]:
        self.synced.pop(job_id, None)
        self.removed.append(job_id)
        return True, f"fake removed {job_id}"

    def list_installed_statuses(self, root: Path) -> dict[str, dict]:
        return {jid: {"installed": True, "state": "Ready"} for jid in self.synced}


class CronSchedulerUnitTests(unittest.TestCase):
    def test_parse_times_supports_multiple_daily_slots_and_chinese_delimiters(self):
        self.assertEqual(parse_times("21:30，8:05; 14:00 08:05"), ["08:05", "14:00", "21:30"])
        self.assertEqual(parse_times(["9:00", "18:30", "09:00"]), ["09:00", "18:30"])
        with self.assertRaises(ValueError):
            parse_times("")
        with self.assertRaises(ValueError):
            parse_times("25:00")
        with self.assertRaises(ValueError):
            parse_times("9am")

    def test_compute_next_run_multiple_times_and_weekdays(self):
        job = CronJob(
            id="job_multi",
            name="一日三次",
            enabled=True,
            times=["08:30", "14:00", "21:30"],
            weekdays=["mon", "wed", "fri"],
        ).validate()
        # Monday 2026-12-21 at 09:00 -> next is Monday 14:00
        mon_9am = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
        self.assertEqual(compute_next_run(job, now=mon_9am), datetime(2026, 12, 21, 14, 0, tzinfo=timezone.utc))
        # Monday 22:00 -> skips Tuesday, lands Wednesday 08:30
        mon_10pm = datetime(2026, 12, 21, 22, 0, tzinfo=timezone.utc)
        self.assertEqual(compute_next_run(job, now=mon_10pm), datetime(2026, 12, 23, 8, 30, tzinfo=timezone.utc))
        self.assertIn("3次/天", format_schedule_summary(job.times, job.weekdays))

        job.enabled = False
        self.assertIsNone(compute_next_run(job, now=mon_9am))

    def test_crud_json_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            j1 = CronJob(
                id="job_alpha",
                name="早晚 gflow 生图",
                task_type="generate",
                times=["09:00", "21:00"],
                generation_method="gflow_only",
                platform="both",
                max_images=6,
            )
            j2 = CronJob(
                id="job_beta",
                name="午间主题调研",
                task_type="research",
                times=["12:30"],
                planner="codex",
                research_image_type="icon_set",
                research_count=12,
            )
            upsert_cron_job(root, j1)
            upsert_cron_job(root, j2)
            loaded = load_cron_jobs(root)
            self.assertEqual([j.id for j in loaded], ["job_alpha", "job_beta"])
            self.assertEqual(loaded[0].times, ["09:00", "21:00"])
            self.assertEqual(loaded[0].platform, "both")
            self.assertEqual(loaded[1].planner, "codex")

            # Edit j1 in place preserving created_at
            j1.name = "早中晚三轮 Vertex 生图"
            j1.times = ["08:00", "14:00", "20:00"]
            j1.generation_method = "vertex"
            upsert_cron_job(root, j1)
            loaded2 = load_cron_jobs(root)
            self.assertEqual(len(loaded2), 2)
            self.assertEqual(loaded2[0].times, ["08:00", "14:00", "20:00"])
            self.assertEqual(loaded2[0].generation_method, "vertex")

            # Delete j2
            delete_cron_job(root, "job_beta")
            self.assertEqual([j.id for j in load_cron_jobs(root)], ["job_alpha"])

    def test_windows_backend_multi_trigger_daily_and_weekly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            daily_job = CronJob(
                id="job_win_daily",
                name="Win Daily 3x",
                times=["08:00", "14:30", "22:00"],
                weekdays=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                generation_method="local",
                platform="dreamstime",
            ).validate()
            ps_daily = build_windows_register_script(root, daily_job, r"C:\repo\.venv\Scripts\python.exe")
            self.assertEqual(ps_daily.count("New-ScheduledTaskTrigger -Daily -At"), 3)
            self.assertIn(windows_task_name("job_win_daily"), ps_daily)
            self.assertIn("--job-id job_win_daily", ps_daily)

            weekly_job = CronJob(
                id="job_win_wk",
                name="Win Weekdays 2x",
                times=["09:15", "18:45"],
                weekdays=["mon", "wed", "fri"],
            ).validate()
            ps_wk = build_windows_register_script(root, weekly_job, r"C:\repo\.venv\Scripts\python.exe")
            self.assertEqual(ps_wk.count("New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Wednesday,Friday"), 2)

            calls: list[list[str]] = []

            def fake_run(cmd, **_kw):
                calls.append(list(cmd))
                if len(calls) == 2:
                    payload = [
                        {
                            "TaskName": windows_task_name("job_win_daily"),
                            "State": "Ready",
                            "NextRunTime": "2026-12-20 08:00",
                            "LastTaskResult": 0,
                        },
                        {
                            "TaskName": windows_task_name("job_orphan"),
                            "State": "Ready",
                            "NextRunTime": "",
                            "LastTaskResult": 0,
                        },
                    ]
                    return _completed(0, stdout=json.dumps(payload))
                return _completed(0)

            backend = WindowsTaskSchedulerBackend(run_cmd=fake_run)
            ok, msg = backend.sync_all_jobs(root, [daily_job])
            self.assertTrue(ok, msg)
            # Call 1: register daily_job, Call 2: list installed, Call 3: remove job_orphan
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0][0], "powershell.exe")
            self.assertIn("-EncodedCommand", calls[0])

    def test_macos_launchd_backend_plist_and_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            agents_dir = Path(tmp) / "home" / "Library" / "LaunchAgents"
            calls: list[list[str]] = []

            def fake_run(cmd, **_kw):
                calls.append(list(cmd))
                if cmd[:2] == ["launchctl", "list"]:
                    return _completed(0, stdout="-\t0\tcom.ky2000.stockbatchmanager.job_mac1\n")
                return _completed(0)

            backend = MacOSLaunchdBackend(
                run_cmd=fake_run,
                launch_agents_dir=agents_dir,
                uid_provider=lambda: 501,
            )
            job = CronJob(
                id="job_mac1",
                name="Mac 3x",
                times=["08:00", "13:30", "21:00"],
                weekdays=["mon", "sun"],
                generation_method="gflow",
                platform="adobe",
            ).validate()
            ok, msg = backend.sync_job(root, job)
            self.assertTrue(ok, msg)

            plist_file = agents_dir / "com.ky2000.stockbatchmanager.job_mac1.plist"
            self.assertTrue(plist_file.is_file())
            parsed = plistlib.loads(plist_file.read_bytes())
            self.assertEqual(parsed["Label"], "com.ky2000.stockbatchmanager.job_mac1")
            self.assertEqual(parsed["ProcessType"], "Interactive")
            # 2 weekdays (mon=1, sun=0) x 3 times = 6 calendar intervals
            self.assertEqual(len(parsed["StartCalendarInterval"]), 6)
            self.assertIn({"Weekday": 1, "Hour": 8, "Minute": 0}, parsed["StartCalendarInterval"])
            self.assertIn({"Weekday": 0, "Hour": 21, "Minute": 0}, parsed["StartCalendarInterval"])
            self.assertTrue(any(c[:3] == ["launchctl", "bootstrap", "gui/501"] for c in calls))

            statuses = backend.list_installed_statuses(root)
            self.assertEqual(statuses["job_mac1"]["state"], "Loaded")

            ok_rm, _ = backend.remove_job(root, "job_mac1")
            self.assertTrue(ok_rm)
            self.assertFalse(plist_file.exists())

            # Daily macOS job emits Hour/Minute only without Weekday
            daily_plist = build_macos_plist_dict(
                root,
                CronJob(id="job_mac_daily", name="Mac Daily", times=["07:00", "19:00"]).validate(),
                "/usr/bin/python3",
            )
            self.assertEqual(daily_plist["StartCalendarInterval"], [{"Hour": 7, "Minute": 0}, {"Hour": 19, "Minute": 0}])

    def test_linux_crontab_backend_preserves_existing_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stored = ["0 3 * * * /usr/local/bin/my_backup.sh\n"]

            def fake_run(cmd, *, input_text=None):
                if cmd == ["crontab", "-l"]:
                    return _completed(0, stdout=stored[0])
                if cmd == ["crontab", "-"]:
                    stored[0] = input_text or ""
                    return _completed(0)
                return _completed(1)

            backend = LinuxCrontabBackend(run_cmd=fake_run)
            job = CronJob(id="job_lnx", name="Linux 2x", times=["09:00", "21:30"], weekdays=["mon", "fri"]).validate()
            ok, _ = backend.sync_all_jobs(root, [job])
            self.assertTrue(ok)
            self.assertIn("/usr/local/bin/my_backup.sh", stored[0])
            self.assertIn("0 9 * * 1,5", stored[0])
            self.assertIn("30 21 * * 1,5", stored[0])
            self.assertEqual(backend.list_installed_statuses(root)["job_lnx"]["state"], "Active")

            # Remove all managed jobs -> preserves unrelated line cleanly
            ok2, _ = backend.sync_all_jobs(root, [])
            self.assertTrue(ok2)
            self.assertEqual(stored[0].strip(), "0 3 * * * /usr/local/bin/my_backup.sh")
            self.assertEqual(merge_linux_crontab("0 1 * * * echo hi\n", []), "0 1 * * * echo hi\n")
            self.assertEqual(build_linux_cron_lines(root, CronJob(id="job_off", name="Off", enabled=False), "/bin/py"), [])

    def test_backend_factory_selects_correct_os_engine(self):
        self.assertIsInstance(get_os_scheduler_backend("win32"), WindowsTaskSchedulerBackend)
        self.assertIsInstance(get_os_scheduler_backend("darwin"), MacOSLaunchdBackend)
        self.assertIsInstance(get_os_scheduler_backend("linux"), LinuxCrontabBackend)

    def test_runner_dispatch_and_execution_for_all_methods_and_platforms(self):
        self.assertEqual(resolve_generation_dispatch(CronJob(generation_method="gflow"))["prefer_gflow"], True)
        self.assertEqual(resolve_generation_dispatch(CronJob(generation_method="gflow"))["gflow_only"], False)
        self.assertEqual(resolve_generation_dispatch(CronJob(generation_method="gflow_only"))["gflow_only"], True)
        self.assertEqual(resolve_generation_dispatch(CronJob(generation_method="vertex"))["prefer_gflow"], False)
        self.assertEqual(resolve_generation_dispatch(CronJob(generation_method="local"))["route"], "local")
        self.assertEqual(resolve_target_platforms("both"), ("adobe", "dreamstime"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = CronJob(
                id="job_combo",
                name="调研+生图双平台 Vertex",
                task_type="research_and_generate",
                times=["09:00", "21:00"],
                generation_method="vertex",
                platform="both",
                max_images=5,
                upload_draft=False,
                planner="agy",
                research_image_type="icon_set",
                research_count=4,
                trends_preset="stylized_discover_seeds",
                trends_geo="US",
            ).validate()
            upsert_cron_job(root, job)

            subproc_cmds: list[list[str]] = []

            def fake_subproc(cmd, *, cwd):
                subproc_cmds.append(list(cmd))
                if any("fetch_google_trends.py" in part for part in cmd):
                    return _completed(0, stdout="work_io/topic_finder/google_trends_fake.json\n")
                return _completed(0, stdout="queues/incoming/agy_fake_new_queue.json\n")

            lanes_calls: list[dict] = []

            def fake_preview(_root, _ct, _ch, route, *, upload_platform="adobe"):
                rows = [
                    {"source_file": "queues/incoming/agy_fake_new_queue.json", "selectable": True},
                    {"source_file": "queues/incoming/older_queue.json", "selectable": True},
                ]
                return rows, []

            def fake_lanes(_root, _sha, _ct, _run_dir, **kwargs):
                lanes_calls.append(kwargs)
                return {"status": "COMPLETE", "generated": 4, "uploaded": 0, "failed_assets": 0}

            report = run_cron_job(
                root,
                "job_combo",
                subprocess_runner=fake_subproc,
                preview_fn=fake_preview,
                lanes_runner=fake_lanes,
            )
            self.assertEqual(report["status"], "COMPLETE")
            self.assertEqual(len(subproc_cmds), 2)
            self.assertIn("--preset", subproc_cmds[0])
            self.assertIn("stylized_discover_seeds", subproc_cmds[0])
            self.assertIn("--trends", subproc_cmds[1])
            # Executed BOTH adobe and dreamstime targeting ONLY the newly researched queue, with prefer_gflow=False & skip_upload=True
            self.assertEqual([c["upload_platform"] for c in lanes_calls], ["adobe", "dreamstime"])
            for call in lanes_calls:
                self.assertEqual(call["route"], "cloud")
                self.assertFalse(call["prefer_gflow"])
                self.assertFalse(call["gflow_only"])
                self.assertTrue(call["skip_upload"])
                self.assertEqual(call["max_images"], 5)
                self.assertEqual(call["selected_by_lane"], {"cloud": {"queues/incoming/agy_fake_new_queue.json"}})

            # Verify last_status persisted back to cron_jobs.json
            saved = load_cron_jobs(root)[0]
            self.assertEqual(saved.last_status, "COMPLETE")
            self.assertTrue(Path(saved.last_log_path).is_file())

            # Test CLI --list and --dry-run
            with patch.object(run_job_cli, "PROJECT_ROOT", root):
                self.assertEqual(run_job_cli.main(["--list"]), 0)
                self.assertEqual(run_job_cli.main(["--job-id", "job_combo", "--dry-run"]), 0)

    def test_research_modes_fresh_vs_remix_validation_and_runner(self):
        # Legacy dict without research_mode defaults cleanly to fresh
        legacy = CronJob.from_dict({"id": "job_old", "name": "旧版调研", "task_type": "research", "times": ["09:00"]})
        self.assertEqual(legacy.research_mode, "fresh")
        self.assertFalse(legacy.is_remix_research())
        self.assertEqual(format_task_type_short(legacy), "新选题调研")

        # Remix requires remix_source_file
        with self.assertRaises(ValueError):
            CronJob(id="job_bad_remix", name="缺源", task_type="research", research_mode="remix").validate()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_queue = root / "queues" / "incoming" / "source_icons.json"
            src_queue.parent.mkdir(parents=True, exist_ok=True)
            src_queue.write_text(
                json.dumps(
                    {
                        "run_id": "TF_SOURCE_1",
                        "assets": [
                            {
                                "asset_type": "commercial_background",
                                "theme": "Coffee duotone 4-icon set",
                                "aspect_ratio": "1:1",
                                "prompt": "Flat 2D duotone vector icon set on pure solid white background.",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # 1) Remix style_expand + generate with explicit swap instruction & lock_palette
            remix_job = CronJob(
                id="job_remix_expand",
                name="每日风格裂变 Remix",
                task_type="research_and_generate",
                times=["10:00"],
                generation_method="gflow_only",
                platform="adobe",
                planner="agy",
                research_mode="remix",
                research_count=6,
                remix_source_file="queues/incoming/source_icons.json",
                remix_mode="style_expand",
                remix_items="1",
                remix_instruction="把咖啡换成春季园艺工具",
                remix_lock_palette=True,
                skip_trends=True,
            ).validate()
            self.assertTrue(remix_job.is_remix_research())
            self.assertEqual(format_task_type_short(remix_job), "Remix + 生图")
            upsert_cron_job(root, remix_job)
            reloaded = load_cron_jobs(root)[0]
            self.assertEqual(reloaded.research_mode, "remix")
            self.assertEqual(reloaded.remix_source_file, "queues/incoming/source_icons.json")
            self.assertEqual(reloaded.remix_mode, "style_expand")
            self.assertEqual(reloaded.remix_items, "1")
            self.assertEqual(reloaded.remix_instruction, "把咖啡换成春季园艺工具")
            self.assertTrue(reloaded.remix_lock_palette)

            cmds: list[list[str]] = []

            def fake_subproc(cmd, *, cwd):
                cmds.append(list(cmd))
                return _completed(0, stdout="queues/incoming/agy_remix_out.json\n")

            lanes_calls: list[dict] = []

            def fake_preview(_root, _ct, _ch, route, *, upload_platform="adobe"):
                return [{"source_file": "queues/incoming/agy_remix_out.json", "selectable": True}], []

            def fake_lanes(_root, _sha, _ct, _run_dir, **kwargs):
                lanes_calls.append(kwargs)
                return {"status": "COMPLETE", "generated": 6, "uploaded": 6, "failed_assets": 0}

            report = run_cron_job(
                root,
                "job_remix_expand",
                subprocess_runner=fake_subproc,
                preview_fn=fake_preview,
                lanes_runner=fake_lanes,
            )
            self.assertEqual(report["status"], "COMPLETE")
            self.assertEqual(report["research"]["research_mode"], "remix")
            self.assertIn("Remix 产出", report["summary"])
            self.assertEqual(len(cmds), 1)
            plan_cmd = cmds[0]
            self.assertIn("--remix-from", plan_cmd)
            self.assertIn("--remix-mode", plan_cmd)
            self.assertIn("style_expand", plan_cmd)
            self.assertIn("--count", plan_cmd)
            self.assertIn("6", plan_cmd)
            self.assertIn("--remix-items", plan_cmd)
            self.assertIn("1", plan_cmd)
            self.assertIn("--remix-instruction", plan_cmd)
            self.assertIn("把咖啡换成春季园艺工具", plan_cmd)
            self.assertIn("--lock-palette", plan_cmd)
            self.assertEqual(lanes_calls[0]["selected_by_lane"], {"cloud": {"queues/incoming/agy_remix_out.json"}})

            # 2) Remix batch_swap with blank instruction -> uses DEFAULT_CRON_REMIX_INSTRUCTION & omits --count
            batch_job = CronJob(
                id="job_remix_swap",
                name="每日 1:1 Remix",
                task_type="research",
                times=["15:00"],
                research_mode="remix",
                remix_source_file="queues/incoming/source_icons.json",
                remix_mode="batch_swap",
                remix_items="全部条目",
                remix_instruction="",
                skip_trends=True,
            ).validate()
            self.assertEqual(batch_job.remix_items, "all")
            self.assertEqual(format_task_type_short(batch_job), "Remix 调研")
            upsert_cron_job(root, batch_job)

            cmds.clear()
            report2 = run_cron_job(root, "job_remix_swap", subprocess_runner=fake_subproc)
            self.assertEqual(report2["status"], "COMPLETE")
            swap_cmd = cmds[0]
            self.assertIn("--remix-mode", swap_cmd)
            self.assertIn("batch_swap", swap_cmd)
            self.assertNotIn("--count", swap_cmd)
            self.assertNotIn("--remix-items", swap_cmd)
            self.assertIn(DEFAULT_CRON_REMIX_INSTRUCTION, swap_cmd)

            # 3) Fresh mode with explicit research_idea passes --idea
            fresh_job = CronJob(
                id="job_fresh_idea",
                name="每日新选题",
                task_type="research",
                times=["08:00"],
                research_mode="fresh",
                research_image_type="commercial_background",
                research_count=5,
                research_idea="极简奶油风植物留白背景",
                skip_trends=True,
            ).validate()
            upsert_cron_job(root, fresh_job)
            cmds.clear()
            report3 = run_cron_job(root, "job_fresh_idea", subprocess_runner=fake_subproc)
            self.assertEqual(report3["status"], "COMPLETE")
            self.assertIn("新选题产出", report3["summary"])
            fresh_cmd = cmds[0]
            self.assertIn("--image-type", fresh_cmd)
            self.assertIn("commercial_background", fresh_cmd)
            self.assertIn("--idea", fresh_cmd)
            self.assertIn("极简奶油风植物留白背景", fresh_cmd)
            self.assertNotIn("--remix-from", fresh_cmd)


class CronSchedulerTabGuiTests(unittest.TestCase):
    def test_cron_tab_full_crud_and_desktop_mount(self):
        import tkinter as tk

        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available: {exc}")
        window.withdraw()
        self.addCleanup(lambda: window.destroy() if window.winfo_exists() else None)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_backend = FakeOSBackend()
            ran_jobs: list[str] = []

            def fake_runner(_root, jid, **_kw):
                ran_jobs.append(jid)
                return {"status": "COMPLETE", "summary": "mock ok"}

            with patch.object(stock_batch_manager, "ROOT", root), patch(
                "stock_pipeline.manager_cron_tab.get_os_scheduler_backend", return_value=fake_backend
            ):
                app = stock_batch_manager.Desktop(window)
                window.update_idletasks()
                tab_titles = [app.main_tabs.tab(t, "text") for t in app.main_tabs.tabs()]
                self.assertIn("定时任务 (Cron)", tab_titles)

                tab = app.cron_tab
                tab.job_runner = fake_runner

                # 1) Add multi-time-per-day job via UI controls
                tab.name_var.set("每日三次 gflow 生图")
                tab.task_type_var.set(TASK_TYPES["generate"])
                tab.times_var.set("08:30, 21:00")
                tab.add_hour_var.set("14")
                tab.add_minute_var.set("15")
                tab.add_time_point()
                self.assertEqual(tab.times_var.get(), "08:30, 14:15, 21:00")
                tab.method_var.set(GENERATION_METHODS["gflow_only"])
                tab.platform_var.set(PLATFORM_TARGETS["both"])
                tab.max_images_var.set("6")

                saved = tab.save_form_job()
                self.assertIsNotNone(saved)
                self.assertIn(saved.id, fake_backend.synced)
                self.assertEqual(len(tab.tree.get_children()), 1)

                # 2) Edit existing job -> switch to local + Dreamstime
                tab.tree.selection_set(saved.id)
                tab._on_tree_select()
                tab.method_var.set(GENERATION_METHODS["local"])
                tab.platform_var.set(PLATFORM_TARGETS["dreamstime"])
                tab.local_quant_var.set("Q8")
                updated = tab.save_form_job()
                self.assertEqual(updated.id, saved.id)
                self.assertEqual(updated.generation_method, "local")
                self.assertEqual(updated.platform, "dreamstime")
                self.assertEqual(updated.local_image_quant, "Q8")

                # 3) Clone job -> save second job (fresh research only with Skill visual style & strict audit)
                tab.tree.selection_set(saved.id)
                tab.clone_selected_job()
                self.assertIsNone(tab.editing_job_id)
                tab.name_var.set("早晚新选题调研")
                tab.task_type_var.set(TASK_TYPES["research"])
                tab.research_mode_var.set("fresh")
                tab._on_research_mode_changed()
                tab.research_visual_style_var.set(tab._vstyle_key_to_label["skill_stylized_mix"])
                tab.strict_skill_audit_var.set(False)
                tab.research_idea_var.set("极简手绘植物插画")
                tab.times_var.set("07:00, 19:00")
                second = tab.save_form_job()
                self.assertIsNotNone(second)
                self.assertNotEqual(second.id, saved.id)
                self.assertEqual(second.research_mode, "fresh")
                self.assertEqual(second.research_visual_style, "skill_stylized_mix")
                self.assertFalse(second.strict_skill_audit)
                self.assertEqual(second.research_idea, "极简手绘植物插画")
                self.assertEqual(tab.tree.item(second.id, "values")[2], "新选题调研")
                self.assertEqual(len(tab.tree.get_children()), 2)
                # Verify reload restores Skill visual style & strict audit toggle
                tab.start_new_job()
                self.assertTrue(tab.strict_skill_audit_var.get())
                tab.tree.selection_set(second.id)
                tab._on_tree_select()
                self.assertEqual(tab._vstyle_label_to_key[tab.research_visual_style_var.get()], "skill_stylized_mix")
                self.assertFalse(tab.strict_skill_audit_var.get())

                # 3b) Create a Remix research + generate job via UI switcher
                sample_src = root / "queues" / "incoming" / "agy_sample_style.json"
                sample_src.parent.mkdir(parents=True, exist_ok=True)
                sample_src.write_text(
                    json.dumps(
                        {
                            "run_id": "TF_STYLE_SRC",
                            "assets": [
                                {
                                    "asset_type": "commercial_background",
                                    "theme": "Botanical gouache 4-icon set",
                                    "aspect_ratio": "1:1",
                                    "prompt": "Matte 2D editorial gouache 4-icon set on pure solid white background.",
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                tab.start_new_job()
                tab.name_var.set("每日午间 Remix 生图")
                tab.task_type_var.set(TASK_TYPES["research_and_generate"])
                tab.research_mode_var.set("remix")
                tab._on_research_mode_changed()
                self.assertEqual(tab.remix_research_frame.winfo_manager(), "pack")
                self.assertEqual(tab.fresh_research_frame.winfo_manager(), "")
                self.assertIn("incoming/agy_sample_style.json", tab.remix_file_choices)
                tab.remix_mode_var.set(REMIX_MODES["style_expand"])
                tab.research_count_var.set("6")
                tab.remix_instruction_var.set("替换为夏季水果与冷饮")
                tab.remix_lock_palette_var.set(True)
                tab.times_var.set("13:00")
                third = tab.save_form_job()
                self.assertIsNotNone(third)
                self.assertEqual(third.research_mode, "remix")
                self.assertEqual(third.remix_source_file, "queues/incoming/agy_sample_style.json")
                self.assertEqual(third.remix_instruction, "替换为夏季水果与冷饮")
                self.assertTrue(third.remix_lock_palette)
                self.assertEqual(tab.tree.item(third.id, "values")[2], "Remix + 生图")
                # Reloading back into form restores Remix sub-panel & fields
                tab.start_new_job()
                self.assertEqual(tab.fresh_research_frame.winfo_manager(), "pack")
                tab.tree.selection_set(third.id)
                tab._on_tree_select()
                self.assertEqual(tab.research_mode_var.get(), "remix")
                self.assertEqual(tab.remix_research_frame.winfo_manager(), "pack")
                self.assertEqual(tab.remix_instruction_var.get(), "替换为夏季水果与冷饮")
                self.assertTrue(tab.remix_lock_palette_var.get())
                # Delete third job before remaining checks
                self.assertTrue(tab.delete_selected_job(confirm=False))
                self.assertEqual(len(tab.tree.get_children()), 2)

                # 4) Toggle disable -> unregisters from OS backend
                tab.tree.selection_set(second.id)
                tab.toggle_selected_job()
                self.assertNotIn(second.id, fake_backend.synced)

                # 5) Trigger immediate run
                tab.tree.selection_set(saved.id)
                tab.run_selected_now()
                deadline = time.monotonic() + 5.0
                while tab.running_job_id is not None and time.monotonic() < deadline:
                    window.update()
                    time.sleep(0.02)
                self.assertEqual(ran_jobs, [saved.id])

                # 6) Delete both jobs cleanly
                tab.tree.selection_set(second.id)
                self.assertTrue(tab.delete_selected_job(confirm=False))
                self.assertEqual(len(tab.tree.get_children()), 1)
                tab.tree.selection_set(saved.id)
                self.assertTrue(tab.delete_selected_job(confirm=False))
                self.assertEqual(len(tab.tree.get_children()), 0)
                self.assertEqual(fake_backend.synced, {})


if __name__ == "__main__":
    unittest.main()
