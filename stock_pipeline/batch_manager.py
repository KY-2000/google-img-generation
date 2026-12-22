"""Queue preview, asset processing and one gated, resumable Adobe upload."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import nullcontext
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock
from uuid import uuid4

import main as legacy

from .ai_usage import UsageLedger
from .image_generator import IMAGE_MODELS_WITHOUT_SAMPLING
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
    GFLOW_ENGINE_PLAYWRIGHT,
    GFLOW_FALLBACK_LOCAL,
    GFLOW_FALLBACK_MODES,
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
    describe_gflow_route_hint,
    parse_gflow_profiles,
)
from .image_generator import NANO_BANANA_3_MODEL
from . import local_image_test
from .local_image_test import (
    LOCAL_GPU_LOCK,
    LOCAL_IMAGE_MODELS,
    generate_local_image_bytes,
)
from .managed_adobe import build_combined_batch, managed_upload_command, reconcile_receipts, short_keyword_message
from .manager_baseline import TEST_QUEUE
from .queue_claims import QueueClaims
from .manager_queues import (
    QueueSource, adobe_asset_ready, adopt_existing_finder_run, discover, dreamstime_asset_ready,
    dreamstime_sources, runtime_queue, saved_adobe_sources, saved_dreamstime_sources,
)
from .manager_runtime import ensure_edge_cdp, redactor
from .metadata_generator import NEMOTRON_VL_MODEL, NIM_METADATA_PRESET
from .orchestrator import StockPipeline
from .pipeline import COMPLETED_OR_WAITING, process_one_asset
from .registry import Registry, now_iso, verify_asset_identity

DONE = {"METADATA_READY", "READY_TO_STAGE", "STAGED", "READY_TO_UPLOAD", "UPLOADED_DRAFT"}
FAILED = {"FAILED", "IMAGE_QC_FAILED", "METADATA_QC_FAILED"}
COUNTERS = (
    "scanned", "new_queues", "skipped_queues", "generated", "failed_assets", "prepared",
    "uploaded", "already_uploaded", "total_assets", "completed_assets",
)

SKIPPED = {"CLAIMED_ELSEWHERE", "DUPLICATE", "SKIPPED_EXAMPLE", "SKIPPED_BASELINE"}
IMAGE_EXISTS = DONE | {"IMAGE_READY", "IMAGE_QC_FAILED", "METADATA_PENDING", "METADATA_QC_FAILED"}


def has_generated_image(row: dict) -> bool:
    return row["status"] in IMAGE_EXISTS or (
        row["status"] in {"FAILED", "IMAGE_GENERATING"}
        and bool(row["image_path"]) and Path(row["image_path"]).is_file()
    )


def validate_test_queue(root: Path, run_dir: Path) -> dict:
    """Run discovery/contract validation only. No registry, provider, or browser."""
    sources = discover(root, now_iso(), only=TEST_QUEUE)
    if not sources:
        raise ValueError(f"Test queue not found: {TEST_QUEUE}")
    source = sources[0]
    if source.error:
        raise ValueError(source.error)
    if source.queue_type != "PRODUCTION":
        raise ValueError("Expected a production queue for the offline test")
    report = {
        **dict.fromkeys(COUNTERS, 0),
        "status": "TEST_PASSED", "scanned": 1, "total_assets": source.count,
        "log_path": str(run_dir / "activity.log"),
        "queues": [{
            "source_file": source.source_file, "run_id": source.run_id, "queue_status": "VALIDATED",
            "total_assets": source.count, "completed_assets": 0,
            "assets": [{key: a.get(key) for key in ("asset_id", "aspect_ratio", "resolution")}
                       for a in source.data["assets"]],
        }],
    }
    write_report(report, run_dir)
    return report


def new_run_dir(root: Path) -> Path:
    path = root / "output" / "stock_manager" / "runs" / uuid4().hex
    path.mkdir(parents=True)
    return path


def model_call_rows(counts: Counter) -> list[dict]:
    rows = {}
    for (operation, provider, model, outcome), count in sorted(counts.items()):
        row = rows.setdefault((operation, provider, model), {
            "operation": operation, "provider": provider, "model": model,
            "calls": 0, "succeeded": 0, "failed": 0, "cancelled": 0,
        })
        row["calls"] += count
        row[outcome] += count
    return list(rows.values())


def write_report(report: dict, directory: Path) -> None:
    for name, content in (
        ("report.json", json.dumps(report, ensure_ascii=False, indent=2)),
        ("report.md", "\n".join([
            "# Adobe Stock Batch Manager", "",
            f"- Status: {report['status']}",
            f"- Commit: {report.get('git_commit', '')}",
            f"- Duration: {report.get('elapsed_seconds', 0)} seconds",
            f"- Activity log: {report.get('log_path', directory / 'activity.log')}",
            *(f"- {key.replace('_', ' ').title()}: {report.get(key, 0)}" for key in COUNTERS),
            "", str(report.get("last_error", "")), "", "## Model calls", "",
            *(f"- {row['operation']} · {row['provider']} · {row['model']}: {row['calls']} calls, "
              f"{row['succeeded']} succeeded, {row['failed']} failed"
              + (f", {row['cancelled']} cancelled" if row.get("cancelled") else "")
              for row in report.get("model_calls", [])),
            "## Queues", "",
            *(f"- {q['source_file']}: {q['queue_status']} "
              f"({q['completed_assets']}/{q['total_assets']}) {q.get('last_error') or ''}"
              for q in report.get("queues", [])),
        ])),
    ):
        target = directory / name
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(content + "\n", encoding="utf-8")
        temporary.replace(target)


class QueueState:
    def __init__(self, registry: Registry):
        self.registry = registry
        registry.connection.execute(
            "CREATE TABLE IF NOT EXISTS manager_queues ("
            "queue_key TEXT PRIMARY KEY, identity TEXT NOT NULL, state_json TEXT NOT NULL)"
        )
        registry.connection.commit()

    def get(self, key):
        row = self.registry.connection.execute(
            "SELECT identity,state_json FROM manager_queues WHERE queue_key=?", (key,),
        ).fetchone()
        return (row[0], json.loads(row[1])) if row else ("", {})

    def save(self, key, identity, state):
        with self.registry.connection:
            self.registry.connection.execute(
                "INSERT INTO manager_queues VALUES(?,?,?) "
                "ON CONFLICT(queue_key) DO UPDATE SET identity=excluded.identity,state_json=excluded.state_json",
                (key, identity, json.dumps(state, ensure_ascii=False)),
            )


def upload_process(root, batch, receipt_dir, *, cdp, profile, log, stop_file=None):
    if cdp and not ensure_edge_cdp(root, cdp, profile, log=log,
                                   should_stop=lambda: stop_file is not None and stop_file.exists()):
        return
    command = managed_upload_command(batch, receipt_dir, cdp, profile if not cdp else None, stop_file)
    command += ["--run-root", str(batch / "browser_runs")]
    with subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        for line in process.stdout:
            line = line.rstrip()
            if line.startswith("ADOBE_PROGRESS "):
                try:
                    progress = json.loads(line.removeprefix("ADOBE_PROGRESS "))
                except json.JSONDecodeError:
                    progress = None
                if isinstance(progress, dict) and isinstance(progress.get("stage"), str):
                    log("", upload_progress=progress)
                    continue
            log(line)
        if process.wait():
            raise RuntimeError("Adobe uploader stopped; confirmed drafts were retained. See activity log")


def preview_queues(root: Path, commit_time: str, changes=None, *, source_transform=None,
                   upload_platform="adobe") -> tuple[list[dict], list[QueueSource]]:
    incoming_sources = discover(root, commit_time, read_baseline=True)
    sources = incoming_sources
    if source_transform is not None:
        sources = source_transform(sources)
    redact = redactor(root)
    db = root / "data" / "stock_pipeline.sqlite"
    rows = []
    changes = changes or {}
    dreamstime_saved = None
    if upload_platform == "dreamstime":
        from .managed_dreamstime import assets_with_sent_csv, uploaded_assets
        from tools.prepare_dreamstime_csv import METADATA_FILENAME

        dreamstime_saved = uploaded_assets(root)
        sent_csv_assets = assets_with_sent_csv(root)
    with Registry(db, read_only=True) if db.is_file() else nullcontext() as registry:
        assets = defaultdict(list)
        identities = {}
        managed_runs = set()
        tables = set()
        if registry:
            tables = {row[0] for row in registry.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "assets" in tables:
                for row in registry.connection.execute("SELECT * FROM assets ORDER BY asset_id"):
                    assets[row["run_id"]].append(dict(row))
            if "manager_queues" in tables:
                for key, identity, value in registry.connection.execute(
                    "SELECT queue_key, identity, state_json FROM manager_queues"
                ):
                    identities[key] = identity
                    if json.loads(value).get("source_commit_sha"):
                        managed_runs.add(key)
        all_asset_ids = {row["asset_id"] for group in assets.values() for row in group}
        if dreamstime_saved is not None:
            sources = dreamstime_sources(registry if "assets" in tables else None, sources)
        if "assets" in tables and source_transform is None:
            if dreamstime_saved is not None:
                ordinary_runs = {source.run_id for source in sources if not source.error} & managed_runs
                saved = [source for source in saved_dreamstime_sources(root, registry, dreamstime_saved, sent_csv_assets)
                         if source.existing_dreamstime_run not in ordinary_runs]
                owners = {source.existing_dreamstime_run for source in saved}
            else:
                saved = saved_adobe_sources(root, registry)
                owners = {item["run_id"] for source in saved for item in source.data["assets"]}
            hidden = {source.source_file for source in sources if source.run_id in owners}
            incoming_sources = saved + [source for source in incoming_sources if source.source_file not in hidden]
            sources = saved + [source for source in sources if source.source_file not in hidden]
        for source in sources:
            items = source.data if isinstance(source.data, list) else (source.data or {}).get("assets", [])
            status = "Not started"
            selectable = False
            remaining = 0
            generated = uploaded = None
            if source.upload_only:
                status, selectable, generated, uploaded = "Ready to upload", True, source.count, 0
            elif source.example:
                status = "Example"
            elif source.baseline and (dreamstime_saved is not None or source.error or source.data is None):
                status = "Previously handled"
            elif source.duplicate:
                status = "Duplicate"
            else:
                try:
                    if source.error:
                        raise ValueError(source.error)
                    if "candidate_topics" in tables:
                        adopt_existing_finder_run(registry, source)
                    if identities.get(source.run_id, source.identity) != source.identity:
                        raise ValueError(f"Content changed for existing run_id {source.run_id}; use a new run_id")
                    existing = assets[source.run_id]
                    numbered = {item["asset_id"] for item in items if item.get("asset_id")}
                    if numbered:
                        owned_ids = {row["asset_id"] for row in existing}
                        if existing and owned_ids != numbered:
                            raise ValueError("Existing registry run has a different asset set")
                        conflicts = (numbered & all_asset_ids) - owned_ids
                        if conflicts:
                            raise ValueError(f"Asset ID already belongs to another run: {min(conflicts)}")
                    elif existing and len(existing) != source.count:
                        raise ValueError("Existing registry run has a different number of assets")
                    if source.queue_type == "PRODUCTION":
                        expected = {item["asset_id"]: item for item in items} if numbered else {}
                        for row, item in zip(existing, items):
                            verify_asset_identity(row, expected.get(row["asset_id"], item), source.run_id)
                    if existing or not source.baseline:
                        uploaded = sum(row["status"] == "UPLOADED_DRAFT" if dreamstime_saved is None
                                       else row["asset_id"] in dreamstime_saved for row in existing)
                        generated = sum(has_generated_image(row) for row in existing)
                    if source.baseline:
                        status = "Previously handled"
                    else:
                        remaining = source.count - generated
                        selectable = uploaded < source.count
                        if not selectable:
                            status = "Metadata imported" if upload_platform == "dreamstime" else "Uploaded draft"
                        elif existing and all(row["status"] in DONE for row in existing):
                            status = "Ready to upload"
                            if source.dreamstime and any(
                                row["asset_id"] not in sent_csv_assets and not (
                                    root / "output" / "assets" / row["asset_id"] / METADATA_FILENAME
                                ).is_file() for row in existing
                            ):
                                status = "Metadata pending"
                        elif any(row["status"] != "QUEUED" for row in existing):
                            status = "In progress"
                        elif source.dreamstime:
                            status = "Generate new"
                except ValueError as exc:
                    status = "Previously handled" if source.baseline else "Invalid"
                    if not source.baseline:
                        source.error = str(exc)
            rows.append({
                "source_file": source.source_file, "sha256": source.source_content_sha256,
                "queue_time": source.order,
                "git_change": changes.get(source.source_file, ""), "status": status,
                "themes": list(dict.fromkeys(redact(item["theme"]) for item in items)),
                "total": source.count, "new_images": remaining, "selectable": selectable,
                "generated": generated, "uploaded": uploaded,
                "error": redact(source.error), "backfill": source.backfill,
                "upload_only": source.upload_only,
            })
    return rows, incoming_sources if dreamstime_saved is not None else sources


def run_manager(root: Path, commit: str, commit_time: str, run_dir: Path, *,
                should_stop=lambda: False, emit=lambda event: None,
                pipeline_factory=StockPipeline, uploader=upload_process,
                cdp="http://127.0.0.1:9222", profile=None, stop_file=None, image_model=None,
                metadata_model=None, metadata_provider=None, temperature=1.0, top_p=0.95, max_images=None,
                sources: list[QueueSource] | None = None, max_workers: int = 1,
                receipt_subdir: str | None = None, upload_slot=None, image_thinking_level: str | None = None,
                metadata_fallback: Event | None = None, nim_unavailable: dict[str, Event] | None = None,
                metadata_chain: list[str] | tuple[str, ...] | str | None = None,
                metadata_unavailable: dict[str, Event] | None = None,
                upload_platform: str = "adobe", prefer_gflow: bool = False,
                gflow_only: bool = False,
                gflow_pacing: GFlowPacing | None = None,
                gflow_fallback: str = GFLOW_FALLBACK_VERTEX,
                gflow_profiles: list[str] | tuple[str, ...] | str | None = None,
                gflow_browser_visibility: str = GFLOW_VISIBILITY_AUTO,
                gflow_browser_engine: str = GFLOW_ENGINE_PLAYWRIGHT,
                gflow_transport: str = GFLOW_TRANSPORT_AUTO,
                gflow_reuse_project: bool = True,
                local_gpu_lock: Lock | None = None,
                prepare_only: bool = False,
                skip_upload: bool = False) -> dict:
    start = time.monotonic()
    log_path = run_dir / "activity.log"
    redact = redactor(root)
    report = dict.fromkeys(COUNTERS, 0)
    report.update(status="RUNNING", git_commit=commit, started_at=now_iso(), queues=[],
                  log_path=str(log_path), last_error="", upload_platform=upload_platform)
    db = root / "data" / "stock_pipeline.sqlite"
    receipts = root / "output" / "stock_manager" / "adobe_receipts"
    if receipt_subdir:
        receipts = receipts / receipt_subdir
    report.update(max_images=max_images, max_workers=max_workers, generation_started=0, generation_deferred=0)
    image_states = {}
    generation_lock = Lock()
    model_calls = Counter()
    rate_limit = Event()
    dreamstime_saved = None

    def uploaded(row):
        return row["status"] == "UPLOADED_DRAFT" if dreamstime_saved is None else row["asset_id"] in dreamstime_saved

    def saved_asset_ready(row):
        if dreamstime_saved is not None:
            return dreamstime_asset_ready(root, row, sent_csv_assets)
        return adobe_asset_ready(root, row)

    def on_image_rate_limit(asset_id):
        with generation_lock:
            if rate_limit.is_set():
                return False
            report["rate_limited_asset"] = asset_id
            rate_limit.set()
            return True

    def stop_generation():
        return rate_limit.is_set() or should_stop()

    def reserve_image():
        with generation_lock:
            if rate_limit.is_set():
                return False
            if max_images is not None and report["generation_started"] >= max_images:
                report["generation_deferred"] += 1
                return False
            report["generation_started"] += 1
            return True

    def release_image_reservation():
        with generation_lock:
            report["generation_started"] -= 1

    def record_model_call(operation, provider, model, outcome):
        with generation_lock:
            model_calls[operation, provider, model, outcome] += 1

    def log(message, phase=None, **fields):
        message = redact(message)
        stamp = now_iso()
        with log_path.open("a", encoding="utf-8") as out:
            out.write(f"{stamp} {message}\n")
        emit({"message": message, "time": stamp, "phase": phase, **fields})

    def overview():
        queues = report["queues"]
        counts = Counter(image_states.values())
        total = sum(q["total_assets"] for q in queues if q["queue_status"] not in SKIPPED)
        failed = counts["failed"] + sum(q["total_assets"] for q in queues if q["queue_status"] == "INVALID")
        return {"total": total, "pending": total - counts["generated"] - counts["uploaded"] - failed,
                "generated": counts["generated"], "uploaded": counts["uploaded"], "failed": failed}

    def track_image(row):
        if uploaded(row):
            state = "uploaded"
        elif row["status"] in FAILED:
            state = "failed"
        else:
            state = "generated" if has_generated_image(row) else "pending"
        image_states[row["asset_id"]] = state

    def refresh(record, registry, ids):
        rows = [registry.get_asset(aid) for aid in ids]
        for row in rows:
            track_image(row)
        record["completed_assets"] = sum(row["status"] in DONE for row in rows)
        record["failed_assets"] = sum(row["status"] in FAILED for row in rows)
        errors = [f"{row['asset_id']}: {redact(row['error'] or row['status'])}"
                  for row in rows if row["status"] in FAILED]
        if errors:
            record["last_error"] = "; ".join(errors)
        if rows and all(uploaded(row) for row in rows):
            record["queue_status"] = "UPLOADED_DRAFT"
            stamps = [row["uploaded_at"] for row in rows if dreamstime_saved is None and row["uploaded_at"]]
            record["uploaded_at"] = max(stamps, default=None)
        elif rows and record["completed_assets"] == len(rows):
            record["queue_status"] = "READY_TO_UPLOAD"
        elif record["completed_assets"]:
            record["queue_status"] = "PARTIAL"
        else:
            record["queue_status"] = "FAILED" if record["failed_assets"] else "READY"
        if rows and record["completed_assets"] == len(rows):
            record["completed_at"] = record["completed_at"] or now_iso()
        return rows

    gflow_client = None
    try:
        if upload_platform == "dreamstime":
            from .managed_dreamstime import assets_with_sent_csv, upload_dreamstime, uploaded_assets
            from tools.prepare_dreamstime_csv import METADATA_FILENAME

            dreamstime_saved = uploaded_assets(root)
            sent_csv_assets = assets_with_sent_csv(root)
        if not (0 <= temperature <= 2 and 0 <= top_p <= 1):
            raise ValueError("Temperature must be 0–2 and Top-p must be 0–1.")
        if max_images is not None and (type(max_images) is not int or max_images < 1):
            raise ValueError("Max new images must be a positive whole number, or blank.")
        if type(max_workers) is not int or not 1 <= max_workers <= 3:
            raise ValueError("Parallel assets must be 1, 2, or 3.")
        if gflow_fallback not in GFLOW_FALLBACK_MODES:
            raise ValueError(f"Unsupported gflow fallback mode: {gflow_fallback!r}")
        resolved_gflow_profiles = parse_gflow_profiles(gflow_profiles)
        log(f"Scanning queues at {commit}", "Discovery")
        if sources is None:
            sources = discover(root, commit_time, read_baseline=upload_platform == "dreamstime")
        report["scanned"] = len(sources)
        config = json.loads((root / "config" / "stock_icon_pipeline.json").read_text(encoding="utf-8"))
        ledger = UsageLedger(usage_dir=root / "output" / "usage", command_id="manager_" + run_dir.parent.name + "_" + run_dir.name,
                             progress=log)
        with Registry(db) as registry:
            state = QueueState(registry)
            if dreamstime_saved is not None:
                sources = dreamstime_sources(registry, sources)
            prepared, ready, original_states = [], {}, {}
            for source in sources:
                if not (source.error or source.duplicate or source.example or source.baseline):
                    try:
                        adopt_existing_finder_run(registry, source)
                    except Exception as exc:
                        source.error = redact(exc)
                identity, old = state.get(source.run_id)
                record = {
                    "source_file": source.source_file, "source_commit_sha": commit,
                    "source_content_sha256": source.source_content_sha256,
                    "run_id": source.run_id, "queue_type": source.queue_type or "UNKNOWN",
                    "total_assets": source.count, "completed_assets": 0, "failed_assets": 0,
                    "queue_status": "VALIDATING", "started_at": old.get("started_at"),
                    "completed_at": old.get("completed_at"), "uploaded_at": old.get("uploaded_at"),
                    "batch_id": old.get("batch_id"), "last_error": "",
                }
                report["queues"].append(record)
                try:
                    if source.example or source.baseline:
                        record["queue_status"] = "SKIPPED_EXAMPLE" if source.example else "SKIPPED_BASELINE"
                        report["skipped_queues"] += 1
                        continue
                    if source.error:
                        raise ValueError(source.error)
                    if source.duplicate:
                        record["queue_status"] = "DUPLICATE"
                        report["skipped_queues"] += 1
                        continue
                    if identity and identity != source.identity and not source.upload_only:
                        raise ValueError(f"Content changed for existing run_id {source.run_id}; use a new run_id for a new batch")
                    if should_stop():
                        record["queue_status"] = "NEW"
                        continue
                    queue = runtime_queue(root, registry, source)
                    ids = [a["asset_id"] for a in queue["assets"]]
                    if set(ids) & original_states.keys():
                        raise ValueError("This asset set is already planned by a different source queue")
                    if source.upload_only:
                        if source.dreamstime != (dreamstime_saved is not None):
                            raise ValueError("The saved batch belongs to another upload platform.")
                        for item in queue["assets"]:
                            aid = item["asset_id"]
                            row = registry.get_asset(aid)
                            if (not row or row["run_id"] != (source.existing_dreamstime_run or item["run_id"])
                                    or (not uploaded(row) and not saved_asset_ready(row))):
                                raise ValueError(f"Saved asset {aid} is no longer ready for upload.")
                    elif source.dreamstime:
                        for aid in set(ids) - sent_csv_assets:
                            row = registry.get_asset(aid)
                            metadata_path = root / "output" / "assets" / aid / METADATA_FILENAME
                            if row["status"] in DONE and not metadata_path.is_file():
                                registry.reset_for_metadata(aid)
                    if upload_platform == "adobe" and not source.upload_only:
                        for aid in ids:
                            repair = short_keyword_message(registry.get_asset(aid), config)
                            if repair:
                                registry.reset_for_metadata(aid)
                                log(repair, "Metadata", asset=aid, source=source.source_file)
                    rows = refresh(record, registry, ids)
                    original_states.update({row["asset_id"]: row for row in rows})
                    report["already_uploaded"] += sum(uploaded(row) for row in rows)
                    report["total_assets"] += len(ids)
                    if record["queue_status"] == "UPLOADED_DRAFT":
                        report["skipped_queues"] += 1
                    elif not identity:
                        report["new_queues"] += 1
                    state.save(source.run_id, source.identity, record)
                    prepared.append((source, queue, ids, record))
                except Exception as exc:
                    record.update(queue_status="INVALID", last_error=redact(exc))
                    state.save("invalid:" + source.source_file, source.identity, record)
                    log(f"INVALID {source.source_file}: {record['last_error']}", "Validation")

            def progress(message):
                match = re.match(r"\[(AST\d{6,7})\]\s*(.*)", message)
                if match and match[1] in image_states:
                    track_image(registry.get_asset(match[1]))
                log(message, match[2].split(" started", 1)[0] if match else "Generation",
                    asset=match[1] if match else "", source=current_source,
                    completed=sum(q["completed_assets"] for q in report["queues"]),
                    total=report["total_assets"], overview=overview())

            current_source = ""
            asset_positions = {
                aid: index
                for index, aid in enumerate((aid for _, _, ids, _ in prepared for aid in sorted(ids)), 1)
            }

            def show_asset_stage(aid, stage, **fields):
                if stage == "countdown":
                    emit({"countdown": fields})
                    return
                event = {"asset_id": aid, "stage": stage, **fields}
                if stage == "preparing":
                    event.update(index=asset_positions[aid], total=report["total_assets"],
                                 theme=redact(registry.get_asset(aid)["theme"]))
                emit({"asset_progress": event})

            def finish_asset(aid, status):
                stage = "failed" if status in FAILED else "ready" if status in DONE else "deferred"
                show_asset_stage(aid, stage)

            selected_model = legacy.resolve_image_model_alias(
                image_model or legacy.load_env_file(root / ".env").get("IMAGE_MODEL")
                or os.environ.get("IMAGE_MODEL") or "gemini-3-pro-image"
            )
            report["image_model"] = selected_model
            gflow_model = selected_model.rsplit("/", 1)[-1]
            gflow_only = bool(gflow_only or gflow_model == GFLOW_NANO3_MODEL)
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
            elif str(selected_metadata or "").strip().lower() == AUTO_METADATA_CHAIN_PRESET or str(metadata_provider or "").strip().lower() == AUTO_METADATA_CHAIN_PRESET:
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

            if not should_stop() and any(
                record["completed_assets"] < len(ids) for _, _, ids, record in prepared
            ):
                if metadata_provider == "gemini-developer":
                    legacy.get_gemini_developer_api_key(root)
                elif metadata_provider == "nim" and selected_metadata in {NIM_METADATA_PRESET, NEMOTRON_VL_MODEL}:
                    legacy.get_nim_api_key(root)
                elif resolved_chain == ["nim"]:
                    legacy.get_nim_api_key(root)
            report.update(metadata_model=selected_metadata, metadata_provider=metadata_provider)
            if resolved_chain:
                report["metadata_chain"] = list(resolved_chain)
            log(f"Image model: {selected_model}", "Generation", overview=overview())
            if image_thinking_level is not None:
                report["image_thinking_level"] = image_thinking_level
                log(f"Image thinking level: {image_thinking_level}", "Generation")
            log(f"Parallel assets: {max_workers}", "Generation")
            log(f"Max new images: {max_images if max_images is not None else 'unlimited'}; "
                + (f"Temperature: {temperature:g}; Top-p: {top_p:g}" if sampling else "sampling controls not sent"),
                "Generation")
            if resolved_chain:
                log(f"Metadata chain: {selected_metadata}", "Metadata")
            else:
                log(f"Metadata model: {selected_metadata} ({metadata_provider})", "Metadata")
            pipeline_options = dict(
                project_root=root, config=config,
                image_model=selected_model,
                temperature=temperature, top_p=top_p,
                metadata_provider=metadata_provider,
                metadata_model=selected_metadata, redact_error=redact, metadata_fallback=metadata_fallback or Event(),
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
            if (prefer_gflow or gflow_only) and gflow_model in GFLOW_MODELS:
                pacing = gflow_pacing or GFlowPacing()
                native_2k = gflow_model in {NANO_BANANA_3_MODEL, GFLOW_NANO3_MODEL}
                flow_source = "gflow native 2K" if native_2k else "gflow with 2K upscale"
                gflow_client = GFlowImages(
                    gflow_model, redact=redact, pacing=pacing,
                    should_stop=stop_generation,
                    on_defer=release_image_reservation,
                    allow_fallback=not gflow_only,
                    fallback_mode=gflow_fallback,
                    profiles=resolved_gflow_profiles,
                    cooldown_path=(root / GFLOW_PROFILE_COOLDOWN_FILE) if resolved_gflow_profiles else None,
                    project_store_path=(
                        (root / GFLOW_PROFILE_PROJECTS_FILE)
                        if (resolved_gflow_profiles and gflow_reuse_project) else None
                    ),
                    browser_visibility=gflow_browser_visibility,
                    browser_engine=gflow_browser_engine,
                    transport=gflow_transport,
                    on_profile_status=(
                        (lambda snapshots: emit({"gflow_profiles": snapshots}))
                        if resolved_gflow_profiles else None
                    ),
                )
                pipeline_options["gflow"] = gflow_client
                if resolved_gflow_profiles:
                    report["gflow_profiles"] = list(resolved_gflow_profiles)
                    emit({"gflow_profiles": gflow_client.profile_snapshots()})
                    cli_note = f", cli={gflow_client._executable}" if gflow_client._executable else ""
                    log(
                        f"gflow profiles (random rotation): {', '.join(resolved_gflow_profiles)} "
                        f"({len(resolved_gflow_profiles)} configured; "
                        f"visibility={gflow_browser_visibility}, engine={gflow_browser_engine}, "
                        f"transport={gflow_transport}, standing_project={'on' if gflow_reuse_project else 'off'}"
                        f"{cli_note})",
                        "Generation",
                    )
                elif (
                    gflow_browser_visibility != GFLOW_VISIBILITY_AUTO
                    or gflow_browser_engine != GFLOW_ENGINE_PLAYWRIGHT
                    or gflow_transport != GFLOW_TRANSPORT_AUTO
                ):
                    cli_note = f", cli={gflow_client._executable}" if gflow_client._executable else ""
                    log(
                        f"gflow browser policy: visibility={gflow_browser_visibility}, "
                        f"engine={gflow_browser_engine}, transport={gflow_transport}{cli_note}",
                        "Generation",
                    )
                if gflow_only:
                    if gflow_model in {NANO_BANANA_3_MODEL, GFLOW_NANO3_MODEL}:
                        log(f"Cloud image source: {flow_source} (Nano Banana 3, gflow-only)", "Generation")
                    else:
                        log(f"Cloud image source: gflow only ({gflow_model}) with 2K upscale; fallback disabled", "Generation")
                elif gflow_fallback == GFLOW_FALLBACK_LOCAL:
                    fallback_quant = GFLOW_LOCAL_FALLBACK_QUANT
                    fallback_encoder = GFLOW_LOCAL_FALLBACK_ENCODER
                    fallback_resolution = GFLOW_LOCAL_FALLBACK_RESOLUTION
                    fallback_model_id = LOCAL_IMAGE_MODELS[fallback_quant]
                    gpu_lock = local_gpu_lock if local_gpu_lock is not None else LOCAL_GPU_LOCK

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

                    pipeline_options["local_fallback_generate"] = _local_fallback_generate
                    pipeline_options["local_fallback_model"] = fallback_model_id
                    pipeline_options["local_fallback_encoder"] = fallback_encoder
                    pipeline_options["local_fallback_resolution"] = fallback_resolution
                    report["gflow_fallback"] = gflow_fallback
                    log(
                        f"Cloud image source: {flow_source}; fallback: Local MiniMax H3 "
                        f"{fallback_quant} (Encoder {fallback_encoder}, {fallback_resolution})",
                        "Generation",
                    )
                    try:
                        local_image_test.local_command(root, fallback_encoder, fallback_quant)
                    except ValueError as exc:
                        log(
                            f"Warning: local fallback ({fallback_quant} / Encoder {fallback_encoder}) "
                            f"preflight note: {redact(exc)}",
                            "Generation",
                        )
                else:
                    log(f"Cloud image source: {flow_source}; fallback: Vertex AI API", "Generation")
                log(f"gflow route strategy: {describe_gflow_route_hint(gflow_model)}", "Generation")
                if gflow_model in GFLOW_RETIRING_MODELS:
                    log(
                        f"gflow warning: {gflow_model} (nano-pro) retires on {GFLOW_RETIRING_MODELS[gflow_model]}; "
                        "switch to Nano Banana 2.1 (direct_http) or Nano Banana 3",
                        "Generation",
                    )
                upscale_pacing = ("" if native_2k else
                                  f"{pacing.upscale_min_seconds}–{pacing.upscale_max_seconds} seconds before upscale; ")
                log(f"gflow pacing: {upscale_pacing}"
                    + (f"{pacing.pause_min_minutes}–{pacing.pause_max_minutes} minutes every "
                       f"{pacing.pause_after_images} successful images" if pacing.pause_after_images
                       else "batch pauses disabled"), "Generation")
                if resolved_gflow_profiles:
                    rotation_note = (
                        f"{pacing.profile_switch_min_minutes}–{pacing.profile_switch_max_minutes} min per-profile rest"
                        if pacing.profile_switch_max_minutes > 0
                        else "disabled"
                    )
                    log(
                        f"gflow 403/quota handling: cool down rejected profile for {pacing.activity_min_minutes}–"
                        f"{pacing.activity_max_minutes} min (403) or 60 min (exit 47 quota, persisted across restarts) "
                        "and switch immediately to other healthy profiles "
                        f"(per-profile pacing: {rotation_note})",
                        "Generation",
                    )
                elif not gflow_only and gflow_fallback == GFLOW_FALLBACK_LOCAL:
                    log("gflow unusual activity: switches directly to local 4K generation (no activity wait)", "Generation")
                else:
                    log(f"gflow unusual activity pause: {pacing.activity_min_minutes}–"
                        f"{pacing.activity_max_minutes} minutes before one retry", "Generation")
            if image_thinking_level is not None:
                pipeline_options["image_thinking_level"] = image_thinking_level
            if upload_platform == "dreamstime":
                pipeline_options["metadata_platform"] = "dreamstime"
            pipeline = pipeline_factory(**pipeline_options, registry=registry,
                                        progress=progress, usage_recorder=ledger.record, asset_stage=show_asset_stage)

            def run_parallel(ids, checkpoint):
                events = Queue()

                def process(aid):
                    if stop_generation():
                        return None
                    # Each asset owns a connection. SQLite serializes its short
                    # writes while requests and image QC can overlap.
                    with Registry(db, initialize=False) as asset_registry:
                        asset = asset_registry.get_asset(aid)
                        if asset["status"] in COMPLETED_OR_WAITING:
                            return None
                        worker = pipeline_factory(
                            **pipeline_options, registry=asset_registry,
                            progress=lambda message: events.put(("progress", message)),
                            usage_recorder=lambda **usage: events.put(("usage", usage)),
                            asset_stage=lambda asset_id, stage, **fields: events.put(("stage", (asset_id, stage, fields))),
                        )
                        succeeded = process_one_asset(asset_registry, asset, lambda row: worker.process_asset(
                            row, reserve_image=reserve_image,
                        ), redact)
                        if not succeeded and (root / "output" / "assets" / aid).is_dir():
                            worker.refresh_manifests([aid])
                        events.put(("finish", (aid, asset_registry.get_asset(aid)["status"])))
                        return aid

                def drain():
                    while True:
                        try:
                            kind, payload = events.get_nowait()
                        except Empty:
                            return
                        if kind == "usage":
                            ledger.record(**payload)
                        elif kind == "stage":
                            aid, stage, fields = payload
                            show_asset_stage(aid, stage, **fields)
                        elif kind == "finish":
                            finish_asset(*payload)
                        else:
                            progress(payload)

                try:
                    with ThreadPoolExecutor(max_workers=max_workers) as pool:
                        pending = {pool.submit(process, aid) for aid in sorted(ids)}
                        while pending:
                            finished, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                            drain()
                            for future in finished:
                                aid = future.result()
                                if aid is not None:
                                    checkpoint(aid)
                finally:
                    drain()

            claims = None
            try:
                for source, queue, ids, record in prepared:
                    if stop_generation():
                        break
                    if source.upload_only or record["completed_assets"] == len(ids):
                        continue
                    if max_images is not None and report["generation_started"] >= max_images:
                        report["generation_deferred"] += len(ids) - record["completed_assets"]
                        continue
                    if claims is None:
                        claims = QueueClaims(root, registry)
                    if not claims.acquire(queue, source.claim_key):
                        record["queue_status"] = "CLAIMED_ELSEWHERE"
                        report["skipped_queues"] += 1
                        log(f"Skipped {source.source_file}: another device or run owns this queue", "Generation")
                        continue
                    current_source = source.source_file
                    record.update(queue_status="RUNNING", started_at=record["started_at"] or now_iso(), last_error="")
                    state.save(source.run_id, source.identity, record)
                    log(f"Processing {current_source}", "Generation", source=current_source,
                        overview=overview(), total=report["total_assets"],
                        completed=sum(q["completed_assets"] for q in report["queues"]))
                    try:
                        def checkpoint(aid):
                            refresh(record, registry, ids)
                            record["queue_status"] = "RUNNING"
                            state.save(source.run_id, source.identity, record)
                            status = registry.get_asset(aid)["status"]
                            if max_workers == 1:
                                finish_asset(aid, status)
                            log(f"{aid}: {status}", "Generation",
                                source=current_source, asset=aid, overview=overview(),
                                completed=sum(q["completed_assets"] for q in report["queues"]),
                                total=report["total_assets"])

                        if max_workers == 1:
                            pipeline.run_queue(queue, resume=True, skip_staging=True, should_stop=stop_generation,
                                               asset_finished=checkpoint, reserve_image=reserve_image)
                        else:
                            run_parallel(ids, checkpoint)
                        refresh(record, registry, ids)
                    except Exception as exc:
                        refresh(record, registry, ids)
                        record.update(queue_status="FAILED", last_error=redact(exc))
                        log(f"FAILED {current_source}: {record['last_error']}", "Generation")
                    state.save(source.run_id, source.identity, record)
            finally:
                ledger.finalize()

            for source, _, ids, record in prepared:
                if record["queue_status"] == "CLAIMED_ELSEWHERE":
                    continue
                for aid in ids:
                    row = registry.get_asset(aid)
                    if row["generated_at"] and row["generated_at"] != original_states[aid]["generated_at"]:
                        report["generated"] += 1
                    if source.upload_only and not uploaded(row) and not saved_asset_ready(row):
                        record.update(queue_status="INVALID", last_error=f"Saved asset {aid} is no longer ready for upload.")
                    elif row["status"] in DONE and not uploaded(row):
                        ready[aid] = {key: record[key] for key in (
                            "source_file", "source_commit_sha", "source_content_sha256",
                        )}
            report["failed_assets"] = sum(q["failed_assets"] for q in report["queues"])
            report["completed_assets"] = sum(q["completed_assets"] for q in report["queues"])
            report["prepared"] = len(ready)
            if rate_limit.is_set():
                report.update(status="RATE_LIMITED", last_error=(
                    f"{report['rate_limited_asset']}: Vertex AI image generation returned HTTP 429. "
                    "Stopped after active assets; no upload started. Resume later to reuse generated images."
                ))
                return report
            if should_stop():
                report.update(status="STOPPED", last_error="Stopped at asset boundary; no upload started")
                return report

            # Build even a partial local batch, but never contact Adobe until
            # every eligible queue and artifact passes the combined gate.
            batch = None
            if ready and upload_platform == "adobe" and not prepare_only:
                log(f"Staging {len(ready)} files", "Staging", overview=overview())
                batch = build_combined_batch(root, registry, ready, config)
                pipeline.refresh_manifests(list(ready))
                report["batch_id"] = batch.name
                for source, _, ids, record in prepared:
                    if any(aid in ready for aid in ids):
                        record["batch_id"] = batch.name
                        state.save(source.run_id, source.identity, record)
            blockers = [q["source_file"] for q in report["queues"]
                        if q["queue_status"] not in {"READY_TO_UPLOAD", "UPLOADED_DRAFT"} | SKIPPED]
            if blockers:
                message = "Upload blocked: " + ", ".join(blockers)
                status = "BLOCKED"
                if report["generation_deferred"]:
                    message = (f"Generation limit reached: {report['generation_deferred']} asset(s) deferred. "
                               "Select the queue again to resume. " + message)
                    if not report["failed_assets"] and not any(
                        q["queue_status"] in {"FAILED", "INVALID"} for q in report["queues"]
                    ):
                        status = "LIMIT_REACHED"
                report.update(status=status, last_error=message)
                log(report["last_error"], "Quality gate")
                return report
            if prepare_only:
                report["status"] = "PREPARED" if ready else "NO_WORK"
                if ready:
                    log(f"{len(ready)} assets ready. Run the same Local queues to upload later.", "Prepared")
                return report
            if skip_upload:
                if not ready and not report["generated"] and not report["failed_assets"]:
                    report["status"] = "NO_WORK"
                    log("No pending assets to generate (upload skipped).", "Complete", overview=overview())
                else:
                    report["status"] = "COMPLETE"
                    log(
                        f"Prepared {len(ready)} ready asset(s); upload skipped by schedule configuration.",
                        "Complete",
                        overview=overview(),
                    )
                return report
            if upload_platform == "dreamstime" and ready:
                def dreamstime_progress(stage, detail=""):
                    fields = {"overview": overview(), "upload_progress": {
                        "platform": "dreamstime", "stage": stage, "detail": redact(detail),
                        "done": len(ready.keys() & dreamstime_saved), "total": len(ready),
                    }}
                    if stage in {"dreamstime_verification", "dreamstime_verification_complete"}:
                        log(detail, "Dreamstime", **fields)
                    else:
                        emit(fields)

                def dreamstime_log(message, **fields):
                    log(message, "Dreamstime", **fields)

                prior_dreamstime = set(dreamstime_saved)
                try:
                    with upload_slot(lambda: dreamstime_progress("waiting", "The other lane is uploading.")) \
                            if upload_slot else nullcontext(True) as acquired:
                        if not acquired or should_stop():
                            report["status"] = "STOPPED"
                            return report
                        upload_dreamstime(root, run_dir / "dreamstime", {
                            aid: registry.get_asset(aid) for aid in ready
                        }, cdp=cdp, profile=profile, should_stop=should_stop,
                            progress=dreamstime_progress, log=dreamstime_log)
                except Exception as exc:
                    report["last_error"] = redact(exc)
                dreamstime_saved = uploaded_assets(root)
                newly_verified = sorted((ready.keys() & dreamstime_saved) - prior_dreamstime)
                for aid in newly_verified:
                    row = registry.get_asset(aid)
                    registry.record_asset_event(
                        aid, "upload_succeeded",
                        run_id=row["run_id"] if row else None,
                        platform="dreamstime",
                    )
                report["uploaded"] = len(ready.keys() & dreamstime_saved)
                for source, _, ids, record in prepared:
                    refresh(record, registry, ids)
                    state.save(source.run_id, source.identity, record)
                if report["uploaded"] == len(ready):
                    report["status"] = "COMPLETE"
                else:
                    report["status"] = "STOPPED" if should_stop() else "UPLOAD_INCOMPLETE"
                stage = {"COMPLETE": "dreamstime_complete", "STOPPED": "stopped", "UPLOAD_INCOMPLETE": "incomplete"}
                dreamstime_progress(stage[report["status"]], report["last_error"])
                return report
            if not batch:
                report["status"] = "NO_WORK"
                log("No pending drafts. Nothing generated or uploaded again.", "Complete", overview=overview())
                return report

            receipts.mkdir(parents=True, exist_ok=True)
            recovered = reconcile_receipts(registry, batch, receipts)
            for aid in recovered:
                track_image(registry.get_asset(aid))
            report["already_uploaded"] += len(recovered)
            outstanding = set(ready) - recovered
            upload_filenames = {f"{aid}.png" for aid in outstanding}
            live_verified = set()

            def show_upload(stage, detail="", done=None):
                emit({"overview": overview(), "upload_progress": {"stage": stage, "detail": redact(detail),
                                          "done": len(live_verified) if done is None else done,
                                          "total": len(outstanding)}})

            def log_adobe(message, *, upload_progress=None, **fields):
                if upload_progress is None:
                    log(message, "Adobe", **fields)
                    return
                filename = upload_progress.get("filename")
                if upload_progress["stage"] == "draft_saved" and filename in upload_filenames:
                    live_verified.add(filename)
                    image_states[filename.removesuffix(".png")] = "uploaded"
                show_upload(upload_progress["stage"], upload_progress.get("detail", ""))

            upload_error = ""
            upload_started = False
            try:
                if outstanding and not should_stop():
                    def waiting_for_upload():
                        log("Waiting for the other lane to finish uploading", "Adobe")
                        show_upload("waiting", "The other lane is uploading its drafts.")

                    with upload_slot(waiting_for_upload) if upload_slot else nullcontext(True) as acquired:
                        if not acquired or should_stop():
                            report["status"] = "STOPPED"
                            return report
                        for source, _, ids, record in prepared:
                            if outstanding.intersection(ids):
                                record["queue_status"] = "UPLOADING"
                                state.save(source.run_id, source.identity, record)
                        log(f"Reconciling and uploading {len(outstanding)} drafts", "Adobe", overview=overview())
                        upload_started = True
                        show_upload("browser")
                        uploader(root, batch, receipts, cdp=cdp, profile=profile, stop_file=stop_file,
                                 log=log_adobe)
                elif outstanding:
                    report["status"] = "STOPPED"
                    return report
            except Exception as exc:
                upload_error = redact(exc)
            finally:
                if upload_started:
                    show_upload("finalizing")
                confirmed = reconcile_receipts(registry, batch, receipts)
                report["uploaded"] = len(confirmed)
                pipeline.refresh_manifests(list(confirmed | recovered))
                for source, _, ids, record in prepared:
                    refresh(record, registry, ids)
                    if record["queue_status"] != "UPLOADED_DRAFT":
                        record["last_error"] = upload_error or "Waiting for verified Adobe save receipt"
                    state.save(source.run_id, source.identity, record)
            if outstanding - confirmed:
                report.update(status="STOPPED" if should_stop() else "UPLOAD_INCOMPLETE",
                              last_error=upload_error or "Missing saved draft receipts")
            else:
                report["status"] = "COMPLETE"
            if upload_started:
                stage = {"COMPLETE": "complete", "STOPPED": "stopped", "UPLOAD_INCOMPLETE": "incomplete"}
                show_upload(stage[report["status"]], report["last_error"], done=len(confirmed & outstanding))
            return report
    except Exception as exc:
        report.update(status="FAILED", last_error=redact(exc))
        log(report["last_error"], "Error")
        return report
    finally:
        if gflow_client is not None and gflow_client.profiles:
            report["gflow_profile_status"] = gflow_client.profile_snapshots()
        report["model_calls"] = model_call_rows(model_calls)
        report["model_calls_persisted"] = True
        report["elapsed_seconds"] = round(time.monotonic() - start, 2)
        report["completed_at"] = now_iso()
        write_report(report, run_dir)
        log(f"{report['status']} — {report['last_error'] or 'Report saved'}", "Finished",
            overview=overview(), completed=report["completed_assets"], total=report["total_assets"],
            report=report)
