import csv
import io
import json
import tempfile
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, call, patch
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
from stock_pipeline.registry import Registry
from stock_pipeline.dreamstime_rejections import (
    build_dreamstime_row,
    parse_adobe_rejections,
    prepare_manifest,
    resolve_local_asset,
    stage_manifest_images,
)
from tools.prepare_dreamstime_csv import make_row, prepare_rows


class DreamstimeRejectionTests(unittest.TestCase):
    def test_manual_transfer_keeps_adobe_record_and_uploads_only_unseen_ast_images(self):
        from stock_pipeline import managed_rejections as transfer

        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run_dir = root / "run"
            run_dir.mkdir()
            (root / "config").mkdir()
            (root / "config/stock_icon_pipeline.json").write_text("{}", encoding="utf-8")
            queue = json.loads((repo / "queues/incoming/topic_queue.example.json").read_text(encoding="utf-8"))
            queue["assets"][0]["theme"] = "Stoneware cup"
            asset_id = queue["assets"][0]["asset_id"]
            asset_dir = root / "output/assets" / asset_id
            asset_dir.mkdir(parents=True)
            image = asset_dir / "original.png"
            Image.new("RGB", (32, 32)).save(image)
            database = root / "data/stock_pipeline.sqlite"
            with Registry(database) as registry:
                registry.register_queue(queue)
                registry.set_status_for_test(asset_id, "UPLOADED_DRAFT")
                registry.update_asset(asset_id, image_path=str(image), title="Adobe title")
                initial = registry.get_asset(asset_id)
            entries = [
                {"original_name": asset_id.lower() + "_alt.JPG"},
                {"original_name": asset_id + ".png"},
                {"original_name": "other.png"},
                {"original_name": "AST000002.mp4"},
                {"original_name": "AST000003.jpg"},
                {"original_name": "AST000004.jpg"},
            ]
            uploaded = {"AST000003"}
            metadata = json.dumps({
                "title": "Stoneware coffee cup", "description": "A stoneware cup on a tabletop.",
                "keywords": ["cup", "stoneware", "table"], "subject_category_codes": [163, 166],
            })

            def upload(_root, _directory, assets, **kwargs):
                self.assertEqual(set(assets), {asset_id})
                self.assertEqual(Path(assets[asset_id]["image_path"]), image)
                self.assertTrue((asset_dir / "dreamstime_metadata.json").is_file())
                uploaded.update(assets)

            with patch.object(transfer, "scan_rejected_images", return_value=entries), \
                 patch.object(transfer, "uploaded_assets", side_effect=lambda _root: set(uploaded)), \
                 patch.object(transfer, "upload_dreamstime", side_effect=upload) as send, \
                 patch.object(transfer.StockPipeline, "_get_metadata_client", return_value=None), \
                 patch("stock_pipeline.orchestrator.generate_metadata_for_asset", return_value=metadata) as generate:
                report = transfer.run_adobe_rejections(root, run_dir, cdp=None, profile=None,
                                                       should_stop=lambda: False, log=Mock())
                self.assertEqual(report["uploaded"], 1)
                self.assertEqual(report["already_uploaded"], 1)
                self.assertEqual(report["failed_assets"], 1)
                send.assert_called_once()
                generate.assert_called_once()
            with Registry(database, read_only=True) as registry:
                self.assertEqual(registry.get_asset(asset_id), initial)
            self.assertFalse((asset_dir / "manifest.json").exists())

    def test_dreamstime_title_limit_preserves_whole_words(self):
        prefix = "Hand-drawn Christmas clipart " + "decoration " * 8 + "cocoa"
        title = f"{prefix} ornaments"
        row = build_dreamstime_row(filename="AST000001.jpg", title=title, keywords=["Christmas"])
        self.assertEqual(row["Image Name"], prefix)
        self.assertLessEqual(len(row["Image Name"]), 130)

    def test_title_rejection_rebuilds_csv_without_reuploading_existing_jpeg(self):
        from stock_pipeline.managed_dreamstime import _read_state, _save_state, upload_dreamstime

        asset_id = "AST000001"
        original_csv = "Dreamstime_rejected.csv"
        jpeg = f"{asset_id}.jpg"
        history = {
            original_csv: "The maximum number of characters in the title is 130. Line: 8",
            jpeg: "Processed with image ID 123",
        }
        replacements = []
        ftp = Mock()

        def send(command, data):
            name = command.removeprefix("STOR ")
            self.assertTrue(name.endswith(".csv"), name)
            self.assertNotEqual(name, original_csv)
            row, = csv.DictReader(io.StringIO(data.read().decode("utf-8")))
            self.assertEqual(row["Filename"], jpeg)
            self.assertLessEqual(len(row["Image Name"]), 130)
            replacements.append(name)
            history[name] = "Processed as csv"

        ftp.storbinary.side_effect = send
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            saved = root / "output" / "assets" / asset_id / "dreamstime_metadata.json"
            saved.parent.mkdir(parents=True)
            saved.write_text(json.dumps({
                "title": "Christmas clipart with " + "festive decorations " * 10,
                "description": "A Christmas clipart sheet.",
                "keywords": ["Christmas"], "subject_category_codes": [],
            }), encoding="utf-8")
            _save_state(root, {"images": {asset_id: True}, "batches": {
                original_csv: {"assets": [asset_id], "verified": False},
            }})
            module = "stock_pipeline.managed_dreamstime"
            with (
                patch(f"{module}.ensure_edge_cdp", return_value=True),
                patch(f"{module}.read_history", side_effect=lambda *_, table_only=False: {} if table_only else dict(history)),
                patch(f"{module}.dreamstime_ftp", return_value=nullcontext(ftp)),
            ):
                for _ in range(2):
                    upload_dreamstime(root, root / "upload", {asset_id: {}}, cdp=None, profile=None,
                                      should_stop=lambda: False, progress=lambda *_: None, log=lambda *_: None)
            replacement, = replacements
            batches = _read_state(root)["batches"]
            self.assertFalse(batches[original_csv]["verified"])
            self.assertTrue(batches[original_csv]["rejection"])
            self.assertTrue(batches[replacement]["verified"])

    def test_history_poll_reads_ready_tab_before_refreshing_for_missing_files(self):
        from stock_pipeline.managed_dreamstime import _check_history

        root, cdp = Path("."), "http://127.0.0.1:9222"
        with (
            patch("stock_pipeline.managed_dreamstime.time.sleep"),
            patch("stock_pipeline.managed_dreamstime.read_history",
                  side_effect=[{}, {"test.csv": "Processed as csv"}]) as read,
        ):
            _check_history(root, cdp, {"test.csv"}, "processed as csv",
                           lambda: False, lambda *_: None, "dreamstime_csv")
        self.assertEqual(read.call_args_list, [call(root, cdp, False), call(root, cdp, True)])

    def test_ftp_csv_maps_subject_codes_disclosure_and_requested_price(self):
        row = make_row("AST990319.jpg", {
            "title": "Leaf-Wrapped Rice Dumplings",
            "description": "Two parcels tied with cotton twine.",
            "keywords": ["zongzi", "rice dumplings", "Zongzi"],
            "subject_category_codes": [127],
        }, {127: "Industries -> Food & Beverages"}, 300)
        self.assertEqual((row["Category 1"], row["Category 2"], row["Category 3"]), (212, 127, 0))
        self.assertEqual(row["keywords"], "zongzi,rice dumplings")
        self.assertTrue(row["Description"].endswith("This image was generated using AI."))
        self.assertEqual((row["SR-EL"], row["SR-Price"], row["Free"], row["Editorial"]), (1, 300, 0, 0))

    def test_ftp_csv_rejects_prices_outside_platform_range(self):
        for price in (299, 25_001):
            with self.subTest(price=price), self.assertRaisesRegex(ValueError, "between 300 and 25000 USD"):
                prepare_rows(["AST990319"], price)

    def test_rejections_are_validated_and_filtered_by_cutoff(self):
        records = parse_adobe_rejections([
            {"title": "Recent icon set", "original_name": "AST000001.png",
             "submitted_at": "2026-08-25T00:00:00+00:00", "reason": "Quality"},
            {"title": "Old icon set", "original_name": "AST000002.png",
             "submitted_at": "2026-08-01T00:00:00+00:00", "reason": "Quality"},
        ], since=datetime(2026, 8, 21, tzinfo=timezone.utc))
        self.assertEqual([record.original_name for record in records], ["AST000001.png"])

    def test_local_asset_uses_original_image_and_metadata_keywords(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            asset = root / "output" / "assets" / "AST990001"
            asset.mkdir(parents=True)
            (asset / "original.png").write_bytes(b"png")
            (asset / "metadata.json").write_text(json.dumps({
                "title": "Local title", "keywords": ["phishing", "security", "icons"]
            }), encoding="utf-8")
            resolved = resolve_local_asset(root, "AST990001.png")
            self.assertEqual(resolved.image_path, asset / "original.png")
            self.assertEqual(resolved.keywords, ["phishing", "security", "icons"])

    def test_row_has_requested_license_values_and_categories(self):
        row = build_dreamstime_row(
            filename="AST990001.png", title="Phishing Awareness and Cybersecurity Icons",
            keywords=["phishing", "cybersecurity", "icon set"],
        )
        self.assertEqual(row["Category 1"], 212)
        self.assertEqual(row["Category 2"], 163)
        self.assertEqual(row["Category 3"], 166)
        self.assertEqual(row["Free"], 0)
        self.assertEqual(row["W-EL"], 1)
        self.assertEqual(row["P-EL"], 1)
        self.assertEqual(row["SR-EL"], 1)
        self.assertEqual(row["SR-Price"], 1)
        self.assertEqual(row["Editorial"], 0)
        self.assertEqual(row["MR doc Ids"], 0)
        self.assertEqual(row["Pr Docs"], 0)
        self.assertIn("phishing,cybersecurity,icon set", row["keywords"])

    def test_manifest_reports_missing_local_assets_without_stopping_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            scan = [{
                "title": "Missing", "original_name": "AST999999.png",
                "submitted_at": "2026-09-01T00:00:00+00:00", "reason": "Quality",
            }]
            manifest = prepare_manifest(
                Path(tmp), scan, since=datetime(2026, 8, 21, tzinfo=timezone.utc)
            )
            self.assertEqual(manifest["count"], 0)
            self.assertEqual(manifest["unresolved"][0]["original_name"], "AST999999.png")

    def test_manifest_images_are_staged_with_unique_ast_filenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "original.png"
            source.write_bytes(b"image")
            manifest = {"items": [{
                "asset_id": "AST000001", "image_path": str(source),
                "spreadsheet_row": {"Filename": "AST000001.png"},
            }]}
            stage_manifest_images(manifest, root / "staged")
            staged = Path(manifest["items"][0]["image_path"])
            self.assertEqual(staged.name, "AST000001.png")
            self.assertEqual(staged.read_bytes(), b"image")


if __name__ == "__main__":
    unittest.main()
