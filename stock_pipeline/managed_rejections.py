"""Send locally managed Adobe rejections to the Dreamstime draft workflow."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from threading import Event

from tools.prepare_dreamstime_csv import (
    METADATA_FILENAME, MIN_SR_PRICE_USD, read_saved_rows, store_metadata,
)

from .cli_metadata import active_metadata_chain_ids, format_metadata_chain_short, load_metadata_chain_config
from .managed_dreamstime import upload_dreamstime, uploaded_assets
from .manager_runtime import ensure_edge_cdp, redactor
from .metadata_generator import parse_metadata_json
from .orchestrator import StockPipeline
from .registry import Registry


AST_IMAGE = re.compile(r"(AST[0-9]{6,7})(?:[ _-][^\\/:]*)?\.(?:png|jpe?g)", re.I)


def scan_rejected_images(root, run_dir, *, cdp, profile, should_stop, log):
    if not ensure_edge_cdp(root, cdp, profile, log=log, should_stop=should_stop, platform="Adobe"):
        raise InterruptedError("Stopped before scanning Adobe.")
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js was not found on PATH.")
    scan_path = run_dir / "adobe_rejections.json"
    browser_log = run_dir / "adobe_scan.log"
    command = [node, str(root / "tools/adobe_rejected_dreamstime_playwright.mjs"), "--cdp", cdp,
               "--ast-images", "--scan-output", str(scan_path), "--run-dir", str(run_dir)]
    with browser_log.open("w", encoding="utf-8") as output, subprocess.Popen(
        command, cwd=root, stdout=output, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as child:
        while child.poll() is None:
            if should_stop():
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                raise InterruptedError("Adobe rejection scan stopped.")
            try:
                child.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
    if child.returncode:
        raise RuntimeError(f"Could not scan Adobe Not accepted. Check the signed-in Edge session and {browser_log.name}.")
    return json.loads(scan_path.read_text(encoding="utf-8"))


class _RejectionMetadata(StockPipeline):
    def __init__(self, *, run_dir: Path, **options):
        self.run_dir = run_dir
        super().__init__(**options)

    def _asset_dir(self, asset_id: str) -> Path:
        return self.run_dir / "metadata" / asset_id


def run_adobe_rejections(root, run_dir, *, cdp, profile, should_stop, log):
    cdp = cdp or "http://127.0.0.1:9222"
    redact = redactor(root)
    report = dict(status="NO_WORK", upload_platform="dreamstime", scanned=0, prepared=0,
                  uploaded=0, already_uploaded=0, failed_assets=0, unresolved=[])
    try:
        log("Scanning Adobe Stock Not accepted for AST images", phase="Adobe rejection scan")
        entries = scan_rejected_images(root, run_dir, cdp=cdp, profile=profile, should_stop=should_stop, log=log)
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise ValueError("Adobe rejection scan did not return an array of records")
        candidates = {}
        for entry in entries:
            name = entry.get("original_name", "")
            if match := AST_IMAGE.fullmatch(str(name)):
                candidates.setdefault(match[1].upper(), name)
        report["scanned"] = len(candidates)
        already = uploaded_assets(root)
        report["already_uploaded"] = len(candidates.keys() & already)
        pending = candidates.keys() - already
        log(f"Found {len(candidates)} unique AST rejections; {report['already_uploaded']} already imported.")
        if not pending:
            return report

        chain_config = load_metadata_chain_config(root)
        chain = active_metadata_chain_ids(chain_config)
        options = json.loads((root / "config/stock_icon_pipeline.json").read_text(encoding="utf-8"))
        assets = {}
        with Registry(root / "data/stock_pipeline.sqlite", read_only=True) as source, \
             Registry(run_dir / "metadata.sqlite") as scratch:
            pipeline = _RejectionMetadata(
                run_dir=run_dir, project_root=root, registry=scratch,
                metadata_platform="dreamstime", metadata_provider="auto_chain",
                metadata_model=format_metadata_chain_short(chain), metadata_chain=chain,
                cli_metadata_options=chain_config, config=options, redact_error=redact,
                metadata_unavailable={key: Event() for key in (
                    "codex_cli", "agy_cli", "vertex:gemini-4-hydrogen", "vertex:gemini-3.8-flash",
                )},
                progress=log,
            )
            columns = {row["name"] for row in scratch.connection.execute("PRAGMA table_info(assets)")}
            for aid in sorted(pending):
                if should_stop():
                    raise InterruptedError("Stopped during Dreamstime metadata preparation.")
                try:
                    row = source.connection.execute("SELECT * FROM assets WHERE asset_id=?", (aid,)).fetchone()
                    canonical = root / "output" / "assets" / aid
                    recorded_path = Path(row["image_path"]) if row and row["image_path"] else canonical / "original.png"
                    recorded_path = root / recorded_path
                    paths = (recorded_path, canonical / candidates[aid], canonical / "original.png", canonical / "original.jpg",
                             canonical / "original.jpeg")
                    image_path = next((path for path in paths if path.is_file()), None)
                    if image_path is None:
                        raise FileNotFoundError("Local original image was not found")

                    try:
                        read_saved_rows([aid], MIN_SR_PRICE_USD, root=root)
                    except (OSError, ValueError, TypeError):
                        # The scratch row starts at metadata so the Adobe original and
                        # its production status are never regenerated or overwritten.
                        values = ({key: row[key] for key in row.keys() if key in columns} if row else {
                            "asset_id": aid, "run_id": "TF_ADOBE_REJECTIONS", "domain": "Stock",
                            "theme": aid, "source_type": "EVERGREEN", "topic_score": 0,
                            "topic_bucket": "APPROVED", "topic_finder_version": "TF_V1",
                            "icon_1": "", "icon_2": "", "icon_3": "", "icon_4": "",
                            "palette": "", "created_at": "",
                        })
                        values.update(status="METADATA_PENDING", image_path=str(image_path),
                                      generation_prompt=values.get("generation_prompt") or "Describe the visible image.")
                        placeholders = ", ".join("?" for _ in values)
                        with scratch.connection:
                            scratch.connection.execute(
                                f"INSERT INTO assets ({', '.join(values)}) VALUES ({placeholders})",
                                tuple(values.values()),
                            )
                        pipeline.process_asset({"asset_id": aid}, skip_image_generation=True)
                        metadata = parse_metadata_json(
                            (pipeline._asset_dir(aid) / METADATA_FILENAME).read_text(encoding="utf-8")
                        )
                        canonical.mkdir(parents=True, exist_ok=True)
                        store_metadata(canonical / METADATA_FILENAME, metadata)
                    assets[aid] = {"image_path": str(image_path)}
                except InterruptedError:
                    raise
                except Exception as exc:
                    message = redact(exc)
                    report["unresolved"].append({"asset_id": aid, "filename": candidates[aid], "error": message})
                    report["failed_assets"] = len(report["unresolved"])
                    log(f"{aid}: {message}")
                report["prepared"] = len(assets)
                log(f"Dreamstime metadata ready for {len(assets)} of {len(pending)} candidates",
                    completed=len(assets), total=len(pending), phase="Dreamstime metadata")

        if assets:
            upload_dreamstime(
                root, run_dir / "dreamstime", assets, cdp=cdp, profile=profile, should_stop=should_stop,
                progress=lambda stage, message: log(message, upload_progress={"stage": stage, "message": message}),
                log=log,
            )
            report["uploaded"] = len(assets.keys() & uploaded_assets(root))
        report["status"] = "COMPLETE" if report["uploaded"] == len(pending) else "PARTIAL"
    except InterruptedError:
        report["status"] = "STOPPED"
    return report
