import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from stock_batch_manager import Desktop, GFLOW_PROFILES_PREF_FILE, GFLOW_FALLBACK_LABELS
from stock_pipeline.gflow_image import (
    GFLOW_FALLBACK_LOCAL, GFLOW_FALLBACK_VERTEX, GFlowImages, GFlowPacing, parse_gflow_profiles,
)


PROFILES = ("flow-1", "flow-2", "flow-3", "flow-4")
MEDIA_ID = "0d0f3443-0808-44f0-8e99-2a6cbfc69203"


class GFlowProfileTests(unittest.TestCase):
    def setUp(self):
        self.pacing = GFlowPacing(0, 0, 0)
        self.options = dict(asset_id="AST990765", prompt="Landscape", aspect_ratio="1:1",
                            thinking_level=None, progress=Mock())
        self.executable = patch("stock_pipeline.gflow_image.shutil.which", return_value="gflow")
        self.executable.start()
        self.addCleanup(self.executable.stop)

    def client(self, cooldown_path, on_profiles):
        return GFlowImages("gemini-3-pro-image", pacing=self.pacing, fallback_mode=GFLOW_FALLBACK_LOCAL,
                           profiles=PROFILES, cooldown_path=cooldown_path, on_profiles=on_profiles)

    def test_random_profile_is_reused_for_generation_and_upscale(self):
        def gflow(command, **kwargs):
            if command[2] == "t2i":
                return subprocess.CompletedProcess(command, 0, MEDIA_ID, "")
            images = Path(command[command.index("--out") + 1]) / "images" / "test"
            images.mkdir(parents=True)
            Image.new("RGB", (2048, 2048)).save(images / f"{MEDIA_ID}_2k.png")
            return subprocess.CompletedProcess(command, 0, "", "")

        with tempfile.TemporaryDirectory() as folder:
            updates = Mock()
            client = self.client(Path(folder) / "cooldown.json", updates)
            with (patch("stock_pipeline.gflow_image.choice", side_effect=("flow-3", "flow-1")) as select,
                  patch("stock_pipeline.gflow_image.subprocess.run", side_effect=gflow) as call):
                self.assertTrue(client.generate(**self.options))
                self.assertTrue(client.generate(**self.options))

        self.assertEqual([entry.args[0] for entry in select.call_args_list], [PROFILES, PROFILES])
        requests = [entry.args[0] for entry in call.call_args_list]
        self.assertEqual([(cmd[2], cmd[cmd.index("--profile") + 1]) for cmd in requests],
                         [("t2i", "flow-3"), ("upscale", "flow-3"), ("t2i", "flow-1"), ("upscale", "flow-1")])
        self.assertEqual(updates.call_args.args[0]["profiles"]["flow-1"], "ok")

    def test_403_stops_flow_and_cooldown_survives_worker_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            cooldown_file = Path(folder) / "cooldown.json"
            updates = Mock()
            with (patch("stock_pipeline.gflow_image.time", return_value=1000) as now,
                  patch("stock_pipeline.gflow_image.choice", return_value="flow-4"),
                  patch("stock_pipeline.gflow_image.randint", return_value=30),
                  patch("stock_pipeline.gflow_image.subprocess.run", return_value=subprocess.CompletedProcess(
                      [], 10, "", "WAF rejection (HTTP 403): PUBLIC_ERROR_UNUSUAL_ACTIVITY")) as call):
                client = self.client(cooldown_file, updates)
                self.assertIsNone(client.generate(**self.options))
                self.assertTrue(client.switched_to_local)
                info = updates.call_args.args[0]
                self.assertEqual(info["profiles"]["flow-4"], "blocked")
                self.assertEqual(info["blocked_until"], 2800)

                restarted = self.client(cooldown_file, updates)
                self.assertIsNone(restarted.generate(**self.options))
                self.assertTrue(restarted.switched_to_local)
                self.assertEqual(call.call_count, 1)

                now.return_value = 2800
                self.assertIsNone(restarted.generate(**self.options))
                self.assertEqual(call.call_count, 2)

    def test_upscale_403_emits_the_failed_stage_and_uses_fallback(self):
        attempts = Mock()
        with tempfile.TemporaryDirectory() as folder:
            client = self.client(Path(folder) / "cooldown.json", Mock())
            with (patch("stock_pipeline.gflow_image.choice", return_value="flow-2"),
                  patch("stock_pipeline.gflow_image.subprocess.run", side_effect=[
                      subprocess.CompletedProcess([], 0, MEDIA_ID, ""),
                      subprocess.CompletedProcess([], 10, "", "WAF rejection (HTTP 403)"),
                  ]) as call):
                self.assertIsNone(client.generate(**self.options, on_result=attempts))
                self.assertTrue(client.switched_to_local)
                self.assertIsNone(client.generate(**self.options, on_result=attempts))
                self.assertEqual(call.call_count, 2)
        self.assertEqual([event.args for event in attempts.call_args_list],
                         [("image_generation", "succeeded"), ("image_upscale", "failed")])


class GFlowProfileDesktopTests(unittest.TestCase):
    def test_four_configured_profiles_are_saved_and_passed_to_the_worker(self):
        desktop = Desktop.__new__(Desktop)

        def value(text):
            return SimpleNamespace(get=lambda: text)

        desktop.gflow_profiles = value("flow-1， flow-2, flow-3 flow-4")
        desktop.gflow_fallback = value(GFLOW_FALLBACK_LABELS[GFLOW_FALLBACK_VERTEX])
        desktop.gflow_values = [value(number) for number in (30, 120, 10, 15, 30, 30, 60)]
        with tempfile.TemporaryDirectory() as folder, patch("stock_batch_manager.ROOT", Path(folder)):
            args = desktop.gflow_worker_args()
            saved = (Path(folder) / GFLOW_PROFILES_PREF_FILE).read_text(encoding="utf-8")

        self.assertEqual(parse_gflow_profiles(args[args.index("--gflow-profiles") + 1]), PROFILES)
        self.assertEqual(parse_gflow_profiles(saved), PROFILES)
        self.assertEqual(args[args.index("--gflow-fallback") + 1], GFLOW_FALLBACK_LOCAL)

    def test_status_distinguishes_the_blocked_profile_from_others(self):
        desktop = Desktop.__new__(Desktop)
        desktop.gflow_profiles = SimpleNamespace(get=lambda: ",".join(PROFILES))
        desktop.gflow_profile_summary = Mock()
        desktop.gflow_profile_snapshot = {"profiles": {"flow-2": "blocked", "flow-1": "ok"},
                                          "blocked_profile": "flow-2", "blocked_until": 2800}

        with patch("stock_batch_manager.time.time", return_value=1000) as now:
            desktop.refresh_gflow_profiles()
            status = desktop.gflow_profile_summary.set.call_args.args[0]
            self.assertIn("flow-2 · HTTP 403 · 冷却中", status)
            self.assertIn("flow-1 · Flow 已暂停", status)
            now.return_value = 2800
            desktop.refresh_gflow_profiles()
            status = desktop.gflow_profile_summary.set.call_args.args[0]
            self.assertIn("flow-2 · 待验证", status)
            self.assertIn("flow-1 · 正常", status)
