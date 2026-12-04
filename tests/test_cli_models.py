from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from stock_pipeline import cli_models as cmod
from stock_pipeline import queue_planner as qp
import tools.plan_stock_queue as plan_cli


class CliModelsScannerAndDefaultsTests(unittest.TestCase):
    def test_scan_codex_models_cache_and_config_toml(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            codex_home = Path(tmpdir)
            (codex_home / "config.toml").write_text(
                'model = "gpt-6.2-sol"\nmodel_reasoning_effort = "high"\n[windows]\nsandbox = "elevated"\n',
                encoding="utf-8",
            )
            (codex_home / "models_cache.json").write_text(
                json.dumps(
                    {
                        "fetched_at": "2026-12-03T08:38:27Z",
                        "models": [
                            {
                                "slug": "gpt-6.1-terra",
                                "display_name": "GPT-6.1-Terra",
                                "priority": 2,
                                "visibility": "list",
                                "default_reasoning_level": "medium",
                                "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}],
                            },
                            {
                                "slug": "gpt-6.2-sol",
                                "display_name": "GPT-6.2-Sol",
                                "priority": 1,
                                "visibility": "list",
                                "default_reasoning_level": "medium",
                                "supported_reasoning_levels": [
                                    {"effort": "low"},
                                    {"effort": "medium"},
                                    {"effort": "high"},
                                    {"effort": "xhigh"},
                                    {"effort": "max"},
                                    {"effort": "ultra"},
                                ],
                            },
                            {
                                "slug": "internal-hidden-test",
                                "display_name": "Hidden",
                                "priority": 0,
                                "visibility": "hide",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            scan = cmod.scan_codex_cli_models(codex_home=codex_home, probe_cli=False)
            self.assertEqual(scan["source"], "codex_models_cache")
            self.assertEqual(scan["active_model"], "gpt-6.2-sol")
            self.assertEqual(scan["active_effort"], "high")
            ids = [m["id"] for m in scan["models"]]
            self.assertEqual(ids, ["gpt-6.2-sol", "gpt-6.1-terra"])
            self.assertTrue(scan["models"][0]["is_active"])
            self.assertIn("ultra", scan["models"][0]["efforts"])

    def test_parse_agy_models_output_json_and_ansi_table(self):
        json_out = json.dumps(
            {
                "models": [
                    {
                        "id": "gemini-4-neon",
                        "display_name": "Gemini 4 Neon",
                        "efforts": ["low", "medium", "high", "xhigh"],
                        "default": True,
                    },
                    {
                        "id": "gemini-4.5-pro",
                        "display_name": "Gemini 4.5 Pro",
                        "efforts": ["low", "medium", "high", "max"],
                    },
                ]
            }
        )
        parsed_json = cmod.parse_agy_models_output(json_out)
        self.assertEqual([m["id"] for m in parsed_json], ["gemini-4-neon", "gemini-4.5-pro"])
        self.assertTrue(parsed_json[0]["is_active"])

        ansi_table = (
            "Available models:\n"
            "MODEL                  DISPLAY NAME           EFFORTS\n"
            "-----------------------------------------------------------\n"
            "\x1b[32m* gemini-4-neon\x1b[0m        Gemini 4 Neon          low, medium, high, xhigh\n"
            "  gemini-4-carbon      Gemini 4 Carbon        low, medium, high\n"
            "  claude-opus-6        Claude Opus 6          low, medium, high, max\n"
            "  Orchestrator (Neon)\n"
        )
        parsed_table = cmod.parse_agy_models_output(ansi_table)
        self.assertEqual(
            [m["id"] for m in parsed_table],
            ["gemini-4-neon", "gemini-4-carbon", "claude-opus-6", "orchestrator-neon"],
        )
        self.assertTrue(parsed_table[0]["is_active"])
        self.assertEqual(parsed_table[0]["efforts"], ["low", "medium", "high", "xhigh"])
        self.assertEqual(parsed_table[2]["efforts"], ["low", "medium", "high", "max"])

    def test_scan_all_cli_models_persists_detects_new_models_and_builds_ui_choices(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "repo"
            root.mkdir()
            codex_home = Path(tmpdir) / "codex_home"
            codex_home.mkdir()
            gemini_dir = Path(tmpdir) / "gemini_dir"
            (gemini_dir / "antigravity-cli").mkdir(parents=True)
            (gemini_dir / "antigravity-cli" / "settings.json").write_text("{}", encoding="utf-8")

            # Initial state defaults AGY to gemini-4-neon + high
            init_state = cmod.load_cli_models_state(root, passive_codex_cache=False, gemini_dir=gemini_dir)
            self.assertEqual(init_state["planner_prefs"]["agy_model"], "gemini-4-neon")
            self.assertEqual(init_state["planner_prefs"]["agy_effort"], "high")

            # Scan 1: baseline models
            (codex_home / "config.toml").write_text('model = "gpt-6.2-sol"\nmodel_reasoning_effort = "high"\n', encoding="utf-8")
            (codex_home / "models_cache.json").write_text(
                json.dumps({"models": [{"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "priority": 1, "visibility": "list"}]}),
                encoding="utf-8",
            )
            agy_stdout = {"text": "  gemini-4-neon   Gemini 4 Neon\n  gemini-4-carbon   Gemini 4 Carbon\n"}

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="Usage: agy models", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout=agy_stdout["text"], stderr="")

            scan1 = cmod.scan_all_cli_models(
                root,
                codex_home=codex_home,
                gemini_dir=gemini_dir,
                agy_executable="C:/Tools/agy.exe",
                codex_executable="C:/Tools/codex.exe",
                run_fn=fake_run,
            )
            self.assertTrue((root / cmod.CLI_MODELS_CATALOG_FILE).is_file())
            self.assertEqual(scan1["total_new"], 0)
            self.assertEqual(scan1["state"]["tools"]["agy"]["source"], "agy_cli")

            # Scan 2: both Codex and AGY release new models!
            (codex_home / "models_cache.json").write_text(
                json.dumps(
                    {
                        "models": [
                            {"slug": "gpt-6.3-nova", "display_name": "GPT-6.3-Nova", "priority": 0, "visibility": "list"},
                            {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "priority": 1, "visibility": "list"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            agy_stdout["text"] = (
                "  gemini-4-neon    Gemini 4 Neon\n"
                "  gemini-4-carbon  Gemini 4 Carbon\n"
                "  gemini-4.5-pro   Gemini 4.5 Pro\n"
            )

            scan2 = cmod.scan_all_cli_models(
                root,
                codex_home=codex_home,
                gemini_dir=gemini_dir,
                agy_executable="C:/Tools/agy.exe",
                codex_executable="C:/Tools/codex.exe",
                run_fn=fake_run,
            )
            self.assertEqual(scan2["total_new"], 2)
            self.assertEqual(scan2["state"]["tools"]["agy"]["new_ids"], ["gemini-4.5-pro"])
            self.assertEqual(scan2["state"]["tools"]["codex"]["new_ids"], ["gpt-6.3-nova"])
            self.assertIn("gemini-4.5-pro", scan2["summary_text"])
            self.assertIn("gpt-6.3-nova", scan2["summary_text"])

            agy_choices = cmod.get_cli_model_choices(scan2["state"], "agy")
            agy_map = dict(agy_choices)
            new_labels = [lbl for lbl, mid in agy_choices if mid == "gemini-4.5-pro"]
            self.assertEqual(len(new_labels), 1)
            self.assertTrue(new_labels[0].startswith("[NEW] "))
            self.assertEqual(cmod.resolve_cli_model_value(new_labels[0], agy_map), "gemini-4.5-pro")
            self.assertEqual(cmod.resolve_cli_model_value("CLI 默认", agy_map), "")
            self.assertEqual(cmod.resolve_cli_model_value("custom-model-slug", agy_map), "custom-model-slug")

    def test_planner_invokers_pass_model_and_effort_and_fallback_cleanly(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            brief = root / "brief.json"
            schema = root / "schema.json"
            brief.write_text("{}", encoding="utf-8")
            schema.write_text("{}", encoding="utf-8")

            seen_agy_cmds: list[list[str]] = []

            def fake_agy_ok(cmd, **kwargs):
                seen_agy_cmds.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="--output-format --disable-slash-commands --model --effort --json-schema -p", stderr=""
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout='{"response": "{\\"items\\": []}"}', stderr="")

            qp.invoke_agy_planner(
                project_root=root,
                inline_prompt="plan",
                brief_path=brief,
                schema_path=schema,
                model="gemini-4-neon",
                effort="high",
                brief_mode="inline",
                executable="C:/Tools/agy-effort-ok.exe",
                run_fn=fake_agy_ok,
                progress=lambda _: None,
            )
            exec_cmd = [c for c in seen_agy_cmds if "--help" not in c][0]
            self.assertEqual(exec_cmd[exec_cmd.index("--model") + 1], "gemini-4-neon")
            self.assertEqual(exec_cmd[exec_cmd.index("--effort") + 1], "high")

            # Codex planner effort flag
            seen_codex_cmds: list[list[str]] = []

            def fake_codex_ok(cmd, **kwargs):
                seen_codex_cmds.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--ephemeral --json --output-schema", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout='{"items": []}', stderr="")

            qp.invoke_codex_planner(
                project_root=root,
                inline_prompt="plan",
                schema_path=schema,
                model="gpt-6.2-sol",
                effort="xhigh",
                executable="C:/Tools/codex-effort-ok.exe",
                run_fn=fake_codex_ok,
                progress=lambda _: None,
            )
            codex_cmd = [c for c in seen_codex_cmds if "--help" not in c][0]
            self.assertEqual(codex_cmd[codex_cmd.index("--model") + 1], "gpt-6.2-sol")
            self.assertIn('model_reasoning_effort="xhigh"', codex_cmd)

            # CLI args support --scan-cli-models and --planner-effort
            parsed_scan = plan_cli.parse_args(["--scan-cli-models"])
            self.assertTrue(parsed_scan.scan_cli_models)
            parsed_eff = plan_cli.parse_args(["--kind", "image", "--planner", "agy", "--planner-model", "gemini-4-neon", "--planner-effort", "high"])
            self.assertEqual(parsed_eff.planner_model, "gemini-4-neon")
            self.assertEqual(parsed_eff.planner_effort, "high")


if __name__ == "__main__":
    unittest.main()
