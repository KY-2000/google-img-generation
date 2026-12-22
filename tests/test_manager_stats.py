from __future__ import annotations

import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import stock_batch_manager
from stock_pipeline.batch_manager import QueueState, new_run_dir, run_manager
from stock_pipeline.manager_stats import (
    TIME_RANGES,
    classify_recovery_assets,
    collect_statistics,
    format_time_window_label,
    run_recovery,
    time_window_bounds,
)
from stock_pipeline.orchestrator import StockPipeline
from stock_pipeline.registry import Registry
from tests.test_stock_pipeline import sample_asset, sample_model_metadata, sample_queue

SOURCE_ROOT = Path(__file__).resolve().parents[1]
COMMIT = "b" * 40
TIME = "2026-12-01T08:00:00+08:00"


def _png_bytes(size: tuple[int, int] = (32, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(40, 100, 140)).save(buf, format="PNG")
    return buf.getvalue()


def _write_receipts(batch: Path, receipts: Path) -> None:
    manifest = json.loads((batch / "batch_manifest.json").read_text(encoding="utf-8"))
    receipts.mkdir(parents=True, exist_ok=True)
    for item in manifest["items"]:
        receipt = {
            "status": "saved_draft",
            "saved_at": "2026-12-04T09:30:00+00:00",
            "filename": item["filename"],
            "image_sha256": item["image_sha256"],
            "title": item["title"],
            "keywords": item["keywords"],
            "category": item["category"],
        }
        (receipts / f"{item['filename']}.saved.json").write_text(json.dumps(receipt), encoding="utf-8")


class TimeWindowTests(unittest.TestCase):
    def test_seven_windows_monotonic_and_local_boundaries(self):
        tz = timezone(timedelta(hours=8))
        now = datetime(2026, 12, 4, 15, 30, 0, tzinfo=tz)
        today_start = datetime(2026, 12, 4, 0, 0, 0, tzinfo=tz)

        self.assertEqual(len(TIME_RANGES), 7)
        self.assertEqual(time_window_bounds("all_time", now=now), (None, None))
        self.assertEqual(time_window_bounds("today", now=now), (today_start, None))
        self.assertEqual(time_window_bounds("yesterday", now=now), (today_start - timedelta(days=1), today_start))
        self.assertEqual(time_window_bounds("last_3_days", now=now), (today_start - timedelta(days=2), None))
        self.assertEqual(time_window_bounds("last_7_days", now=now), (today_start - timedelta(days=6), None))
        self.assertEqual(time_window_bounds("last_14_days", now=now), (today_start - timedelta(days=13), None))
        self.assertEqual(time_window_bounds("last_30_days", now=now), (today_start - timedelta(days=29), None))
        self.assertEqual(format_time_window_label("today", now=now), "2026-12-04 (local)")
        self.assertEqual(format_time_window_label("yesterday", now=now), "2026-12-03 (local)")

        with self.assertRaises(ValueError):
            time_window_bounds("last_99_days", now=now)


class StatisticsAndRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("stock_pipeline.queue_claims.QueueClaims.acquire", return_value=True))
        self.enterContext(patch("stock_pipeline.queue_claims.QueueClaims.recover", return_value=True))
        self.enterContext(patch("stock_pipeline.asset_ranges.bounds", return_value=(1, 999999)))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "queues/incoming").mkdir(parents=True)
        shutil.copytree(SOURCE_ROOT / "schemas", self.root / "schemas")
        shutil.copy2(SOURCE_ROOT / "category-code.txt", self.root)
        (self.root / "config").mkdir()
        (self.root / "config/stock_icon_pipeline.json").write_text('{"image":{"minimum_resolution":32}}', encoding="utf-8")
        self.db = self.root / "data/stock_pipeline.sqlite"

    def _seed_queue(self, run_id: str, *assets: dict) -> dict:
        queue = sample_queue(*assets)
        queue["run_id"] = run_id
        queue["generated_at"] = TIME
        with Registry(self.db) as registry:
            registry.register_queue(queue)
        return queue

    def _write_good_asset_files(self, registry: Registry, aid: str, *, with_metadata: bool = True,
                                dreamstime: bool = False, keyword_count: int | None = None):
        asset_dir = self.root / "output/assets" / aid
        asset_dir.mkdir(parents=True, exist_ok=True)
        img = asset_dir / "original.png"
        img.write_bytes(_png_bytes((32, 32)))
        registry.update_asset(
            aid,
            generation_prompt="Clean studio icon prompt",
            image_prompt_version="IMG_V1",
            image_model="gemini-3-pro-image",
            metadata_prompt_version="META_V2",
            metadata_model="gemini-3.8-flash",
            image_path=str(img),
            upload_filename=f"{aid}.png",
            generated_at="2026-12-03T10:00:00+00:00",
        )
        if with_metadata:
            meta = sample_model_metadata()
            if dreamstime:
                (asset_dir / "dreamstime_metadata.json").write_text(
                    json.dumps({
                        "title": "Clean minimal vector icons",
                        "description": "Clean minimal vector icons on white background.",
                        "keywords": ["minimal", "icons", "vector"],
                        "subject_category_codes": [112],
                    }),
                    encoding="utf-8",
                )
            else:
                from stock_pipeline.metadata_validator import enrich_metadata, parse_categories, validate_metadata

                categories = parse_categories((self.root / "category-code.txt").read_text(encoding="utf-8"))
                validated = validate_metadata(enrich_metadata(meta, aid), aid, categories)
                if keyword_count is not None:
                    validated["keywords"] = validated["keywords"][:keyword_count]
                    validated["keyword_count"] = len(validated["keywords"])
                (asset_dir / "metadata.json").write_text(json.dumps(validated), encoding="utf-8")
                registry.update_asset(
                    aid,
                    title=validated["title"],
                    keywords_json=json.dumps(validated["keywords"]),
                    category_code=validated["category_code"],
                    category_name=validated["category_name"],
                    metadata_generated_at="2026-12-03T10:05:00+00:00",
                )

    def test_empty_workspace_returns_zero_stats(self):
        stats = collect_statistics(self.root, "all_time")
        self.assertEqual(stats["metrics"]["attempted_images"], 0)
        self.assertEqual(stats["metrics"]["images_generated"], 0)
        self.assertEqual(stats["metrics"]["metadata_generated"], 0)
        self.assertEqual(stats["metrics"]["uploaded_images"], 0)
        self.assertEqual(stats["metrics"]["total_model_calls"], 0)
        self.assertEqual(stats["model_calls"], [])
        self.assertEqual(stats["recovery"]["counts"], {"images": 0, "metadata": 0, "uploads": 0, "all": 0})

    def test_legacy_pre_upgrade_db_and_reports_merge_across_windows(self):
        # Create a legacy DB WITHOUT model_call_events or asset_events tables.
        self.db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db)
        conn.executescript(
            """
            CREATE TABLE assets (
                asset_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, domain TEXT NOT NULL,
                theme TEXT NOT NULL, source_type TEXT NOT NULL, topic_score REAL NOT NULL,
                topic_bucket TEXT NOT NULL, status TEXT NOT NULL, topic_finder_version TEXT NOT NULL,
                icon_1 TEXT NOT NULL, icon_2 TEXT NOT NULL, icon_3 TEXT NOT NULL, icon_4 TEXT NOT NULL,
                palette TEXT NOT NULL, generation_prompt TEXT, image_path TEXT, upload_filename TEXT,
                created_at TEXT NOT NULL, generated_at TEXT, metadata_generated_at TEXT,
                uploaded_at TEXT, error TEXT, retry_count INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        tz = timezone(timedelta(hours=8))
        now = datetime(2026, 12, 4, 14, 0, 0, tzinfo=tz)
        t_today = datetime(2026, 12, 4, 10, 0, 0, tzinfo=tz).isoformat()
        t_yesterday = datetime(2026, 12, 3, 12, 0, 0, tzinfo=tz).isoformat()
        t_5d = datetime(2026, 11, 29, 12, 0, 0, tzinfo=tz).isoformat()
        t_45d = datetime(2026, 10, 20, 12, 0, 0, tzinfo=tz).isoformat()

        rows = [
            ("AST000001", "TF_OLD", "d", "t1", "s", 80.0, "APPROVED", "UPLOADED_DRAFT", "TF_V1_1",
             "i1", "i2", "i3", "i4", "p", "prompt", None, "AST000001.png", t_45d, t_45d, t_45d, t_45d, None, 0),
            ("AST000002", "TF_MID", "d", "t2", "s", 80.0, "APPROVED", "UPLOADED_DRAFT", "TF_V1_1",
             "i1", "i2", "i3", "i4", "p", "prompt", None, "AST000002.png", t_5d, t_5d, t_5d, t_5d, None, 0),
            ("AST000003", "TF_YEST", "d", "t3", "s", 80.0, "APPROVED", "READY_TO_STAGE", "TF_V1_1",
             "i1", "i2", "i3", "i4", "p", "prompt", None, "AST000003.png", t_yesterday, t_yesterday, t_yesterday, None, None, 0),
            ("AST000004", "TF_TODAY", "d", "t4", "s", 80.0, "APPROVED", "IMAGE_QC_FAILED", "TF_V1_1",
             "i1", "i2", "i3", "i4", "p", "prompt", None, "AST000004.png", t_today, None, None, None, "low res", 1),
            ("AST000005", "TF_TODAY", "d", "t5", "s", 80.0, "APPROVED", "QUEUED", "TF_V1_1",
             "i1", "i2", "i3", "i4", "p", None, None, None, t_today, None, None, None, None, 0),
        ]
        conn.executemany(
            "INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.commit()
        conn.close()

        # Legacy report.json (pre-upgrade: no model_calls_persisted flag)
        legacy_run = self.root / "output/stock_manager/runs/legacy1"
        legacy_run.mkdir(parents=True)
        (legacy_run / "report.json").write_text(
            json.dumps({
                "status": "COMPLETE",
                "completed_at": t_yesterday,
                "model_calls": [
                    {"operation": "image_generation", "provider": "vertex", "model": "gemini-3-pro-image",
                     "calls": 2, "succeeded": 1, "failed": 1, "cancelled": 0},
                    {"operation": "metadata_generation", "provider": "nim", "model": "qwen",
                     "calls": 1, "succeeded": 1, "failed": 0, "cancelled": 0},
                ],
            }),
            encoding="utf-8",
        )
        # Legacy Dreamstime state without verified_at (should count in all_time only)
        dt_state = self.root / "output/stock_manager/dreamstime_uploads.json"
        dt_state.parent.mkdir(parents=True, exist_ok=True)
        dt_state.write_text(
            json.dumps({"images": {}, "batches": {"Dreamstime_1.csv": {"assets": ["AST000099"], "verified": True}}}),
            encoding="utf-8",
        )

        all_stats = collect_statistics(self.root, "all_time", now=now)["metrics"]
        self.assertEqual(all_stats["attempted_images"], 4)  # QUEUED AST000005 excluded
        self.assertEqual(all_stats["images_generated"], 3)  # IMAGE_QC_FAILED AST000004 excluded
        self.assertEqual(all_stats["metadata_generated"], 3)
        self.assertEqual(all_stats["uploaded_adobe"], 2)
        self.assertEqual(all_stats["uploaded_dreamstime"], 1)
        self.assertEqual(all_stats["uploaded_images"], 3)
        self.assertEqual(all_stats["image_model_calls"], 2)
        self.assertEqual(all_stats["metadata_model_calls"], 1)

        today_stats = collect_statistics(self.root, "today", now=now)["metrics"]
        self.assertEqual(today_stats["attempted_images"], 1)  # today IMAGE_QC_FAILED only
        self.assertEqual(today_stats["images_generated"], 0)
        self.assertEqual(today_stats["metadata_generated"], 0)
        self.assertEqual(today_stats["uploaded_images"], 0)
        self.assertEqual(today_stats["image_model_calls"], 0)  # yesterday's legacy report excluded

        yest_stats = collect_statistics(self.root, "yesterday", now=now)["metrics"]
        self.assertEqual(yest_stats["attempted_images"], 1)
        self.assertEqual(yest_stats["images_generated"], 1)
        self.assertEqual(yest_stats["metadata_generated"], 1)
        self.assertEqual(yest_stats["uploaded_images"], 0)
        self.assertEqual(yest_stats["image_model_calls"], 2)

        d3_stats = collect_statistics(self.root, "last_3_days", now=now)["metrics"]
        self.assertEqual(d3_stats["attempted_images"], 2)  # yesterday + today
        self.assertEqual(d3_stats["images_generated"], 1)  # today failed QC

        d7_stats = collect_statistics(self.root, "last_7_days", now=now)["metrics"]
        self.assertEqual(d7_stats["attempted_images"], 3)  # 5d + yesterday + today
        self.assertEqual(d7_stats["uploaded_adobe"], 1)  # 5d

        d30_stats = collect_statistics(self.root, "last_30_days", now=now)["metrics"]
        self.assertEqual(d30_stats["attempted_images"], 3)  # 45d excluded

    def test_no_double_counting_between_event_tables_and_reports(self):
        queue = sample_queue(sample_asset("AST000001"))
        queue["run_id"] = "TF_NODUP"
        queue["generated_at"] = TIME
        incoming = self.root / "queues/incoming/nodup.json"
        incoming.write_text(json.dumps(queue), encoding="utf-8")

        def fake_gen(**_kw):
            return _png_bytes((32, 32))

        def fake_meta(**_kw):
            return json.dumps(sample_model_metadata())

        def fake_pipeline(**kw):
            return StockPipeline(**kw, image_generate_bytes=fake_gen, metadata_generate_text=fake_meta, max_attempts=1)

        def fake_uploader(_root, batch, receipts, **_kw):
            _write_receipts(batch, receipts)

        run_dir = new_run_dir(self.root)
        report = run_manager(
            self.root, COMMIT, TIME, run_dir,
            pipeline_factory=fake_pipeline, uploader=fake_uploader,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash",
            metadata_provider="vertex",
        )
        self.assertEqual(report["status"], "COMPLETE")
        self.assertTrue(report.get("model_calls_persisted"))

        stats = collect_statistics(self.root, "all_time")
        metrics = stats["metrics"]
        self.assertEqual(metrics["attempted_images"], 1)
        self.assertEqual(metrics["images_generated"], 1)
        self.assertEqual(metrics["metadata_generated"], 1)
        self.assertEqual(metrics["uploaded_adobe"], 1)
        self.assertEqual(metrics["uploaded_images"], 1)
        self.assertEqual(metrics["image_model_calls"], 1)
        self.assertEqual(metrics["metadata_model_calls"], 1)
        self.assertEqual(metrics["total_model_calls"], 2)

    def test_classifier_partitions_all_states_and_platforms(self):
        self._seed_queue(
            "TF_ADOBE",
            sample_asset("AST000001"),  # IMAGE_QC_FAILED -> images
            sample_asset("AST000002"),  # FAILED no image -> images
            sample_asset("AST000003"),  # FAILED with image -> metadata
            sample_asset("AST000004"),  # METADATA_QC_FAILED -> metadata
            sample_asset("AST000005"),  # METADATA_PENDING -> metadata
            sample_asset("AST000006"),  # READY_TO_STAGE -> uploads
            sample_asset("AST000007"),  # UPLOADED_DRAFT -> none
            sample_asset("AST000008"),  # QUEUED -> none
        )
        self._seed_queue("TF_LOCAL_abc", sample_asset("AST000009"))  # READY_TO_UPLOAD local -> uploads
        self._seed_queue("TF_DREAMSTIME_xyz", sample_asset("AST000010"))  # Dreamstime pending upload

        with Registry(self.db) as registry:
            self._write_good_asset_files(registry, "AST000001", with_metadata=False)
            registry.set_status_for_test("AST000001", "IMAGE_QC_FAILED")
            registry.update_asset("AST000001", error="low res")

            registry.mark_failed("AST000002", "timeout")

            self._write_good_asset_files(registry, "AST000003", with_metadata=False)
            registry.mark_failed("AST000003", "metadata API error")

            self._write_good_asset_files(registry, "AST000004", with_metadata=False)
            registry.set_status_for_test("AST000004", "METADATA_QC_FAILED")
            registry.update_asset("AST000004", error="too few keywords")

            self._write_good_asset_files(registry, "AST000005", with_metadata=False)
            registry.set_status_for_test("AST000005", "METADATA_PENDING")

            self._write_good_asset_files(registry, "AST000006", with_metadata=True)
            registry.set_status_for_test("AST000006", "READY_TO_STAGE")

            self._write_good_asset_files(registry, "AST000007", with_metadata=True)
            registry.set_status_for_test("AST000007", "UPLOADED_DRAFT")

            self._write_good_asset_files(registry, "AST000009", with_metadata=True)
            registry.set_status_for_test("AST000009", "READY_TO_UPLOAD")

            self._write_good_asset_files(registry, "AST000010", with_metadata=True, dreamstime=True)
            registry.set_status_for_test("AST000010", "READY_TO_STAGE")

        adobe = classify_recovery_assets(self.root, upload_platform="adobe")
        self.assertEqual([x["asset_id"] for x in adobe["images"]], ["AST000001", "AST000002"])
        self.assertEqual([x["asset_id"] for x in adobe["metadata"]], ["AST000003", "AST000004", "AST000005"])
        self.assertEqual([x["asset_id"] for x in adobe["uploads"]], ["AST000006", "AST000009"])
        self.assertEqual(adobe["uploads"][1]["lane"], "local")
        self.assertEqual(adobe["counts"], {"images": 2, "metadata": 3, "uploads": 2, "all": 7})
        self.assertEqual(adobe["other_platform"], "dreamstime")
        self.assertEqual(adobe["other_platform_count"], 1)

        dt = classify_recovery_assets(self.root, upload_platform="dreamstime")
        self.assertEqual([x["asset_id"] for x in dt["uploads"]], ["AST000010"])
        self.assertEqual(dt["counts"], {"images": 0, "metadata": 0, "uploads": 1, "all": 1})
        self.assertEqual(dt["other_platform_count"], 7)

    def test_retry_uploads_regenerates_short_keyword_lists_before_staging(self):
        short, valid = "AST000001", "AST000002"
        self._seed_queue("TF_SHORT_KEYWORDS", sample_asset(short), sample_asset(valid))
        with Registry(self.db) as registry:
            for aid, count in ((short, 29), (valid, 35)):
                self._write_good_asset_files(registry, aid, keyword_count=count)
                registry.set_status_for_test(aid, "READY_TO_UPLOAD")

        metadata_calls = []

        def generate_metadata(**kwargs):
            metadata_calls.append(kwargs["asset_id"])
            return json.dumps(sample_model_metadata())

        def generate_image(**_kwargs):
            self.fail("Upload retry must reuse the existing image")

        def pipeline(**kwargs):
            return StockPipeline(**kwargs, image_generate_bytes=generate_image, metadata_generate_text=generate_metadata)

        def upload(_root, batch, receipts, **_kwargs):
            _write_receipts(batch, receipts)

        report = run_recovery(
            self.root, new_run_dir(self.root), mode="uploads", pipeline_factory=pipeline, uploader=upload,
            metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(report["status"], "COMPLETE", report)
        self.assertEqual(report["uploaded"], 2)
        self.assertEqual(report["generated"], 0)
        self.assertEqual(metadata_calls, [short])

    def test_retry_uploads_excludes_metadata_that_still_fails_after_regeneration(self):
        short, valid = "AST000001", "AST000002"
        self._seed_queue("TF_SHORT_KEYWORDS", sample_asset(short), sample_asset(valid))
        with Registry(self.db) as registry:
            self._write_good_asset_files(registry, short, keyword_count=30)
            self._write_good_asset_files(registry, valid, keyword_count=35)
            for aid in (short, valid):
                registry.set_status_for_test(aid, "READY_TO_UPLOAD")

        def generate_metadata(**_kwargs):
            metadata = sample_model_metadata()
            metadata["keywords"] = metadata["keywords"][:30]
            return json.dumps(metadata)

        def pipeline(**kwargs):
            return StockPipeline(**kwargs, metadata_generate_text=generate_metadata)

        def upload(_root, batch, receipts, **_kwargs):
            _write_receipts(batch, receipts)

        report = run_recovery(
            self.root, new_run_dir(self.root), mode="uploads", pipeline_factory=pipeline, uploader=upload,
            metadata_model="gemini-3.8-flash", metadata_provider="vertex", max_workers=2,
        )
        self.assertEqual(report["uploaded"], 1, report)
        self.assertIn(short, report["last_error"])
        with Registry(self.db, read_only=True) as registry:
            self.assertEqual(registry.get_asset(short)["status"], "METADATA_QC_FAILED")
            self.assertEqual(registry.get_asset(valid)["status"], "UPLOADED_DRAFT")

    def test_recovery_modes_images_metadata_uploads_step_by_step(self):
        self._seed_queue(
            "TF_STEP",
            sample_asset("AST000001"),  # IMAGE_QC_FAILED (bad 16x16 image)
            sample_asset("AST000002"),  # FAILED (no image)
            sample_asset("AST000003"),  # METADATA_QC_FAILED (good image)
            sample_asset("AST000004"),  # READY_TO_STAGE (ready to upload)
        )
        self._seed_queue("TF_LOCAL_lane", sample_asset("AST000005"))  # local READY_TO_STAGE

        with Registry(self.db) as registry:
            # AST000001: bad 16x16 PNG on disk -> IMAGE_QC_FAILED
            d1 = self.root / "output/assets/AST000001"
            d1.mkdir(parents=True)
            bad_img = d1 / "original.png"
            bad_img.write_bytes(_png_bytes((16, 16)))
            registry.update_asset(
                "AST000001",
                generation_prompt="Clean studio icon prompt",
                image_path=str(bad_img),
                upload_filename="AST000001.png",
            )
            registry.set_status_for_test("AST000001", "IMAGE_QC_FAILED")
            registry.update_asset("AST000001", error="image QC failed: 16x16")

            # AST000002: FAILED before image created
            registry.mark_failed("AST000002", "provider timeout")

            # AST000003: METADATA_QC_FAILED with good 32x32 image
            self._write_good_asset_files(registry, "AST000003", with_metadata=False)
            registry.set_status_for_test("AST000003", "METADATA_QC_FAILED")
            registry.update_asset("AST000003", error="Title too long")

            # AST000004 & AST000005: ready to upload
            self._write_good_asset_files(registry, "AST000004", with_metadata=True)
            registry.set_status_for_test("AST000004", "READY_TO_STAGE")
            self._write_good_asset_files(registry, "AST000005", with_metadata=True)
            registry.set_status_for_test("AST000005", "READY_TO_STAGE")

            qstate = QueueState(registry)
            qstate.save("TF_STEP", "id-step", {"source_file": "queues/incoming/step.json", "total_assets": 4})

        image_calls = []
        metadata_calls = []
        upload_receipt_dirs = []

        def fake_gen(**kw):
            image_calls.append(kw["prompt"])
            return _png_bytes((32, 32))

        def fake_meta(**kw):
            metadata_calls.append((kw["asset_id"], kw["system_prompt"]))
            return json.dumps(sample_model_metadata())

        def fake_pipeline(**kw):
            return StockPipeline(**kw, image_generate_bytes=fake_gen, metadata_generate_text=fake_meta, max_attempts=1)

        def fake_uploader(_root, batch, receipts, **_kw):
            upload_receipt_dirs.append(receipts)
            _write_receipts(batch, receipts)

        # 1) Retry Failed Uploads FIRST — must succeed without being blocked by AST000001-003 and with 0 model calls!
        rep_up = run_recovery(
            self.root, new_run_dir(self.root), mode="uploads",
            pipeline_factory=fake_pipeline, uploader=fake_uploader,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(rep_up["status"], "COMPLETE")
        self.assertEqual(rep_up["uploaded"], 2)
        self.assertEqual(image_calls, [])
        self.assertEqual(metadata_calls, [])
        # Cloud and local used separate receipt directories
        self.assertEqual(len(upload_receipt_dirs), 2)
        self.assertEqual(upload_receipt_dirs[0].name, "adobe_receipts")
        self.assertEqual(upload_receipt_dirs[1].name, "local")
        with Registry(self.db, read_only=True) as registry:
            self.assertEqual(registry.get_asset("AST000004")["status"], "UPLOADED_DRAFT")
            self.assertEqual(registry.get_asset("AST000005")["status"], "UPLOADED_DRAFT")
            self.assertEqual(registry.get_asset("AST000001")["status"], "IMAGE_QC_FAILED")

        # 2) Retry Failed Images — must regenerate AST000001 & AST000002 to METADATA_PENDING, 0 metadata calls, 0 uploads!
        rep_img = run_recovery(
            self.root, new_run_dir(self.root), mode="images",
            pipeline_factory=fake_pipeline, uploader=fake_uploader,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(rep_img["status"], "COMPLETE")
        self.assertEqual(len(image_calls), 2)
        self.assertEqual(metadata_calls, [])
        with Registry(self.db, read_only=True) as registry:
            self.assertEqual(registry.get_asset("AST000001")["status"], "METADATA_PENDING")
            self.assertEqual(registry.get_asset("AST000002")["status"], "METADATA_PENDING")
            self.assertEqual(registry.get_asset("AST000003")["status"], "METADATA_QC_FAILED")

        # 3) Retry Failed Metadata — now covers AST000001, AST000002 (METADATA_PENDING), and AST000003 (METADATA_QC_FAILED)!
        rep_meta = run_recovery(
            self.root, new_run_dir(self.root), mode="metadata",
            pipeline_factory=fake_pipeline, uploader=fake_uploader,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(rep_meta["status"], "COMPLETE")
        self.assertEqual(len(image_calls), 2)  # No additional image calls!
        self.assertEqual([aid for aid, _ in metadata_calls], ["AST000001", "AST000002", "AST000003"])
        # Verify repair_reason was preserved in system prompt for AST000003!
        self.assertIn("Title too long", metadata_calls[2][1])
        with Registry(self.db, read_only=True) as registry:
            for aid in ("AST000001", "AST000002", "AST000003"):
                self.assertEqual(registry.get_asset(aid)["status"], "READY_TO_STAGE")

        # Verify stats recorded cleanly with zero double-counting!
        stats = collect_statistics(self.root, "all_time")["metrics"]
        self.assertEqual(stats["image_model_calls"], 2)
        self.assertEqual(stats["metadata_model_calls"], 3)
        self.assertEqual(stats["uploaded_adobe"], 2)

    def test_recovery_mode_all_end_to_end(self):
        self._seed_queue(
            "TF_ALL",
            sample_asset("AST000001"),  # IMAGE_QC_FAILED
            sample_asset("AST000002"),  # METADATA_QC_FAILED
            sample_asset("AST000003"),  # READY_TO_STAGE
        )
        with Registry(self.db) as registry:
            d1 = self.root / "output/assets/AST000001"
            d1.mkdir(parents=True)
            bad = d1 / "original.png"
            bad.write_bytes(_png_bytes((16, 16)))
            registry.update_asset("AST000001", generation_prompt="p", image_path=str(bad), upload_filename="AST000001.png")
            registry.set_status_for_test("AST000001", "IMAGE_QC_FAILED")
            self._write_good_asset_files(registry, "AST000002", with_metadata=False)
            registry.set_status_for_test("AST000002", "METADATA_QC_FAILED")
            self._write_good_asset_files(registry, "AST000003", with_metadata=True)
            registry.set_status_for_test("AST000003", "READY_TO_STAGE")

        def fake_pipeline(**kw):
            return StockPipeline(
                **kw,
                image_generate_bytes=lambda **_k: _png_bytes((32, 32)),
                metadata_generate_text=lambda **_k: json.dumps(sample_model_metadata()),
                max_attempts=1,
            )

        def fake_uploader(_root, batch, receipts, **_kw):
            _write_receipts(batch, receipts)

        rep = run_recovery(
            self.root, new_run_dir(self.root), mode="all",
            pipeline_factory=fake_pipeline, uploader=fake_uploader,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(rep["status"], "COMPLETE")
        self.assertEqual(rep["generated"], 1)
        self.assertEqual(rep["uploaded"], 3)
        self.assertEqual(classify_recovery_assets(self.root)["counts"]["all"], 0)

        metrics = collect_statistics(self.root, "all_time")["metrics"]
        self.assertEqual(metrics["image_model_calls"], 1)
        self.assertEqual(metrics["metadata_model_calls"], 2)
        self.assertEqual(metrics["uploaded_adobe"], 3)

    def test_max_images_defers_remaining_failed_images_without_losing_them(self):
        self._seed_queue("TF_LIMIT", sample_asset("AST000001"), sample_asset("AST000002"))
        with Registry(self.db) as registry:
            for aid in ("AST000001", "AST000002"):
                folder = self.root / "output/assets" / aid
                folder.mkdir(parents=True)
                img = folder / "original.png"
                img.write_bytes(_png_bytes((16, 16)))
                registry.update_asset(aid, generation_prompt="p", image_path=str(img), upload_filename=f"{aid}.png")
                registry.set_status_for_test(aid, "IMAGE_QC_FAILED")

        def fake_pipeline(**kw):
            return StockPipeline(**kw, image_generate_bytes=lambda **_k: _png_bytes((32, 32)), max_attempts=1)

        rep = run_recovery(
            self.root, new_run_dir(self.root), mode="images",
            pipeline_factory=fake_pipeline, max_images=1,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(rep["status"], "LIMIT_REACHED")
        self.assertEqual(rep["generation_deferred"], 1)
        after = classify_recovery_assets(self.root)
        # AST000001 moved to metadata pending; AST000002 remained in failed images!
        self.assertEqual([x["asset_id"] for x in after["images"]], ["AST000002"])
        self.assertEqual([x["asset_id"] for x in after["metadata"]], ["AST000001"])

    def test_worker_recovery_mode_skips_git_sync(self):
        run_dir = new_run_dir(self.root)
        with (
            patch.object(stock_batch_manager, "ROOT", self.root),
            patch.object(stock_batch_manager, "git_sync") as git_sync_mock,
            patch.object(stock_batch_manager, "print", create=True),
        ):
            code = stock_batch_manager.worker(run_dir, None, None, recovery_mode="uploads")
        self.assertEqual(code, 0)
        git_sync_mock.assert_not_called()
        saved = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "NO_WORK")
        self.assertEqual(saved["recovery_mode"], "uploads")

    def test_recovery_parallel_workers_and_dreamstime_upload_event(self):
        self._seed_queue("TF_PAR", sample_asset("AST000001"), sample_asset("AST000002"))
        self._seed_queue("TF_DREAMSTIME_batch1", sample_asset("AST000003"))
        with Registry(self.db) as registry:
            registry.mark_failed("AST000001", "err1")
            registry.mark_failed("AST000002", "err2")
            self._write_good_asset_files(registry, "AST000003", with_metadata=True, dreamstime=True)
            registry.set_status_for_test("AST000003", "READY_TO_STAGE")

        def fake_pipeline(**kw):
            return StockPipeline(**kw, image_generate_bytes=lambda **_k: _png_bytes((32, 32)), max_attempts=1)

        rep_par = run_recovery(
            self.root, new_run_dir(self.root), mode="images",
            pipeline_factory=fake_pipeline, max_workers=2,
            image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
        )
        self.assertEqual(rep_par["status"], "COMPLETE")
        self.assertEqual(rep_par["generated"], 2)

        def fake_dt_upload(root, _run_dir, assets, **_kw):
            state_path = root / "output/stock_manager/dreamstime_uploads.json"
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(
                json.dumps({
                    "images": {aid: True for aid in assets},
                    "batches": {
                        "Dreamstime_test.csv": {
                            "assets": sorted(assets),
                            "verified": True,
                            "verified_at": datetime.now(timezone.utc).isoformat(),
                        }
                    },
                }),
                encoding="utf-8",
            )

        with patch("stock_pipeline.manager_stats.upload_dreamstime", side_effect=fake_dt_upload):
            rep_dt = run_recovery(
                self.root, new_run_dir(self.root), mode="uploads",
                upload_platform="dreamstime",
                image_model="gemini-3-pro-image", metadata_model="gemini-3.8-flash", metadata_provider="vertex",
            )
        self.assertEqual(rep_dt["status"], "COMPLETE")
        self.assertEqual(rep_dt["uploaded"], 1)
        stats = collect_statistics(self.root, "last_3_days", upload_platform="dreamstime")["metrics"]
        self.assertEqual(stats["uploaded_dreamstime"], 1)
        self.assertEqual(stats["uploaded_images"], 1)
        self.assertEqual(stats["image_model_calls"], 2)

    def test_collect_statistics_splits_image_and_metadata_model_calls_by_provider(self):
        self._seed_queue("TF_SPLIT", sample_asset("AST000001"))
        now = datetime(2026, 12, 4, 14, 0, 0, tzinfo=timezone(timedelta(hours=8)))
        ts = now.isoformat()
        with Registry(self.db) as registry:
            # Mixed image calls across local, vertex (google alias normalized), gflow gen & upscale
            registry.record_model_call(
                operation="image_generation", provider="local", model="MiniMax-H3-Image-Q4",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="image_generation", provider="local", model="MiniMax-H3-Image-Q4",
                outcome="cancelled", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="image_generation", provider="google", model="gemini-3-pro-image",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="image_generation", provider="gflow", model="gemini-3-pro-image",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="image_generation", provider="gflow", model="gemini-3-pro-image",
                outcome="failed", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="image_upscale", provider="gflow", model="gemini-3-pro-image",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            # Mixed metadata calls across vertex, nim, agy_cli, codex_cli
            registry.record_model_call(
                operation="metadata_generation", provider="vertex", model="gemini-3.8-flash",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="metadata_generation", provider="nim", model="nvidia/nemotron-nano-12b-v2-vl",
                outcome="failed", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="metadata_generation", provider="agy_cli", model="gemini-3.8-flash",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )
            registry.record_model_call(
                operation="metadata_generation", provider="codex_cli", model="gpt-5.4-mini",
                outcome="succeeded", asset_id="AST000001", run_id="TF_SPLIT", recorded_at=ts,
            )

        stats = collect_statistics(self.root, "all_time", now=now)
        image_rows = stats["image_model_calls_rows"]
        meta_rows = stats["metadata_model_calls_rows"]

        # Image rows sorted deterministically: gflow (gen -> upscale), vertex, local
        self.assertEqual(
            [(r["provider"], r["operation"], r["model"], r["calls"]) for r in image_rows],
            [
                ("gflow", "image_generation", "gemini-3-pro-image", 2),
                ("gflow", "image_upscale", "gemini-3-pro-image", 1),
                ("vertex", "image_generation", "gemini-3-pro-image", 1),
                ("local", "image_generation", "MiniMax-H3-Image-Q4", 2),
            ],
        )
        # Metadata rows sorted deterministically: codex_cli, agy_cli, nim, vertex
        self.assertEqual(
            [(r["provider"], r["operation"], r["model"], r["calls"]) for r in meta_rows],
            [
                ("codex_cli", "metadata_generation", "gpt-5.4-mini", 1),
                ("agy_cli", "metadata_generation", "gemini-3.8-flash", 1),
                ("nim", "metadata_generation", "nvidia/nemotron-nano-12b-v2-vl", 1),
                ("vertex", "metadata_generation", "gemini-3.8-flash", 1),
            ],
        )

        img_by_p = stats["image_calls_by_provider"]
        self.assertEqual(
            img_by_p["gflow"],
            {"calls": 3, "succeeded": 2, "failed": 1, "cancelled": 0, "generation": 2, "upscale": 1},
        )
        self.assertEqual(
            img_by_p["vertex"],
            {"calls": 1, "succeeded": 1, "failed": 0, "cancelled": 0, "generation": 1, "upscale": 0},
        )
        self.assertEqual(
            img_by_p["local"],
            {"calls": 2, "succeeded": 1, "failed": 0, "cancelled": 1, "generation": 2, "upscale": 0},
        )

        meta_by_p = stats["metadata_calls_by_provider"]
        self.assertEqual(list(meta_by_p.keys()), ["codex_cli", "agy_cli", "nim", "vertex"])
        self.assertEqual(meta_by_p["nim"], {"calls": 1, "succeeded": 0, "failed": 1, "cancelled": 0})
        self.assertEqual(stats["metrics"]["image_model_calls"], 6)
        self.assertEqual(stats["metrics"]["metadata_model_calls"], 4)
        self.assertEqual(stats["metrics"]["total_model_calls"], 10)


class DesktopStatsTabUITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "queues/incoming").mkdir(parents=True)
        shutil.copytree(SOURCE_ROOT / "schemas", self.root / "schemas")
        shutil.copy2(SOURCE_ROOT / "category-code.txt", self.root)
        (self.root / "config").mkdir()
        (self.root / "config/stock_icon_pipeline.json").write_text('{"image":{"minimum_resolution":32}}', encoding="utf-8")

        db = self.root / "data/stock_pipeline.sqlite"
        queue = sample_queue(sample_asset("AST000001"), sample_asset("AST000002"), sample_asset("AST000003"))
        queue["run_id"] = "TF_UI"
        queue["generated_at"] = TIME
        with Registry(db) as registry:
            registry.register_queue(queue)
            # AST000001: failed image
            registry.mark_failed("AST000001", "image timeout")
            # AST000002: failed metadata (with image on disk)
            d2 = self.root / "output/assets/AST000002"
            d2.mkdir(parents=True)
            img2 = d2 / "original.png"
            img2.write_bytes(_png_bytes((32, 32)))
            registry.update_asset("AST000002", image_path=str(img2), upload_filename="AST000002.png")
            registry.set_status_for_test("AST000002", "METADATA_QC_FAILED")
            # AST000003: pending upload (image + metadata.json)
            d3 = self.root / "output/assets/AST000003"
            d3.mkdir(parents=True)
            img3 = d3 / "original.png"
            img3.write_bytes(_png_bytes((32, 32)))
            meta = sample_model_metadata()
            (d3 / "metadata.json").write_text(json.dumps({
                "asset_id": "AST000003", "title": meta["title"], "keywords": meta["keywords"],
                "category_code": meta["category_code"], "category_name": "Graphic Resources",
            }), encoding="utf-8")
            registry.update_asset(
                "AST000003", image_path=str(img3), upload_filename="AST000003.png",
                title=meta["title"], keywords_json=json.dumps(meta["keywords"]),
                category_code=meta["category_code"], category_name="Graphic Resources",
            )
            registry.set_status_for_test("AST000003", "READY_TO_STAGE")

            # Record today image calls (gflow gen+upscale, vertex, local) & 40-day-old metadata calls
            now = datetime.now().astimezone()
            old = (now - timedelta(days=40)).isoformat()
            today = now.isoformat()
            registry.record_model_call(
                operation="image_generation", provider="gflow", model="gemini-3-pro-image",
                outcome="succeeded", asset_id="AST000003", run_id="TF_UI", recorded_at=today,
            )
            registry.record_model_call(
                operation="image_upscale", provider="gflow", model="gemini-3-pro-image",
                outcome="succeeded", asset_id="AST000003", run_id="TF_UI", recorded_at=today,
            )
            registry.record_model_call(
                operation="image_generation", provider="vertex", model="gemini-3-pro-image",
                outcome="succeeded", asset_id="AST000003", run_id="TF_UI", recorded_at=today,
            )
            registry.record_model_call(
                operation="image_generation", provider="local", model="MiniMax-H3-Image-Q4",
                outcome="succeeded", asset_id="AST000003", run_id="TF_UI", recorded_at=today,
            )
            registry.record_model_call(
                operation="metadata_generation", provider="codex_cli", model="gpt-5.4-mini",
                outcome="succeeded", asset_id="AST000003", run_id="TF_UI", recorded_at=old,
            )
            registry.record_model_call(
                operation="metadata_generation", provider="nim", model="qwen",
                outcome="succeeded", asset_id="AST000003", run_id="TF_UI", recorded_at=old,
            )
            registry.record_asset_event("AST000003", "image_attempt", run_id="TF_UI", recorded_at=today)
            registry.record_asset_event("AST000003", "image_succeeded", run_id="TF_UI", recorded_at=today)
            registry.record_asset_event("AST000003", "metadata_succeeded", run_id="TF_UI", recorded_at=old)

    def test_desktop_tab_renders_switches_ranges_and_launches_live_recovery(self):
        import tkinter as tk

        try:
            window = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"No Tk display available: {exc}")
        window.withdraw()
        self.addCleanup(lambda: window.destroy() if window.winfo_exists() else None)

        with patch.object(stock_batch_manager, "ROOT", self.root):
            app = stock_batch_manager.Desktop(window)
            window.update_idletasks()

            tab_titles = [app.main_tabs.tab(tab_id, "text") for tab_id in app.main_tabs.tabs()]
            self.assertEqual(
                tab_titles,
                ["主题调研与提示词", "批量生图与上传", "批量视频生成与上传 (gflow)", "统计与失败重跑", "定时任务 (Cron)"],
            )

            # All Time metrics, separated model tables, provider pills & recovery counts
            tab = app.stats_tab
            self.assertEqual(tab.kpi_values["image_model_calls"].get(), "4")
            self.assertEqual(tab.kpi_subtitles["image_model_calls"].get(), "gflow 2  ·  Vertex 1  ·  本地 1")
            self.assertEqual(tab.kpi_values["metadata_model_calls"].get(), "2")
            self.assertEqual(tab.kpi_subtitles["metadata_model_calls"].get(), "Codex 1  ·  NIM 1")

            # Image section renders gflow, Vertex AI, and Local pills and separated rows
            self.assertEqual(list(tab.image_provider_pills.keys()), ["gflow", "vertex", "local"])
            self.assertIn("生图 1 · 放大 1", tab.image_provider_pills["gflow"].cget("text"))
            self.assertIn("Vertex AI", tab.image_provider_pills["vertex"].cget("text"))
            self.assertIn("本地 Local", tab.image_provider_pills["local"].cget("text"))

            img_items = tab.image_calls_tree.get_children()
            self.assertEqual(len(img_items), 4)
            img_tags = [tab.image_calls_tree.item(iid, "tags")[0] for iid in img_items]
            self.assertEqual(img_tags, ["provider_gflow", "provider_gflow", "provider_vertex", "provider_local"])

            # Metadata section renders Codex CLI and NIM separately from image models
            self.assertEqual(list(tab.metadata_provider_pills.keys()), ["codex_cli", "nim"])
            meta_items = tab.metadata_calls_tree.get_children()
            self.assertEqual(len(meta_items), 2)
            meta_tags = [tab.metadata_calls_tree.item(iid, "tags")[0] for iid in meta_items]
            self.assertEqual(meta_tags, ["provider_codex_cli", "provider_nim"])

            self.assertEqual(tab.recovery_buttons["images"].cget("text"), "Retry Failed Images (1)")
            self.assertEqual(tab.recovery_buttons["metadata"].cget("text"), "Retry Failed Metadata (1)")
            self.assertEqual(tab.recovery_buttons["uploads"].cget("text"), "Retry Uploads (1)")
            self.assertEqual(tab.recovery_buttons["all"].cget("text"), "Retry All Failed (3)")
            for btn in tab.recovery_buttons.values():
                self.assertTrue(btn.instate(["!disabled"]))

            # Switch to Last 7 Days: 40-day-old metadata calls drop to 0, today's image calls stay 4
            tab.select_range("last_7_days")
            self.assertEqual(tab.selected_window(), "last_7_days")
            self.assertEqual(tab.kpi_values["image_model_calls"].get(), "4")
            self.assertEqual(tab.kpi_values["metadata_model_calls"].get(), "0")
            meta_empty_items = tab.metadata_calls_tree.get_children()
            self.assertEqual(len(meta_empty_items), 1)
            self.assertEqual(tab.metadata_calls_tree.item(meta_empty_items[0], "tags"), ("empty",))
            self.assertEqual(list(tab.metadata_provider_pills.keys()), ["codex_cli", "agy_cli", "nim", "vertex"])

            # Switch to Yesterday: today's calls drop to 0
            tab.select_range("yesterday")
            self.assertEqual(tab.kpi_values["image_model_calls"].get(), "0")
            img_empty_items = tab.image_calls_tree.get_children()
            self.assertEqual(len(img_empty_items), 1)
            self.assertEqual(tab.image_calls_tree.item(img_empty_items[0], "tags"), ("empty",))

            # Switch to Today: today's 4 image calls reappear while 40-day-old metadata calls remain 0
            self.assertIn("today", tab.range_buttons)
            self.assertEqual(tab.range_buttons["today"].cget("text"), "Today")
            tab.select_range("today")
            self.assertEqual(tab.selected_window(), "today")
            self.assertEqual(tab.kpi_values["image_model_calls"].get(), "4")
            self.assertEqual(tab.kpi_values["metadata_model_calls"].get(), "0")
            self.assertEqual(len(tab.image_calls_tree.get_children()), 4)

            # Busy locking disables all 4 buttons and restores them cleanly
            tab.set_busy(True)
            for btn in tab.recovery_buttons.values():
                self.assertTrue(btn.instate(["disabled"]))
            tab.set_busy(False)
            for btn in tab.recovery_buttons.values():
                self.assertTrue(btn.instate(["!disabled"]))

            # Clicking recovery ignores offline_test=True and passes --recovery-mode images
            self.assertTrue(app.offline_test.get())
            launched_args = []

            def fake_thread(*_a, target=None, args=(), **_kw):
                launched_args.extend(args[0])
                class _DummyThread:
                    def start(self):
                        pass
                return _DummyThread()

            with patch.object(stock_batch_manager.threading, "Thread", side_effect=fake_thread):
                app.start_recovery("images")

            self.assertIn("--recovery-mode", launched_args)
            self.assertEqual(launched_args[launched_args.index("--recovery-mode") + 1], "images")
            self.assertIn("--metadata-chain", launched_args)
            self.assertIn("--gflow-activity-pause", launched_args)
            self.assertIn("--gflow-fallback", launched_args)
            self.assertNotIn("--offline-test", launched_args)
            self.assertTrue(app.active)
            self.assertTrue(app.recovery_run)
            self.assertFalse(app.can_append_task())
            for btn in tab.recovery_buttons.values():
                self.assertTrue(btn.instate(["disabled"]))


if __name__ == "__main__":
    unittest.main()
