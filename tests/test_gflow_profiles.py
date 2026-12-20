"""Tests for multi-profile gflow random rotation, 403 cooldown, MiniMax fallback, and GUI status."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from uuid import uuid4

from PIL import Image

import run_stock_pipeline
import stock_batch_manager
from stock_pipeline import gflow_image, manager_lanes, manager_stats
from stock_pipeline.gflow_image import (
    GFLOW_FALLBACK_LOCAL,
    GFlowImages,
    GFlowPacing,
    discover_gflow_profiles,
    is_flow_403_or_activity_rejection,
    parse_gflow_profiles,
)
from stock_pipeline.orchestrator import StockPipeline
from stock_pipeline.registry import Registry
from tests.test_stock_pipeline import sample_asset, sample_model_metadata, sample_queue

SOURCE_ROOT = Path(__file__).resolve().parents[1]


def _make_2k_png_bytes(width: int = 2048, height: int = 2048) -> bytes:
    import io

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(42, 128, 196)).save(buf, format="PNG")
    return buf.getvalue()


def _write_upscaled_file(out_dir: str, media_id: str, scale: str = "2k") -> None:
    target = Path(out_dir) / "images" / "2026-12-04" / f"{media_id}_{scale}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_make_2k_png_bytes(2048, 2048))


def _arg_value(cmd: list[str], flag: str) -> str | None:
    try:
        idx = cmd.index(flag)
    except ValueError:
        return None
    return cmd[idx + 1] if idx + 1 < len(cmd) else None


class GFlowProfileParsingAndDetectionTests(unittest.TestCase):
    def test_parse_gflow_profiles_dedupes_and_supports_4_plus_profiles(self):
        parsed = parse_gflow_profiles("acc1， acc2； acc3\nacc4 acc5, ACC2")
        self.assertEqual(parsed, ("acc1", "acc2", "acc3", "acc4", "acc5"))
        self.assertEqual(parse_gflow_profiles(["p1", "p2,p3", "p4", "p1"]), ("p1", "p2", "p3", "p4"))
        self.assertEqual(parse_gflow_profiles(""), ())
        self.assertEqual(parse_gflow_profiles(None), ())
        with self.assertRaises(ValueError):
            parse_gflow_profiles("acc1, bad profile/name")

    def test_is_flow_403_or_activity_rejection_detects_all_403_signals(self):
        self.assertTrue(is_flow_403_or_activity_rejection(1, "PUBLIC_ERROR_UNUSUAL_ACTIVITY", ""))
        self.assertTrue(is_flow_403_or_activity_rejection(1, "WafRejectionError: blocked", ""))
        self.assertTrue(is_flow_403_or_activity_rejection(10, "waf rejected", ""))
        self.assertTrue(is_flow_403_or_activity_rejection(22, "tier-403 refusal", ""))
        self.assertTrue(is_flow_403_or_activity_rejection(1, "HTTP 403 Forbidden", ""))
        self.assertTrue(is_flow_403_or_activity_rejection(1, "", '{"code": 403, "message": "denied"}'))
        self.assertTrue(is_flow_403_or_activity_rejection(1, "status_code=403 on submit", ""))
        self.assertTrue(is_flow_403_or_activity_rejection(1, "tier-403 refused", ""))
        # In gflow-cli 0.120+, bare exit 22 is ServerCancelUnavailableError / capability gate, not WAF 403.
        self.assertFalse(is_flow_403_or_activity_rejection(22, "upscale-unavailable", ""))
        self.assertFalse(is_flow_403_or_activity_rejection(22, "ServerCancelUnavailableError", ""))
        self.assertFalse(is_flow_403_or_activity_rejection(1, "selector drifted at line 1403", ""))
        self.assertFalse(is_flow_403_or_activity_rejection(0, "", "ok"))

    def test_discover_gflow_profiles_parses_mixed_structlog_json_and_text_fallback(self):
        mixed_stdout = (
            '2026-12-04T07:00:00Z [info] auth.list starting\n'
            '[{"name": "acc1", "active": true}, {"name": "acc2"}, {"name": "acc3"}, {"name": "acc4"}]\n'
        )
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, mixed_stdout, "")):
            profiles, msg = discover_gflow_profiles("/fake/gflow")
        self.assertEqual(profiles, ("acc1", "acc2", "acc3", "acc4"))
        self.assertIn("4", msg)

        dict_stdout = json.dumps({"profiles": [{"profile": "p1"}, {"profile": "p2"}, {"profile": "p3"}, {"profile": "p4"}]})
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, dict_stdout, "")):
            profiles, _ = discover_gflow_profiles("/fake/gflow")
        self.assertEqual(profiles, ("p1", "p2", "p3", "p4"))

        # JSON command fails -> falls back to plain `gflow auth list` table output
        text_stdout = (
            "Profile   Status\n"
            "--------  --------\n"
            "* acc1    verified\n"
            "  acc2    verified\n"
            "  acc3    verified\n"
            "  acc4    verified\n"
        )
        side_effects = [
            subprocess.CompletedProcess([], 2, "", "No such option: --json"),
            subprocess.CompletedProcess([], 0, text_stdout, ""),
        ]
        with mock.patch("subprocess.run", side_effect=side_effects):
            profiles, _ = discover_gflow_profiles("/fake/gflow")
        self.assertEqual(profiles, ("acc1", "acc2", "acc3", "acc4"))

        with mock.patch.object(gflow_image, "discover_gflow_executable", return_value=None):
            profiles, msg = discover_gflow_profiles()
        self.assertEqual(profiles, ())
        self.assertIn("未找到 gflow", msg)


class GFlowMultiProfileRotationTests(unittest.TestCase):
    def test_post_submit_timeout_stops_before_retry_or_fallback(self):
        pacing = GFlowPacing(profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        problem = '{"problem":{"charged":"maybe","next_action":"reconcile"}}'
        for profiles in ((), ("acc1", "acc2")):
            with (
                self.subTest(profiles=profiles),
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 9, "", problem)) as run,
            ):
                client = GFlowImages("gemini-nano-banana-3", profiles=profiles, pacing=pacing)
                with self.assertRaisesRegex(RuntimeError, "Check the Flow project"):
                    client.generate(asset_id="AST000001", prompt="studio shot", aspect_ratio="1:1",
                                    thinking_level=None, progress=mock.Mock())
                run.assert_called_once()
                self.assertTrue(all(state["status"] == "ready" for state in client.profile_snapshots()))

    def test_nano3_uses_native_original_with_or_without_profiles(self):
        def native_output(cmd, **_kwargs):
            self.assertEqual(cmd[2], "t2i")
            self.assertEqual(_arg_value(cmd, "--model"), "nano3")
            Path(_arg_value(cmd, "--out-file")).write_bytes(_make_2k_png_bytes())
            return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")

        for profiles in ((), ("acc1", "acc2")):
            with (
                self.subTest(profiles=profiles),
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch("subprocess.run", side_effect=native_output) as run,
            ):
                result = mock.Mock()
                image = GFlowImages("gemini-nano-banana-3", profiles=profiles).generate(
                    asset_id="AST000001", prompt="studio shot", aspect_ratio="1:1",
                    thinking_level=None, progress=mock.Mock(), on_result=result,
                )
                self.assertTrue(image.startswith(b"\x89PNG"))
                run.assert_called_once()
                result.assert_called_once_with("image_generation", "succeeded")

    def test_unavailable_model_does_not_rotate_or_cool_down_profiles(self):
        pacing = GFlowPacing(profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        error = "Configuration error: image model 'GEM_PIX_2' matched 0 entries on the migrated host; offered: Nano Banana 3"
        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 11, "", error)) as run,
        ):
            client = GFlowImages("gemini-3-pro-image", profiles=("acc1", "acc2"), pacing=pacing)
            for asset_id in ("AST000001", "AST000002"):
                with self.assertRaisesRegex(RuntimeError, "matched 0 entries"):
                    client.generate(asset_id=asset_id, prompt="studio shot", aspect_ratio="1:1",
                                    thinking_level=None, progress=mock.Mock())
            run.assert_called_once()
            self.assertTrue(all(state["status"] == "ready" for state in client.profile_snapshots()))

    def test_each_image_uses_same_randomly_picked_profile_for_t2i_and_2k_upscale(self):
        calls: list[tuple[str, str | None, str | None]] = []
        picked_order = iter(["acc3", "acc1", "acc4", "acc2"])

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]  # "t2i" or "upscale"
            cli_profile = _arg_value(cmd, "--profile")
            env_profile = (kwargs.get("env") or {}).get("GFLOW_CLI_PROFILE")
            calls.append((subcmd, cli_profile, env_profile))
            if subcmd == "t2i":
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            media_id = cmd[3]
            out_dir = _arg_value(cmd, "--out")
            _write_upscaled_file(out_dir, media_id, "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        snapshots_seen: list[list[dict]] = []
        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        def fake_pick(cands):
            target = next(picked_order)
            return next(s for s in cands if s.name == target)

        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch.object(gflow_image, "choice", side_effect=fake_pick),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages(
                "gemini-3-pro-image",
                pacing=pacing,
                fallback_mode=GFLOW_FALLBACK_LOCAL,
                profiles=["acc1", "acc2", "acc3", "acc4"],
                on_profile_status=snapshots_seen.append,
            )
            for idx, expected_profile in enumerate(("acc3", "acc1", "acc4", "acc2"), start=1):
                data = client.generate(
                    asset_id=f"AST{idx:06d}",
                    prompt=f"prompt {idx}",
                    aspect_ratio="1:1",
                    thinking_level=None,
                    progress=lambda *_: None,
                )
                self.assertIsNotNone(data)
                self.assertEqual(client.last_used_profile, expected_profile)

        # Every image ran t2i followed immediately by upscale with the exact same profile flag & env var
        self.assertEqual(len(calls), 8)
        for i, expected_profile in enumerate(("acc3", "acc1", "acc4", "acc2")):
            self.assertEqual(calls[2 * i], ("t2i", expected_profile, expected_profile))
            self.assertEqual(calls[2 * i + 1], ("upscale", expected_profile, expected_profile))
        self.assertTrue(snapshots_seen)
        final_map = {item["name"]: item for item in client.profile_snapshots()}
        for name in ("acc1", "acc2", "acc3", "acc4"):
            self.assertEqual(final_map[name]["status"], "ready")
            self.assertEqual(final_map[name]["succeeded"], 1)
            self.assertEqual(final_map[name]["hits_403"], 0)

    def test_upscale_falls_back_to_env_profile_when_cli_rejects_upscale_profile_flag(self):
        calls: list[tuple[list[str], str | None]] = []

        def fake_run(cmd, **kwargs):
            env_profile = (kwargs.get("env") or {}).get("GFLOW_CLI_PROFILE")
            calls.append((list(cmd), env_profile))
            subcmd = cmd[2]
            if subcmd == "t2i":
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            if "--profile" in cmd:
                return subprocess.CompletedProcess(cmd, 2, "", "Error: No such option: --profile")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages(
                "gemini-3-pro-image",
                pacing=pacing,
                profiles=["acc1", "acc2", "acc3", "acc4"],
            )
            data = client.generate(
                asset_id="AST000001",
                prompt="studio shot",
                aspect_ratio="1:1",
                thinking_level=None,
                progress=lambda *_: None,
            )
        self.assertIsNotNone(data)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][1], "acc1")
        self.assertEqual(calls[2][1], "acc1")
        self.assertNotIn("--profile", calls[2][0])

    def test_403_degrades_4_to_3_to_2_to_1_then_minimax_fallback_and_recovers_after_cooldown(self):
        now = [1000.0]
        candidate_pool_sizes: list[int] = []
        sleep_calls: list[float] = []
        progress_logs: list[str] = []

        # Track when each profile is injected with a 403 failure:
        # - acc1 fails t2i with exit 10 / PUBLIC_ERROR_UNUSUAL_ACTIVITY on image 1
        # - acc2 fails upscale with HTTP 403 Forbidden on image 2
        # - acc3 fails t2i with WafRejectionError on image 3
        # - acc4 fails t2i with exit 22 (tier-403) on image 4
        # - once cooldown expires, acc1 recovers and succeeds on image 6!
        fail_stage_by_profile = {
            "acc1": "t2i",
            "acc2": "upscale",
            "acc3": "t2i",
            "acc4": "t2i",
        }
        subprocess_calls: list[tuple[str, str]] = []

        def fake_choice(cands):
            candidate_pool_sizes.append(len(cands))
            # Deterministically pick first available candidate so we observe 4 -> 3 -> 2 -> 1 cleanly
            return cands[0]

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]
            profile = _arg_value(cmd, "--profile")
            subprocess_calls.append((subcmd, profile))
            fail_stage = fail_stage_by_profile.get(profile)
            if subcmd == "t2i":
                if fail_stage == "t2i":
                    if profile == "acc1":
                        return subprocess.CompletedProcess(cmd, 10, "", "PUBLIC_ERROR_UNUSUAL_ACTIVITY")
                    if profile == "acc3":
                        return subprocess.CompletedProcess(cmd, 1, "", "WafRejectionError: 403")
                    if profile == "acc4":
                        return subprocess.CompletedProcess(cmd, 22, "", "tier-403 refusal")
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            # upscale
            if fail_stage == "upscale":
                return subprocess.CompletedProcess(cmd, 1, "", "HTTP 403 Forbidden during upscale")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(
            upscale_min_seconds=0,
            upscale_max_seconds=0,
            pause_after_images=0,
            activity_min_minutes=30,
            activity_max_minutes=30,
            profile_switch_min_minutes=0,
            profile_switch_max_minutes=0,
        )
        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch.object(gflow_image, "monotonic", side_effect=lambda: now[0]),
            mock.patch.object(gflow_image, "sleep", side_effect=sleep_calls.append),
            mock.patch.object(gflow_image, "choice", side_effect=fake_choice),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages(
                "gemini-3-pro-image",
                pacing=pacing,
                fallback_mode=GFLOW_FALLBACK_LOCAL,
                profiles=["acc1", "acc2", "acc3", "acc4"],
            )

            # Image 1: 4 candidates -> acc1 hits 403 -> switches to 3 candidates -> acc2 hits 403 on upscale ->
            # wait: let's fail only acc1 first so we test 4->3 on img1, 3->2 on img2, 2->1 on img3, 1->0 on img4!
            fail_stage_by_profile["acc2"] = None
            fail_stage_by_profile["acc3"] = None
            fail_stage_by_profile["acc4"] = None

            # Image 1: 4 -> acc1 403 -> 3 remaining -> acc2 succeeds
            img1 = client.generate(
                asset_id="AST000001", prompt="p1", aspect_ratio="1:1",
                thinking_level=None, progress=progress_logs.append,
            )
            self.assertIsNotNone(img1)
            self.assertEqual(client.last_used_profile, "acc2")
            self.assertFalse(client.switched_to_local)

            # Image 2: 3 healthy (acc2, acc3, acc4) -> acc2 hits 403 on upscale -> 2 remaining -> acc3 succeeds
            now[0] += 10.0
            fail_stage_by_profile["acc2"] = "upscale"
            img2 = client.generate(
                asset_id="AST000002", prompt="p2", aspect_ratio="1:1",
                thinking_level=None, progress=progress_logs.append,
            )
            self.assertIsNotNone(img2)
            self.assertEqual(client.last_used_profile, "acc3")
            self.assertFalse(client.switched_to_local)

            # Image 3: 2 healthy (acc3, acc4) -> acc3 hits 403 -> 1 remaining -> acc4 succeeds
            now[0] += 10.0
            fail_stage_by_profile["acc3"] = "t2i"
            img3 = client.generate(
                asset_id="AST000003", prompt="p3", aspect_ratio="1:1",
                thinking_level=None, progress=progress_logs.append,
            )
            self.assertIsNotNone(img3)
            self.assertEqual(client.last_used_profile, "acc4")
            self.assertFalse(client.switched_to_local)

            # Image 4: 1 healthy (acc4) -> acc4 hits 403 -> 0 remaining -> MiniMax fallback (returns None)!
            now[0] += 10.0
            fail_stage_by_profile["acc4"] = "t2i"
            img4 = client.generate(
                asset_id="AST000004", prompt="p4", aspect_ratio="1:1",
                thinking_level=None, progress=progress_logs.append,
            )
            self.assertIsNone(img4)
            self.assertTrue(client.switched_to_local)
            self.assertEqual(sleep_calls, [])  # Never blocked waiting during 403 rotation

            # Verify pool degraded cleanly: 4 -> 3 (img1), 3 -> 2 (img2), 2 -> 1 (img3), 1 (img4)
            self.assertEqual(candidate_pool_sizes, [4, 3, 3, 2, 2, 1, 1])

            # Image 5: while all 4 still cooling down, falls back directly without calling gflow CLI
            calls_before_img5 = len(subprocess_calls)
            now[0] += 60.0
            img5 = client.generate(
                asset_id="AST000005", prompt="p5", aspect_ratio="1:1",
                thinking_level=None, progress=progress_logs.append,
            )
            self.assertIsNone(img5)
            self.assertEqual(len(subprocess_calls), calls_before_img5)

            # Check snapshots show all 4 profiles in cooldown_403 with hits_403 == 1
            snap_all_403 = {s["name"]: s for s in client.profile_snapshots()}
            for name in ("acc1", "acc2", "acc3", "acc4"):
                self.assertEqual(snap_all_403[name]["status"], "cooldown_403")
                self.assertEqual(snap_all_403[name]["hits_403"], 1)
                self.assertGreater(snap_all_403[name]["cooldown_remaining_seconds"], 0)

            # Advance clock past acc1's 30-min cooldown (acc1 cooled down at t=1000, so t=2805 unlocks acc1!)
            now[0] = 2805.0
            fail_stage_by_profile["acc1"] = None
            self.assertFalse(client.switched_to_local)
            img6 = client.generate(
                asset_id="AST000006", prompt="p6", aspect_ratio="1:1",
                thinking_level=None, progress=progress_logs.append,
            )
            self.assertIsNotNone(img6)
            self.assertEqual(client.last_used_profile, "acc1")
            snap_after_recover = {s["name"]: s for s in client.profile_snapshots()}
            self.assertEqual(snap_after_recover["acc1"]["status"], "ready")
            self.assertEqual(snap_after_recover["acc1"]["succeeded"], 1)
            self.assertEqual(snap_after_recover["acc2"]["status"], "cooldown_403")


class OrchestratorMultiProfileFallbackTests(unittest.TestCase):
    def test_orchestrator_only_runs_minimax_when_all_4_profiles_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(SOURCE_ROOT / "config", root / "config")
            (root / "data").mkdir(parents=True, exist_ok=True)
            asset1_in = sample_asset("AST000001")
            asset2_in = sample_asset("AST000002")
            asset2_in["theme"] = "Minimal Ceramic Vase"
            asset2_in["icon_1"] = "Ceramic vase"
            queue = sample_queue(asset1_in, asset2_in)

            local_calls: list[str] = []

            def fake_local_generate(*, prompt, aspect_ratio="1:1", on_line=None, **_kw):
                local_calls.append(prompt)
                return _make_2k_png_bytes(4096, 4096)

            # For AST000001: acc1, acc2, acc3 hit 403, acc4 succeeds -> NO local MiniMax call!
            # For AST000002: acc4 also hits 403 -> ALL 4 cooling down -> MiniMax fallback runs!
            acc4_calls = [0]

            def fake_run(cmd, **kwargs):
                subcmd = cmd[2]
                profile = _arg_value(cmd, "--profile")
                if subcmd == "t2i":
                    if profile in {"acc1", "acc2", "acc3"}:
                        return subprocess.CompletedProcess(cmd, 10, "", "PUBLIC_ERROR_UNUSUAL_ACTIVITY")
                    acc4_calls[0] += 1
                    if acc4_calls[0] == 1:
                        return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
                    return subprocess.CompletedProcess(cmd, 10, "", "PUBLIC_ERROR_UNUSUAL_ACTIVITY")
                _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
                return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

            pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
                mock.patch("subprocess.run", side_effect=fake_run),
            ):
                gflow = GFlowImages(
                    "gemini-3-pro-image",
                    pacing=pacing,
                    fallback_mode=GFLOW_FALLBACK_LOCAL,
                    profiles=["acc1", "acc2", "acc3", "acc4"],
                )
                with Registry(root / "data" / "stock_pipeline.sqlite") as registry:
                    pipeline = StockPipeline(
                        project_root=root,
                        registry=registry,
                        image_model="gemini-3-pro-image",
                        metadata_model="gemini-2.5-flash",
                        gflow=gflow,
                        local_fallback_generate=fake_local_generate,
                        local_fallback_model="MiniMax H3 Q8 (4K)",
                        local_fallback_encoder="Q4",
                        local_fallback_resolution="4K",
                        metadata_generate_text=lambda **_kw: json.dumps(sample_model_metadata()),
                        max_attempts=1,
                    )
                    pipeline.run_queue(queue, skip_staging=True)
                    asset1 = registry.get_asset("AST000001")
                    asset2 = registry.get_asset("AST000002")

            self.assertEqual(asset1["image_provider"], "gflow")
            self.assertEqual(asset2["image_provider"], "local")
            self.assertEqual(len(local_calls), 1)
            self.assertIn("Minimal Ceramic Vase", local_calls[0])


class CliLanesAndRecoveryWiringTests(unittest.TestCase):
    def test_run_stock_pipeline_parses_gflow_profiles_flag(self):
        args = run_stock_pipeline.parse_args(["--queue", "q.json", "--gflow-profiles", "acc1, acc2, acc3, acc4"])
        self.assertTrue(args.prefer_gflow)
        self.assertEqual(args.gflow_profiles, ("acc1", "acc2", "acc3", "acc4"))

    def test_run_lanes_forwards_gflow_profiles_to_cloud_lane(self):
        captured: list[dict] = []

        def fake_run_manager(*args, **kwargs):
            captured.append(kwargs)
            return {"status": "COMPLETE", "counts": {}}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(SOURCE_ROOT / "config", root / "config")
            shutil.copytree(SOURCE_ROOT / "schemas", root / "schemas")
            (root / "data").mkdir(parents=True, exist_ok=True)
            incoming = root / "queues" / "incoming"
            incoming.mkdir(parents=True, exist_ok=True)
            (incoming / "adobe_stock_queue_20261204.json").write_text(
                json.dumps(sample_queue(sample_asset("AST000001"))),
                encoding="utf-8",
            )
            _, sources = manager_lanes.preview_queues(root, "2026-12-04T08:00:00+08:00", {})
            run_dir = root / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            manager_lanes.run_lanes(
                root,
                "a" * 40,
                "2026-12-04T08:00:00+08:00",
                run_dir,
                sources,
                route="cloud",
                emit=lambda *_: None,
                should_stop=lambda: False,
                stop_file=root / "stop",
                cdp=None,
                profile=None,
                image_model="gemini-3-pro-image",
                metadata_model="gemini-2.5-flash",
                metadata_provider="vertex",
                temperature=1.0,
                top_p=0.95,
                max_images=None,
                max_workers=1,
                manager=fake_run_manager,
                gflow_profiles=("acc1", "acc2", "acc3", "acc4"),
            )
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["gflow_profiles"], ("acc1", "acc2", "acc3", "acc4"))

    def test_run_recovery_wires_gflow_profiles_into_gflow_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(SOURCE_ROOT / "config", root / "config")
            (root / "data").mkdir(parents=True, exist_ok=True)
            run_dir = root / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            with Registry(root / "data" / "stock_pipeline.sqlite") as reg:
                reg.register_queue(sample_queue(sample_asset("AST000001")))
                reg.set_status_for_test("AST000001", "IMAGE_QC_FAILED")

            events: list[dict] = []
            created_gflow: list[GFlowImages] = []
            real_cls = manager_stats.GFlowImages

            def capture_gflow(*args, **kwargs):
                inst = real_cls(*args, **kwargs)
                created_gflow.append(inst)
                return inst

            def fake_pipeline(**kw):
                return StockPipeline(
                    **kw,
                    image_generate_bytes=lambda **_k: _make_2k_png_bytes(4096, 4096),
                    metadata_generate_text=lambda **_k: json.dumps(sample_model_metadata()),
                    max_attempts=1,
                )

            with (
                mock.patch.object(manager_stats, "GFlowImages", side_effect=capture_gflow),
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value=None),
            ):
                manager_stats.run_recovery(
                    root,
                    run_dir,
                    mode="images",
                    pipeline_factory=fake_pipeline,
                    image_model="gemini-3-pro-image",
                    metadata_model="gemini-2.5-flash",
                    metadata_provider="vertex",
                    prefer_gflow=True,
                    gflow_fallback=GFLOW_FALLBACK_LOCAL,
                    gflow_profiles=("acc1", "acc2", "acc3", "acc4"),
                    emit=events.append,
                )

            self.assertEqual(len(created_gflow), 1)
            self.assertEqual(created_gflow[0].profiles, ("acc1", "acc2", "acc3", "acc4"))
            self.assertTrue(any("gflow_profiles" in ev for ev in events))


class DesktopGuiMultiProfileTests(unittest.TestCase):
    def test_pref_persistence_and_gui_pills_and_worker_args(self):
        import tkinter as tk

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            saved = stock_batch_manager.save_gflow_profiles_pref(tmp_root, "acc1, acc2, acc3, acc4, acc5")
            self.assertEqual(saved, ("acc1", "acc2", "acc3", "acc4", "acc5"))
            loaded = stock_batch_manager.load_gflow_profiles_pref(tmp_root)
            self.assertEqual(loaded, ("acc1", "acc2", "acc3", "acc4", "acc5"))

            try:
                root_tk = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(f"Tk display unavailable: {exc}")
            try:
                root_tk.withdraw()
                with (
                    mock.patch.object(stock_batch_manager, "ROOT", tmp_root),
                    mock.patch.object(stock_batch_manager.Desktop, "poll", lambda self: None),
                ):
                    app = stock_batch_manager.Desktop(root_tk)
                    # Initial load from persisted prefs shows all 5 pills
                    self.assertEqual(app.gflow_profiles_var.get(), "acc1, acc2, acc3, acc4, acc5")
                    self.assertEqual(len(app.gflow_profile_pills), 5)

                    # Simulate live multi-profile status event: 2 healthy, 1 active, 2 hit 403
                    app.update_gflow_profile_status([
                        {"name": "acc1", "status": "ready", "succeeded": 3, "hits_403": 0},
                        {"name": "acc2", "status": "active", "last_stage": "2K 放大中", "last_asset_id": "AST000008"},
                        {"name": "acc3", "status": "cooldown_403", "cooldown_remaining_seconds": 1800, "hits_403": 1},
                        {"name": "acc4", "status": "cooldown_403", "cooldown_remaining_seconds": 900, "hits_403": 2},
                    ])
                    self.assertIn("可用 2/4", app.gflow_pool_summary.cget("text"))
                    self.assertIn("2 个 Hit 403", app.gflow_pool_summary.cget("text"))
                    self.assertIn("Hit 403", app.gflow_profile_pills["acc3"]["label"].cget("text"))
                    self.assertIn("Hit 403×2", app.gflow_profile_pills["acc4"]["label"].cget("text"))
                    self.assertIn("2K 放大中", app.gflow_profile_pills["acc2"]["label"].cget("text"))

                    # Simulate all 4 profiles hitting 403 with local MiniMax fallback selected
                    app.gflow_fallback.set(stock_batch_manager.GFLOW_FALLBACK_LABELS[GFLOW_FALLBACK_LOCAL])
                    app.update_gflow_profile_status([
                        {"name": f"acc{i}", "status": "cooldown_403", "cooldown_remaining_seconds": 1500, "hits_403": 1}
                        for i in range(1, 5)
                    ])
                    summary_all_down = app.gflow_pool_summary.cget("text")
                    self.assertIn("可用 0/4", summary_all_down)
                    self.assertIn("MiniMax 回退", summary_all_down)

                    # Verify start() emits --gflow-profiles for live runs
                    app.offline_test.set(False)
                    app.local_test.set(False)
                    app.gflow_profiles_var.set("acc1, acc2, acc3, acc4")
                    live_launched: list[list[str]] = []
                    with mock.patch.object(app, "read_worker", side_effect=lambda cmd: live_launched.append(cmd)):
                        with mock.patch("threading.Thread") as thread_cls:
                            thread_cls.side_effect = lambda target, args, daemon=True: mock.Mock(
                                start=lambda: target(*args)
                            )
                            app.start()
                    self.assertEqual(len(live_launched), 1)
                    self.assertIn("--gflow-profiles", live_launched[0])
                    idx = live_launched[0].index("--gflow-profiles")
                    self.assertEqual(live_launched[0][idx + 1], "acc1,acc2,acc3,acc4")

                    # Reset active flag and verify start_recovery("images") also forwards --gflow-profiles
                    app.active = False
                    launched_args: list[list[str]] = []
                    with mock.patch.object(app, "read_worker", side_effect=lambda cmd: launched_args.append(cmd)):
                        with mock.patch("threading.Thread") as thread_cls:
                            thread_cls.side_effect = lambda target, args, daemon=True: mock.Mock(
                                start=lambda: target(*args)
                            )
                            app.start_recovery("images")
                    self.assertEqual(len(launched_args), 1)
                    self.assertIn("--gflow-profiles", launched_args[0])
                    ridx = launched_args[0].index("--gflow-profiles")
                    self.assertEqual(launched_args[0][ridx + 1], "acc1,acc2,acc3,acc4")
            finally:
                root_tk.destroy()

    def test_per_profile_cooldown_persists_across_worker_restarts_and_migrates_legacy_format(self):
        wall_now = [1_765_000_000.0]
        mono_now = [500.0]
        called_profiles: list[str] = []

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]
            profile = _arg_value(cmd, "--profile")
            called_profiles.append(f"{subcmd}:{profile}")
            if subcmd == "t2i" and profile == "acc1":
                return subprocess.CompletedProcess(cmd, 10, "", "PUBLIC_ERROR_UNUSUAL_ACTIVITY")
            if subcmd == "t2i":
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(
            upscale_min_seconds=0,
            upscale_max_seconds=0,
            pause_after_images=0,
            activity_min_minutes=30,
            activity_max_minutes=30,
            profile_switch_min_minutes=0,
            profile_switch_max_minutes=0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cd_path = Path(tmp) / "gflow_profile_cooldown.json"
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "wall_time", side_effect=lambda: wall_now[0]),
                mock.patch.object(gflow_image, "monotonic", side_effect=lambda: mono_now[0]),
                mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
                mock.patch("subprocess.run", side_effect=fake_run),
            ):
                worker1 = GFlowImages(
                    "gemini-3-pro-image",
                    pacing=pacing,
                    fallback_mode=GFLOW_FALLBACK_LOCAL,
                    profiles=("acc1", "acc2", "acc3", "acc4"),
                    cooldown_path=cd_path,
                )
                # acc1 hits 403 -> saved to disk -> acc2 succeeds
                img1 = worker1.generate(
                    asset_id="AST000001", prompt="p1", aspect_ratio="1:1",
                    thinking_level=None, progress=lambda *_: None,
                )
                self.assertIsNotNone(img1)
                self.assertEqual(worker1.last_used_profile, "acc2")
                self.assertTrue(cd_path.is_file())

                # Simulate worker restart 2 minutes later: acc1 MUST still be skipped in cooldown!
                wall_now[0] += 120.0
                mono_now[0] = 10.0
                called_profiles.clear()
                worker2 = GFlowImages(
                    "gemini-3-pro-image",
                    pacing=pacing,
                    fallback_mode=GFLOW_FALLBACK_LOCAL,
                    profiles=("acc1", "acc2", "acc3", "acc4"),
                    cooldown_path=cd_path,
                )
                snap2 = {s["name"]: s for s in worker2.profile_snapshots()}
                self.assertEqual(snap2["acc1"]["status"], "cooldown_403")
                self.assertEqual(snap2["acc1"]["hits_403"], 1)
                img2 = worker2.generate(
                    asset_id="AST000002", prompt="p2", aspect_ratio="1:1",
                    thinking_level=None, progress=lambda *_: None,
                )
                self.assertIsNotNone(img2)
                self.assertEqual(worker2.last_used_profile, "acc2")
                self.assertFalse(any(c.endswith(":acc1") for c in called_profiles))

                # Legacy single-profile cooldown file format is also parsed cleanly
                cd_path.write_text(json.dumps({"profile": "acc3", "until": wall_now[0] + 600.0}), encoding="utf-8")
                legacy_map = gflow_image.read_gflow_profile_cooldowns(cd_path, now_epoch=wall_now[0])
                self.assertIn("acc3", legacy_map)
                self.assertEqual(legacy_map["acc3"]["status"], "cooldown_403")

                # After cooldown expires, restarted worker treats acc3 as ready again
                wall_now[0] += 605.0
                expired_map = gflow_image.read_gflow_profile_cooldowns(cd_path, now_epoch=wall_now[0])
                self.assertEqual(expired_map, {})

    def test_thinking_control_unavailable_is_tracked_per_profile(self):
        t2i_cmds: list[tuple[str, bool]] = []
        picked = iter(["acc1", "acc2"])

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]
            profile = _arg_value(cmd, "--profile")
            if subcmd == "t2i":
                has_thinking = "--thinking-level" in cmd
                t2i_cmds.append((profile, has_thinking))
                if profile == "acc1" and has_thinking:
                    return subprocess.CompletedProcess(
                        cmd, 11, "", "renders no thinking-level control for image model"
                    )
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)

        def pick_next(cands):
            target = next(picked)
            return next(s for s in cands if s.name == target)

        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch.object(gflow_image, "choice", side_effect=pick_next),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages("gemini-3-pro-image", pacing=pacing, profiles=("acc1", "acc2", "acc3", "acc4"))
            self.assertIsNotNone(client.generate(
                asset_id="AST000001", prompt="p1", aspect_ratio="1:1",
                thinking_level="LOW", progress=lambda *_: None,
            ))
            self.assertIsNotNone(client.generate(
                asset_id="AST000002", prompt="p2", aspect_ratio="1:1",
                thinking_level="LOW", progress=lambda *_: None,
            ))

        # acc1 retried without --thinking-level, while acc2 still tried with --thinking-level!
        self.assertEqual(t2i_cmds, [("acc1", True), ("acc1", False), ("acc2", True)])

    def test_gui_loads_legacy_txt_pref_and_persisted_cooldown_on_startup(self):
        import time as _time
        import tkinter as tk

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            legacy_txt = tmp_root / stock_batch_manager.GFLOW_PROFILES_LEGACY_TXT_FILE
            legacy_txt.parent.mkdir(parents=True, exist_ok=True)
            legacy_txt.write_text("flow-1， flow-2, flow-3, flow-4\n", encoding="utf-8")

            cd_file = tmp_root / gflow_image.GFLOW_PROFILE_COOLDOWN_FILE
            cd_file.write_text(json.dumps({
                "profiles": {
                    "flow-3": {
                        "status": "cooldown_403",
                        "until": _time.time() + 1200.0,
                        "hits_403": 2,
                        "last_stage": "Hit 403",
                        "last_error": "HTTP 403",
                    }
                }
            }), encoding="utf-8")

            try:
                root_tk = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(f"Tk display unavailable: {exc}")
            try:
                root_tk.withdraw()
                with (
                    mock.patch.object(stock_batch_manager, "ROOT", tmp_root),
                    mock.patch.object(stock_batch_manager.Desktop, "poll", lambda self: None),
                ):
                    app = stock_batch_manager.Desktop(root_tk)
                    # Migrated from gflow_profiles.txt and auto-defaulted fallback to MiniMax!
                    self.assertEqual(app.gflow_profiles_var.get(), "flow-1, flow-2, flow-3, flow-4")
                    self.assertEqual(
                        app.gflow_fallback.get(),
                        stock_batch_manager.GFLOW_FALLBACK_LABELS[GFLOW_FALLBACK_LOCAL],
                    )
                    # Persisted 403 cooldown on flow-3 is visible right on startup!
                    self.assertIn("Hit 403×2", app.gflow_profile_pills["flow-3"]["label"].cget("text"))
                    self.assertIn("可用 3/4", app.gflow_pool_summary.cget("text"))

                    # Live edit trace updates pills immediately without FocusOut
                    app.gflow_profiles_var.set("flow-1, flow-2, flow-3, flow-4, flow-5")
                    self.assertEqual(len(app.gflow_profile_pills), 5)
                    self.assertIn("Hit 403×2", app.gflow_profile_pills["flow-3"]["label"].cget("text"))

                    # Shared gflow_worker_args emits --gflow-fallback local and --gflow-profiles
                    worker_args = app.gflow_worker_args()
                    self.assertEqual(worker_args[worker_args.index("--gflow-fallback") + 1], GFLOW_FALLBACK_LOCAL)
                    self.assertEqual(
                        worker_args[worker_args.index("--gflow-profiles") + 1],
                        "flow-1,flow-2,flow-3,flow-4,flow-5",
                    )
                    self.assertEqual(
                        worker_args[worker_args.index("--gflow-profile-switch") + 1 : worker_args.index("--gflow-profile-switch") + 3],
                        ["3", "5"],
                    )
            finally:
                root_tk.destroy()

    def test_per_profile_pacing_cooldown_rotates_immediately_and_waits_only_when_all_resting(self):
        defaults = GFlowPacing()
        self.assertEqual((defaults.upscale_min_seconds, defaults.upscale_max_seconds), (5, 20))
        self.assertEqual((defaults.profile_switch_min_minutes, defaults.profile_switch_max_minutes), (3, 5))
        with self.assertRaises(ValueError):
            GFlowPacing(profile_switch_min_minutes=6, profile_switch_max_minutes=2)

        now = [1000.0]
        waited_events: list[tuple[str, str, float | None]] = []
        sleep_durations: list[float] = []
        fail_403: set[str] = set()
        stop_flag = [False]

        def fake_sleep(dt: float):
            sleep_durations.append(dt)
            now[0] += dt

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]
            profile = _arg_value(cmd, "--profile")
            if subcmd == "t2i":
                if profile in fail_403:
                    return subprocess.CompletedProcess(cmd, 10, "", "PUBLIC_ERROR_UNUSUAL_ACTIVITY")
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(
            upscale_min_seconds=0,
            upscale_max_seconds=0,
            pause_after_images=0,
            activity_min_minutes=30,
            activity_max_minutes=30,
            profile_switch_min_minutes=2,
            profile_switch_max_minutes=5,
        )

        def fake_randint(lo: int, hi: int) -> int:
            return 180 if (lo, hi) == (120, 300) else lo

        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch.object(gflow_image, "monotonic", side_effect=lambda: now[0]),
            mock.patch.object(gflow_image, "sleep", side_effect=fake_sleep),
            mock.patch.object(gflow_image, "randint", side_effect=fake_randint),
            mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages(
                "gemini-nano-banana-2.1",
                pacing=pacing,
                should_stop=lambda: stop_flag[0],
                fallback_mode=GFLOW_FALLBACK_LOCAL,
                profiles=("p1", "p2"),
            )

            # Image 1: runs immediately on p1, then puts ONLY p1 into 180s per-profile rest (p2 stays ready!).
            img1 = client.generate(
                asset_id="AST000001", prompt="p1", aspect_ratio="1:1",
                thinking_level=None, progress=lambda *_: None,
                on_wait=lambda k, l, d: waited_events.append((k, l, d)),
            )
            self.assertIsNotNone(img1)
            self.assertEqual(client.last_used_profile, "p1")
            self.assertEqual(sum(sleep_durations), 0.0)
            snaps1 = {s["name"]: s for s in client.profile_snapshots()}
            self.assertEqual(snaps1["p1"]["status"], "pacing")
            self.assertEqual(snaps1["p2"]["status"], "ready")

            # Image 2 (30s later): p2 is immediately ready -> ZERO global stall!
            # Even when p2 hits 403, we only wait the remaining 150s for p1's rest to finish, then p1 succeeds!
            now[0] += 30.0
            sleep_durations.clear()
            waited_events.clear()
            fail_403.add("p2")
            img2 = client.generate(
                asset_id="AST000002", prompt="p2", aspect_ratio="1:1",
                thinking_level=None, progress=lambda *_: None,
                on_wait=lambda k, l, d: waited_events.append((k, l, d)),
            )
            self.assertIsNotNone(img2)
            self.assertEqual(client.last_used_profile, "p1")
            self.assertAlmostEqual(sum(sleep_durations), 150.0, places=2)
            rotation_starts = [ev for ev in waited_events if ev[0] == "rotation" and ev[2] is not None]
            rotation_clears = [ev for ev in waited_events if ev[0] == "rotation" and ev[2] is None]
            self.assertEqual(len(rotation_starts), 1)
            self.assertEqual(len(rotation_clears), 1)

            # Image 3: p1 rests 180s -> once p1 wakes and hits 403, ALL profiles are in 403 cooldown ->
            # immediate MiniMax fallback with zero extra sleep!
            now[0] += 180.0
            sleep_durations.clear()
            fail_403.add("p1")
            img3 = client.generate(
                asset_id="AST000003", prompt="p3", aspect_ratio="1:1",
                thinking_level=None, progress=lambda *_: None,
                on_wait=lambda k, l, d: waited_events.append((k, l, d)),
            )
            self.assertIsNone(img3)
            self.assertEqual(sum(sleep_durations), 0.0)

            # Stop request while all profiles are in per-profile pacing raises GFlowDeferred cleanly
            now[0] += 2000.0
            fail_403.clear()
            client._refresh_profiles(now[0])
            for st in client._profile_states.values():
                st.set_cooldown("pacing", 180, now=now[0], stage="间隔休息 3m00s")
            stop_flag[0] = True
            with self.assertRaises(gflow_image.GFlowDeferred):
                client.generate(
                    asset_id="AST000004", prompt="p4", aspect_ratio="1:1",
                    thinking_level=None, progress=lambda *_: None,
                )

    def test_gui_and_cli_persist_and_forward_profile_rotation_cooldown(self):
        import time as _time
        import tkinter as tk

        cli_default = run_stock_pipeline.parse_args(["--queue", "q.json", "--gflow-profiles", "p1,p2,p3,p4"])
        self.assertEqual((cli_default.gflow_upscale_min, cli_default.gflow_upscale_max), (5, 20))
        self.assertEqual((cli_default.gflow_profile_switch_min, cli_default.gflow_profile_switch_max), (3, 5))
        cli_custom = run_stock_pipeline.parse_args([
            "--queue", "q.json", "--gflow-profiles", "p1,p2,p3,p4",
            "--gflow-profile-switch-min", "3", "--gflow-profile-switch-max", "7",
        ])
        self.assertEqual((cli_custom.gflow_profile_switch_min, cli_custom.gflow_profile_switch_max), (3, 7))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            self.assertEqual(stock_batch_manager.load_gflow_profile_switch_pref(tmp_root), (3, 5))
            stock_batch_manager.save_gflow_profiles_pref(tmp_root, "p1, p2, p3, p4")
            stock_batch_manager.save_gflow_profile_switch_pref(tmp_root, 3, 6)
            self.assertEqual(stock_batch_manager.load_gflow_profile_switch_pref(tmp_root), (3, 6))
            # Saving profiles later preserves the saved rotation cooldown range
            stock_batch_manager.save_gflow_profiles_pref(tmp_root, "p1, p2, p3, p4")
            self.assertEqual(stock_batch_manager.load_gflow_profile_switch_pref(tmp_root), (3, 6))

            try:
                root_tk = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(f"Tk display unavailable: {exc}")
            try:
                root_tk.withdraw()
                with (
                    mock.patch.object(stock_batch_manager, "ROOT", tmp_root),
                    mock.patch.object(stock_batch_manager.Desktop, "poll", lambda self: None),
                ):
                    app = stock_batch_manager.Desktop(root_tk)
                    self.assertEqual((app.gflow_values[7].get(), app.gflow_values[8].get()), ("3", "6"))
                    args = app.gflow_worker_args()
                    sw_idx = args.index("--gflow-profile-switch")
                    self.assertEqual(args[sw_idx + 1 : sw_idx + 3], ["3", "6"])
                    act_idx = args.index("--gflow-activity-pause")
                    self.assertEqual(args[act_idx + 1 : act_idx + 3], ["30", "60"])

                    # Live rotation countdown renders in pool summary
                    app.gflow_rotation_deadline = _time.monotonic() + 145.0
                    app._update_gflow_pool_summary(_time.time())
                    self.assertIn("轮转冷却", app.gflow_pool_summary.cget("text"))
            finally:
                root_tk.destroy()


class GFlowAntiWafTests(unittest.TestCase):
    def test_standing_project_reuse_discovery_pinning_stale_invalidation_and_flag_fallback(self):
        calls: list[list[str]] = []
        catalog: dict[str, list[dict]] = {
            "p1": [
                {"project_id": "proj-other-1111", "title": "random"},
                {"project_id": "proj-batch-p1", "title": "stock-batch-p1"},
            ],
            "p2": [],
            "p3": [],
        }
        fail_stale_once = [True]

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            if cmd[1:3] == ["project", "list"]:
                prof = _arg_value(cmd, "--profile")
                return subprocess.CompletedProcess(
                    cmd, 0, json.dumps({"status": "ok", "projects": catalog.get(prof, [])}), ""
                )
            subcmd = cmd[2]
            prof = _arg_value(cmd, "--profile")
            proj = _arg_value(cmd, "--project")
            if subcmd == "t2i":
                if prof == "p2" and proj is None:
                    catalog["p2"] = [{"project_id": "proj-new-p2", "title": "stock-batch-p2"}]
                if prof == "p3" and proj == "proj-stale-p3" and fail_stale_once[0]:
                    fail_stale_once[0] = False
                    return subprocess.CompletedProcess(cmd, 12, "", "Error: Project not found")
                if prof == "p3" and proj is None:
                    catalog["p3"] = [{"project_id": "proj-fresh-p3", "title": "stock-batch-p3"}]
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(
            upscale_min_seconds=0,
            upscale_max_seconds=0,
            pause_after_images=0,
            profile_switch_min_minutes=0,
            profile_switch_max_minutes=0,
        )
        pick_order = iter(["p1", "p2", "p2", "p3"])

        def pick_next(cands):
            target = next(pick_order)
            return next(s for s in cands if s.name == target)

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "gflow_profile_projects.json"
            gflow_image.write_gflow_profile_projects(store, {"p3": "proj-stale-p3"})
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "choice", side_effect=pick_next),
                mock.patch("subprocess.run", side_effect=fake_run),
            ):
                client = GFlowImages(
                    "gemini-3-pro-image",
                    pacing=pacing,
                    profiles=("p1", "p2", "p3"),
                    project_store_path=store,
                )
                for idx in range(4):
                    img = client.generate(
                        asset_id=f"AST00000{idx + 1}",
                        prompt=f"prompt {idx}",
                        aspect_ratio="1:1",
                        thinking_level=None,
                        progress=lambda *_: None,
                    )
                    self.assertIsNotNone(img)

            saved = gflow_image.read_gflow_profile_projects(store)
            self.assertEqual(saved, {"p1": "proj-batch-p1", "p2": "proj-new-p2", "p3": "proj-fresh-p3"})

        t2i_cmds = [c for c in calls if c[1:3] == ["image", "t2i"]]
        upscale_cmds = [c for c in calls if c[1:3] == ["image", "upscale"]]
        # p1 adopted existing stock-batch-p1 project immediately for both t2i & upscale
        self.assertEqual(_arg_value(t2i_cmds[0], "--project"), "proj-batch-p1")
        self.assertEqual(_arg_value(upscale_cmds[0], "--project"), "proj-batch-p1")
        # p2 created with --project-name stock-batch-p2 on first t2i, then pinned for upscale + second t2i
        self.assertIsNone(_arg_value(t2i_cmds[1], "--project"))
        self.assertEqual(_arg_value(t2i_cmds[1], "--project-name"), "stock-batch-p2")
        self.assertEqual(_arg_value(upscale_cmds[1], "--project"), "proj-new-p2")
        self.assertEqual(_arg_value(t2i_cmds[2], "--project"), "proj-new-p2")
        # p3 hit stale project error, invalidated, retried with --project-name stock-batch-p3, pinned fresh
        self.assertEqual(_arg_value(t2i_cmds[3], "--project"), "proj-stale-p3")
        self.assertIsNone(_arg_value(t2i_cmds[4], "--project"))
        self.assertEqual(_arg_value(t2i_cmds[4], "--project-name"), "stock-batch-p3")
        self.assertEqual(_arg_value(upscale_cmds[3], "--project"), "proj-fresh-p3")

        # Unknown --project option degrades cleanly without failing the image
        unknown_calls: list[list[str]] = []

        def fake_unknown_project(cmd, **kwargs):
            unknown_calls.append(list(cmd))
            if cmd[1:3] == ["image", "t2i"] and "--project" in cmd:
                return subprocess.CompletedProcess(cmd, 2, "", "Error: No such option: --project")
            if cmd[1:3] == ["image", "t2i"]:
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        with tempfile.TemporaryDirectory() as tmp:
            store2 = Path(tmp) / "projects.json"
            gflow_image.write_gflow_profile_projects(store2, {"p1": "proj-1"})
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
                mock.patch("subprocess.run", side_effect=fake_unknown_project),
            ):
                client2 = GFlowImages(
                    "gemini-3-pro-image",
                    pacing=pacing,
                    profiles=("p1",),
                    project_store_path=store2,
                )
                img = client2.generate(
                    asset_id="AST000010", prompt="p", aspect_ratio="1:1", thinking_level=None, progress=lambda *_: None
                )
                self.assertIsNotNone(img)
                self.assertTrue(client2._project_flag_unsupported)
                self.assertFalse(any("--project" in c for c in unknown_calls if c[1:3] == ["image", "upscale"]))

    def test_anti_waf_env_vars_and_patchright_exit_24_auto_fallback(self):
        seen_envs: list[dict[str, str]] = []
        logs: list[str] = []
        first_call = [True]

        def fake_run(cmd, **kwargs):
            env = dict(kwargs.get("env") or {})
            seen_envs.append(env)
            if cmd[1:3] == ["image", "t2i"] and first_call[0]:
                first_call[0] = False
                return subprocess.CompletedProcess(cmd, 24, "", "patchright is not installed")
            if cmd[1:3] == ["image", "t2i"]:
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(
            upscale_min_seconds=0,
            upscale_max_seconds=0,
            pause_after_images=0,
            profile_switch_min_minutes=0,
            profile_switch_max_minutes=0,
        )
        with (
            mock.patch.dict("os.environ", {"GFLOW_CLI_BROWSER_ENGINE": "patchright"}, clear=False),
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages(
                "gemini-3-pro-image",
                pacing=pacing,
                profiles=("p1", "p2"),
                browser_visibility="headed",
                browser_engine="patchright",
                transport="ui_automation",
            )
            img = client.generate(
                asset_id="AST000001", prompt="p", aspect_ratio="1:1", thinking_level=None, progress=logs.append
            )
            self.assertIsNotNone(img)
            self.assertEqual(client._effective_browser_engine, "playwright")
            # Zero 403 hits — exit 24 cleanly downgraded and retried immediately
            snaps = {s["name"]: s for s in client.profile_snapshots()}
            self.assertEqual(snaps["p1"]["hits_403"], 0)
            self.assertEqual(snaps["p1"]["succeeded"], 1)

        # Call 1 tried patchright; Call 2 (retry) and Call 3 (upscale) forced playwright even with patchright in os.environ
        self.assertEqual(len(seen_envs), 3)
        self.assertEqual(seen_envs[0]["PYTHONUTF8"], "1")
        self.assertEqual(seen_envs[0]["GFLOW_CLI_BROWSER_VISIBILITY"], "headed")
        self.assertEqual(seen_envs[0]["GFLOW_CLI_BROWSER_ENGINE"], "patchright")
        self.assertEqual(seen_envs[0]["GFLOW_CLI_TRANSPORT"], "ui_automation")
        self.assertEqual(seen_envs[1]["GFLOW_CLI_BROWSER_ENGINE"], "playwright")
        self.assertEqual(seen_envs[2]["GFLOW_CLI_BROWSER_ENGINE"], "playwright")
        self.assertTrue(any("gflow-cli[patchright]" in line for line in logs))

    def test_403_exponential_backoff_and_post_cooldown_probe_lifecycle(self):
        mono_now = [1000.0]
        wall_now = [1_765_000_000.0]
        fail_p1 = [True]
        logs: list[str] = []

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]
            prof = _arg_value(cmd, "--profile")
            if subcmd == "t2i" and prof == "p1" and fail_p1[0]:
                return subprocess.CompletedProcess(cmd, 10, "", "PUBLIC_ERROR_UNUSUAL_ACTIVITY")
            if subcmd == "t2i":
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        pacing = GFlowPacing(
            upscale_min_seconds=0,
            upscale_max_seconds=0,
            pause_after_images=0,
            activity_min_minutes=30,
            activity_max_minutes=30,
            profile_switch_min_minutes=0,
            profile_switch_max_minutes=0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cd_path = Path(tmp) / "gflow_profile_cooldown.json"
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "monotonic", side_effect=lambda: mono_now[0]),
                mock.patch.object(gflow_image, "wall_time", side_effect=lambda: wall_now[0]),
                mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
                mock.patch("subprocess.run", side_effect=fake_run),
            ):
                client = GFlowImages(
                    "gemini-3-pro-image",
                    pacing=pacing,
                    profiles=("p1", "p2"),
                    cooldown_path=cd_path,
                )
                # 1st 403 on p1 -> 1x (30 min) cooldown; p2 finishes image 1
                self.assertIsNotNone(
                    client.generate(asset_id="AST000001", prompt="a", aspect_ratio="1:1", thinking_level=None, progress=logs.append)
                )
                s1 = {s["name"]: s for s in client.profile_snapshots()}["p1"]
                self.assertEqual(s1["status"], "cooldown_403")
                self.assertEqual(s1["consecutive_403"], 1)
                self.assertEqual(s1["backoff_multiplier"], 1)
                self.assertEqual(s1["cooldown_duration_seconds"], 1800)

                # Advance past 30 min -> p1 becomes ready with needs_probe=True
                mono_now[0] += 1805.0
                wall_now[0] += 1805.0
                s_probe = {s["name"]: s for s in client.profile_snapshots()}["p1"]
                self.assertEqual(s_probe["status"], "ready")
                self.assertTrue(s_probe["needs_probe"])
                self.assertEqual(s_probe["last_stage"], "待探针")

                # Probe on p1 hits 403 again -> escalates to 2x (60 min) cooldown and persists backoff
                self.assertIsNotNone(
                    client.generate(asset_id="AST000002", prompt="b", aspect_ratio="1:1", thinking_level=None, progress=logs.append)
                )
                s2 = {s["name"]: s for s in client.profile_snapshots()}["p1"]
                self.assertEqual(s2["status"], "cooldown_403")
                self.assertEqual(s2["consecutive_403"], 2)
                self.assertEqual(s2["backoff_multiplier"], 2)
                self.assertEqual(s2["cooldown_duration_seconds"], 3600)
                self.assertFalse(s2["needs_probe"])
                persisted = gflow_image.read_gflow_profile_cooldowns(cd_path, now_epoch=wall_now[0])
                self.assertEqual(persisted["p1"]["consecutive_403"], 2)
                self.assertEqual(persisted["p1"]["backoff_multiplier"], 2)

                # Advance past 60 min -> p1 enters probe again -> probe SUCCEEDS -> resets backoff to 1x
                mono_now[0] += 3605.0
                wall_now[0] += 3605.0
                fail_p1[0] = False
                self.assertIsNotNone(
                    client.generate(asset_id="AST000003", prompt="c", aspect_ratio="1:1", thinking_level=None, progress=logs.append)
                )
                s3 = {s["name"]: s for s in client.profile_snapshots()}["p1"]
                self.assertEqual(s3["status"], "ready")
                self.assertEqual(s3["consecutive_403"], 0)
                self.assertEqual(s3["backoff_multiplier"], 1)
                self.assertFalse(s3["needs_probe"])
                self.assertTrue(any("post-403 probe succeeded" in line for line in logs))

    def test_cli_recovery_and_gui_anti_waf_controls_and_probe_backoff_pills(self):
        import time as _time
        import tkinter as tk

        # CLI defaults & overrides
        cli_default = run_stock_pipeline.parse_args(["--queue", "q.json"])
        self.assertEqual(cli_default.gflow_browser_visibility, "auto")
        self.assertEqual(cli_default.gflow_browser_engine, "playwright")
        self.assertEqual(cli_default.gflow_transport, "auto")
        self.assertFalse(cli_default.gflow_no_reuse_project)

        cli_custom = run_stock_pipeline.parse_args([
            "--queue", "q.json",
            "--gflow-browser-visibility", "headed",
            "--gflow-browser-engine", "patchright",
            "--gflow-transport", "ui_automation",
            "--gflow-no-reuse-project",
        ])
        self.assertEqual(cli_custom.gflow_browser_visibility, "headed")
        self.assertEqual(cli_custom.gflow_browser_engine, "patchright")
        self.assertEqual(cli_custom.gflow_transport, "ui_automation")
        self.assertTrue(cli_custom.gflow_no_reuse_project)

        # run_recovery forwards all 4 anti-WAF options to GFlowImages
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(SOURCE_ROOT / "config", root / "config")
            (root / "data").mkdir(parents=True, exist_ok=True)
            (root / "output").mkdir(parents=True, exist_ok=True)
            with Registry(root / "data/stock_pipeline.sqlite") as reg:
                reg.register_queue(sample_queue(sample_asset("AST000001")))
                reg.set_status_for_test("AST000001", "IMAGE_QC_FAILED")
            run_dir = root / "output" / "stock_manager" / "runs" / "rec_waf"
            run_dir.mkdir(parents=True, exist_ok=True)
            created: list[GFlowImages] = []
            real_cls = GFlowImages

            def capture(*a, **kw):
                inst = real_cls(*a, **kw)
                created.append(inst)
                return inst

            def fake_pipeline(**kw):
                return StockPipeline(
                    **kw,
                    image_generate_bytes=lambda **_k: _make_2k_png_bytes(4096, 4096),
                    metadata_generate_text=lambda **_k: json.dumps(sample_model_metadata()),
                    max_attempts=1,
                )

            with (
                mock.patch.object(manager_stats, "GFlowImages", side_effect=capture),
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value=None),
            ):
                manager_stats.run_recovery(
                    root, run_dir, mode="images", pipeline_factory=fake_pipeline,
                    image_model="gemini-3-pro-image", metadata_model="gemini-2.5-flash",
                    metadata_provider="vertex", prefer_gflow=True,
                    gflow_fallback=GFLOW_FALLBACK_LOCAL, gflow_profiles=("p1", "p2"),
                    gflow_browser_visibility="headed", gflow_browser_engine="patchright",
                    gflow_transport="ui_automation", gflow_reuse_project=True,
                )
            self.assertEqual(len(created), 1)
            self.assertEqual(created[0].browser_visibility, "headed")
            self.assertEqual(created[0].browser_engine, "patchright")
            self.assertEqual(created[0].transport, "ui_automation")
            self.assertEqual(created[0].project_store_path, root / gflow_image.GFLOW_PROFILE_PROJECTS_FILE)

        # Safety pref persistence + cross-preservation with profiles & switch cooldown + Desktop GUI
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            default_safety = stock_batch_manager.load_gflow_safety_pref(tmp_root)
            self.assertEqual(
                default_safety,
                {"browser_visibility": "auto",
                 "browser_engine": "playwright" if sys.platform == "darwin" else "patchright",
                 "transport": "auto", "reuse_project": True},
            )
            stock_batch_manager.save_gflow_profiles_pref(tmp_root, "p1, p2, p3, p4")
            stock_batch_manager.save_gflow_profile_switch_pref(tmp_root, 3, 6)
            stock_batch_manager.save_gflow_safety_pref(
                tmp_root, browser_visibility="auto", browser_engine="playwright", transport="ui_automation", reuse_project=False
            )
            # Saving profiles again preserves safety prefs & switch prefs!
            stock_batch_manager.save_gflow_profiles_pref(tmp_root, "p1, p2, p3, p4")
            self.assertEqual(stock_batch_manager.load_gflow_profile_switch_pref(tmp_root), (3, 6))
            self.assertEqual(
                stock_batch_manager.load_gflow_safety_pref(tmp_root),
                {"browser_visibility": "auto", "browser_engine": "playwright", "transport": "ui_automation", "reuse_project": False},
            )

            try:
                root_tk = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(f"Tk display unavailable: {exc}")
            try:
                root_tk.withdraw()
                with (
                    mock.patch.object(stock_batch_manager, "ROOT", tmp_root),
                    mock.patch.object(stock_batch_manager, "detect_gflow_patchright", return_value=False),
                    mock.patch.object(stock_batch_manager.Desktop, "poll", lambda self: None),
                ):
                    app = stock_batch_manager.Desktop(root_tk)
                    # Loaded saved safety prefs into UI vars
                    self.assertEqual(app.gflow_browser_visibility.get(), "Auto (推荐)")
                    self.assertEqual(app.gflow_browser_engine.get(), "Playwright (默认)")
                    self.assertEqual(app.gflow_transport.get(), "UI Automation")
                    self.assertFalse(app.gflow_reuse_project.get())
                    args = app.gflow_worker_args()
                    self.assertEqual(args[args.index("--gflow-browser-visibility") + 1], "auto")
                    self.assertEqual(args[args.index("--gflow-browser-engine") + 1], "playwright")
                    self.assertEqual(args[args.index("--gflow-transport") + 1], "ui_automation")
                    self.assertIn("--gflow-no-reuse-project", args)

                    # Switch to Headed + Patchright + reuse project and verify badge + args
                    app.gflow_browser_visibility.set("Headed (强制弹窗)")
                    app.gflow_browser_engine.set("Patchright (推荐)")
                    app.gflow_transport.set("Auto (默认)")
                    app.gflow_reuse_project.set(True)
                    app.save_gflow_safety_input()
                    self.assertIn("未装 patchright", app.gflow_patchright_badge.cget("text"))
                    args2 = app.gflow_worker_args()
                    self.assertEqual(args2[args2.index("--gflow-browser-visibility") + 1], "headed")
                    self.assertEqual(args2[args2.index("--gflow-browser-engine") + 1], "patchright")
                    self.assertEqual(args2[args2.index("--gflow-transport") + 1], "auto")
                    self.assertNotIn("--gflow-no-reuse-project", args2)

                    # Probe pill (both explicit needs_probe and expired cooldown_403) + 2x backoff pill
                    now_ep = _time.time()
                    app.update_gflow_profile_status([
                        {"name": "p1", "status": "ready", "succeeded": 4, "hits_403": 0},
                        {"name": "p2", "status": "ready", "needs_probe": True, "hits_403": 1},
                        {
                            "name": "p3",
                            "status": "cooldown_403",
                            "cooldown_until_epoch": now_ep - 5.0,
                            "hits_403": 1,
                        },
                        {
                            "name": "p4",
                            "status": "cooldown_403",
                            "cooldown_until_epoch": now_ep + 3000.0,
                            "hits_403": 2,
                            "backoff_multiplier": 2,
                        },
                    ])
                    self.assertIn("待探针", app.gflow_profile_pills["p2"]["label"].cget("text"))
                    self.assertIn("待探针", app.gflow_profile_pills["p3"]["label"].cget("text"))
                    self.assertIn("2×退避", app.gflow_profile_pills["p4"]["label"].cget("text"))
                    summary = app.gflow_pool_summary.cget("text")
                    self.assertIn("可用 3/4", summary)
                    self.assertIn("2 个待探针", summary)
                    self.assertIn("1 个 Hit 403", summary)
            finally:
                root_tk.destroy()

    def test_discover_gflow_prefers_active_venv_over_global_shim_and_aligns_patchright_detection(self):
        import os

        script_name = "gflow.exe" if os.name == "nt" else "gflow"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            venv_scripts = base / ".venv" / "Scripts"
            venv_scripts.mkdir(parents=True)
            venv_gflow = venv_scripts / script_name
            venv_gflow.write_text("", encoding="utf-8")

            global_bin = base / ".local" / "bin"
            global_bin.mkdir(parents=True)
            global_gflow = global_bin / script_name
            global_gflow.write_text("", encoding="utf-8")

            # Active venv gflow wins over another real global/uv shim on PATH
            with (
                mock.patch.object(gflow_image.sysconfig, "get_path", return_value=str(venv_scripts)),
                mock.patch.object(gflow_image.shutil, "which", return_value=str(global_gflow)),
            ):
                self.assertEqual(gflow_image.discover_gflow_executable(), str(venv_gflow))

            # Non-file test mocks returned by shutil.which remain untouched
            with (
                mock.patch.object(gflow_image.sysconfig, "get_path", return_value=str(venv_scripts)),
                mock.patch.object(gflow_image.shutil, "which", return_value="gflow-test.exe"),
            ):
                self.assertEqual(gflow_image.discover_gflow_executable(), "gflow-test.exe")

            # detect_gflow_patchright must NOT falsely report True for a global shim without patchright
            # even when the current Python environment has patchright installed
            with (
                mock.patch.object(gflow_image.sysconfig, "get_path", return_value=str(venv_scripts)),
                mock.patch.object(gflow_image.importlib.util, "find_spec", return_value=object()),
                mock.patch.dict("os.environ", {"UV_TOOL_DIR": str(base / "uv_tools"), "APPDATA": str(base / "appdata")}, clear=False),
            ):
                self.assertFalse(gflow_image.detect_gflow_patchright(str(global_gflow)))
                self.assertTrue(gflow_image.detect_gflow_patchright(str(venv_gflow)))

            # Sibling site-packages inside a separate venv is detected accurately
            other_venv = base / "other_venv"
            (other_venv / "Scripts").mkdir(parents=True)
            other_gflow = other_venv / "Scripts" / script_name
            other_gflow.write_text("", encoding="utf-8")
            (other_venv / "Lib" / "site-packages" / "patchright").mkdir(parents=True)
            with (
                mock.patch.object(gflow_image.sysconfig, "get_path", return_value=str(venv_scripts)),
                mock.patch.object(gflow_image.importlib.util, "find_spec", return_value=None),
            ):
                self.assertTrue(gflow_image.detect_gflow_patchright(str(other_gflow)))


class GFlow0120ImprovementsTests(unittest.TestCase):
    def test_direct_http_routing_matrix_and_thinking_level_guard(self):
        # 1) Direct-HTTP eligibility matches gflow-cli 0.120.0 rules
        for aspect in ("1:1", "16:9", "9:16", "4:3", "3:4"):
            self.assertTrue(gflow_image.supports_gflow_direct_http("gemini-nano-banana-2.1", aspect))
            self.assertTrue(gflow_image.supports_gflow_direct_http("nano2", aspect))
        self.assertFalse(gflow_image.supports_gflow_direct_http("nano2", "4:5"))
        self.assertTrue(gflow_image.supports_gflow_direct_http("gemini-nano-banana-3", "9:16"))
        self.assertFalse(gflow_image.supports_gflow_direct_http("gemini-nano-banana-3", "1:1"))
        self.assertFalse(gflow_image.supports_gflow_direct_http("gemini-3-pro-image", "1:1"))
        self.assertIn("direct_http", gflow_image.describe_gflow_route_hint("gemini-nano-banana-2.1"))
        self.assertIn("2026-12-22", gflow_image.describe_gflow_route_hint("gemini-3-pro-image"))

        # 2) --thinking-level is omitted on direct_http routes under transport=auto,
        #    preserved under transport=ui_automation and on non-direct nano3 1:1.
        seen_cmds: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            seen_cmds.append(list(cmd))
            if cmd[2] == "t2i":
                if "--out-file" in cmd:
                    aspect = _arg_value(cmd, "--aspect")
                    size = (1536, 2752) if aspect == "9:16" else (2048, 2048)
                    Path(_arg_value(cmd, "--out-file")).write_bytes(_make_2k_png_bytes(*size))
                return subprocess.CompletedProcess(
                    cmd, 0,
                    json.dumps({"status": "ok", "images": [{"media_name": str(uuid4())}], "route": "direct", "visibility": "headless"}),
                    "",
                )
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"status": "ok", "route": "direct", "visibility": "headless"}), "")

        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        logs: list[str] = []
        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            # nano2 + 1:1 + auto -> omits --thinking-level
            c_auto = GFlowImages("gemini-nano-banana-2.1", pacing=pacing, transport="auto")
            self.assertIsNotNone(c_auto.generate(asset_id="AST1", prompt="p", aspect_ratio="1:1", thinking_level="HIGH", progress=logs.append))
            # nano2 + 1:1 + ui_automation -> keeps --thinking-level high
            c_ui = GFlowImages("gemini-nano-banana-2.1", pacing=pacing, transport="ui_automation")
            self.assertIsNotNone(c_ui.generate(asset_id="AST2", prompt="p", aspect_ratio="1:1", thinking_level="HIGH", progress=logs.append))
            # nano3 + 9:16 + auto -> omits --thinking-level (9:16 is direct_http)
            c_n3_916 = GFlowImages("gemini-nano-banana-3", pacing=pacing, transport="auto")
            self.assertIsNotNone(c_n3_916.generate(asset_id="AST3", prompt="p", aspect_ratio="9:16", thinking_level="MEDIUM", progress=logs.append))
            # nano3 + 1:1 + auto -> keeps --thinking-level medium (1:1 is UI)
            c_n3_11 = GFlowImages("gemini-nano-banana-3", pacing=pacing, transport="auto")
            self.assertIsNotNone(c_n3_11.generate(asset_id="AST4", prompt="p", aspect_ratio="1:1", thinking_level="MEDIUM", progress=logs.append))

        t2i_cmds = [c for c in seen_cmds if c[2] == "t2i"]
        self.assertEqual(len(t2i_cmds), 4)
        self.assertNotIn("--thinking-level", t2i_cmds[0])
        self.assertIn("--json", t2i_cmds[0])
        self.assertNotIn("--output", t2i_cmds[0])
        self.assertEqual(_arg_value(t2i_cmds[1], "--thinking-level"), "high")
        self.assertNotIn("--thinking-level", t2i_cmds[2])
        self.assertEqual(_arg_value(t2i_cmds[3], "--thinking-level"), "medium")
        self.assertTrue(any("omitting --thinking-level" in line for line in logs))

    def test_exit_47_quota_exit_46_consent_and_bare_exit_22_classification(self):
        mono_now = [1000.0]
        wall_now = [1_765_000_000.0]
        logs: list[str] = []
        mode_by_profile = {"p1": "quota", "p2": "cap22", "p3": "ok"}

        def fake_run(cmd, **kwargs):
            subcmd = cmd[2]
            prof = _arg_value(cmd, "--profile")
            if subcmd == "t2i":
                mode = mode_by_profile.get(prof, "ok")
                if mode == "quota":
                    return subprocess.CompletedProcess(cmd, 47, "", "ModelQuotaReachedError: nano2 pool exhausted")
                if mode == "cap22":
                    return subprocess.CompletedProcess(cmd, 22, "", "upscale-unavailable: ServerCancelUnavailableError")
                if mode == "consent":
                    return subprocess.CompletedProcess(cmd, 46, "", "UploadConsentRequiredError: next_action=consent")
                return subprocess.CompletedProcess(
                    cmd, 0,
                    json.dumps({"status": "ok", "images": [{"media_name": str(uuid4())}], "route": "direct", "visibility": "headless"}),
                    "",
                )
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"status": "ok", "route": "direct", "visibility": "headless"}), "")

        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        with tempfile.TemporaryDirectory() as tmp:
            cd_path = Path(tmp) / "cooldown.json"
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "monotonic", side_effect=lambda: mono_now[0]),
                mock.patch.object(gflow_image, "wall_time", side_effect=lambda: wall_now[0]),
                mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
                mock.patch("subprocess.run", side_effect=fake_run),
            ):
                client = GFlowImages(
                    "gemini-nano-banana-2.1",
                    pacing=pacing,
                    profiles=("p1", "p2", "p3"),
                    cooldown_path=cd_path,
                )
                img = client.generate(asset_id="AST000001", prompt="p", aspect_ratio="1:1", thinking_level=None, progress=logs.append)
                self.assertIsNotNone(img)
                self.assertEqual(client.last_used_profile, "p3")

                snaps = {s["name"]: s for s in client.profile_snapshots()}
                # p1 -> exit 47 -> cooldown_quota (60 min), zero 403 hits!
                self.assertEqual(snaps["p1"]["status"], "cooldown_quota")
                self.assertEqual(snaps["p1"]["hits_403"], 0)
                self.assertEqual(snaps["p1"]["cooldown_duration_seconds"], gflow_image.GFLOW_QUOTA_COOLDOWN_MINUTES * 60)
                # p2 -> bare exit 22 -> cooldown_error (5 min, NOT cooldown_403), zero 403 hits!
                self.assertEqual(snaps["p2"]["status"], "cooldown_error")
                self.assertEqual(snaps["p2"]["hits_403"], 0)
                self.assertIn("exit 22", snaps["p2"]["last_stage"])
                self.assertEqual(snaps["p2"]["cooldown_duration_seconds"], gflow_image.GFLOW_RETRY_MINUTES * 60)
                # p3 -> succeeded via direct_http headless
                self.assertEqual(snaps["p3"]["status"], "ready")
                self.assertEqual(snaps["p3"]["last_route"], "direct")
                self.assertEqual(snaps["p3"]["last_visibility"], "headless")

                # Persisted cooldown survives worker restart with cooldown_quota intact
                persisted = gflow_image.read_gflow_profile_cooldowns(cd_path, now_epoch=wall_now[0])
                self.assertEqual(persisted["p1"]["status"], "cooldown_quota")
                self.assertEqual(persisted["p2"]["status"], "cooldown_error")

                # exit 46 (UploadConsentRequiredError) raises immediately without cooling down profile as 403
                mode_by_profile["p3"] = "consent"
                with self.assertRaises(gflow_image.FlowUploadConsentRequired):
                    client.generate(asset_id="AST000002", prompt="p2", aspect_ratio="1:1", thinking_level=None, progress=logs.append)
                snaps_after = {s["name"]: s for s in client.profile_snapshots()}
                self.assertEqual(snaps_after["p3"]["status"], "ready")
                self.assertEqual(snaps_after["p3"]["hits_403"], 0)
                self.assertEqual(snaps_after["p3"]["last_stage"], "需确认上传条款")

                # Single-profile exit 47 pauses gflow cleanly for the run and falls back without 30-60m sleep
                single = GFlowImages("gemini-nano-banana-2.1", pacing=pacing)
                with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 47, "", "ModelQuotaReachedError")) as srun:
                    self.assertIsNone(single.generate(asset_id="AST000003", prompt="p3", aspect_ratio="1:1", thinking_level=None, progress=logs.append))
                    srun.assert_called_once()
                    self.assertEqual(single._retry_at, float("inf"))

    def test_json_output_pins_project_without_project_list_and_retried_adds_waf_cushion(self):
        mono_now = [1000.0]
        calls: list[list[str]] = []
        logs: list[str] = []
        t2i_count = [0]

        def fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            if cmd[2] == "t2i":
                t2i_count[0] += 1
                mid = str(uuid4())
                if t2i_count[0] == 1:
                    payload = {
                        "status": "ok",
                        "project_id": "proj-direct-999",
                        "images": [{"media_name": mid}],
                        "route": "direct",
                        "visibility": "headless",
                        "retried": False,
                    }
                else:
                    payload = {
                        "status": "ok",
                        "project_id": "proj-direct-999",
                        "images": [{"media_name": mid}],
                        "route": "ui",
                        "visibility": "headed",
                        "retried": True,
                    }
                return subprocess.CompletedProcess(cmd, 0, json.dumps(payload) + "\n", "")
            # upscale returns --json with saved file path
            out_dir = _arg_value(cmd, "--out")
            _write_upscaled_file(out_dir, cmd[3], "2k")
            return subprocess.CompletedProcess(
                cmd, 0,
                json.dumps({"status": "ok", "route": "direct", "visibility": "headless", "retried": False}) + "\n",
                "",
            )

        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "projects.json"
            with (
                mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
                mock.patch.object(gflow_image, "monotonic", side_effect=lambda: mono_now[0]),
                mock.patch.object(gflow_image, "choice", side_effect=lambda cands: cands[0]),
                mock.patch("subprocess.run", side_effect=fake_run),
            ):
                client = GFlowImages(
                    "gemini-nano-banana-2.1",
                    pacing=pacing,
                    profiles=("p1", "p2"),
                    project_store_path=store,
                )
                # Image 1: project_id pinned directly from t2i --json (no follow-up `project list`!)
                self.assertIsNotNone(client.generate(asset_id="AST000001", prompt="p", aspect_ratio="1:1", thinking_level=None, progress=logs.append))
                self.assertEqual(gflow_image.read_gflow_profile_projects(store), {"p1": "proj-direct-999"})
                self.assertEqual(sum(1 for c in calls if c[1:3] == ["project", "list"]), 1)  # only initial probe before first t2i

                # Image 2: retried=True triggers early WAF warning + 300s per-profile soft-WAF cushion on p1
                self.assertIsNotNone(client.generate(asset_id="AST000002", prompt="p2", aspect_ratio="1:1", thinking_level=None, progress=logs.append))
                snaps = {s["name"]: s for s in client.profile_snapshots()}
                self.assertEqual(snaps["p1"]["status"], "pacing")
                self.assertEqual(snaps["p1"]["retried_hits"], 1)
                self.assertEqual(snaps["p1"]["last_route"], "direct")  # updated by upscale json
                self.assertGreaterEqual(snaps["p1"]["cooldown_duration_seconds"], gflow_image.GFLOW_RETRIED_PACING_FLOOR_SECONDS)
                self.assertEqual(snaps["p2"]["status"], "ready")
                self.assertTrue(any("early WAF warning" in line for line in logs))
                self.assertTrue(any("fell back to UI automation" in line for line in logs))

    def test_retiring_nano_pro_warning_cron_defaults_and_gui_quota_pacing_pills(self):
        import time as _time
        import tkinter as tk
        from stock_pipeline import cron_runner, cron_scheduler

        # requirements.txt bumped to >=0.120.0
        reqs = (SOURCE_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("gflow-cli>=0.120.0", reqs)

        # Cron defaults switched to browser_visibility=auto, (3, 5) spacing, and nano2 default model
        with tempfile.TemporaryDirectory() as tmp:
            prefs = cron_runner._load_saved_gflow_prefs(Path(tmp))
            self.assertEqual(prefs["browser_visibility"], "auto")
            self.assertEqual((prefs["switch_min"], prefs["switch_max"]), (3, 5))
            self.assertEqual(cron_scheduler.CronJob().image_model, "gemini-nano-banana-2.1")

        # nano-pro emits a one-time deprecation warning with 2026-12-22
        logs: list[str] = []
        pacing = GFlowPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_images=0, profile_switch_min_minutes=0, profile_switch_max_minutes=0)
        def fake_run(cmd, **kwargs):
            if cmd[2] == "t2i":
                return subprocess.CompletedProcess(cmd, 0, f"{uuid4()}\n", "")
            _write_upscaled_file(_arg_value(cmd, "--out"), cmd[3], "2k")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        with (
            mock.patch.object(gflow_image, "discover_gflow_executable", return_value="/fake/gflow"),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            client = GFlowImages("gemini-3-pro-image", pacing=pacing)
            self.assertIsNotNone(client.generate(asset_id="AST1", prompt="p1", aspect_ratio="1:1", thinking_level=None, progress=logs.append))
            self.assertIsNotNone(client.generate(asset_id="AST2", prompt="p2", aspect_ratio="1:1", thinking_level=None, progress=logs.append))
        dep_warnings = [line for line in logs if "2026-12-22" in line]
        self.assertEqual(len(dep_warnings), 1)

        # GUI pills render cooldown_quota ("配额耗尽") and pacing ("间隔休息") cleanly
        try:
            root_tk = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        try:
            root_tk.withdraw()
            with tempfile.TemporaryDirectory() as tmp:
                with (
                    mock.patch.object(stock_batch_manager, "ROOT", Path(tmp)),
                    mock.patch.object(stock_batch_manager.Desktop, "poll", lambda self: None),
                ):
                    app = stock_batch_manager.Desktop(root_tk)
                    now_ep = _time.time()
                    app.update_gflow_profile_status([
                        {"name": "p1", "status": "pacing", "cooldown_until_epoch": now_ep + 180.0},
                        {"name": "p2", "status": "cooldown_quota", "cooldown_until_epoch": now_ep + 3600.0},
                        {"name": "p3", "status": "ready", "succeeded": 2},
                    ])
                    self.assertIn("间隔休息", app.gflow_profile_pills["p1"]["label"].cget("text"))
                    self.assertIn("配额耗尽", app.gflow_profile_pills["p2"]["label"].cget("text"))
                    summary = app.gflow_pool_summary.cget("text")
                    self.assertIn("可用 1/3", summary)
                    self.assertIn("1 个间隔休息", summary)
                    self.assertIn("1 个配额耗尽", summary)
        finally:
            root_tk.destroy()


if __name__ == "__main__":
    unittest.main()
