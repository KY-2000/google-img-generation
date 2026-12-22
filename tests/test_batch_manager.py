from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from PIL import Image

import stock_batch_manager
from stock_pipeline.adobe_csv import read_adobe_csv
from stock_pipeline.batch_manager import new_run_dir, preview_queues, run_manager, upload_process, validate_test_queue
from stock_pipeline.manager_baseline import TEST_QUEUE, snapshot_baseline
from stock_pipeline.manager_runtime import git_sync, push_to_main, redactor
from stock_pipeline.orchestrator import StockPipeline
from stock_pipeline.registry import Registry
from tests.test_candidate_import import candidate
from tests.test_stock_pipeline import sample_asset, sample_model_metadata, sample_queue


SOURCE_ROOT = Path(__file__).resolve().parents[1]
COMMIT = "a" * 40
TIME = "2026-11-12T08:00:00+08:00"


class ManagerTests(unittest.TestCase):
    def setUp(self):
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
        self.calls, self.uploads, self.events = [], [], []
        self.stop_requested = False
        self.failure = None
        self.metadata_error = False
        self.stop_on_generate = False
        self.partial_upload = False
        self.incomplete_without_error = False

    def write(self, filename, value):
        path = self.incoming / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def production(self, name, timestamp=TIME, *, unnumbered=True, asset_id="AST000001", two=False):
        assets = [sample_asset(asset_id)]
        if two:
            assets.append(sample_asset("AST000002"))
        for asset in assets:
            asset["theme"] = name
            if unnumbered:
                asset.pop("asset_id")
        queue = sample_queue(*assets)
        queue.update(run_id=f"TF_{name}", generated_at=timestamp)
        return queue

    def generate(self, **kwargs):
        self.calls.append(kwargs["prompt"])
        if self.stop_on_generate:
            self.stop_requested = True
        if self.failure and self.failure in kwargs["prompt"]:
            if self.failure == "BadQC":
                size = (16, 32)
            else:
                raise TimeoutError("mock provider timeout")
        else:
            size = (32, 32)
        data = io.BytesIO()
        Image.new("RGB", size).save(data, format="PNG")
        return data.getvalue()

    def metadata(self, **kwargs):
        if self.metadata_error:
            raise RuntimeError("metadata failed")
        if kwargs.get("platform") == "Dreamstime":
            return json.dumps({
                "title": "Stock illustration", "description": "A simple background.",
                "keywords": ["background", "illustration"], "subject_category_codes": [112],
            })
        return json.dumps(sample_model_metadata())

    def pipeline(self, **kwargs):
        return StockPipeline(**kwargs, image_generate_bytes=self.generate, metadata_generate_text=self.metadata,
                             max_attempts=1)

    def uploader(self, root, batch, receipts, *, log, **_kwargs):
        manifest = json.loads((batch / "batch_manifest.json").read_text())
        self.uploads.append(manifest)
        self.assertEqual([row["Filename"] for row in read_adobe_csv(batch / "adobe_stock_metadata.csv")],
                         [a["filename"] for a in manifest["items"]])
        if self.incomplete_without_error:
            return
        for index, item in enumerate(manifest["items"]):
            receipt = receipts / (item["filename"] + ".saved.json")
            if not receipt.exists():
                receipt.write_text(json.dumps({**item, "status": "saved_draft"}), encoding="utf-8")
            log("", upload_progress={"stage": "draft_saved", "filename": item["filename"]})
            if self.partial_upload and index == 0:
                raise RuntimeError("mock Adobe interrupted")

    def run_batch(self, **kwargs):
        self.report_dir = new_run_dir(self.root)
        return run_manager(self.root, COMMIT, TIME, self.report_dir, pipeline_factory=self.pipeline,
                           uploader=self.uploader, should_stop=lambda: self.stop_requested,
                           emit=self.events.append, **kwargs)

    def test_error_log_button_copies_redacted_failure_and_opens_exact_chat(self):
        run_dir = new_run_dir(self.root)
        (run_dir / "report.json").write_text(json.dumps({
            "status": "FAILED", "last_error": "API request failed: Bearer private-token",
        }), encoding="utf-8")
        (run_dir / "activity.log").write_text("Provider rejected request\n", encoding="utf-8")
        later_run = new_run_dir(self.root)
        (later_run / "report.json").write_text('{"status":"STOPPED","last_error":"Stopped by user"}', encoding="utf-8")
        chat = "codex://threads/01a00000-0000-0000-0000-000000000001"
        (run_dir.parent.parent / "support_chat.txt").write_text(chat, encoding="utf-8")
        desktop = SimpleNamespace(run_dir=None, window=Mock(), append=Mock())
        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "open_desktop_target") as open_chat):
            stock_batch_manager.Desktop.open_error_in_chatgpt(desktop)
        open_chat.assert_called_once_with(chat)
        copied = desktop.window.clipboard_append.call_args.args[0]
        self.assertIn("Provider rejected request", copied)
        self.assertIn("Bearer [REDACTED]", copied)
        self.assertNotIn("private-token", copied)
        self.assertNotIn("Stopped by user", copied)

    def test_error_log_button_recopies_the_current_run_before_a_report_exists(self):
        run_dir = new_run_dir(self.root)
        activity = run_dir / "activity.log"
        activity.write_text("metadata generation attempt 1 failed: 503 UNAVAILABLE\n", encoding="utf-8")
        desktop = SimpleNamespace(run_dir=run_dir, window=Mock(), append=Mock())
        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "open_desktop_target")):
            stock_batch_manager.Desktop.open_error_in_chatgpt(desktop)
            with activity.open("a", encoding="utf-8") as log:
                log.write("metadata generation attempt 2 failed: new error\n")
            stock_batch_manager.Desktop.open_error_in_chatgpt(desktop)
        first, second = [call.args[0] for call in desktop.window.clipboard_append.call_args_list]
        self.assertIn("503 UNAVAILABLE", first)
        self.assertNotIn("new error", first)
        self.assertIn("new error", second)

    def test_published_commit_opens_exact_github_diff(self):
        desktop = SimpleNamespace(commit_sha=COMMIT, commit_on_github=True)
        with patch.object(stock_batch_manager, "open_desktop_target") as open_link:
            stock_batch_manager.Desktop.open_commit(desktop)
        open_link.assert_called_once_with(
            "https://github.com/KY-2000/google-img-generation/commit/" + COMMIT,
        )

    @unittest.skipUnless(os.name == "nt" or sys.platform == "darwin", "Edge auto-start requires Windows or macOS")
    def test_upload_only_launches_edge_if_cdp_is_unreachable(self):
        endpoint = "http://127.0.0.1:9222"
        profile = self.root / "edge automation"
        batch = self.root / "batch"
        receipts = self.root / "receipts"
        edge = (self.root / "msedge.exe" if os.name == "nt" else
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"))
        progress = {"stage": "checking", "detail": "Page 1"}
        upload_log = Mock()
        uploader = Mock()
        uploader.__enter__ = Mock(return_value=SimpleNamespace(
            stdout=["step 2 action: opening uploads\n", f"ADOBE_PROGRESS {json.dumps(progress)}\n"], wait=lambda: 0,
        ))
        uploader.__exit__ = Mock(return_value=False)
        runtime = "stock_pipeline.manager_runtime"
        with (patch(runtime + ".cdp_connected", side_effect=[True, False, True]),
              patch("shutil.which", return_value=str(edge)),
              patch.object(Path, "is_file", autospec=True, side_effect=lambda path: path == edge),
              patch(runtime + ".subprocess.Popen", side_effect=[uploader, Mock(), uploader]) as launch):
            upload_process(self.root, batch, receipts, cdp=endpoint, profile=str(profile), log=upload_log)
            upload_process(self.root, batch, receipts, cdp=endpoint, profile=str(profile), log=Mock())
        edge_command = launch.call_args_list[1].args[0]
        self.assertEqual(edge_command[0], str(edge))
        self.assertIn("--remote-debugging-port=9222", edge_command)
        self.assertIn(f"--user-data-dir={profile.resolve()}", edge_command)
        if sys.platform == "darwin":
            self.assertTrue(launch.call_args_list[1].kwargs["start_new_session"])
        self.assertTrue(launch.call_args_list[0].args[0][0].startswith("node"))
        self.assertTrue(launch.call_args_list[2].args[0][0].startswith("node"))
        upload_log.assert_any_call("step 2 action: opening uploads")
        upload_log.assert_any_call("", upload_progress=progress)

    def test_resumed_adobe_batch_regenerates_short_metadata_on_existing_image(self):
        self.write("short.json", self.production("ShortKeywords"))
        self.incomplete_without_error = True
        report = self.run_batch()
        self.assertEqual(report["status"], "UPLOAD_INCOMPLETE", report)

        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            row = registry.list_assets()[0]
            aid = row["asset_id"]
            path = Path(row["image_path"]).with_name("metadata.json")
            metadata = json.loads(path.read_text(encoding="utf-8"))
            metadata["keywords"] = metadata["keywords"][:29]
            metadata["keyword_count"] = 29
            path.write_text(json.dumps(metadata), encoding="utf-8")
            registry.update_asset(aid, keywords_json=json.dumps(metadata["keywords"]))

        self.incomplete_without_error = False
        self.metadata = Mock(side_effect=self.metadata)
        report = self.run_batch()
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["uploaded"], 1)
        self.assertEqual(report["generated"], 0)
        self.assertEqual(len(self.calls), 1)
        self.metadata.assert_called_once()

    def test_selected_image_model_overrides_config_and_saves_api_jpeg(self):
        self.write("model.json", self.production("Model"))
        (self.root / ".env").write_text("IMAGE_MODEL=gemini-3-pro-image\n")
        jpeg = io.BytesIO()
        Image.new("RGB", (32, 32)).save(jpeg, format="JPEG")
        generate = Mock(return_value=jpeg.getvalue())
        self.generate = generate
        model = stock_batch_manager.IMAGE_MODELS["Nano Banana 3"]
        with patch("stock_pipeline.batch_manager.GFlowImages") as gflow:
            report = self.run_batch(image_model=model, image_thinking_level="MINIMAL", prefer_gflow=False)
        gflow.assert_not_called()
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(generate.call_args.kwargs["model"], "gemini-nano-banana-3")
        self.assertEqual(report["image_model"], "gemini-nano-banana-3")
        self.assertEqual(generate.call_args.kwargs["thinking_level"], "MINIMAL")
        self.assertEqual(report["image_thinking_level"], "MINIMAL")
        self.assertIsNone(report["temperature"])
        self.assertIsNone(report["top_p"])
        with Image.open(self.root / "output/assets/AST000001/original.png") as original:
            self.assertEqual((original.format, original.size), ("PNG", (32, 32)))

    def test_metadata_model_selection_reaches_vertex_and_records_actual_model(self):
        self.write("metadata.json", self.production("Metadata"))
        (self.root / ".env").write_text("METADATA_PROVIDER=openrouter\nMETADATA_MODEL=previous-model\n")
        self.metadata = Mock(side_effect=self.metadata)
        report = self.run_batch(metadata_model="gemini-3.8-flash")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(self.metadata.call_args.kwargs["provider"], "vertex")
        self.assertEqual(self.metadata.call_args.kwargs["model"], "gemini-3.8-flash")
        self.assertEqual(report["metadata_model"], "gemini-3.8-flash")
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            self.assertEqual(registry.list_assets()[0]["metadata_model"], "gemini-3.8-flash")

    def test_hydrogen_metadata_uses_the_vertex_client(self):
        self.write("metadata.json", self.production("Metadata"))
        (self.root / ".env").write_text(
            "GOOGLE_AUTH_MODE=adc\nGOOGLE_CLOUD_PROJECT=offline-test-project\nGOOGLE_CLOUD_LOCATION=global\n",
            encoding="utf-8",
        )
        self.pipeline = lambda **kwargs: StockPipeline(**kwargs, image_generate_bytes=self.generate, max_attempts=1)
        client = Mock()
        client.models.generate_content.return_value = SimpleNamespace(text=json.dumps(sample_model_metadata()))
        with patch("google.genai.Client", return_value=client) as build_client:
            report = self.run_batch(metadata_model="gemini-4-hydrogen")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["metadata_provider"], "vertex")
        build_client.assert_called_once_with(vertexai=True, project="offline-test-project", location="global")
        request = client.models.generate_content.call_args.kwargs
        self.assertEqual(request["model"], "gemini-4-hydrogen")
        self.assertEqual(request["contents"][0].inline_data.mime_type, "image/png")
        self.assertEqual(request["config"].response_mime_type, "application/json")
        self.assertIsNone(request["config"].temperature)
        self.assertIsNone(request["config"].top_p)

    def test_hydrogen_503_switches_remaining_metadata_to_vertex_flash(self):
        from google.genai.errors import ServerError

        self.write("metadata.json", self.production("Metadata", two=True))
        attempts = []

        def metadata(**kwargs):
            attempts.append((kwargs["provider"], kwargs["model"]))
            if kwargs["model"] == "gemini-4-hydrogen":
                raise ServerError(503, {"error": {"status": "UNAVAILABLE", "message": "High demand"}})
            kwargs["usage_callback"]({"prompt_tokens": 1, "output_tokens": 2})
            return json.dumps(sample_model_metadata())

        self.metadata = metadata
        report = self.run_batch(metadata_model="gemini-4-hydrogen")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(attempts, [
            ("vertex", "gemini-4-hydrogen"),
            ("vertex", "gemini-3.8-flash"), ("vertex", "gemini-3.8-flash"),
        ])
        self.assertEqual(
            [event["phase"] for event in self.events if (event.get("phase") or "").startswith("metadata prompt 1/1")],
            ["metadata prompt 1/1 · gemini-4-hydrogen",
             "metadata prompt 1/1 · gemini-3.8-flash", "metadata prompt 1/1 · gemini-3.8-flash completed",
             "metadata prompt 1/1 · gemini-3.8-flash", "metadata prompt 1/1 · gemini-3.8-flash completed"],
        )
        self.assertEqual(len(self.calls), 2)
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            self.assertEqual({row["metadata_model"] for row in registry.list_assets()}, {"gemini-3.8-flash"})

    def test_nemotron_429_switches_to_vertex_without_retrying_nim(self):
        from urllib.error import HTTPError
        from stock_pipeline.metadata_generator import NEMOTRON_VL_MODEL

        self.write("metadata.json", self.production("Metadata", two=True))
        (self.root / ".env").write_text("NIM_API_KEY=offline-test-key\n", encoding="utf-8")

        def metadata(**kwargs):
            if kwargs["provider"] == "nim":
                raise HTTPError("https://example.test", 429, "Too Many Requests", None, None)
            return json.dumps(sample_model_metadata())

        self.metadata = Mock(side_effect=metadata)
        self.pipeline = lambda **options: StockPipeline(
            **options, image_generate_bytes=self.generate, metadata_generate_text=self.metadata,
            max_attempts=3, retry_initial_wait=0,
        )
        report = self.run_batch(metadata_model=NEMOTRON_VL_MODEL)
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["metadata_provider"], "nim")
        self.assertEqual([(call.kwargs["provider"], call.kwargs["model"]) for call in self.metadata.call_args_list], [
            ("nim", NEMOTRON_VL_MODEL), ("vertex", "gemini-3.8-flash"), ("vertex", "gemini-3.8-flash"),
        ])
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            self.assertEqual({row["metadata_model"] for row in registry.list_assets()}, {"gemini-3.8-flash"})

    def test_adobe_nim_chain_skips_mistral_and_falls_back_through_both_vertex_models(self):
        from urllib.error import HTTPError

        step = "stepfun-ai/step-5-preview"
        nemotron = "nvidia/nemotron-3.5-super-vl-120b-a12b"
        hydrogen = "gemini-4-hydrogen"
        flash = "gemini-3.8-flash"
        self.write("metadata.json", self.production("Metadata", two=True))
        (self.root / ".env").write_text("NIM_API_KEY=offline-test-key\n", encoding="utf-8")

        def metadata(**kwargs):
            model = kwargs["model"]
            if model == nemotron or (model == hydrogen and kwargs["asset_id"] == "AST000002"):
                return "invalid JSON"
            if model in {step, hydrogen}:
                code = 429 if model == step else 503
                raise HTTPError("https://example.test", code, "Test error", None, None)
            return json.dumps(sample_model_metadata())

        self.metadata = Mock(side_effect=metadata)
        report = self.run_batch(metadata_model="nim")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["metadata_provider"], "nim")
        counts = {(row["operation"], row["provider"], row["model"]): row["calls"] for row in report["model_calls"]}
        self.assertEqual({key[1:]: value for key, value in counts.items() if key[0] == "metadata_generation"}, {
            ("nim", step): 1, ("nim", nemotron): 2,
            ("vertex", hydrogen): 2, ("vertex", flash): 2,
        })
        self.assertEqual({
            (row["provider"], row["model"]): (row["succeeded"], row["failed"])
            for row in report["model_calls"] if row["operation"] == "metadata_generation"
        }, {("nim", step): (0, 1), ("nim", nemotron): (0, 2),
            ("vertex", hydrogen): (0, 2), ("vertex", flash): (2, 0)})
        self.assertEqual([(call.kwargs["provider"], call.kwargs["model"]) for call in self.metadata.call_args_list], [
            ("nim", step), ("nim", nemotron), ("vertex", hydrogen), ("vertex", flash),
            ("nim", nemotron), ("vertex", hydrogen), ("vertex", flash),
        ])

    def test_nim_chain_stops_at_first_valid_model(self):
        self.write("metadata.json", self.production("Metadata"))
        (self.root / ".env").write_text("NIM_API_KEY=offline-test-key\n", encoding="utf-8")
        self.metadata = Mock(return_value=json.dumps(sample_model_metadata()))
        report = self.run_batch(metadata_model="nim")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual([(call.kwargs["provider"], call.kwargs["model"]) for call in self.metadata.call_args_list], [
            ("nim", "stepfun-ai/step-5-preview"),
        ])
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            self.assertEqual(registry.list_assets()[0]["metadata_model"], "stepfun-ai/step-5-preview")

    def test_dreamstime_nim_chain_keeps_mistral_and_falls_back_directly_to_flash(self):
        self.write("metadata.json", self.production("Metadata"))
        (self.root / ".env").write_text("NIM_API_KEY=offline-test-key\n", encoding="utf-8")
        generate_metadata = self.metadata
        self.metadata = Mock(side_effect=lambda **kwargs: (
            "invalid JSON" if kwargs["provider"] == "nim" else generate_metadata(**kwargs)
        ))
        with patch("stock_pipeline.managed_dreamstime.upload_dreamstime", side_effect=TimeoutError("wait")):
            report = self.run_batch(metadata_model="nim", upload_platform="dreamstime")
        self.assertEqual(report["status"], "UPLOAD_INCOMPLETE", report)
        self.assertEqual([(call.kwargs["provider"], call.kwargs["model"]) for call in self.metadata.call_args_list], [
            ("nim", "mistralai/mistral-large-4-1t-a52b"),
            ("nim", "stepfun-ai/step-5-preview"),
            ("nim", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
            ("vertex", "gemini-3.8-flash"),
        ])

    def test_gflow_finds_the_venv_install_without_an_activated_shell(self):
        import os
        from stock_pipeline.gflow_image import GFlowImages

        executable = self.root / ("gflow.exe" if os.name == "nt" else "gflow")
        executable.touch()
        with (
            patch("stock_pipeline.gflow_image.shutil.which", return_value=None),
            patch("stock_pipeline.gflow_image.sysconfig.get_path", return_value=str(self.root)),
        ):
            self.assertEqual(GFlowImages("gemini-3-pro-image")._executable, str(executable))

    def test_nano3_gflow_only_batch_uses_native_2k_and_reports_failure_without_fallback(self):
        self.write("nano3.json", self.production("Nano3", two=True))
        model = stock_batch_manager.GFLOW_NANO3_MODEL
        media_id = "ea3c48b4-1c50-4ca0-a8c1-8474a49f1e2e"
        commands = []
        self.generate = Mock(side_effect=AssertionError("gflow-only Nano Banana 3 must not call Vertex"))

        def gflow(command, **_kwargs):
            commands.append(command[2])
            self.assertEqual(command[2], "t2i")
            self.assertEqual(command[command.index("--model") + 1], "nano3")
            self.assertEqual(command[command.index("--resolution") + 1], "2k")
            if commands.count("t2i") == 1:
                out_file = Path(command[command.index("--out-file") + 1])
                out_file.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (2048, 2048)).save(out_file, format="PNG")
                return SimpleNamespace(returncode=0, stdout=media_id + "\n", stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="Flow generation failed")

        with (patch("stock_pipeline.gflow_image.discover_gflow_executable", return_value="gflow-test"),
              patch("stock_pipeline.gflow_image.subprocess.run", side_effect=gflow),
              patch("stock_pipeline.batch_manager.generate_local_image_bytes") as local_generate):
            report = self.run_batch(
                image_model=model, gflow_fallback="local",
                gflow_pacing=stock_batch_manager.GFlowPacing(
                    upscale_min_seconds=0, upscale_max_seconds=0,
                    profile_switch_min_minutes=0, profile_switch_max_minutes=0,
                ),
            )

        self.assertEqual(commands, ["t2i", "t2i"])
        self.assertEqual(report["status"], "PAUSED_COOLDOWN")
        self.generate.assert_not_called()
        local_generate.assert_not_called()
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            images = registry.list_assets()
            self.assertEqual(images[0]["image_provider"], "gflow")
            self.assertEqual(images[1]["status"], "PROMPT_READY")

    def test_gflow_resumes_after_upscale_failure_and_cooldown(self):
        queue = self.production("Flow", two=True)
        background = queue["assets"][0]
        for key in ("icon_1", "icon_2", "icon_3", "icon_4"):
            del background[key]
        background.update(asset_type="commercial_background", aspect_ratio="16:9", resolution="4K",
                          remove_background=False, prompt="A bright living room", negative_prompt="text")
        self.write("a.json", queue)
        self.write("b.json", self.production("Fallback", two=True, timestamp="2026-11-13T08:00:00+08:00"))
        config = self.root / "config/stock_icon_pipeline.json"
        config.write_text('{"image":{"minimum_resolution":4096,"resolution":"4K"}}', encoding="utf-8")
        api_image = io.BytesIO()
        Image.new("RGB", (4096, 4096)).save(api_image, format="PNG")
        now = 0

        def vertex(**_kwargs):
            nonlocal now
            now += 150
            return api_image.getvalue()

        self.generate = Mock(side_effect=vertex)
        media = "ea3c48b4-1c50-4ca0-a8c1-8474a49f1e2e"
        commands = []
        sizes = iter(((2752, 1536), (1024, 1024), (2048, 2048)))

        def gflow(command, **_kwargs):
            commands.append(command[2])
            if command[2] == "t2i":
                self.assertEqual(command[command.index("--model") + 1], "nano2")
                return SimpleNamespace(returncode=0, stdout=media + "\n", stderr="")
            self.assertEqual(command[command.index("--scale") + 1], "2k")
            output = Path(command[command.index("--out") + 1]) / "images" / "2026-11-26"
            output.mkdir(parents=True)
            Image.new("RGB", next(sizes)).save(output / f"{media}_2k.jpg")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", side_effect=gflow),
              patch("stock_pipeline.gflow_image.randint", side_effect=[5, 20, 12]) as delay,
              patch("stock_pipeline.gflow_image.sleep", side_effect=commands.append),
              patch("stock_pipeline.gflow_image.monotonic", side_effect=lambda: now, create=True)):
            report = self.run_batch(
                image_model="gemini-nano-banana-2.1",
                prefer_gflow=True,
                gflow_fallback="vertex",
                gflow_pacing=stock_batch_manager.GFlowPacing(
                    profile_switch_min_minutes=0, profile_switch_max_minutes=0,
                ),
            )
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(commands, ["t2i", 5, "upscale", "t2i", 20, "upscale", "t2i", 12, "upscale"])
        self.assertEqual([call.args for call in delay.call_args_list], [(5, 20)] * 3)
        self.assertEqual(self.generate.call_count, 2)
        model = "gemini-nano-banana-2.1"
        counts = {(row["operation"], row["provider"], row["model"]): row["calls"] for row in report["model_calls"]}
        self.assertEqual(counts["image_generation", "gflow", model], 3)
        self.assertEqual(counts["image_upscale", "gflow", model], 3)
        self.assertEqual(counts["image_generation", "vertex", model], 2)
        self.assertEqual({
            (row["operation"], row["provider"]): (row["succeeded"], row["failed"])
            for row in report["model_calls"] if row["operation"].startswith("image_")
        }, {("image_generation", "gflow"): (3, 0), ("image_upscale", "gflow"): (2, 1),
            ("image_generation", "vertex"): (2, 0)})
        self.assertTrue(all(call.kwargs["resolution"] == "4K" for call in self.generate.call_args_list))
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            images = registry.list_assets()
            self.assertEqual([row["image_provider"] for row in images], ["gflow", "vertex", "vertex", "gflow"])
            self.assertEqual(images[0]["resolution"], "4K")
            with Image.open(images[0]["image_path"]) as image:
                self.assertEqual(image.size, (2752, 1536))
            manifest = json.loads(Path(images[0]["image_path"]).with_name("manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["resolution"], "2K")
            self.assertEqual(manifest["queue_resolution"], "4K")
        activity = (self.report_dir / "activity.log").read_text(encoding="utf-8")
        self.assertIn("source=gflow", activity)
        self.assertIn("waiting 5 seconds before 2K upscale", activity)
        self.assertIn("source=gflow resolution=2K", activity)
        self.assertIn("source=Vertex AI API", activity)
        self.assertIn("1024x1024", activity)
        self.assertIn("cooldown ended; available again", activity)

    def test_gflow_pacing_counts_only_finished_upscales_and_can_stop_during_pause(self):
        from stock_pipeline.gflow_image import GFlowCooldownPaused, GFlowDeferred, GFlowImages, GFlowPacing

        pacing = GFlowPacing(4, 9, 2, 1, 3, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        now = 0
        wall_now = 1_765_000_000.0
        stop = False
        events = []
        timers = []
        sleeps = []
        sizes = iter(((2048, 2048), (1024, 1024), (2048, 2048), (2048, 2048)))
        media = "ea3c48b4-1c50-4ca0-a8c1-8474a49f1e2e"
        flow = GFlowImages(
            "gemini-3-pro-image",
            pacing=pacing,
            fallback_mode="vertex",
            should_stop=lambda: stop,
        )
        flow._executable = "gflow-test.exe"

        def command(_stage, operation, *args):
            events.append(operation)
            if operation == "t2i":
                return media
            output = Path(args[args.index("--out") + 1]) / "images" / "test"
            output.mkdir(parents=True)
            Image.new("RGB", next(sizes)).save(output / f"{media}_2k.jpg")
            return ""

        def wait(seconds):
            nonlocal now, wall_now
            sleeps.append(seconds)
            now += seconds
            wall_now += seconds

        def generate():
            return flow.generate(asset_id="AST000001", prompt="test", aspect_ratio="1:1",
                                 thinking_level=None, progress=events.append,
                                 on_wait=lambda *timer: timers.append(timer))

        with (patch.object(flow, "_run", side_effect=command),
              patch("stock_pipeline.gflow_image.monotonic", side_effect=lambda: now),
              patch("stock_pipeline.gflow_image.wall_time", side_effect=lambda: wall_now),
              patch("stock_pipeline.gflow_image.sleep", side_effect=wait),
              patch("stock_pipeline.gflow_image.randint", side_effect=[5, 6, 7, 2, 8]) as choose_delay):
            # 1st succeeds (finished_since_pause=1)
            self.assertIsNotNone(generate())
            # 2nd fails upscale QC -> falls back to Vertex (returns None), does NOT count toward batch pause
            self.assertIsNone(generate())
            self.assertEqual(choose_delay.call_count, 2)
            now += 300
            wall_now += 300
            # 3rd succeeds (finished_since_pause=2) -> enters 2-min batch_pause (NO blocking sleep!)
            self.assertIsNotNone(generate())
            self.assertEqual(choose_delay.call_args.args, (1, 3))
            self.assertTrue(any("completed 2 images with 2K upscale; resting this profile for 2 minutes" in e for e in events))
            # Calling again during batch_pause raises GFlowCooldownPaused immediately with ZERO sleep!
            before_sleeps = list(sleeps)
            with self.assertRaises(GFlowCooldownPaused):
                generate()
            self.assertEqual(sleeps, before_sleeps)
            self.assertTrue(flow.is_paused)
            # After 2 min pass, batch_pause expires and 4th image succeeds
            now += 120
            wall_now += 120
            self.assertIsNotNone(generate())
            self.assertEqual([call.args for call in choose_delay.call_args_list], [(4, 9)] * 3 + [(1, 3), (4, 9)])

            # Stop request raises GFlowDeferred cleanly
            stop = True
            with self.assertRaises(GFlowDeferred):
                generate()
            self.assertEqual(events.count("t2i"), 4)

    def test_gflow_waits_then_stops_for_the_run_after_repeated_unusual_activity(self):
        from stock_pipeline.gflow_image import GFlowCooldownPaused, GFlowImages, GFlowPacing

        messages = []
        now = 0
        wall_now = 1_765_000_000.0
        request_times = []
        sleeps = []

        def reject(*args, **kwargs):
            request_times.append(now)
            return SimpleNamespace(returncode=7, stdout="", stderr="PUBLIC_ERROR_UNUSUAL_ACTIVITY")

        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", side_effect=reject),
              patch("stock_pipeline.gflow_image.monotonic", side_effect=lambda: now),
              patch("stock_pipeline.gflow_image.wall_time", side_effect=lambda: wall_now),
              patch("stock_pipeline.gflow_image.sleep", side_effect=sleeps.append),
              patch("stock_pipeline.gflow_image.randint", return_value=45) as choose_delay):
            # Default fallback_mode="pause" -> NEVER sleeps 45 min; immediately cools down & raises GFlowCooldownPaused!
            flow = GFlowImages("gemini-3-pro-image", pacing=GFlowPacing())
            with self.assertRaises(GFlowCooldownPaused):
                flow.generate(asset_id="AST000001", prompt="test", aspect_ratio="1:1",
                              thinking_level=None, progress=messages.append)
            self.assertTrue(flow.is_paused)
            # With fallback_mode="vertex" -> also ZERO sleep; falls back to Vertex (returns None) immediately!
            flow_v = GFlowImages("gemini-3-pro-image", pacing=GFlowPacing(), fallback_mode="vertex")
            for _ in range(3):
                self.assertIsNone(flow_v.generate(asset_id="AST000001", prompt="test", aspect_ratio="1:1",
                                                  thinking_level=None, progress=messages.append))
        self.assertEqual(sleeps, [])
        self.assertEqual(request_times, [0, 0])
        self.assertEqual(choose_delay.call_args_list, [((30, 60),), ((30, 60),)])
        self.assertIn("cooling down 45 min (persisted; no sleep)", "\n".join(messages))

    def test_gflow_retries_a_rejected_upscale_with_the_same_media_id(self):
        from stock_pipeline.gflow_image import GFlowPacing

        self.write("flow.json", self.production("Flow"))
        self.generate = Mock(side_effect=self.generate)
        media = "ea3c48b4-1c50-4ca0-a8c1-8474a49f1e2e"
        now = 0
        requests = []
        sleeps = []

        def wait(seconds):
            nonlocal now
            sleeps.append(seconds)
            now += seconds

        def gflow(command, **kwargs):
            action = command[2]
            requests.append((action, command[3], now))
            if action == "t2i":
                return SimpleNamespace(returncode=0, stdout=media, stderr="")
            return SimpleNamespace(returncode=7, stdout="", stderr="PUBLIC_ERROR_UNUSUAL_ACTIVITY")

        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", side_effect=gflow),
              patch("stock_pipeline.gflow_image.monotonic", side_effect=lambda: now),
              patch("stock_pipeline.gflow_image.sleep", side_effect=wait)):
            report = self.run_batch(
                image_model="gemini-3-pro-image", prefer_gflow=True,
                gflow_pacing=GFlowPacing(upscale_min_seconds=4, upscale_max_seconds=4,
                                        activity_min_minutes=2, activity_max_minutes=2),
            )
        # Rejected upscale pauses cleanly for cooldown (ZERO activity sleep, ZERO Vertex fallback!)
        self.assertEqual(report["status"], "PAUSED_COOLDOWN", report)
        self.assertEqual(requests, [("t2i", "--model", 0), ("upscale", media, 4)])
        self.assertEqual(sleeps, [4])
        self.generate.assert_not_called()
        upscale = next(row for row in report["model_calls"] if row["operation"] == "image_upscale")
        self.assertEqual((upscale["succeeded"], upscale["failed"]), (0, 1))
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            self.assertEqual(registry.list_assets()[0]["status"], "PROMPT_READY")

    def test_gflow_logs_full_redacted_error_output(self):
        self.write("flow.json", self.production("Flow"))
        (self.root / ".env").write_text("GFLOW_API_TOKEN=env-secret-sensitive\n", encoding="utf-8")
        stderr = (
            "gflow warning\n" + "x" * 900 + "\n"
            + 'Authorization: Bearer bearer-secret-sensitive\n'
            + 'Cookie: SID=session-one-sensitive; HSID=session-two-sensitive\n'
            + '    SSID=folded-cookie-sensitive\n'
            + '{"cookies":[{"name":"SID","value":"nested-cookie-sensitive"}],'
              '"access_token":"json-token-sensitive","detail":"last structured diagnostic"}\n'
            + "source credential env-secret-sensitive\n"
            + "final stderr diagnostic\n"
        )
        stdout = "final stdout diagnostic\n"
        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", return_value=SimpleNamespace(returncode=11, stderr=stderr, stdout=stdout))):
            report = self.run_batch(image_model="gemini-3-pro-image", prefer_gflow=True, gflow_fallback="vertex")
        self.assertEqual(report["failed_assets"], 1, report)
        activity = (self.report_dir / "activity.log").read_text(encoding="utf-8")
        for line in ("gflow warning\n", "x" * 900, "last structured diagnostic",
                     "final stderr diagnostic", "final stdout diagnostic", "[REDACTED]"):
            self.assertIn(line, activity)
        self.assertNotIn("-sensitive", activity)

    def test_gflow_post_submit_timeout_is_held_on_restart(self):
        self.write("flow.json", self.production("Flow"))
        self.generate = Mock(side_effect=self.generate)
        timeout = SimpleNamespace(returncode=9, stdout="", stderr='{"problem":{"next_action":"reconcile"}}')
        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", return_value=timeout) as run):
            first = self.run_batch(image_model="gemini-nano-banana-3", prefer_gflow=True)
            resumed = self.run_batch(image_model="gemini-nano-banana-3", prefer_gflow=True)
        self.assertEqual(first["failed_assets"], 1)
        self.assertEqual(resumed["failed_assets"], 1)
        self.assertIn("Check the Flow project", resumed["queues"][0]["last_error"])
        run.assert_called_once()
        self.generate.assert_not_called()

    def test_gflow_thinking_level_configuration_error_stops_batch(self):
        self.write("flow.json", self.production("Flow", two=True))
        self.generate = Mock(side_effect=self.generate)
        media = "ea3c48b4-1c50-4ca0-a8c1-8474a49f1e2e"
        thinking_flags = []

        def gflow(command, **kwargs):
            if command[2] == "t2i":
                has_flag = "--thinking-level" in command
                thinking_flags.append(has_flag)
                if has_flag:
                    return SimpleNamespace(returncode=11, stdout="", stderr=(
                        "ConfigurationError: the migrated Flow host renders no\n"
                        "thinking-level control for image model (5 option groups shown)\n"
                        "Omit --thinking-level or select a model that exposes thinking-level\n"
                        "controls.\n"
                    ))
                return SimpleNamespace(returncode=0, stdout=media, stderr="")
            output = Path(command[command.index("--out") + 1]) / "images" / "test"
            output.mkdir(parents=True)
            Image.new("RGB", (2048, 2048)).save(output / f"{media}_2k.jpg")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", side_effect=gflow),
              patch("stock_pipeline.gflow_image.sleep")):
            report = self.run_batch(
                image_model="gemini-3-pro-image",
                prefer_gflow=True,
                image_thinking_level="HIGH",
                gflow_pacing=stock_batch_manager.GFlowPacing(
                    profile_switch_min_minutes=0, profile_switch_max_minutes=0,
                ),
            )
        self.assertEqual(report["failed_assets"], 1, report)
        self.assertEqual(thinking_flags, [True])
        self.generate.assert_not_called()
        activity = (self.report_dir / "activity.log").read_text(encoding="utf-8")
        self.assertIn("renders no\nthinking-level control", activity)
        self.assertIn("hard-stopping remaining batch after FlowConfigurationError", activity)
        row = next(row for row in report["model_calls"] if row["operation"] == "image_generation")
        self.assertEqual((row["provider"], row["succeeded"], row["failed"]), ("gflow", 0, 1))

    def test_gflow_stop_during_activity_pause_defers_the_asset_without_vertex(self):
        self.write("flow.json", self.production("Flow"))
        self.generate = Mock(side_effect=self.generate)

        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", return_value=SimpleNamespace(
                  returncode=7, stdout="", stderr="PUBLIC_ERROR_UNUSUAL_ACTIVITY",
              )) as gflow,
              patch("stock_pipeline.gflow_image.sleep") as gflow_sleep):
            report = self.run_batch(image_model="gemini-3-pro-image", prefer_gflow=True)
        self.assertEqual(report["status"], "PAUSED_COOLDOWN", report)
        self.assertEqual(report["generation_started"], 0)
        gflow.assert_called_once()
        gflow_sleep.assert_not_called()
        self.generate.assert_not_called()
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            asset = registry.list_assets()[0]
            self.assertEqual(asset["status"], "PROMPT_READY")
            self.assertIsNone(asset["image_path"])

    def test_gflow_fallback_local_switches_directly_to_q8_encoder_q4_4k_without_vertex(self):
        queue = self.production("FlowToLocal", two=True)
        background = queue["assets"][0]
        for key in ("icon_1", "icon_2", "icon_3", "icon_4"):
            del background[key]
        background.update(asset_type="commercial_background", aspect_ratio="16:9", resolution="4K",
                          remove_background=False, prompt="Minimalist sunlit plaster wall", negative_prompt="text")
        self.write("flow_local.json", queue)
        # Deliberately set config resolution=2K to verify local fallback still forces 4K directly.
        (self.root / "config/stock_icon_pipeline.json").write_text(
            '{"image":{"minimum_resolution":4096,"resolution":"2K"}}', encoding="utf-8",
        )
        sd_cli = self.root / "sd-cli.exe"
        dit_q4 = self.root / "minimax-h3-q4.gguf"
        dit_q8 = self.root / "minimax-h3-q8.gguf"
        enc_q2 = self.root / "encoder-q2.gguf"
        enc_q4 = self.root / "encoder-q4.gguf"
        vae = self.root / "vae.safetensors"
        for file_path in (sd_cli, dit_q4, dit_q8, enc_q2, enc_q4, vae):
            file_path.touch()
        (self.root / ".env").write_text(
            f"LOCAL_SD_CLI={sd_cli}\n"
            f"LOCAL_H3_DIT_Q4={dit_q4}\n"
            f"LOCAL_H3_DIT_Q8={dit_q8}\n"
            f"LOCAL_H3_TEXT_ENCODER_Q2={enc_q2}\n"
            f"LOCAL_H3_TEXT_ENCODER_Q4={enc_q4}\n"
            f"LOCAL_H3_VAE={vae}\n",
            encoding="utf-8",
        )
        self.generate = Mock(side_effect=self.generate)
        sd_calls = []

        def fake_sd_cli(command, _cwd, _should_stop, on_line):
            width = int(command[command.index("-W") + 1])
            height = int(command[command.index("-H") + 1])
            sd_calls.append({
                "diffusion_model": Path(command[command.index("--diffusion-model") + 1]).name,
                "llm": Path(command[command.index("--llm") + 1]).name,
                "size": (width, height),
            })
            on_line(" |===>| 3/6 - 1.20s/it")
            on_line(" |====>| 6/6 - 1.20s/it")
            Image.new("RGB", (width, height)).save(command[command.index("-o") + 1], format="PNG")
            return 0

        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", return_value=SimpleNamespace(
                  returncode=7, stdout="", stderr="PUBLIC_ERROR_UNUSUAL_ACTIVITY",
              )) as gflow_proc,
              patch("stock_pipeline.gflow_image.sleep") as gflow_sleep,
              patch("stock_pipeline.local_image_test.run_sd_cli", side_effect=fake_sd_cli)):
            report = self.run_batch(
                image_model="gemini-3-pro-image",
                prefer_gflow=True,
                gflow_fallback="local",
            )

        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["gflow_fallback"], "local")
        # gflow fails once on asset 1 and switches directly to local for the rest of the run (no 30-60 min sleep).
        gflow_proc.assert_called_once()
        gflow_sleep.assert_not_called()
        self.generate.assert_not_called()
        self.assertEqual(sd_calls, [
            {"diffusion_model": "minimax-h3-q8.gguf", "llm": "encoder-q4.gguf", "size": (4096, 2304)},
            {"diffusion_model": "minimax-h3-q8.gguf", "llm": "encoder-q4.gguf", "size": (4096, 4096)},
        ])
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            rows = registry.list_assets()
            self.assertEqual([row["image_provider"] for row in rows], ["local", "local"])
            self.assertEqual([row["image_model"] for row in rows], ["minimax-h3-image-Q8", "minimax-h3-image-Q8"])
            for row, expected_size in zip(rows, ((4096, 2304), (4096, 4096))):
                with Image.open(row["image_path"]) as img:
                    self.assertEqual(img.size, expected_size)
                manifest = json.loads(Path(row["image_path"]).with_name("manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["image_provider"], "local")
                self.assertEqual(manifest["image_model"], "minimax-h3-image-Q8")
                self.assertEqual(manifest["resolution"], "4K")
        image_calls = {
            (row["provider"], row["model"]): (row["calls"], row["succeeded"], row["failed"])
            for row in report["model_calls"] if row["operation"] == "image_generation"
        }
        self.assertEqual(image_calls, {
            ("gflow", "gemini-3-pro-image"): (1, 0, 1),
            ("local", "minimax-h3-image-Q8"): (2, 2, 0),
        })
        timers = [event["countdown"] for event in self.events if "countdown" in event]
        self.assertFalse(any(t["key"] == "gflow:cooldown" for t in timers))
        local_stages = [e["asset_progress"]["stage"] for e in self.events
                        if e.get("asset_progress", {}).get("local")]
        self.assertIn("local_loading", local_stages)
        self.assertIn("local_sampling", local_stages)
        self.assertIn("local_decoding", local_stages)
        activity = (self.report_dir / "activity.log").read_text(encoding="utf-8")
        self.assertIn("switching directly to local image generation", activity)
        self.assertNotIn("source=Vertex AI API", activity)

    def test_gflow_fallback_local_serializes_gpu_and_persists_gui_and_cli_options(self):
        import time as _time
        import run_stock_pipeline
        from threading import Lock
        from stock_pipeline.manager_lanes import run_lanes
        from stock_pipeline.manager_queues import discover

        # 1) GUI preference persistence (defaults to pause-on-cooldown)
        self.assertEqual(stock_batch_manager.load_gflow_fallback_pref(self.root), "pause")
        self.assertEqual(stock_batch_manager.save_gflow_fallback_pref(self.root, "local"), "local")
        self.assertEqual(stock_batch_manager.load_gflow_fallback_pref(self.root), "local")
        with self.assertRaises(ValueError):
            stock_batch_manager.save_gflow_fallback_pref(self.root, "invalid")

        # 2) CLI flag parsing & validation
        cli_args = run_stock_pipeline.parse_args(["--queue", "q.json", "--gflow-fallback", "local"])
        self.assertTrue(cli_args.prefer_gflow)
        self.assertEqual(cli_args.gflow_fallback, "local")
        with self.assertRaises(SystemExit):
            run_stock_pipeline.parse_args(["--queue", "q.json", "--gflow-only", "--gflow-fallback", "local"])

        # 3) Parallel workers (max_workers=2) serialize sd-cli via GPU lock
        self.write("parallel_local.json", self.production("ParallelLocal", two=True))
        state_lock = Lock()
        active_sd = 0
        peak_sd = 0

        def serialized_sd_cli(command, _cwd, _should_stop, on_line):
            nonlocal active_sd, peak_sd
            with state_lock:
                active_sd += 1
                peak_sd = max(peak_sd, active_sd)
            try:
                _time.sleep(0.05)
                width = int(command[command.index("-W") + 1])
                height = int(command[command.index("-H") + 1])
                on_line(" |====>| 6/6 - 1.00s/it")
                Image.new("RGB", (width, height)).save(command[command.index("-o") + 1], format="PNG")
                return 0
            finally:
                with state_lock:
                    active_sd -= 1

        self.generate = Mock(side_effect=self.generate)
        with (patch("shutil.which", return_value="gflow-test.exe"),
              patch("subprocess.run", return_value=SimpleNamespace(returncode=1, stdout="", stderr="gflow crash")),
              patch("stock_pipeline.local_image_test.local_command",
                    return_value=(self.root / "sd-cli.exe", ["sd-cli"])),
              patch("stock_pipeline.local_image_test.run_sd_cli", side_effect=serialized_sd_cli)):
            report = self.run_batch(
                image_model="gemini-3-pro-image",
                prefer_gflow=True,
                gflow_fallback="local",
                max_workers=2,
            )
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(peak_sd, 1)
        self.generate.assert_not_called()

        # 4) run_lanes forwards gflow_fallback="local" and shared local_gpu_lock to cloud lane
        captured = {}

        def fake_manager(_root, _commit, _time, lane_dir, **options):
            captured[lane_dir.name] = options
            return {"status": "COMPLETE"}

        self.write("lane_check.json", self.production("LaneCheck"))
        lane_result = run_lanes(
            self.root, COMMIT, TIME, new_run_dir(self.root), discover(self.root, TIME),
            route="cloud", emit=lambda _: None, should_stop=lambda: False, stop_file=None,
            cdp=None, profile=None, image_model="gemini-3-pro-image", metadata_model=None,
            metadata_provider=None, temperature=1.0, top_p=0.95, max_images=None, max_workers=1,
            gflow_fallback="local", manager=fake_manager,
        )
        self.assertEqual(lane_result["status"], "COMPLETE")
        self.assertEqual(captured["cloud"]["gflow_fallback"], "local")
        self.assertIsNotNone(captured["cloud"]["local_gpu_lock"])

    def test_parallel_metadata_retry_sends_and_clears_countdown(self):
        self.write("retry.json", self.production("Metadata", two=True))
        response = json.dumps(sample_model_metadata())
        self.metadata = Mock(side_effect=[RuntimeError("429"), response, response])
        self.pipeline = lambda **options: StockPipeline(
            **options, image_generate_bytes=self.generate, metadata_generate_text=self.metadata,
            max_attempts=2, retry_initial_wait=4,
        )
        with patch("stock_pipeline.orchestrator.time.sleep") as wait:
            report = self.run_batch(max_workers=2, metadata_model="gemini-3.8-flash")
        self.assertEqual(report["status"], "COMPLETE", report)
        wait.assert_called_once_with(4)
        started, cleared = [event["countdown"] for event in self.events if "countdown" in event]
        self.assertTrue(started["label"].endswith("Metadata generation retry"))
        self.assertIsInstance(started["deadline"], float)
        self.assertEqual(cleared, {"key": started["key"], "label": "", "deadline": None})

    def test_hydrogen_without_developer_key_can_run(self):
        self.write("metadata.json", self.production("Metadata"))
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            report = self.run_batch(metadata_model="gemini-4-hydrogen")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["metadata_provider"], "vertex")

    def test_claim_conflict_skips_generation_and_upload(self):
        self.write("one.json", self.production("One"))
        with patch("stock_pipeline.queue_claims.QueueClaims.acquire", return_value=False):
            report = self.run_batch()
        self.assertEqual(report["queues"][0]["queue_status"], "CLAIMED_ELSEWHERE")
        self.assertFalse(self.calls or self.uploads)

    def test_claim_failure_stops_before_provider(self):
        self.write("one.json", self.production("One"))
        with patch("stock_pipeline.queue_claims.QueueClaims.acquire", side_effect=RuntimeError("offline")):
            report = self.run_batch()
        self.assertEqual(report["status"], "FAILED")
        self.assertFalse(self.calls or self.uploads)

    def test_sampling_and_generation_limit_across_queues_then_resume(self):
        self.write("a.json", self.production("First", two=True))
        self.write("b.json", self.production("Second"))
        self.generate = Mock(side_effect=self.generate)
        with patch("stock_pipeline.queue_claims.QueueClaims.acquire", return_value=True) as acquire:
            first = self.run_batch(temperature=0.6, top_p=0.8, max_images=2)
            self.assertEqual(acquire.call_count, 1)
        self.assertEqual(first["status"], "LIMIT_REACHED", first)
        self.assertEqual(self.generate.call_count, 2)
        self.assertEqual(self.generate.call_args.kwargs["temperature"], 0.6)
        self.assertEqual(self.generate.call_args.kwargs["top_p"], 0.8)
        self.assertEqual(first["failed_assets"], 0)
        self.assertFalse(self.uploads)
        second = self.run_batch(max_images=1)
        self.assertEqual(second["status"], "COMPLETE", second)
        self.assertEqual(self.generate.call_count, 3)
        self.assertEqual(len(self.uploads[0]["items"]), 3)

    def test_parallel_generation_overlaps_calls_and_honors_image_limit(self):
        queue = self.production("Parallel", two=True)
        queue["assets"].append(dict(queue["assets"][0], theme="Third"))
        self.write("parallel.json", queue)
        simultaneous = Barrier(2, timeout=4)
        generate = self.generate

        def synchronized_generation(**kwargs):
            simultaneous.wait()
            return generate(**kwargs)

        self.generate = synchronized_generation
        first = self.run_batch(max_workers=2, max_images=2)
        self.assertEqual(first["status"], "LIMIT_REACHED", first)
        self.assertEqual((first["generation_started"], first["generated"], first["generation_deferred"]), (2, 2, 1))
        self.assertFalse(self.uploads)
        progress = [event["asset_progress"] for event in self.events if "asset_progress" in event]
        stages = {}
        active = set()
        peak = 0
        positions = []
        for event in progress:
            aid, stage = event["asset_id"], event["stage"]
            if stage == "preparing":
                self.assertNotIn(aid, active)
                active.add(aid)
                peak = max(peak, len(active))
                positions.append(event["index"])
                self.assertEqual(event["total"], 3)
                self.assertTrue(event["theme"])
            self.assertIn(aid, active)
            stages.setdefault(aid, []).append(stage)
            if stage in {"ready", "deferred"}:
                active.remove(aid)
        self.assertFalse(active)
        self.assertEqual(peak, 2)
        self.assertCountEqual(positions, [1, 2, 3])
        self.assertCountEqual(list(stages.values()), [
            ["preparing", "image", "qc", "metadata", "metadata_check", "ready"],
            ["preparing", "image", "qc", "metadata", "metadata_check", "ready"],
            ["preparing", "deferred"],
        ])
        self.generate = generate
        second = self.run_batch(max_workers=3)
        self.assertEqual(second["status"], "COMPLETE", second)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(self.uploads[0]["items"]), 3)

    def test_both_lanes_upload_independently_and_resume_with_distinct_ids(self):
        from google.genai.errors import ServerError
        from stock_pipeline.manager_lanes import preview_for_route, run_lanes
        from stock_pipeline.manager_queues import discover

        self.write("both.json", self.production("Both"))
        (self.root / "config/stock_icon_pipeline.json").write_text(
            '{"image":{"minimum_resolution":32,"resolution":"4K"}}')
        cloud_upload_started = Event()
        local_waiting = Event()
        cloud_upload_finished = Event()
        calls, endpoints = [], {}
        metadata_calls = []
        fail_metadata = False
        events = []

        def cli(args, _cwd, _stop, on_line):
            self.assertTrue(cloud_upload_started.wait(timeout=5), "Cloud waited for local generation before uploading")
            calls.append(args)
            self.assertEqual((args[args.index("-W") + 1], args[args.index("-H") + 1]), ("4096", "4096"))
            on_line(" |====>| 3/6 - 1.00s/it")
            on_line(" |====>| 6/6 - 1.00s/it")
            Image.new("RGB", (4096, 4096)).save(args[args.index("-o") + 1])
            return 0

        def metadata(**kwargs):
            metadata_calls.append((kwargs["provider"], kwargs["model"]))
            if fail_metadata:
                raise RuntimeError("local metadata unavailable")
            if len(metadata_calls) == 1:
                raise ServerError(503, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})
            return self.metadata(**kwargs)

        def manager(root, commit, stamp, run_dir, **options):
            lane = run_dir.name
            endpoints[lane] = (options["cdp"], options["profile"])
            factory = options.get("pipeline_factory", self.pipeline)
            if lane == "local":
                options["pipeline_factory"] = lambda **kwargs: factory(**kwargs, metadata_generate_text=metadata)
            else:
                options["pipeline_factory"] = self.pipeline

            def upload(*args, **kwargs):
                if lane == "cloud":
                    cloud_upload_started.set()
                    self.assertTrue(local_waiting.wait(timeout=5), "Local did not wait for the cloud upload")
                    self.uploader(*args, **kwargs)
                    cloud_upload_finished.set()
                else:
                    self.assertTrue(cloud_upload_finished.is_set(), "Local upload overlapped the cloud upload")
                    self.uploader(*args, **kwargs)

            return run_manager(root, commit, stamp, run_dir, uploader=upload, **options)

        def run():
            directory = new_run_dir(self.root)

            def emit(event):
                events.append(event)
                if event.get("lane") == "local" and event.get("upload_progress", {}).get("stage") == "waiting":
                    local_waiting.set()

            with (patch("stock_pipeline.manager_lanes.local_command", return_value=(self.root / "sd-cli.exe", ["sd-cli"])),
                  patch("stock_pipeline.manager_lanes.run_sd_cli", side_effect=cli)):
                return run_lanes(self.root, COMMIT, TIME, directory, discover(self.root, TIME), route="both",
                                 emit=emit, should_stop=lambda: False, stop_file=None,
                                 cdp="http://127.0.0.1:9222", profile=None, image_model=None,
                                 metadata_model="gemini-4-hydrogen", metadata_provider=None, temperature=1, top_p=.95,
                                 max_images=None, max_workers=2, manager=manager)

        first = run()
        self.assertEqual(first["status"], "COMPLETE", first)
        self.assertEqual(len(calls), 1)
        self.assertEqual(metadata_calls, [("vertex", "gemini-4-hydrogen"), ("vertex", "gemini-3.8-flash")])
        counts = {(row["operation"], row["provider"], row["model"]): row["calls"] for row in first["model_calls"]}
        self.assertEqual({key[1:]: value for key, value in counts.items() if key[0] == "metadata_generation"}, {
            ("vertex", "gemini-4-hydrogen"): 2, ("vertex", "gemini-3.8-flash"): 1,
        })
        self.assertEqual({key[1]: value for key, value in counts.items() if key[0] == "image_generation"},
                         {"vertex": 1, "local": 1})
        self.assertEqual(endpoints["cloud"], ("http://127.0.0.1:9222", None))
        self.assertEqual(endpoints["local"], endpoints["cloud"])
        ids = [item["asset_id"] for batch in self.uploads for item in batch["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 2)
        local_stages = [e["asset_progress"] for e in events if e.get("lane") == "local" and "asset_progress" in e]
        self.assertIn("metadata", [stage["stage"] for stage in local_stages])
        self.assertIn(3, [stage.get("step") for stage in local_stages])
        resumed = run()
        self.assertEqual(resumed["status"], "COMPLETE")
        self.assertEqual(resumed["model_calls"], [])
        self.assertEqual((len(calls), len(self.calls), len(self.uploads)), (1, 1, 2))
        rows, _ = preview_for_route(self.root, TIME, {}, "both")
        self.assertFalse(any(row["selectable"] for row in rows))
        self.write("retry.json", self.production("RetryLocalMetadata"))
        fail_metadata = True
        partial = run()
        self.assertEqual(partial["lanes"]["cloud"]["status"], "COMPLETE", partial)
        self.assertEqual(partial["lanes"]["local"]["status"], "BLOCKED", partial)
        self.assertEqual(len(calls), 2)
        rows, _ = preview_for_route(self.root, TIME, {}, "both")
        pending = [row for row in rows if row["selectable"]]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["new_images"], 0)
        fail_metadata = False
        self.assertEqual(run()["status"], "COMPLETE")
        self.assertEqual((len(calls), len(self.calls), len(self.uploads)), (2, 2, 4))

    def test_local_image_adapter_still_creates_vertex_metadata_client(self):
        marker = object()
        pipeline = StockPipeline(project_root=self.root, registry=Mock(), image_generate_bytes=Mock())
        with (patch("main.get_google_auth_mode", return_value="adc"),
              patch("main.get_vertex_ai_config", return_value={"project": "test", "location": "global"}),
              patch("main.build_google_client", return_value=marker) as build):
            self.assertIs(pipeline._get_metadata_client("vertex"), marker)
        build.assert_called_once_with(project="test", location="global")

    def test_nano_banana_3_uses_global_vertex_client(self):
        pipeline = StockPipeline(project_root=self.root, registry=Mock(), image_model="gemini-nano-banana-3")
        config = {"project": "test", "location": "us-central1"}
        with (patch("main.get_google_auth_mode", return_value="adc"),
              patch("main.get_vertex_ai_config", return_value=config),
              patch("main.build_google_client", side_effect=[object(), object()]) as build):
            image_client = pipeline._get_image_client()
            self.assertIs(pipeline._get_image_client(), image_client)
            self.assertIsNot(pipeline._get_metadata_client("vertex"), image_client)
        self.assertEqual([invocation.kwargs for invocation in build.call_args_list], [
            {"project": "test", "location": "global"},
            {"project": "test", "location": "us-central1"},
        ])

    def test_parallel_stop_finishes_active_assets_without_starting_another(self):
        queue = self.production("Parallel", two=True)
        queue["assets"].append(dict(queue["assets"][0], theme="Third"))
        self.write("parallel.json", queue)
        simultaneous = Barrier(2, action=lambda: setattr(self, "stop_requested", True), timeout=4)
        generate = self.generate

        def stop_when_both_are_generating(**kwargs):
            simultaneous.wait()
            return generate(**kwargs)

        self.generate = stop_when_both_are_generating
        report = self.run_batch(max_workers=2)
        self.assertEqual(report["status"], "STOPPED", report)
        self.assertEqual((report["generated"], report["completed_assets"]), (2, 2))
        self.assertFalse(self.uploads)

    def test_image_429_stops_queued_assets_and_resume_reuses_active_success(self):
        from google.genai.errors import ClientError

        queue = self.production("RateLimited", two=True)
        queue["assets"][1]["theme"] = "ActivePeer"
        queue["assets"].append(dict(queue["assets"][0], theme="Third"))
        self.write("parallel.json", queue)
        simultaneous = Barrier(2, timeout=4)
        auto_stop = Event()
        attempted = []
        generate = self.generate

        class ProgressEvents(list):
            def append(self, event):
                super().append(event)
                if "stopping after active assets" in event.get("message", ""):
                    auto_stop.set()

        def rate_limited_generation(**kwargs):
            prompt = kwargs["prompt"]
            attempted.append(prompt)
            simultaneous.wait()
            if "RateLimited" in prompt:
                raise ClientError(429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "capacity"}})
            if not auto_stop.wait(timeout=4):
                raise AssertionError("429 did not trigger automatic stop")
            return generate(**kwargs)

        self.events = ProgressEvents()
        self.generate = rate_limited_generation
        pipeline = self.pipeline

        def multi_attempt_pipeline(**kwargs):
            worker = pipeline(**kwargs)
            worker.max_attempts = 4
            worker.retry_initial_wait = 0
            return worker

        self.pipeline = multi_attempt_pipeline
        first = self.run_batch(max_workers=2)
        self.assertEqual(first["status"], "RATE_LIMITED", first)
        self.assertEqual((first["generated"], first["failed_assets"]), (1, 1))
        self.assertEqual(len(attempted), 2)
        self.assertFalse(self.uploads)

        self.generate = generate
        second = self.run_batch(max_workers=2)
        self.assertEqual(second["status"], "COMPLETE", second)
        self.assertEqual(second["generation_started"], 2)
        self.assertEqual(sum("ActivePeer" in prompt for prompt in self.calls), 1)
        self.assertEqual(len(self.uploads[0]["items"]), 3)

    def test_parallel_hydrogen_overload_routes_queued_assets_to_flash(self):
        from google.genai.errors import ServerError

        queue = self.production("Parallel", two=True)
        queue["assets"].append(dict(queue["assets"][0], theme="Third"))
        self.write("parallel.json", queue)
        attempts = []

        def metadata(**kwargs):
            attempts.append((kwargs["theme"], kwargs["provider"], kwargs["model"]))
            if kwargs["model"] == "gemini-4-hydrogen":
                raise ServerError(503, {"error": {"status": "UNAVAILABLE", "message": "High demand"}})
            return json.dumps(sample_model_metadata())

        self.metadata = metadata
        report = self.run_batch(max_workers=2, metadata_model="gemini-4-hydrogen")
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertTrue(any((provider, model) == ("vertex", "gemini-4-hydrogen") for _, provider, model in attempts))
        self.assertEqual([(provider, model) for theme, provider, model in attempts if theme == "Third"],
                         [("vertex", "gemini-3.8-flash")])

    def test_preview_is_read_only_and_only_confirmed_queues_run(self):
        self.write("a.json", self.production("Coffee", two=True))
        self.write("b.json", self.production("Spring"))
        self.write("broken.json", None)
        preview, sources = preview_queues(self.root, TIME)
        self.assertFalse((self.root / "data").exists())
        self.assertFalse(self.calls)
        self.assertEqual([(row["themes"], row["total"], row["status"]) for row in preview], [
            (["Coffee"], 2, "Not started"), (["Spring"], 1, "Not started"), ([], 0, "Invalid"),
        ])
        first = self.run_batch(sources=sources[:1])
        self.assertEqual(first["status"], "COMPLETE", first)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.uploads[0]["items"]), 2)
        preview, _ = preview_queues(self.root, TIME)
        self.assertEqual(preview[0]["status"], "Uploaded draft")
        self.assertEqual(preview[1]["status"], "Not started")

    def test_preview_reports_images_already_generated(self):
        self.write("a.json", self.production("Coffee", two=True))
        self.run_batch(max_images=1)
        preview, _ = preview_queues(self.root, TIME)
        self.assertEqual(preview[0]["status"], "In progress")
        self.assertEqual(preview[0]["new_images"], 1)

    def test_preview_compares_adobe_and_dreamstime_for_the_same_json(self):
        from stock_pipeline.manager_lanes import preview_for_platforms

        self.write("a.json", self.production("Coffee", two=True))
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        with patch("stock_pipeline.managed_dreamstime.upload_dreamstime", side_effect=TimeoutError("wait")):
            self.run_batch(upload_platform="dreamstime", max_images=1)

        for platform, selectable in (("adobe", False), ("dreamstime", True)):
            with self.subTest(platform=platform):
                rows, _ = preview_for_platforms(self.root, TIME, {}, "cloud", upload_platform=platform)
                row = rows[0]
                self.assertEqual(row["selectable"], selectable)
                counts = row["platform_progress"]
                self.assertEqual(
                    {key: tuple(data["cloud"][field] for field in ("generated", "new_images", "uploaded"))
                     for key, data in counts.items()},
                    {"adobe": (2, 0, 2), "dreamstime": (1, 1, 0)},
                )

    def test_preview_keeps_queue_times_for_each_route(self):
        from stock_pipeline.manager_lanes import preview_for_route

        generated = "2026-11-11T23:42:05Z"
        self.write("production.json", self.production("Coffee", timestamp=generated))
        self.write("broken.json", None)

        for route in ("cloud", "local", "both"):
            with self.subTest(route=route):
                rows, _ = preview_for_route(self.root, TIME, {}, route)
                self.assertEqual({row["source_file"]: row["queue_time"] for row in rows}, {
                    "queues/incoming/production.json": generated,
                    "queues/incoming/broken.json": TIME,
                })

    def test_image_overview_counts_selected_assets_as_their_status_changes(self):
        self.write("a.json", self.production("Coffee", two=True))
        self.write("b.json", self.production("Spring"))
        _, sources = preview_queues(self.root, TIME)
        self.run_batch(sources=sources[:1], max_images=1)
        self.assertIn(
            {"total": 2, "pending": 1, "generated": 1, "uploaded": 0, "failed": 0},
            [event["overview"] for event in self.events if "image 1/1 completed" in event.get("message", "")],
        )
        self.events.clear()
        self.run_batch(sources=sources[:1])
        self.assertEqual(self.events[-1]["overview"],
                         {"total": 2, "pending": 0, "generated": 0, "uploaded": 2, "failed": 0})

    def test_worker_waits_for_confirmation_and_rejects_changed_queue(self):
        self.write("a.json", self.production("Coffee"))
        run_dir = new_run_dir(self.root)
        preview_ready = Event()

        def capture(line, **_kwargs):
            event = json.loads(line)
            if "preview" in event:
                preview_ready.set()

        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, "r", encoding="ascii") as read_pipe, os.fdopen(write_fd, "w", encoding="ascii") as write_pipe:
            with (patch.object(stock_batch_manager, "ROOT", self.root),
                  patch.object(stock_batch_manager, "git_sync", return_value=(COMMIT, TIME)),
                  patch.object(stock_batch_manager, "verify_reviewed_checkout"),
                  patch.object(stock_batch_manager.sys, "stdin", read_pipe),
                  patch.object(stock_batch_manager, "print", side_effect=capture, create=True),
                  patch("stock_pipeline.batch_manager.run_manager") as production_run,
                  ThreadPoolExecutor(max_workers=1) as pool):
                future = pool.submit(stock_batch_manager.worker, run_dir, None, None)
                try:
                    self.assertTrue(preview_ready.wait(timeout=10))
                    production_run.assert_not_called()
                    self.write("a.json", self.production("Changed"))
                    write_pipe.write("1\n")
                    write_pipe.flush()
                    self.assertEqual(future.result(timeout=10), 1)
                    production_run.assert_not_called()
                    self.assertIn("changed since preview", (run_dir / "report.json").read_text(encoding="utf-8"))
                finally:
                    write_pipe.close()

    def test_queued_worker_runs_reviewed_selection_for_its_platform(self):
        path = self.write("a.json", self.production("Coffee"))
        self.write("b.json", self.production("Tea"))
        selected = {"cloud": ["queues/incoming/a.json"]}
        payload = {"selected": selected, "source_hashes": {"queues/incoming/a.json": sha256(path.read_bytes()).hexdigest()}}
        for platform in ("adobe", "dreamstime"):
            with self.subTest(platform=platform):
                run_dir = new_run_dir(self.root)
                with (patch.object(stock_batch_manager, "ROOT", self.root),
                      patch.object(stock_batch_manager, "git_sync", return_value=(COMMIT, TIME)),
                      patch.object(stock_batch_manager, "verify_reviewed_checkout"),
                      patch.object(stock_batch_manager, "cdp_connected", return_value=False),
                      patch.object(stock_batch_manager.sys, "stdin", io.StringIO(json.dumps(payload) + "\n")),
                      patch.object(stock_batch_manager, "print", create=True),
                      patch("stock_pipeline.manager_lanes.run_lanes", return_value={"status": "COMPLETE"}) as run):
                    self.assertEqual(stock_batch_manager.worker(run_dir, None, None, upload_platform=platform), 0)
                self.assertEqual(run.call_args.kwargs["selected_by_lane"], {"cloud": set(selected["cloud"])})
                self.assertEqual(run.call_args.kwargs.get("upload_platform", "adobe"), platform)

    def test_queued_worker_refuses_a_json_changed_since_it_was_added(self):
        relative = "queues/incoming/a.json"
        path = self.write("a.json", self.production("Coffee"))
        payload = {"selected": {"cloud": [relative]}, "source_hashes": {relative: sha256(path.read_bytes()).hexdigest()}}
        self.write("a.json", self.production("Tea"))
        run_dir = new_run_dir(self.root)
        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "git_sync", return_value=(COMMIT, TIME)),
              patch.object(stock_batch_manager, "verify_reviewed_checkout"),
              patch.object(stock_batch_manager.sys, "stdin", io.StringIO(json.dumps(payload) + "\n")),
              patch.object(stock_batch_manager, "print", create=True),
              patch("stock_pipeline.manager_lanes.run_lanes") as run):
            self.assertEqual(stock_batch_manager.worker(run_dir, None, None), 1)
        run.assert_not_called()
        self.assertIn("changed since it was added", (run_dir / "report.json").read_text(encoding="utf-8"))

    def test_local_production_can_be_selected_directly_for_the_next_task(self):
        import tkinter as tk

        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available: {exc}")
        window.withdraw()

        def close_window():
            for job in window.tk.call("after", "info"):
                window.tk.call("after", "cancel", job)
            window.destroy()

        self.addCleanup(close_window)

        with patch.object(stock_batch_manager, "ROOT", self.root):
            desktop = stock_batch_manager.Desktop(window)
            container = desktop.model_picker.master.master
            local_button = next((widget for row in container.pack_slaves() for widget in row.winfo_children()
                                 if widget.winfo_class() == "TRadiobutton" and widget.cget("value") == "Local"), None)
            self.assertIsNotNone(local_button, "Local production must have a directly selectable option")
            self.assertLess(container.pack_slaves().index(local_button.master),
                            container.pack_slaves().index(desktop.model_picker.master))

            desktop.offline_test.set(False)
            desktop.run_settings = stock_batch_manager.RunSettings((), "cloud", "Q4", 1, "adobe", False, False, "")
            desktop.active = True
            desktop.run_dir = new_run_dir(self.root)
            desktop.refresh_generation_entries()
            self.assertTrue(local_button.instate(["!disabled"]))
            local_button.invoke()
            self.assertEqual(desktop.generation_route.get(), "Local")
            self.assertEqual(desktop.run_settings.route, "cloud")
            self.assertEqual(set(desktop.progress_panels), {"cloud"})

            desktop.active_run_selection = {"upload_platform": "adobe", "selected": {"cloud": ["a.json"]}}
            desktop.run_commit_time = TIME
            desktop.refresh_generation_entries()
            with patch.object(stock_batch_manager.threading, "Thread"):
                desktop.start()
            settings = desktop.task_draft.settings
            self.assertEqual(settings.route, "local")
            self.assertIn("--local-image-model", settings.args)
            self.assertNotIn("--gflow-pacing", settings.args)

    def test_preview_worker_reports_idle_queue_handoff_without_starting_production(self):
        self.write("a.json", self.production("Coffee"))
        run_dir = new_run_dir(self.root)
        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "git_sync", return_value=(COMMIT, TIME)),
              patch.object(stock_batch_manager.sys, "stdin", io.StringIO("\n")),
              patch.object(stock_batch_manager, "print", create=True) as output,
              patch("stock_pipeline.manager_lanes.run_lanes") as run):
            self.assertEqual(stock_batch_manager.worker(run_dir, None, None), 0)
        run.assert_not_called()
        self.assertTrue(json.loads(output.call_args.args[0]).get("preview_closed"))

    def test_queue_preview_selects_only_ready_jsons_for_each_route(self):
        import tkinter as tk

        from stock_pipeline.manager_lanes import local_sources, preview_for_platforms
        from stock_pipeline.manager_queues import discover, runtime_queue

        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available: {exc}")
        window.withdraw()
        self.addCleanup(window.destroy)

        self.write("cloud-ready.json", self.production("CloudReady"))
        self.write("local-ready.json", self.production("LocalReady"))
        self.write("not-started.json", self.production("NotStarted"))
        self.write("uploaded.json", self.production("Uploaded"))
        sources = {source.path.name: source for source in discover(self.root, TIME)}
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            for source, status in (
                (sources["cloud-ready.json"], "READY_TO_UPLOAD"),
                (local_sources([sources["local-ready.json"]])[0], "READY_TO_UPLOAD"),
                (sources["uploaded.json"], "UPLOADED_DRAFT"),
            ):
                queue = runtime_queue(self.root, registry, source)
                registry.set_status_for_test(queue["assets"][0]["asset_id"], status)
        rows, _ = preview_for_platforms(self.root, TIME, {}, "both")

        def buttons(widget):
            for child in widget.winfo_children():
                if child.winfo_class() == "TButton":
                    yield child.cget("text"), child
                yield from buttons(child)

        desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
        desktop.tk, desktop.window = tk, window
        desktop.pending_preselect_queue = "queues/incoming/not-started.json"
        desktop.send_worker_selection = Mock()
        desktop.record_active_selection = Mock()
        desktop.stage = tk.StringVar(master=window)
        with patch.object(stock_batch_manager, "ROOT", self.root):
            desktop.show_preview({"queues": rows, "lanes": ("cloud", "local"), "max_images": None})

        controls = dict(buttons(desktop.preview_window))
        self.assertIn("Select All Ready to Upload", controls)
        toolbar = controls["未生成"].master
        picker = next(child for child in toolbar.winfo_children() if child.winfo_class() == "TCombobox")
        table_box = next(widget for widget in toolbar.master.winfo_children()
                         if any(child.winfo_class() == "Treeview" for child in widget.winfo_children()))
        table = next(child for child in table_box.winfo_children() if child.winfo_class() == "Treeview")
        window.update()
        picker.set("Uploaded draft")
        picker.event_generate("<<ComboboxSelected>>")
        self.assertEqual({table.set(item, "file") for item in table.get_children()}, {"uploaded.json"})
        controls["未生成"].invoke()
        visible = {table.set(item, "file") for item in table.get_children()}
        self.assertIn("not-started.json", visible)
        controls["全选筛选结果"].invoke()
        cloud_status = {table.set(item, "file"): table.set(item, "cloud") for item in table.get_children()}
        local_status = {table.set(item, "file"): table.set(item, "local") for item in table.get_children()}
        self.assertFalse(cloud_status["cloud-ready.json"].startswith("☑"))
        self.assertTrue(local_status["cloud-ready.json"].startswith("☑"))
        self.assertFalse(local_status["local-ready.json"].startswith("☑"))
        controls["Select All Ready to Upload"].invoke()
        self.assertEqual({table.set(item, "file") for item in table.get_children()},
                         {"cloud-ready.json", "local-ready.json"})
        desktop.send_worker_selection.assert_not_called()
        controls["Start Selected"].invoke()
        desktop.send_worker_selection.assert_called_once_with({
            "cloud": ["queues/incoming/cloud-ready.json"],
            "local": ["queues/incoming/local-ready.json"],
        })

    def test_add_from_idle_preview_starts_first_task_after_worker_exits(self):
        import tkinter as tk
        from stock_pipeline.manager_lanes import preview_for_platforms

        path = self.write("a.json", self.production("Coffee"))
        relative = "queues/incoming/a.json"
        rows, _ = preview_for_platforms(self.root, TIME, {}, "cloud")
        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available: {exc}")
        window.withdraw()

        def close_window():
            for job in window.tk.call("after", "info"):
                window.tk.call("after", "cancel", job)
            window.destroy()

        self.addCleanup(close_window)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        with patch.object(stock_batch_manager, "ROOT", self.root):
            desktop = stock_batch_manager.Desktop(window)
            desktop.active = True
            desktop.run_dir = new_run_dir(self.root)
            desktop.run_settings = stock_batch_manager.RunSettings((), "cloud", "Q4", 1, "adobe", False, False, "")
            desktop.pending_preselect_queue = relative
            desktop.worker_input = io.StringIO()
            desktop.launch_worker = Mock(return_value=True)
            desktop.show_preview({"queues": rows, "lanes": ("cloud",), "max_images": None})
            add = next(widget for widget in descendants(desktop.preview_window)
                       if widget.winfo_class() == "TButton" and widget.cget("text") == "Add to Run Queue")

            add.invoke()
            self.assertEqual(desktop.worker_input.getvalue(), "\n")
            self.assertEqual(len(desktop.tasks), 1)
            desktop.launch_worker.assert_not_called()
            desktop.events.put({"preview_closed": True})
            desktop.events.put({"exit": 0})
            desktop.poll()

            desktop.launch_worker.assert_called_once_with(desktop.run_settings)
            self.assertIs(desktop.running_task, desktop.tasks[0])
            self.assertEqual(desktop.running_task.selected, {"cloud": [relative]})
            self.assertEqual(desktop.running_task.source_hashes, {relative: sha256(path.read_bytes()).hexdigest()})

    def test_task_queue_advances_only_after_a_completed_worker(self):
        for status, code, stop, advance in (("COMPLETE", 0, False, True), ("LIMIT_REACHED", 0, False, True),
                                             ("FAILED", 1, False, False), ("STOPPED", 0, True, False),
                                             (None, 0, False, False), ("COMPLETE", 0, True, False)):
            with self.subTest(status=status, code=code, stop=stop):
                desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
                adobe, dreamstime = object(), object()
                desktop.tasks = deque((adobe, dreamstime))
                desktop.running_task = adobe
                desktop.follow_manual_run = False
                desktop.task_draft = None
                desktop.closing = False
                desktop.run_dir = new_run_dir(self.root)
                if stop:
                    (desktop.run_dir / "stop.request").touch()
                desktop.start_task_queue = Mock()
                desktop.refresh_task_queue = Mock()
                desktop.append = Mock()
                desktop.finish_queued_task(status, code)
                self.assertIsNone(desktop.running_task)
                self.assertEqual(list(desktop.tasks), [dreamstime] if status in {"COMPLETE", "LIMIT_REACHED"}
                                 else [adobe, dreamstime])
                self.assertEqual(desktop.start_task_queue.call_count, int(advance))

    def test_appending_during_a_manual_run_keeps_worker_and_starts_next_after_success(self):
        desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
        desktop.tasks = deque()
        desktop.running_task = None
        desktop.follow_manual_run = False
        desktop.task_draft = None
        desktop.active = True
        desktop.closing = False
        desktop.run_dir = new_run_dir(self.root)
        desktop.start_task_queue = Mock()
        desktop.refresh_start_button = Mock()
        desktop.refresh_task_queue = Mock()
        desktop.append = Mock()
        settings = stock_batch_manager.RunSettings((), "cloud", "Q4", 1, "dreamstime", False, False, "3")
        selected = {"cloud": ["queues/incoming/a.json"]}
        hashes = {"queues/incoming/a.json": "reviewed hash"}

        desktop.enqueue_task(stock_batch_manager.QueuedTask(settings, selected, hashes), follow_active=True)

        self.assertEqual(desktop.tasks[0].settings.upload_platform, "dreamstime")
        desktop.start_task_queue.assert_not_called()
        desktop.active = False
        desktop.finish_queued_task("COMPLETE", 0)
        desktop.start_task_queue.assert_called_once_with()

    def test_adding_after_worker_exits_with_preview_open_respects_its_outcome(self):
        for status, exit_code, stopping, should_start in (
            ("COMPLETE", 0, False, True), ("FAILED", 1, False, False), ("COMPLETE", 0, True, False),
        ):
            with self.subTest(status=status, stopping=stopping):
                desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
                settings = stock_batch_manager.RunSettings((), "cloud", "Q4", 1, "dreamstime", False, False, "")
                desktop.tasks = deque()
                desktop.running_task = None
                desktop.follow_manual_run = False
                desktop.task_draft = stock_batch_manager.TaskDraft(settings)
                desktop.active = desktop.closing = False
                desktop.run_dir = new_run_dir(self.root)
                if stopping:
                    (desktop.run_dir / "stop.request").touch()
                desktop.start_task_queue = Mock()
                desktop.refresh_task_queue = Mock()
                desktop.append = Mock()

                desktop.finish_queued_task(status, exit_code)
                desktop.start_task_queue.assert_not_called()
                desktop.enqueue_task(stock_batch_manager.QueuedTask(settings, {"cloud": ["a.json"]}, {"a.json": "hash"}),
                                     follow_active=desktop.task_draft.auto_start)

                self.assertEqual(len(desktop.tasks), 1)
                self.assertEqual(desktop.start_task_queue.call_count, int(should_start))

    def test_append_preview_reads_while_production_holds_the_manager_lock(self):
        from stock_pipeline.manager_runtime import manager_lock

        self.write("a.json", self.production("Coffee"))
        desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
        desktop.events = stock_batch_manager.queue.Queue()
        settings = stock_batch_manager.RunSettings((), "cloud", "Q4", 1, "dreamstime", False, False, "3")
        draft = stock_batch_manager.TaskDraft(settings)
        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "git_sync") as sync,
              manager_lock(self.root / "output/stock_manager/manager.lock")):
            desktop.read_appended_task_preview(draft, TIME)
        sync.assert_not_called()
        event = desktop.events.get_nowait()
        self.assertIs(event["task_draft"], draft)
        preview = event["task_preview"]
        self.assertEqual(preview["upload_platform"], "dreamstime")
        self.assertEqual(preview["max_images"], 3)
        self.assertEqual(preview["queues"][0]["source_file"], "queues/incoming/a.json")
        self.assertFalse((self.root / "data").exists())

    def test_local_preparation_uses_current_checkout_while_cloud_holds_lock(self):
        from stock_pipeline.manager_lanes import run_lanes
        from stock_pipeline.manager_runtime import manager_lock

        self.write("a.json", self.production("Coffee"))
        run_dir = new_run_dir(self.root)
        selection = {"local": ["queues/incoming/a.json"]}
        manager = Mock(return_value={"status": "PREPARED"})

        def run_local(*args, **kwargs):
            with self.assertRaises(stock_batch_manager.ManagerBusyError):
                with manager_lock(self.root / stock_batch_manager.LOCAL_PRODUCTION_LOCK):
                    self.fail("Local production lock was not held")
            return run_lanes(*args, **kwargs, manager=manager)

        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "subprocess") as git,
              patch.object(stock_batch_manager, "verify_reviewed_checkout") as verify,
              patch.object(stock_batch_manager, "git_sync") as sync,
              patch.object(stock_batch_manager.sys, "stdin", io.StringIO(json.dumps(selection) + "\n")),
              patch.object(stock_batch_manager, "print", create=True),
              patch("stock_pipeline.manager_lanes.run_lanes", side_effect=run_local),
              manager_lock(self.root / "output/stock_manager/manager.lock")):
            git.check_output.return_value = f"{COMMIT}\n{TIME}\n"
            self.assertEqual(stock_batch_manager.worker(run_dir, None, None, generation_route="local",
                                                        prepare_only=True), 0)
        sync.assert_not_called()
        self.assertEqual(verify.call_count, 2)
        self.assertTrue(manager.call_args.kwargs["prepare_only"])
        self.assertIsNone(manager.call_args.kwargs["cdp"])
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "PREPARED")

    def test_preparation_keeps_production_assets_and_never_uploads(self):
        self.write("a.json", self.production("Coffee"))
        self.assertEqual(self.run_batch(prepare_only=True)["status"], "PREPARED")
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.uploads)
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.uploads), 1)

    def test_dreamstime_preparation_does_not_contact_upload_service(self):
        self.write("a.json", self.production("Coffee"))
        with patch("stock_pipeline.managed_dreamstime.upload_dreamstime") as upload:
            report = self.run_batch(prepare_only=True, upload_platform="dreamstime")
        self.assertEqual(report["status"], "PREPARED")
        self.assertEqual((report["generated"], report["prepared"], report["uploaded"]), (1, 1, 0))
        upload.assert_not_called()

    def test_queued_worker_reports_when_a_task_reaches_its_image_limit(self):
        from stock_pipeline.manager_lanes import run_lanes

        relative = "queues/incoming/a.json"
        path = self.write("a.json", self.production("Coffee", two=True))
        payload = {"selected": {"cloud": [relative]}, "source_hashes": {relative: sha256(path.read_bytes()).hexdigest()}}
        run_dir = new_run_dir(self.root)

        def run(*args, **kwargs):
            return run_lanes(*args, **kwargs, manager=lambda *_args, **_kwargs: {"status": "LIMIT_REACHED"})

        with (patch.object(stock_batch_manager, "ROOT", self.root),
              patch.object(stock_batch_manager, "git_sync", return_value=(COMMIT, TIME)),
              patch.object(stock_batch_manager, "verify_reviewed_checkout"),
              patch.object(stock_batch_manager.sys, "stdin", io.StringIO(json.dumps(payload) + "\n")),
              patch.object(stock_batch_manager, "print", create=True),
              patch("stock_pipeline.manager_lanes.run_lanes", side_effect=run)):
            self.assertEqual(stock_batch_manager.worker(run_dir, None, None, max_images=1), 0)
        self.assertEqual(json.loads((run_dir / "report.json").read_text(encoding="utf-8"))["status"], "LIMIT_REACHED")

    def test_queue_check_waits_for_clean_worktree_then_opens_a_fresh_preview(self):
        self.write("a.json", self.production("Coffee"))
        run_dir = new_run_dir(self.root)
        output = io.StringIO()
        locked = stock_batch_manager.manager_lock

        def wait(_seconds):
            with locked(self.root / "output/stock_manager/manager.lock"):
                pass

        with (
            patch.object(stock_batch_manager, "ROOT", self.root),
            patch.object(stock_batch_manager, "git_sync", side_effect=[
                stock_batch_manager.GitWorktreeDirty("dirty"), (COMMIT, TIME),
            ]) as sync,
            patch.object(stock_batch_manager.time, "sleep", side_effect=wait) as sleep,
            patch.object(stock_batch_manager.sys, "stdin", io.StringIO()),
            patch("sys.stdout", output),
            patch("stock_pipeline.manager_lanes.run_lanes") as production,
        ):
            self.assertEqual(stock_batch_manager.worker(run_dir, None, None), 0)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([event["waiting_for_git"] for event in events if "waiting_for_git" in event], [True, False])
        previews = [event["preview"] for event in events if "preview" in event]
        self.assertEqual(len(previews), 1)
        self.assertEqual(previews[0]["queues"][0]["source_file"], "queues/incoming/a.json")
        self.assertEqual((sync.call_count, sleep.call_count), (2, 5))
        production.assert_not_called()

    def test_queue_check_can_be_canceled_while_worktree_is_dirty(self):
        run_dir = new_run_dir(self.root)
        output = io.StringIO()
        with (
            patch.object(stock_batch_manager, "ROOT", self.root),
            patch.object(stock_batch_manager, "git_sync", side_effect=stock_batch_manager.GitWorktreeDirty("dirty")) as sync,
            patch.object(stock_batch_manager.time, "sleep", side_effect=lambda _: (run_dir / "stop.request").touch()),
            patch("sys.stdout", output),
        ):
            self.assertEqual(stock_batch_manager.worker(run_dir, None, None), 0)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertFalse(any("preview" in event for event in events))
        self.assertEqual(events[-1]["phase"], "Queue check canceled")
        sync.assert_called_once()

    def test_both_preview_confirms_exact_queues_per_lane(self):
        from stock_pipeline.manager_lanes import run_lanes

        for name in ("a", "b", "c"):
            self.write(f"{name}.json", self.production(name))
        payload = {"cloud": [f"queues/incoming/{name}.json" for name in ("a", "b", "c")],
                   "local": ["queues/incoming/b.json"]}
        calls = {}

        def manager(_root, _commit, _time, lane_dir, **options):
            calls[lane_dir.name] = [source.source_file for source in options["sources"]]
            return {"status": "COMPLETE"}

        def run(root, sha, stamp, run_dir, **options):
            return run_lanes(root, sha, stamp, run_dir, manager=manager, **options)

        for selection in (payload, {**payload, "local": []}):
            calls.clear()
            directory = new_run_dir(self.root)
            with (patch.object(stock_batch_manager, "ROOT", self.root),
                  patch.object(stock_batch_manager, "git_sync", return_value=(COMMIT, TIME)),
                  patch.object(stock_batch_manager, "verify_reviewed_checkout"),
                  patch.object(stock_batch_manager.sys, "stdin", io.StringIO(json.dumps(selection) + "\n")),
                  patch.object(stock_batch_manager, "print", create=True),
                  patch("stock_pipeline.manager_lanes.run_lanes", side_effect=run)):
                self.assertEqual(stock_batch_manager.worker(directory, None, None, generation_route="both"), 0)
            self.assertEqual(calls, {lane: paths for lane, paths in selection.items() if paths})

    def test_failed_generation_consumes_one_slot_and_defers_the_next_asset(self):
        self.write("a.json", self.production("Timeout", two=True))
        self.failure = "Timeout"
        first = self.run_batch(max_images=1)
        self.assertEqual(first["status"], "BLOCKED", first)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(first["failed_assets"], 1)
        self.assertEqual(first["generation_deferred"], 1)
        self.assertFalse(self.uploads)

    def test_baseline_skips_old_files_but_not_new_or_changed_inputs(self):
        from stock_pipeline.manager_queues import discover

        old = self.write("old.json", self.production("Old"))
        self.write(Path(TEST_QUEUE).name, self.production("Test"))
        self.assertEqual(snapshot_baseline(self.root), 1)
        self.write("new.json", self.production("New"))
        records = {s.path.name: s for s in discover(self.root, TIME)}
        self.assertTrue(records[old.name].baseline)
        self.assertFalse(records["new.json"].baseline)
        self.assertFalse(records[Path(TEST_QUEUE).name].baseline)
        self.write(old.name, self.production("Changed"))
        self.assertFalse(next(s for s in discover(self.root, TIME) if s.path == old).baseline)
        with self.assertRaises(FileExistsError):
            snapshot_baseline(self.root)

    def test_dreamstime_backfills_only_baseline_queues_with_verified_adobe_assets(self):
        from stock_pipeline.manager_lanes import preview_for_route

        uploaded = self.write("old-uploaded.json", self.production("OldUploaded", two=True))
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        uploaded_id, pending_id = (item["asset_id"] for item in self.uploads[0]["items"])
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            registry.set_status_for_test(pending_id, "READY_TO_UPLOAD")
        self.write("old-unstarted.json", self.production("OldUnstarted"))
        self.write(Path(TEST_QUEUE).name, self.production("Test"))
        self.assertEqual(snapshot_baseline(self.root), 2)

        rows, sources = preview_for_route(self.root, TIME, {}, "both", upload_platform="dreamstime")
        by_name = {Path(row["source_file"]).name: row for row in rows}
        saved = by_name[uploaded.name]
        self.assertEqual(saved["lanes"]["cloud"]["status"], "Generate new")
        self.assertTrue(saved["lanes"]["cloud"]["selectable"])
        self.assertTrue(saved["lanes"]["cloud"]["backfill"])
        self.assertEqual(saved["lanes"]["cloud"]["new_images"], 1)
        self.assertEqual(saved["lanes"]["cloud"]["total"], 1)
        self.assertFalse(saved["lanes"]["local"]["selectable"])
        self.assertFalse(by_name["old-unstarted.json"]["selectable"])
        adobe_history = next(row for row in preview_queues(self.root, TIME)[0]
                             if Path(row["source_file"]).name == uploaded.name)
        self.assertFalse(adobe_history["selectable"])
        self.assertEqual((adobe_history["status"], adobe_history["generated"], adobe_history["uploaded"]),
                         ("Previously handled", 2, 1))

        source = next(source for source in sources if source.path == uploaded)
        confirmed = set()

        def upload_new(_root, _run_dir, assets, **_options):
            self.assertTrue(set(assets).isdisjoint({uploaded_id, pending_id}))
            confirmed.update(assets)

        with (
            patch("stock_pipeline.managed_dreamstime.upload_dreamstime", side_effect=upload_new) as upload,
            patch("stock_pipeline.managed_dreamstime.uploaded_assets", side_effect=lambda _: confirmed.copy()),
        ):
            result = self.run_batch(sources=[source], upload_platform="dreamstime")
            resumed = self.run_batch(sources=[source], upload_platform="dreamstime")
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(result["generated"], 1)
        self.assertEqual(result["uploaded"], 1)
        self.assertEqual(resumed["status"], "NO_WORK", resumed)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len(self.uploads), 1)
        upload.assert_called_once()

    def test_adobe_script_batch_uploads_only_existing_pending_assets(self):
        from stock_pipeline.manager_lanes import preview_for_route

        self.write("two.json", self.production("ScriptAdobe", two=True))
        self.run_batch(skip_upload=True)
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            first, second = [row["asset_id"] for row in registry.list_assets("READY_TO_UPLOAD")]
            registry.set_status_for_test(first, "UPLOADED_DRAFT")
        self.calls.clear()
        batch = self.root / "output/adobe_batches/BATCH_20261218_adobe_script"
        batch.mkdir()
        (batch / "batch_manifest.json").write_text(json.dumps({"asset_ids": [first, second]}))
        rows, sources = preview_for_route(self.root, TIME, {}, "both")
        row, = rows
        source, = sources
        self.assertEqual((row["status"], row["total"], row["new_images"]), ("Ready to upload", 1, 0))
        self.assertTrue(row["lanes"]["cloud"]["selectable"])
        self.assertFalse(row["lanes"]["local"]["selectable"])
        result = self.run_batch(sources=[source])
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(self.calls, [])
        self.assertEqual([item["asset_id"] for item in self.uploads[-1]["items"]], [second])
        self.assertFalse(any(row["upload_only"] for row in preview_queues(self.root, TIME)[0]))

    def test_dreamstime_saved_script_assets_are_selectable_without_generation(self):
        from stock_pipeline.manager_lanes import preview_for_route
        from tools.prepare_dreamstime_csv import METADATA_FILENAME

        queue = self.production("Script", unnumbered=False, two=True)
        queue["run_id"] = "TF_DREAMSTIME_SCRIPT"
        first, second = (item["asset_id"] for item in queue["assets"])
        asset_dir = self.root / "output" / "assets" / first
        asset_dir.mkdir(parents=True)
        image = asset_dir / "original.png"
        Image.new("RGB", (32, 32)).save(image)
        metadata = asset_dir / METADATA_FILENAME
        metadata.write_text(self.metadata(platform="Dreamstime"), encoding="utf-8")
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            registry.register_queue(queue)
            registry.set_status_for_test(first, "READY_TO_STAGE")
            registry.update_asset(first, image_path=str(image), generated_at=TIME)
        rows, sources = preview_for_route(self.root, TIME, {}, "both", upload_platform="dreamstime")
        row, = rows
        source, = sources
        self.assertEqual((row["status"], row["total"], row["new_images"]), ("Ready to upload", 1, 0))
        self.assertTrue(row["lanes"]["cloud"]["selectable"])
        self.assertFalse(row["lanes"]["local"]["selectable"])
        metadata.rename(metadata.with_suffix(".saved"))
        with patch("stock_pipeline.managed_dreamstime.upload_dreamstime") as blocked_upload:
            blocked = self.run_batch(sources=[source], upload_platform="dreamstime")
        blocked_upload.assert_not_called()
        self.assertEqual(blocked["generated"], 0)
        self.assertIn("no longer ready", blocked["queues"][0]["last_error"])
        metadata.with_suffix(".saved").rename(metadata)
        confirmed = set()

        def upload(_root, _run, assets, **_kwargs):
            self.assertEqual(set(assets), {first})
            confirmed.update(assets)

        with (patch("stock_pipeline.managed_dreamstime.upload_dreamstime", side_effect=upload) as uploader,
              patch("stock_pipeline.managed_dreamstime.uploaded_assets", side_effect=lambda _: confirmed.copy())):
            report = self.run_batch(sources=[source], upload_platform="dreamstime")
            self.assertEqual(report["uploaded"], 1, report)
            self.assertEqual(preview_queues(self.root, TIME, upload_platform="dreamstime")[0], [])
        uploader.assert_called_once()
        self.assertEqual(self.calls, [])
        with Registry(self.root / "data/stock_pipeline.sqlite", read_only=True) as registry:
            self.assertEqual(registry.get_asset(second)["status"], "QUEUED")
            self.assertEqual(len(registry.list_assets()), 2)

    def test_dreamstime_both_lanes_allocate_ids_separate_from_adobe(self):
        from stock_pipeline.manager_lanes import preview_for_route, run_lanes

        self.write("one.json", self.production("One"))
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        adobe_id = self.uploads[0]["items"][0]["asset_id"]
        rows, sources = preview_for_route(self.root, TIME, {}, "both", upload_platform="dreamstime")
        self.assertEqual([rows[0]["lanes"][lane]["new_images"] for lane in ("cloud", "local")], [1, 1])
        planned_runs = {}

        def manager(_root, _commit, _time, lane_dir, **options):
            self.assertEqual(options["upload_platform"], "dreamstime")
            source, = options["sources"]
            planned_runs[lane_dir.name] = source.run_id
            return {"status": "COMPLETE"}

        result = run_lanes(self.root, COMMIT, TIME, new_run_dir(self.root), sources, route="both",
                           emit=lambda _: None, should_stop=lambda: False, stop_file=None,
                           cdp=None, profile=None, image_model=None, metadata_model=None, metadata_provider=None,
                           temperature=1.0, top_p=0.95, max_images=None, max_workers=1,
                           upload_platform="dreamstime", manager=manager)
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(len(set(planned_runs.values())), 2)
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            by_run = {row["run_id"]: row["asset_id"] for row in registry.list_assets()}
        self.assertEqual(len({adobe_id, *(by_run[run_id] for run_id in planned_runs.values())}), 3)

    def test_offline_test_checks_only_r02_without_production_state(self):
        source = self.write(Path(TEST_QUEUE).name, self.production("Test", two=True))
        (self.incoming / "broken.json").write_text("{")
        before = source.read_bytes()
        run_dir = new_run_dir(self.root)
        report = validate_test_queue(self.root, run_dir)
        self.assertEqual((report["status"], report["scanned"], report["total_assets"],
                          report["generated"], report["uploaded"]), ("TEST_PASSED", 1, 2, 0, 0))
        self.assertEqual(source.read_bytes(), before)
        self.assertFalse((self.root / "data").exists())
        self.assertFalse((self.root / "output/assets").exists())

    def test_offline_worker_simulates_selected_parallel_layout(self):
        self.write(Path(TEST_QUEUE).name, self.production("Test"))
        for workers in (1, 2, 3):
            with self.subTest(workers=workers):
                output = io.StringIO()
                run_dir = new_run_dir(self.root)
                with (patch.object(stock_batch_manager, "ROOT", self.root),
                      patch.object(stock_batch_manager.time, "sleep"),
                      patch.object(stock_batch_manager, "git_sync") as git_sync_mock,
                      patch("stock_pipeline.batch_manager.run_manager") as production_worker,
                      patch("sys.stdout", output)):
                    result = stock_batch_manager.worker(run_dir, None, None, offline_test=True, max_workers=workers)
                self.assertEqual(result, 0)
                git_sync_mock.assert_not_called()
                production_worker.assert_not_called()
                events = [json.loads(line) for line in output.getvalue().splitlines()]
                active, peak = {}, 0
                for event in events:
                    if "asset_progress" not in event:
                        continue
                    progress = event["asset_progress"]
                    aid, stage = progress["asset_id"], progress["stage"]
                    if stage == "preparing":
                        self.assertEqual(progress["total"], workers)
                        active[aid] = []
                        peak = max(peak, len(active))
                    active[aid].append(stage)
                    if stage == "simulated_ready":
                        self.assertEqual(active.pop(aid), ["preparing", "image", "qc", "metadata",
                                                          "metadata_check", "simulated_ready"])
                self.assertEqual(peak, workers)
                self.assertFalse(active)
                upload_events = [event["upload_progress"] for event in events if "upload_progress" in event]
                self.assertGreater(next(i for i, event in enumerate(events) if "upload_progress" in event),
                                   max(i for i, event in enumerate(events) if "asset_progress" in event))
                self.assertTrue(all(event["simulated"] for event in upload_events))
                self.assertEqual(upload_events[-1], {"stage": "complete", "detail": "", "done": workers,
                                                     "total": workers, "simulated": True})
                report = events[-1]["report"]
                self.assertEqual((report["status"], report["total_assets"], report["generated"], report["uploaded"]),
                                 ("TEST_PASSED", 1, 0, 0))
        self.assertFalse((self.root / "data").exists())
        self.assertFalse((self.root / "output/assets").exists())

    def test_offline_dreamstime_pauses_with_a_sound_and_resumes_when_history_returns(self):
        from stock_pipeline import managed_dreamstime

        self.write(Path(TEST_QUEUE).name, self.production("Test"))
        output = io.StringIO()
        run_dir = new_run_dir(self.root)
        with (
            patch.object(stock_batch_manager, "ROOT", self.root),
            patch.object(stock_batch_manager.time, "sleep") as sleep,
            patch.object(managed_dreamstime, "read_history") as real_history,
            patch.object(managed_dreamstime, "dreamstime_ftp") as ftp,
            patch.object(stock_batch_manager, "git_sync") as sync,
            patch("sys.stdout", output),
        ):
            status = stock_batch_manager.worker(run_dir, None, None, offline_test=True, upload_platform="dreamstime")
        self.assertEqual(status, 0)
        real_history.assert_not_called()
        ftp.assert_not_called()
        sync.assert_not_called()
        self.assertEqual(sleep.call_args_list.count(call(1)), 6)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(events[-1]["report"]["status"], "TEST_PASSED")
        self.assertEqual(events[-1]["report"]["uploaded"], 0)
        upload = [event["upload_progress"] for event in events if "upload_progress" in event]
        stages = [entry["stage"] for entry in upload]
        self.assertEqual(stages, ["dreamstime_history", "dreamstime_jpeg", "dreamstime_verification",
                                  "dreamstime_verification_complete", "dreamstime_metadata", "dreamstime_csv",
                                  "dreamstime_complete"])
        self.assertTrue(all(entry["simulated"] for entry in upload))
        self.assertFalse((self.root / "data").exists())

        desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
        desktop.events = stock_batch_manager.queue.Queue()
        desktop.window, desktop.tk = Mock(), Mock()
        desktop.progress_panels = {}
        desktop.generation_route = Mock()
        desktop.git_status, desktop.browser_status, desktop.stage = Mock(), Mock(), Mock()
        desktop.local_run = desktop.closing = False
        desktop.verification_window = None
        winsound = Mock(MB_ICONEXCLAMATION=48)
        with (
            patch.dict(sys.modules, {"winsound": winsound}),
            patch("tkinter.ttk.Frame"), patch("tkinter.ttk.Label"), patch("tkinter.ttk.Button"),
        ):
            desktop.events.put({"upload_progress": upload[2]})
            desktop.poll()
            alert = desktop.verification_window
            self.assertIsNotNone(alert)
            winsound.MessageBeep.assert_called_once_with(48)
            desktop.events.put({"upload_progress": upload[3]})
            desktop.poll()
            alert.destroy.assert_called_once()
            self.assertIsNone(desktop.verification_window)

    def test_production_finder_order_combined_batch_and_idempotency(self):
        production = self.write("b.json", self.production("Production", "2026-11-11T09:00:00+08:00"))
        duplicate = self.write("c.json", json.loads(production.read_text()))
        self.write("finder/20261112_a.json", [candidate("C1", theme="Finder Alpha")])
        self.write("finder/20261112_b.json", [candidate("C2", theme="Finder Beta")])
        # A reserved legacy production file must not be reused by either allocator.
        reserved = self.root / "queues/production"
        reserved.mkdir()
        (reserved / "reserved.json").write_text(json.dumps(self.production("Reserved", unnumbered=False, asset_id="AST000500")))
        original = production.read_bytes()
        first = self.run_batch()
        self.assertEqual(first["status"], "COMPLETE", first)
        self.assertEqual((first["scanned"], first["new_queues"], first["generated"], first["uploaded"]), (4, 3, 3, 3))
        self.assertEqual(len(self.uploads), 1)
        items = self.uploads[0]["items"]
        self.assertTrue(all(int(a["asset_id"][3:]) > 500 for a in items))
        self.assertEqual(len({a["run_id"] for a in items}), 3)
        self.assertTrue(all(a["source_commit_sha"] == COMMIT for a in items))
        self.assertIn("Production", self.calls[0])
        self.assertEqual(production.read_bytes(), original)
        self.assertEqual(duplicate.read_bytes(), original)
        self.assertEqual(len(list((self.root / "work_io/topic_finder/runtime_queues").glob("*.json"))), 3)
        self.assertEqual(json.loads((self.report_dir / "report.json").read_text())["uploaded"], 3)
        self.assertTrue((self.report_dir / "report.md").exists())
        second = self.run_batch()
        self.assertEqual(second["status"], "NO_WORK", second)
        self.assertEqual((second["already_uploaded"], len(self.calls), len(self.uploads)), (3, 3, 1))

    def test_partial_save_then_retry_upload_only_missing(self):
        self.write("one.json", self.production("Two", two=True))
        self.partial_upload = True
        first = self.run_batch()
        self.assertEqual(first["status"], "UPLOAD_INCOMPLETE", first)
        self.assertEqual(first["uploaded"], 1)
        progress = [event["upload_progress"] for event in self.events if "upload_progress" in event]
        self.assertEqual([(step["stage"], step["done"], step["total"]) for step in progress],
                         [("browser", 0, 2), ("draft_saved", 1, 2), ("finalizing", 1, 2), ("incomplete", 1, 2)])
        self.assertEqual(self.events[-1]["overview"],
                         {"total": 2, "pending": 0, "generated": 1, "uploaded": 1, "failed": 0})
        self.partial_upload = False
        self.events.clear()
        second = self.run_batch()
        self.assertEqual(second["status"], "COMPLETE", second)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.uploads[1]["items"]), 1)
        self.assertEqual(second["already_uploaded"], 1)
        progress = [event["upload_progress"] for event in self.events if "upload_progress" in event]
        self.assertEqual((progress[-1]["stage"], progress[-1]["done"], progress[-1]["total"]), ("complete", 1, 1))

    def test_legacy_finder_reuses_original_run_and_example_does_not_claim_ids(self):
        from stock_pipeline.candidate_conversion import convert_candidates

        source = self.write("finder_20261112.json", [candidate("LEGACY")])
        db = self.root / "data/stock_pipeline.sqlite"
        previous = convert_candidates(source, db)
        asset_id = previous["assets"][0]["asset_id"]
        self.write("template.example.json", self.production("Template", unnumbered=False, asset_id=asset_id))
        with Registry(db) as registry:
            self.pipeline(project_root=self.root, registry=registry, minimum_resolution=32).run_queue(previous)
        result = self.run_batch()
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(result["generated"], 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result["skipped_queues"], 1)
        self.assertEqual(self.uploads[0]["items"][0]["asset_id"], asset_id)
        self.assertEqual(self.uploads[0]["items"][0]["run_id"], previous["run_id"])

    def test_exit_success_without_receipt_does_not_mark_uploaded(self):
        self.write("one.json", self.production("One"))
        self.incomplete_without_error = True
        result = self.run_batch()
        self.assertEqual(result["status"], "UPLOAD_INCOMPLETE", result)
        self.assertEqual(result["uploaded"], 0)
        with Registry(self.root / "data/stock_pipeline.sqlite") as registry:
            self.assertEqual(registry.list_assets()[0]["status"], "READY_TO_UPLOAD")

    def test_adobe_batch_retries_a_windows_access_denied_during_staging(self):
        self.write("one.json", self.production("One"))
        rename = Path.rename
        attempts = []

        def rename_with_file_lock(source, target):
            if source.name.startswith(".BATCH_COMBINED_"):
                attempts.append(source)
                if len(attempts) == 1:
                    self.assertTrue((source / "batch_manifest.json").is_file())
                    self.assertFalse(target.exists())
                    self.assertFalse(self.uploads)
                    error = PermissionError("Access is denied")
                    error.winerror = 5
                    raise error
            return rename(source, target)

        with (patch.object(Path, "rename", rename_with_file_lock),
              patch("stock_pipeline.managed_adobe.sleep") as wait):
            result = self.run_batch()

        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(len(attempts), 2)
        wait.assert_called_once()
        self.assertEqual(len(self.uploads), 1)
        self.assertEqual(result["uploaded"], 1)

    def test_database_failure_after_browser_receipt_is_recovered_without_reupload(self):
        from unittest.mock import patch
        from stock_pipeline.managed_adobe import reconcile_receipts

        self.write("one.json", self.production("One"))
        real_reconcile = reconcile_receipts

        def fail_after_upload(registry, batch, receipt_dir):
            if self.uploads:
                raise OSError("mock registry write failure")
            return real_reconcile(registry, batch, receipt_dir)

        with patch("stock_pipeline.batch_manager.reconcile_receipts", side_effect=fail_after_upload):
            self.assertEqual(self.run_batch()["status"], "FAILED")
        second = self.run_batch()
        self.assertEqual(second["status"], "COMPLETE", second)
        self.assertEqual(second["already_uploaded"], 1)
        self.assertEqual(len(self.uploads), 1)

    def test_qc_or_timeout_blocks_upload_but_other_queue_completes(self):
        self.write("q1.json", self.production("BadQC"))
        self.write("q2.json", self.production("Good"))
        self.failure = "BadQC"
        result = self.run_batch()
        self.assertEqual(result["status"], "BLOCKED", result)
        self.assertEqual(result["failed_assets"], 1)
        self.assertEqual(self.events[-1]["overview"],
                         {"total": 2, "pending": 0, "generated": 1, "uploaded": 0, "failed": 1})
        self.assertEqual(result["prepared"], 1)
        self.assertEqual(len(self.uploads), 0)
        self.assertTrue((self.root / "output/adobe_batches" / result["batch_id"] / "batch_manifest.json").exists())
        self.write("q3.json", self.production("Timeout"))
        self.failure = "Timeout"
        result = self.run_batch()
        self.assertEqual(result["status"], "BLOCKED", result)
        self.assertEqual(result["failed_assets"], 2)
        self.assertEqual(len(self.uploads), 0)

    def test_metadata_failure_resumes_saved_image(self):
        self.write("one.json", self.production("One"))
        self.metadata_error = True
        self.assertEqual(self.run_batch()["status"], "BLOCKED")
        self.metadata_error = False
        result = self.run_batch()
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(len(self.calls), 1)

    def test_dreamstime_resumes_csv_without_reupload_and_leaves_adobe_available(self):
        from contextlib import nullcontext
        from google.genai.errors import ServerError
        from stock_pipeline.managed_dreamstime import uploaded_assets

        self.write("one.json", self.production("One"))
        generate_metadata = self.metadata

        def metadata(**kwargs):
            if kwargs["model"] == "gemini-4-hydrogen":
                raise ServerError(503, {"error": {"status": "UNAVAILABLE", "message": "High demand"}})
            return generate_metadata(**kwargs)

        self.metadata = Mock(side_effect=metadata)
        history, transfers = {}, []
        ftp = Mock()
        ftp.nlst.return_value = []

        def send(command, data, **_kwargs):
            name = command.removeprefix("STOR ")
            transfers.append(name)
            if name.endswith(".jpg"):
                history[name] = "Processed with image ID 123"
            return "226 Transfer complete"

        ftp.storbinary.side_effect = send

        def check_history(_root, _cdp, names, expected, *_args):
            if any(expected not in history.get(name, "").casefold() for name in names):
                raise TimeoutError("Dreamstime is still processing")

        module = "stock_pipeline.managed_dreamstime"
        with (
            patch(f"{module}.ensure_edge_cdp", return_value=True),
            patch(f"{module}.read_history", side_effect=lambda *_, **_options: dict(history)),
            patch(f"{module}.dreamstime_ftp", side_effect=lambda *_: nullcontext(ftp)),
            patch(f"{module}.export_jpeg", side_effect=lambda _source, target: target.write_bytes(b"jpeg")),
            patch(f"{module}._check_history", side_effect=check_history),
        ):
            first = self.run_batch(upload_platform="dreamstime", metadata_model="gemini-4-hydrogen")
            self.assertEqual(first["status"], "UPLOAD_INCOMPLETE", first)
            self.assertEqual(
                [event["phase"] for event in self.events
                 if (event.get("phase") or "").startswith("Dreamstime metadata prompt 1/1")],
                ["Dreamstime metadata prompt 1/1 · gemini-4-hydrogen",
                 "Dreamstime metadata prompt 1/1 · gemini-3.8-flash",
                 "Dreamstime metadata prompt 1/1 · gemini-3.8-flash completed"],
            )
            self.assertEqual(len(transfers), 2)
            jpeg, saved_csv = transfers
            history[saved_csv] = "Processed as csv"
            second = self.run_batch(upload_platform="dreamstime")
            self.assertEqual(second["status"], "COMPLETE", second)
            self.assertEqual(second["uploaded"], 1)
            self.assertEqual(transfers, [jpeg, saved_csv])
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.metadata.call_count, 2)
            kwargs = self.metadata.call_args.kwargs
            self.assertEqual(kwargs["platform"], "Dreamstime")
            self.assertIn("subject_category_codes", kwargs["system_prompt"])
            self.assertIn("112 Abstract -> Backgrounds", kwargs["category_list"])
            self.assertTrue((self.root / "output/assets" / Path(jpeg).stem / "dreamstime_metadata.json").is_file())
            self.assertFalse((self.root / "output/assets" / Path(jpeg).stem / "metadata.json").exists())

        self.assertEqual(uploaded_assets(self.root), {Path(jpeg).stem})
        self.assertFalse(preview_queues(self.root, TIME, upload_platform="dreamstime")[0][0]["selectable"])
        self.assertTrue(preview_queues(self.root, TIME)[0][0]["selectable"])
        self.assertEqual(self.uploads, [])
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        self.assertEqual(len(self.uploads), 1)
        self.assertNotEqual(self.uploads[0]["items"][0]["asset_id"], Path(jpeg).stem)
        self.assertEqual(len(self.calls), 2)

    def test_dreamstime_retries_history_read_if_the_tab_was_navigating(self):
        from stock_pipeline import managed_dreamstime as dreamstime

        interrupted = SimpleNamespace(returncode=1, stderr="locator.evaluateAll: Execution context was destroyed")
        result = SimpleNamespace(returncode=0, stdout='{"AST000001.jpg":"Processed with image ID 1"}')
        with patch.object(dreamstime.subprocess, "run", side_effect=[interrupted, result]) as read:
            self.assertEqual(dreamstime.read_history(self.root, "cdp"),
                             {"AST000001.jpg": "Processed with image ID 1"})
        self.assertEqual(read.call_count, 2)

    def test_dreamstime_waits_without_reloading_for_manual_verification(self):
        from stock_pipeline import managed_dreamstime as dreamstime

        pending = dreamstime.DreamstimeVerificationRequired("Complete Press & Hold")
        records = {"AST000001.jpg": "Processed with image ID 1"}
        progress = Mock()
        with (
            patch.object(dreamstime, "read_history", side_effect=[pending, pending, records]) as read,
            patch.object(dreamstime.time, "sleep"),
        ):
            history, _ = dreamstime._read_history_with_verification(self.root, "cdp", True, lambda: False, progress)
        self.assertEqual(history, records)
        self.assertEqual(read.call_args_list, [
            call(self.root, "cdp", True),
            call(self.root, "cdp", verification_wait=True),
            call(self.root, "cdp", verification_wait=True),
        ])
        self.assertEqual([event.args[0] for event in progress.call_args_list], [
            "dreamstime_verification", "dreamstime_verification_complete",
        ])

    def test_dreamstime_manual_verification_times_out_without_a_history_table(self):
        from stock_pipeline import managed_dreamstime as dreamstime

        pending = dreamstime.DreamstimeVerificationRequired("Complete Press & Hold")
        with (
            patch.object(dreamstime, "read_history", side_effect=pending) as read,
            patch.object(dreamstime.time, "monotonic", side_effect=[0, dreamstime.VERIFICATION_TIMEOUT_SECONDS]),
            self.assertRaisesRegex(TimeoutError, "15 minutes"),
        ):
            dreamstime._read_history_with_verification(self.root, "cdp", False, lambda: False, Mock())
        read.assert_called_once()

    def test_dreamstime_waits_when_history_says_file_not_processed_yet(self):
        from stock_pipeline import managed_dreamstime as dreamstime

        filename = "AST990531_retry.jpg"
        with (
            patch.object(dreamstime, "read_history", side_effect=[
                {filename: "File not processed yet."},
                {filename: "Processed with image ID 123"},
            ]) as history,
            patch.object(dreamstime.time, "sleep"),
        ):
            dreamstime._check_history(self.root, "cdp", {filename}, "processed with image id",
                                      lambda: False, Mock(), "dreamstime_history")
        self.assertEqual([call.args[2] for call in history.call_args_list], [False, True])

    def test_dreamstime_retries_only_rejected_jpeg_and_uses_its_new_name_in_csv(self):
        from contextlib import nullcontext
        from stock_pipeline import managed_dreamstime as dreamstime

        assets = {aid: {"image_path": self.root / f"{aid}.png"} for aid in ("AST000001", "AST000002")}
        history = {
            "AST000001.jpg": "Processed with image ID 1",
            "AST000002.jpg": "Image format is invalid.",
        }
        repaired_name = "AST000002_retry.jpg"
        transfers = {}
        ftp = Mock()
        ftp.nlst.return_value = []

        def send(command, data, **_kwargs):
            filename = command.removeprefix("STOR ")
            self.assertNotIn(filename, transfers)
            transfers[filename] = data.read()
            if filename.endswith(".csv"):
                history[filename] = "Processed as csv"

        def check_history(_root, _cdp, names, expected, *_args):
            if any(expected not in history.get(name, "").casefold() for name in names):
                raise TimeoutError("Dreamstime is still processing")

        ftp.storbinary.side_effect = send
        dreamstime._save_state(self.root, {"images": dict.fromkeys(assets, True), "batches": {}})
        with (
            patch.object(dreamstime, "ensure_edge_cdp", return_value=True),
            patch.object(dreamstime, "read_history", side_effect=lambda *_, **_options: dict(history)),
            patch.object(dreamstime, "dreamstime_ftp", return_value=nullcontext(ftp)),
            patch.object(dreamstime, "export_jpeg", side_effect=lambda _source, target, **_:
                         target.write_bytes(b"jpeg")) as export,
            patch.object(dreamstime, "_check_history", side_effect=check_history),
            patch.object(dreamstime, "read_saved_rows", return_value=[{"Filename": f"{aid}.jpg"} for aid in assets]),
        ):
            def upload():
                dreamstime.upload_dreamstime(self.root, self.root / "staged", assets, cdp=None, profile=None,
                                             should_stop=lambda: False, progress=Mock(), log=Mock())

            for _ in range(2):
                with self.assertRaises(TimeoutError):
                    upload()
            self.assertEqual(list(transfers), [repaired_name])
            export.assert_called_once_with(assets["AST000002"]["image_path"], self.root / "staged" / repaired_name,
                                           compatibility=True)
            history[repaired_name] = "Processed with image ID 2"
            upload()

        csv_files = [data.decode().splitlines() for name, data in transfers.items() if name.endswith(".csv")]
        self.assertEqual(csv_files, [["Filename", "AST000001.jpg", repaired_name]])
        self.assertEqual(dreamstime.uploaded_assets(self.root), set(assets))

    def test_dreamstime_recovers_a_new_jpeg_rejection_and_verifies_csv_in_the_same_run(self):
        from contextlib import nullcontext
        from stock_pipeline import managed_dreamstime as dreamstime

        accepted, rejected, repaired = "AST000001.jpg", "AST000002.jpg", "AST000002_retry.jpg"
        assets = {Path(name).stem: {"image_path": self.root / name} for name in (accepted, rejected)}
        remote = {accepted: "Processed with image ID 1"}
        transfers = []
        refreshes = []
        table_checks = []
        progress = Mock()
        ftp = Mock()
        ftp.nlst.return_value = []

        def send(command, data, **_kwargs):
            name = command.removeprefix("STOR ")
            transfers.append((name, data.read()))
            remote[name] = ("Image format is invalid." if name == rejected else "File not processed yet.")

        def history(_root, _cdp, refresh=False, *, table_only=False, verification_wait=False):
            if table_only:
                sent = [name for name, _ in transfers]
                table_checks.append((sent, verification_wait))
                if sent == [rejected, repaired] and not verification_wait:
                    raise dreamstime.DreamstimeVerificationRequired("The history table is missing")
                return {}
            if refresh:
                for name, status in remote.items():
                    if status == "File not processed yet.":
                        refreshes.append(name)
                        remote[name] = "Processed as CSV" if name.endswith(".csv") else "Processed with image ID 2"
            return dict(remote)

        ftp.storbinary.side_effect = send
        with (
            patch.object(dreamstime, "ensure_edge_cdp", return_value=True),
            patch.object(dreamstime, "read_history", side_effect=history),
            patch.object(dreamstime, "dreamstime_ftp", return_value=nullcontext(ftp)),
            patch.object(dreamstime, "export_jpeg", side_effect=lambda _source, target, **_:
                         target.write_bytes(b"jpeg")),
            patch.object(dreamstime, "read_saved_rows", return_value=[{"Filename": name} for name in (accepted, rejected)]),
            patch.object(dreamstime.time, "sleep"),
        ):
            dreamstime.upload_dreamstime(self.root, self.root / "staged", assets, cdp=None, profile=None,
                                         should_stop=lambda: False, progress=progress, log=Mock())

        self.assertEqual(len(transfers), 3)
        self.assertEqual([name for name, _ in transfers[:2]], [rejected, repaired])
        csv_name, csv_data = transfers[2]
        self.assertTrue(csv_name.endswith(".csv"))
        self.assertEqual(csv_data.decode().splitlines(), ["Filename", accepted, repaired])
        self.assertEqual(refreshes, [repaired, csv_name])
        self.assertEqual(table_checks, [([], False), ([rejected], False),
                                        ([rejected, repaired], False), ([rejected, repaired], True)])
        stages = [event.args[0] for event in progress.call_args_list]
        self.assertIn("dreamstime_verification_complete", stages)
        self.assertEqual(dreamstime.uploaded_assets(self.root), set(assets))

    def test_dreamstime_resume_replaces_legacy_adobe_metadata_without_regenerating_image(self):
        self.write("one.json", self.production("One"))
        default_factory = self.pipeline

        def legacy_pipeline(**options):
            options.pop("metadata_platform", None)
            return default_factory(**options)

        self.pipeline = legacy_pipeline
        self.metadata = Mock(side_effect=self.metadata)
        with patch("stock_pipeline.managed_dreamstime.upload_dreamstime", side_effect=TimeoutError("wait")):
            first = self.run_batch(upload_platform="dreamstime")
        self.assertEqual(first["status"], "UPLOAD_INCOMPLETE")
        self.assertEqual(first["generated"], 1)
        self.assertNotIn("platform", self.metadata.call_args.kwargs)
        self.assertEqual(preview_queues(self.root, TIME, upload_platform="dreamstime")[0][0]["status"], "Metadata pending")

        self.pipeline = default_factory
        with patch("stock_pipeline.managed_dreamstime.upload_dreamstime", side_effect=TimeoutError("wait")):
            second = self.run_batch(upload_platform="dreamstime")
            third = self.run_batch(upload_platform="dreamstime")
        self.assertEqual(second["generated"], 0)
        self.assertEqual(third["generated"], 0)
        self.assertEqual(self.metadata.call_count, 2)
        self.assertEqual(self.metadata.call_args.kwargs["platform"], "Dreamstime")
        self.assertEqual(len(self.calls), 1)

    def test_metadata_qc_repairs_once_then_resumes_with_rejection_reason(self):
        self.write("one.json", self.production("One"))
        valid = sample_model_metadata()
        rejected = {**valid, "qc": {**valid["qc"], "commercial_ready": False}}
        self.metadata = Mock(side_effect=[json.dumps(rejected), json.dumps(rejected), json.dumps(valid)])

        result = self.run_batch()
        self.assertEqual(result["status"], "BLOCKED", result)
        self.assertEqual(self.metadata.call_count, 2)
        self.assertEqual(self.uploads, [])
        first_call, repair_call = self.metadata.call_args_list
        self.assertNotIn("previous attempt failed validation", first_call.kwargs["system_prompt"])
        self.assertIn("commercial_ready=false", repair_call.kwargs["system_prompt"])

        result = self.run_batch()
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(self.metadata.call_count, 3)
        self.assertIn("commercial_ready=false", self.metadata.call_args.kwargs["system_prompt"])
        self.assertEqual(self.metadata.call_args.kwargs["image_path"], first_call.kwargs["image_path"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.uploads), 1)

    def test_interruption_after_atomic_image_write_reuses_image(self):
        from unittest.mock import patch

        self.write("one.json", self.production("One"))
        update = Registry.update_asset

        def interrupted(registry, aid, **fields):
            if fields.get("generated_at"):
                raise KeyboardInterrupt("simulate shutdown before committing image-ready state")
            return update(registry, aid, **fields)

        with patch.object(Registry, "update_asset", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.run_batch()
        self.assertEqual(len(self.calls), 1)
        result = self.run_batch()
        self.assertEqual(result["status"], "COMPLETE", result)
        self.assertEqual(len(self.calls), 1)

    def test_cooperative_stop_completes_current_asset_then_resumes(self):
        self.write("one.json", self.production("Two", two=True))
        self.stop_on_generate = True
        self.assertEqual(self.run_batch()["status"], "STOPPED")
        self.assertEqual((len(self.calls), len(self.uploads)), (1, 0))
        self.stop_on_generate = self.stop_requested = False
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        self.assertEqual(len(self.calls), 2)

    def test_invalid_json_and_incompatible_same_run_block_upload(self):
        self.write("good.json", self.production("Good"))
        (self.incoming / "broken.json").write_text("{")
        first = self.production("Conflict")
        second = self.production("Conflict")
        second["assets"][0]["theme"] = "Different"
        self.write("first.json", first)
        self.write("second.json", second)
        result = self.run_batch()
        self.assertEqual(result["status"], "BLOCKED", result)
        self.assertEqual(len([q for q in result["queues"] if q["queue_status"] == "INVALID"]), 3)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.uploads), 0)

    def test_existing_run_change_is_invalid_without_regeneration(self):
        source = self.write("one.json", self.production("One"))
        self.assertEqual(self.run_batch()["status"], "COMPLETE")
        q = json.loads(source.read_text())
        q["assets"][0]["theme"] = "Changed"
        self.write(source.name, q)
        report = self.run_batch()
        self.assertEqual(report["status"], "BLOCKED")
        self.assertIn("Content changed", report["queues"][0]["last_error"])
        self.assertEqual(len(self.calls), 1)

    def test_invalid_duplicate_asset_number_across_runs(self):
        self.write("one.json", self.production("One", unnumbered=False))
        self.write("two.json", self.production("Two", unnumbered=False))
        result = self.run_batch()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual([q["queue_status"] for q in result["queues"]], ["INVALID", "INVALID"])
        self.assertFalse(self.calls)

    def test_schema_rejects_non_4k_background_before_allocation(self):
        q = self.production("Background")
        a = q["assets"][0]
        for key in ("icon_1", "icon_2", "icon_3", "icon_4"):
            del a[key]
        a.update(asset_type="commercial_background", aspect_ratio="16:9", resolution="1K",
                 remove_background=False, prompt="art", negative_prompt="text")
        self.write("invalid.json", q)
        result = self.run_batch()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("Schema violation", result["queues"][0]["last_error"])
        self.assertFalse(self.calls)


class GitAndPrivacyTests(unittest.TestCase):
    def divergent_sync(self, root, remote_diff, *, merge=False):
        base, upstream, merged = "b" * 40, "c" * 40, "d" * 40
        outputs = [str(root), "", "main", "https://github.com/KY-2000/google-img-generation.git",
                   COMMIT, "", upstream, "", "main"]
        replies = [SimpleNamespace(returncode=0, stdout=value) for value in outputs]
        replies.append(SimpleNamespace(returncode=128, stderr="Not possible to fast-forward"))
        replies.extend(SimpleNamespace(returncode=0, stdout=value) for value in (COMMIT, base, remote_diff))
        if merge:
            replies.extend(SimpleNamespace(returncode=0, stdout=value)
                           for value in ("", merged, "", "", "main", remote_diff, TIME))
        return Mock(side_effect=replies), merged, upstream

    def test_diverged_sync_merges_new_incoming_json_without_rewriting_local_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            queue = "queues/incoming/holiday.json"
            runner, merged, upstream = self.divergent_sync(root, "A\0" + queue + "\0", merge=True)
            changes = {}
            self.assertEqual(git_sync(root, run=runner, incoming_changes=changes), (merged, TIME))
            self.assertEqual(changes, {queue: "New"})
            self.assertIn(["git", "merge", "--no-ff", "--no-edit", "--no-overwrite-ignore", "-Xno-renames", upstream],
                          [c.args[0] for c in runner.call_args_list])

    def test_diverged_sync_refuses_remote_code_and_overwriting_local_queue_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            queue = "queues/incoming/holiday.json"
            (root / queue).parent.mkdir(parents=True)
            (root / queue).write_text("my local queue", encoding="utf-8")
            for diff, message in (
                ("A\0README.md\0", "changes other than new incoming JSON queues"),
                ("M\0" + queue + "\0", "changes other than new incoming JSON queues"),
                ("A\0" + queue + "\0", "A local path already exists"),
            ):
                with self.subTest(diff=diff):
                    runner, _, _ = self.divergent_sync(root, diff)
                    with self.assertRaisesRegex(RuntimeError, message):
                        git_sync(root, run=runner, incoming_changes={})
                    self.assertFalse(any("--no-ff" in call.args[0] for call in runner.call_args_list))
            self.assertEqual((root / queue).read_text(encoding="utf-8"), "my local queue")

    def test_push_only_sends_committed_main_to_remote_main(self):
        runner = Mock(side_effect=[
            SimpleNamespace(returncode=0, stdout="git@github.com:KY-2000/google-img-generation.git\n", stderr=""),
            SimpleNamespace(returncode=0, stdout=COMMIT + "\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="", stderr=""),
        ])
        self.assertEqual(push_to_main(SOURCE_ROOT, run=runner), COMMIT)
        self.assertIn("--push", runner.call_args_list[0].args[0])
        command = runner.call_args.args[0]
        self.assertIn("--no-follow-tags", command)
        self.assertNotIn("--force", command)
        self.assertEqual(command[-2:], ["origin", f"{COMMIT}:refs/heads/main"])

    def test_push_rejects_unexpected_push_url_before_sending(self):
        runner = Mock(return_value=SimpleNamespace(
            returncode=0, stdout="https://example.test/unrelated/project.git\n", stderr="",
        ))
        with self.assertRaisesRegex(RuntimeError, "origin push URL"):
            push_to_main(SOURCE_ROOT, run=runner)
        self.assertEqual(runner.call_count, 1)

    def test_push_reports_non_fast_forward_without_retrying(self):
        runner = Mock(side_effect=[
            SimpleNamespace(returncode=0, stdout="https://github.com/KY-2000/google-img-generation", stderr=""),
            SimpleNamespace(returncode=0, stdout=COMMIT, stderr=""),
            SimpleNamespace(returncode=1, stdout="! [rejected] (fetch first)", stderr=""),
        ])
        with self.assertRaisesRegex(RuntimeError, "origin/main advanced"):
            push_to_main(SOURCE_ROOT, run=runner)
        self.assertEqual(runner.call_count, 3)

    def test_sync_counts_only_new_or_updated_jsons_at_the_applied_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            old = "b" * 40
            diff = "A\0queues/incoming/New queue.json\0M\0queues/incoming/updated.json\0D\0queues/incoming/deleted.json\0"
            outputs = [str(root), "", "main", "https://github.com/KY-2000/google-img-generation.git",
                       old, "", COMMIT, "", "main", "", COMMIT, "", "", "main", diff, TIME]
            runner = Mock(side_effect=[SimpleNamespace(returncode=0, stdout=value) for value in outputs])
            changes = {}
            commit_state = {}
            self.assertEqual(git_sync(root, run=runner, incoming_changes=changes, commit_state=commit_state),
                             (COMMIT, TIME))
            self.assertEqual(commit_state, {"on_github": True})
            self.assertEqual(changes, {"queues/incoming/New queue.json": "New",
                                       "queues/incoming/updated.json": "Updated"})

    def test_clean_local_main_may_already_contain_fetched_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            upstream = "b" * 40
            outputs = [str(root), "", "main", "https://github.com/KY-2000/google-img-generation.git",
                       "", upstream, "", "main", "", COMMIT, "", "", "main"]
            runner = Mock(side_effect=[
                *(SimpleNamespace(returncode=0, stdout=value) for value in outputs),
                SimpleNamespace(returncode=0, stdout=TIME),
            ])
            commit_state = {}
            self.assertEqual(git_sync(root, run=runner, commit_state=commit_state), (COMMIT, TIME))
            self.assertEqual(commit_state, {"on_github": False})
            self.assertIn(["git", "merge", "--ff-only", "--no-overwrite-ignore", upstream],
                          [c.args[0] for c in runner.call_args_list])
            self.assertIn(["git", "merge-base", "--is-ancestor", upstream, COMMIT],
                          [c.args[0] for c in runner.call_args_list])

    def test_dirty_worktree_never_fetches_or_resets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            runner = Mock(side_effect=[SimpleNamespace(returncode=0, stdout=str(root)),
                                       SimpleNamespace(returncode=0, stdout=" M README.md")])
            with self.assertRaisesRegex(RuntimeError, "dirty"):
                git_sync(root, run=runner)
            self.assertEqual([call.args[0][1] for call in runner.call_args_list], ["rev-parse", "status"])

    def test_network_error_stops_before_merge_and_does_not_log_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            runner = Mock(side_effect=[
                SimpleNamespace(returncode=0, stdout=str(root)),
                SimpleNamespace(returncode=0, stdout=""),
                SimpleNamespace(returncode=0, stdout="main"),
                SimpleNamespace(returncode=0, stdout="https://github.com/KY-2000/google-img-generation.git"),
                SimpleNamespace(returncode=128, stderr="secret-token"),
            ])
            with self.assertRaisesRegex(RuntimeError, "^Git fetch failed"):
                git_sync(root, run=runner)
            self.assertNotIn("merge", [call.args[0][1] for call in runner.call_args_list])

    def test_log_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("OPENROUTER_API_KEY=unique-test-key\n")
            cleaned = redactor(root)("provider unique-test-key; authorization: Bearer other-key; token=last-secret")
            for secret in ("unique-test-key", "other-key", "last-secret"):
                self.assertNotIn(secret, cleaned)

    def test_failed_run_selection_persists_and_auto_preselects_remaining_eligible_queues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = stock_batch_manager.save_failed_selection(
                root,
                "adobe",
                {"cloud": ["queues/incoming/q_done.json", "queues/incoming/q_failed.json"], "local": ["queues/incoming/q_local.json"]},
                status="UPLOAD_INCOMPLETE",
            )
            self.assertIsNotNone(saved)
            loaded = stock_batch_manager.load_failed_selection(root)
            self.assertEqual(loaded["upload_platform"], "adobe")
            self.assertEqual(loaded["selected"]["cloud"], ["queues/incoming/q_done.json", "queues/incoming/q_failed.json"])

            # q_done.json already finished uploading so it is no longer eligible; only q_failed.json & q_local.json are auto-selected.
            eligible = {
                "cloud": {"queues/incoming/q_failed.json", "queues/incoming/q_other.json"},
                "local": {"queues/incoming/q_local.json"},
            }
            preselected, reason = stock_batch_manager.resolve_preview_preselection(
                ("cloud", "local"), eligible, "adobe", failed_selection=loaded,
            )
            self.assertEqual(reason, "retry_failed")
            self.assertEqual(preselected["cloud"], {"queues/incoming/q_failed.json"})
            self.assertEqual(preselected["local"], {"queues/incoming/q_local.json"})

            # Explicit Tab 1 handoff takes priority over previous failed selection.
            handoff_sel, handoff_reason = stock_batch_manager.resolve_preview_preselection(
                ("cloud",), eligible, "adobe",
                explicit_queue="queues/incoming/q_other.json", failed_selection=loaded,
            )
            self.assertEqual(handoff_reason, "handoff")
            self.assertEqual(handoff_sel["cloud"], {"queues/incoming/q_other.json"})

            # Switching to a different upload platform does not leak Adobe's failed selection.
            other_sel, other_reason = stock_batch_manager.resolve_preview_preselection(
                ("cloud",), eligible, "dreamstime", failed_selection=loaded,
            )
            self.assertEqual(other_reason, "")
            self.assertEqual(other_sel["cloud"], set())

            # Desktop._record_run_outcome persists on failure/crash, preserves on canceled preview, and clears on COMPLETE.
            desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
            desktop.active_run_selection = {"upload_platform": "adobe", "selected": {"cloud": ["queues/incoming/q_failed.json"]}}
            desktop.active_run_status = None
            desktop.last_failed_selection = None
            with patch.object(stock_batch_manager, "ROOT", root):
                stock_batch_manager.Desktop._record_run_outcome(desktop, status="UPLOAD_INCOMPLETE")
                stock_batch_manager.Desktop._record_run_outcome(desktop, exit_code=1)
                self.assertEqual(desktop.last_failed_selection["selected"]["cloud"], ["queues/incoming/q_failed.json"])
                self.assertIsNotNone(stock_batch_manager.load_failed_selection(root))

                # Canceling the next preview (no active_run_selection, exit 0) preserves the failed selection.
                stock_batch_manager.Desktop._record_run_outcome(desktop, exit_code=0)
                self.assertIsNotNone(desktop.last_failed_selection)
                self.assertIsNotNone(stock_batch_manager.load_failed_selection(root))

                # Completing the retry clears the saved failed selection.
                desktop.active_run_selection = {"upload_platform": "adobe", "selected": {"cloud": ["queues/incoming/q_failed.json"]}}
                stock_batch_manager.Desktop._record_run_outcome(desktop, status="COMPLETE")
                stock_batch_manager.Desktop._record_run_outcome(desktop, exit_code=0)
                self.assertIsNone(desktop.last_failed_selection)
                self.assertIsNone(stock_batch_manager.load_failed_selection(root))

    def test_preview_platform_progress_formatting_is_human_readable(self):
        fmt = stock_batch_manager.format_platform_progress
        detail = stock_batch_manager.format_platform_detail
        self.assertEqual(fmt([{"status": "Example", "generated": None, "new_images": 0, "uploaded": None}]), "—")
        self.assertEqual(
            fmt([{"status": "Previously handled", "total": 5, "generated": 5, "new_images": 0, "uploaded": 5}]),
            "✓ 历史 5/5",
        )
        self.assertEqual(
            fmt([{"status": "Previously handled", "total": 5, "generated": 5, "new_images": 0, "uploaded": 0}]),
            "生5 · 传0 (历史)",
        )
        self.assertEqual(
            fmt([{"status": "Not started", "total": 5, "generated": 0, "new_images": 5, "uploaded": 0}]),
            "生0/5 · 传0/5",
        )
        self.assertEqual(
            fmt([{"status": "In progress", "total": 5, "generated": 3, "new_images": 2, "uploaded": 1}]),
            "生3/5 · 传1/5",
        )
        self.assertEqual(
            fmt([{"status": "Uploaded draft", "total": 6, "generated": 6, "new_images": 0, "uploaded": 6}]),
            "✓ 已传 6/6",
        )
        self.assertEqual(
            detail({"status": "Not started", "total": 5, "generated": 0, "new_images": 5, "uploaded": 0}),
            "已生图 0/5（还待生 5） · 已上传 0/5",
        )
        self.assertEqual(
            detail({"status": "Uploaded draft", "total": 2, "generated": 2, "new_images": 0, "uploaded": 2}),
            "已全部完成（已生图 2/2 · 已上传 2/2）",
        )
        self.assertEqual(
            detail({"status": "Previously handled", "total": 5, "generated": 5, "new_images": 0, "uploaded": 5}),
            "已生图 5 · 已上传 5（历史基线）",
        )
        self.assertEqual(detail({"status": "Example", "generated": None}), "—")
