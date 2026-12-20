from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import stock_pipeline.creative_catalogs as cc
from stock_pipeline.cron_runner import run_cron_job
from stock_pipeline.cron_scheduler import CronJob, upsert_cron_job
from stock_pipeline.google_trends import KEYWORD_PRESETS
from stock_pipeline.queue_planner import plan_stock_queue
from stock_pipeline.skill_rules import (
    SKILL_NAME,
    SKILL_STYLIZED_MIX_PRESET_ID,
    SKILL_TRENDS_PRESET_ID,
    audit_prompt_with_skill,
    audit_queue_file_with_skill,
    load_skill_trends_keywords,
    load_skill_visual_style_entries,
    resolve_skill_trends_keywords_file,
    resolve_stock_rules_skill_dir,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _completed(rc: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr=stderr)


class SkillRulesIntegrationTests(unittest.TestCase):
    def test_skill_discovery_loads_21_styles_and_15_trends_seeds(self):
        skill_dir = resolve_stock_rules_skill_dir(REPO_ROOT)
        self.assertIsNotNone(skill_dir)
        assert skill_dir is not None
        self.assertEqual(skill_dir.name, SKILL_NAME)
        self.assertTrue((skill_dir / "SKILL.md").is_file())

        entries = load_skill_visual_style_entries(REPO_ROOT)
        self.assertEqual(len(entries), 21)
        categories = {e["category"] for e in entries}
        self.assertEqual(categories, {"skill_2d_stylized", "skill_3d_cartoon"})
        for entry in entries:
            self.assertEqual(entry["supports"], ["image"])
            self.assertEqual(entry["source"], SKILL_NAME)
            self.assertTrue(entry["image_prompt_directive"])
            self.assertTrue(entry["negative_hint"])

        kw_file = resolve_skill_trends_keywords_file(REPO_ROOT)
        self.assertIsNotNone(kw_file)
        keywords = load_skill_trends_keywords(REPO_ROOT)
        self.assertEqual(len(keywords), 15)
        self.assertIn("duotone icon set", keywords)
        self.assertEqual(KEYWORD_PRESETS[SKILL_TRENDS_PRESET_ID], keywords)

    def test_creative_catalogs_merge_skill_styles_image_only_and_zero_photo_mix(self):
        cat = cc.load_visual_styles_catalog(REPO_ROOT)
        self.assertEqual(len(cat["skill_style_ids"]), 21)
        self.assertIn(SKILL_STYLIZED_MIX_PRESET_ID, cat["special_by_id"])
        self.assertIn("duotone_2d_vector", cat["style_by_id"])
        self.assertIn("claymation_soft_3d", cat["style_by_id"])

        img_ids = [sid for _, sid in cc.get_visual_style_choices(REPO_ROOT, kind="image")]
        vid_ids = [sid for _, sid in cc.get_visual_style_choices(REPO_ROOT, kind="video")]
        self.assertIn(SKILL_STYLIZED_MIX_PRESET_ID, img_ids)
        self.assertIn("duotone_2d_vector", img_ids)
        self.assertNotIn(SKILL_STYLIZED_MIX_PRESET_ID, vid_ids)
        self.assertNotIn("duotone_2d_vector", vid_ids)

        with self.assertRaises(ValueError):
            cc.normalize_visual_style_id(REPO_ROOT, SKILL_STYLIZED_MIX_PRESET_ID, kind="video")
        with self.assertRaises(ValueError):
            cc.normalize_visual_style_id(REPO_ROOT, "duotone_2d_vector", kind="video")

        blocks, meta = cc.build_creative_guidance(
            REPO_ROOT,
            kind="image",
            visual_style=SKILL_STYLIZED_MIX_PRESET_ID,
        )
        self.assertEqual(meta["visual_style"], SKILL_STYLIZED_MIX_PRESET_ID)
        self.assertEqual(len(meta["visual_style_pool"]), 21)
        self.assertEqual(meta["skill_source"], SKILL_NAME)
        for photo_id in ("cinematic_natural_film", "macro_tabletop_studio", "scandi_airy_lifestyle"):
            self.assertNotIn(photo_id, meta["visual_style_pool"])
        self.assertTrue(any("SKILL STYLIZED ROTATION MANDATE" in b for b in blocks))

        blocks_single, meta_single = cc.build_creative_guidance(
            REPO_ROOT,
            kind="image",
            visual_style="duotone_2d_vector",
        )
        self.assertEqual(meta_single["visual_style"], "duotone_2d_vector")
        self.assertTrue(any("duotone" in b.lower() for b in blocks_single))

    def test_zero_token_audit_prompt_and_queue_file_dedup(self):
        clean_prompt = (
            "Flat 2D modern two-tone duotone vector illustration of four minimalist gardening tools "
            "arranged in an invisible 2x2 layout on a pure solid white background, crisp rounded strokes, "
            "ample clean margin around each element, zero shadows."
        )
        clean_neg = (
            "text, letters, numbers, typography, words, labels, captions, logos, watermarks, "
            "photorealism, photography, realistic photo, 3D render, drop shadows, gradients, "
            "long text, paragraphs, body copy, printed writing, dense lettering, gibberish text"
        )
        self.assertEqual(audit_prompt_with_skill("clean", clean_prompt, clean_neg, project_root=REPO_ROOT), [])

        bad_prompt = "Photorealistic 35mm DSLR photograph of an AI poster with headline copy and $99 badge."
        bad_hits = audit_prompt_with_skill("bad", bad_prompt, clean_neg, project_root=REPO_ROOT)
        self.assertGreaterEqual(len(bad_hits), 3)
        joined = " | ".join(bad_hits).lower()
        self.assertIn("photorealism", joined)
        self.assertIn("layout-bait", joined)
        self.assertIn("acronyms", joined)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            incoming = root / "queues" / "incoming"
            incoming.mkdir(parents=True, exist_ok=True)
            hist_q = incoming / "existing_queue.json"
            hist_q.write_text(
                json.dumps(
                    {
                        "run_id": "TF_HIST",
                        "assets": [
                            {
                                "asset_type": "commercial_background",
                                "theme": "Nordic Greenhouse Botanical Gouache Background",
                                "prompt": clean_prompt,
                                "negative_prompt": clean_neg,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            new_q = incoming / "new_queue.json"
            new_q.write_text(
                json.dumps(
                    {
                        "run_id": "TF_NEW",
                        "assets": [
                            {
                                "asset_type": "commercial_background",
                                "theme": "Nordic Greenhouse Botanical Gouache Background",
                                "prompt": clean_prompt,
                                "negative_prompt": clean_neg,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = audit_queue_file_with_skill(new_q, project_root=root, dedup=True)
            self.assertTrue(res["available"])
            self.assertFalse(res["passed"])
            self.assertTrue(any("theme collision" in v for v in res["violations"]))

    def test_planner_strict_skill_audit_triggers_surgical_repair_and_records_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Copy config prompts & catalogs into isolated temp project root
            (root / "config" / "prompts").mkdir(parents=True, exist_ok=True)
            for fname in ("visual_styles.json", "camera_motions.json"):
                (root / "config" / fname).write_text(
                    (REPO_ROOT / "config" / fname).read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            for pfile in (REPO_ROOT / "config" / "prompts").glob("*.txt"):
                (root / "config" / "prompts" / pfile.name).write_text(
                    pfile.read_text(encoding="utf-8"),
                    encoding="utf-8",
                )
            (root / "schemas").mkdir(parents=True, exist_ok=True)
            for sfile in (REPO_ROOT / "schemas").glob("*.json"):
                (root / "schemas" / sfile.name).write_text(
                    sfile.read_text(encoding="utf-8"),
                    encoding="utf-8",
                )

            good_item_0 = {
                "domain": "botanical_art",
                "theme": "Terracotta Desert Cactus Matte Gouache 2D Background",
                "source_type": "TREND",
                "topic_score": 88,
                "aspect_ratio": "16:9",
                "palette": "warm terracotta, sage green, sandy ivory",
                "prompt": (
                    "Matte 2D editorial gouache illustration of stylized terracotta desert cacti and soft dunes "
                    "framing the left border, leaving an open uninterrupted sandy ivory background across the "
                    "right two-thirds, crisp hand-painted brushwork, flat graphic harmony."
                ),
                "negative_prompt": (
                    "text, letters, numbers, typography, logos, watermarks, photorealism, photography, "
                    "long text, paragraphs, body copy, printed writing, dense lettering, gibberish text"
                ),
                "research": {
                    "buyer_persona": "Indie skincare brand designer",
                    "buyer_use_case": "Wide editorial hero artwork",
                    "trend_signal": "Rising botanical gouache illustration searches",
                    "differentiation_reason": "Asymmetric matte gouache layout with broad open calm space",
                    "visual_style": "grainy_gouache_2d",
                    "metadata_seed_keywords": ["gouache", "cactus", "botanical", "illustration"],
                },
            }
            bad_item_1 = {
                "domain": "coffee_culture",
                "theme": "Morning Espresso Ceramic Cup Tabletop Study",
                "source_type": "TREND",
                "topic_score": 84,
                "aspect_ratio": "16:9",
                "palette": "warm espresso brown, oat cream, brushed brass",
                "prompt": (
                    "Photorealistic 50mm DSLR studio photograph of a ceramic espresso cup on a wooden table "
                    "styled as a cafe poster with headline copy space."
                ),
                "negative_prompt": "text, logos, watermarks",
                "research": {
                    "buyer_persona": "Cafe owner",
                    "buyer_use_case": "Hero banner",
                    "trend_signal": "Coffee visuals",
                    "differentiation_reason": "Warm lighting",
                    "visual_style": "duotone_2d_vector",
                    "metadata_seed_keywords": ["coffee", "espresso"],
                },
            }
            repaired_item_1 = {
                "domain": "coffee_culture",
                "theme": "Morning Espresso Pour-Over Two-Tone Duotone 2D Artwork",
                "source_type": "TREND",
                "topic_score": 86,
                "aspect_ratio": "16:9",
                "palette": "deep espresso ink, warm caramel amber, soft cream",
                "prompt": (
                    "Modern two-tone duotone 2D vector illustration of a pour-over coffee carafe, steam swirl, "
                    "and ceramic mug nestled along the bottom-left corner with open uninterrupted soft cream "
                    "background across the upper-right area, clean geometric curves, flat spot fills."
                ),
                "negative_prompt": (
                    "text, letters, numbers, typography, logos, watermarks, photorealism, photography, "
                    "3D render, drop shadows, long text, paragraphs, body copy, printed writing, dense lettering, gibberish text"
                ),
                "research": {
                    "buyer_persona": "Specialty coffee roaster",
                    "buyer_use_case": "Packaging wrap and web hero visual",
                    "trend_signal": "Duotone vector coffee artwork",
                    "differentiation_reason": "Clean two-tone vector simplicity with open cream breathing space",
                    "visual_style": "duotone_2d_vector",
                    "metadata_seed_keywords": ["coffee", "duotone", "vector", "minimalist"],
                },
            }

            calls: list[list[str]] = []
            seen_briefs: list[dict] = []

            def fake_run(cmd, **_kwargs):
                if "--help" in cmd:
                    return _completed(0, stdout="--output-format -p")
                calls.append(list(cmd))
                brief_files = sorted((root / "work_io" / "topic_finder" / "planner_briefs").glob("brief_image_*.json"))
                seen_briefs.append(json.loads(brief_files[-1].read_text(encoding="utf-8")))
                if len(calls) == 1:
                    payload = {"batch_notes": "Initial stylized batch", "items": [good_item_0, bad_item_1]}
                else:
                    # Surgical partial repair receives only the single offending slot!
                    payload = {"batch_notes": "Surgically repaired slot 1", "items": [repaired_item_1]}
                return _completed(0, stdout=json.dumps({"response": json.dumps(payload)}))

            result = plan_stock_queue(
                project_root=root,
                kind="image",
                image_type="commercial_background",
                count=2,
                planner="agy",
                visual_style=SKILL_STYLIZED_MIX_PRESET_ID,
                allow_no_trends=True,
                enforce_skill_audit=True,
                executable="agy",
                run_fn=fake_run,
                progress=lambda _: None,
            )
            self.assertEqual(result.attempts, 2)
            self.assertEqual(len(calls), 2)
            self.assertEqual(seen_briefs[1]["repair_mode"], "partial_replace")
            self.assertEqual(seen_briefs[1]["requested_count"], 1)
            self.assertEqual(seen_briefs[1]["kept_item_themes"], [good_item_0["theme"]])
            assert result.queue is not None
            queue = result.queue
            self.assertEqual(len(queue["assets"]), 2)
            # Slot 0 preserved verbatim; slot 1 replaced cleanly
            self.assertEqual(queue["assets"][0]["theme"], good_item_0["theme"])
            self.assertEqual(queue["assets"][1]["theme"], repaired_item_1["theme"])
            audit_meta = queue["research"]["skill_audit"]
            self.assertEqual(audit_meta["skill"], SKILL_NAME)
            self.assertTrue(audit_meta["enforced"])
            self.assertTrue(audit_meta["passed"])
            self.assertEqual(audit_meta["violation_count"], 0)

    def test_cron_runner_uses_skill_trends_style_and_enforces_zero_token_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            incoming = root / "queues" / "incoming"
            incoming.mkdir(parents=True, exist_ok=True)

            # 1) PASS flow with Skill Trends seeds + skill_stylized_mix + strict audit
            pass_job = CronJob(
                id="job_skill_pass",
                name="Skill 21风格定时新选题",
                task_type="research",
                times=["09:00"],
                planner="agy",
                research_mode="fresh",
                research_image_type="commercial_background",
                research_visual_style=SKILL_STYLIZED_MIX_PRESET_ID,
                research_count=2,
                trends_preset=SKILL_TRENDS_PRESET_ID,
                trends_geo="US",
                strict_skill_audit=True,
            ).validate()
            upsert_cron_job(root, pass_job)

            cmds: list[list[str]] = []

            def fake_subproc_pass(cmd, *, cwd):
                cmds.append(list(cmd))
                if any("fetch_google_trends.py" in part for part in cmd):
                    return _completed(0, stdout="work_io/topic_finder/trends_skill.json\n")
                out_q = incoming / "agy_skill_clean.json"
                out_q.write_text(
                    json.dumps(
                        {
                            "run_id": "TF_SKILL_PASS",
                            "assets": [
                                {
                                    "asset_type": "commercial_background",
                                    "theme": "Alpine Botanical Linocut Folk 2D Illustration",
                                    "prompt": (
                                        "2D linocut folk-art print illustration of alpine wildflowers on "
                                        "an open cream paper backdrop with hand-carved relief texture."
                                    ),
                                    "negative_prompt": (
                                        "text, letters, numbers, typography, logos, photorealism, photography, "
                                        "long text, paragraphs, body copy, printed writing, dense lettering, gibberish text"
                                    ),
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                return _completed(0, stdout="queues/incoming/agy_skill_clean.json\n")

            rep = run_cron_job(root, "job_skill_pass", subprocess_runner=fake_subproc_pass)
            self.assertEqual(rep["status"], "COMPLETE")
            self.assertEqual(len(cmds), 2)
            trends_cmd, plan_cmd = cmds
            self.assertIn("--keywords-file", trends_cmd)
            self.assertTrue(any("trends_keywords_stylized.txt" in arg for arg in trends_cmd))
            self.assertIn("--preset", trends_cmd)
            self.assertIn("none", trends_cmd)
            self.assertIn("--visual-style", plan_cmd)
            self.assertIn(SKILL_STYLIZED_MIX_PRESET_ID, plan_cmd)
            self.assertIn("--strict-skill-audit", plan_cmd)
            self.assertTrue(rep["research"]["skill_audit"]["available"])
            self.assertTrue(rep["research"]["skill_audit"]["passed"])

            # 2) FAIL flow: photorealistic output is blocked when strict_skill_audit=True
            def fake_subproc_bad(cmd, *, cwd):
                if any("fetch_google_trends.py" in part for part in cmd):
                    return _completed(0, stdout="work_io/topic_finder/trends_skill.json\n")
                out_q = incoming / "agy_skill_bad.json"
                out_q.write_text(
                    json.dumps(
                        {
                            "run_id": "TF_SKILL_BAD",
                            "assets": [
                                {
                                    "asset_type": "commercial_background",
                                    "theme": "Candid Street Coffee Real Photo",
                                    "prompt": "Photorealistic 35mm DSLR photograph of a street cafe menu poster.",
                                    "negative_prompt": "text",
                                }
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                return _completed(0, stdout="queues/incoming/agy_skill_bad.json\n")

            rep_fail = run_cron_job(root, "job_skill_pass", subprocess_runner=fake_subproc_bad)
            self.assertEqual(rep_fail["status"], "FAILED")
            self.assertIn("Skill 0-Token 门禁校验未通过", rep_fail["summary"])


if __name__ == "__main__":
    unittest.main()
