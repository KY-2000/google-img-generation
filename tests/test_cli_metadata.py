from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image

from stock_pipeline import cli_metadata as cm
from stock_pipeline.batch_manager import new_run_dir, run_manager
from stock_pipeline.metadata_generator import (
    AUTO_METADATA_CHAIN_PRESET,
    MISTRAL_LARGE_4_MODEL,
    NEMOTRON_VL_MODEL,
    STEP_5_PREVIEW_MODEL,
)
from stock_pipeline.orchestrator import StockPipeline
from stock_pipeline.registry import Registry
from tests.test_stock_pipeline import sample_asset, sample_model_metadata, sample_queue
import tools.generate_stock_videos as video_cli


SOURCE_ROOT = Path(__file__).resolve().parents[1]
COMMIT = "b" * 40
TIME = "2026-12-02T22:45:00+08:00"


class CliMetadataConfigAndRunnerTests(unittest.TestCase):
    def test_default_chain_persistence_reordering_and_route_expansion(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            default_cfg = cm.load_metadata_chain_config(root)
            self.assertEqual(cm.active_metadata_chain_ids(default_cfg), ["codex_cli", "agy_cli", "nim"])
            self.assertEqual(default_cfg["codex_effort"], "low")
            self.assertEqual(default_cfg["agy_model"], "gemini-4-neon")
            self.assertEqual(default_cfg["agy_effort"], "high")
            self.assertEqual(
                cm.format_metadata_chain_short(cm.active_metadata_chain_ids(default_cfg)),
                "Codex CLI → AGY CLI → NIM",
            )

            # Save reordered config with AGY first + Vertex Flash enabled
            saved = cm.save_metadata_chain_config(
                root,
                {
                    "order": ["agy_cli", "codex_cli", "nim", "vertex_flash", "vertex_hydrogen"],
                    "enabled": ["agy_cli", "codex_cli", "nim", "vertex_flash"],
                    "codex_model": "gpt-6.2-sol",
                    "codex_effort": "medium",
                    "agy_model": "gemini-3.8-flash",
                    "agy_effort": "low",
                },
            )
            reloaded = cm.load_metadata_chain_config(root)
            self.assertEqual(reloaded, saved)
            self.assertEqual(
                cm.active_metadata_chain_ids(reloaded),
                ["agy_cli", "codex_cli", "nim", "vertex_flash"],
            )

            adobe_routes = cm.expand_metadata_chain_routes(
                cm.active_metadata_chain_ids(reloaded),
                platform="adobe",
                codex_model=reloaded["codex_model"],
                agy_model=reloaded["agy_model"],
            )
            self.assertEqual(
                adobe_routes,
                [
                    ("agy_cli", "gemini-3.8-flash"),
                    ("codex_cli", "gpt-6.2-sol"),
                    ("nim", STEP_5_PREVIEW_MODEL),
                    ("nim", NEMOTRON_VL_MODEL),
                    ("vertex", "gemini-3.8-flash"),
                ],
            )

            dt_routes = cm.expand_metadata_chain_routes(["codex_cli", "nim"], platform="dreamstime")
            self.assertEqual(
                dt_routes,
                [
                    ("codex_cli", "codex-cli"),
                    ("nim", MISTRAL_LARGE_4_MODEL),
                    ("nim", STEP_5_PREVIEW_MODEL),
                    ("nim", NEMOTRON_VL_MODEL),
                ],
            )

            self.assertEqual(
                cm.parse_metadata_chain_spec("codex, agy -> nim, flash"),
                ["codex_cli", "agy_cli", "nim", "vertex_flash"],
            )
            with self.assertRaises(ValueError):
                cm.parse_metadata_chain_spec("codex_cli,unknown_engine")

    def test_codex_cli_metadata_downscales_image_passes_flags_records_usage_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            img_path = root / "output" / "assets" / "AST000001" / "original.png"
            img_path.parent.mkdir(parents=True)
            Image.new("RGB", (2048, 1152), "ivory").save(img_path, format="PNG")

            seen_cmds: list[list[str]] = []
            seen_preview_sizes: list[tuple[int, int]] = []
            sample_json = json.dumps(sample_model_metadata())

            def fake_codex_run(cmd, **kwargs):
                seen_cmds.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="--ephemeral --json --output-schema --output-last-message -i, --image",
                        stderr="",
                    )
                img_arg = Path(cmd[cmd.index("--image") + 1])
                self.assertTrue(img_arg.is_file())
                with Image.open(img_arg) as preview:
                    seen_preview_sizes.append(preview.size)
                out_msg = Path(cmd[cmd.index("--output-last-message") + 1])
                out_msg.write_text(sample_json, encoding="utf-8")
                stdout_jsonl = json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {"input_tokens": 1200, "cached_input_tokens": 300, "output_tokens": 220},
                    }
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=stdout_jsonl + "\n", stderr="")

            usage_events: list[dict] = []
            raw = cm.generate_codex_cli_metadata_text(
                image_path=img_path,
                user_prompt="Analyze this image",
                system_prompt="Return JSON only.",
                model="codex-cli",
                effort="low",
                platform="Adobe Stock",
                asset_id="AST000001",
                project_root=root,
                usage_callback=usage_events.append,
                executable="C:/Tools/codex.exe",
                run_fn=fake_codex_run,
            )
            self.assertEqual(json.loads(raw)["title"], sample_model_metadata()["title"])
            self.assertEqual(seen_preview_sizes, [(1024, 576)])
            exec_cmd = [c for c in seen_cmds if "--help" not in c][0]
            self.assertIn("--image", exec_cmd)
            self.assertIn("--output-schema", exec_cmd)
            self.assertIn('model_reasoning_effort="low"', exec_cmd)
            # Temp JPEG cleaned up after call
            tmp_dir = root / "output" / "tmp_metadata"
            self.assertEqual(list(tmp_dir.glob("*")) if tmp_dir.is_dir() else [], [])
            # Usage recorded both to callback and project ledger
            self.assertEqual(len(usage_events), 1)
            self.assertEqual(usage_events[0]["prompt_tokens"], 1200)
            ledger = root / "output" / "usage" / "cli_usage.jsonl"
            self.assertTrue(ledger.is_file())
            self.assertIn('"tool": "codex"', ledger.read_text(encoding="utf-8"))

            # Rate-limit error marks cli_unavailable=True
            def fake_codex_429(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--image --json", stderr="")
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Error 429: usage limit reached")

            with self.assertRaises(cm.CliMetadataError) as ctx:
                cm.generate_codex_cli_metadata_text(
                    image_path=img_path,
                    user_prompt="Analyze",
                    system_prompt="JSON only",
                    executable="C:/Tools/codex.exe",
                    project_root=root,
                    run_fn=fake_codex_429,
                )
            self.assertTrue(ctx.exception.cli_unavailable)

    def test_agy_cli_metadata_inspects_workspace_preview_unwraps_envelope_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            img_path = root / "output" / "assets" / "AST000002" / "original.png"
            img_path.parent.mkdir(parents=True)
            Image.new("RGB", (1600, 1600), "linen").save(img_path, format="PNG")

            seen_cmds: list[list[str]] = []
            sample_json = json.dumps(sample_model_metadata())

            def fake_agy_run(cmd, **kwargs):
                seen_cmds.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="--output-format --disable-slash-commands --model --effort --json-schema -p",
                        stderr="",
                    )
                prompt_text = cmd[cmd.index("-p") + 1]
                self.assertIn("output/tmp_metadata/", prompt_text)
                envelope = {
                    "response": f"```json\n{sample_json}\n```",
                    "usage": {"input_tokens": 900, "output_tokens": 180, "total_tokens": 1080},
                    "model": "gemini-3.8-flash",
                }
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(envelope), stderr="")

            raw = cm.generate_agy_cli_metadata_text(
                image_path=img_path,
                user_prompt="Analyze this image",
                system_prompt="Return JSON only.",
                model="gemini-4-neon",
                effort="high",
                platform="Adobe Stock",
                asset_id="AST000002",
                project_root=root,
                executable="C:/Tools/agy.exe",
                run_fn=fake_agy_run,
            )
            self.assertEqual(json.loads(raw)["title"], sample_model_metadata()["title"])
            exec_cmd = [c for c in seen_cmds if "--help" not in c][0]
            self.assertIn("--model", exec_cmd)
            self.assertEqual(exec_cmd[exec_cmd.index("--model") + 1], "gemini-4-neon")
            self.assertIn("--effort", exec_cmd)
            self.assertEqual(exec_cmd[exec_cmd.index("--effort") + 1], "high")
            tmp_dir = root / "output" / "tmp_metadata"
            self.assertEqual(list(tmp_dir.glob("*")) if tmp_dir.is_dir() else [], [])


class MetadataChainFallbackPipelineTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.enterContext(patch("stock_pipeline.queue_claims.QueueClaims.acquire", return_value=True))
        self.enterContext(patch("stock_pipeline.asset_ranges.bounds", return_value=(1, 999999)))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.incoming = self.root / "queues/incoming"
        self.incoming.mkdir(parents=True)
        shutil.copytree(SOURCE_ROOT / "schemas", self.root / "schemas")
        shutil.copy2(SOURCE_ROOT / "category-code.txt", self.root)
        (self.root / "config").mkdir()
        (self.root / "config/stock_icon_pipeline.json").write_text('{"image":{"minimum_resolution":32}}')

    def _write_two_asset_queue(self, name: str = "ChainTest") -> Path:
        a1, a2 = sample_asset("AST000001"), sample_asset("AST000002")
        for a in (a1, a2):
            a["theme"] = f"{name} {a['asset_id']}"
            a.pop("asset_id")
        q = sample_queue(a1, a2)
        q.update(run_id=f"TF_{name}", generated_at=TIME)
        path = self.incoming / f"{name}.json"
        path.write_text(json.dumps(q), encoding="utf-8")
        return path

    @staticmethod
    def _fake_image_bytes(**_kwargs) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), "white").save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def _fake_uploader(root, batch, receipts, *, log, **_kwargs):
        manifest = json.loads((batch / "batch_manifest.json").read_text(encoding="utf-8"))
        for item in manifest["items"]:
            (receipts / (item["filename"] + ".saved.json")).write_text(
                json.dumps({**item, "status": "saved_draft"}), encoding="utf-8"
            )
            log("", upload_progress={"stage": "draft_saved", "filename": item["filename"]})

    def test_default_chain_codex_then_agy_then_nim_with_sticky_skip_and_reordering(self):
        self._write_two_asset_queue("ChainFallback")
        calls: list[tuple[str, str, str]] = []

        def fake_meta(**kwargs):
            provider, model, aid = kwargs["provider"], kwargs["model"], kwargs["asset_id"]
            calls.append((aid, provider, model))
            if provider == "codex_cli":
                raise cm.CliMetadataError("codex usage limit reached", unavailable=True)
            if provider == "agy_cli" and aid == "AST000001":
                return "not valid json"
            return json.dumps(sample_model_metadata())

        run_dir = new_run_dir(self.root)
        report = run_manager(
            self.root,
            COMMIT,
            TIME,
            run_dir,
            metadata_model=AUTO_METADATA_CHAIN_PRESET,
            pipeline_factory=lambda **kw: StockPipeline(
                **kw,
                image_generate_bytes=self._fake_image_bytes,
                metadata_generate_text=fake_meta,
                max_attempts=1,
            ),
            uploader=self._fake_uploader,
            emit=lambda _e: None,
        )
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["metadata_provider"], AUTO_METADATA_CHAIN_PRESET)
        self.assertEqual(report["metadata_chain"], ["codex_cli", "agy_cli", "nim"])
        # AST000001: codex_cli (unavailable -> marked) -> agy_cli (bad JSON) -> nim step-5 (ok)
        # AST000002: codex_cli SKIPPED immediately! -> agy_cli (ok) -> nim never called!
        self.assertEqual(
            calls,
            [
                ("AST000001", "codex_cli", "codex-cli"),
                ("AST000001", "agy_cli", "gemini-4-neon"),
                ("AST000001", "nim", STEP_5_PREVIEW_MODEL),
                ("AST000002", "agy_cli", "gemini-4-neon"),
            ],
        )

    def test_video_metadata_auto_chain_follows_saved_user_order(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sheet = root / "sheet.jpg"
            Image.new("RGB", (320, 180), "linen").save(sheet, format="JPEG")
            # User customized order: AGY -> Codex -> NIM
            cm.save_metadata_chain_config(
                root,
                {
                    "order": ["agy_cli", "codex_cli", "nim", "vertex_flash", "vertex_hydrogen"],
                    "enabled": ["agy_cli", "codex_cli", "nim"],
                },
            )
            attempted: list[tuple[str, str]] = []

            def fake_video_meta(**kwargs):
                attempted.append((kwargs["provider"], kwargs["model"]))
                if kwargs["provider"] == "agy_cli":
                    raise cm.CliMetadataError("agy rate limit", unavailable=True)
                return json.dumps(sample_model_metadata())

            unavailable: set[str] = set()
            validated, _raw = video_cli.generate_validated_video_metadata(
                item={
                    "asset_id": "VID000001",
                    "theme": "Clay Fox 360 Orbit",
                    "aspect_ratio": "16:9",
                    "loop": False,
                    "prompt": "Smooth 360 orbit around clay fox",
                },
                qc_report={"width": 1920, "height": 1080, "duration_seconds": 8.0, "fps": 24.0, "audio_stripped": True},
                contact_sheet_path=sheet,
                metadata_provider=AUTO_METADATA_CHAIN_PRESET,
                metadata_model=None,
                project_root=root,
                unavailable_providers=unavailable,
                categories={8: "Graphic Resources"},
                category_text="8. Graphic Resources",
                system_prompt="Return JSON only.",
                metadata_fn=fake_video_meta,
                progress=lambda _m: None,
            )
            self.assertEqual(validated["asset_id"], "VID000001")
            self.assertEqual(attempted, [("agy_cli", "gemini-4-neon"), ("codex_cli", "codex-cli")])
            self.assertIn("agy_cli", unavailable)


if __name__ == "__main__":
    unittest.main()
