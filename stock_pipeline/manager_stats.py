"""Time-windowed pipeline statistics and targeted failure/upload recovery."""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock

import main as legacy

from . import local_image_test
from .ai_usage import UsageLedger
from .image_generator import IMAGE_MODELS_WITHOUT_SAMPLING
from .batch_manager import (
    COUNTERS, DONE, FAILED, QueueState, has_generated_image, model_call_rows, upload_process, write_report,
)
from .cli_metadata import (
    AGY_CLI_MODEL,
    AGY_CLI_PROVIDER,
    AUTO_METADATA_CHAIN_PRESET,
    CODEX_CLI_MODEL,
    CODEX_CLI_PROVIDER,
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    active_metadata_chain_ids,
    format_metadata_chain_short,
    load_metadata_chain_config,
    parse_metadata_chain_spec,
)
from .gflow_image import (
    DEFAULT_GFLOW_BROWSER_ENGINE,
    GFLOW_ENGINE_PLAYWRIGHT,
    GFLOW_FALLBACK_LOCAL,
    GFLOW_FALLBACK_PAUSE,
    GFLOW_FALLBACK_VERTEX,
    GFLOW_LOCAL_FALLBACK_ENCODER,
    GFLOW_LOCAL_FALLBACK_QUANT,
    GFLOW_LOCAL_FALLBACK_RESOLUTION,
    GFLOW_MODELS,
    GFLOW_NANO3_MODEL,
    GFLOW_PROFILE_COOLDOWN_FILE,
    GFLOW_PROFILE_PROJECTS_FILE,
    GFLOW_RETIRING_MODELS,
    GFLOW_TRANSPORT_AUTO,
    GFLOW_VISIBILITY_AUTO,
    GFlowImages,
    GFlowPacing,
    build_gflow_client,
    describe_gflow_route_hint,
    parse_gflow_profiles,
)
from .local_image_test import LOCAL_GPU_LOCK, LOCAL_IMAGE_MODELS, generate_local_image_bytes
from .managed_adobe import build_combined_batch, reconcile_receipts, short_keyword_message
from .managed_dreamstime import assets_with_sent_csv, upload_dreamstime, uploaded_assets, uploaded_assets_with_timestamps
from .manager_lanes import LocalStockPipeline
from .manager_runtime import redactor
from .metadata_generator import NEMOTRON_VL_MODEL, NIM_METADATA_PRESET
from .orchestrator import StockPipeline
from .pipeline import process_one_asset
from .registry import Registry, now_iso

TIME_RANGES: tuple[tuple[str, str], ...] = (
    ("all_time", "All Time"),
    ("last_30_days", "Last 30 Days"),
    ("last_14_days", "Last 14 Days"),
    ("last_7_days", "Last 7 Days"),
    ("last_3_days", "Last 3 Days"),
    ("yesterday", "Yesterday"),
    ("today", "Today"),
)
TIME_RANGE_KEYS = {key for key, _ in TIME_RANGES}
RECOVERY_MODES = ("images", "metadata", "uploads", "all")
RECOVERY_LABELS = {
    "images": "Retry Failed Images",
    "metadata": "Retry Failed Metadata",
    "uploads": "Retry Uploads",
    "all": "Retry All Failed",
}


def time_window_bounds(
    range_key: str, *, now: datetime | None = None
) -> tuple[datetime | None, datetime | None]:
    """Return inclusive-start, exclusive-end local-timezone bounds for a range key."""
    if range_key not in TIME_RANGE_KEYS:
        raise ValueError(f"Unsupported time range: {range_key}")
    if range_key == "all_time":
        return None, None
    current = now if now is not None else datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()
    today_start = current.replace(hour=0, minute=0, second=0, microsecond=0)
    if range_key == "today":
        return today_start, None
    if range_key == "yesterday":
        return today_start - timedelta(days=1), today_start
    days_map = {
        "last_30_days": 30,
        "last_14_days": 14,
        "last_7_days": 7,
        "last_3_days": 3,
    }
    days = days_map[range_key]
    return today_start - timedelta(days=days - 1), None


def format_time_window_label(range_key: str, *, now: datetime | None = None) -> str:
    """Return a concise human-readable local-date span description for the UI."""
    start, end = time_window_bounds(range_key, now=now)
    if start is None and end is None:
        return "All recorded history"
    current = now if now is not None else datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()
    if end is not None or start.date() == current.date():
        return f"{start.strftime('%Y-%m-%d')} (local)"
    return f"{start.strftime('%Y-%m-%d')} – {current.strftime('%Y-%m-%d')} (local)"


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _in_window(ts: datetime | None, start: datetime | None, end: datetime | None) -> bool:
    if start is None and end is None:
        return True
    if ts is None:
        return False
    if start is not None and ts < start:
        return False
    if end is not None and ts >= end:
        return False
    return True


def _has_valid_image_file(row: dict) -> bool:
    image_path = row.get("image_path")
    if not image_path:
        return False
    path = Path(image_path)
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _report_timestamp(report: dict, report_path: Path) -> datetime | None:
    stamp = report.get("completed_at") or report.get("started_at")
    if not stamp and isinstance(report.get("lanes"), dict):
        lane_stamps = [
            lane_report.get("completed_at") or lane_report.get("started_at")
            for lane_report in report["lanes"].values()
            if isinstance(lane_report, dict)
        ]
        stamp = max((s for s in lane_stamps if s), default=None)
    parsed = _parse_timestamp(stamp)
    if parsed is not None:
        return parsed
    try:
        return datetime.fromtimestamp(report_path.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def _scan_legacy_report_model_calls(
    root: Path, start: datetime | None, end: datetime | None, counts: Counter
) -> None:
    runs_dir = root / "output" / "stock_manager" / "runs"
    if not runs_dir.is_dir():
        return
    try:
        run_entries = sorted(runs_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return

    def absorb(report_path: Path) -> bool:
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(report, dict):
            return False
        if report.get("model_calls_persisted"):
            return True
        rows = report.get("model_calls")
        if not isinstance(rows, list) or not rows:
            return True
        if not _in_window(_report_timestamp(report, report_path), start, end):
            return True
        for row in rows:
            if not isinstance(row, dict):
                continue
            operation = row.get("operation")
            provider = "vertex" if row.get("provider") == "google" else row.get("provider")
            model = row.get("model")
            if not (operation and provider and model):
                continue
            for outcome in ("succeeded", "failed", "cancelled"):
                value = int(row.get(outcome, 0) or 0)
                if value > 0:
                    counts[operation, provider, model, outcome] += value
        return True

    for run_dir in run_entries:
        if not run_dir.is_dir():
            continue
        top_report = run_dir / "report.json"
        if top_report.is_file():
            absorb(top_report)
            continue
        # Interrupted dual-lane legacy runs may only have lane-level reports.
        for lane in ("cloud", "local"):
            lane_report = run_dir / lane / "report.json"
            if lane_report.is_file():
                absorb(lane_report)


def _classify_asset_bucket(
    row: dict,
    *,
    root: Path,
    upload_platform: str,
    dreamstime_saved: set[str],
    sent_csv_assets: set[str],
    dreamstime_metadata_filename: str,
) -> str | None:
    run_id = str(row.get("run_id") or "")
    is_dreamstime = run_id.startswith("TF_DREAMSTIME_")
    if upload_platform == "dreamstime" and not is_dreamstime:
        return None
    if upload_platform == "adobe" and is_dreamstime:
        return None

    aid = row["asset_id"]
    status = row["status"]
    if status in {"QUEUED", "PROMPT_READY"}:
        return None
    has_image = _has_valid_image_file(row)

    if upload_platform == "dreamstime":
        if aid in dreamstime_saved:
            return None
        if status == "IMAGE_QC_FAILED":
            return "images"
        if status in {"FAILED", "IMAGE_GENERATING", "IMAGE_READY", "METADATA_PENDING", "METADATA_QC_FAILED"}:
            return "metadata" if has_image else "images"
        if status in DONE:
            if not has_image:
                return "images"
            meta_file = root / "output" / "assets" / aid / dreamstime_metadata_filename
            if aid not in sent_csv_assets and not meta_file.is_file():
                return "metadata"
            return "uploads"
        return None

    # Adobe Stock
    if status == "UPLOADED_DRAFT":
        return None
    if status == "IMAGE_QC_FAILED":
        return "images"
    if status in {"FAILED", "IMAGE_GENERATING", "IMAGE_READY", "METADATA_PENDING", "METADATA_QC_FAILED"}:
        return "metadata" if has_image else "images"
    if status in {"METADATA_READY", "READY_TO_STAGE", "STAGED", "READY_TO_UPLOAD"}:
        if not has_image:
            return "images"
        meta_file = Path(row["image_path"]).parent / "metadata.json"
        if not meta_file.is_file():
            return "metadata"
        return "uploads"
    return None


def classify_recovery_assets(root: Path, *, upload_platform: str = "adobe") -> dict:
    """Partition recoverable assets into images, metadata, and uploads buckets."""
    from tools.prepare_dreamstime_csv import METADATA_FILENAME

    redact = redactor(root)
    db = root / "data" / "stock_pipeline.sqlite"
    buckets: dict[str, list[dict]] = {"images": [], "metadata": [], "uploads": []}
    other_platform = "dreamstime" if upload_platform == "adobe" else "adobe"
    other_platform_count = 0

    if not db.is_file():
        return {
            "platform": upload_platform,
            "images": [],
            "metadata": [],
            "uploads": [],
            "all": [],
            "counts": {"images": 0, "metadata": 0, "uploads": 0, "all": 0},
            "other_platform": other_platform,
            "other_platform_count": 0,
        }

    dreamstime_saved = uploaded_assets(root)
    sent_csv_assets = assets_with_sent_csv(root)

    with Registry(db, read_only=True) as registry:
        tables = {row[0] for row in registry.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "assets" not in tables:
            rows = []
        else:
            rows = [
                {**dict(row), **json.loads(row["asset_config_json"] if "asset_config_json" in row.keys() else "{}")}
                for row in registry.connection.execute("SELECT * FROM assets ORDER BY asset_id")
            ]

    for row in rows:
        bucket = _classify_asset_bucket(
            row,
            root=root,
            upload_platform=upload_platform,
            dreamstime_saved=dreamstime_saved,
            sent_csv_assets=sent_csv_assets,
            dreamstime_metadata_filename=METADATA_FILENAME,
        )
        if bucket is not None:
            status = row["status"]
            if bucket == "images":
                category = "Failed image"
            elif bucket == "metadata":
                category = "Failed metadata" if status in FAILED else "Metadata pending"
            else:
                category = "Pending upload"
            run_id = str(row.get("run_id") or "")
            buckets[bucket].append({
                "asset_id": row["asset_id"],
                "run_id": run_id,
                "lane": "local" if run_id.startswith("TF_LOCAL_") else "cloud",
                "bucket": bucket,
                "category": category,
                "status": status,
                "theme": redact(row.get("theme") or ""),
                "error": redact(row.get("error") or ""),
                "retry_count": int(row.get("retry_count") or 0),
            })
        else:
            other_bucket = _classify_asset_bucket(
                row,
                root=root,
                upload_platform=other_platform,
                dreamstime_saved=dreamstime_saved,
                sent_csv_assets=sent_csv_assets,
                dreamstime_metadata_filename=METADATA_FILENAME,
            )
            if other_bucket is not None:
                other_platform_count += 1

    all_items = buckets["images"] + buckets["metadata"] + buckets["uploads"]
    return {
        "platform": upload_platform,
        "images": buckets["images"],
        "metadata": buckets["metadata"],
        "uploads": buckets["uploads"],
        "all": all_items,
        "counts": {
            "images": len(buckets["images"]),
            "metadata": len(buckets["metadata"]),
            "uploads": len(buckets["uploads"]),
            "all": len(all_items),
        },
        "other_platform": other_platform,
        "other_platform_count": other_platform_count,
    }


def collect_statistics(
    root: Path,
    range_key: str = "all_time",
    *,
    now: datetime | None = None,
    upload_platform: str = "adobe",
) -> dict:
    """Aggregate model-call and pipeline outcome statistics for the selected window."""
    start, end = time_window_bounds(range_key, now=now)
    model_counts: Counter = Counter()
    attempted_images = 0
    images_generated = 0
    metadata_generated = 0
    uploaded_adobe = 0
    uploaded_dreamstime = 0
    image_failed = 0
    metadata_failed = 0

    db = root / "data" / "stock_pipeline.sqlite"
    asset_rows: list[dict] = []
    event_rows: list[dict] = []

    if db.is_file():
        with Registry(db, read_only=True) as registry:
            tables = {row[0] for row in registry.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "model_call_events" in tables:
                for row in registry.connection.execute(
                    "SELECT recorded_at, operation, provider, model, outcome FROM model_call_events"
                ):
                    if _in_window(_parse_timestamp(row["recorded_at"]), start, end):
                        provider = "vertex" if row["provider"] == "google" else row["provider"]
                        model_counts[row["operation"], provider, row["model"], row["outcome"]] += 1
            if "asset_events" in tables:
                event_rows = [
                    dict(row)
                    for row in registry.connection.execute(
                        "SELECT recorded_at, asset_id, run_id, event_type, platform, detail FROM asset_events"
                    )
                ]
            if "assets" in tables:
                asset_rows = [dict(row) for row in registry.connection.execute("SELECT * FROM assets ORDER BY asset_id")]

    _scan_legacy_report_model_calls(root, start, end, model_counts)

    seen_image_attempt: set[str] = set()
    seen_image_succeeded: set[str] = set()
    seen_metadata_succeeded: set[str] = set()
    seen_upload_adobe: set[str] = set()
    seen_upload_dreamstime: set[str] = set()

    for event in event_rows:
        aid = event["asset_id"]
        etype = event["event_type"]
        platform = event.get("platform") or "adobe"
        if etype == "image_attempt":
            seen_image_attempt.add(aid)
        elif etype == "image_succeeded":
            seen_image_succeeded.add(aid)
        elif etype == "metadata_succeeded":
            seen_metadata_succeeded.add(aid)
        elif etype == "upload_succeeded":
            if platform == "dreamstime":
                seen_upload_dreamstime.add(aid)
            else:
                seen_upload_adobe.add(aid)

        if not _in_window(_parse_timestamp(event["recorded_at"]), start, end):
            continue
        if etype == "image_attempt":
            attempted_images += 1
        elif etype == "image_succeeded":
            images_generated += 1
        elif etype == "image_failed":
            image_failed += 1
        elif etype == "metadata_succeeded":
            metadata_generated += 1
        elif etype == "metadata_failed":
            metadata_failed += 1
        elif etype == "upload_succeeded":
            if platform == "dreamstime":
                uploaded_dreamstime += 1
            else:
                uploaded_adobe += 1

    # Merge pre-upgrade legacy asset rows without double-counting any asset
    # that already has event-table records for the corresponding milestone.
    for row in asset_rows:
        aid = row["asset_id"]
        status = row["status"]

        if aid not in seen_image_attempt:
            attempt_ts: datetime | None = None
            if row.get("generated_at"):
                attempt_ts = _parse_timestamp(row["generated_at"])
            elif status in {"IMAGE_GENERATING", "IMAGE_QC_FAILED"}:
                attempt_ts = _parse_timestamp(row.get("created_at"))
            elif status == "FAILED" and (
                int(row.get("retry_count") or 0) > 0 or row.get("generation_prompt") or row.get("image_path")
            ):
                attempt_ts = _parse_timestamp(row.get("created_at"))
            if attempt_ts is not None and _in_window(attempt_ts, start, end):
                attempted_images += 1

        if aid not in seen_image_succeeded:
            if row.get("generated_at") and status not in {"IMAGE_QC_FAILED", "IMAGE_GENERATING"}:
                if _in_window(_parse_timestamp(row["generated_at"]), start, end):
                    images_generated += 1

        if aid not in seen_metadata_succeeded:
            if row.get("metadata_generated_at") and status in DONE:
                if _in_window(_parse_timestamp(row["metadata_generated_at"]), start, end):
                    metadata_generated += 1

        if aid not in seen_upload_adobe:
            if status == "UPLOADED_DRAFT":
                if _in_window(_parse_timestamp(row.get("uploaded_at")), start, end):
                    uploaded_adobe += 1

    dreamstime_map = uploaded_assets_with_timestamps(root)
    for aid, verified_at in dreamstime_map.items():
        if aid in seen_upload_dreamstime:
            continue
        if _in_window(_parse_timestamp(verified_at), start, end):
            uploaded_dreamstime += 1

    rows = model_call_rows(model_counts)
    image_provider_order = {"gflow": 0, "vertex": 1, "local": 2}
    image_op_order = {"image_generation": 0, "image_upscale": 1}
    metadata_provider_order = {
        "codex_cli": 0,
        "agy_cli": 1,
        "nim": 2,
        "vertex": 3,
        "gemini-developer": 4,
        "openrouter": 5,
    }
    image_call_rows = sorted(
        (r for r in rows if r["operation"] in {"image_generation", "image_upscale"}),
        key=lambda r: (
            image_provider_order.get(r["provider"], 99),
            r["provider"],
            image_op_order.get(r["operation"], 99),
            r["model"],
        ),
    )
    metadata_call_rows = sorted(
        (r for r in rows if r["operation"] == "metadata_generation"),
        key=lambda r: (
            metadata_provider_order.get(r["provider"], 99),
            r["provider"],
            r["model"],
        ),
    )

    image_calls_by_provider: dict[str, dict[str, int]] = {}
    for row in image_call_rows:
        bucket = image_calls_by_provider.setdefault(
            row["provider"],
            {"calls": 0, "succeeded": 0, "failed": 0, "cancelled": 0, "generation": 0, "upscale": 0},
        )
        bucket["calls"] += int(row.get("calls", 0))
        bucket["succeeded"] += int(row.get("succeeded", 0))
        bucket["failed"] += int(row.get("failed", 0))
        bucket["cancelled"] += int(row.get("cancelled", 0))
        if row["operation"] == "image_upscale":
            bucket["upscale"] += int(row.get("calls", 0))
        else:
            bucket["generation"] += int(row.get("calls", 0))

    metadata_calls_by_provider: dict[str, dict[str, int]] = {}
    for row in metadata_call_rows:
        bucket = metadata_calls_by_provider.setdefault(
            row["provider"],
            {"calls": 0, "succeeded": 0, "failed": 0, "cancelled": 0},
        )
        bucket["calls"] += int(row.get("calls", 0))
        bucket["succeeded"] += int(row.get("succeeded", 0))
        bucket["failed"] += int(row.get("failed", 0))
        bucket["cancelled"] += int(row.get("cancelled", 0))

    def sum_calls(items: list[dict], field: str) -> int:
        return sum(int(item.get(field, 0)) for item in items)

    recovery = classify_recovery_assets(root, upload_platform=upload_platform)

    return {
        "range_key": range_key,
        "range_label": dict(TIME_RANGES)[range_key],
        "window_description": format_time_window_label(range_key, now=now),
        "window_start": start.isoformat() if start else None,
        "window_end": end.isoformat() if end else None,
        "metrics": {
            "attempted_images": attempted_images,
            "images_generated": images_generated,
            "metadata_generated": metadata_generated,
            "uploaded_images": uploaded_adobe + uploaded_dreamstime,
            "uploaded_adobe": uploaded_adobe,
            "uploaded_dreamstime": uploaded_dreamstime,
            "image_failed": image_failed,
            "metadata_failed": metadata_failed,
            "image_model_calls": sum_calls(image_call_rows, "calls"),
            "image_model_succeeded": sum_calls(image_call_rows, "succeeded"),
            "image_model_failed": sum_calls(image_call_rows, "failed"),
            "image_model_cancelled": sum_calls(image_call_rows, "cancelled"),
            "metadata_model_calls": sum_calls(metadata_call_rows, "calls"),
            "metadata_model_succeeded": sum_calls(metadata_call_rows, "succeeded"),
            "metadata_model_failed": sum_calls(metadata_call_rows, "failed"),
            "metadata_model_cancelled": sum_calls(metadata_call_rows, "cancelled"),
            "total_model_calls": sum_calls(rows, "calls"),
        },
        "model_calls": rows,
        "image_model_calls_rows": image_call_rows,
        "metadata_model_calls_rows": metadata_call_rows,
        "image_calls_by_provider": image_calls_by_provider,
        "metadata_calls_by_provider": metadata_calls_by_provider,
        "recovery": recovery,
    }


def _sync_touched_queue_states(
    registry: Registry,
    state: QueueState,
    touched_run_ids: set[str],
    *,
    upload_platform: str,
    dreamstime_saved: set[str] | None,
    redact,
) -> None:
    if not touched_run_ids:
        return
    by_run: dict[str, list[dict]] = defaultdict(list)
    for row in registry.list_assets():
        if row["run_id"] in touched_run_ids:
            by_run[row["run_id"]].append(row)
    for run_id in sorted(touched_run_ids):
        identity, record = state.get(run_id)
        if not identity or not record:
            continue
        rows = by_run.get(run_id, [])
        if not rows:
            continue
        uploaded = (
            (lambda r: r["asset_id"] in dreamstime_saved)
            if dreamstime_saved is not None
            else (lambda r: r["status"] == "UPLOADED_DRAFT")
        )
        record["completed_assets"] = sum(r["status"] in DONE for r in rows)
        record["failed_assets"] = sum(r["status"] in FAILED for r in rows)
        errors = [
            f"{r['asset_id']}: {redact(r['error'] or r['status'])}"
            for r in rows
            if r["status"] in FAILED
        ]
        record["last_error"] = "; ".join(errors) if errors else ""
        if all(uploaded(r) for r in rows):
            record["queue_status"] = "UPLOADED_DRAFT"
            stamps = [r["uploaded_at"] for r in rows if dreamstime_saved is None and r.get("uploaded_at")]
            record["uploaded_at"] = max(stamps, default=record.get("uploaded_at"))
        elif record["completed_assets"] == len(rows):
            record["queue_status"] = "READY_TO_UPLOAD"
        elif record["completed_assets"]:
            record["queue_status"] = "PARTIAL"
        else:
            record["queue_status"] = "FAILED" if record["failed_assets"] else "READY"
        if record["completed_assets"] == len(rows):
            record["completed_at"] = record.get("completed_at") or now_iso()
        state.save(run_id, identity, record)


def _asset_source_meta(state: QueueState, row: dict) -> dict:
    _, record = state.get(row["run_id"])
    return {
        "source_file": record.get("source_file") or row["run_id"],
        "source_commit_sha": record.get("source_commit_sha") or "",
        "source_content_sha256": record.get("source_content_sha256") or "",
    }


def run_recovery(
    root: Path,
    run_dir: Path,
    *,
    mode: str,
    should_stop=lambda: False,
    emit=lambda event: None,
    pipeline_factory=StockPipeline,
    local_pipeline_factory=None,
    uploader=upload_process,
    cdp: str | None = "http://127.0.0.1:9222",
    profile: str | None = None,
    stop_file: Path | None = None,
    image_model: str | None = None,
    metadata_model: str | None = None,
    metadata_provider: str | None = None,
    metadata_chain: str | list[str] | None = None,
    temperature: float = 1.0,
    top_p: float = 0.95,
    max_images: int | None = None,
    max_workers: int = 1,
    text_encoder: str | None = None,
    image_quant: str = "Q4",
    image_thinking_level: str | None = None,
    upload_platform: str = "adobe",
    prefer_gflow: bool = False,
    gflow_pacing: GFlowPacing | None = None,
    gflow_fallback: str = GFLOW_FALLBACK_PAUSE,
    gflow_profiles: list[str] | tuple[str, ...] | str | None = None,
    gflow_browser_visibility: str = GFLOW_VISIBILITY_AUTO,
    gflow_browser_engine: str = DEFAULT_GFLOW_BROWSER_ENGINE,
    gflow_transport: str = GFLOW_TRANSPORT_AUTO,
    gflow_reuse_project: bool = True,
    local_gpu_lock=None,
    metadata_fallback: Event | None = None,
    nim_unavailable: dict[str, Event] | None = None,
    metadata_unavailable: dict[str, Event] | None = None,
) -> dict:
    """Run targeted recovery for failed images, failed metadata, pending uploads, or all."""
    if mode not in RECOVERY_MODES:
        raise ValueError(f"Unsupported recovery mode: {mode}")

    start = time.monotonic()
    log_path = run_dir / "activity.log"
    redact = redactor(root)
    report = dict.fromkeys(COUNTERS, 0)
    report.update(
        status="RUNNING",
        recovery_mode=mode,
        started_at=now_iso(),
        queues=[],
        log_path=str(log_path),
        last_error="",
        upload_platform=upload_platform,
        max_images=max_images,
        max_workers=max_workers,
        generation_started=0,
        generation_deferred=0,
    )

    db = root / "data" / "stock_pipeline.sqlite"
    image_states: dict[str, str] = {}
    generation_lock = Lock()
    model_calls: Counter = Counter()
    rate_limit = Event()
    dreamstime_saved: set[str] | None = None
    gflow_client = None

    def uploaded(row: dict) -> bool:
        return row["status"] == "UPLOADED_DRAFT" if dreamstime_saved is None else row["asset_id"] in dreamstime_saved

    def on_image_rate_limit(asset_id: str) -> bool:
        with generation_lock:
            if rate_limit.is_set():
                return False
            report["rate_limited_asset"] = asset_id
            rate_limit.set()
            return True

    def stop_generation() -> bool:
        return (
            rate_limit.is_set()
            or should_stop()
            or (gflow_client is not None and gflow_client.should_stop_batch)
        )

    def reserve_image() -> bool:
        with generation_lock:
            if rate_limit.is_set():
                return False
            if max_images is not None and report["generation_started"] >= max_images:
                report["generation_deferred"] += 1
                return False
            report["generation_started"] += 1
            return True

    def release_image_reservation() -> None:
        with generation_lock:
            report["generation_started"] -= 1

    def record_model_call(operation: str, provider: str, model: str, outcome: str) -> None:
        with generation_lock:
            model_calls[operation, provider, model, outcome] += 1

    def log(message: str, phase: str | None = None, **fields) -> None:
        message = redact(message)
        stamp = now_iso()
        with log_path.open("a", encoding="utf-8") as out:
            out.write(f"{stamp} {message}\n")
        emit({"message": message, "time": stamp, "phase": phase, **fields})

    def overview() -> dict:
        counts = Counter(image_states.values())
        total = len(image_states)
        failed = counts["failed"]
        return {
            "total": total,
            "pending": max(total - counts["generated"] - counts["uploaded"] - failed, 0),
            "generated": counts["generated"],
            "uploaded": counts["uploaded"],
            "failed": failed,
        }

    def track_image(row: dict) -> None:
        if uploaded(row):
            state_label = "uploaded"
        elif row["status"] in FAILED:
            state_label = "failed"
        else:
            state_label = "generated" if has_generated_image(row) else "pending"
        image_states[row["asset_id"]] = state_label

    try:
        if not (0 <= temperature <= 2 and 0 <= top_p <= 1):
            raise ValueError("Temperature must be 0–2 and Top-p must be 0–1.")
        if max_images is not None and (type(max_images) is not int or max_images < 1):
            raise ValueError("Max new images must be a positive whole number, or blank.")
        if type(max_workers) is not int or not 1 <= max_workers <= 3:
            raise ValueError("Parallel assets must be 1, 2, or 3.")

        if not db.is_file():
            report["status"] = "NO_WORK"
            log("No local pipeline database found. Nothing to recover.", "Complete", overview=overview())
            return report

        if upload_platform == "dreamstime":
            dreamstime_saved = uploaded_assets(root)

        classified = classify_recovery_assets(root, upload_platform=upload_platform)
        image_ids = [item["asset_id"] for item in classified["images"]] if mode in {"images", "all"} else []
        metadata_ids = [item["asset_id"] for item in classified["metadata"]] if mode in {"metadata", "all"} else []
        upload_ids = [item["asset_id"] for item in classified["uploads"]] if mode in {"uploads", "all"} else []
        target_ids = list(dict.fromkeys([*image_ids, *metadata_ids, *upload_ids]))

        if not target_ids:
            report["status"] = "NO_WORK"
            log(f"{RECOVERY_LABELS[mode]}: no matching assets to recover.", "Complete", overview=overview())
            return report

        config = json.loads((root / "config" / "stock_icon_pipeline.json").read_text(encoding="utf-8"))
        ledger = UsageLedger(
            usage_dir=root / "output" / "usage",
            command_id=f"recovery_{mode}_{run_dir.name}",
            progress=log,
        )

        with Registry(db) as registry:
            queue_state = QueueState(registry)
            rows_by_id = {aid: registry.get_asset(aid) for aid in target_ids}
            rows_by_id = {aid: row for aid, row in rows_by_id.items() if row is not None}
            if upload_platform == "adobe":
                for aid in upload_ids:
                    row = rows_by_id.get(aid)
                    if row and (repair := short_keyword_message(row, config)):
                        metadata_ids.append(aid)
                        log(repair, "Metadata", asset=aid)
            touched_run_ids = {row["run_id"] for row in rows_by_id.values()}
            original_generated_at = {aid: row.get("generated_at") for aid, row in rows_by_id.items()}

            for row in rows_by_id.values():
                track_image(row)
            report["total_assets"] = len(rows_by_id)
            report["scanned"] = len(touched_run_ids)

            asset_positions = {aid: index for index, aid in enumerate(sorted(rows_by_id), 1)}
            phase_label = RECOVERY_LABELS[mode]
            log(
                f"{phase_label}: {len(image_ids)} failed image(s), "
                f"{len(metadata_ids)} failed/pending metadata, {len(upload_ids)} pending upload(s)",
                phase_label,
                source=f"{phase_label} ({'Dreamstime' if upload_platform == 'dreamstime' else 'Adobe Stock'})",
                overview=overview(),
                completed=0,
                total=report["total_assets"],
            )

            def completed_count() -> int:
                done = 0
                for aid in rows_by_id:
                    row = registry.get_asset(aid)
                    if not row:
                        continue
                    if mode == "images":
                        if row["status"] in (DONE | {"METADATA_PENDING", "IMAGE_READY"}):
                            done += 1
                    elif mode == "uploads":
                        if uploaded(row):
                            done += 1
                    else:
                        if row["status"] in DONE:
                            done += 1
                return done

            def show_asset_stage(aid: str, stage: str, **fields) -> None:
                if stage == "countdown":
                    emit({"countdown": fields})
                    return
                event = {"asset_id": aid, "stage": stage, **fields}
                if stage == "preparing":
                    row = registry.get_asset(aid)
                    event.update(
                        index=asset_positions.get(aid, 1),
                        total=report["total_assets"],
                        theme=redact((row or {}).get("theme", "")),
                    )
                emit({"asset_progress": event})

            def finish_asset(aid: str, status: str) -> None:
                if status in FAILED:
                    stage = "failed"
                elif status in DONE or (mode == "images" and status == "METADATA_PENDING"):
                    stage = "ready"
                else:
                    stage = "deferred"
                show_asset_stage(aid, stage)

            def progress(message: str) -> None:
                match = re.match(r"\[(AST\d{6,7})\]\s*(.*)", message)
                if match and match[1] in image_states:
                    row = registry.get_asset(match[1])
                    if row:
                        track_image(row)
                log(
                    message,
                    match[2].split(" started", 1)[0] if match else phase_label,
                    asset=match[1] if match else "",
                    completed=completed_count(),
                    total=report["total_assets"],
                    overview=overview(),
                )

            selected_model = legacy.resolve_image_model_alias(
                image_model or legacy.load_env_file(root / ".env").get("IMAGE_MODEL")
                or os.environ.get("IMAGE_MODEL") or "gemini-3-pro-image"
            )
            report["image_model"] = selected_model
            gflow_model = selected_model.rsplit("/", 1)[-1]
            gflow_only = gflow_model == GFLOW_NANO3_MODEL
            sampling = gflow_model not in IMAGE_MODELS_WITHOUT_SAMPLING and gflow_model != GFLOW_NANO3_MODEL
            report.update(temperature=temperature if sampling else None, top_p=top_p if sampling else None)
            selected_metadata = metadata_model or legacy.get_default_metadata_model(root)
            resolved_chain: list[str] | None = None
            cli_metadata_options: dict[str, str] = {}
            chain_cfg = load_metadata_chain_config(root)
            if metadata_chain is not None:
                resolved_chain = parse_metadata_chain_spec(metadata_chain)
                if not resolved_chain:
                    resolved_chain = active_metadata_chain_ids(chain_cfg)
            elif (
                str(selected_metadata or "").strip().lower() == AUTO_METADATA_CHAIN_PRESET
                or str(metadata_provider or "").strip().lower() == AUTO_METADATA_CHAIN_PRESET
            ):
                resolved_chain = active_metadata_chain_ids(chain_cfg)

            if resolved_chain:
                metadata_provider = AUTO_METADATA_CHAIN_PRESET
                selected_metadata = format_metadata_chain_short(resolved_chain)
                cli_metadata_options = {
                    "codex_model": chain_cfg.get("codex_model", ""),
                    "codex_effort": chain_cfg.get("codex_effort", "low"),
                    "agy_model": chain_cfg.get("agy_model", DEFAULT_AGY_MODEL),
                    "agy_effort": chain_cfg.get("agy_effort", DEFAULT_AGY_EFFORT),
                }
            elif not metadata_provider:
                if metadata_model:
                    norm_meta = selected_metadata.removeprefix("models/").strip().lower()
                    if norm_meta in {CODEX_CLI_MODEL, CODEX_CLI_PROVIDER}:
                        metadata_provider = CODEX_CLI_PROVIDER
                        selected_metadata = chain_cfg.get("codex_model") or CODEX_CLI_MODEL
                        cli_metadata_options = {"codex_effort": chain_cfg.get("codex_effort", "low")}
                    elif norm_meta in {AGY_CLI_MODEL, AGY_CLI_PROVIDER}:
                        metadata_provider = AGY_CLI_PROVIDER
                        selected_metadata = chain_cfg.get("agy_model") or AGY_CLI_MODEL
                        cli_metadata_options = {"agy_effort": chain_cfg.get("agy_effort", DEFAULT_AGY_EFFORT)}
                    else:
                        metadata_provider = {
                            NIM_METADATA_PRESET: "nim",
                            NEMOTRON_VL_MODEL: "nim",
                        }.get(selected_metadata.removeprefix("models/"), "vertex")
                else:
                    metadata_provider = legacy.get_default_metadata_provider(root)
            elif metadata_provider in {CODEX_CLI_PROVIDER, AGY_CLI_PROVIDER}:
                cli_metadata_options = {
                    "codex_effort": chain_cfg.get("codex_effort", "low"),
                    "agy_effort": chain_cfg.get("agy_effort", DEFAULT_AGY_EFFORT),
                }

            report.update(metadata_model=selected_metadata, metadata_provider=metadata_provider)
            if resolved_chain:
                report["metadata_chain"] = list(resolved_chain)

            will_run_metadata = (mode == "metadata" and bool(metadata_ids)) or (
                mode == "all" and bool(image_ids or metadata_ids)
            )
            if will_run_metadata and not should_stop():
                if metadata_provider == "gemini-developer":
                    legacy.get_gemini_developer_api_key(root)
                elif metadata_provider == "nim" and selected_metadata in {NIM_METADATA_PRESET, NEMOTRON_VL_MODEL}:
                    legacy.get_nim_api_key(root)
                elif resolved_chain == ["nim"]:
                    legacy.get_nim_api_key(root)

            pipeline_options = dict(
                project_root=root,
                config=config,
                image_model=selected_model,
                temperature=temperature,
                top_p=top_p,
                metadata_provider=metadata_provider,
                metadata_model=selected_metadata,
                redact_error=redact,
                metadata_fallback=metadata_fallback or Event(),
                on_image_rate_limit=on_image_rate_limit,
                model_call_recorder=record_model_call,
            )
            if nim_unavailable is not None:
                pipeline_options["nim_unavailable"] = nim_unavailable
            if resolved_chain:
                pipeline_options["metadata_chain"] = resolved_chain
                pipeline_options["metadata_unavailable"] = (
                    metadata_unavailable
                    if metadata_unavailable is not None
                    else {
                        key: Event()
                        for key in ("codex_cli", "agy_cli", "vertex:gemini-4-hydrogen", "vertex:gemini-3.8-flash")
                    }
                )
            if cli_metadata_options:
                pipeline_options["cli_metadata_options"] = cli_metadata_options
            if image_thinking_level is not None:
                pipeline_options["image_thinking_level"] = image_thinking_level
                report["image_thinking_level"] = image_thinking_level
            if upload_platform == "dreamstime":
                pipeline_options["metadata_platform"] = "dreamstime"

            gpu_lock = local_gpu_lock if local_gpu_lock is not None else LOCAL_GPU_LOCK
            cloud_image_options = dict(pipeline_options)
            resolved_gflow_profiles = parse_gflow_profiles(gflow_profiles)
            if (prefer_gflow or gflow_only) and gflow_model in GFLOW_MODELS and image_ids:
                pacing = gflow_pacing or GFlowPacing()
                gflow_client = build_gflow_client(
                    root,
                    gflow_model,
                    redact=redact,
                    pacing=pacing,
                    should_stop=stop_generation,
                    on_defer=release_image_reservation,
                    allow_fallback=not gflow_only,
                    fallback_mode=gflow_fallback,
                    profiles=resolved_gflow_profiles,
                    browser_visibility=gflow_browser_visibility,
                    browser_engine=gflow_browser_engine,
                    transport=gflow_transport,
                    reuse_project=gflow_reuse_project,
                    on_profile_status=(
                        (lambda snapshots: emit({"gflow_profiles": snapshots}))
                        if resolved_gflow_profiles else None
                    ),
                    client_cls=GFlowImages,
                )
                cloud_image_options["gflow"] = gflow_client
                if resolved_gflow_profiles:
                    report["gflow_profiles"] = list(resolved_gflow_profiles)
                    emit({"gflow_profiles": gflow_client.profile_snapshots()})
                    rotation_note = (
                        f"{pacing.profile_switch_min_minutes}–{pacing.profile_switch_max_minutes} min per-profile rest"
                        if pacing.profile_switch_max_minutes > 0
                        else "disabled"
                    )
                    log(
                        f"gflow profiles (random rotation): {', '.join(resolved_gflow_profiles)} "
                        f"({len(resolved_gflow_profiles)} configured; per-profile pacing: {rotation_note}; "
                        f"route: {describe_gflow_route_hint(gflow_model)})",
                        "Generation",
                    )
                if gflow_model in GFLOW_RETIRING_MODELS:
                    log(
                        f"gflow warning: {gflow_model} (nano-pro) retires on {GFLOW_RETIRING_MODELS[gflow_model]}; "
                        "switch to Nano Banana 2.1 (direct_http) or Nano Banana 3",
                        "Generation",
                    )
                if not gflow_only and gflow_fallback == GFLOW_FALLBACK_LOCAL:
                    fallback_quant = GFLOW_LOCAL_FALLBACK_QUANT
                    fallback_encoder = GFLOW_LOCAL_FALLBACK_ENCODER
                    fallback_resolution = GFLOW_LOCAL_FALLBACK_RESOLUTION
                    fallback_model_id = LOCAL_IMAGE_MODELS[fallback_quant]

                    def _local_fallback_generate(
                        *, asset_id, asset_dir, prompt, aspect_ratio, resolution, on_stage=None, on_line=None
                    ):
                        return generate_local_image_bytes(
                            project_root=root,
                            work_dir=asset_dir,
                            prompt=prompt,
                            aspect_ratio=aspect_ratio,
                            resolution=resolution,
                            text_encoder=fallback_encoder,
                            image_quant=fallback_quant,
                            should_stop=stop_generation,
                            on_stage=on_stage,
                            on_line=on_line,
                            gpu_lock=gpu_lock,
                        )

                    cloud_image_options["local_fallback_generate"] = _local_fallback_generate
                    cloud_image_options["local_fallback_model"] = fallback_model_id
                    cloud_image_options["local_fallback_encoder"] = fallback_encoder
                    cloud_image_options["local_fallback_resolution"] = fallback_resolution
                    report["gflow_fallback"] = gflow_fallback
                    try:
                        local_image_test.local_command(root, fallback_encoder, fallback_quant)
                    except ValueError as exc:
                        log(
                            f"Warning: local fallback ({fallback_quant} / Encoder {fallback_encoder}) "
                            f"preflight note: {redact(exc)}",
                            "Generation",
                        )

            def make_local_pipeline(**kwargs):
                if local_pipeline_factory is not None:
                    return local_pipeline_factory(**kwargs)
                return LocalStockPipeline(
                    should_stop=should_stop,
                    text_encoder=text_encoder,
                    image_quant=image_quant,
                    local_gpu_lock=gpu_lock,
                    **kwargs,
                )

            base_pipeline = pipeline_factory(
                **pipeline_options,
                registry=registry,
                progress=progress,
                usage_recorder=ledger.record,
                asset_stage=show_asset_stage,
            )

            def preserve_if_deferred(asset_registry: Registry, aid: str, was_image_retry: bool) -> None:
                if not was_image_retry:
                    return
                current = asset_registry.get_asset(aid)
                if current and current["status"] == "PROMPT_READY":
                    with asset_registry.connection:
                        asset_registry.connection.execute(
                            "UPDATE assets SET status='FAILED', error=? WHERE asset_id=?",
                            ("Image generation deferred; retry failed images to continue.", aid),
                        )

            def run_asset_group(
                aids: list[str],
                *,
                factory,
                options: dict,
                workers: int,
                process_kwargs_fn,
                was_image_retry: bool = False,
            ) -> None:
                if not aids or stop_generation():
                    return
                if workers <= 1:
                    worker_pipeline = factory(
                        **options,
                        registry=registry,
                        progress=progress,
                        usage_recorder=ledger.record,
                        asset_stage=show_asset_stage,
                    )
                    for aid in sorted(aids):
                        if stop_generation():
                            break
                        row = registry.get_asset(aid)
                        if not row:
                            continue
                        kwargs = process_kwargs_fn(row)
                        succeeded = process_one_asset(
                            registry, row, lambda current: worker_pipeline.process_asset(current, **kwargs), redact
                        )
                        preserve_if_deferred(registry, aid, was_image_retry)
                        if not succeeded and (root / "output" / "assets" / aid).is_dir():
                            worker_pipeline.refresh_manifests([aid])
                        updated = registry.get_asset(aid)
                        track_image(updated)
                        finish_asset(aid, updated["status"])
                        log(
                            f"{aid}: {updated['status']}",
                            phase_label,
                            asset=aid,
                            overview=overview(),
                            completed=completed_count(),
                            total=report["total_assets"],
                        )
                    return

                events = Queue()

                def process_worker(aid: str) -> str | None:
                    if stop_generation():
                        return None
                    with Registry(db, initialize=False) as asset_registry:
                        row = asset_registry.get_asset(aid)
                        if not row:
                            return None
                        worker_pipeline = factory(
                            **options,
                            registry=asset_registry,
                            progress=lambda message: events.put(("progress", message)),
                            usage_recorder=lambda **usage: events.put(("usage", usage)),
                            asset_stage=lambda asset_id, stage, **kw: events.put(("stage", (asset_id, stage, kw))),
                        )
                        kwargs = process_kwargs_fn(row)
                        succeeded = process_one_asset(
                            asset_registry,
                            row,
                            lambda current: worker_pipeline.process_asset(current, **kwargs),
                            redact,
                        )
                        preserve_if_deferred(asset_registry, aid, was_image_retry)
                        if not succeeded and (root / "output" / "assets" / aid).is_dir():
                            worker_pipeline.refresh_manifests([aid])
                        events.put(("finish", (aid, asset_registry.get_asset(aid)["status"])))
                        return aid

                def drain() -> None:
                    while True:
                        try:
                            kind, payload = events.get_nowait()
                        except Empty:
                            return
                        if kind == "usage":
                            ledger.record(**payload)
                        elif kind == "stage":
                            aid_val, stage_val, kw = payload
                            show_asset_stage(aid_val, stage_val, **kw)
                        elif kind == "finish":
                            finish_asset(*payload)
                        else:
                            progress(payload)

                try:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        pending = {pool.submit(process_worker, aid) for aid in sorted(aids)}
                        while pending:
                            finished, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                            drain()
                            for future in finished:
                                aid = future.result()
                                if aid is not None:
                                    updated = registry.get_asset(aid)
                                    track_image(updated)
                                    log(
                                        f"{aid}: {updated['status']}",
                                        phase_label,
                                        asset=aid,
                                        overview=overview(),
                                        completed=completed_count(),
                                        total=report["total_assets"],
                                    )
                finally:
                    drain()

            deferred_image_ids: set[str] = set()
            try:
                # Phase 1: Failed image recovery
                if image_ids and not stop_generation():
                    planned_images = sorted(image_ids)
                    if max_images is not None and len(planned_images) > max_images:
                        deferred_image_ids = set(planned_images[max_images:])
                        planned_images = planned_images[:max_images]
                        report["generation_deferred"] += len(deferred_image_ids)
                    from .queue_claims import QueueClaims
                    claims = QueueClaims(root, registry)
                    for run_id in {rows_by_id[aid]["run_id"] for aid in planned_images}:
                        if not claims.recover(run_id):
                            raise RuntimeError(f"No verified local claim for {run_id}. Resume the source queue first.")
                    cloud_images = [aid for aid in planned_images if not rows_by_id[aid]["run_id"].startswith("TF_LOCAL_")]
                    local_images = [aid for aid in planned_images if rows_by_id[aid]["run_id"].startswith("TF_LOCAL_")]
                    skip_meta = mode == "images"
                    if cloud_images:
                        log(f"Retrying {len(cloud_images)} cloud image(s)", "Generation", overview=overview())
                        run_asset_group(
                            cloud_images,
                            factory=pipeline_factory,
                            options=cloud_image_options,
                            workers=max_workers,
                            process_kwargs_fn=lambda _row: dict(
                                force_image=True,
                                skip_metadata=skip_meta,
                                reserve_image=reserve_image,
                            ),
                            was_image_retry=True,
                        )
                    if local_images and not stop_generation():
                        local_options = {**pipeline_options, "image_model": LOCAL_IMAGE_MODELS[image_quant]}
                        log(f"Retrying {len(local_images)} local image(s)", "Generation", overview=overview())
                        run_asset_group(
                            local_images,
                            factory=make_local_pipeline,
                            options=local_options,
                            workers=1,
                            process_kwargs_fn=lambda _row: dict(
                                force_image=True,
                                skip_metadata=skip_meta,
                                reserve_image=reserve_image,
                            ),
                            was_image_retry=True,
                        )

                # Phase 2: Failed/pending metadata recovery
                if metadata_ids and not stop_generation():
                    log(f"Retrying metadata for {len(metadata_ids)} asset(s)", "Metadata", overview=overview())
                    run_asset_group(
                        metadata_ids,
                        factory=pipeline_factory,
                        options=pipeline_options,
                        workers=max_workers,
                        process_kwargs_fn=lambda row: dict(
                            force_metadata=row["status"] in DONE,
                            skip_image_generation=True,
                        ),
                    )
            finally:
                ledger.finalize()

            # Tally generation & failure outcomes across processed assets.
            failed_rows: list[dict] = []
            for aid in target_ids:
                row = registry.get_asset(aid)
                if not row:
                    continue
                track_image(row)
                if row.get("generated_at") and row.get("generated_at") != original_generated_at.get(aid):
                    report["generated"] += 1
                if row["status"] in FAILED and aid not in deferred_image_ids:
                    failed_rows.append(row)
            report["failed_assets"] = len(failed_rows)
            report["completed_assets"] = completed_count()

            if rate_limit.is_set():
                _sync_touched_queue_states(
                    registry, queue_state, touched_run_ids,
                    upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
                )
                report.update(
                    status="RATE_LIMITED",
                    last_error=(
                        f"{report['rate_limited_asset']}: Vertex AI image generation returned HTTP 429. "
                        "Stopped after active assets; no upload started."
                    ),
                )
                return report

            if should_stop():
                _sync_touched_queue_states(
                    registry, queue_state, touched_run_ids,
                    upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
                )
                report.update(status="STOPPED", last_error="Stopped at asset boundary; no upload started")
                return report

            if gflow_client is not None and gflow_client.is_paused:
                _sync_touched_queue_states(
                    registry, queue_state, touched_run_ids,
                    upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
                )
                resume_at = (
                    datetime.fromtimestamp(gflow_client.paused_until_epoch).astimezone().isoformat(timespec="seconds")
                    if gflow_client.paused_until_epoch
                    else None
                )
                report.update(
                    status="PAUSED_COOLDOWN",
                    resume_at=resume_at,
                    last_error=gflow_client.paused_message or "gflow paused for cooldown; resume later.",
                )
                return report

            # Non-upload recovery modes finish here.
            if mode in {"images", "metadata"}:
                _sync_touched_queue_states(
                    registry, queue_state, touched_run_ids,
                    upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
                )
                if failed_rows:
                    details = "; ".join(f"{r['asset_id']}: {redact(r.get('error') or r['status'])}" for r in failed_rows[:5])
                    report.update(status="FAILED", last_error=details)
                elif report["generation_deferred"]:
                    report.update(
                        status="LIMIT_REACHED",
                        last_error=f"Generation limit reached: {report['generation_deferred']} asset(s) deferred.",
                    )
                else:
                    report["status"] = "COMPLETE"
                return report

            # Phase 3: Stage & upload ready assets (mode in {"uploads", "all"})
            from tools.prepare_dreamstime_csv import METADATA_FILENAME

            ready_ids: list[str] = []
            for aid in sorted(target_ids):
                row = registry.get_asset(aid)
                if not row or uploaded(row) or row["status"] not in DONE or not _has_valid_image_file(row):
                    continue
                if upload_platform == "dreamstime":
                    dt_meta = root / "output" / "assets" / aid / METADATA_FILENAME
                    if aid not in assets_with_sent_csv(root) and not dt_meta.is_file():
                        continue
                else:
                    if not (Path(row["image_path"]).parent / "metadata.json").is_file():
                        continue
                ready_ids.append(aid)

            report["prepared"] = len(ready_ids)

            if not ready_ids:
                _sync_touched_queue_states(
                    registry, queue_state, touched_run_ids,
                    upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
                )
                if failed_rows:
                    details = "; ".join(f"{r['asset_id']}: {redact(r.get('error') or r['status'])}" for r in failed_rows[:5])
                    report.update(status="FAILED", last_error=details)
                elif report["generation_deferred"]:
                    report.update(
                        status="LIMIT_REACHED",
                        last_error=f"Generation limit reached: {report['generation_deferred']} asset(s) deferred.",
                    )
                else:
                    report["status"] = "NO_WORK"
                return report

            upload_error = ""
            if upload_platform == "dreamstime":
                def dreamstime_progress(stage: str, detail: str = "") -> None:
                    fields = {
                        "overview": overview(),
                        "upload_progress": {
                            "platform": "dreamstime",
                            "stage": stage,
                            "detail": redact(detail),
                            "done": len(set(ready_ids) & (dreamstime_saved or set())),
                            "total": len(ready_ids),
                        },
                    }
                    if stage in {"dreamstime_verification", "dreamstime_verification_complete"}:
                        log(detail, "Dreamstime", **fields)
                    else:
                        emit(fields)

                def dreamstime_log(message: str, **fields) -> None:
                    log(message, "Dreamstime", **fields)

                prior_dreamstime = set(dreamstime_saved or set())
                try:
                    upload_dreamstime(
                        root,
                        run_dir / "dreamstime",
                        {aid: registry.get_asset(aid) for aid in ready_ids},
                        cdp=cdp,
                        profile=profile,
                        should_stop=should_stop,
                        progress=dreamstime_progress,
                        log=dreamstime_log,
                    )
                except Exception as exc:
                    upload_error = redact(exc)
                dreamstime_saved = uploaded_assets(root)
                newly_verified = sorted((set(ready_ids) & dreamstime_saved) - prior_dreamstime)
                for aid in newly_verified:
                    row = registry.get_asset(aid)
                    registry.record_asset_event(
                        aid,
                        "upload_succeeded",
                        run_id=row["run_id"] if row else None,
                        platform="dreamstime",
                    )
                for aid in ready_ids:
                    row = registry.get_asset(aid)
                    if row:
                        track_image(row)
                report["uploaded"] = len(set(ready_ids) & dreamstime_saved)
                report["completed_assets"] = completed_count()
                _sync_touched_queue_states(
                    registry, queue_state, touched_run_ids,
                    upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
                )
                if report["uploaded"] < len(ready_ids):
                    report.update(
                        status="STOPPED" if should_stop() else "UPLOAD_INCOMPLETE",
                        last_error=upload_error or "Dreamstime upload incomplete",
                    )
                elif failed_rows:
                    details = "; ".join(f"{r['asset_id']}: {redact(r.get('error') or r['status'])}" for r in failed_rows[:5])
                    report.update(status="FAILED", last_error=details)
                else:
                    report["status"] = "COMPLETE"
                stage_map = {
                    "COMPLETE": "dreamstime_complete",
                    "STOPPED": "stopped",
                    "UPLOAD_INCOMPLETE": "incomplete",
                    "FAILED": "dreamstime_complete",
                }
                dreamstime_progress(stage_map[report["status"]], report["last_error"])
                return report

            # Adobe Stock upload grouped by cloud vs local receipt directories.
            groups: list[tuple[str, Path, list[str]]] = []
            cloud_ready = [aid for aid in ready_ids if not registry.get_asset(aid)["run_id"].startswith("TF_LOCAL_")]
            local_ready = [aid for aid in ready_ids if registry.get_asset(aid)["run_id"].startswith("TF_LOCAL_")]
            if cloud_ready:
                groups.append(("cloud", root / "output" / "stock_manager" / "adobe_receipts", cloud_ready))
            if local_ready:
                groups.append(("local", root / "output" / "stock_manager" / "adobe_receipts" / "local", local_ready))

            total_outstanding = 0
            total_confirmed = 0
            upload_started_any = False

            for group_name, receipt_dir, group_ids in groups:
                if should_stop():
                    break
                sources_map = {aid: _asset_source_meta(queue_state, registry.get_asset(aid)) for aid in group_ids}
                log(f"Staging {len(group_ids)} {group_name} file(s) for Adobe upload", "Staging", overview=overview())
                batch = build_combined_batch(root, registry, sources_map, config)
                base_pipeline.refresh_manifests(list(sources_map))
                report["batch_id"] = batch.name

                receipt_dir.mkdir(parents=True, exist_ok=True)
                recovered = reconcile_receipts(registry, batch, receipt_dir)
                for aid in recovered:
                    track_image(registry.get_asset(aid))
                report["already_uploaded"] += len(recovered)
                outstanding = set(sources_map) - recovered
                total_outstanding += len(outstanding)
                upload_filenames = {f"{aid}.png" for aid in outstanding}
                live_verified: set[str] = set()

                def show_upload(stage: str, detail: str = "", done: int | None = None) -> None:
                    emit({
                        "overview": overview(),
                        "upload_progress": {
                            "stage": stage,
                            "detail": redact(detail),
                            "done": len(live_verified) if done is None else done,
                            "total": len(outstanding),
                        },
                    })

                def log_adobe(message: str, *, upload_progress=None, **fields) -> None:
                    if upload_progress is None:
                        log(message, "Adobe", **fields)
                        return
                    filename = upload_progress.get("filename")
                    if upload_progress["stage"] == "draft_saved" and filename in upload_filenames:
                        live_verified.add(filename)
                        image_states[filename.removesuffix(".png")] = "uploaded"
                    show_upload(upload_progress["stage"], upload_progress.get("detail", ""))

                group_upload_started = False
                try:
                    if outstanding and not should_stop():
                        log(f"Reconciling and uploading {len(outstanding)} {group_name} draft(s)", "Adobe", overview=overview())
                        group_upload_started = True
                        upload_started_any = True
                        show_upload("browser")
                        uploader(root, batch, receipt_dir, cdp=cdp, profile=profile, stop_file=stop_file, log=log_adobe)
                except Exception as exc:
                    upload_error = redact(exc)
                finally:
                    if group_upload_started:
                        show_upload("finalizing")
                    confirmed = reconcile_receipts(registry, batch, receipt_dir)
                    for aid in confirmed:
                        track_image(registry.get_asset(aid))
                    report["uploaded"] += len(confirmed)
                    total_confirmed += len(confirmed & outstanding)
                    base_pipeline.refresh_manifests(list(confirmed | recovered))

            report["completed_assets"] = completed_count()
            _sync_touched_queue_states(
                registry, queue_state, touched_run_ids,
                upload_platform=upload_platform, dreamstime_saved=dreamstime_saved, redact=redact,
            )

            if total_confirmed < total_outstanding:
                report.update(
                    status="STOPPED" if should_stop() else "UPLOAD_INCOMPLETE",
                    last_error=upload_error or "Missing saved draft receipts",
                )
            elif failed_rows:
                details = "; ".join(f"{r['asset_id']}: {redact(r.get('error') or r['status'])}" for r in failed_rows[:5])
                report.update(status="FAILED", last_error=details)
            else:
                report["status"] = "COMPLETE"

            if upload_started_any:
                stage_map = {
                    "COMPLETE": "complete",
                    "STOPPED": "stopped",
                    "UPLOAD_INCOMPLETE": "incomplete",
                    "FAILED": "complete",
                }
                emit({
                    "overview": overview(),
                    "upload_progress": {
                        "stage": stage_map[report["status"]],
                        "detail": redact(report["last_error"]),
                        "done": total_confirmed,
                        "total": total_outstanding,
                    },
                })
            return report
    except Exception as exc:
        report.update(status="FAILED", last_error=redact(exc))
        log(report["last_error"], "Error")
        return report
    finally:
        report["model_calls"] = model_call_rows(model_calls)
        report["model_calls_persisted"] = True
        report["elapsed_seconds"] = round(time.monotonic() - start, 2)
        report["completed_at"] = now_iso()
        write_report(report, run_dir)
        log(
            f"{report['status']} — {report['last_error'] or 'Report saved'}",
            "Finished",
            overview=overview(),
            completed=report["completed_assets"],
            total=report["total_assets"],
            report=report,
        )
