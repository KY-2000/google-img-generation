from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run_stock_pipeline
import stock_pipeline.gflow_image as gi
import stock_pipeline.queue_planner as qp
import tools.generate_stock_videos as video_cli
import tools.plan_stock_queue as planner_cli
from stock_pipeline.contracts import load_topic_queue
from stock_pipeline.manager_queues import discover
from stock_pipeline.queue_ids import prepare_queue_asset_ids
from stock_pipeline.registry import Registry


REPO_ROOT = Path(__file__).resolve().parents[1]


def _copy_repo_contracts(dest_root: Path) -> None:
    (dest_root / "schemas").mkdir(parents=True, exist_ok=True)
    (dest_root / "config" / "prompts").mkdir(parents=True, exist_ok=True)
    for name in ("topic_queue.schema.json", "finder_candidates.schema.json"):
        shutil.copy2(REPO_ROOT / "schemas" / name, dest_root / "schemas" / name)
    for name in (
        "planner_image_commercial_bg_v1.txt",
        "planner_image_icon_set_v1.txt",
        "planner_video_v1.txt",
    ):
        shutil.copy2(REPO_ROOT / "config" / "prompts" / name, dest_root / "config" / "prompts" / name)
    for name in ("camera_motions.json", "visual_styles.json"):
        shutil.copy2(REPO_ROOT / "config" / name, dest_root / "config" / name)


def _sample_trends_report(*, gprop: str = "") -> dict:
    return {
        "generated_at": "2026-12-02T01:54:21+08:00",
        "backend": "trendspyg",
        "settings": {
            "geo": "US",
            "explore_geos": ["US", "GB"],
            "timeframe": "today 12-m",
            "gprop": gprop,
        },
        "stats": {"rate_limited": False},
        "discover_highlights": {
            "rss_candidates": [
                {
                    "geo": "US",
                    "title": "winter botanical wreath",
                    "approx_traffic": "5000+",
                    "commercial_fit": "CANDIDATE",
                    "commercial_reason": "visual cue",
                },
                {
                    "geo": "GB",
                    "title": "celebrity news headline",
                    "approx_traffic": "20000+",
                    "commercial_fit": "REVIEW",
                    "commercial_reason": "general trend",
                },
                {
                    "geo": "DE",
                    "title": "football match",
                    "approx_traffic": "50000+",
                    "commercial_fit": "NOISE",
                    "commercial_reason": "sports",
                },
            ],
            "radar_ranked": [
                {"keyword": "reels background", "latest": 35, "mean": 10.5, "momentum_pct": 420.0},
                {"keyword": "botanical wallpaper", "latest": 44, "mean": 30.0, "momentum_pct": 52.0},
            ],
            "related_rising": [
                {"seed_keyword": "stock footage", "query": "4k stock footage", "formatted_value": "+150%"}
            ],
            "category_rising": [
                {"category_name": "Visual Art & Design", "query": "linen paper texture", "formatted_value": "+220%"}
            ],
        },
        "related_queries": {
            "stock footage": {
                "status": "ok",
                "top": [
                    {"query": "stock footage", "value": 100},
                    {"query": "rain stock footage", "value": 72},
                ],
                "rising": [],
            }
        },
        "regional_explore": {
            "GB": {
                "radar_ranked": [
                    {"keyword": "aesthetic background video", "latest": 38, "mean": 20.0, "momentum_pct": 140.0}
                ],
                "related_rising": [
                    {"seed_keyword": "b roll", "query": "coffee b roll", "formatted_value": "+180%"}
                ],
                "related_queries": {},
            }
        },
    }


def _sample_bg_items() -> list[dict]:
    return [
        {
            "domain": "Commercial Background",
            "theme": "Artisan sourdough fermentation workshop bakery banner",
            "source_type": "TREND_COMMERCIAL",
            "topic_score": 91,
            "palette": "warm parchment, crust amber, sage green, soft charcoal, cream",
            "aspect_ratio": "16:9",
            "prompt": (
                "Create one wide 16:9 commercial editorial gouache illustration background for an artisan "
                "sourdough bread fermentation workshop website banner. On the far right third, depict a "
                "grounded pale oak baker bench with one plain unbranded glass starter jar, a woven banneton "
                "basket dusted lightly with flour, and a linen cloth. Keep the entire left 58 percent as a "
                "continuous calm warm parchment plaster wall with subtle matte paper texture for headline copy. "
                "No text, no logos, no people, no faces, no watermarks, no 4-panel grid."
            ),
            "negative_prompt": "text, bakery sign, brand labels, hands, people, 3D render, collage grid, cluttered left wall",
            "research": {
                "buyer_persona": "Independent artisan bakery and culinary workshop host",
                "buyer_use_case": "Website hero banner for baking classes",
                "trend_signal": "culinary lifestyle demand",
                "differentiation_reason": "Grounded starter jar and banneton setup with generous left copy space",
                "art_direction": "Matte editorial gouache on lightly grained cotton paper",
                "copy_space": "Left 58% quiet parchment wall",
                "metadata_seed_keywords": ["sourdough", "baking workshop", "artisan bakery", "copy space", "illustration"],
            },
        },
        {
            "domain": "Commercial Background",
            "theme": "Indoor ceramic potting bench spring botanical studio poster",
            "source_type": "SEASONAL_COMMERCIAL",
            "topic_score": 89,
            "palette": "warm terracotta, dusty sage, bone white, muted ochre, slate",
            "aspect_ratio": "9:16",
            "prompt": (
                "Illustrate one tall 9:16 commercial vertical poster background for a spring indoor plant "
                "potting and botanical care workshop. In the lower quarter only, depict a simple wooden studio "
                "bench with two plain unbranded terracotta planters, a modest brass mister, and one neat "
                "potting trowel with soft morning window light. Reserve the upper 60 percent as a smooth "
                "uninterrupted bone-white matte limewash wall with mobile-safe top margins for event typography. "
                "No text, no labels, no logos, no people, no watermarks, no 3D render."
            ),
            "negative_prompt": "text, plant tags, garden center logos, crowded upper wall, human hands, photography",
            "research": {
                "buyer_persona": "Urban plant shop and botanical studio",
                "buyer_use_case": "Vertical mobile story and workshop registration poster",
                "trend_signal": "botanical wallpaper + seasonal spring lead window",
                "differentiation_reason": "Calm potting bench silhouette instead of busy tropical foliage wallpaper",
                "art_direction": "Tactile cut-paper and gouache illustration",
                "copy_space": "Upper 60% bone-white limewash wall",
                "metadata_seed_keywords": ["indoor plants", "potting workshop", "botanical", "vertical poster", "copy space"],
            },
        },
    ]


def _sample_video_items() -> list[dict]:
    return [
        {
            "theme": "Warm Sunlight Dappled Eucalyptus Shadows Swaying on Linen Wall",
            "category_hint": "reels_backdrop",
            "aspect_ratio": "9:16",
            "duration": 8,
            "prompt": (
                "Locked static tripod vertical 9:16 shot of a warm off-white raw linen textured wall "
                "illuminated by soft late-afternoon golden sunlight. Gentle eucalyptus leaf shadows sway "
                "smoothly across the upper corner while the central and lower wall remain clean uncluttered "
                "copy space for social typography. Natural shadow softness, steady exposure, zero flicker. "
                "No text, no logos, no watermarks, no people, no camera shake, no sudden cuts."
            ),
            "trend_signal": "reels background +420% momentum",
            "buyer_use_case": "Instagram Reels and Shorts aesthetic typography backdrop",
        },
        {
            "theme": "Slow Motion Amber Raindrops Sliding Down Cafe Window Glass",
            "category_hint": "broll_lifestyle",
            "aspect_ratio": "16:9",
            "duration": 8,
            "prompt": (
                "Locked macro tripod horizontal 16:9 shot in smooth slow motion of clear raindrops gliding "
                "gently down a clean glass windowpane against warm softly blurred amber bokeh street lights "
                "at dusk. Calm continuous fluid droplet motion with quiet left-side negative space for titles, "
                "authentic glass refraction, cinematic warm-cool depth of field, zero flicker. "
                "No text, no logos, no people, no watermarks, no camera shake, no sudden cuts."
            ),
            "trend_signal": "rain stock footage top query",
            "buyer_use_case": "Cozy ambient lifestyle and lofi video B-roll",
        },
    ]


class QueuePlannerHelpersTests(unittest.TestCase):
    def test_extract_json_payload_handles_agy_envelopes_fences_and_errors(self):
        structured = json.dumps({"status": "ok", "structured_output": {"batch_notes": "ok", "items": [{"a": 1}]}})
        self.assertEqual(qp.extract_json_payload(structured)["items"], [{"a": 1}])

        fenced_in_resp = json.dumps(
            {
                "conversation_id": "abc",
                "response": 'Sure! Here you go:\n```json\n{"batch_notes": "ok", "items": [{"b": 2}]}\n```',
            }
        )
        self.assertEqual(qp.extract_json_payload(fenced_in_resp)["items"], [{"b": 2}])

        err_env = json.dumps({"is_error": True, "error": "auth expired"})
        with self.assertRaisesRegex(qp.PlannerError, "auth expired"):
            qp.extract_json_payload(err_env)

    def test_compact_trends_reports_filters_rss_noise_and_merges_regional(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            report_path = Path(tmpdir) / "google_trends_video_20261202.json"
            report_path.write_text(json.dumps(_sample_trends_report(gprop="youtube")), encoding="utf-8")
            compact = qp.compact_trends_reports([report_path])

            self.assertEqual([r["title"] for r in compact["rss_candidates"]], ["winter botanical wreath"])
            radar_kws = [r["keyword"] for r in compact["radar_ranked"]]
            self.assertIn("reels background", radar_kws)
            self.assertIn("aesthetic background video", radar_kws)
            rising_queries = [r["query"] for r in compact["related_rising"]]
            self.assertIn("4k stock footage", rising_queries)
            self.assertIn("coffee b roll", rising_queries)
            top_queries = [r["query"] for r in compact["related_top"]]
            self.assertIn("rain stock footage", top_queries)

    def test_theme_conflict_detection_catches_exact_and_near_duplicates(self):
        existing = [
            "Slow Motion Espresso Pour into Clear Glass over Ice Cubes B-Roll",
            "Home window air-sealing and draft-proofing service banner",
        ]
        self.assertIsNotNone(
            qp.find_theme_conflict("slow motion espresso pour over ice cubes in clear glass", existing)
        )
        self.assertIsNotNone(
            qp.find_theme_conflict("Home Window Air-Sealing and Draft-Proofing Service Banner", existing)
        )
        self.assertIsNone(
            qp.find_theme_conflict("Slow Motion Matcha Whisking in Ceramic Bowl", existing)
        )


class QueuePlannerEndToEndTests(unittest.TestCase):
    def setUp(self):
        qp._CLI_HELP_CACHE.clear()

    def test_plan_image_commercial_background_with_agy_and_batch_manager_compat(self):
        self.enterContext(mock.patch("stock_pipeline.asset_ranges.bounds", return_value=(1000000, 4999999)))
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)

            # Seed existing Trends, style ref, and SQLite history
            trends_dir = root / "work_io" / "topic_finder"
            trends_dir.mkdir(parents=True)
            (trends_dir / "google_trends_20261202_r010000.json").write_text(
                json.dumps(_sample_trends_report()), encoding="utf-8"
            )
            style_dir = root / "work_io" / "style_refs" / "image"
            style_dir.mkdir(parents=True)
            (style_dir / "gouache_grammar.md").write_text(
                "Use tactile matte gouache and keep 58% quiet plaster copy space.", encoding="utf-8"
            )
            db = root / "data" / "stock_pipeline.sqlite"
            with Registry(db) as reg:
                reg.register_queue(
                    {
                        "run_id": "TF_EXISTING_01",
                        "topic_finder_version": "TF_V1",
                        "generated_at": "2026-11-01T10:00:00+08:00",
                        "assets": [
                            {
                                "asset_id": "AST000010",
                                "domain": "Cybersecurity",
                                "theme": "Phishing Awareness",
                                "source_type": "EVERGREEN",
                                "topic_score": 90,
                                "topic_bucket": "APPROVED",
                                "icon_1": "Email",
                                "icon_2": "Lock",
                                "icon_3": "Alert",
                                "icon_4": "Shield",
                                "palette": "blue teal",
                                "status": "APPROVED",
                                "topic_finder_version": "TF_V1",
                            }
                        ],
                    }
                )

            calls: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                calls.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="Usage: agy [options]\n  --output-format <fmt>\n  --json-schema <path>\n  --model <m>\n  -p <prompt>\n", stderr=""
                    )
                envelope = {
                    "status": "ok",
                    "structured_output": {"batch_notes": "Two fresh editorial backgrounds", "items": _sample_bg_items()},
                }
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(envelope), stderr="")

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="commercial_background",
                count=2,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_run,
                progress=lambda _: None,
            )

            self.assertIsNotNone(result.output_path)
            assert result.output_path is not None
            self.assertEqual(result.output_path.parent, root / "queues" / "incoming")
            self.assertEqual(result.style_ref_files, ["gouache_grammar.md"])
            self.assertEqual(result.existing_theme_count, 1)

            # Verify written queue is unnumbered & accepted by Batch Manager discover()
            raw_queue = json.loads(result.output_path.read_text(encoding="utf-8"))
            self.assertTrue(all("asset_id" not in asset for asset in raw_queue["assets"]))
            sources = discover(root, "2026-12-02T02:20:00+08:00")
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0].error, "")
            self.assertEqual(sources[0].queue_type, "PRODUCTION")

            # Verify run_stock_pipeline's AST ID allocator assigns consecutive IDs cleanly
            assigned = prepare_queue_asset_ids(result.output_path, root, db)
            self.assertEqual(assigned, ["AST1000000", "AST1000001"])
            loaded = load_topic_queue(result.output_path)
            self.assertEqual([a["asset_id"] for a in loaded["assets"]], ["AST1000000", "AST1000001"])

    def test_plan_image_icon_set_retries_once_when_first_attempt_duplicates_history(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            inc = root / "queues" / "incoming"
            inc.mkdir(parents=True)
            (inc / "existing_icons.json").write_text(
                json.dumps(
                    {
                        "run_id": "TF_OLD",
                        "topic_finder_version": "TF_V1",
                        "generated_at": "2026-11-15T10:00:00+08:00",
                        "assets": [{"theme": "Solar Home Battery Storage"}],
                    }
                ),
                encoding="utf-8",
            )

            attempt_counter = {"n": 0}

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                attempt_counter["n"] += 1
                if attempt_counter["n"] == 1:
                    items = [
                        {
                            "domain": "Energy",
                            "theme": "Solar Home Battery Storage",  # Duplicate!
                            "source_type": "EVERGREEN",
                            "topic_score": 88,
                            "icon_1": "Solar panel",
                            "icon_2": "Wall battery",
                            "icon_3": "Power meter",
                            "icon_4": "Energy plug",
                            "palette": "teal ochre",
                            "research": {"buyer_use_case": "energy brochure"},
                        }
                    ]
                else:
                    items = [
                        {
                            "domain": "Urban Mobility",
                            "theme": "Electric Cargo Bike Delivery",
                            "source_type": "TREND",
                            "topic_score": 90,
                            "icon_1": "Cargo bicycle",
                            "icon_2": "Parcel box",
                            "icon_3": "Charging dock",
                            "icon_4": "Route pin",
                            "palette": "forest green, warm sand, charcoal",
                            "research": {"buyer_use_case": "last-mile delivery app"},
                        }
                    ]
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "icons", "items": items})}),
                    stderr="",
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="icon_set",
                count=1,
                allow_no_trends=True,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_run,
                progress=lambda _: None,
            )
            self.assertEqual(result.attempts, 2)
            assert result.queue is not None
            self.assertEqual(result.queue["assets"][0]["theme"], "Electric Cargo Bike Delivery")
            self.assertNotIn("prompt", result.queue["assets"][0])

    def test_plan_video_queue_with_agy_cmd_brief_file_and_schema_fallback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            trends_dir = root / "work_io" / "topic_finder"
            trends_dir.mkdir(parents=True)
            (trends_dir / "google_trends_video_20261202_r015142.json").write_text(
                json.dumps(_sample_trends_report(gprop="youtube")), encoding="utf-8"
            )
            vq_dir = root / "queues" / "video"
            vq_dir.mkdir(parents=True)
            (vq_dir / "video_queue.example.json").write_text(
                json.dumps(
                    {
                        "run_id": "VID_PILOT",
                        "videos": [{"asset_id": "VID000003", "theme": "Slow Motion Espresso Pour"}],
                    }
                ),
                encoding="utf-8",
            )
            out_meta = root / "output" / "stock_videos" / "VID_PREV" / "assets" / "VID000005" / "metadata.json"
            out_meta.parent.mkdir(parents=True)
            out_meta.write_text(json.dumps({"title": "Abstract Frosted Glass Wave"}), encoding="utf-8")

            invocations: list[list[str]] = []

            def fake_run(cmd, **kwargs):
                invocations.append(list(cmd))
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="--output-format --json-schema --model -p", stderr=""
                    )
                if "--json-schema" in cmd:
                    return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="error: unknown option --json-schema")
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps(
                        {"status": "ok", "response": json.dumps({"batch_notes": "video batch", "items": _sample_video_items()})}
                    ),
                    stderr="",
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="video",
                count=2,
                planner="agy",
                executable="C:/Users/me/AppData/Roaming/npm/agy.cmd",
                run_fn=fake_run,
                progress=lambda _: None,
            )
            self.assertIsNotNone(result.output_path)
            assert result.output_path is not None and result.queue is not None
            self.assertEqual([v["asset_id"] for v in result.queue["videos"]], ["VID000006", "VID000007"])

            # Verify .cmd triggered brief-file mode and fell back after --json-schema error
            non_help = [c for c in invocations if "--help" not in c]
            self.assertEqual(len(non_help), 2)
            self.assertIn("--json-schema", non_help[0])
            self.assertNotIn("--json-schema", non_help[1])
            prompt_arg = non_help[1][non_help[1].index("-p") + 1]
            self.assertIn("work_io/topic_finder/planner_briefs/", prompt_arg)

            # Generated video queue must pass generate_stock_videos dry-run cleanly
            dry = video_cli.run_video_queue(queue_path=result.output_path, dry_run=True, progress=lambda _: None)
            self.assertEqual(dry["total"], 2)
            self.assertEqual(dry["failed"], 0)

    def test_agy_quota_switches_to_codex(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _copy_repo_contracts(root)
            calls = []

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, "--output-last-message", "")
                calls.append(cmd[0])
                if cmd[0] == "agy-test":
                    return subprocess.CompletedProcess(cmd, 3, "", "Individual quota reached.")
                out = Path(cmd[cmd.index("--output-last-message") + 1])
                out.write_text(json.dumps({"batch_notes": "fallback", "items": _sample_bg_items()}))
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch.object(qp, "discover_cli_executable", return_value="codex-test"):
                result = qp.plan_stock_queue(
                    project_root=root, kind="image", image_type="commercial_background",
                    count=2, allow_no_trends=True, planner="agy", executable="agy-test",
                    run_fn=fake_run, progress=lambda _: None,
                )
            self.assertEqual(calls, ["agy-test", "codex-test"])
            self.assertEqual(len(result.queue["assets"]), 2)

    def test_codex_nested_research_schema(self):
        for style, size in [("icon_set", 4), ("icon_set", 6), ("commercial_background", 4)]:
            schema = qp.build_planner_output_schema(kind="image", image_type=style,
                                                    count=12, icons_per_image=size)
            strict = qp._strict_codex_schema(schema)
            item = strict["properties"]["items"]["items"]
            for obj in [strict, item, item["properties"]["research"]]:
                self.assertFalse(obj["additionalProperties"])
                self.assertEqual(set(obj["required"]), set(obj["properties"]))
            self.assertEqual(strict["properties"]["items"]["minItems"], 12)

    def test_codex_error_survives_warning(self):
        proc = subprocess.CompletedProcess([], 1, json.dumps({
            "type": "turn.failed", "error": {"message": "Invalid schema for response_format"}}),
            "WARNING: " + "x" * 800)
        self.assertEqual(qp._codex_failure(proc), "Invalid schema for response_format")
        proc.stdout = ""
        proc.stderr += "\nError: failed to initialize"
        self.assertEqual(qp._codex_failure(proc), "Error: failed to initialize")

    def test_plan_with_codex_uses_stdin_and_output_last_message(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            seen_stdin: list[str] = []

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout="--ephemeral --output-schema --output-last-message", stderr=""
                    )
                seen_stdin.append(kwargs.get("input") or "")
                out_path = Path(cmd[cmd.index("--output-last-message") + 1])
                out_path.write_text(
                    json.dumps({"batch_notes": "codex videos", "items": _sample_video_items()}),
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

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
            self.assertEqual(len(seen_stdin), 1)
            self.assertIn("PLANNING BRIEF", seen_stdin[0])
            assert result.queue is not None and result.output_path is not None
            self.assertEqual([v["asset_id"] for v in result.queue["videos"]], ["VID000001", "VID000002"])
            self.assertFalse(result.output_path.name.startswith("agy_"))

    def test_dry_run_prompt_cli_builds_brief_without_calling_subprocess(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            with mock.patch.object(planner_cli, "PROJECT_ROOT", root):
                rc = planner_cli.main(["--kind", "video", "--dry-run-prompt", "--allow-no-trends", "--quiet"])
            self.assertEqual(rc, 0)
            briefs = list((root / "work_io" / "topic_finder" / "planner_briefs").glob("brief_video_*.json"))
            self.assertEqual(len(briefs), 1)


class ImageCliGflowUpgradeTests(unittest.TestCase):
    def test_run_stock_pipeline_gflow_flags_and_validation(self):
        args = run_stock_pipeline.parse_args(
            ["--queue", "queues/incoming/test.json", "--gflow-only", "--max-images", "4"]
        )
        self.assertTrue(args.prefer_gflow)
        self.assertTrue(args.gflow_only)
        self.assertEqual(args.max_images, 4)

        with self.assertRaises(SystemExit):
            run_stock_pipeline.parse_args(
                ["--queue", "queues/incoming/test.json", "--gflow-only", "--image-model", "nanobanana2"]
            )

        with self.assertRaises(SystemExit):
            run_stock_pipeline.parse_args(["--queue", "queues/incoming/test.json", "--max-images", "0"])

    def test_gflow_images_allow_fallback_false_raises_instead_of_returning_none(self):
        client = gi.GFlowImages("gemini-3-pro-image", allow_fallback=False)
        client._executable = None
        with self.assertRaisesRegex(RuntimeError, "gflow executable was not found"):
            client.generate(
                asset_id="AST000001",
                prompt="test",
                aspect_ratio="16:9",
                thinking_level=None,
                progress=lambda _: None,
            )


class ManualPlannerAndGuiHandoffTests(unittest.TestCase):
    def setUp(self):
        qp._CLI_HELP_CACHE.clear()

    def test_manual_topic_idea_draft_mode_and_web_research_guardrails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            seen_prompts: list[str] = []

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                seen_prompts.append(cmd[cmd.index("-p") + 1])
                envelope = {
                    "status": "SUCCESS",
                    "response": json.dumps(
                        {"batch_notes": "Matcha ceramic editorial concepts", "items": _sample_bg_items()}
                    ),
                }
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(envelope), stderr="")

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="commercial_background",
                count=2,
                use_latest_trends=False,
                allow_no_trends=True,
                user_topic_idea="春日极简日系抹茶与手工陶瓷杯商业背景",
                enable_web_research=True,
                write_output=False,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_run,
                progress=lambda _: None,
            )

            self.assertIsNone(result.output_path)
            self.assertIsNotNone(result.queue)
            self.assertEqual(result.user_topic_idea, "春日极简日系抹茶与手工陶瓷杯商业背景")
            self.assertTrue(result.web_research_enabled)
            self.assertFalse((root / "queues" / "incoming").exists())
            self.assertEqual(len(seen_prompts), 1)
            self.assertIn("USER MANUAL TOPIC MANDATE", seen_prompts[0])
            self.assertIn("春日极简日系抹茶与手工陶瓷杯商业背景", seen_prompts[0])
            self.assertIn("OPTIONAL WEB RESEARCH ENABLED", seen_prompts[0])
            self.assertIn("NEVER scrape or access stock.adobe.com", seen_prompts[0])

    def test_parse_trends_keywords_and_manual_trends_research(self):
        self.assertEqual(
            qp.parse_trends_keywords("matcha ceramic， spring botanical;\nMatcha Ceramic, linen texture"),
            ["matcha ceramic", "spring botanical", "linen texture"],
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            collector = mock.Mock()
            collector.collect.return_value = _sample_trends_report()
            report_path, summary, warnings = qp.run_manual_trends_research(
                root,
                keywords="matcha ceramic, linen texture",
                geo="US",
                collector=collector,
                progress=lambda _: None,
            )
            self.assertTrue(report_path.is_file())
            self.assertTrue(report_path.name.startswith("google_trends_manual_"))
            self.assertEqual(warnings, [])
            self.assertTrue(summary["radar_ranked"])
            call_kwargs = collector.collect.call_args.kwargs
            self.assertEqual(call_kwargs["keywords"], ["matcha ceramic", "linen texture"])
            self.assertFalse(call_kwargs["include_rss"])
            self.assertTrue(call_kwargs["include_related"])

    def test_validate_and_save_edited_image_queue_is_discoverable_by_batch_manager(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            draft = {
                "run_id": "TF_MANUAL_BG_OLD",
                "topic_finder_version": qp.PLANNER_VERSION,
                "generated_at": "2026-12-01T10:00:00+08:00",
                "research": {"planner": "agy", "image_type": "commercial_background", "batch_notes": "notes"},
                "assets": [
                    {
                        "asset_id": "AST000999",
                        "asset_type": "commercial_background",
                        "domain": "Culinary & Hospitality",
                        "theme": "Edited Matcha Ceramic Cup Banner",
                        "source_type": "TREND_COMMERCIAL",
                        "topic_score": 91,
                        "topic_bucket": "APPROVED",
                        "palette": "warm cream, matcha green, stoneware clay",
                        "status": "APPROVED",
                        "topic_finder_version": qp.PLANNER_VERSION,
                        "prompt": (
                            "16:9 editorial matte gouache illustration with a handcrafted stoneware matcha bowl "
                            "on the right third and 60 percent quiet warm cream linen copy space on the left, "
                            "soft morning window light, no text, no logos."
                        ),
                        "negative_prompt": "text, logos, watermarks, faces",
                        "aspect_ratio": "16:9",
                        "resolution": "4K",
                        "remove_background": False,
                    }
                ],
            }
            saved = qp.validate_and_save_image_queue(root, draft)
            self.assertEqual(saved.parent, root / "queues" / "incoming")
            self.assertTrue(saved.name.startswith("agy_manual_image_bg_"))

            codex_draft = json.loads(json.dumps(draft))
            codex_draft["research"]["planner"] = "codex"
            codex_saved = qp.validate_and_save_image_queue(root, codex_draft)
            self.assertTrue(codex_saved.name.startswith("manual_image_bg_"))
            codex_saved.unlink()
            persisted = json.loads(saved.read_text(encoding="utf-8"))
            self.assertNotIn("asset_id", persisted["assets"][0])
            self.assertNotEqual(persisted["run_id"], "TF_MANUAL_BG_OLD")

            sources = discover(root, "2026-12-02T03:20:00+08:00")
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0].error, "")
            self.assertEqual(sources[0].queue_type, "PRODUCTION")

            bad = json.loads(saved.read_text(encoding="utf-8"))
            bad["assets"][0]["prompt"] = "too short"
            with self.assertRaisesRegex(qp.PlannerValidationError, "Prompt is too short"):
                qp.validate_and_save_image_queue(root, bad)

    def test_execute_manual_plan_falls_back_when_trends_fails_and_supports_cancel(self):
        from stock_pipeline import manager_planner as mp

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            captured: dict[str, object] = {}

            def failing_trends(*_args, **_kwargs):
                raise RuntimeError("429 rate limited")

            def fake_planner(**kwargs):
                captured.update(kwargs)
                return qp.PlannerRunResult(
                    kind="image",
                    image_type="commercial_background",
                    planner="agy",
                    output_path=None,
                    brief_path=root / "brief.json",
                    queue={"research": {"batch_notes": "Focus on tactile linen"}, "assets": _sample_bg_items()},
                    trends_files=[],
                    style_ref_files=[],
                    existing_theme_count=12,
                    attempts=1,
                    trends_summary={"radar_ranked": [], "related_rising": []},
                    user_topic_idea=kwargs["user_topic_idea"],
                    web_research_enabled=kwargs["enable_web_research"],
                )

            outcome = mp.execute_manual_plan(
                project_root=root,
                user_idea="极简奶油风亚麻纹理背景",
                trends_keywords="linen texture",
                trends_mode="auto",
                trends_geo="US",
                image_type="commercial_background",
                count=2,
                aspect_ratios="16:9,9:16",
                planner="agy",
                enable_web_research=True,
                trends_runner=failing_trends,
                planner_runner=fake_planner,
                progress=lambda _: None,
            )
            self.assertFalse(captured["write_output"])
            self.assertTrue(captured["allow_no_trends"])
            self.assertTrue(captured["enable_web_research"])
            self.assertTrue(outcome["trends_warnings"])
            summary = mp.format_research_summary(
                outcome["result"],
                trends_note=outcome["trends_note"],
                trends_warnings=outcome["trends_warnings"],
            )
            self.assertIn("已开启联网补充调研", summary)
            self.assertIn("Focus on tactile linen", summary)
            self.assertIn("买家画像", mp.format_asset_research(_sample_bg_items()[0]))

            with self.assertRaises(qp.PlannerCancelledError):
                mp.execute_manual_plan(
                    project_root=root,
                    user_idea="test",
                    trends_keywords="",
                    trends_mode="skip",
                    trends_geo="US",
                    image_type="commercial_background",
                    count=1,
                    aspect_ratios="16:9",
                    planner="agy",
                    enable_web_research=False,
                    should_stop=lambda: True,
                    progress=lambda _: None,
                )

    def test_desktop_handoff_planned_queue_switches_tab_disables_test_modes_and_preselects(self):
        import stock_batch_manager

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            queue_path = root / "queues" / "incoming" / "manual_image_bg_20261202_r032000.json"
            queue_path.parent.mkdir(parents=True)
            queue_path.write_text("{}", encoding="utf-8")

            desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
            desktop.active = False
            desktop.pushing = False
            desktop.pending_preselect_queue = None
            desktop.main_tabs = mock.Mock()
            desktop.batch_frame = object()
            desktop.offline_test = mock.Mock()
            desktop.local_test = mock.Mock()
            desktop.append = mock.Mock()
            desktop.refresh_start_button = mock.Mock()
            desktop.refresh_generation_entries = mock.Mock()
            desktop.reset_asset_cards = mock.Mock()
            desktop.start = mock.Mock()

            with mock.patch.object(stock_batch_manager, "ROOT", root):
                stock_batch_manager.Desktop.handoff_planned_queue(desktop, queue_path)

            desktop.main_tabs.select.assert_called_once_with(desktop.batch_frame)
            desktop.offline_test.set.assert_called_once_with(False)
            desktop.local_test.set.assert_called_once_with(False)
            self.assertEqual(desktop.pending_preselect_queue, "queues/incoming/manual_image_bg_20261202_r032000.json")
            desktop.start.assert_called_once()

            # When Batch Manager is already running, handoff must not interrupt or double-start
            desktop.active = True
            desktop.start.reset_mock()
            desktop.pending_preselect_queue = None
            with mock.patch.object(stock_batch_manager, "ROOT", root):
                stock_batch_manager.Desktop.handoff_planned_queue(desktop, queue_path)
            desktop.start.assert_not_called()
            self.assertIsNone(desktop.pending_preselect_queue)

    def test_expanded_image_types_flexible_ratios_and_non_square_icon_set(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            seen_prompts: list[str] = []

            def fake_pattern_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                seen_prompts.append(cmd[cmd.index("-p") + 1])
                items = [
                    {
                        "domain": "Patterns & Surface Design",
                        "theme": "Botanical Pressed Olive Seamless Pattern",
                        "source_type": "EVERGREEN_COMMERCIAL",
                        "topic_score": 92,
                        "palette": "sage green, warm linen, soft ochre, charcoal",
                        "aspect_ratio": "1:1",
                        "prompt": (
                            "1:1 full-bleed seamless repeating watercolor botanical pattern featuring hand-painted "
                            "olive twigs and tiny buds evenly distributed across a warm linen surface, balanced tiling "
                            "edges, zero text, zero logos."
                        ),
                        "negative_prompt": "text, logos, seams, borders, faces",
                        "research": {"buyer_use_case": "fabric and stationery wrap"},
                    },
                    {
                        "domain": "Patterns & Surface Design",
                        "theme": "Terracotta Geometric Tile Wallpaper Repeat",
                        "source_type": "TREND_COMMERCIAL",
                        "topic_score": 89,
                        "palette": "terracotta, cream, muted clay, deep slate",
                        "aspect_ratio": "3:4",
                        "prompt": (
                            "3:4 full-bleed seamless repeating matte gouache geometric Mediterranean tile pattern "
                            "in terracotta and cream with subtle handmade paper grain, balanced edge-to-edge repeat, "
                            "zero text, zero watermarks."
                        ),
                        "negative_prompt": "text, logos, watermark, faces",
                        "research": {"buyer_use_case": "book covers and gift wrap"},
                    },
                ]
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"response": json.dumps({"batch_notes": "pattern pack", "items": items})}), stderr=""
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="seamless_pattern",
                count=2,
                aspect_ratios="1:1,3:4",
                allow_no_trends=True,
                use_latest_trends=False,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_pattern_run,
                progress=lambda _: None,
            )
            self.assertIn("SEAMLESS REPEATING PATTERN", seen_prompts[0])
            assert result.queue is not None and result.output_path is not None
            self.assertIn("_pattern_", result.output_path.name)
            self.assertEqual([a["aspect_ratio"] for a in result.queue["assets"]], ["1:1", "3:4"])
            self.assertEqual(result.queue["assets"][0]["research"]["content_style"], "seamless_pattern")
            sources = discover(root, "2026-12-02T11:15:00+08:00")
            self.assertEqual(sources[0].error, "")

            def fake_wide_icon_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                items = [
                    {
                        "domain": "Clean Tech",
                        "theme": "Smart Microgrid Monitoring Icons",
                        "source_type": "TREND",
                        "topic_score": 90,
                        "icon_1": "Solar roof",
                        "icon_2": "Battery pack",
                        "icon_3": "Smart meter",
                        "icon_4": "Grid node",
                        "palette": "teal, warm sand, navy",
                        "aspect_ratio": "16:9",
                        "research": {"buyer_use_case": "slide header icon row"},
                    }
                ]
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"response": json.dumps({"batch_notes": "wide icons", "items": items})}), stderr=""
                )

            icon_result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="icon_set",
                count=1,
                aspect_ratios="16:9,4:3",
                allow_no_trends=True,
                use_latest_trends=False,
                write_output=False,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_wide_icon_run,
                progress=lambda _: None,
            )
            assert icon_result.queue is not None
            self.assertEqual(icon_result.queue["assets"][0]["aspect_ratio"], "16:9")
            saved_icon = qp.validate_and_save_image_queue(root, icon_result.queue)
            self.assertTrue(saved_icon.is_file())

    def test_unlimited_count_auto_chunks_and_deduplicates_across_batches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            chunk_sizes_seen: list[int] = []
            existing_seen_per_chunk: list[list[str]] = []
            serial = {"n": 0}
            adjectives = [
                "Amber", "Breezy", "Cedar", "Dusk", "Eucalyptus", "Fluted", "Gilded", "Hazel", "Indigo", "Juniper",
                "Kiln", "Linen", "Misty", "Nordic", "Ochre", "Pebble", "Quartz", "Russet", "Saffron", "Travertine",
                "Umber", "Velvet", "Willow", "Yarrow", "Zephyr",
            ]
            nouns = [
                "Arch", "Bowl", "Ceramic", "Drapery", "Ewer", "Foliage", "Glass", "Hearth", "Ink", "Jar",
                "Kettle", "Leaf", "Mortar", "Niche", "Olive", "Plinth", "Quilt", "Reed", "Stone", "Tile",
                "Urn", "Vase", "Weave", "Yarn", "Zest",
            ]

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                brief_files = sorted((root / "work_io" / "topic_finder" / "planner_briefs").glob("brief_image_*.json"))
                brief = json.loads(brief_files[-1].read_text(encoding="utf-8"))
                req = int(brief["requested_count"])
                chunk_sizes_seen.append(req)
                existing_seen_per_chunk.append(list(brief["existing_themes"]))
                items = []
                for _ in range(req):
                    idx = serial["n"]
                    serial["n"] += 1
                    adj = adjectives[idx % len(adjectives)]
                    noun = nouns[idx % len(nouns)]
                    items.append(
                        {
                            "domain": "Textures & Surfaces",
                            "theme": f"{adj} {noun} Studio Surface Backdrop",
                            "source_type": "EVERGREEN_COMMERCIAL",
                            "topic_score": 88,
                            "palette": "warm ivory, muted clay, soft sage",
                            "aspect_ratio": "4:3",
                            "prompt": (
                                f"4:3 high-resolution tactile {adj.lower()} {noun.lower()} studio surface texture "
                                "with even soft daylight, refined organic grain, commercial backdrop quality, "
                                "zero text, zero watermarks."
                            ),
                            "negative_prompt": "text, logos, watermark, faces",
                            "research": {"buyer_use_case": "packaging background"},
                        }
                    )
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": f"chunk {len(chunk_sizes_seen)}", "items": items})}),
                    stderr="",
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="texture_material",
                count=25,
                aspect_ratios="4:3",
                allow_no_trends=True,
                use_latest_trends=False,
                write_output=False,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_run,
                progress=lambda _: None,
            )

            self.assertEqual(chunk_sizes_seen, [12, 12, 1])
            self.assertEqual(len(existing_seen_per_chunk[0]), 0)
            self.assertEqual(len(existing_seen_per_chunk[1]), 12)
            self.assertEqual(len(existing_seen_per_chunk[2]), 24)
            assert result.queue is not None
            self.assertEqual(len(result.queue["assets"]), 25)
            self.assertEqual(result.attempts, 3)

    def test_multi_icon_sets_6_and_8_generate_grid_prompts_and_validate(self):
        from stock_pipeline import manager_planner as mp

        self.assertEqual(qp.recommend_icon_grid(6, "4:3"), (3, 2))
        self.assertEqual(qp.recommend_icon_grid(6, "3:4"), (2, 3))
        self.assertEqual(qp.recommend_icon_grid(8, "16:9"), (4, 2))
        self.assertEqual(qp.recommend_icon_grid(8, "9:16"), (2, 4))
        self.assertEqual(qp.recommend_icon_grid(9, "1:1"), (3, 3))

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)

            def fake_8_icon_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                items = [
                    {
                        "domain": "Coffee & Bakery",
                        "theme": "Artisan Coffee Brewing Essentials",
                        "source_type": "EVERGREEN",
                        "topic_score": 91,
                        "icons": [
                            "Pour over dripper",
                            "Espresso portafilter",
                            "Coffee bean",
                            "Milk pitcher",
                            "Gooseneck kettle",
                            "Ceramic mug",
                            "Burr grinder",
                            "Digital scale",
                        ],
                        "palette": "espresso brown, warm cream, terracotta, sage",
                        "aspect_ratio": "16:9",
                        "research": {"buyer_use_case": "cafe menu and website section"},
                    }
                ]
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"response": json.dumps({"batch_notes": "8-icon pack", "items": items})}), stderr=""
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="icon_set",
                icons_per_image=8,
                count=1,
                allow_no_trends=True,
                use_latest_trends=False,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_8_icon_run,
                progress=lambda _: None,
            )
            assert result.queue is not None and result.output_path is not None
            asset = result.queue["assets"][0]
            self.assertEqual(asset["asset_type"], "commercial_background")
            self.assertEqual(asset["aspect_ratio"], "16:9")
            self.assertIn("EXACTLY 8 separate", asset["prompt"])
            self.assertIn("4x2 grid", asset["prompt"])
            self.assertEqual(asset["research"]["icon_grid"], "4x2")
            self.assertEqual(len(asset["research"]["icons"]), 8)
            self.assertIn("包含图标 (8个 · 4x2)", mp.format_asset_research(asset))
            sources = discover(root, "2026-12-02T11:30:00+08:00")
            self.assertEqual(sources[0].error, "")

    def test_parse_remix_item_indices_and_load_source_queues(self):
        self.assertEqual(qp.parse_remix_item_indices("all", 4), [1, 2, 3, 4])
        self.assertEqual(qp.parse_remix_item_indices("全部条目", 3), [1, 2, 3])
        self.assertEqual(qp.parse_remix_item_indices("#2 · AST990024 · Christmas, winter border", 4), [2])
        self.assertEqual(qp.parse_remix_item_indices("1, 3, 5-6", 6), [1, 3, 5, 6])
        self.assertEqual(qp.parse_remix_item_indices([2, 4], 5), [2, 4])
        with self.assertRaises(ValueError):
            qp.parse_remix_item_indices("7", 5)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bg_file = root / "xmas.json"
            bg_file.write_text(
                json.dumps(
                    {
                        "run_id": "TF_XMAS_01",
                        "assets": [
                            {
                                "asset_id": "AST990024",
                                "asset_type": "commercial_background",
                                "domain": "Seasonal",
                                "theme": "Nordic Christmas evergreen paper-cut border",
                                "aspect_ratio": "9:16",
                                "palette": "warm ivory, deep spruce, sage, muted copper",
                                "prompt": "Vertical 9:16 Nordic paper-cut collage Christmas stationery background...",
                                "research": {
                                    "art_direction": "Tactile Nordic cut-paper collage on handmade cotton stock",
                                    "copy_space": "Center-right 60% warm ivory field",
                                },
                            },
                            {
                                "asset_id": "AST990025",
                                "asset_type": "commercial_background",
                                "domain": "Seasonal",
                                "theme": "Nordic Christmas pine wreath horizontal banner",
                                "aspect_ratio": "16:9",
                                "palette": "warm ivory, deep spruce, muted gold",
                                "prompt": "Horizontal 16:9 Nordic paper-cut Christmas wreath banner...",
                                "research": {
                                    "art_direction": "Tactile Nordic cut-paper collage on handmade cotton stock",
                                    "copy_space": "Left 58% quiet warm ivory field",
                                },
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            loaded_bg = qp.load_remix_source_queue(bg_file)
            self.assertEqual(loaded_bg["kind"], "image")
            self.assertEqual(loaded_bg["detected_image_type"], "commercial_background")
            self.assertEqual(loaded_bg["aspect_ratios"], ["9:16", "16:9"])
            self.assertIn("Tactile Nordic cut-paper collage", loaded_bg["style_summary"])

            icon_file = root / "icons8.json"
            icon_file.write_text(
                json.dumps(
                    {
                        "run_id": "TF_ICONS8",
                        "assets": [
                            {
                                "asset_type": "commercial_background",
                                "theme": "Cat Care 8-Icon Set",
                                "aspect_ratio": "16:9",
                                "palette": "teal, cream, rust",
                                "prompt": "Create ONE 16:9 icon set...",
                                "research": {
                                    "content_style": "icon_set",
                                    "icons": ["a", "b", "c", "d", "e", "f", "g", "h"],
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            loaded_icons = qp.load_remix_source_queue(icon_file)
            self.assertEqual(loaded_icons["detected_image_type"], "icon_set")
            self.assertEqual(loaded_icons["detected_icons_per_image"], 8)

            finder_file = root / "finder.json"
            finder_file.write_text(
                json.dumps(
                    [
                        {
                            "candidate_id": "C1",
                            "domain": "Pets",
                            "theme": "Cat Grooming Routine",
                            "icon_1": "Cat brush",
                            "icon_2": "Nail clipper",
                            "icon_3": "Shampoo bottle",
                            "icon_4": "Towel wrap",
                            "palette": "teal, sand",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            loaded_finder = qp.load_remix_source_queue(finder_file)
            self.assertEqual(loaded_finder["detected_image_type"], "icon_set")
            self.assertEqual(loaded_finder["detected_icons_per_image"], 4)

    def test_style_locked_remix_batch_swap_preserves_aspects_strips_old_ids_and_discovers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            inc = root / "queues" / "incoming"
            inc.mkdir(parents=True)
            src_queue = inc / "xmas_papercut.json"
            src_queue.write_text(
                json.dumps(
                    {
                        "run_id": "TF_XMAS_SOURCE",
                        "topic_finder_version": "seasonal_background_finder_v1.0",
                        "generated_at": "2026-10-27T09:00:00+08:00",
                        "assets": [
                            {
                                "asset_id": "AST990024",
                                "asset_type": "commercial_background",
                                "domain": "Commercial Background",
                                "theme": "Nordic Christmas evergreen paper-cut stationery border",
                                "source_type": "SEASONAL_COMMERCIAL",
                                "topic_score": 91,
                                "topic_bucket": "APPROVED",
                                "palette": "warm ivory, deep spruce, sage, muted copper",
                                "status": "APPROVED",
                                "topic_finder_version": "seasonal_background_finder_v1.0",
                                "prompt": (
                                    "Vertical 9:16 tactile Nordic cut-paper collage Christmas stationery background "
                                    "with asymmetric evergreen spruce branches along the far-left edge and 60 percent "
                                    "clean warm ivory copy space across the upper-right area, zero text."
                                ),
                                "negative_prompt": "Merry Christmas lettering, text, logos, 3D render",
                                "aspect_ratio": "9:16",
                                "resolution": "4K",
                                "remove_background": False,
                                "research": {
                                    "asset_id": "SCB-001",
                                    "art_direction": "Tactile Nordic cut-paper collage on handmade cotton stock",
                                    "copy_space": "Upper-right 60% clean warm ivory paper field",
                                },
                            },
                            {
                                "asset_id": "AST990025",
                                "asset_type": "commercial_background",
                                "domain": "Commercial Background",
                                "theme": "Nordic Christmas pine wreath horizontal hero banner",
                                "source_type": "SEASONAL_COMMERCIAL",
                                "topic_score": 90,
                                "topic_bucket": "APPROVED",
                                "palette": "warm ivory, deep spruce, muted copper, oatmeal",
                                "status": "APPROVED",
                                "topic_finder_version": "seasonal_background_finder_v1.0",
                                "prompt": (
                                    "Horizontal 16:9 tactile Nordic cut-paper collage Christmas banner with a minimal "
                                    "pine wreath anchored on the far right and 58 percent quiet warm ivory copy space "
                                    "on the left, soft matte handmade paper fibers, zero text."
                                ),
                                "negative_prompt": "Merry Christmas text, logos, watermark, photorealism",
                                "aspect_ratio": "16:9",
                                "resolution": "4K",
                                "remove_background": False,
                                "research": {
                                    "asset_id": "SCB-002",
                                    "art_direction": "Tactile Nordic cut-paper collage on handmade cotton stock",
                                    "copy_space": "Left 58% quiet warm ivory paper field",
                                },
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            seen_prompts: list[str] = []
            attempt_num = {"n": 0}

            def fake_remix_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                seen_prompts.append(cmd[cmd.index("-p") + 1])
                attempt_num["n"] += 1
                # Attempt 1 intentionally violates 1:1 aspect ratio on item 1 (16:9 instead of 9:16) to test auto-repair
                first_ratio = "16:9" if attempt_num["n"] == 1 else "9:16"
                items = [
                    {
                        "domain": "Seasonal Stationery",
                        "theme": "Nordic Valentine Pressed Rose Paper-Cut Stationery Border",
                        "source_type": "SEASONAL_COMMERCIAL",
                        "topic_score": 92,
                        "palette": "warm ivory, dusty rose, muted burgundy, sage, oatmeal",
                        "aspect_ratio": first_ratio,
                        "prompt": (
                            f"Vertical {first_ratio} tactile Nordic cut-paper collage Valentine stationery background "
                            "with asymmetric layered pressed rose stems, delicate rosebuds, and linen ribbon cascading "
                            "along the far-left edge on fibrous handmade paper, preserving 60 percent quiet warm ivory "
                            "copy space across the upper-right area, zero text, zero logos."
                        ),
                        "negative_prompt": "Valentine lettering, heart balloons, text, logos, 3D render, collage",
                        "research": {
                            "buyer_persona": "Boutique stationery designer",
                            "buyer_use_case": "Vertical Valentine greeting card and mobile story",
                            "art_direction": "Tactile Nordic cut-paper collage on handmade cotton stock",
                            "copy_space": "Upper-right 60% clean warm ivory paper field",
                            "metadata_seed_keywords": ["valentine background", "paper cut rose", "copy space"],
                        },
                    },
                    {
                        "domain": "Seasonal Stationery",
                        "theme": "Nordic Valentine Botanical Garland Horizontal Hero Banner",
                        "source_type": "SEASONAL_COMMERCIAL",
                        "topic_score": 90,
                        "palette": "warm ivory, dusty rose, dried lavender, soft terracotta, oatmeal",
                        "aspect_ratio": "16:9",
                        "prompt": (
                            "Horizontal 16:9 tactile Nordic cut-paper collage Valentine banner with a restrained "
                            "dried-rose and eucalyptus botanical garland anchored cleanly on the far right on fibrous "
                            "handmade paper, keeping the left 58 percent as a continuous quiet warm ivory copy field, "
                            "zero text, zero logos."
                        ),
                        "negative_prompt": "Valentine text, glitter hearts, logos, watermark, photorealism",
                        "research": {
                            "buyer_persona": "Boutique florist and seasonal email marketer",
                            "buyer_use_case": "Horizontal Valentine newsletter hero banner",
                            "art_direction": "Tactile Nordic cut-paper collage on handmade cotton stock",
                            "copy_space": "Left 58% quiet warm ivory paper field",
                            "metadata_seed_keywords": ["valentine hero banner", "botanical paper cut", "copy space"],
                        },
                    },
                ]
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "Christmas to Valentine paper-cut swap", "items": items})}),
                    stderr="",
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                remix_from=src_queue,
                remix_mode="batch_swap",
                remix_instruction="圣诞节变成情人节",
                remix_palette_mode="adapt_tone",
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_remix_run,
                progress=lambda _: None,
            )

            self.assertEqual(result.attempts, 2)
            self.assertEqual(result.remix_source_file, "xmas_papercut.json")
            self.assertEqual(result.remix_mode, "batch_swap")
            self.assertEqual(result.remix_palette_mode, "adapt_tone")
            self.assertIn("STYLE-LOCKED JSON REMIX MANDATE", seen_prompts[0])
            self.assertIn("PALETTE TONE ADAPTATION", seen_prompts[0])
            self.assertIn("圣诞节变成情人节", seen_prompts[0])
            assert result.output_path is not None and result.queue is not None
            self.assertTrue(result.output_path.name.startswith("agy_remix_image_bg_"))
            self.assertTrue(result.queue["run_id"].startswith("TF_REMIX_BG_"))
            self.assertEqual([a["aspect_ratio"] for a in result.queue["assets"]], ["9:16", "16:9"])
            for asset in result.queue["assets"]:
                self.assertNotIn("asset_id", asset)
                self.assertNotIn("asset_id", asset["research"])
            self.assertEqual(result.queue["assets"][0]["research"]["remixed_from"]["source_asset_id"], "AST990024")
            self.assertEqual(result.queue["assets"][1]["research"]["remixed_from"]["source_asset_id"], "AST990025")

            # Batch Manager must discover BOTH source and remixed queue cleanly with zero conflicts
            sources = discover(root, "2026-12-02T12:20:00+08:00")
            remix_sources = [s for s in sources if s.path.name == result.output_path.name]
            self.assertEqual(len(remix_sources), 1)
            self.assertEqual(remix_sources[0].error, "")

            # Saving an edited remix draft preserves TF_REMIX_ and agy_remix_image_ naming
            resaved = qp.validate_and_save_image_queue(root, result.queue)
            self.assertTrue(resaved.name.startswith("agy_remix_image_bg_"))
            resaved_doc = json.loads(resaved.read_text(encoding="utf-8"))
            self.assertTrue(resaved_doc["run_id"].startswith("TF_REMIX_BG_"))

    def test_style_locked_remix_style_expand_lock_palette_gui_helper_and_cli(self):
        from stock_pipeline import manager_planner as mp

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            inc = root / "queues" / "incoming"
            inc.mkdir(parents=True)
            cat_queue = inc / "cat_gouache.json"
            cat_queue.write_text(
                json.dumps(
                    {
                        "run_id": "TF_CAT_01",
                        "assets": [
                            {
                                "asset_id": "AST990501",
                                "asset_type": "commercial_background",
                                "domain": "Pet Care",
                                "theme": "Cozy Reading Nook Tabby Cat Morning Sunbeam",
                                "aspect_ratio": "16:9",
                                "palette": "warm oatmeal, terracotta, dusty sage, soft charcoal",
                                "prompt": (
                                    "Horizontal 16:9 matte editorial gouache illustration of a cozy reading corner "
                                    "on the right with a curled tabby cat beside a ceramic mug and knit throw, "
                                    "left 58 percent quiet warm oatmeal plaster wall for copy space, zero text."
                                ),
                                "negative_prompt": "text, logos, faces, 3D render",
                                "research": {
                                    "art_direction": "Warm matte editorial gouache with soft morning window shadows",
                                    "copy_space": "Left 58% quiet oatmeal plaster wall",
                                },
                            },
                            {
                                "asset_id": "AST990502",
                                "asset_type": "commercial_background",
                                "domain": "Pet Care",
                                "theme": "Window Sill Sleeping Cat Potted Herbs",
                                "aspect_ratio": "9:16",
                                "palette": "cream, sage, warm wood",
                                "prompt": "Vertical 9:16 gouache illustration of a sleeping cat by herbs...",
                                "negative_prompt": "text, logos",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )

            seen_briefs: list[dict] = []

            def fake_expand_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                briefs = sorted((root / "work_io" / "topic_finder" / "planner_briefs").glob("brief_image_*.json"))
                seen_briefs.append(json.loads(briefs[-1].read_text(encoding="utf-8")))
                items = [
                    {
                        "domain": "Pet Care",
                        "theme": f"Cozy {breed} Dog Morning Corner Studio Backdrop",
                        "source_type": "EVERGREEN_COMMERCIAL",
                        "topic_score": 90,
                        "palette": "warm oatmeal, terracotta, dusty sage, soft charcoal",
                        "aspect_ratio": "16:9",
                        "prompt": (
                            f"Horizontal 16:9 matte editorial gouache illustration in warm morning sunlight showing a "
                            f"relaxed {breed.lower()} dog resting on a woven rug on the far right beside a plain "
                            f"terracotta water bowl and coiled leather leash, left 58 percent quiet warm oatmeal "
                            f"plaster wall for copy space, zero text, zero logos."
                        ),
                        "negative_prompt": "text, logos, brand collar tag, people, faces, 3D render",
                        "research": {
                            "buyer_persona": "Pet wellness brand and local veterinary clinic",
                            "buyer_use_case": "Pet care website hero banner",
                            "art_direction": "Warm matte editorial gouache with soft morning window shadows",
                            "copy_space": "Left 58% quiet oatmeal plaster wall",
                        },
                    }
                    for breed in ("Golden Retriever", "Corgi", "Beagle")
                ]
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "Cat to dog series", "items": items})}),
                    stderr="",
                )

            outcome = mp.execute_manual_plan(
                project_root=root,
                user_idea="猫变成狗，生成3个不同犬种的居家温馨场景",
                trends_keywords="",
                trends_mode="skip",
                trends_geo="US",
                image_type="commercial_background",
                count=3,
                aspect_ratios="",
                planner="agy",
                enable_web_research=False,
                remix_from=cat_queue,
                remix_mode="style_expand",
                remix_item_indices=[1],
                remix_palette_mode="lock_exact",
                planner_runner=lambda **kw: qp.plan_stock_queue(
                    executable="C:/Tools/agy.exe",
                    run_fn=fake_expand_run,
                    **kw,
                ),
                progress=lambda _: None,
            )
            res = outcome["result"]
            self.assertEqual(len(seen_briefs), 1)
            self.assertEqual(seen_briefs[0]["style_remix"]["mode"], "style_expand")
            self.assertEqual(seen_briefs[0]["style_remix"]["palette_mode"], "lock_exact")
            self.assertEqual(len(seen_briefs[0]["style_remix"]["source_items"]), 1)
            self.assertEqual(seen_briefs[0]["style_remix"]["source_items"][0]["source_asset_id"], "AST990501")
            assert res.queue is not None
            self.assertEqual(len(res.queue["assets"]), 3)
            self.assertIn("旧 JSON 风格锁定：cat_gouache.json", mp.format_research_summary(res))
            self.assertIn("严格锁死原配色", mp.format_research_summary(res))
            self.assertIn("风格母版来源：cat_gouache.json", mp.format_asset_research(res.queue["assets"][0]))

            # Empty swap instruction must raise a helpful error in remix mode
            with self.assertRaisesRegex(ValueError, "替换要求"):
                mp.execute_manual_plan(
                    project_root=root,
                    user_idea="",
                    trends_keywords="",
                    trends_mode="skip",
                    trends_geo="US",
                    image_type="commercial_background",
                    count=2,
                    aspect_ratios="",
                    planner="agy",
                    enable_web_research=False,
                    remix_from=cat_queue,
                    remix_mode="batch_swap",
                    progress=lambda _: None,
                )

            # CLI dry-run smoke test with --remix-from + --lock-palette
            with mock.patch.object(planner_cli, "PROJECT_ROOT", root):
                rc = planner_cli.main(
                    [
                        "--kind", "image",
                        "--remix-from", str(cat_queue),
                        "--remix-mode", "style_expand",
                        "--remix-items", "1",
                        "--count", "3",
                        "--lock-palette",
                        "--remix-instruction", "猫变成狗",
                        "--dry-run-prompt",
                        "--quiet",
                    ]
                )
            self.assertEqual(rc, 0)

    def test_video_modes_types_gui_planner_and_video_tab_manager(self):
        import stock_batch_manager
        from stock_pipeline import manager_planner as mp
        from stock_pipeline import manager_video as mv

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            ref_img = root / "output" / "sample_ref.png"
            ref_img.parent.mkdir(parents=True)
            ref_img.write_bytes(b"fake-png")

            seen_prompts: list[str] = []

            def fake_video_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                seen_prompts.append(cmd[cmd.index("-p") + 1])
                items = [
                    {
                        "theme": "Sunlit Travertine Pedestal Dappled Window Shadows Motion",
                        "category_hint": "product_stage_motion",
                        "aspect_ratio": "9:16",
                        "duration": 14,  # Exceeds 10s loop limit -> must be clamped to 10s
                        "prompt": (
                            "Locked static tripod vertical 9:16 shot of a sunlit minimalist travertine stone "
                            "pedestal on a linen surface with gentle cyclical olive leaf shadows swaying softly "
                            "and returning seamlessly to the opening frame, clean center landing zone, zero text."
                        ),
                        "trend_signal": "product mockup reels video",
                        "buyer_use_case": "Skincare and beverage vertical ad compositing stage",
                    }
                ]
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "i2v loop stage clip", "items": items})}),
                    stderr="",
                )

            # 1) Plan i2v_loop + product_stage_motion via Tab 1 execute_manual_plan (kind="video")
            outcome = mp.execute_manual_plan(
                project_root=root,
                kind="video",
                user_idea="阳光洞石展示台光影无缝循环竖屏视频",
                trends_keywords="",
                trends_mode="skip",
                trends_geo="US",
                count=1,
                aspect_ratios="9:16",
                video_mode="i2v_loop",
                video_type="product_stage_motion",
                video_model="omni-1.2-flash",
                video_scale="1080p",
                video_duration=8,
                planner="agy",
                enable_web_research=False,
                planner_runner=lambda **kw: qp.plan_stock_queue(
                    executable="C:/Tools/agy.exe",
                    run_fn=fake_video_run,
                    **kw,
                ),
                progress=lambda _: None,
            )
            res = outcome["result"]
            self.assertEqual(res.kind, "video")
            self.assertEqual(res.video_mode, "i2v_loop")
            self.assertEqual(res.video_type, "product_stage_motion")
            self.assertIn("SEAMLESS LOOP IMAGE-TO-VIDEO", seen_prompts[0])
            self.assertIn("EMPTY PRODUCT STAGE / MOCKUP MOTION", seen_prompts[0])
            assert res.queue is not None
            clip = res.queue["videos"][0]
            self.assertEqual(clip["mode"], "i2v")
            self.assertTrue(clip["loop"])
            self.assertEqual(clip["duration"], 10)  # clamped to END_FRAME_MAX_DURATION
            self.assertEqual(clip["category_hint"], "product_stage_motion")
            self.assertIn("视频 (i2v_loop · product_stage_motion)", mp.format_research_summary(res))
            self.assertIn("gflow i2v (无缝循环)", mp.format_asset_research(clip))

            # 2) Save edited video draft without initial_frame yet -> must save to queues/video/ cleanly
            saved_video_q = qp.validate_and_save_video_queue(root, res.queue, filename_prefix="manual_video")
            self.assertEqual(saved_video_q.parent, root / "queues" / "video")
            self.assertTrue(saved_video_q.name.startswith("agy_manual_video_loop_"))

            # 3) Tab 3 inspect_video_queue_state detects missing initial_frame cleanly
            listed = mv.list_video_queue_files(root)
            self.assertEqual(listed, [saved_video_q])
            state = mv.inspect_video_queue_state(root, saved_video_q)
            self.assertEqual(state["total"], 1)
            self.assertEqual(state["missing_media_count"], 1)
            self.assertTrue(state["clips"][0]["media_missing"])
            self.assertEqual(state["clips"][0]["mode_display"], "i2v↻")

            # 4) Attach initial_frame & save in-place -> preserves run_id & clears missing_media_count
            orig_run_id = state["run_id"]
            state["queue_data"]["videos"][0]["initial_frame"] = "output/sample_ref.png"
            mv.save_video_queue_media_updates(root, saved_video_q, state["queue_data"])
            state2 = mv.inspect_video_queue_state(root, saved_video_q)
            self.assertEqual(state2["run_id"], orig_run_id)
            self.assertEqual(state2["missing_media_count"], 0)
            self.assertFalse(state2["clips"][0]["media_missing"])

            # 5) Test Desktop.handoff_planned_video_queue switches to Tab 3 and loads queue
            desktop = stock_batch_manager.Desktop.__new__(stock_batch_manager.Desktop)
            desktop.main_tabs = mock.Mock()
            desktop.video_frame = object()
            desktop.video_tab = mock.Mock()
            desktop.append = mock.Mock()
            with mock.patch.object(stock_batch_manager, "ROOT", root):
                stock_batch_manager.Desktop.handoff_planned_video_queue(desktop, saved_video_q)
            desktop.main_tabs.select.assert_called_once_with(desktop.video_frame)
            desktop.video_tab.select_queue_file.assert_called_once_with(saved_video_q)

            # 6) Test manual video Trends uses gprop="youtube" and google_trends_video_manual_ filename
            collector = mock.Mock()
            collector.collect.return_value = _sample_trends_report(gprop="youtube")
            vt_path, _vt_sum, _vt_warn = qp.run_manual_trends_research(
                root,
                keywords="motion background, coffee b roll",
                geo="US",
                kind="video",
                collector=collector,
                progress=lambda _: None,
            )
            self.assertTrue(vt_path.name.startswith("google_trends_video_manual_"))
            self.assertEqual(collector.collect.call_args.kwargs.get("gprop"), "youtube")

            # 7) CLI dry-run with --kind video --video-mode r2v --video-type abstract_3d_loop --reference-image
            with mock.patch.object(planner_cli, "PROJECT_ROOT", root):
                rc = planner_cli.main(
                    [
                        "--kind", "video",
                        "--video-mode", "r2v",
                        "--video-type", "abstract_3d_loop",
                        "--reference-image", str(ref_img),
                        "--count", "2",
                        "--allow-no-trends",
                        "--dry-run-prompt",
                        "--quiet",
                    ]
                )
            self.assertEqual(rc, 0)
            briefs = sorted((root / "work_io" / "topic_finder" / "planner_briefs").glob("brief_video_*.json"))
            latest_brief = json.loads(briefs[-1].read_text(encoding="utf-8"))
            self.assertEqual(latest_brief["video_mode"], "r2v")
            self.assertEqual(latest_brief["video_type"], "abstract_3d_loop")
            self.assertEqual(latest_brief["video_defaults"]["reference_image_count"], 1)

    def test_camera_motions_and_shared_visual_styles_catalogs_image_video_and_cli(self):
        import io
        from contextlib import redirect_stdout
        from stock_pipeline import creative_catalogs as cc
        from stock_pipeline import manager_planner as mp

        # 1) Validate real JSON catalogs in repo config/
        cam_cat = cc.load_camera_motions_catalog(REPO_ROOT)
        style_cat = cc.load_visual_styles_catalog(REPO_ROOT)
        self.assertGreaterEqual(len(cam_cat["camera_motions"]), 24)
        self.assertGreaterEqual(len(cam_cat["subject_motions"]), 8)
        self.assertGreaterEqual(len(style_cat["visual_styles"]), 18)
        self.assertIn("orbit_360", cam_cat["camera_by_id"])
        self.assertIn("turntable_spin_loop", cam_cat["camera_by_id"])
        self.assertIn("claymation_3d", style_cat["style_by_id"])
        self.assertIn("wool_felt_plush", style_cat["style_by_id"])
        self.assertIn("editorial_gouache", style_cat["style_by_id"])
        self.assertEqual(cc.get_camera_motion_choices(REPO_ROOT)[0][1], "auto")
        self.assertEqual(cc.get_camera_motion_choices(REPO_ROOT)[1][1], "mix_variety")
        self.assertEqual(cc.get_visual_style_choices(REPO_ROOT, kind="image")[0][1], "auto")
        self.assertEqual(cc.get_visual_style_choices(REPO_ROOT, kind="video")[1][1], "mix_variety")

        # Loop-safe filtering for i2v_loop + mix_variety
        _blocks, loop_meta = cc.build_creative_guidance(
            REPO_ROOT,
            kind="video",
            camera_motion="mix_variety",
            video_mode="i2v_loop",
            video_type="character_mascot",
        )
        self.assertTrue(loop_meta["camera_motion_pool"])
        for cid in loop_meta["camera_motion_pool"]:
            self.assertTrue(cam_cat["camera_by_id"][cid]["loop_safe"])

        # Unknown preset IDs must fail fast with ValueError
        with self.assertRaises(ValueError):
            cc.normalize_camera_motion_id(REPO_ROOT, "nonexistent_camera_move")
        with self.assertRaises(ValueError):
            cc.normalize_visual_style_id(REPO_ROOT, "nonexistent_visual_style", kind="image")

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)

            # 2) Video planning with character_mascot + orbit_360 + idle_cute_alive + claymation_3d
            seen_video_prompts: list[str] = []

            def fake_character_video_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                seen_video_prompts.append(cmd[cmd.index("-p") + 1])
                items = [
                    {
                        "theme": "Hand-Sculpted Clay Shiba Puppy 360 Orbit Studio Showcase",
                        "category_hint": "character_mascot",
                        "aspect_ratio": "16:9",
                        "duration": 8,
                        "camera_motion": "orbit_360",
                        "subject_motion": "idle_cute_alive",
                        "visual_style": "claymation_3d",
                        "prompt": (
                            "Smooth constant-speed 360-degree circular orbital camera movement gliding around a "
                            "hand-sculpted matte polymer clay original Shiba Inu puppy sitting on a warm cream "
                            "miniature studio plinth, gentle breathing, soft ear twitch and cheerful blink, soft "
                            "diffused studio lighting, creamy bokeh backdrop, zero text, zero logos, zero cuts."
                        ),
                        "trend_signal": "3d clay character loop commercial",
                        "buyer_use_case": "Pet brand hero mascot video and cheerful app intro",
                    }
                ]
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "Clay animal 360 orbit", "items": items})}),
                    stderr="",
                )

            v_outcome = mp.execute_manual_plan(
                project_root=root,
                kind="video",
                user_idea="软陶黏土小柴犬 360 度环绕展示",
                trends_keywords="",
                trends_mode="skip",
                trends_geo="US",
                count=1,
                aspect_ratios="16:9",
                video_mode="t2v",
                video_type="character_mascot",
                camera_motion="orbit_360",
                subject_motion="idle_cute_alive",
                visual_style="claymation_3d",
                planner="agy",
                planner_runner=lambda **kw: qp.plan_stock_queue(
                    executable="C:/Tools/agy.exe",
                    run_fn=fake_character_video_run,
                    **kw,
                ),
                progress=lambda _: None,
            )
            v_res = v_outcome["result"]
            self.assertEqual(v_res.video_type, "character_mascot")
            self.assertEqual(v_res.camera_motion, "orbit_360")
            self.assertEqual(v_res.subject_motion, "idle_cute_alive")
            self.assertEqual(v_res.visual_style, "claymation_3d")

            # Default cartoon-animal cliché avoid rule must be relaxed while copyright safety remains!
            v_brief = json.loads(v_res.brief_path.read_text(encoding="utf-8"))
            v_instr = str(v_brief.get("instructions") or "")
            self.assertTrue(
                ("CAMERA MOTION OVERRIDE (`orbit_360`" in seen_video_prompts[0])
                or (v_res.brief_path.name in seen_video_prompts[0])
            )
            self.assertIn("CAMERA MOTION OVERRIDE (`orbit_360`", v_instr)
            self.assertIn("SUBJECT / ENTITY MOTION MANDATE (`idle_cute_alive`", v_instr)
            self.assertIn("VISUAL STYLE MANDATE (`claymation_3d`", v_instr)
            self.assertIn("STYLIZED CHARACTER, ANIMAL & MASCOT SHOWCASE", v_instr)
            self.assertFalse(any("cartoon animals" in t.lower() for t in v_brief["avoid_topics"]))
            self.assertTrue(any("copyrighted fictional characters" in t.lower() for t in v_brief["avoid_topics"]))
            self.assertEqual(v_brief["creative_direction"]["camera_motion"], "orbit_360")
            self.assertEqual(v_brief["creative_direction"]["visual_style"], "claymation_3d")

            assert v_res.queue is not None
            self.assertEqual(v_res.queue["camera_motion"], "orbit_360")
            self.assertEqual(v_res.queue["visual_style"], "claymation_3d")
            clip = v_res.queue["videos"][0]
            self.assertEqual(clip["camera_motion"], "orbit_360")
            self.assertEqual(clip["subject_motion"], "idle_cute_alive")
            self.assertEqual(clip["visual_style"], "claymation_3d")
            self.assertIn("orbit_360", mp.format_research_summary(v_res))
            self.assertIn("claymation_3d", mp.format_asset_research(clip))

            saved_vq = qp.validate_and_save_video_queue(root, v_res.queue)
            reloaded_vq = json.loads(saved_vq.read_text(encoding="utf-8"))
            self.assertEqual(reloaded_vq["videos"][0]["camera_motion"], "orbit_360")
            self.assertEqual(reloaded_vq["videos"][0]["visual_style"], "claymation_3d")

            # 3) Shared visual_style applied to IMAGE planning (must pass topic_queue.schema.json!)
            seen_img_prompts: list[str] = []

            def fake_styled_image_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format --json-schema -p", stderr="")
                seen_img_prompts.append(cmd[cmd.index("-p") + 1])
                items = [
                    {
                        "domain": "Seasonal Craft & Pet Care",
                        "theme": "Needle-Felted Wool Fox Autumn Woodland Copy-Space Backdrop",
                        "source_type": "SEASONAL_COMMERCIAL",
                        "topic_score": 91,
                        "palette": "warm oatmeal, burnt cinnamon, sage green, cream wool, soft ochre",
                        "aspect_ratio": "16:9",
                        "prompt": (
                            "Horizontal 16:9 artisanal needle-felted wool craft scene anchored on the right side "
                            "showing a cozy handcrafted wool-felt fox beside tiny felt acorns and autumn leaves on "
                            "warm oatmeal linen, preserving 58 percent quiet cream wool backdrop copy space on the "
                            "left, backlit soft wool fibers, shallow macro depth of field, zero text, zero logos."
                        ),
                        "negative_prompt": "text, letters, logos, watermark, wet fur, creepy doll, copyrighted character",
                        "research": {
                            "buyer_persona": "Children's book publisher and boutique stationery brand",
                            "buyer_use_case": "Autumn campaign hero banner and storybook poster",
                            "art_direction": "Needle-felted wool and soft handmade plush craft",
                            "visual_style": "wool_felt_plush",
                            "copy_space": "Left 58% quiet warm cream backdrop",
                            "metadata_seed_keywords": ["wool felt fox", "handmade craft background", "copy space"],
                        },
                    }
                ]
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "Wool felt image test", "items": items})}),
                    stderr="",
                )

            i_outcome = mp.execute_manual_plan(
                project_root=root,
                kind="image",
                user_idea="羊毛毡手工小狐狸秋季留白商业背景",
                trends_keywords="",
                trends_mode="skip",
                trends_geo="US",
                image_type="commercial_background",
                count=1,
                aspect_ratios="16:9",
                visual_style="wool_felt_plush",
                planner="agy",
                planner_runner=lambda **kw: qp.plan_stock_queue(
                    executable="C:/Tools/agy.exe",
                    run_fn=fake_styled_image_run,
                    **kw,
                ),
                progress=lambda _: None,
            )
            i_res = i_outcome["result"]
            self.assertEqual(i_res.visual_style, "wool_felt_plush")
            i_brief = json.loads(i_res.brief_path.read_text(encoding="utf-8"))
            self.assertTrue(
                ("VISUAL STYLE MANDATE (`wool_felt_plush`" in seen_img_prompts[0])
                or (i_res.brief_path.name in seen_img_prompts[0])
            )
            self.assertIn("VISUAL STYLE MANDATE (`wool_felt_plush`", str(i_brief.get("instructions") or ""))
            assert i_res.queue is not None
            self.assertEqual(i_res.queue["research"]["visual_style"], "wool_felt_plush")
            self.assertEqual(i_res.queue["assets"][0]["research"]["visual_style"], "wool_felt_plush")
            self.assertIn("wool_felt_plush", mp.format_research_summary(i_res))
            self.assertIn("wool_felt_plush", mp.format_asset_research(i_res.queue["assets"][0]))

            saved_iq = qp.validate_and_save_image_queue(root, i_res.queue)
            self.assertTrue(saved_iq.is_file())

            # 4) CLI smoke tests: --list-styles, --list-camera-motions, and dry-run with new flags
            with mock.patch.object(planner_cli, "PROJECT_ROOT", root):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc_list = planner_cli.main(["--list-styles", "--list-camera-motions"])
                self.assertEqual(rc_list, 0)
                listed_text = buf.getvalue()
                self.assertIn("claymation_3d", listed_text)
                self.assertIn("orbit_360", listed_text)
                self.assertIn("idle_cute_alive", listed_text)

                rc_vid = planner_cli.main(
                    [
                        "--kind", "video",
                        "--video-type", "hero_object_showcase",
                        "--camera-motion", "orbit_180_arc",
                        "--subject-motion", "hero_showcase_turn",
                        "--visual-style", "ceramic_travertine_minimal",
                        "--count", "2",
                        "--allow-no-trends",
                        "--dry-run-prompt",
                        "--quiet",
                    ]
                )
                self.assertEqual(rc_vid, 0)

                rc_img = planner_cli.main(
                    [
                        "--kind", "image",
                        "--image-type", "editorial_illustration",
                        "--visual-style", "risograph_print",
                        "--count", "2",
                        "--allow-no-trends",
                        "--dry-run-prompt",
                        "--quiet",
                    ]
                )
                self.assertEqual(rc_img, 0)

    def test_default_no_long_text_guards_and_override(self):
        self.assertTrue(
            any("long passages of text" in t.lower() for t in qp.DEFAULT_AVOID_TOPICS)
        )
        guarded = qp._ensure_no_long_text_negative_prompt("text, logos, watermark")
        for term in qp.DEFAULT_NO_LONG_TEXT_NEGATIVES:
            self.assertIn(term, guarded.lower())
        # Deduplicates repeated terms cleanly
        guarded_twice = qp._ensure_no_long_text_negative_prompt(guarded)
        self.assertEqual(guarded, guarded_twice)
        # Explicit opt-in respects override
        self.assertTrue(qp._user_explicitly_requested_long_text("做一张带长段文字的复古海报"))
        self.assertFalse(qp._user_explicitly_requested_long_text("复古薄荷绿踏板摩托车纯白底剪贴画"))
        unmodified = qp._ensure_no_long_text_negative_prompt("blurry, low quality", allow_long_text=True)
        self.assertEqual(unmodified, "blurry, low quality")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _copy_repo_contracts(root)
            (root / "queues" / "incoming").mkdir(parents=True, exist_ok=True)
            draft = {
                "run_id": "TF_MANUAL_CLIPART_20261215_r170000",
                "topic_finder_version": qp.PLANNER_VERSION,
                "generated_at": "2026-12-15T17:00:00+08:00",
                "research": {"planner": "agy", "image_type": "isolated_clipart"},
                "assets": [
                    {
                        "asset_type": "commercial_background",
                        "domain": "Clipart & Graphic Elements",
                        "theme": "Mint Vintage City Scooter Side Profile Isolated Clipart",
                        "source_type": "EVERGREEN_COMMERCIAL",
                        "topic_score": 92,
                        "topic_bucket": "APPROVED",
                        "palette": "mint teal, cream, charcoal slate",
                        "status": "APPROVED",
                        "topic_finder_version": qp.PLANNER_VERSION,
                        "prompt": "Clean flat-vector side-profile vintage scooter isolated on pure solid white background with generous margins.",
                        "negative_prompt": "logos, watermark",
                        "aspect_ratio": "1:1",
                        "resolution": "4K",
                        "remove_background": False,
                    }
                ],
            }
            saved = qp.validate_and_save_image_queue(root, draft)
            self.assertTrue(saved.name.startswith("agy_"))
            saved_doc = json.loads(saved.read_text(encoding="utf-8"))
            neg = saved_doc["assets"][0]["negative_prompt"].lower()
            for term in qp.DEFAULT_NO_LONG_TEXT_NEGATIVES:
                self.assertIn(term, neg)

    def test_zero_token_theme_and_single_icon_dedup_and_clean_icon_templates(self):
        # 1) Theme threshold 0.40 catches real multimodal logistics overlap that 0.72 missed
        self.assertIsNotNone(
            qp.find_theme_conflict(
                "Global Multimodal Freight Logistics Icons",
                ["Global Freight and Multimodal Supply Chain Four-Icon Set"],
            )
        )
        # 2) Single-icon threshold 0.65 catches real gift-box overlap regardless of style adjective
        self.assertIsNotNone(
            qp.find_icon_conflict(
                "ribbon-tied satin gift box",
                ["ribbon tied gift box"],
            )
        )
        self.assertIsNone(
            qp.find_icon_conflict(
                "porcelain matcha whisk bowl",
                ["ribbon tied gift box"],
            )
        )

        # 3) _assemble_and_validate_image_queue collects BOTH theme & single-icon collisions for one-shot repair
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            payload = {
                "batch_notes": "test",
                "items": [
                    {
                        "domain": "Seasonal",
                        "theme": "Romantic Valentine Keepsake Icons",
                        "source_type": "SEASONAL",
                        "topic_score": 90,
                        "icon_1": "ribbon-tied satin gift box",
                        "icon_2": "ceramic heart candle holder",
                        "icon_3": "wax-sealed love envelope",
                        "icon_4": "botanical rose stem sprig",
                        "palette": "blush pink, ruby red, cream",
                        "research": {"buyer_use_case": "seasonal design"},
                    },
                    {
                        "domain": "Logistics",
                        "theme": "Global Multimodal Freight Logistics Icons",
                        "source_type": "EVERGREEN",
                        "topic_score": 88,
                        "icon_1": "container cargo vessel",
                        "icon_2": "rail freight locomotive",
                        "icon_3": "pallet warehouse forklift",
                        "icon_4": "barcode parcel carton",
                        "palette": "deep navy, steel teal, warm ochre",
                        "research": {"buyer_use_case": "logistics design"},
                    },
                ],
            }
            with self.assertRaises(qp.PlannerValidationError) as ctx:
                qp._assemble_and_validate_image_queue(
                    project_root=root,
                    payload=payload,
                    image_type="icon_set",
                    count=2,
                    allowed_aspects=["1:1"],
                    existing_themes=["Global Freight and Multimodal Supply Chain Four-Icon Set"],
                    existing_icons=["ribbon tied gift box"],
                    trends_files=[],
                    planner="agy",
                    stamp="20261219_r000001",
                )
            msg = str(ctx.exception)
            self.assertIn("ribbon-tied satin gift box", msg)
            self.assertIn("Global Multimodal Freight Logistics Icons", msg)

        # 4) Upgraded image_prompt_v1.txt and build_icon_set_prompt have zero uppercase headers / UI / no-3D conflicts
        repo_root = Path(__file__).resolve().parents[1]
        tpl = (repo_root / "config/prompts/image_prompt_v1.txt").read_text(encoding="utf-8")
        for forbidden in ("THEME:", "TOP LEFT:", "BOTTOM RIGHT:", "DESIGN SYSTEM:", "STRICT CONSTRAINTS:", "no 3D", "UI"):
            self.assertNotIn(forbidden, tpl)

        p_clay, n_clay = qp.build_icon_set_prompt(
            theme="Sculpted Clay Casual Footwear Icons",
            icons=["high-top sneaker", "slip-on loafer", "canvas espadrille", "hiking boot"],
            palette="warm cream, terracotta, sage, cobalt",
            style="cute soft 3D claymation polymer clay illustration",
        )
        for forbidden in ("THEME:", "DESIGN SYSTEM:", "STRICT CONSTRAINTS:", "#FFFFFF", "1. high-top"):
            self.assertNotIn(forbidden, p_clay)
        self.assertNotIn("no 3D rendering", p_clay)
        self.assertNotIn("3D render", n_clay)
        self.assertIn("hyperrealistic 3D", n_clay)

        p_flat, n_flat = qp.build_icon_set_prompt(
            theme="Minimalist Botanical Apothecary Icons",
            icons=["mortar pestle", "glass dropper bottle", "chamomile blossom", "ceramic jar"],
            palette="deep sage, warm ivory, ochre",
            style="clean 2D flat minimalist vector illustration",
        )
        self.assertIn("3D render", n_flat)
        self.assertNotIn("THEME:", p_flat)

    def test_icon_set_brief_prioritizes_incoming_icon_history_over_old_sqlite_rows(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            db_path = root / "data" / "stock_pipeline.sqlite"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    "CREATE TABLE assets (asset_id TEXT, theme TEXT, domain TEXT, created_at TEXT)"
                )
                for idx in range(200):
                    conn.execute(
                        "INSERT INTO assets VALUES (?, ?, ?, ?)",
                        (f"AST{idx:06d}", f"Legacy Background Banner Scene Number {idx}", "Backgrounds", "2026-10-01T00:00:00Z"),
                    )
                conn.commit()
            finally:
                conn.close()

            inc = root / "queues" / "incoming"
            inc.mkdir(parents=True, exist_ok=True)
            (inc / "agy_image_icon_20261219_r125526.json").write_text(
                json.dumps(
                    {
                        "run_id": "TF_AGY_ICON_TEST",
                        "topic_finder_version": "agy_planner_v1",
                        "generated_at": "2026-12-19T12:00:00+08:00",
                        "assets": [
                            {
                                "domain": "Craft",
                                "theme": "Ceramic Wheel Pottery Studio Icons",
                                "icon_1": "spinning stoneware wheel",
                                "icon_2": "glazed clay pitcher",
                                "icon_3": "wooden trimming rib",
                                "icon_4": "dome brick firing kiln",
                                "palette": "terracotta, cream, cobalt",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            res = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="icon_set",
                count=4,
                allow_no_trends=True,
                dry_run_prompt=True,
                progress=lambda _: None,
            )
            brief = json.loads(res.brief_path.read_text(encoding="utf-8"))
            self.assertIn("Ceramic Wheel Pottery Studio Icons", brief["existing_themes"])
            self.assertEqual(brief["existing_themes"][0], "Ceramic Wheel Pottery Studio Icons")
            self.assertIn("spinning stoneware wheel", brief["existing_icons_to_avoid"])
            self.assertIn("dome brick firing kiln", brief["existing_icons_to_avoid"])

    def test_partial_surgical_repair_locks_valid_items_and_replaces_only_colliding_slots(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            _copy_repo_contracts(root)
            inc = root / "queues" / "incoming"
            inc.mkdir(parents=True, exist_ok=True)
            (inc / "existing_icons.json").write_text(
                json.dumps(
                    {
                        "run_id": "TF_HIST",
                        "topic_finder_version": "agy_planner_v1",
                        "generated_at": "2026-12-18T10:00:00+08:00",
                        "assets": [
                            {
                                "domain": "Pottery",
                                "theme": "Ceramic Pottery Wheel Studio Icons",
                                "icon_1": "buckled trail hiking backpack",
                                "icon_2": "ribbon tied gift box",
                                "icon_3": "stoneware teapot kettle",
                                "icon_4": "glazed ramen noodle bowl",
                                "palette": "terracotta, sage",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            seen_briefs: list[dict] = []
            call_num = {"n": 0}

            def _mk(domain: str, theme: str, icons: list[str]) -> dict:
                return {
                    "domain": domain,
                    "theme": theme,
                    "source_type": "TREND",
                    "topic_score": 90,
                    "icon_1": icons[0],
                    "icon_2": icons[1],
                    "icon_3": icons[2],
                    "icon_4": icons[3],
                    "palette": "cobalt, coral, cream",
                    "research": {"buyer_use_case": "commercial icon pack"},
                }

            def fake_run(cmd, **kwargs):
                if "--help" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="--output-format -p", stderr="")
                call_num["n"] += 1
                brief_files = sorted((root / "work_io" / "topic_finder" / "planner_briefs").glob("brief_image_*.json"))
                seen_briefs.append(json.loads(brief_files[-1].read_text(encoding="utf-8")))

                if call_num["n"] == 1:
                    # 4 items: slot 0 valid, slot 1 collides on theme, slot 2 valid, slot 3 collides on icon_2
                    items = [
                        _mk("Bakery", "Artisan Sourdough Bread Craft Icons", ["scored boule loaf", "spiral coiled proofing basket", "wooden baking peel paddle", "brass wheat sheaf bundle"]),
                        _mk("Pottery", "Ceramic Pottery Wheel Studio Craft Icons", ["spinning clay wheel", "carving wire loop", "cobalt glaze brush", "stacked ceramic mugs"]),
                        _mk("Astronomy", "Backyard Stargazing Telescope Gear Icons", ["brass refractor tripod telescope", "crescent lunar eclipse moon", "ringed gas giant planet", "starry constellation dome chart"]),
                        _mk("Camping", "Alpine Summit Trekking Gear Icons", ["peaked canvas dome tent", "buckled canvas trail hiking backpack", "folding steel pocket compass", "insulated titanium camp mug"]),
                    ]
                elif call_num["n"] == 2:
                    # Surgical repair for 2 slots [1, 3]: fix slot 1 cleanly, intentionally collide slot 3 again to test Attempt 3!
                    items = [
                        _mk("Sailing", "Coastal Harbor Sailing Gear Icons", ["polished brass ship helm", "coiled harbor mooring cleat", "striped racing spinnaker sail", "cast iron boat anchor"]),
                        _mk("Gifting", "Celebration Keepsake Parcel Icons", ["waxed parchment envelope", "ribbon-tied satin gift box", "faceted glass perfume flacon", "velvet ring cushion pillow"]),
                    ]
                else:
                    # Attempt 3: surgical repair for ONLY 1 remaining slot [3]!
                    items = [
                        _mk("Gardening", "Greenhouse Orchid Care Tool Icons", ["long-spout copper watering can", "curved pruning bypass shears", "terracotta slatted orchid pot", "brass misting atomizer bottle"]),
                    ]

                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"response": json.dumps({"batch_notes": "surgical test", "items": items})}),
                    stderr="",
                )

            result = qp.plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="icon_set",
                count=4,
                allow_no_trends=True,
                planner="agy",
                executable="C:/Tools/agy.exe",
                run_fn=fake_run,
                progress=lambda _: None,
            )

            self.assertEqual(result.attempts, 3)
            self.assertEqual(len(seen_briefs), 3)
            # Attempt 2 should request ONLY 2 replacement items and lock slots 0 & 2
            self.assertEqual(seen_briefs[1]["repair_mode"], "partial_replace")
            self.assertEqual(seen_briefs[1]["requested_count"], 2)
            self.assertEqual(
                seen_briefs[1]["kept_item_themes"],
                ["Artisan Sourdough Bread Craft Icons", "Backyard Stargazing Telescope Gear Icons"],
            )
            self.assertIn("scored boule loaf", seen_briefs[1]["existing_icons_to_avoid"])
            # Attempt 3 should request ONLY 1 replacement item and lock slots 0, 1, & 2
            self.assertEqual(seen_briefs[2]["repair_mode"], "partial_replace")
            self.assertEqual(seen_briefs[2]["requested_count"], 1)
            self.assertEqual(len(seen_briefs[2]["kept_item_themes"]), 3)
            assert result.queue is not None
            self.assertEqual(
                [a["theme"] for a in result.queue["assets"]],
                [
                    "Artisan Sourdough Bread Craft Icons",
                    "Coastal Harbor Sailing Gear Icons",
                    "Backyard Stargazing Telescope Gear Icons",
                    "Greenhouse Orchid Care Tool Icons",
                ],
            )


if __name__ == "__main__":
    unittest.main()
