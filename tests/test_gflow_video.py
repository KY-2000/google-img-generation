from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import stock_pipeline.adobe_csv as adobe_csv
import stock_pipeline.gflow_video as gv
import stock_pipeline.video_qc as vqc
import tools.generate_stock_videos as cli


def _sample_probe(
    *,
    width: int = 1920,
    height: int = 1080,
    duration: float = 8.0,
    fps: str = "24/1",
    has_audio: bool = False,
    size: int = 12_000_000,
) -> dict:
    streams = [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "pix_fmt": "yuv420p",
            "width": width,
            "height": height,
            "duration": f"{duration:.3f}",
            "avg_frame_rate": fps,
            "r_frame_rate": fps,
        }
    ]
    if has_audio:
        streams.append({"codec_type": "audio", "codec_name": "aac"})
    return {
        "streams": streams,
        "format": {
            "duration": f"{duration:.3f}",
            "size": str(size),
        },
    }


def _valid_metadata_json(title: str = "Minimalist Frosted Glass Pastel Motion Background") -> str:
    keywords = [f"keyword{i:02d}" for i in range(1, 39)]
    return json.dumps(
        {
            "title": title,
            "keywords": keywords,
            "category_code": 8,
            "category_name": "Graphic Resources",
            "qc": {
                "image_grounded": True,
                "top10_defensible": True,
                "contains_speculation": False,
                "contains_redundancy": False,
                "commercial_ready": True,
            },
        }
    )


class VideoQCTests(unittest.TestCase):
    def test_parse_frame_rate_and_allow_list(self):
        self.assertAlmostEqual(vqc.parse_frame_rate("24000/1001"), 23.976, places=2)
        self.assertAlmostEqual(vqc.parse_frame_rate("30000/1001"), 29.97, places=2)
        self.assertIsNone(vqc.parse_frame_rate("0/0"))
        self.assertTrue(vqc.is_allowed_fps(24000 / 1001))
        self.assertTrue(vqc.is_allowed_fps(30.0))
        self.assertFalse(vqc.is_allowed_fps(48.0))
        self.assertEqual(vqc.nearest_allowed_fps(48.0), 50.0)
        self.assertEqual(vqc.nearest_allowed_fps(24.2), 24.0)

    def test_inspect_video_passes_valid_hd_and_vertical_4k(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            hd = Path(tmpdir) / "VID000001.mp4"
            hd.write_bytes(b"fake-mp4")
            report_hd = vqc.inspect_video(
                "VID000001",
                hd,
                aspect_ratio="16:9",
                require_no_audio=True,
                probe_data=_sample_probe(width=1920, height=1080, duration=8.0, fps="30000/1001", has_audio=False),
            )
            self.assertTrue(report_hd["all_passed"], report_hd["issues"])
            self.assertTrue(report_hd["audio_stripped"])

            vert_4k = Path(tmpdir) / "VID000002.mp4"
            vert_4k.write_bytes(b"fake-mp4")
            report_v = vqc.inspect_video(
                "VID000002",
                vert_4k,
                aspect_ratio="9:16",
                require_no_audio=True,
                probe_data=_sample_probe(width=2160, height=3840, duration=10.0, fps="24/1", has_audio=False),
            )
            self.assertTrue(report_v["all_passed"], report_v["issues"])

    def test_inspect_video_rejects_720p_short_audio_and_nonstandard_fps(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad = Path(tmpdir) / ("V" * 31 + ".mp4")
            bad.write_bytes(b"fake-mp4")
            report = vqc.inspect_video(
                "VID_BAD",
                bad,
                aspect_ratio="16:9",
                require_no_audio=True,
                probe_data=_sample_probe(width=1280, height=720, duration=4.0, fps="48/1", has_audio=True),
            )
            self.assertFalse(report["all_passed"])
            self.assertFalse(report["resolution_valid"])
            self.assertFalse(report["duration_valid"])
            self.assertFalse(report["fps_valid"])
            self.assertFalse(report["audio_stripped"])
            self.assertFalse(report["filename_valid"])
            self.assertGreaterEqual(len(report["issues"]), 5)


class GFlowVideoRunnerTests(unittest.TestCase):
    def test_pre_submit_validation_guards(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            frame = Path(tmpdir) / "start.png"
            frame.write_bytes(b"png")

            # Valid omni-1.2-flash 1080p seamless loop
            warnings = gv.validate_video_generation_request(
                mode="i2v",
                model="omni-1.2-flash",
                aspect_ratio="16:9",
                duration=10,
                scale="1080p",
                initial_frame=frame,
                loop=True,
                max_credits=50,
            )
            self.assertEqual(warnings, [])

            # Retiring model produces warning
            retiring_warnings = gv.validate_video_generation_request(
                mode="t2v",
                model="omni-flash",
                aspect_ratio="16:9",
                duration=8,
                scale="1080p",
            )
            self.assertEqual(len(retiring_warnings), 1)
            self.assertIn("2026-12-05", retiring_warnings[0])

            # Reject veo-lite + 1080p (no 1080p export on Flow)
            with self.assertRaisesRegex(ValueError, "does not offer 1080p"):
                gv.validate_video_generation_request(
                    mode="t2v",
                    model="veo-lite",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="1080p",
                )

            # Reject 720p scale for Adobe Stock
            with self.assertRaisesRegex(ValueError, "720p is rejected"):
                gv.validate_video_generation_request(
                    mode="t2v",
                    model="omni-1.2-flash",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="720p",
                )

            # Reject < 5s clip
            with self.assertRaisesRegex(ValueError, "at least 5s"):
                gv.validate_video_generation_request(
                    mode="t2v",
                    model="omni-1.2-flash",
                    aspect_ratio="16:9",
                    duration=4,
                    scale="1080p",
                )

            # Reject loop/end_frame > 10s
            with self.assertRaisesRegex(ValueError, "cannot exceed 10s"):
                gv.validate_video_generation_request(
                    mode="i2v",
                    model="omni-1.2-flash",
                    aspect_ratio="16:9",
                    duration=12,
                    scale="1080p",
                    initial_frame=frame,
                    loop=True,
                )

    def test_generate_i2v_loop_upscale_and_activity_retry(self):
        media_id = "12345678-1234-5678-1234-567812345678"
        calls: list[list[str]] = []
        sleeps: list[float] = []
        attempts = {"gen": 0}

        def fake_subprocess_run(cmd, **_kwargs):
            calls.append(list(cmd))
            if "--help" in cmd:
                if "upscale" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="Usage: gflow video upscale MEDIA_ID --scale TEXT --out-dir PATH", stderr=""
                    )
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="Usage: gflow video i2v --initial-frame PATH --out-dir PATH",
                    stderr="",
                )
            if "i2v" in cmd:
                attempts["gen"] += 1
                if attempts["gen"] == 1:
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="PUBLIC_ERROR_UNUSUAL_ACTIVITY")
                return subprocess.CompletedProcess(cmd, 0, stdout=f"{media_id}\n", stderr="")
            if "upscale" in cmd:
                out_idx = cmd.index("--out-dir") + 1
                out_dir = Path(cmd[out_idx]) / "videos" / "proj1"
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / f"{media_id}_1080p.mp4").write_bytes(b"upscaled-1080p-bytes")
                return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")
            raise AssertionError(f"unexpected command: {cmd}")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            frame = tmp / "keyframe.png"
            frame.write_bytes(b"png")
            dest = tmp / "out" / "raw.mp4"

            runner = gv.GFlowVideos(
                model="omni-1.2-flash",
                scale="1080p",
                max_credits=40,
                pacing=gv.GFlowVideoPacing(
                    upscale_min_seconds=0,
                    upscale_max_seconds=0,
                    pause_after_videos=0,
                    activity_min_minutes=1,
                    activity_max_minutes=1,
                ),
                executable="gflow",
                sleep_fn=sleeps.append,
            )
            with mock.patch.object(gv.subprocess, "run", side_effect=fake_subprocess_run):
                with mock.patch.object(gv, "monotonic", side_effect=[0.0, 0.0, 100.0, 100.0, 100.0]):
                    res = runner.generate(
                        asset_id="VID000001",
                        prompt="gentle looping ripples",
                        output_path=dest,
                        mode="i2v",
                        aspect_ratio="16:9",
                        duration=8,
                        initial_frame=frame,
                        loop=True,
                        progress=lambda _msg: None,
                    )

            self.assertEqual(res.media_id, media_id)
            self.assertEqual(dest.read_bytes(), b"upscaled-1080p-bytes")
            self.assertEqual(sleeps, [1])
            i2v_calls = [c for c in calls if "i2v" in c and "--help" not in c]
            self.assertEqual(len(i2v_calls), 2)  # 1st hit unusual activity, 2nd succeeded
            self.assertIn("--initial-frame", i2v_calls[0])
            self.assertIn("--end-frame", i2v_calls[0])
            self.assertIn("--max-credits", i2v_calls[0])
            self.assertEqual(i2v_calls[0][i2v_calls[0].index("--end-frame") + 1], str(frame))


class GenerateStockVideosCLITests(unittest.TestCase):
    def test_example_queue_passes_dry_run_and_end_to_end_pipeline(self):
        example_queue = Path(__file__).resolve().parents[1] / "queues" / "video" / "video_queue.example.json"
        dry = cli.run_video_queue(queue_path=example_queue, dry_run=True, progress=lambda _m: None)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["total"], 3)
        self.assertEqual(dry["failed"], 0)

        generated_ids: list[str] = []
        metadata_calls: list[str] = []

        class FakeVideoRunner:
            def generate(self, *, asset_id, output_path, model, mode, scale, aspect_ratio, duration, **_kw):
                generated_ids.append(asset_id)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(f"raw-{asset_id}".encode("utf-8"))
                return gv.GFlowVideoResult(
                    media_id=f"uuid-{asset_id}",
                    output_path=output_path,
                    model=model,
                    mode=mode,
                    scale=scale,
                    aspect_ratio=aspect_ratio,
                    duration=duration,
                )

        def fake_prepare(src: Path, dst: Path, **_kw) -> Path:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes() + b"-no-audio")
            return dst

        def fake_inspect(asset_id: str, path: Path, *, aspect_ratio: str | None = None, require_no_audio: bool = True):
            w, h = (1080, 1920) if aspect_ratio == "9:16" else (1920, 1080)
            return vqc.inspect_video(
                asset_id,
                path,
                aspect_ratio=aspect_ratio,
                require_no_audio=require_no_audio,
                probe_data=_sample_probe(width=w, height=h, duration=8.0, fps="24/1", has_audio=False),
            )

        def fake_sheet(_video: Path, sheet_path: Path, **_kw) -> Path:
            sheet_path.parent.mkdir(parents=True, exist_ok=True)
            sheet_path.write_bytes(b"fake-jpg-sheet")
            return sheet_path

        def fake_meta(**kwargs) -> str:
            metadata_calls.append(kwargs["asset_id"])
            return _valid_metadata_json(title=f"Commercial Stock Video {kwargs['asset_id']}")

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "vid_run"
            summary = cli.run_video_queue(
                queue_path=example_queue,
                output_dir=out_dir,
                video_runner=FakeVideoRunner(),
                prepare_fn=fake_prepare,
                inspect_fn=fake_inspect,
                contact_sheet_fn=fake_sheet,
                metadata_fn=fake_meta,
                progress=lambda _m: None,
            )
            self.assertEqual(summary["succeeded"], 3)
            self.assertEqual(summary["failed"], 0)
            self.assertEqual(generated_ids, ["VID000001", "VID000002", "VID000003"])
            self.assertEqual(metadata_calls, ["VID000001", "VID000002", "VID000003"])

            csv_path = Path(summary["csv_path"])
            staging_dir = Path(summary["staging_dir"])
            self.assertTrue(csv_path.is_file())
            adobe_csv.validate_csv_videos(csv_path, staging_dir)
            rows = adobe_csv.read_adobe_csv(csv_path)
            self.assertEqual([r["Filename"] for r in rows], ["VID000001.mp4", "VID000002.mp4", "VID000003.mp4"])

            # Resume run must reuse all 3 videos and all 3 validated metadata files without regenerating
            generated_ids.clear()
            metadata_calls.clear()
            summary2 = cli.run_video_queue(
                queue_path=example_queue,
                output_dir=out_dir,
                resume=True,
                video_runner=FakeVideoRunner(),
                prepare_fn=fake_prepare,
                inspect_fn=fake_inspect,
                contact_sheet_fn=fake_sheet,
                metadata_fn=fake_meta,
                progress=lambda _m: None,
            )
            self.assertEqual(summary2["succeeded"], 3)
            self.assertEqual(generated_ids, [])
            self.assertEqual(metadata_calls, [])

    def test_sanitize_video_metadata_tags_strips_false_orientation_4k_and_loop(self):
        parsed = {
            "keywords": ["espresso", "vertical video", "4k", "seamless loop", "slow motion", "copy space"]
        }
        cleaned = cli.sanitize_video_metadata_tags(
            parsed,
            qc_report={"width": 1920, "height": 1080},
            aspect_ratio="16:9",
            loop=False,
        )
        self.assertEqual(cleaned["keywords"], ["espresso", "slow motion", "copy space"])

        cleaned_vert = cli.sanitize_video_metadata_tags(
            {"keywords": ["olive shadow", "widescreen", "vertical video", "4k", "seamless loop"]},
            qc_report={"width": 2160, "height": 3840},
            aspect_ratio="9:16",
            loop=True,
        )
        self.assertEqual(cleaned_vert["keywords"], ["olive shadow", "vertical video", "4k", "seamless loop"])

    def test_video_draft_upload_reuses_playwright_uploader_without_file_type(self):
        from stock_pipeline.adobe_uploader import build_upload_command

        cmd = build_upload_command(
            Path("staging/adobe_stock_video_metadata.csv"),
            Path("staging"),
            cdp="http://127.0.0.1:9222",
            file_type=None,
            timeout_ms=300000,
            local_cdp_files=True,
        )
        self.assertNotIn("--file-type", cmd)
        self.assertIn("--mark-ai", cmd)
        self.assertIn("--save-work", cmd)
        self.assertIn("--local-cdp-files", cmd)
        self.assertEqual(cmd[cmd.index("--timeout") + 1], "300000")

        example_queue = Path(__file__).resolve().parents[1] / "queues" / "video" / "video_queue.example.json"
        upload_calls: list[dict] = []

        class FakeRunner:
            def generate(self, *, asset_id, output_path, model, mode, scale, aspect_ratio, duration, **_kw):
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(b"mp4")
                return gv.GFlowVideoResult(
                    media_id=f"uuid-{asset_id}", output_path=output_path,
                    model=model, mode=mode, scale=scale, aspect_ratio=aspect_ratio, duration=duration,
                )

        with tempfile.TemporaryDirectory() as tmpdir:
            summary = cli.run_video_queue(
                queue_path=example_queue,
                output_dir=Path(tmpdir) / "run",
                upload_draft=True,
                cdp="http://127.0.0.1:9222",
                video_runner=FakeRunner(),
                prepare_fn=lambda src, dst, **_kw: (dst.parent.mkdir(parents=True, exist_ok=True), dst.write_bytes(b"clean"), dst)[2],
                inspect_fn=lambda aid, p, aspect_ratio=None, require_no_audio=True: vqc.inspect_video(
                    aid, p, aspect_ratio=aspect_ratio, require_no_audio=require_no_audio,
                    probe_data=_sample_probe(
                        width=1080 if aspect_ratio == "9:16" else 1920,
                        height=1920 if aspect_ratio == "9:16" else 1080,
                    ),
                ),
                contact_sheet_fn=lambda _v, s, **_kw: (s.parent.mkdir(parents=True, exist_ok=True), s.write_bytes(b"jpg"), s)[2],
                metadata_fn=lambda **kw: _valid_metadata_json(title=f"Stock Video {kw['asset_id']}"),
                upload_fn=lambda root, staging, **kw: upload_calls.append({"staging": staging, **kw}),
                progress=lambda _m: None,
            )
            self.assertTrue(summary["uploaded_draft"])
            self.assertEqual(len(upload_calls), 1)
            self.assertEqual(upload_calls[0]["cdp"], "http://127.0.0.1:9222")
            self.assertFalse(upload_calls[0]["dry_run"])

    def test_r2v_validation_args_and_selected_stop_events(self):
        media_id = "22345678-1234-5678-1234-567812345678"
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            ref1 = tmp / "ref1.png"
            ref2 = tmp / "ref2.png"
            ref1.write_bytes(b"png1")
            ref2.write_bytes(b"png2")

            # Valid r2v with 2 references on omni-1.2-flash
            self.assertEqual(
                gv.validate_video_generation_request(
                    mode="r2v",
                    model="omni-1.2-flash",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="1080p",
                    reference_images=[ref1, ref2],
                ),
                [],
            )

            # Planning draft mode allows missing media inputs before user attaches them
            self.assertEqual(
                gv.validate_video_generation_request(
                    mode="r2v",
                    model="omni-1.2-flash",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="1080p",
                    reference_images=[],
                    check_files_exist=False,
                    require_media_inputs=False,
                ),
                [],
            )

            # Runtime validation requires at least one reference image
            with self.assertRaisesRegex(ValueError, "at least one reference_images"):
                gv.validate_video_generation_request(
                    mode="r2v",
                    model="omni-1.2-flash",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="1080p",
                    reference_images=[],
                )

            # Reject exceeding model ref_cap (veo-lite cap is 3)
            with self.assertRaisesRegex(ValueError, "at most 3 reference"):
                gv.validate_video_generation_request(
                    mode="r2v",
                    model="veo-lite",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="4k",
                    reference_images=[ref1, ref2, ref1, ref2],
                )

            # Reject veo-quality (ref_cap == 0)
            with self.assertRaisesRegex(ValueError, "does not support reference images"):
                gv.validate_video_generation_request(
                    mode="r2v",
                    model="veo-quality",
                    aspect_ratio="16:9",
                    duration=8,
                    scale="1080p",
                    reference_images=[ref1],
                )

            # Verify GFlowVideos.generate builds r2v command with repeated --ref flags
            seen_cmds: list[list[str]] = []

            def fake_r2v_run(cmd, **_kw):
                seen_cmds.append(list(cmd))
                if "--help" in cmd:
                    if "upscale" in cmd:
                        return subprocess.CompletedProcess(cmd, 0, stdout="--scale --out-dir", stderr="")
                    return subprocess.CompletedProcess(cmd, 0, stdout="Usage: gflow video r2v --ref PATH --out-dir PATH", stderr="")
                if "r2v" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout=f"{media_id}\n", stderr="")
                if "upscale" in cmd:
                    out_dir = Path(cmd[cmd.index("--out-dir") + 1]) / "videos" / "p1"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    (out_dir / f"{media_id}_1080p.mp4").write_bytes(b"r2v-1080p")
                    return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")
                raise AssertionError(cmd)

            runner = gv.GFlowVideos(
                model="omni-1.2-flash",
                scale="1080p",
                pacing=gv.GFlowVideoPacing(upscale_min_seconds=0, upscale_max_seconds=0, pause_after_videos=0),
                executable="gflow",
            )
            out_mp4 = tmp / "out_r2v.mp4"
            with mock.patch.object(gv.subprocess, "run", side_effect=fake_r2v_run):
                res = runner.generate(
                    asset_id="VID000010",
                    prompt="smooth studio rotation around ceramic mug",
                    output_path=out_mp4,
                    mode="r2v",
                    aspect_ratio="16:9",
                    duration=8,
                    reference_images=[ref1, ref2],
                    progress=lambda _m: None,
                )
            self.assertEqual(res.mode, "r2v")
            self.assertEqual(out_mp4.read_bytes(), b"r2v-1080p")
            r2v_cmd = next(c for c in seen_cmds if "r2v" in c and "--help" not in c)
            self.assertEqual(r2v_cmd.count("--ref"), 2)
            self.assertIn(str(ref1), r2v_cmd)
            self.assertIn(str(ref2), r2v_cmd)

            # Verify run_video_queue selected_asset_ids, on_event, and graceful should_stop
            q_path = tmp / "r2v_queue.json"
            q_path.write_text(
                json.dumps(
                    {
                        "run_id": "VID_R2V_TEST",
                        "videos": [
                            {
                                "asset_id": "VID000010",
                                "theme": "Ceramic Mug R2V Clip",
                                "mode": "r2v",
                                "model": "omni-1.2-flash",
                                "aspect_ratio": "16:9",
                                "duration": 8,
                                "scale": "1080p",
                                "reference_images": [str(ref1), str(ref2)],
                                "prompt": "Locked studio shot animating ceramic mug in soft warm morning light, no text.",
                            },
                            {
                                "asset_id": "VID000011",
                                "theme": "Second Skipped Clip",
                                "mode": "t2v",
                                "model": "omni-1.2-flash",
                                "aspect_ratio": "16:9",
                                "duration": 8,
                                "scale": "1080p",
                                "prompt": "Locked static shot of linen curtains swaying gently, no text.",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            events: list[dict] = []
            seen_refs: list[list[Path]] = []

            class FakeR2VRunner:
                def generate(self, *, asset_id, output_path, model, mode, scale, aspect_ratio, duration, reference_images=None, **_kw):
                    seen_refs.append(list(reference_images or []))
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(b"mp4")
                    return gv.GFlowVideoResult(
                        media_id=f"u-{asset_id}", output_path=output_path,
                        model=model, mode=mode, scale=scale, aspect_ratio=aspect_ratio, duration=duration,
                    )

            summary = cli.run_video_queue(
                queue_path=q_path,
                output_dir=tmp / "run_out",
                selected_asset_ids={"VID000010"},
                on_event=events.append,
                video_runner=FakeR2VRunner(),
                prepare_fn=lambda src, dst, **_kw: (dst.parent.mkdir(parents=True, exist_ok=True), dst.write_bytes(b"clean"), dst)[2],
                inspect_fn=lambda aid, p, aspect_ratio=None, require_no_audio=True: vqc.inspect_video(
                    aid, p, aspect_ratio=aspect_ratio, require_no_audio=require_no_audio,
                    probe_data=_sample_probe(width=1920, height=1080),
                ),
                contact_sheet_fn=lambda _v, s, **_kw: (s.parent.mkdir(parents=True, exist_ok=True), s.write_bytes(b"jpg"), s)[2],
                metadata_fn=lambda **kw: _valid_metadata_json(title=f"R2V Video {kw['asset_id']}"),
                progress=lambda _m: None,
            )
            self.assertEqual(summary["status"], "COMPLETE")
            self.assertEqual(summary["total"], 1)
            self.assertEqual(summary["succeeded"], 1)
            self.assertEqual(len(seen_refs[0]), 2)
            self.assertTrue(any(ev.get("asset_id") == "VID000010" for ev in events))

            stopped_summary = cli.run_video_queue(
                queue_path=q_path,
                output_dir=tmp / "run_stopped",
                should_stop=lambda: True,
                video_runner=FakeR2VRunner(),
                progress=lambda _m: None,
            )
            self.assertEqual(stopped_summary["status"], "STOPPED")
            self.assertTrue(stopped_summary["stopped"])
            self.assertEqual(stopped_summary["succeeded"], 0)


if __name__ == "__main__":
    unittest.main()
