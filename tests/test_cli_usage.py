from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

import stock_pipeline.cli_usage as cu
import stock_pipeline.manager_planner as mp
import stock_pipeline.queue_planner as qp
import tools.cli_usage_report as report_cli
import tools.plan_stock_queue as planner_cli
import tools.run_monitored_cli as wrapper_cli
from tests.test_queue_planner import _copy_repo_contracts, _sample_bg_items, _sample_video_items


class CliUsageParsingTests(unittest.TestCase):
    def test_parse_agy_output_json_stream_and_stats_shapes(self):
        standard = json.dumps(
            {
                "conversation_id": "conv-agy-001",
                "status": "SUCCESS",
                "model": "gemini-3.1-pro",
                "duration_seconds": 4.25,
                "num_turns": 2,
                "response": '{"batch_notes":"ok","items":[]}',
                "usage": {
                    "input_tokens": 17505,
                    "output_tokens": 320,
                    "thinking_tokens": 140,
                    "cache_read_tokens": 8000,
                    "total_tokens": 17965,
                },
            }
        )
        parsed = cu.parse_agy_output_usage(standard, wall_seconds=4.5, prompt_chars=5000)
        self.assertEqual(parsed["usage_source"], "reported")
        self.assertEqual(parsed["session_id"], "conv-agy-001")
        self.assertEqual(parsed["model"], "gemini-3.1-pro")
        self.assertEqual(parsed["num_turns"], 2)
        self.assertAlmostEqual(parsed["duration_seconds"], 4.25)
        self.assertEqual(parsed["input_tokens"], 17505)
        self.assertEqual(parsed["cached_tokens"], 8000)
        self.assertEqual(parsed["output_tokens"], 320)
        self.assertEqual(parsed["thinking_tokens"], 140)
        self.assertEqual(parsed["total_tokens"], 17965)

        stream_json = "\n".join(
            [
                json.dumps({"event": "init", "session_id": "conv-stream-02"}),
                json.dumps({"event": "step_update", "step_update": {"text_delta": "hello"}}),
                json.dumps(
                    {
                        "event": "result",
                        "result": {
                            "status": "SUCCESS",
                            "duration_seconds": 2.1,
                            "num_turns": 1,
                            "usage": {
                                "input_tokens": 1200,
                                "output_tokens": 80,
                                "thinking_tokens": 20,
                                "cache_read_tokens": 0,
                                "total_tokens": 1300,
                            },
                        },
                    }
                ),
            ]
        )
        parsed_stream = cu.parse_agy_output_usage(stream_json, wall_seconds=2.5)
        self.assertEqual(parsed_stream["session_id"], "conv-stream-02")
        self.assertEqual(parsed_stream["total_tokens"], 1300)
        self.assertEqual(parsed_stream["usage_source"], "reported")

        stats_shape = json.dumps(
            {
                "response": "ok",
                "stats": {
                    "models": {
                        "gemini-2.5-pro": {
                            "tokens": {"prompt": 3000, "cached": 500, "candidates": 400, "thoughts": 100, "total": 3500}
                        }
                    }
                },
            }
        )
        parsed_stats = cu.parse_agy_output_usage(stats_shape)
        self.assertEqual(parsed_stats["model"], "gemini-2.5-pro")
        self.assertEqual(parsed_stats["total_tokens"], 3500)
        self.assertEqual(parsed_stats["thinking_tokens"], 100)

        plain = cu.parse_agy_output_usage("plain response without json", wall_seconds=1.8, prompt_chars=900)
        self.assertEqual(plain["usage_source"], "unavailable")
        self.assertEqual(plain["total_tokens"], 0)
        self.assertAlmostEqual(plain["duration_seconds"], 1.8)
        self.assertEqual(plain["prompt_chars"], 900)

    def test_parse_codex_output_jsonl_multi_turn_and_plain_fallback(self):
        jsonl = "\n".join(
            [
                json.dumps({"type": "thread.started", "thread_id": "019a-codex-thread"}),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {
                            "input_tokens": 12000,
                            "cached_input_tokens": 9000,
                            "output_tokens": 350,
                            "reasoning_output_tokens": 120,
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {"id": "msg_1", "type": "agent_message", "text": '{"batch_notes":"ok","items":[]}'},
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {
                            "input_tokens": 14000,
                            "cached_input_tokens": 11000,
                            "output_tokens": 250,
                            "reasoning_output_tokens": 80,
                        },
                        "rate_limits": {
                            "plan_type": "plus",
                            "primary": {"used_percent": 42.5, "window_minutes": 300},
                            "secondary": {"used_percent": 18.0, "window_minutes": 10080},
                        },
                    }
                ),
            ]
        )
        parsed, text = cu.parse_codex_output_usage(jsonl, requested_model="gpt-5-codex", wall_seconds=9.4)
        self.assertEqual(text, '{"batch_notes":"ok","items":[]}')
        self.assertEqual(parsed["usage_source"], "reported")
        self.assertEqual(parsed["session_id"], "019a-codex-thread")
        self.assertEqual(parsed["num_turns"], 2)
        self.assertEqual(parsed["input_tokens"], 26000)
        self.assertEqual(parsed["cached_tokens"], 20000)
        self.assertEqual(parsed["output_tokens"], 600)
        self.assertEqual(parsed["thinking_tokens"], 200)
        # Cached and reasoning are subsets in OpenAI/Codex usage; total = input + output
        self.assertEqual(parsed["total_tokens"], 26600)
        self.assertEqual(parsed["rate_limits"]["plan_type"], "plus")
        self.assertAlmostEqual(parsed["rate_limits"]["primary_used_percent"], 42.5)
        self.assertAlmostEqual(parsed["rate_limits"]["secondary_used_percent"], 18.0)

        fallback, fb_text = cu.parse_codex_output_usage(
            "Done.\ntokens used\n12,345\n", final_text="Done.", wall_seconds=3.0
        )
        self.assertEqual(fb_text, "Done.")
        self.assertEqual(fallback["usage_source"], "reported_summary")
        self.assertEqual(fallback["total_tokens"], 12345)


class MachineSessionScannerAndLimitsTests(unittest.TestCase):
    def test_scan_machine_sessions_avoids_cumulative_and_project_double_counting(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            codex_home = Path(tmpdir) / ".codex"
            sessions_dir = codex_home / "sessions" / "2026" / "12" / "02"
            sessions_dir.mkdir(parents=True)
            now_iso = datetime.now().astimezone().isoformat(timespec="seconds")

            # Session 1: cumulative snapshots (5000 -> 12000 -> 18000) + rate limits
            (sessions_dir / "rollout-2026-12-02-aaaa1111.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"timestamp": now_iso, "type": "session_meta", "payload": {"id": "sess-codex-dup", "model": "gpt-5-codex"}}),
                        json.dumps({"timestamp": now_iso, "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 4500, "cached_input_tokens": 1000, "output_tokens": 500, "total_tokens": 5000}}, "rate_limits": None}}),
                        json.dumps({"timestamp": now_iso, "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 11000, "cached_input_tokens": 6000, "output_tokens": 1000, "total_tokens": 12000}}, "rate_limits": {"plan_type": "pro", "primary_used_percent": 84.0, "secondary_used_percent": 31.5}}}),
                        json.dumps({"timestamp": now_iso, "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 16500, "cached_input_tokens": 10000, "output_tokens": 1500, "total_tokens": 18000}}, "rate_limits": None}}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            # Session 2: standalone interactive Codex session NOT in project ledger
            (sessions_dir / "rollout-2026-12-02-bbbb2222.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"timestamp": now_iso, "type": "session_meta", "payload": {"id": "sess-codex-ext"}}),
                        json.dumps({"timestamp": now_iso, "type": "turn_context", "payload": {"model": "gpt-5.1-codex"}}),
                        json.dumps({"timestamp": now_iso, "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 9000, "cached_input_tokens": 4000, "output_tokens": 1000, "total_tokens": 10000}}}}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            # Local agy-cli transcript (one already in project ledger, one external)
            agy_brain = Path(tmpdir) / "agy_brain"
            for cid, steps in (
                (
                    "conv-agy-dup",
                    [{"source": "MODEL", "created_at": now_iso, "model": "gemini-3-pro", "input_tokens": 4000, "cache_read_tokens": 2000, "output_tokens": 300}],
                ),
                (
                    "conv-agy-ext",
                    [
                        {"source": "MODEL", "created_at": now_iso, "model": "gemini-3-pro", "input_tokens": 3000, "cache_read_tokens": 0, "output_tokens": 200},
                        {"source": "MODEL", "created_at": now_iso, "model": "gemini-3-pro", "input_tokens": 500, "cache_read_tokens": 3200, "output_tokens": 300},
                    ],
                ),
            ):
                tr = agy_brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
                tr.parent.mkdir(parents=True)
                tr.write_text("\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8")

            # Seed project ledger with matching session_ids
            cu.append_project_ledger(
                root,
                {
                    "timestamp": now_iso,
                    "source": "project_ledger",
                    "task_id": "T_CODEX_1",
                    "tool": "codex",
                    "model": "gpt-5-codex",
                    "status": "succeeded",
                    "session_id": "sess-codex-dup",
                    "num_turns": 3,
                    "input_tokens": 16500,
                    "cached_tokens": 10000,
                    "output_tokens": 1500,
                    "thinking_tokens": 0,
                    "total_tokens": 18000,
                    "duration_seconds": 12.0,
                },
            )
            cu.append_project_ledger(
                root,
                {
                    "timestamp": now_iso,
                    "source": "project_ledger",
                    "task_id": "T_AGY_1",
                    "tool": "agy",
                    "model": "gemini-3-pro",
                    "status": "succeeded",
                    "session_id": "conv-agy-dup",
                    "num_turns": 1,
                    "input_tokens": 6000,
                    "cached_tokens": 2000,
                    "output_tokens": 300,
                    "thinking_tokens": 0,
                    "total_tokens": 6300,
                    "duration_seconds": 5.0,
                },
            )

            # Configure limits to verify threshold warning firing
            limits_file = root / cu.DEFAULT_LIMITS_FILE_REL
            limits_file.parent.mkdir(parents=True)
            limits_file.write_text(
                json.dumps(
                    {
                        "warn_ratio": 0.8,
                        "agy": {"daily_tokens": 15000, "weekly_tokens": 50000},
                        "codex": {"daily_tokens": 25000, "weekly_tokens": 100000},
                    }
                ),
                encoding="utf-8",
            )

            summary = cu.build_usage_summary(
                root,
                scope="all",
                codex_home=codex_home,
                agy_cli_brain=agy_brain,
            )
            self.assertEqual(summary["machine_scan"]["deduped_sessions"], 2)
            # Codex: 18000 (project) + 10000 (ext) = 28000 (not 18000+18000+10000 and not 5000+12000+18000!)
            self.assertEqual(summary["today"]["codex"]["total_tokens"], 28000)
            # Agy: 6300 (project) + (3000+200 + 500+3200+300 = 7200) = 13500
            self.assertEqual(summary["today"]["agy"]["total_tokens"], 13500)
            self.assertEqual(summary["codex_rate_limits"]["plan_type"], "pro")
            self.assertAlmostEqual(summary["codex_rate_limits"]["primary_used_percent"], 84.0)

            warns = "\n".join(summary["warnings"])
            self.assertIn("[ALERT] codex 今日累计用量已超阈值", warns)
            self.assertIn("[WARN] agy 今日累计用量接近阈值", warns)
            self.assertIn("codex 本地限额主窗口已使用 84.0%", warns)

            md = cu.format_usage_dashboard_text(summary, markdown=True)
            self.assertIn("# CLI Usage Report (`agy` & `codex`)", md)
            self.assertIn("28,000", md)


class PlannerAndCliUsageIntegrationTests(unittest.TestCase):
    def setUp(self):
        qp._CLI_HELP_CACHE.clear()

    def test_plan_stock_queue_records_agy_usage_in_ledger_queue_and_gui_summary(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            summary_out = root / "custom_usage_out.json"

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                envelope = {
                    "conversation_id": "conv-plan-001",
                    "status": "SUCCESS",
                    "model": "gemini-3.1-pro",
                    "duration_seconds": 6.4,
                    "num_turns": 1,
                    "usage": {
                        "input_tokens": 11200,
                        "cache_read_tokens": 3000,
                        "output_tokens": 950,
                        "thinking_tokens": 210,
                        "total_tokens": 12360,
                    },
                    "structured_output": {"batch_notes": "Monitored batch", "items": _sample_bg_items()},
                }
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(envelope), stderr="")

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="commercial_background",
                count=2,
                allow_no_trends=True,
                planner="agy",
                executable="C:/Tools/agy.exe",
                usage_summary_out=summary_out,
                run_fn=fake_run,
                progress=lambda _: None,
            )
            self.assertIsNotNone(result.usage_report)
            assert result.usage_report is not None
            self.assertEqual(result.usage_report["task_usage"]["total_tokens"], 12360)
            self.assertEqual(result.usage_report["task_usage"]["thinking_tokens"], 210)
            self.assertEqual(result.usage_report["today_totals"]["agy"]["total_tokens"], 12360)

            # Persisted in JSONL ledger, per-task file, custom summary_out, and queue JSON
            self.assertTrue((root / cu.DEFAULT_LEDGER_REL).is_file())
            self.assertTrue(summary_out.is_file())
            self.assertEqual(len(cu.read_project_ledger(root)), 1)
            assert result.output_path is not None
            saved_queue = json.loads(result.output_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_queue["research"]["cli_usage"]["total_tokens"], 12360)

            # GUI research summary & CLI report both include token metrics
            gui_summary = mp.format_research_summary(result)
            self.assertIn("本次用量 (agy)", gui_summary)
            self.assertIn("12,360 tok", gui_summary)
            self.assertIn("今日累计", gui_summary)
            cli_block = cu.format_task_usage_report(result.usage_report)
            self.assertIn("CLI USAGE REPORT (agy)", cli_block)
            self.assertIn("total=12,360", cli_block)

    def test_plan_stock_queue_codex_passes_json_and_tracks_validation_retry_burn(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            seen_cmds: list[list[str]] = []
            call_num = {"n": 0}

            def fake_run(cmd, **kwargs):
                seen_cmds.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="--ephemeral --json --output-schema --output-last-message", stderr=""
                    )
                call_num["n"] += 1
                out_path = Path(cmd[cmd.index("--output-last-message") + 1])
                if call_num["n"] == 1:
                    # Attempt 1 fails validation (wrong item count)
                    out_path.write_text(json.dumps({"batch_notes": "bad", "items": [_sample_video_items()[0]]}), encoding="utf-8")
                    ev_stream = "\n".join(
                        [
                            json.dumps({"type": "thread.started", "thread_id": "th-attempt-1"}),
                            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 4000, "cached_input_tokens": 0, "output_tokens": 200}}),
                        ]
                    )
                else:
                    out_path.write_text(json.dumps({"batch_notes": "ok", "items": _sample_video_items()}), encoding="utf-8")
                    ev_stream = "\n".join(
                        [
                            json.dumps({"type": "thread.started", "thread_id": "th-attempt-2"}),
                            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5000, "cached_input_tokens": 3000, "output_tokens": 400}}),
                        ]
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout=ev_stream, stderr="")

            result = qp.plan_stock_queue(
                project_root=root,
                kind="video",
                count=2,
                allow_no_trends=True,
                planner="codex",
                executable="C:/Tools/codex.exe",
                run_fn=fake_run,
                progress=lambda _: None,
            )
            exec_cmds = [c for c in seen_cmds if "--help" not in c]
            self.assertEqual(len(exec_cmds), 2)
            self.assertIn("--json", exec_cmds[0])
            assert result.usage_report is not None
            self.assertEqual(result.usage_report["task_usage"]["calls"], 2)
            self.assertEqual(result.usage_report["task_usage"]["succeeded_calls"], 1)
            self.assertEqual(result.usage_report["task_usage"]["failed_calls"], 1)
            # Total tokens across BOTH attempts = (4000+200) + (5000+400) = 9600
            self.assertEqual(result.usage_report["task_usage"]["total_tokens"], 9600)
            self.assertEqual(result.usage_report["task_usage"]["cached_tokens"], 3000)

    def test_failed_plan_still_records_and_attaches_partial_usage_report(self):
        self.enterContext(mock.patch.object(qp, "discover_cli_executable", return_value="codex-test"))
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                return subprocess.CompletedProcess(
                    cmd,
                    1,
                    stdout=json.dumps(
                        {"status": "ERROR", "error": "quota reached", "usage": {"input_tokens": 1500, "output_tokens": 0, "total_tokens": 1500}}
                    ),
                    stderr="quota reached",
                )

            with self.assertRaises(qp.PlannerError) as ctx:
                qp.plan_stock_queue(
                    project_root=root,
                    kind="image",
                    count=1,
                    max_attempts=1,
                    allow_no_trends=True,
                    planner="agy",
                    executable="C:/Tools/agy.exe",
                    run_fn=fake_run,
                    progress=lambda _: None,
                )
            partial = getattr(ctx.exception, "usage_report", None)
            self.assertIsNotNone(partial)
            self.assertEqual(partial["status"], "failed")
            self.assertEqual(partial["task_usage"]["total_tokens"], 1500)
            self.assertEqual([row["tool"] for row in cu.read_project_ledger(root)], ["agy", "codex"])

    def test_cli_usage_report_tool_and_monitored_wrapper(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)

            def fake_agy(cmd, **kwargs):
                self.assertIn("--output-format", cmd)
                self.assertIn("json", cmd)
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps(
                        {
                            "conversation_id": "conv-wrap-1",
                            "status": "SUCCESS",
                            "response": "Wrapped AGY Answer",
                            "duration_seconds": 1.2,
                            "num_turns": 1,
                            "usage": {"input_tokens": 800, "output_tokens": 120, "thinking_tokens": 30, "cache_read_tokens": 0, "total_tokens": 950},
                        }
                    ),
                    stderr="",
                )

            out_agy = wrapper_cli.run_monitored_command(
                project_root=root,
                tool="agy",
                cli_args=["-p", "Hello world"],
                label="test agy wrap",
                executable="C:/Tools/agy.exe",
                run_fn=fake_agy,
            )
            self.assertEqual(out_agy["returncode"], 0)
            self.assertEqual(out_agy["display_stdout"], "Wrapped AGY Answer")
            self.assertEqual(out_agy["usage_report"]["task_usage"]["total_tokens"], 950)

            def fake_codex(cmd, **kwargs):
                self.assertIn("--json", cmd)
                out_msg = Path(cmd[cmd.index("--output-last-message") + 1])
                out_msg.write_text("Wrapped Codex Answer", encoding="utf-8")
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="\n".join(
                        [
                            json.dumps({"type": "thread.started", "thread_id": "th-wrap-1"}),
                            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 2000, "cached_input_tokens": 1500, "output_tokens": 100}}),
                        ]
                    ),
                    stderr="",
                )

            out_codex = wrapper_cli.run_monitored_command(
                project_root=root,
                tool="codex",
                cli_args=["exec", "--sandbox", "read-only", "Check repo"],
                label="test codex wrap",
                executable="C:/Tools/codex.exe",
                run_fn=fake_codex,
            )
            self.assertEqual(out_codex["returncode"], 0)
            self.assertEqual(out_codex["display_stdout"], "Wrapped Codex Answer")
            self.assertEqual(out_codex["usage_report"]["task_usage"]["total_tokens"], 2100)

            # Verify cli_usage_report.py sets limits and renders Markdown/JSON cleanly
            md_out = root / "report.md"
            buf = io.StringIO()
            with mock.patch.object(report_cli, "PROJECT_ROOT", root), redirect_stdout(buf):
                rc = report_cli.main(
                    [
                        "--scope",
                        "project",
                        "--set-limits",
                        "--agy-daily",
                        "1000",
                        "--codex-daily",
                        "5000",
                        "--markdown",
                        "--out",
                        str(md_out),
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertTrue(md_out.is_file())
            md_text = md_out.read_text(encoding="utf-8")
            self.assertIn("950", md_text)
            self.assertIn("2,100", md_text)
            self.assertIn("[WARN] agy 今日累计用量接近阈值", md_text)


if __name__ == "__main__":
    unittest.main()
