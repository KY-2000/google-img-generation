"""Desktop entry point. A fresh worker loads pipeline modules after Git sync."""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shlex
import subprocess
import sys
import threading
import time
from collections import deque
from contextlib import ExitStack
from dataclasses import astuple, dataclass, replace
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from stock_pipeline.cli_metadata import (
    AGY_CLI_MODEL,
    AUTO_METADATA_CHAIN_PRESET,
    CODEX_CLI_MODEL,
    active_metadata_chain_ids,
    format_auto_chain_dropdown_label,
    load_metadata_chain_config,
    open_metadata_chain_dialog,
)
from stock_pipeline.cli_models import scan_all_cli_models
from stock_pipeline.gflow_image import (
    GFLOW_BROWSER_ENGINES,
    GFLOW_BROWSER_VISIBILITIES,
    GFLOW_ENGINE_PATCHRIGHT,
    GFLOW_ENGINE_PLAYWRIGHT,
    GFLOW_FALLBACK_LOCAL,
    GFLOW_FALLBACK_MODES,
    GFLOW_FALLBACK_VERTEX,
    GFLOW_MODELS,
    GFLOW_NANO3_MODEL,
    GFLOW_PROFILE_COOLDOWN_FILE,
    GFLOW_TRANSPORT_AUTO,
    GFLOW_TRANSPORT_UI,
    GFLOW_TRANSPORTS,
    GFLOW_VISIBILITY_AUTO,
    GFLOW_VISIBILITY_HEADED,
    GFLOW_VISIBILITY_HEADLESS,
    GFLOW_RETIRING_MODELS,
    GFlowPacing,
    describe_gflow_route_hint,
    detect_gflow_patchright,
    discover_gflow_executable,
    discover_gflow_profiles,
    parse_gflow_profiles,
    read_gflow_profile_cooldowns,
)
from stock_pipeline.image_generator import IMAGE_THINKING_LEVELS, NANO_BANANA_3_MODEL
from stock_pipeline.manager_runtime import (
    GitWorktreeDirty, ManagerBusyError, cdp_connected, git_sync, manager_lock, push_to_main, recent_error_log, redactor, validate_cdp,
    open_adobe_sign_in, open_desktop_target, verify_reviewed_checkout,
)
from stock_pipeline.manager_baseline import TEST_QUEUE, snapshot_baseline
from stock_pipeline.metadata_generator import NIM_METADATA_PRESET

ROOT = Path(__file__).resolve().parent
TITLE = "Adobe Stock Batch Manager"
IMAGE_MODELS = {
    "Nano Banana 2.1": "gemini-nano-banana-2.1",
    "Nano Banana 3": NANO_BANANA_3_MODEL,
    "Nano Banana Pro": "gemini-3-pro-image",
}
DEFAULT_METADATA_MODEL = NIM_METADATA_PRESET.upper()
UPLOAD_PLATFORMS = {"Adobe Stock": "adobe", "Dreamstime": "dreamstime"}
ADOBE_REJECTIONS_MODE = "adobe_rejections"
ADOBE_REJECTIONS_LABEL = "Adobe Rejects → Dreamstime"
UPLOAD_PLATFORM_LABELS = {platform: label for label, platform in UPLOAD_PLATFORMS.items()}
FINISHED_TASK_STATUSES = {"COMPLETE", "NO_WORK", "LIMIT_REACHED", "PREPARED"}
LOCAL_PRODUCTION_LOCK = Path("output/stock_manager/local-production.lock")
GFLOW_FALLBACK_OPTIONS = {
    "Vertex AI API": GFLOW_FALLBACK_VERTEX,
    "本地生图 4K (Q8 · Encoder Q4)": GFLOW_FALLBACK_LOCAL,
}
GFLOW_FALLBACK_LABELS = {value: label for label, value in GFLOW_FALLBACK_OPTIONS.items()}
GFLOW_VISIBILITY_OPTIONS = {
    "Auto (推荐)": GFLOW_VISIBILITY_AUTO,
    "Headed (强制弹窗)": GFLOW_VISIBILITY_HEADED,
    "Headless": GFLOW_VISIBILITY_HEADLESS,
}
GFLOW_VISIBILITY_LABELS = {value: label for label, value in GFLOW_VISIBILITY_OPTIONS.items()}
GFLOW_ENGINE_OPTIONS = {
    "Patchright (推荐)": GFLOW_ENGINE_PATCHRIGHT,
    "Playwright (默认)": GFLOW_ENGINE_PLAYWRIGHT,
}
GFLOW_ENGINE_LABELS = {value: label for label, value in GFLOW_ENGINE_OPTIONS.items()}
GFLOW_TRANSPORT_OPTIONS = {
    "Auto (默认)": GFLOW_TRANSPORT_AUTO,
    "UI Automation": GFLOW_TRANSPORT_UI,
}
GFLOW_TRANSPORT_LABELS = {value: label for label, value in GFLOW_TRANSPORT_OPTIONS.items()}
DEFAULT_GFLOW_SAFETY_PREF = {
    "browser_visibility": GFLOW_VISIBILITY_AUTO,
    "browser_engine": GFLOW_ENGINE_PLAYWRIGHT if sys.platform == "darwin" else GFLOW_ENGINE_PATCHRIGHT,
    "transport": GFLOW_TRANSPORT_AUTO,
    "reuse_project": True,
}
GFLOW_FALLBACK_PREF_FILE = Path("output/stock_manager/gflow_fallback.json")
GFLOW_PROFILES_PREF_FILE = Path("output/stock_manager/gflow_profiles.json")
GFLOW_PROFILES_LEGACY_TXT_FILE = Path("output/stock_manager/gflow_profiles.txt")
GFLOW_PROFILE_STATUS_THEME = {
    "ready": {"bg": "#dcfce7", "border": "#86efac", "fg": "#15803d", "bold": False},
    "active": {"bg": "#e0f2fe", "border": "#38bdf8", "fg": "#0369a1", "bold": True},
    "probe": {"bg": "#fef3c7", "border": "#f59e0b", "fg": "#92400e", "bold": True},
    "pacing": {"bg": "#f0f9ff", "border": "#bae6fd", "fg": "#0369a1", "bold": False},
    "cooldown_403": {"bg": "#fee2e2", "border": "#fca5a5", "fg": "#b91c1c", "bold": True},
    "cooldown_quota": {"bg": "#f3e8ff", "border": "#d8b4fe", "fg": "#7e22ce", "bold": True},
    "cooldown_error": {"bg": "#fef3c7", "border": "#fcd34d", "fg": "#92400e", "bold": True},
    "batch_pause": {"bg": "#e0e7ff", "border": "#a5b4fc", "fg": "#3730a3", "bold": False},
}
METADATA_MODELS = (DEFAULT_METADATA_MODEL, "Codex CLI", "AGY CLI", "gemini-3.8-flash", "gemini-4-hydrogen")
SUPPORT_CHAT_FILE = Path("output/stock_manager/support_chat.txt")
LAST_FAILED_SELECTION_FILE = Path("output/stock_manager/last_failed_selection.json")
FAILED_RUN_STATUSES = frozenset({"FAILED", "UPLOAD_INCOMPLETE", "BLOCKED", "RATE_LIMITED"})
CHAT_LINK_PREFIX = "codex://threads/"
GITHUB_COMMIT_PREFIX = "https://github.com/KY-2000/google-img-generation/commit/"

ASSET_STAGES = {
    "preparing": ("Preparing", 0, "#536879"),
    "image": ("Generating image", 0.5, "#194f70"),
    "qc": ("Checking image", 1.5, "#194f70"),
    "metadata": ("Generating metadata", 2.5, "#194f70"),
    "metadata_check": ("Checking metadata", 2.5, "#194f70"),
    "ready": ("Ready for draft upload", 3, "#21634d"),
    "simulated_ready": ("Simulation complete", 3, "#21634d"),
    "failed": ("Failed", None, "#a33232"),
    "deferred": ("Deferred", None, "#71571f"),
    "interrupted": ("Interrupted", None, "#71571f"),
    "local_loading": ("Loading local model", 0, "#194f70"),
    "local_sampling": ("Sampling", None, "#194f70"),
    "local_decoding": ("Decoding image", 2.5, "#194f70"),
    "local_complete": ("Saved locally", 3, "#21634d"),
    "local_stopped": ("Stopped", None, "#71571f"),
}
FINISHED_ASSET_STAGES = {"ready", "simulated_ready", "failed", "deferred", "interrupted", "local_complete", "local_stopped"}

UPLOAD_STAGES = {
    "dreamstime_history": "Checking Dreamstime Upload History",
    "dreamstime_verification": "Waiting for Dreamstime Upload History",
    "dreamstime_verification_complete": "Dreamstime Upload History ready",
    "dreamstime_jpeg": "Uploading JPEGs to Dreamstime",
    "dreamstime_metadata": "Building Dreamstime CSV",
    "dreamstime_csv": "Importing the Dreamstime CSV",
    "dreamstime_complete": "Dreamstime metadata imported",
    "waiting": "Waiting to upload",
    "browser": "Connecting to Adobe browser",
    "opening": "Opening Contributor uploads",
    "checking": "Checking existing drafts",
    "uploading": "Uploading image files",
    "importing": "Importing metadata CSV",
    "saving": "Saving and verifying draft",
    "draft_saved": "Draft verified",
    "finalizing": "Reconciling saved drafts",
    "complete": "Draft upload complete",
    "stopped": "Draft upload stopped",
    "incomplete": "Draft upload incomplete",
}


def simulate_asset_progress(max_workers, stop, log):
    themes = ("Botanical illustration", "Textured paper background", "Abstract geometric shapes")
    stages = ("preparing", "image", "qc", "metadata", "metadata_check", "simulated_ready")
    # Start each sample one step apart so the cards show different stages together.
    ticks = len(stages) + max_workers - 1
    generated = 0
    for tick in range(ticks):
        if stop.exists():
            return False
        for slot in range(max_workers):
            stage_index = tick - slot
            if not 0 <= stage_index < len(stages):
                continue
            aid = f"DEMO-{slot + 1:02d}"
            stage = stages[stage_index]
            progress = {"asset_id": aid, "stage": stage}
            if stage == "preparing":
                progress.update(index=slot + 1, total=max_workers, theme=themes[slot])
            generated += stage == "qc"
            log(f"[{aid}] {ASSET_STAGES[stage][0]}", asset_progress=progress,
                overview=dict(total=max_workers, pending=max_workers - generated, generated=generated,
                              uploaded=0, failed=0))
        if tick + 1 < ticks:
            time.sleep(0.8)
    return True


def simulate_upload_progress(total, stop, log, upload_platform="adobe"):
    stages = (
        ("browser", "", 0), ("opening", "", 0), ("checking", "Page 1", 0),
        ("uploading", f"{total} file(s) in this batch", 0), ("importing", f"{total} file(s)", 0),
        *(("saving", f"DEMO-{index + 1:02d}.png", index) for index in range(total)),
        ("finalizing", "", total), ("complete", "", total),
    )
    if upload_platform == "dreamstime":
        stages = (
            ("dreamstime_history", "", 0), ("dreamstime_jpeg", f"{total} JPEG(s)", 0),
            ("dreamstime_metadata", "", 0), ("dreamstime_csv", "Demo metadata CSV", 0),
            ("dreamstime_complete", "", total),
        )
    def log_stage(stage, detail="", done=0):
        progress = {"stage": stage, "detail": detail, "done": done, "total": total, "simulated": True}
        if upload_platform == "dreamstime":
            progress["platform"] = upload_platform
        log(f"[Simulation] {UPLOAD_STAGES[stage]}", overview=dict(total=total, pending=0, generated=total - done,
                                                                  uploaded=done, failed=0), upload_progress=progress)

    for stage, detail, done in stages:
        if stop.exists():
            return False
        log_stage(stage, detail, done)
        if stage not in {"complete", "dreamstime_complete"}:
            time.sleep(0.6)
        if stage == "dreamstime_jpeg":
            from stock_pipeline.managed_dreamstime import DreamstimeVerificationRequired, _read_history_with_verification

            # The initial lookup and two polls see a missing table. The third
            # poll sees the restored fixture, six seconds after the alert.
            history_visible = iter((False, False, False, True))

            def simulated_reader(*_args, **_kwargs):
                if not next(history_visible):
                    raise DreamstimeVerificationRequired("Simulated Uploads history table disappeared.")
                return {"DEMO-01.jpg": "Processed with image ID 1"}

            def simulated_history_progress(history_stage, _detail):
                detail = ("Simulated table missing. It will return automatically in about six seconds."
                          if history_stage == "dreamstime_verification" else
                          "Simulated Original Filename and Status columns are visible. Resuming the test.")
                log_stage(history_stage, detail)

            try:
                _read_history_with_verification(ROOT, None, False, stop.exists, simulated_history_progress,
                                                reader=simulated_reader)
            except InterruptedError:
                return False
    return True


@dataclass(frozen=True)
class RunSettings:
    args: tuple[str, ...]
    route: str
    image_quant: str
    max_workers: int
    upload_platform: str
    local_test: bool
    offline_test: bool
    image_limit: str


@dataclass(frozen=True)
class QueuedTask:
    settings: RunSettings
    selected: dict[str, list[str]]
    source_hashes: dict[str, str]


@dataclass
class TaskDraft:
    settings: RunSettings
    auto_start: bool = True


def reviewed_selection(selection, rows, lanes):
    requested = json.loads(selection)
    queued = isinstance(requested, dict) and "source_hashes" in requested
    if queued:
        source_hashes = requested["source_hashes"]
        requested = requested.get("selected")
    if type(requested) is int:
        # Older desktop windows send the number of rows from the same preview.
        pending = [row for row in rows if row["selectable"]]
        if not 1 <= requested <= len(pending):
            raise ValueError("Choose a valid number of queues and check the preview again.")
        requested = {lane: [row["source_file"] for row in pending[:requested]
                            if row["lanes"][lane]["selectable"]] for lane in lanes}
    if not isinstance(requested, dict) or set(requested) != set(lanes):
        raise ValueError("Choose JSON queues for the displayed production routes.")
    if not any(requested.values()):
        raise ValueError("Choose at least one runnable JSON queue.")
    by_path = {row["source_file"]: row for row in rows}
    selected = {}
    for lane, paths in requested.items():
        if not isinstance(paths, list) or any(not isinstance(path, str) for path in paths):
            raise ValueError(f"Choose runnable JSON queues for {lane.title()} and check the preview again.")
        selected[lane] = set()
        for path in paths:
            row = by_path.get(path)
            if queued and (row is None or not isinstance(source_hashes, dict) or not row.get("sha256")
                           or row["sha256"] != source_hashes.get(path)):
                raise ValueError(f"{path} changed since it was added to the run queue. Review and add it again.")
            if row and row["lanes"][lane]["selectable"]:
                selected[lane].add(path)
            elif not (queued and row and row["lanes"][lane]["status"] in {"Uploaded draft", "Metadata imported"}):
                raise ValueError(f"{path} is no longer runnable for {lane.title()}. Check the queue preview again.")
    return selected


def load_failed_selection(root: Path) -> dict | None:
    path = root / LAST_FAILED_SELECTION_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    raw_selected = data.get("selected")
    if not isinstance(raw_selected, dict):
        return None
    cleaned = {}
    for lane, items in raw_selected.items():
        if isinstance(lane, str) and isinstance(items, list):
            paths = [str(item) for item in items if isinstance(item, str) and item.strip()]
            if paths:
                cleaned[lane] = sorted(set(paths))
    if not cleaned:
        return None
    platform = str(data.get("upload_platform") or "adobe").strip().lower()
    return {
        "upload_platform": platform,
        "status": str(data.get("status") or "FAILED"),
        "saved_at": str(data.get("saved_at") or ""),
        "selected": cleaned,
    }


def save_failed_selection(root: Path, upload_platform: str, selected_by_lane: dict, *, status: str = "FAILED") -> dict | None:
    cleaned = {}
    for lane, items in (selected_by_lane or {}).items():
        if isinstance(lane, str):
            paths = sorted({str(item) for item in (items or ()) if isinstance(item, str) and item.strip()})
            if paths:
                cleaned[lane] = paths
    if not cleaned:
        return None
    payload = {
        "upload_platform": str(upload_platform or "adobe").strip().lower(),
        "status": str(status or "FAILED"),
        "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "selected": cleaned,
    }
    target = root / LAST_FAILED_SELECTION_FILE
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + f".{uuid4().hex}.tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(target)
    except OSError:
        pass
    return payload


def clear_failed_selection(root: Path) -> None:
    target = root / LAST_FAILED_SELECTION_FILE
    try:
        if target.is_file():
            target.unlink()
    except OSError:
        pass


def format_platform_progress(platform_lanes) -> str:
    """Render concise, self-explanatory Chinese progress for one platform column."""
    known = [data for data in platform_lanes if data.get("generated") is not None]
    if not known:
        return "—"
    generated = sum(int(data["generated"]) for data in known)
    uploaded = sum(int(data["uploaded"]) for data in known)
    upcoming = [data for data in known if data.get("status") != "Previously handled"]
    if not upcoming:
        total = sum(int(data.get("total") or 0) for data in known)
        if total > 0 and uploaded >= total:
            return f"✓ 历史 {uploaded}/{total}"
        if generated > 0 and uploaded >= generated and total == 0:
            return f"✓ 历史 {uploaded}/{generated}"
        return f"生{generated} · 传{uploaded} (历史)"
    remaining = sum(int(data.get("new_images") or 0) for data in upcoming)
    total = generated + remaining
    if total > 0 and uploaded >= total and remaining == 0:
        return f"✓ 已传 {uploaded}/{total}"
    return f"生{generated}/{total} · 传{uploaded}/{total}"


def format_platform_detail(data: dict) -> str:
    """Render detailed Chinese progress text for the preview bottom panel."""
    if data.get("generated") is None:
        return "—"
    generated = int(data["generated"])
    uploaded = int(data["uploaded"])
    if data.get("status") == "Previously handled":
        return f"已生图 {generated} · 已上传 {uploaded}（历史基线）"
    remaining = int(data.get("new_images") or 0)
    total = generated + remaining
    if total > 0 and uploaded >= total and remaining == 0:
        return f"已全部完成（已生图 {generated}/{total} · 已上传 {uploaded}/{total}）"
    return f"已生图 {generated}/{total}（还待生 {remaining}） · 已上传 {uploaded}/{total}"


def load_gflow_fallback_pref(root: Path) -> str:
    path = root / GFLOW_FALLBACK_PREF_FILE
    if not path.is_file():
        return GFLOW_FALLBACK_VERTEX
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return GFLOW_FALLBACK_VERTEX
    if not isinstance(data, dict):
        return GFLOW_FALLBACK_VERTEX
    mode = str(data.get("gflow_fallback") or GFLOW_FALLBACK_VERTEX).strip().lower()
    return mode if mode in GFLOW_FALLBACK_MODES else GFLOW_FALLBACK_VERTEX


def save_gflow_fallback_pref(root: Path, mode: str) -> str:
    normalized = str(mode or GFLOW_FALLBACK_VERTEX).strip().lower()
    if normalized not in GFLOW_FALLBACK_MODES:
        raise ValueError(f"Unsupported gflow fallback mode: {mode!r}")
    target = root / GFLOW_FALLBACK_PREF_FILE
    payload = {
        "gflow_fallback": normalized,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + f".{uuid4().hex}.tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(target)
    except OSError:
        pass
    return normalized


def load_gflow_profiles_pref(root: Path) -> tuple[str, ...]:
    path = root / GFLOW_PROFILES_PREF_FILE
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError):
            data = None
        if isinstance(data, dict):
            try:
                return parse_gflow_profiles(data.get("gflow_profiles"))
            except ValueError:
                return ()
    legacy_path = root / GFLOW_PROFILES_LEGACY_TXT_FILE
    if legacy_path.is_file():
        try:
            return parse_gflow_profiles(legacy_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, ValueError):
            return ()
    return ()


def load_gflow_profile_switch_pref(root: Path) -> tuple[int, int]:
    defaults = GFlowPacing()
    default_pair = (defaults.profile_switch_min_minutes, defaults.profile_switch_max_minutes)
    path = root / GFLOW_PROFILES_PREF_FILE
    if not path.is_file():
        return default_pair
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return default_pair
    if not isinstance(data, dict):
        return default_pair
    if "profile_switch_min_minutes" not in data or "profile_switch_max_minutes" not in data:
        return default_pair
    try:
        minimum = int(data["profile_switch_min_minutes"])
        maximum = int(data["profile_switch_max_minutes"])
    except (TypeError, ValueError):
        return default_pair
    if not 0 <= minimum <= maximum:
        return default_pair
    return minimum, maximum


def load_gflow_safety_pref(root: Path) -> dict:
    result = dict(DEFAULT_GFLOW_SAFETY_PREF)
    path = root / GFLOW_PROFILES_PREF_FILE
    if not path.is_file():
        return result
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return result
    if not isinstance(data, dict):
        return result
    vis = str(data.get("browser_visibility") or "").strip().lower()
    if vis in GFLOW_BROWSER_VISIBILITIES:
        result["browser_visibility"] = vis
    eng = str(data.get("browser_engine") or "").strip().lower()
    if eng in GFLOW_BROWSER_ENGINES:
        result["browser_engine"] = eng
    trans = str(data.get("transport") or "").strip().lower()
    if trans in GFLOW_TRANSPORTS:
        result["transport"] = trans
    if isinstance(data.get("reuse_project"), bool):
        result["reuse_project"] = data["reuse_project"]
    return result


def _write_gflow_profiles_store(
    root: Path,
    *,
    profiles: tuple[str, ...],
    switch_min: int,
    switch_max: int,
    safety: dict,
) -> None:
    target = root / GFLOW_PROFILES_PREF_FILE
    payload = {
        "gflow_profiles": list(profiles),
        "profile_switch_min_minutes": int(switch_min),
        "profile_switch_max_minutes": int(switch_max),
        "browser_visibility": str(safety["browser_visibility"]),
        "browser_engine": str(safety["browser_engine"]),
        "transport": str(safety["transport"]),
        "reuse_project": bool(safety["reuse_project"]),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + f".{uuid4().hex}.tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(target)
    except OSError:
        pass


def save_gflow_profiles_pref(root: Path, profiles) -> tuple[str, ...]:
    normalized = parse_gflow_profiles(profiles)
    sw_min, sw_max = load_gflow_profile_switch_pref(root)
    safety = load_gflow_safety_pref(root)
    _write_gflow_profiles_store(
        root, profiles=normalized, switch_min=sw_min, switch_max=sw_max, safety=safety
    )
    return normalized


def save_gflow_profile_switch_pref(root: Path, minimum: int, maximum: int) -> tuple[int, int]:
    min_val, max_val = int(minimum), int(maximum)
    if not 0 <= min_val <= max_val:
        raise ValueError("gflow profile rotation cooldown must have 0 ≤ minimum ≤ maximum (minutes).")
    profiles = load_gflow_profiles_pref(root)
    safety = load_gflow_safety_pref(root)
    _write_gflow_profiles_store(
        root, profiles=profiles, switch_min=min_val, switch_max=max_val, safety=safety
    )
    return min_val, max_val


def save_gflow_safety_pref(
    root: Path,
    *,
    browser_visibility: str | None = None,
    browser_engine: str | None = None,
    transport: str | None = None,
    reuse_project: bool | None = None,
) -> dict:
    current = load_gflow_safety_pref(root)
    if browser_visibility is not None:
        vis = str(browser_visibility).strip().lower()
        if vis not in GFLOW_BROWSER_VISIBILITIES:
            raise ValueError(f"Unsupported gflow browser visibility: {browser_visibility!r}")
        current["browser_visibility"] = vis
    if browser_engine is not None:
        eng = str(browser_engine).strip().lower()
        if eng not in GFLOW_BROWSER_ENGINES:
            raise ValueError(f"Unsupported gflow browser engine: {browser_engine!r}")
        current["browser_engine"] = eng
    if transport is not None:
        trans = str(transport).strip().lower()
        if trans not in GFLOW_TRANSPORTS:
            raise ValueError(f"Unsupported gflow transport: {transport!r}")
        current["transport"] = trans
    if reuse_project is not None:
        current["reuse_project"] = bool(reuse_project)
    profiles = load_gflow_profiles_pref(root)
    sw_min, sw_max = load_gflow_profile_switch_pref(root)
    _write_gflow_profiles_store(
        root, profiles=profiles, switch_min=sw_min, switch_max=sw_max, safety=current
    )
    return current


def resolve_preview_preselection(lanes, eligible, upload_platform="adobe", *,
                                 explicit_queue=None, failed_selection=None) -> tuple[dict[str, set[str]], str]:
    preselected = {lane: set() for lane in lanes}
    if explicit_queue:
        for lane in lanes:
            if explicit_queue in eligible.get(lane, ()):
                preselected[lane].add(explicit_queue)
        if any(preselected.values()):
            return preselected, "handoff"
    if isinstance(failed_selection, dict):
        saved_platform = str(failed_selection.get("upload_platform") or "adobe").strip().lower()
        cur_platform = str(upload_platform or "adobe").strip().lower()
        saved_selected = failed_selection.get("selected")
        if saved_platform == cur_platform and isinstance(saved_selected, dict):
            for lane in lanes:
                for path in saved_selected.get(lane) or ():
                    if path in eligible.get(lane, ()):
                        preselected[lane].add(path)
            if any(preselected.values()):
                return preselected, "retry_failed"
    return preselected, ""


def worker(run_dir: Path, cdp: str | None, profile: str | None, offline_test: bool = False,
           image_model: str | None = None, metadata_model: str | None = None, *,
           metadata_provider: str | None = None, metadata_chain: str | None = None, temperature: float = 1.0,
           top_p: float = 0.95, max_images: int | None = None, max_workers: int = 1,
           local_queue: Path | None = None, generation_route: str = "cloud", text_encoder: str | None = None,
           image_quant: str = "Q4", image_thinking_level: str | None = None,
           upload_platform: str = "adobe", gflow_pacing: GFlowPacing | None = None,
           gflow_fallback: str = GFLOW_FALLBACK_VERTEX,
           gflow_profiles: list[str] | tuple[str, ...] | str | None = None,
           gflow_browser_visibility: str = GFLOW_VISIBILITY_AUTO,
           gflow_browser_engine: str = GFLOW_ENGINE_PLAYWRIGHT,
           gflow_transport: str = GFLOW_TRANSPORT_AUTO,
           gflow_reuse_project: bool = True,
           recovery_mode: str | None = None, prepare_only: bool = False) -> int:
    # The UI generates a fresh local directory for each Start.
    home = (ROOT / "output" / "stock_manager" / "runs").resolve()
    run_dir = run_dir.resolve()
    if run_dir.parent != home or not run_dir.is_dir():
        raise ValueError("Invalid Batch Manager run directory")
    stop = run_dir / "stop.request"
    redact = redactor(ROOT)
    started = time.monotonic()
    sha = ""
    confirmed_selection = None

    def emit(event):
        print(json.dumps(event, ensure_ascii=True), flush=True)

    def log(message, **fields):
        message = redact(message)
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with (run_dir / "activity.log").open("a", encoding="utf-8") as out:
            out.write(f"{stamp} {message}\n")
        emit({"message": message, "time": stamp, **fields})

    try:
        if prepare_only and (generation_route != "local" or local_queue is not None or offline_test or recovery_mode):
            raise ValueError("Preparation without upload is only available for Local production.")
        if local_queue is not None:
            from stock_pipeline.batch_manager import write_report
            from stock_pipeline.local_image_test import run_local_image_test

            log(f"Running MiniMax H3 Image {image_quant} locally", phase="Local image test", source=local_queue.name,
                github="Not used", browser="Not used")
            with manager_lock(ROOT / LOCAL_PRODUCTION_LOCK):
                report = run_local_image_test(ROOT, local_queue, run_dir, max_images or 1, stop.exists, log,
                                              text_encoder=text_encoder, image_quant=image_quant)
            report.update(log_path=str(run_dir / "activity.log"), elapsed_seconds=round(time.monotonic() - started, 2))
            write_report(report, run_dir)
            log(report.get("last_error") or report["status"].replace("_", " ").title(), report=report)
            return int(report["status"] == "LOCAL_TEST_FAILED")
        if recovery_mode == ADOBE_REJECTIONS_MODE:
            from stock_pipeline.batch_manager import write_report
            from stock_pipeline.managed_rejections import run_adobe_rejections

            with manager_lock(ROOT / "output" / "stock_manager" / "manager.lock"):
                log(f"Starting {ADOBE_REJECTIONS_LABEL}", phase=ADOBE_REJECTIONS_LABEL, github="Not used")
                report = run_adobe_rejections(ROOT, run_dir, cdp=validate_cdp(cdp) if cdp else None,
                                              profile=profile, should_stop=stop.exists, log=log)
            report.update(log_path=str(run_dir / "activity.log"), elapsed_seconds=round(time.monotonic() - started, 2))
            write_report(report, run_dir)
            log(f"{report['status']} · {report['uploaded']} imported, {report['already_uploaded']} already imported, "
                f"{report['failed_assets']} unresolved", report=report)
            return 0 if report["status"] in {"COMPLETE", "NO_WORK", "STOPPED"} else 1
        if recovery_mode is not None:
            if cdp:
                cdp = validate_cdp(cdp)
            with ExitStack() as recovery_locks:
                recovery_locks.enter_context(manager_lock(ROOT / "output" / "stock_manager" / "manager.lock"))
                if recovery_mode in {"images", "all"}:
                    recovery_locks.enter_context(manager_lock(ROOT / LOCAL_PRODUCTION_LOCK))
                from stock_pipeline.manager_stats import RECOVERY_LABELS, run_recovery

                label = RECOVERY_LABELS.get(recovery_mode, recovery_mode)
                log(f"Starting {label}…", phase=label, github="Not used")
                if not cdp and upload_platform == "dreamstime" and recovery_mode in {"uploads", "all"}:
                    cdp = "http://127.0.0.1:9222"
                if recovery_mode in {"uploads", "all"}:
                    if cdp:
                        connected = cdp_connected(cdp)
                        log(
                            "Edge CDP is reachable" if connected else "Edge is closed or unreachable; will try to start it for upload",
                            browser="Connected" if connected else "Disconnected",
                        )
                    else:
                        log("Adobe will use the persistent browser profile at the upload stage", browser="Profile mode")
                else:
                    log("Upload step skipped for this recovery mode", browser="Not used")
                report = run_recovery(
                    ROOT, run_dir, mode=recovery_mode, should_stop=stop.exists, emit=emit,
                    cdp=cdp, profile=profile, stop_file=stop, image_model=image_model,
                    metadata_model=metadata_model, metadata_provider=metadata_provider,
                    metadata_chain=metadata_chain, temperature=temperature, top_p=top_p,
                    max_images=max_images, max_workers=max_workers, text_encoder=text_encoder,
                    image_quant=image_quant, image_thinking_level=image_thinking_level,
                    upload_platform=upload_platform, prefer_gflow=bool(image_model),
                    gflow_pacing=gflow_pacing, gflow_fallback=gflow_fallback,
                    gflow_profiles=gflow_profiles,
                    gflow_browser_visibility=gflow_browser_visibility,
                    gflow_browser_engine=gflow_browser_engine,
                    gflow_transport=gflow_transport,
                    gflow_reuse_project=gflow_reuse_project,
                )
            return 0 if report["status"] in {"COMPLETE", "NO_WORK", "STOPPED", "LIMIT_REACHED"} else 1
        if offline_test:
            from stock_pipeline.batch_manager import validate_test_queue, write_report
            log("Validating the r02 queue. No generation or upload.", phase="Offline test",
                source=TEST_QUEUE, github="Not used", browser="Not used")
            report = validate_test_queue(ROOT, run_dir)
            log(f"Validated {report['total_assets']} assets. Simulating {max_workers} progress card(s).",
                phase="Offline layout test", source="Simulated assets")
            simulation_lanes = ("cloud", "local") if generation_route == "both" else (generation_route,)
            for lane in simulation_lanes:
                def simulation_log(message, **fields):
                    log(message, lane=lane, **fields)
                cards = 1 if lane == "local" else max_workers
                if not (simulate_asset_progress(cards, stop, simulation_log)
                        and simulate_upload_progress(cards, stop, simulation_log, upload_platform)):
                    report["status"] = "STOPPED"
                    break
            report["layout_test"] = {"cards": max_workers, "status": report["status"]}
            report["elapsed_seconds"] = round(time.monotonic() - started, 2)
            write_report(report, run_dir)
            outcome = "complete" if report["status"] == "TEST_PASSED" else "stopped"
            log(f"Layout test {outcome}. No generation or upload.", report=report)
            return 0
        if prepare_only:
            cdp = None
        elif cdp:
            cdp = validate_cdp(cdp)
        with ExitStack() as production_lock:
            changes = {}
            commit_state = {}
            waiting_for_clean = False
            if prepare_only:
                production_lock.enter_context(manager_lock(ROOT / LOCAL_PRODUCTION_LOCK))
                sha, commit_time = subprocess.check_output(
                    ["git", "show", "-s", "--format=%H%n%cI", "HEAD"], cwd=ROOT, text=True,
                    stderr=subprocess.DEVNULL, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).strip().splitlines()
                verify_reviewed_checkout(ROOT, sha)
                log("Using local main for Local preparation. Uploads stay pending.",
                    phase="Local preparation", github="Local checkout", commit=sha)
            else:
                log("Checking clean main and fetching GitHub…", phase="Git sync", github="Checking")
            while not prepare_only and not stop.exists():
                try:
                    production_lock.enter_context(manager_lock(ROOT / "output" / "stock_manager" / "manager.lock"))
                    if generation_route in {"local", "both"} or gflow_fallback == GFLOW_FALLBACK_LOCAL:
                        production_lock.enter_context(manager_lock(ROOT / LOCAL_PRODUCTION_LOCK))
                    sha, commit_time = git_sync(ROOT, incoming_changes=changes, commit_state=commit_state)
                except GitWorktreeDirty:
                    production_lock.close()
                    if not waiting_for_clean:
                        log("Git worktree is dirty. Waiting for a clean worktree to check queues automatically.",
                            phase="Waiting for clean Git worktree", github="Waiting", waiting_for_git=True)
                        waiting_for_clean = True
                except ManagerBusyError:
                    production_lock.close()
                    if not waiting_for_clean:
                        raise
                else:
                    break
                for _ in range(5):
                    if stop.exists():
                        break
                    time.sleep(1)
            if stop.exists():
                log("Queue check canceled.", phase="Queue check canceled", waiting_for_git=False)
                return 0
            if waiting_for_clean:
                log("Git worktree is clean. Opening a fresh queue preview.", phase="Git sync", waiting_for_git=False)
            if not prepare_only:
                log(f"Git synced: {sha}", phase="Git sync", github="Connected", commit=sha, **commit_state)
            from stock_pipeline.manager_lanes import preview_for_platforms, run_lanes
            platform_options = {"upload_platform": upload_platform} if upload_platform != "adobe" else {}
            rows, _ = preview_for_platforms(ROOT, commit_time, changes, generation_route, **platform_options)
            lanes = ("cloud", "local") if generation_route == "both" else (generation_route,)
            pending = [row["source_file"] for row in rows if row["selectable"]]
            log(f"{len(pending)} runnable queue(s) awaiting review", phase="Queue preview",
                preview={"queues": rows, "max_images": max_images, "lanes": lanes,
                         "upload_platform": upload_platform, "commit_time": commit_time})
            selection = "" if stop.exists() else sys.stdin.readline().strip()
            if stop.exists() or not selection:
                log("Queue preview closed.", phase="Preview closed", preview_closed=not stop.exists())
                return 0
            selected = reviewed_selection(selection, rows, lanes)
            confirmed_selection = {lane: sorted(paths) for lane, paths in selected.items()}
            counts = ", ".join(f"{lane.title()} {len(paths)} JSON" for lane, paths in selected.items())
            log(f"Confirmed {counts}. Verifying the preview before starting…", phase="Verifying queues")
            verify_reviewed_checkout(ROOT, sha)
            current_rows, sources = preview_for_platforms(ROOT, commit_time, changes, generation_route, **platform_options)
            if prepare_only:
                selected_paths = selected["local"]
                rows = [row for row in rows if row["source_file"] in selected_paths]
                current_rows = [row for row in current_rows if row["source_file"] in selected_paths]
            if current_rows != rows:
                raise RuntimeError("Queues or local progress changed since preview. Check queues again.")
            if any(selected.values()):
                if not prepare_only and not cdp and (selected.get("local") or upload_platform == "dreamstime"):
                    cdp = "http://127.0.0.1:9222"
                if cdp and not prepare_only:
                    connected = cdp_connected(cdp)
                    log("Edge CDP is reachable" if connected else "Edge is closed or unreachable; will try to start it for upload",
                        browser="Connected" if connected else "Disconnected")
                elif selected.get("cloud"):
                    log("Adobe will use the persistent browser profile at the upload stage", browser="Profile mode")
                report = run_lanes(ROOT, sha, commit_time, run_dir, should_stop=stop.exists, emit=emit,
                                   cdp=cdp, profile=profile, stop_file=stop, image_model=image_model,
                                   metadata_model=metadata_model, metadata_provider=metadata_provider,
                                   metadata_chain=metadata_chain, temperature=temperature,
                                   top_p=top_p, max_images=max_images, max_workers=max_workers,
                                   sources=sources, route=generation_route, selected_by_lane=selected,
                                   text_encoder=text_encoder, image_quant=image_quant,
                                   image_thinking_level=image_thinking_level, gflow_pacing=gflow_pacing,
                                   gflow_fallback=gflow_fallback, gflow_profiles=gflow_profiles,
                                   gflow_browser_visibility=gflow_browser_visibility,
                                   gflow_browser_engine=gflow_browser_engine,
                                   gflow_transport=gflow_transport,
                                   gflow_reuse_project=gflow_reuse_project,
                                   **({"prepare_only": True} if prepare_only else {}),
                                   **platform_options)
            else:
                report = {"status": "NO_WORK", "git_commit": sha, "upload_platform": upload_platform,
                          "last_error": "All selected queues are already uploaded."}
            from stock_pipeline.batch_manager import write_report
            write_report({**report, "log_path": str(run_dir / "activity.log")}, run_dir)
            if confirmed_selection and not prepare_only:
                if report["status"] in FAILED_RUN_STATUSES:
                    save_failed_selection(ROOT, upload_platform, confirmed_selection, status=report["status"])
                elif report["status"] in {"COMPLETE", "NO_WORK"}:
                    clear_failed_selection(ROOT)
            log(report["status"].replace("_", " ").title(), report=report)
        return 0 if report["status"] in FINISHED_TASK_STATUSES | {"STOPPED"} else 1
    except Exception as exc:
        if confirmed_selection and not prepare_only:
            save_failed_selection(ROOT, upload_platform, confirmed_selection, status="FAILED")
        error = redact(exc)
        if isinstance(exc, ModuleNotFoundError):
            error += f" — install the dependencies in {ROOT / '.venv'} from requirements.txt"
        report = {"status": "FAILED", "git_commit": sha, "last_error": error, "queues": [],
                  "elapsed_seconds": round(time.monotonic() - started, 2),
                  "log_path": str(run_dir / "activity.log")}
        (run_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (run_dir / "report.md").write_text(f"# Batch Manager\n\nStatus: FAILED\n\n{error}\n", encoding="utf-8")
        github = "Not used" if local_queue is not None or recovery_mode is not None else "Connected" if sha else "Disconnected"
        log(error, phase="Error", github=github, report=report)
        return 1


class Desktop:
    def __init__(self, window):
        import tkinter as tk
        from tkinter import ttk

        self.window, self.tk = window, tk
        self.events = queue.Queue()
        self.active = False
        self.pushing = False
        self.scanning_cli_models = False
        self.closing = False
        self.run_dir = None
        self.preview_window = None
        self.verification_window = None
        self.log_window = None
        self.gallery = None
        self.log_text = None
        self.log_lines = deque(maxlen=2500)
        self.model_calls = []
        self.model_calls_window = None
        self.progress_panels = {}
        self.lane_overviews = {}
        self.lane_totals = {}
        self.local_run = False
        self.recovery_run = False
        self.recovery_title = ""
        self.worker_input = None
        self.pending_preselect_queue = None
        self.active_run_selection = None
        self.active_run_status = None
        self.run_settings = None
        self.run_commit_time = None
        self.tasks = deque()
        self.running_task = None
        self.follow_manual_run = False
        self.task_draft = None
        self.task_preview_window = None
        self.task_queue_window = None
        self.task_queue_status = ""
        self.last_failed_selection = load_failed_selection(ROOT)
        self.planner_tab = None
        self.video_tab = None
        self.stats_tab = None
        self.cron_tab = None
        self.offline_test = tk.BooleanVar(value=True)
        self.local_test = tk.BooleanVar(value=False)
        self.prepare_local = tk.BooleanVar(value=False)
        self.generation_route = tk.StringVar(value="Cloud")
        self.upload_platform = tk.StringVar(value="Adobe Stock")
        self.text_encoder = tk.StringVar(value="Q4")
        self.local_image_quant = tk.StringVar(value="Q4")
        self.image_model = tk.StringVar(value="Nano Banana 3")
        self.cloud_image_model = self.image_model.get()
        self.image_thinking_level = tk.StringVar(value="Default")
        initial_profiles = load_gflow_profiles_pref(ROOT)
        initial_fallback = load_gflow_fallback_pref(ROOT)
        if initial_profiles and not (ROOT / GFLOW_FALLBACK_PREF_FILE).is_file():
            initial_fallback = GFLOW_FALLBACK_LOCAL
        self.gflow_fallback = tk.StringVar(value=GFLOW_FALLBACK_LABELS[initial_fallback])
        self.gflow_profiles_var = tk.StringVar(value=", ".join(initial_profiles))
        initial_safety = load_gflow_safety_pref(ROOT)
        self.gflow_browser_visibility = tk.StringVar(
            value=GFLOW_VISIBILITY_LABELS[initial_safety["browser_visibility"]]
        )
        self.gflow_browser_engine = tk.StringVar(
            value=GFLOW_ENGINE_LABELS[initial_safety["browser_engine"]]
        )
        self.gflow_transport = tk.StringVar(
            value=GFLOW_TRANSPORT_LABELS[initial_safety["transport"]]
        )
        self.gflow_reuse_project = tk.BooleanVar(value=bool(initial_safety["reuse_project"]))
        self.gflow_patchright_installed = detect_gflow_patchright()
        self.gflow_profile_states: list[dict] = []
        self.gflow_profile_pills: dict[str, dict] = {}
        self.gflow_rotation_deadline: float | None = None
        self.detecting_gflow_profiles = False
        self._last_profile_tick = 0.0
        sw_min, sw_max = load_gflow_profile_switch_pref(ROOT)
        initial_pacing = replace(
            GFlowPacing(),
            profile_switch_min_minutes=sw_min,
            profile_switch_max_minutes=sw_max,
        )
        self.gflow_values = tuple(tk.StringVar(value=str(value)) for value in astuple(initial_pacing))
        self.metadata_chain_cfg = load_metadata_chain_config(ROOT)
        self.metadata_auto_label = format_auto_chain_dropdown_label(active_metadata_chain_ids(self.metadata_chain_cfg))
        self.metadata_model = tk.StringVar(value=self.metadata_auto_label)
        self.temperature = tk.StringVar(value="1.0")
        self.top_p = tk.StringVar(value="0.95")
        self.max_images = tk.StringVar()
        self.max_workers = tk.StringVar(value="1")
        self.endpoint = tk.StringVar(value=os.environ.get("ADOBE_CDP", "http://127.0.0.1:9222"))
        self.git_status = tk.StringVar(value="Not checked")
        self.browser_status = tk.StringVar(value="Not checked")
        self.commit = tk.StringVar(value="—")
        self.commit_sha = ""
        self.commit_on_github = False
        self.stage = tk.StringVar(value="Ready")
        self.current = tk.StringVar(value="No active queue")
        self.count = tk.StringVar(value="0 / 0 assets prepared")
        self.metrics = {key: tk.StringVar(value="—") for key in ("total", "pending", "generated", "uploaded", "failed")}
        window.title(TITLE)
        if sys.platform == "darwin":
            height = max(540, window.winfo_screenheight() - 100)
            window.minsize(840, min(810, height))
            window.geometry(f"1040x{min(920, height)}")
            menu = tk.Menu(window)
            setup = tk.Menu(menu, tearoff=False)
            setup.add_command(label="Sign in to Google Flow…", command=self.sign_in_to_gflow)
            setup.add_command(label="Sign in to Adobe Stock…", command=self.sign_in_to_adobe)
            menu.add_cascade(label="Setup", menu=setup)
            window.configure(menu=menu)
        else:
            window.minsize(840, 810)
            window.geometry("1040x920")
        window.configure(bg="#edf0f3")
        window.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(window)
        style.theme_use("clam")
        style.configure("TFrame", background="#edf0f3")
        style.configure("Card.TFrame", background="#ffffff")
        style.configure("TLabel", background="#edf0f3", foreground="#162230", font=("Segoe UI", 10))
        style.configure("Link.TLabel", foreground="#194f70", font=("Segoe UI", 10, "underline"))
        style.configure("Card.TLabel", background="#ffffff")
        style.configure("Card.TCheckbutton", background="#ffffff")
        style.configure("Card.TRadiobutton", background="#ffffff")
        style.configure("Hero.TLabel", font=("Segoe UI Semibold", 22))
        style.configure("Stage.TLabel", background="#ffffff", font=("Segoe UI Semibold", 15))
        style.configure("AssetTitle.TLabel", background="#ffffff", font=("Segoe UI Semibold", 11))
        style.configure("Metric.TLabel", background="#ffffff", font=("Segoe UI Semibold", 22))
        style.configure("TButton", font=("Segoe UI", 10), padding=(13, 7))
        style.configure("Start.TButton", background="#194f70", foreground="#ffffff",
                        font=("Segoe UI Semibold", 11), padding=(20, 9), borderwidth=0)
        style.map("Start.TButton", background=[("disabled", "#a4b3bd"), ("active", "#246489")],
                  foreground=[("disabled", "#ffffff")])
        style.configure("Horizontal.TProgressbar", troughcolor="#e3ebef", background="#217b7d")
        style.configure("TNotebook", background="#edf0f3")
        style.configure("TNotebook.Tab", padding=(14, 6), font=("Segoe UI Semibold", 10))

        shell = ttk.Frame(window, padding=(18, 6))
        shell.pack(fill="both", expand=True)
        ttk.Label(shell, text=TITLE, style="Hero.TLabel").pack(anchor="w", pady=(0, 3))
        self.main_tabs = ttk.Notebook(shell)
        self.main_tabs.pack(fill="both", expand=True)

        self.planner_frame = ttk.Frame(self.main_tabs, padding=(4, 4))
        self.batch_frame = ttk.Frame(self.main_tabs, padding=(6, 4))
        self.video_frame = ttk.Frame(self.main_tabs, padding=(4, 4))
        self.stats_frame = ttk.Frame(self.main_tabs, padding=(4, 4))
        self.cron_frame = ttk.Frame(self.main_tabs, padding=(4, 4))
        self.main_tabs.add(self.planner_frame, text="主题调研与提示词")
        self.main_tabs.add(self.batch_frame, text="批量生图与上传")
        self.main_tabs.add(self.video_frame, text="批量视频生成与上传 (gflow)")
        self.main_tabs.add(self.stats_frame, text="统计与失败重跑")
        self.main_tabs.add(self.cron_frame, text="定时任务 (Cron)")
        if sys.platform == "darwin":
            self.main_tabs.select(self.batch_frame)

        from stock_pipeline.manager_planner import PlannerTab
        from stock_pipeline.manager_video import VideoManagerTab
        self.planner_tab = PlannerTab(
            self.planner_frame,
            ROOT,
            on_queue_ready=self.handoff_planned_queue,
            on_video_queue_ready=self.handoff_planned_video_queue,
            on_log=self.append,
            on_cli_models_updated=self.on_cli_models_scanned,
        )
        self.video_tab = VideoManagerTab(
            self.video_frame,
            ROOT,
            on_log=self.append,
            on_metadata_chain_changed=self.refresh_metadata_chain_ui,
            on_models_scanned=self.on_cli_models_scanned,
        )
        self.batch_canvas = tk.Canvas(self.batch_frame, bg="#edf0f3", highlightthickness=0, borderwidth=0)
        self.batch_vscroll = ttk.Scrollbar(self.batch_frame, orient="vertical", command=self.batch_canvas.yview)
        self.batch_canvas.configure(yscrollcommand=self.batch_vscroll.set)
        self.batch_vscroll.pack(side="right", fill="y")
        self.batch_canvas.pack(side="left", fill="both", expand=True)
        container = ttk.Frame(self.batch_canvas, padding=(2, 0, 4, 2))
        self._batch_canvas_window = self.batch_canvas.create_window((0, 0), window=container, anchor="nw")
        container.bind("<Configure>", self._sync_batch_scrollregion)
        self.batch_canvas.bind("<Configure>", self._sync_batch_canvas_width)
        window.bind("<MouseWheel>", self._on_batch_mousewheel, add="+")
        window.bind("<Button-4>", self._on_batch_mousewheel, add="+")
        window.bind("<Button-5>", self._on_batch_mousewheel, add="+")

        links = ttk.Frame(container)
        links.pack(fill="x", pady=(0, 3))
        for label, var in (("GitHub", self.git_status), ("Adobe Browser", self.browser_status)):
            ttk.Label(links, text=label + ":").pack(side="left", padx=(0, 4))
            ttk.Label(links, textvariable=var).pack(side="left", padx=(0, 18))
        ttk.Label(links, text="Commit:").pack(side="left", padx=(0, 4))
        self.commit_link = ttk.Label(links, textvariable=self.commit)
        self.commit_link.pack(side="left")
        self.commit_link.bind("<Button-1>", lambda _event: self.open_commit())
        self.commit_link.bind("<Return>", lambda _event: self.open_commit())
        self.push_button = ttk.Button(links, text="Push to main", command=self.push_code)
        self.push_button.pack(side="right")
        self.scan_cli_models_button = ttk.Button(links, text="扫描 CLI 模型", command=self.scan_cli_models)
        self.scan_cli_models_button.pack(side="right", padx=(0, 8))
        stats = ttk.Frame(container)
        stats.pack(fill="x", pady=(0, 3))
        for index, key in enumerate(self.metrics):
            stats.columnconfigure(index, weight=1, uniform="stats")
            tile = ttk.Frame(stats, style="Card.TFrame", padding=(12, 2))
            tile.grid(row=0, column=index, sticky="nsew", padx=(0, 8 if index < 4 else 0))
            ttk.Label(tile, text=key.title(), style="Card.TLabel").pack(anchor="w")
            ttk.Label(tile, textvariable=self.metrics[key], style="Metric.TLabel").pack(anchor="w")

        progress = ttk.Frame(container, style="Card.TFrame", padding=(14, 4))
        progress.pack(fill="x", pady=(0, 3))
        progress_header = ttk.Frame(progress, style="Card.TFrame")
        progress_header.pack(fill="x")
        ttk.Label(progress_header, textvariable=self.stage, style="Stage.TLabel").pack(side="left")
        ttk.Label(progress_header, textvariable=self.count, style="Card.TLabel").pack(side="right")
        ttk.Label(progress, textvariable=self.current, style="Card.TLabel", wraplength=650).pack(anchor="w", pady=(1, 2))
        self.bar = ttk.Progressbar(progress, maximum=1, value=0)
        self.bar.pack(fill="x")

        controls = ttk.Frame(container)
        controls.pack(fill="x", pady=(0, 3))
        self.start_button = ttk.Button(controls, text="Run Offline Test", command=self.start, style="Start.TButton")
        self.start_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(controls, text="Stop After Active Assets", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=(0, 8))
        self.retry_button = ttk.Button(controls, text="Retry Failed", command=self.start, state="disabled")
        self.retry_button.pack(side="left")
        ttk.Button(controls, text="Open Logs", command=lambda: self.open_path(
            self.run_dir or ROOT / "output" / "stock_manager")).pack(side="right")
        ttk.Button(controls, text="Open Output Folder", command=self.open_output_folder).pack(
            side="right", padx=(0, 8))
        settings = ttk.Frame(container)
        settings.pack(fill="x", pady=(0, 3))
        ttk.Label(settings, text="Browser CDP").pack(side="left", padx=(0, 8))
        self.endpoint_entry = ttk.Entry(settings, textvariable=self.endpoint, width=28)
        self.endpoint_entry.pack(side="left")
        self.upload_label = ttk.Label(settings, text="Upload to")
        self.upload_label.pack(side="left", padx=(16, 6))
        self.upload_picker = ttk.Combobox(settings, textvariable=self.upload_platform, values=tuple(UPLOAD_PLATFORMS),
                                          width=15, state="readonly")
        self.upload_picker.pack(side="left")
        self.task_queue_button = ttk.Button(settings, text="任务队列 (0)", command=self.show_task_queue)
        self.task_queue_button.pack(side="right")
        self.adobe_rejections_button = ttk.Button(
            settings, text=ADOBE_REJECTIONS_LABEL,
            command=lambda: self.start_recovery(ADOBE_REJECTIONS_MODE),
        )
        self.adobe_rejections_button.pack(side="right", padx=(8, 8))

        production = ttk.Frame(container)
        production.pack(fill="x", pady=(0, 5))
        self.route_label = ttk.Label(production, text="Production images")
        self.route_label.pack(side="left", padx=(0, 8))
        for route, label in (("Cloud", "Cloud"), ("Local", "Local (MiniMax)"), ("Both", "Both")):
            ttk.Radiobutton(production, text=label, value=route, variable=self.generation_route,
                            command=self.refresh_route).pack(side="left", padx=(0, 12))
        self.prepare_local_check = ttk.Checkbutton(
            production, text="Prepare only · upload later", variable=self.prepare_local,
        )
        self.prepare_local_check.pack(side="left", padx=(0, 12))
        self.both_local_model = ttk.Frame(production)
        ttk.Label(self.both_local_model, text="Local model").pack(side="left", padx=(0, 6))
        self.local_model_picker = ttk.Combobox(self.both_local_model, textvariable=self.local_image_quant,
                                               state="readonly", width=5)
        self.local_model_picker.pack(side="left")
        self.local_model_picker.bind("<<ComboboxSelected>>", lambda _event: self.reset_asset_cards())

        options = ttk.Frame(container)
        options.pack(fill="x", pady=(0, 3))
        self.image_model_label = ttk.Label(options, text="Image model")
        self.image_model_label.pack(side="left", padx=(0, 8))
        self.model_picker = ttk.Combobox(options, values=tuple(IMAGE_MODELS),
                                         textvariable=self.image_model, state="readonly", width=19)
        self.model_picker.pack(side="left", padx=(0, 16))
        ttk.Label(options, text="Metadata").pack(side="left", padx=(0, 6))
        self.metadata_picker = ttk.Combobox(options, values=self._metadata_dropdown_values(),
                                            textvariable=self.metadata_model, width=32)
        self.metadata_picker.pack(side="left", padx=(0, 6))
        self.metadata_order_button = ttk.Button(
            options, text="调整顺序…", padding=(8, 4), command=self.open_metadata_order_dialog
        )
        self.metadata_order_button.pack(side="left", padx=(0, 14))
        ttk.Label(options, text="Parallel assets").pack(side="left", padx=(0, 8))
        self.worker_picker = ttk.Combobox(options, values=("1", "2", "3"), textvariable=self.max_workers,
                                          width=3, state="readonly")
        self.worker_picker.pack(side="left")
        sampling = ttk.Frame(container)
        sampling.pack(fill="x", pady=(0, 3))
        self.generation_entries = []
        for label, value in (("Temperature", self.temperature), ("Top-p", self.top_p),
                             ("Max new images", self.max_images)):
            ttk.Label(sampling, text=label).pack(side="left", padx=(0, 6))
            entry = ttk.Entry(sampling, textvariable=value, width=7)
            entry.pack(side="left", padx=(0, 14))
            self.generation_entries.append(entry)
        self.image_limit_hint = ttk.Label(sampling, text="Blank = unlimited")
        self.image_limit_hint.pack(side="left")
        model_settings = ttk.Frame(container)
        model_settings.pack(fill="x", pady=(0, 3))
        ttk.Label(model_settings, text="Thinking level").pack(side="left", padx=(0, 6))
        self.thinking_picker = ttk.Combobox(model_settings, textvariable=self.image_thinking_level,
                                            width=10, state="readonly")
        self.thinking_picker.pack(side="left")
        encoder_settings = ttk.Frame(model_settings)
        encoder_settings.pack(side="left", padx=(16, 0))
        ttk.Label(encoder_settings, text="Local text encoder").pack(side="left", padx=(0, 6))
        self.text_encoder_picker = ttk.Combobox(encoder_settings, textvariable=self.text_encoder,
                                                values=("Q2", "Q4"), width=4, state="readonly")
        self.text_encoder_picker.pack(side="left")
        self.text_encoder_picker.state(["disabled"])
        self.gflow_fallback_box = ttk.Frame(model_settings)
        self.gflow_fallback_box.pack(side="left", padx=(16, 0))
        ttk.Label(self.gflow_fallback_box, text="gflow 异常回退").pack(side="left", padx=(0, 6))
        self.gflow_fallback_picker = ttk.Combobox(
            self.gflow_fallback_box,
            textvariable=self.gflow_fallback,
            values=tuple(GFLOW_FALLBACK_OPTIONS),
            width=28,
            state="readonly",
        )
        self.gflow_fallback_picker.pack(side="left")
        self.gflow_fallback_picker.bind("<<ComboboxSelected>>", self.choose_gflow_fallback)
        self.gflow_entries = []
        for labels, values, hint in (
            (("gflow pre-upscale (s)", "to", "Pause every", "images for (min)", "to"),
             self.gflow_values[:5], "0 images disables batch pause"),
            (("gflow 403 pause (min)", "to", "单号间隔冷却 (min)", "to"),
             self.gflow_values[5:9], "0 = 不等待（仅冷却刚出图账号）"),
        ):
            pacing_row = ttk.Frame(container)
            pacing_row.pack(fill="x", pady=(0, 3))
            for idx, (label, value) in enumerate(zip(labels, values)):
                left_pad = 10 if label.startswith("单号") else 0
                ttk.Label(pacing_row, text=label).pack(side="left", padx=(left_pad, 6))
                entry = ttk.Entry(pacing_row, textvariable=value, width=5)
                entry.pack(side="left", padx=(0, 8))
                self.gflow_entries.append(entry)
            if hint:
                ttk.Label(pacing_row, text=hint, foreground="#536879").pack(side="left")
        for entry in self.gflow_entries[7:9]:
            entry.bind("<FocusOut>", self.save_gflow_profile_switch_input)
            entry.bind("<Return>", self.save_gflow_profile_switch_input)

        # Multi-profile gflow configuration & live health/403 status card
        self.gflow_profiles_card = tk.Frame(
            container, bg="#ffffff", highlightbackground="#dde5ec", highlightthickness=1
        )
        self.gflow_profiles_card.pack(fill="x", pady=(0, 3))
        tk.Frame(self.gflow_profiles_card, bg="#0284c7", height=2).pack(fill="x")
        gflow_card_body = ttk.Frame(self.gflow_profiles_card, style="Card.TFrame", padding=(10, 3))
        gflow_card_body.pack(fill="x")
        gflow_top = ttk.Frame(gflow_card_body, style="Card.TFrame")
        gflow_top.pack(fill="x")
        ttk.Label(
            gflow_top, text="gflow Profiles", style="Card.TLabel", font=("Segoe UI Semibold", 9)
        ).pack(side="left", padx=(0, 8))
        self.gflow_profiles_entry = ttk.Entry(gflow_top, textvariable=self.gflow_profiles_var, width=38)
        self.gflow_profiles_entry.pack(side="left", padx=(0, 6))
        self.gflow_profiles_entry.bind("<FocusOut>", self.save_gflow_profiles_input)
        self.gflow_profiles_entry.bind("<Return>", self.save_gflow_profiles_input)
        self.gflow_detect_button = ttk.Button(
            gflow_top, text="读取本机", padding=(8, 2), command=self.detect_gflow_profiles
        )
        self.gflow_detect_button.pack(side="left", padx=(0, 10))
        self.gflow_pool_summary = tk.Label(
            gflow_top,
            text="",
            bg="#ffffff",
            fg="#536879",
            font=("Segoe UI", 9),
            anchor="e",
        )
        self.gflow_pool_summary.pack(side="right")

        gflow_safety_row = ttk.Frame(gflow_card_body, style="Card.TFrame")
        gflow_safety_row.pack(fill="x", pady=(3, 0))
        ttk.Label(
            gflow_safety_row, text="抗风控", style="Card.TLabel", font=("Segoe UI Semibold", 9), foreground="#0369a1"
        ).pack(side="left", padx=(0, 6))
        ttk.Label(gflow_safety_row, text="浏览器", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.gflow_visibility_picker = ttk.Combobox(
            gflow_safety_row,
            textvariable=self.gflow_browser_visibility,
            values=tuple(GFLOW_VISIBILITY_OPTIONS),
            width=14,
            state="readonly",
        )
        self.gflow_visibility_picker.pack(side="left", padx=(0, 7))
        self.gflow_visibility_picker.bind("<<ComboboxSelected>>", self.save_gflow_safety_input)
        ttk.Label(gflow_safety_row, text="引擎", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.gflow_engine_picker = ttk.Combobox(
            gflow_safety_row,
            textvariable=self.gflow_browser_engine,
            values=tuple(GFLOW_ENGINE_OPTIONS),
            width=15,
            state="readonly",
        )
        self.gflow_engine_picker.pack(side="left", padx=(0, 7))
        self.gflow_engine_picker.bind("<<ComboboxSelected>>", self.save_gflow_safety_input)
        ttk.Label(gflow_safety_row, text="传输", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.gflow_transport_picker = ttk.Combobox(
            gflow_safety_row,
            textvariable=self.gflow_transport,
            values=tuple(GFLOW_TRANSPORT_OPTIONS),
            width=12,
            state="readonly",
        )
        self.gflow_transport_picker.pack(side="left", padx=(0, 7))
        self.gflow_transport_picker.bind("<<ComboboxSelected>>", self.save_gflow_safety_input)
        self.gflow_reuse_project_check = ttk.Checkbutton(
            gflow_safety_row,
            text="复用固定 Project",
            variable=self.gflow_reuse_project,
            style="Card.TCheckbutton",
            command=self.save_gflow_safety_input,
        )
        self.gflow_reuse_project_check.pack(side="left", padx=(0, 6))
        self.gflow_patchright_badge = tk.Label(
            gflow_safety_row,
            text="",
            bg="#ffffff",
            fg="#536879",
            font=("Segoe UI", 9),
            anchor="e",
        )
        self.gflow_patchright_badge.pack(side="right")
        self._refresh_gflow_patchright_badge()

        self.gflow_profile_pills_frame = tk.Frame(gflow_card_body, bg="#ffffff")
        self.gflow_profile_pills_frame.pack(fill="x", pady=(3, 0))
        self.gflow_profiles_var.trace_add("write", self._on_gflow_profiles_edited)
        self._reset_gflow_profile_status()

        self.model_picker.bind("<<ComboboxSelected>>", self.choose_image_model)
        modes = ttk.Frame(container)
        modes.pack(fill="x", pady=(0, 3))
        self.test_check = ttk.Checkbutton(modes, text="Offline test (simulation)", variable=self.offline_test,
                                         command=lambda: self.select_test_mode(self.offline_test, self.local_test))
        self.test_check.pack(side="left", padx=(0, 16))
        self.local_check = ttk.Checkbutton(modes, text="Local Image Test (MiniMax H3)", variable=self.local_test,
                                          command=lambda: self.select_test_mode(self.local_test, self.offline_test))
        self.local_check.pack(side="left")
        self.progress_tabs = ttk.Notebook(container)
        self.progress_tabs.pack(fill="x", pady=(0, 3))
        self.reset_asset_cards()
        self.max_workers.trace_add("write", lambda *_args: self.reset_asset_cards())
        log_controls = ttk.Frame(container)
        log_controls.pack(fill="x")
        ttk.Button(log_controls, text="Show Activity Log", command=self.show_activity_log).pack(side="left")
        ttk.Button(log_controls, text="Generated Images", command=self.show_generated_images).pack(side="left", padx=8)
        self.model_calls_button = ttk.Button(log_controls, text="Model Calls", command=self.show_model_calls,
                                             state="disabled")
        self.model_calls_button.pack(side="left")
        ttk.Button(log_controls, text="Open ChatGPT + Copy Error Log",
                   command=self.open_error_in_chatgpt).pack(side="right")

        from stock_pipeline.manager_cron_tab import CronSchedulerTab
        from stock_pipeline.manager_stats_tab import StatsRecoveryTab

        self.stats_tab = StatsRecoveryTab(
            self.stats_frame,
            ROOT,
            on_recover=self.start_recovery,
            get_upload_platform=lambda: UPLOAD_PLATFORMS[self.upload_platform.get()],
            is_busy=lambda: self.active or self.pushing or bool(self.task_draft),
        )
        self.cron_tab = CronSchedulerTab(
            self.cron_frame,
            ROOT,
            on_log=self.append,
        )
        self.main_tabs.bind("<<NotebookTabChanged>>", self._on_main_tab_changed)
        self.upload_picker.bind("<<ComboboxSelected>>", lambda _event: self.stats_tab.refresh())

        self.refresh_generation_entries()
        window.after(75, self.poll)

    def _sync_batch_scrollregion(self, _event=None):
        if getattr(self, "batch_canvas", None) is not None and self.batch_canvas.winfo_exists():
            self.batch_canvas.configure(scrollregion=self.batch_canvas.bbox("all"))

    def _sync_batch_canvas_width(self, event):
        if getattr(self, "batch_canvas", None) is not None and self.batch_canvas.winfo_exists():
            self.batch_canvas.itemconfigure(self._batch_canvas_window, width=event.width)

    def _on_batch_mousewheel(self, event):
        canvas = getattr(self, "batch_canvas", None)
        if canvas is None or not canvas.winfo_exists() or not canvas.winfo_ismapped():
            return
        widget_path = str(event.widget)
        canvas_path = str(canvas)
        if widget_path != canvas_path and not widget_path.startswith(canvas_path + "."):
            return
        bbox = canvas.bbox("all")
        if not bbox or bbox[3] <= canvas.winfo_height():
            return
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        elif abs(getattr(event, "delta", 0)) >= 120:
            delta = -int(event.delta / 120)
        else:
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
        canvas.yview_scroll(delta, "units")

    def _on_main_tab_changed(self, _event=None):
        selected = self.main_tabs.select()
        if self.stats_tab is not None and selected == str(self.stats_frame):
            self.stats_tab.refresh()
        elif self.cron_tab is not None and selected == str(self.cron_frame):
            self.cron_tab.refresh()

    def reset_asset_cards(self, settings=None):
        from stock_pipeline.manager_progress import ProgressPanel

        if self.active and settings is None:
            return
        for tab in self.progress_tabs.tabs():
            self.progress_tabs.forget(tab)
        for child in self.progress_tabs.winfo_children():
            child.destroy()
        self.progress_panels = {}
        from tkinter import ttk
        if getattr(self, "recovery_run", False):
            frame = ttk.Frame(self.progress_tabs)
            self.progress_tabs.add(frame, text=getattr(self, "recovery_title", "") or "Recovery")
            workers = settings.max_workers if settings else int(self.max_workers.get())
            self.progress_panels["cloud"] = ProgressPanel(
                frame, workers, ASSET_STAGES, UPLOAD_STAGES, FINISHED_ASSET_STAGES
            )
            return
        route = settings.route if settings else self.generation_route.get().lower()
        quant = settings.image_quant if settings else self.local_image_quant.get()
        workers = settings.max_workers if settings else int(self.max_workers.get())
        local_test = settings.local_test if settings else self.local_test.get()
        lanes = ("cloud", "local") if route == "both" and not local_test else ("local" if local_test else route,)
        for lane in lanes:
            frame = ttk.Frame(self.progress_tabs)
            title = f"Local · MiniMax H3 Image {quant}" if lane == "local" else lane.title()
            self.progress_tabs.add(frame, text=title)
            count = 1 if lane == "local" else workers
            self.progress_panels[lane] = ProgressPanel(frame, count, ASSET_STAGES, UPLOAD_STAGES, FINISHED_ASSET_STAGES)

    def show_generated_images(self):
        from stock_pipeline.manager_gallery import ImageGallery

        if self.gallery is None or not self.gallery.window.winfo_exists():
            self.gallery = ImageGallery(self.window, ROOT)
        else:
            self.gallery.refresh()
            self.gallery.window.lift()

    def show_model_calls(self):
        from tkinter import ttk

        if self.model_calls_window is not None and self.model_calls_window.winfo_exists():
            self.model_calls_window.lift()
            return
        dialog = self.model_calls_window = self.tk.Toplevel(self.window)
        dialog.title("Model Calls")
        dialog.geometry("960x320")
        dialog.minsize(750, 230)
        dialog.transient(self.window)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        panel = ttk.Frame(dialog, padding=12)
        panel.pack(fill="both", expand=True)
        if not self.model_calls:
            ttk.Label(panel, text="This run made no model calls.").pack(anchor="w")
            return

        operations = {"image_generation": "Image generation", "image_upscale": "Image upscale",
                      "metadata_generation": "Metadata"}
        providers = {"vertex": "Vertex AI", "gflow": "gflow", "nim": "NIM", "local": "Local",
                     "codex_cli": "Codex CLI", "agy_cli": "AGY CLI", "auto_chain": "Auto Chain",
                     "gemini-developer": "Gemini API", "openrouter": "OpenRouter"}
        ttk.Label(panel, text="Each retry counts separately. Reused files count as zero.").pack(anchor="w", pady=(0, 8))
        columns = [("step", "Step", 143), ("source", "Source", 108), ("model", "Model", 410),
                   ("calls", "Calls", 65), ("succeeded", "Succeeded", 90), ("failed", "Failed", 65)]
        if any(row.get("cancelled") for row in self.model_calls):
            columns.append(("cancelled", "Cancelled", 85))
        table = ttk.Treeview(panel, show="headings", columns=[name for name, _, _ in columns], selectmode="none")
        scroll = ttk.Scrollbar(panel, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        table.pack(fill="both", expand=True)
        for column, label, width in columns:
            table.heading(column, text=label)
            table.column(column, width=width, stretch=column == "model",
                         anchor="w" if column in {"step", "source", "model"} else "e")
        for row in self.model_calls:
            operation, provider = row["operation"], row["provider"]
            table.insert("", "end", values=(operations.get(operation, operation), providers.get(provider, provider),
                                            *(row.get(name, "—") for name, _, _ in columns[2:])))

    def show_activity_log(self):
        from tkinter import ttk

        if self.log_window is not None:
            self.log_window.lift()
            self.log_window.focus_set()
            return
        self.log_window = self.tk.Toplevel(self.window)
        self.log_window.title("Activity Log")
        self.log_window.geometry("940x440")
        self.log_window.protocol("WM_DELETE_WINDOW", self.close_activity_log)
        self.log_window.bind("<Escape>", lambda _event: self.close_activity_log())
        logs = ttk.Frame(self.log_window, padding=12)
        logs.pack(fill="both", expand=True)
        self.log_text = self.tk.Text(logs, wrap="word", background="#142331", foreground="#e6eff4",
                                     font=("Consolas", 10), relief="flat", padx=10, pady=8)
        scroll = ttk.Scrollbar(logs, command=self.log_text.yview)
        scroll.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_text.insert("end", "".join(self.log_lines))
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def close_activity_log(self):
        self.log_window.destroy()
        self.log_window = self.log_text = None

    def can_append_task(self):
        return (self.active and not self.closing and self.active_run_selection is not None
                and self.run_commit_time is not None and not (self.run_dir / "stop.request").exists())

    def refresh_start_button(self):
        test_label = "Run Offline Test" if self.offline_test.get() else "Check Queues"
        text = "Run Local Image Test" if self.local_test.get() else test_label
        appending = self.can_append_task()
        if appending:
            text = "追加任务"
        enabled = (not (self.pushing or self.closing or self.task_draft) and (appending or not self.active))
        self.start_button.configure(text=text, state="normal" if enabled else "disabled")
        if button := getattr(self, "adobe_rejections_button", None):
            button.configure(state="normal" if enabled and not self.active else "disabled")
        self.image_limit_hint.configure(text="Blank = 1 in local test" if self.local_test.get() else "Blank = unlimited")
        if self.running_task or self.follow_manual_run:
            stop_text = "Pause Run Queue"
        elif self.local_test.get():
            stop_text = "Stop Local Test"
        else:
            route = self.run_settings.route if self.active else self.generation_route.get().lower()
            stop_text = "Stop Production" if route != "cloud" else "Stop After Active Assets"
        self.stop_button.configure(text=stop_text)

    def refresh_route(self):
        self.refresh_start_button()
        self.refresh_generation_entries()
        self.reset_asset_cards()

    def select_test_mode(self, selected, other):
        if selected.get():
            other.set(False)
        self.refresh_start_button()
        self.refresh_generation_entries()
        self.reset_asset_cards()

    def open_output_folder(self):
        if self.local_run:
            results = self.run_dir / "local_images"
            self.open_path(results if results.is_dir() else self.run_dir)
        else:
            self.open_path(ROOT / "output")

    def set_commit(self, sha="", on_github=False):
        self.commit_sha = sha if re.fullmatch(r"[0-9a-f]{40}", sha) else ""
        self.commit_on_github = on_github
        if self.commit_sha:
            self.commit.set(self.commit_sha[:12] + ("" if on_github else " (local)"))
            self.commit_link.configure(style="Link.TLabel", cursor="hand2", takefocus=True)
        else:
            self.commit.set("—")
            self.commit_link.configure(style="TLabel", cursor="", takefocus=False)

    def open_commit(self):
        if not self.commit_sha:
            return
        try:
            if self.commit_on_github:
                open_desktop_target(GITHUB_COMMIT_PREFIX + self.commit_sha)
                return
            result = subprocess.run(
                ["git", "show", "--no-ext-diff", "--no-color", self.commit_sha, "--"], cwd=ROOT,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode:
                raise RuntimeError("Git could not read this local commit.")
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            self.append(f"Could not open commit: {exc}")
            return
        from tkinter import ttk
        dialog = self.tk.Toplevel(self.window)
        dialog.title(f"Local commit {self.commit_sha[:12]}")
        dialog.geometry("1000x660")
        diff = self.tk.Text(dialog, wrap="word", font=("Consolas", 10), padx=12, pady=12)
        scrollbar = ttk.Scrollbar(dialog, command=diff.yview)
        scrollbar.pack(side="right", fill="y")
        diff.configure(yscrollcommand=scrollbar.set)
        diff.pack(side="left", fill="both", expand=True)
        diff.insert("1.0", result.stdout)
        diff.configure(state="disabled")

    def push_code(self):
        if self.active or self.pushing or self.closing or self.task_draft:
            return
        self.pushing = True
        self.refresh_task_queue()
        retry_enabled = self.retry_button.instate(["!disabled"])
        self.start_button.state(["disabled"])
        self.retry_button.state(["disabled"])
        if self.stats_tab is not None:
            self.stats_tab.set_busy(True)
        self.push_button.configure(text="Pushing to main…", state="disabled")
        self.append("Syncing origin/main before pushing committed local changes…")

        def push():
            event = {"push_done": True, "retry_enabled": retry_enabled}
            try:
                with manager_lock(ROOT / "output" / "stock_manager" / "manager.lock"):
                    git_sync(ROOT)
                    sha = push_to_main(ROOT)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                event["message"] = f"Push failed: {exc}"
            else:
                event.update(pushed_commit=sha, message=f"origin/main is at {sha[:12]}.")
            self.events.put(event)

        threading.Thread(target=push, daemon=True).start()

    def _metadata_dropdown_values(self) -> tuple[str, ...]:
        return (self.metadata_auto_label, "Codex CLI", "AGY CLI", *METADATA_MODELS[:1], *METADATA_MODELS[3:])

    def refresh_metadata_chain_ui(self, cfg: dict | None = None):
        was_auto = self.metadata_model.get() == self.metadata_auto_label or self.metadata_model.get().startswith("Auto Chain:")
        self.metadata_chain_cfg = cfg if cfg is not None else load_metadata_chain_config(ROOT)
        self.metadata_auto_label = format_auto_chain_dropdown_label(active_metadata_chain_ids(self.metadata_chain_cfg))
        self.metadata_picker.configure(values=self._metadata_dropdown_values())
        if was_auto:
            self.metadata_model.set(self.metadata_auto_label)
        if getattr(self, "video_tab", None) is not None and hasattr(self.video_tab, "refresh_metadata_chain_ui"):
            self.video_tab.refresh_metadata_chain_ui(self.metadata_chain_cfg)

    def on_cli_models_scanned(self, scan_result: dict, *, from_self: bool = False):
        state = scan_result.get("state") if isinstance(scan_result, dict) else None
        summary_text = str(scan_result.get("summary_text") or "").strip() if isinstance(scan_result, dict) else ""
        if state is not None and getattr(self, "planner_tab", None) is not None:
            self.planner_tab.apply_cli_models_state(state, summary_text=summary_text)
        if from_self and summary_text:
            self.append(summary_text)
            self.current.set(summary_text)

    def scan_cli_models(self):
        if self.scanning_cli_models:
            return
        self.scanning_cli_models = True
        self.scan_cli_models_button.configure(text="扫描中…", state="disabled")
        self.append("Scanning local codex CLI and agy CLI for available / new models…")

        def _worker():
            try:
                res = scan_all_cli_models(ROOT)
            except Exception as exc:
                self.events.put({"cli_scan_done": True, "cli_scan_error": redactor(ROOT)(exc)})
            else:
                self.events.put({"cli_scan_done": True, "cli_scan_result": res})

        threading.Thread(target=_worker, daemon=True).start()

    def open_metadata_order_dialog(self):
        def _on_saved(saved_cfg):
            self.refresh_metadata_chain_ui(saved_cfg)
            self.metadata_model.set(self.metadata_auto_label)
            self.append(f"Updated Metadata fallback order: {self.metadata_auto_label}")

        def _on_scanned(scan_res):
            self.on_cli_models_scanned(scan_res, from_self=True)

        open_metadata_chain_dialog(self.window, ROOT, on_saved=_on_saved, on_models_scanned=_on_scanned)

    def choose_gflow_fallback(self, _event=None):
        label = self.gflow_fallback.get()
        mode = GFLOW_FALLBACK_OPTIONS.get(label, GFLOW_FALLBACK_VERTEX)
        save_gflow_fallback_pref(ROOT, mode)
        self.append(f"gflow fallback set to: {label}")
        self._update_gflow_pool_summary(time.time())

    def _maybe_default_fallback_for_profiles(self, profiles: tuple[str, ...]) -> None:
        if profiles and not (ROOT / GFLOW_FALLBACK_PREF_FILE).is_file():
            self.gflow_fallback.set(GFLOW_FALLBACK_LABELS[GFLOW_FALLBACK_LOCAL])

    def _on_gflow_profiles_edited(self, *_args):
        if self.active:
            return
        raw = self.gflow_profiles_var.get()
        try:
            profiles = parse_gflow_profiles(raw)
        except ValueError as exc:
            self.gflow_pool_summary.configure(text=str(exc), fg="#b91c1c")
            return
        self._reset_gflow_profile_status(profiles)

    def save_gflow_profiles_input(self, _event=None):
        raw = self.gflow_profiles_var.get()
        try:
            profiles = save_gflow_profiles_pref(ROOT, raw)
        except ValueError as exc:
            self.append(str(exc))
            self.gflow_pool_summary.configure(text=str(exc), fg="#b91c1c")
            return ()
        self._maybe_default_fallback_for_profiles(profiles)
        formatted = ", ".join(profiles)
        if self.gflow_profiles_var.get() != formatted:
            self.gflow_profiles_var.set(formatted)
        if not self.active:
            self._reset_gflow_profile_status(profiles)
        return profiles

    def save_gflow_profile_switch_input(self, _event=None):
        try:
            sw_min = int(self.gflow_values[7].get())
            sw_max = int(self.gflow_values[8].get())
            saved = save_gflow_profile_switch_pref(ROOT, sw_min, sw_max)
        except ValueError as exc:
            self.append(str(exc))
            self.gflow_pool_summary.configure(text=str(exc), fg="#b91c1c")
            return None
        self._update_gflow_pool_summary(time.time())
        return saved

    def _current_gflow_safety_values(self) -> dict:
        return {
            "browser_visibility": GFLOW_VISIBILITY_OPTIONS.get(
                self.gflow_browser_visibility.get(), GFLOW_VISIBILITY_AUTO
            ),
            "browser_engine": GFLOW_ENGINE_OPTIONS.get(
                self.gflow_browser_engine.get(), GFLOW_ENGINE_PATCHRIGHT
            ),
            "transport": GFLOW_TRANSPORT_OPTIONS.get(
                self.gflow_transport.get(), GFLOW_TRANSPORT_AUTO
            ),
            "reuse_project": bool(self.gflow_reuse_project.get()),
        }

    def _refresh_gflow_patchright_badge(self):
        badge = getattr(self, "gflow_patchright_badge", None)
        if badge is None or not badge.winfo_exists():
            return
        engine = GFLOW_ENGINE_OPTIONS.get(self.gflow_browser_engine.get(), GFLOW_ENGINE_PATCHRIGHT)
        if self.gflow_patchright_installed:
            badge.configure(text="● patchright 已就绪", fg="#15803d")
        elif engine == GFLOW_ENGINE_PATCHRIGHT:
            badge.configure(text="● 未装 patchright (自动降级)", fg="#b45309")
        else:
            badge.configure(text="patchright 未安装", fg="#536879")

    def save_gflow_safety_input(self, _event=None):
        values = self._current_gflow_safety_values()
        saved = save_gflow_safety_pref(ROOT, **values)
        self._refresh_gflow_patchright_badge()
        if saved["browser_engine"] == GFLOW_ENGINE_PATCHRIGHT and not self.gflow_patchright_installed:
            self.append(
                'gflow engine set to Patchright (will auto-fallback to Playwright if missing; '
                'install with `pip install "gflow-cli[patchright]"`).'
            )
        return saved

    def gflow_worker_args(self) -> list[str]:
        try:
            pacing_values = [int(value.get()) for value in self.gflow_values]
        except ValueError as exc:
            raise ValueError("Enter whole numbers for the gflow waits and image count.") from exc
        pacing = GFlowPacing(*pacing_values)
        values = tuple(map(str, astuple(pacing)))
        save_gflow_profile_switch_pref(ROOT, pacing.profile_switch_min_minutes, pacing.profile_switch_max_minutes)
        gflow_profiles = save_gflow_profiles_pref(ROOT, self.gflow_profiles_var.get())
        safety = save_gflow_safety_pref(ROOT, **self._current_gflow_safety_values())
        self._maybe_default_fallback_for_profiles(gflow_profiles)
        fallback_mode = GFLOW_FALLBACK_OPTIONS.get(self.gflow_fallback.get(), GFLOW_FALLBACK_VERTEX)
        formatted_profiles = ", ".join(gflow_profiles)
        if self.gflow_profiles_var.get() != formatted_profiles:
            self.gflow_profiles_var.set(formatted_profiles)
        args = [
            "--gflow-pacing", *values[:5],
            "--gflow-activity-pause", *values[5:7],
            "--gflow-profile-switch", *values[7:9],
            "--gflow-fallback", fallback_mode,
            "--gflow-browser-visibility", safety["browser_visibility"],
            "--gflow-browser-engine", safety["browser_engine"],
            "--gflow-transport", safety["transport"],
        ]
        if not safety["reuse_project"]:
            args.append("--gflow-no-reuse-project")
        if gflow_profiles:
            args.extend(("--gflow-profiles", ",".join(gflow_profiles)))
        return args

    def detect_gflow_profiles(self):
        if self.detecting_gflow_profiles or self.active:
            return
        self.detecting_gflow_profiles = True
        self.gflow_detect_button.configure(text="读取中…", state="disabled")
        self.append("Checking local gflow profiles via gflow auth list…")

        def _worker():
            try:
                profiles, message = discover_gflow_profiles()
                self.events.put({"gflow_profiles_detected": list(profiles), "gflow_profiles_message": message})
            except Exception as exc:
                self.events.put({"gflow_profiles_detected": [], "gflow_profiles_error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()

    def _reset_gflow_profile_status(self, profiles=None):
        self.gflow_rotation_deadline = None
        if profiles is None:
            try:
                profiles = parse_gflow_profiles(self.gflow_profiles_var.get())
            except ValueError:
                profiles = ()
        now_epoch = time.time()
        persisted = read_gflow_profile_cooldowns(ROOT / GFLOW_PROFILE_COOLDOWN_FILE, now_epoch=now_epoch)
        states: list[dict] = []
        for name in profiles:
            cd = persisted.get(name)
            if cd is not None and cd.get("until", 0.0) > now_epoch:
                remaining = max(0, int(round(float(cd["until"]) - now_epoch)))
                hits_403 = int(cd.get("hits_403") or 0)
                consecutive_403 = int(cd.get("consecutive_403") or (max(1, hits_403) if cd.get("status") == "cooldown_403" else 0))
                backoff_multiplier = int(cd.get("backoff_multiplier") or max(1, min(consecutive_403, 4)))
                states.append({
                    "name": name,
                    "status": cd.get("status", "cooldown_403"),
                    "cooldown_remaining_seconds": remaining,
                    "cooldown_until_epoch": float(cd["until"]),
                    "cooldown_duration_seconds": remaining,
                    "hits_403": hits_403,
                    "consecutive_403": consecutive_403,
                    "backoff_multiplier": backoff_multiplier,
                    "needs_probe": False,
                    "project_id": "",
                    "succeeded": 0,
                    "failed": 0,
                    "last_asset_id": "",
                    "last_stage": str(cd.get("last_stage") or "Hit 403"),
                    "last_error": str(cd.get("last_error") or ""),
                })
            else:
                states.append({
                    "name": name,
                    "status": "ready",
                    "cooldown_remaining_seconds": 0,
                    "cooldown_until_epoch": None,
                    "cooldown_duration_seconds": 0,
                    "hits_403": 0,
                    "consecutive_403": 0,
                    "backoff_multiplier": 1,
                    "needs_probe": False,
                    "project_id": "",
                    "succeeded": 0,
                    "failed": 0,
                    "last_asset_id": "",
                    "last_stage": "正常",
                    "last_error": "",
                })
        self.gflow_profile_states = states
        self._render_gflow_profile_pills()

    def update_gflow_profile_status(self, snapshots: list[dict]):
        if not isinstance(snapshots, list):
            return
        self.gflow_profile_states = [dict(item) for item in snapshots if isinstance(item, dict) and item.get("name")]
        self._render_gflow_profile_pills()

    @staticmethod
    def _format_profile_countdown(seconds: int) -> str:
        secs = max(0, int(seconds))
        hours, rest = divmod(secs, 3600)
        minutes, rem = divmod(rest, 60)
        return f"{hours}:{minutes:02d}:{rem:02d}" if hours else f"{minutes:02d}:{rem:02d}"

    def _effective_profile_view(self, state: dict, now_epoch: float) -> tuple[str, str]:
        status = str(state.get("status") or "ready")
        until_epoch = state.get("cooldown_until_epoch")
        remaining = 0
        if until_epoch is not None:
            remaining = max(0, int(round(float(until_epoch) - now_epoch)))
        elif state.get("cooldown_remaining_seconds"):
            remaining = max(0, int(state["cooldown_remaining_seconds"]))
        needs_probe = bool(state.get("needs_probe"))
        if status in {"cooldown_403", "cooldown_quota", "cooldown_error", "batch_pause", "pacing"} and until_epoch is not None and remaining <= 0:
            if status == "cooldown_403":
                needs_probe = True
            status = "ready"
        if status == "ready" and needs_probe:
            status = "probe"

        name = state.get("name", "?")
        succeeded = int(state.get("succeeded") or 0)
        hits_403 = int(state.get("hits_403") or 0)
        backoff_multiplier = max(1, int(state.get("backoff_multiplier") or 1))
        stage = str(state.get("last_stage") or "").strip()

        if status == "active":
            detail = stage or "运行中"
            if state.get("last_asset_id"):
                detail = f"{detail} · {state['last_asset_id']}"
            text = f"● {name}  {detail}"
        elif status == "cooldown_403":
            tag = f"Hit 403×{hits_403}" if hits_403 > 1 else "Hit 403"
            if backoff_multiplier > 1:
                cd = f" {self._format_profile_countdown(remaining)}" if remaining > 0 else " 冷却中"
                text = f"● {name} {tag}({backoff_multiplier}×退避){cd}"
            else:
                cd = f" · 冷却 {self._format_profile_countdown(remaining)}" if remaining > 0 else " · 冷却中"
                text = f"● {name}  {tag}{cd}"
        elif status == "cooldown_quota":
            cd = f" · {self._format_profile_countdown(remaining)}" if remaining > 0 else ""
            text = f"● {name}  配额耗尽{cd}"
        elif status == "probe":
            suffix = f" · 曾403×{hits_403}" if hits_403 > 0 else ""
            text = f"● {name}  待探针{suffix}"
        elif status == "pacing":
            cd = f" · {self._format_profile_countdown(remaining)}" if remaining > 0 else ""
            text = f"● {name}  间隔休息{cd}"
        elif status == "cooldown_error":
            cd = f" · {self._format_profile_countdown(remaining)}" if remaining > 0 else ""
            text = f"● {name}  异常冷却{cd}"
        elif status == "batch_pause":
            cd = f" · {self._format_profile_countdown(remaining)}" if remaining > 0 else ""
            text = f"● {name}  批次休息{cd}"
        else:
            suffix = f" · ✓{succeeded}" if succeeded > 0 else ""
            if hits_403 > 0:
                suffix += f" · 曾403×{hits_403}"
            text = f"● {name}  正常{suffix}"
        return status, text

    def _render_gflow_profile_pills(self):
        frame = getattr(self, "gflow_profile_pills_frame", None)
        if frame is None or not frame.winfo_exists():
            return
        for child in frame.winfo_children():
            child.destroy()
        self.gflow_profile_pills.clear()
        states = self.gflow_profile_states
        if not states:
            self.gflow_pool_summary.configure(
                text="留空 = 默认单 Profile（填 4+ 个用逗号分隔，如 p1, p2, p3, p4）",
                fg="#536879",
            )
            if frame.winfo_manager():
                frame.pack_forget()
            return
        if not frame.winfo_manager():
            frame.pack(fill="x", pady=(4, 0))
        cols = min(len(states), 4)
        for col in range(4):
            frame.columnconfigure(col, weight=1 if col < cols else 0, uniform="gflow_prof" if col < cols else "")
        now_epoch = time.time()
        for idx, state in enumerate(states):
            row_idx, col_idx = divmod(idx, 4)
            eff_status, text = self._effective_profile_view(state, now_epoch)
            theme = GFLOW_PROFILE_STATUS_THEME.get(eff_status, GFLOW_PROFILE_STATUS_THEME["ready"])
            pill = self.tk.Frame(
                frame,
                bg=theme["bg"],
                highlightbackground=theme["border"],
                highlightthickness=1,
                padx=8,
                pady=2,
            )
            pill.grid(
                row=row_idx,
                column=col_idx,
                sticky="ew",
                padx=(0, 6 if col_idx < cols - 1 else 0),
                pady=(0, 4 if (row_idx + 1) * 4 < len(states) else 0),
            )
            lbl = self.tk.Label(
                pill,
                text=text,
                bg=theme["bg"],
                fg=theme["fg"],
                font=("Segoe UI Semibold" if theme["bold"] else "Segoe UI", 9),
                anchor="w",
            )
            lbl.pack(fill="x")
            self.gflow_profile_pills[state["name"]] = {"frame": pill, "label": lbl}
        self._update_gflow_pool_summary(now_epoch)

    def _update_gflow_pool_summary(self, now_epoch: float):
        states = self.gflow_profile_states
        if not states:
            return
        total = len(states)
        healthy = 0
        probing = 0
        pacing_cd = 0
        hit_403 = 0
        quota_cd = 0
        err_cd = 0
        for state in states:
            eff_status, _ = self._effective_profile_view(state, now_epoch)
            if eff_status in {"ready", "active", "probe"}:
                healthy += 1
                if eff_status == "probe":
                    probing += 1
            elif eff_status == "pacing":
                pacing_cd += 1
            elif eff_status == "cooldown_403":
                hit_403 += 1
            elif eff_status == "cooldown_quota":
                quota_cd += 1
            elif eff_status == "cooldown_error":
                err_cd += 1
        rot_suffix = ""
        if self.gflow_rotation_deadline is not None:
            rem_rot = int(round(self.gflow_rotation_deadline - time.monotonic()))
            if rem_rot > 0:
                rot_suffix = f" · 轮转冷却 {self._format_profile_countdown(rem_rot)}"
            else:
                self.gflow_rotation_deadline = None
        if healthy == total:
            if probing > 0:
                self.gflow_pool_summary.configure(
                    text=f"● 可用 {healthy}/{total} · {probing} 个待探针{rot_suffix}",
                    fg="#0369a1" if rot_suffix else "#b45309",
                )
            else:
                self.gflow_pool_summary.configure(
                    text=f"● 可用 {healthy}/{total} · 随机轮转{rot_suffix}",
                    fg="#0369a1" if rot_suffix else "#15803d",
                )
        elif healthy > 0 or pacing_cd > 0:
            parts = [f"可用 {healthy}/{total}"]
            if pacing_cd:
                parts.append(f"{pacing_cd} 个间隔休息")
            if probing:
                parts.append(f"{probing} 个待探针")
            if hit_403:
                parts.append(f"{hit_403} 个 Hit 403")
            if quota_cd:
                parts.append(f"{quota_cd} 个配额耗尽")
            if err_cd:
                parts.append(f"{err_cd} 个异常冷却")
            color = "#0369a1" if (hit_403 == 0 and quota_cd == 0 and err_cd == 0) else "#b45309"
            self.gflow_pool_summary.configure(text="● " + " · ".join(parts) + rot_suffix, fg=color)
        else:
            fallback_label = "MiniMax 回退" if GFLOW_FALLBACK_OPTIONS.get(self.gflow_fallback.get()) == GFLOW_FALLBACK_LOCAL else "Vertex 回退"
            if hit_403 == total:
                reason = f"全部 Hit 403（{fallback_label}）"
            elif quota_cd == total:
                reason = f"全部配额耗尽（{fallback_label}）"
            else:
                reason = f"全部冷却中（{fallback_label}）"
            self.gflow_pool_summary.configure(text=f"● 可用 0/{total} · {reason}", fg="#b91c1c")

    def _tick_gflow_profile_pills(self):
        if not getattr(self, "gflow_profile_states", None) or not self.gflow_profile_pills:
            return
        now_mono = time.monotonic()
        if now_mono - self._last_profile_tick < 0.5:
            return
        self._last_profile_tick = now_mono
        now_epoch = time.time()
        for state in self.gflow_profile_states:
            widget = self.gflow_profile_pills.get(state["name"])
            if not widget:
                continue
            eff_status, text = self._effective_profile_view(state, now_epoch)
            theme = GFLOW_PROFILE_STATUS_THEME.get(eff_status, GFLOW_PROFILE_STATUS_THEME["ready"])
            lbl = widget["label"]
            pill = widget["frame"]
            if lbl.cget("text") != text or pill.cget("bg") != theme["bg"]:
                pill.configure(bg=theme["bg"], highlightbackground=theme["border"])
                lbl.configure(
                    text=text,
                    bg=theme["bg"],
                    fg=theme["fg"],
                    font=("Segoe UI Semibold" if theme["bold"] else "Segoe UI", 9),
                )
        self._update_gflow_pool_summary(now_epoch)

    def choose_image_model(self, _event=None):
        label = self.image_model.get()
        if label.startswith("MiniMax H3 Image "):
            self.local_image_quant.set(label.rsplit(" ", 1)[-1])
            self.reset_asset_cards()
        elif label in IMAGE_MODELS:
            model_id = IMAGE_MODELS[label]
            if model_id in GFLOW_RETIRING_MODELS:
                self.append(f"提示：{describe_gflow_route_hint(model_id)}")
        self.refresh_generation_entries()

    def refresh_generation_entries(self):
        from stock_pipeline.local_image_test import configured_local_image_models

        local = self.local_test.get() or self.generation_route.get() == "Local"
        appending = self.can_append_task()
        locked = self.active and not appending
        if getattr(self, "prepare_local_check", None) is not None:
            can_prepare = (not locked and self.generation_route.get() == "Local"
                           and not (self.offline_test.get() or self.local_test.get()))
            self.prepare_local_check.state(["!disabled" if can_prepare else "disabled"])
        self.upload_label.configure(text="Next task · Upload to" if appending else "Upload to")
        self.route_label.configure(text="Next task · Production images" if self.active else "Production images")
        encoder_enabled = not locked and (local or self.generation_route.get() == "Both")
        self.text_encoder_picker.state(["!disabled" if encoder_enabled else "disabled"])
        if self.image_model.get() in IMAGE_MODELS:
            self.cloud_image_model = self.image_model.get()
        quantizations = configured_local_image_models(ROOT) if encoder_enabled else (self.local_image_quant.get(),)
        if self.local_image_quant.get() not in quantizations:
            self.local_image_quant.set("Q4")
        self.local_model_picker.configure(values=quantizations)
        self.local_model_picker.state(["disabled" if locked else "!disabled"])
        if not local and self.generation_route.get() == "Both":
            self.both_local_model.pack(side="left", padx=(6, 0))
        else:
            self.both_local_model.pack_forget()
        models = tuple(f"MiniMax H3 Image {quant}" for quant in quantizations) if local else tuple(IMAGE_MODELS)
        self.model_picker.configure(values=models)
        self.image_model.set(f"MiniMax H3 Image {self.local_image_quant.get()}" if local else self.cloud_image_model)
        self.image_model_label.configure(text="Cloud image model" if not local and self.generation_route.get() == "Both" else "Image model")
        self.model_picker.state(["disabled" if locked else "!disabled"])
        cloud_model = IMAGE_MODELS[self.cloud_image_model]
        levels = IMAGE_THINKING_LEVELS.get(cloud_model, ())
        choices = ("Default", *(level.title() for level in levels))
        self.thinking_picker.configure(values=choices)
        if self.image_thinking_level.get() not in choices:
            self.image_thinking_level.set("Default")
        self.thinking_picker.state(["disabled" if locked or local or not levels else "!disabled"])
        gflow_enabled = not (locked or local) and cloud_model in GFLOW_MODELS
        fallback_enabled = gflow_enabled and cloud_model != GFLOW_NANO3_MODEL
        self.gflow_fallback_picker.state(["!disabled" if fallback_enabled else "disabled"])
        pro = self.image_model.get() == "Nano Banana Pro"
        self.endpoint_entry.state(["disabled" if locked or self.local_test.get() else "!disabled"])
        self.upload_picker.state(["disabled" if locked or self.local_test.get() else "!disabled"])
        self.metadata_picker.state(["disabled" if locked or self.local_test.get() else "!disabled"])
        self.metadata_order_button.state(["disabled" if self.active or self.local_test.get() else "!disabled"])
        self.worker_picker.state(["disabled" if locked or local else "!disabled"])
        for index, entry in enumerate(self.generation_entries):
            entry.state(["disabled" if locked or (index < 2 and (local or not pro)) else "!disabled"])
        for entry in self.gflow_entries:
            entry.state(["!disabled" if gflow_enabled else "disabled"])
        if getattr(self, "gflow_profiles_entry", None) is not None:
            self.gflow_profiles_entry.state(["!disabled" if gflow_enabled else "disabled"])
        if getattr(self, "gflow_detect_button", None) is not None:
            self.gflow_detect_button.state(
                ["!disabled" if gflow_enabled and not self.detecting_gflow_profiles else "disabled"]
            )
        for attr in (
            "gflow_visibility_picker",
            "gflow_engine_picker",
            "gflow_transport_picker",
            "gflow_reuse_project_check",
        ):
            widget = getattr(self, attr, None)
            if widget is not None:
                widget.state(["!disabled" if gflow_enabled else "disabled"])

    def append(self, message, stamp=None):
        if stamp:
            stamp = datetime.fromisoformat(stamp).astimezone().strftime("%H:%M:%S")
        else:
            stamp = datetime.now().strftime("%H:%M:%S")
        line = f"{stamp}  {message}\n"
        self.log_lines.append(line)
        if self.log_text is not None:
            following = self.log_text.yview()[1] == 1.0
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line)
            if int(self.log_text.index("end-1c").split(".")[0]) > 3000:
                self.log_text.delete("1.0", "501.0")
            if following:
                self.log_text.see("end")
            self.log_text.configure(state="disabled")

    def start(self):
        if self.pushing or self.closing or self.task_draft or (self.active and not self.can_append_task()):
            return
        try:
            local = self.local_test.get()
            testing = self.offline_test.get() and not local
            live = not (testing or local)
            prepare_only = (live and self.generation_route.get() == "Local"
                            and getattr(self, "prepare_local", None) is not None and self.prepare_local.get())
            raw_meta_choice = self.metadata_model.get().strip()
            metadata_chain_arg = None
            if raw_meta_choice == self.metadata_auto_label or raw_meta_choice.startswith("Auto Chain:") or raw_meta_choice.casefold() == AUTO_METADATA_CHAIN_PRESET:
                self.metadata_chain_cfg = load_metadata_chain_config(ROOT)
                active_ids = active_metadata_chain_ids(self.metadata_chain_cfg)
                metadata_model = AUTO_METADATA_CHAIN_PRESET
                metadata_chain_arg = ",".join(active_ids)
            elif raw_meta_choice.casefold() in {"codex cli", "codex-cli", "codex_cli"}:
                metadata_model = CODEX_CLI_MODEL
            elif raw_meta_choice.casefold() in {"agy cli", "agy-cli", "agy_cli"}:
                metadata_model = AGY_CLI_MODEL
            elif raw_meta_choice.casefold() == NIM_METADATA_PRESET:
                metadata_model = NIM_METADATA_PRESET
            else:
                metadata_model = raw_meta_choice
            if live and not metadata_model:
                raise ValueError("Enter a metadata model ID.")
            generation_args = []
            if (live and self.generation_route.get() != "Local"
                    and IMAGE_MODELS[self.image_model.get()] in GFLOW_MODELS):
                generation_args.extend(self.gflow_worker_args())
            if not testing:
                limit = self.max_images.get().strip()
                if limit:
                    try:
                        count = int(limit)
                    except ValueError:
                        count = 0
                    if count < 1:
                        raise ValueError("Max new images must be a positive whole number, or blank.")
                    generation_args.extend(("--max-images", str(count)))
                if live and self.generation_route.get() != "Local" and self.image_model.get() == "Nano Banana Pro":
                    for option, raw, maximum, label in (
                        ("--temperature", self.temperature.get(), 2, "Temperature"),
                        ("--top-p", self.top_p.get(), 1, "Top-p"),
                    ):
                        try:
                            value = float(raw)
                        except ValueError:
                            value = -1
                        if not 0 <= value <= maximum:
                            raise ValueError(f"{label} must be between 0 and {maximum}.")
                        generation_args.extend((option, str(value)))
            local_queue = ""
            if local:
                from tkinter import filedialog

                local_queue = filedialog.askopenfilename(parent=self.window, title="Choose a local image queue",
                                                         initialdir=ROOT / "queues" / "incoming",
                                                         filetypes=[("Queue JSON", "*.json")])
                if not local_queue:
                    return
            cdp = (validate_cdp(self.endpoint.get().strip())
                   if live and not prepare_only and self.endpoint.get().strip() else None)
        except (ValueError, OSError) as exc:
            self.append(str(exc))
            self.current.set(str(exc))
            return
        route = self.generation_route.get().lower()
        platform = UPLOAD_PLATFORMS[self.upload_platform.get()]
        args = ["--max-workers", self.max_workers.get(), "--generation-route", route, "--upload-platform", platform]
        if local or self.generation_route.get() in {"Local", "Both"}:
            args.extend(("--local-text-encoder", self.text_encoder.get(), "--local-image-model", self.local_image_quant.get()))
        if local:
            args.extend(("--local-queue", local_queue, *generation_args))
        elif testing:
            args.append("--offline-test")
        else:
            args.extend(("--metadata-model", metadata_model))
            if prepare_only:
                args.append("--prepare-only")
            if metadata_chain_arg:
                args.extend(("--metadata-chain", metadata_chain_arg))
            if self.generation_route.get() != "Local":
                args.extend(("--image-model", IMAGE_MODELS[self.image_model.get()]))
                if self.image_thinking_level.get() != "Default":
                    args.extend(("--image-thinking-level", self.image_thinking_level.get().upper()))
            args.extend(generation_args)
        if cdp:
            args.extend(("--cdp", cdp))
        if live:
            profile = os.environ.get("ADOBE_USER_DATA_DIR")
            if profile:
                args.extend(("--profile", profile))
        settings = RunSettings(tuple(args), route, self.local_image_quant.get(), int(self.max_workers.get()), platform,
                               local, testing, self.max_images.get().strip())
        if self.active:
            self.task_draft = TaskDraft(settings)
            self.refresh_start_button()
            self.append(f"Checking JSONs for {UPLOAD_PLATFORM_LABELS[platform]}…")
            threading.Thread(target=self.read_appended_task_preview, args=(self.task_draft, self.run_commit_time),
                             daemon=True).start()
        else:
            self.launch_worker(settings, local_queue=local_queue)

    def launch_worker(self, settings, *, local_queue=""):
        run_dir = ROOT / "output" / "stock_manager" / "runs" / uuid4().hex
        try:
            run_dir.mkdir(parents=True)
        except OSError as exc:
            self.append(str(exc))
            self.current.set(str(exc))
            return False
        self.run_dir = run_dir
        self.run_settings = settings
        self.run_commit_time = None
        self.active = True
        self.local_run = settings.local_test
        self.recovery_run = False
        self.recovery_title = ""
        self.active_run_selection = None
        self.active_run_status = None
        self.reset_asset_cards(settings)
        self._reset_gflow_profile_status()
        self.lane_overviews.clear()
        self.lane_totals.clear()
        self.model_calls = []
        self.model_calls_button.configure(text="Model Calls", state="disabled")
        if self.model_calls_window is not None and self.model_calls_window.winfo_exists():
            self.model_calls_window.destroy()
        self.push_button.state(["disabled"])
        if self.stats_tab is not None:
            self.stats_tab.set_busy(True)
        self.refresh_generation_entries()
        self.refresh_start_button()
        self.refresh_task_queue()
        self.retry_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.test_check.state(["disabled"])
        self.local_check.state(["disabled"])
        for metric in self.metrics.values():
            metric.set("—")
        self.stage.set("Starting")
        if self.running_task:
            self.current.set(f"任务队列 · {UPLOAD_PLATFORM_LABELS[settings.upload_platform]}")
        else:
            self.current.set(Path(local_queue).name if local_queue else
                             "Preparing offline queue check" if settings.offline_test else "Waiting for Git sync")
        self.count.set("0 / 0 assets prepared")
        self.bar.configure(value=0)
        self.git_status.set("Checking")
        self.browser_status.set("Not checked")
        self.set_commit()
        python = Path(sys.executable)
        if os.name == "nt" and python.name.casefold() == "pythonw.exe":
            python = python.with_name("python.exe")
        args = [str(python), str(Path(__file__).resolve()), "--worker", str(run_dir), *settings.args]
        threading.Thread(target=self.read_worker, args=(args,), daemon=True).start()
        return True

    def start_recovery(self, mode: str):
        if self.active or self.pushing or self.closing or self.task_draft:
            return
        from stock_pipeline.manager_stats import RECOVERY_LABELS, RECOVERY_MODES

        transfer_rejections = mode == ADOBE_REJECTIONS_MODE
        if mode not in RECOVERY_MODES and not transfer_rejections:
            return
        try:
            platform = "dreamstime" if transfer_rejections else UPLOAD_PLATFORMS[self.upload_platform.get()]
            needs_images = mode in {"images", "all"}
            needs_metadata = mode in {"metadata", "all"}
            needs_uploads = transfer_rejections or mode in {"uploads", "all"}
            raw_meta_choice = self.metadata_model.get().strip()
            metadata_chain_arg = None
            if (
                raw_meta_choice == self.metadata_auto_label
                or raw_meta_choice.startswith("Auto Chain:")
                or raw_meta_choice.casefold() == AUTO_METADATA_CHAIN_PRESET
            ):
                self.metadata_chain_cfg = load_metadata_chain_config(ROOT)
                active_ids = active_metadata_chain_ids(self.metadata_chain_cfg)
                metadata_model = AUTO_METADATA_CHAIN_PRESET
                metadata_chain_arg = ",".join(active_ids)
            elif raw_meta_choice.casefold() in {"codex cli", "codex-cli", "codex_cli"}:
                metadata_model = CODEX_CLI_MODEL
            elif raw_meta_choice.casefold() in {"agy cli", "agy-cli", "agy_cli"}:
                metadata_model = AGY_CLI_MODEL
            elif raw_meta_choice.casefold() == NIM_METADATA_PRESET:
                metadata_model = NIM_METADATA_PRESET
            else:
                metadata_model = raw_meta_choice
            if needs_metadata and not metadata_model:
                raise ValueError("Enter a metadata model ID.")
            generation_args = []
            if needs_images:
                if IMAGE_MODELS[self.cloud_image_model] in GFLOW_MODELS:
                    generation_args.extend(self.gflow_worker_args())
                limit = self.max_images.get().strip()
                if limit:
                    try:
                        count = int(limit)
                    except ValueError:
                        count = 0
                    if count < 1:
                        raise ValueError("Max new images must be a positive whole number, or blank.")
                    generation_args.extend(("--max-images", str(count)))
                if self.cloud_image_model == "Nano Banana Pro":
                    for option, raw, maximum, label in (
                        ("--temperature", self.temperature.get(), 2, "Temperature"),
                        ("--top-p", self.top_p.get(), 1, "Top-p"),
                    ):
                        try:
                            value = float(raw)
                        except ValueError:
                            value = -1
                        if not 0 <= value <= maximum:
                            raise ValueError(f"{label} must be between 0 and {maximum}.")
                        generation_args.extend((option, str(value)))
            cdp = validate_cdp(self.endpoint.get().strip()) if needs_uploads and self.endpoint.get().strip() else None
            run_dir = ROOT / "output" / "stock_manager" / "runs" / uuid4().hex
            run_dir.mkdir(parents=True)
        except (ValueError, OSError) as exc:
            self.append(str(exc))
            self.current.set(str(exc))
            self.main_tabs.select(self.batch_frame)
            return

        label = ADOBE_REJECTIONS_LABEL if transfer_rejections else RECOVERY_LABELS[mode]
        worker_flags = [
            "--recovery-mode", mode,
            "--max-workers", self.max_workers.get(),
            "--upload-platform", platform,
            "--local-text-encoder", self.text_encoder.get(),
            "--local-image-model", self.local_image_quant.get(),
        ]
        if metadata_model and not transfer_rejections:
            worker_flags.extend(("--metadata-model", metadata_model))
        if metadata_chain_arg and not transfer_rejections:
            worker_flags.extend(("--metadata-chain", metadata_chain_arg))
        if needs_images:
            worker_flags.extend(("--image-model", IMAGE_MODELS[self.cloud_image_model]))
            if self.image_thinking_level.get() != "Default":
                worker_flags.extend(("--image-thinking-level", self.image_thinking_level.get().upper()))
            worker_flags.extend(generation_args)
        if cdp:
            worker_flags.extend(("--cdp", cdp))
        if needs_uploads:
            profile = os.environ.get("ADOBE_USER_DATA_DIR")
            if profile:
                worker_flags.extend(("--profile", profile))

        settings = RunSettings(
            tuple(worker_flags), "cloud", self.local_image_quant.get(), int(self.max_workers.get()),
            platform, False, False, self.max_images.get().strip(),
        )
        self.run_dir = run_dir
        self.run_settings = settings
        self.run_commit_time = None
        self.active = True
        self.local_run = False
        self.recovery_run = True
        self.recovery_title = label
        self.active_run_selection = None
        self.active_run_status = None
        self.reset_asset_cards(settings)
        self._reset_gflow_profile_status()
        self.lane_overviews.clear()
        self.lane_totals.clear()
        self.model_calls = []
        self.model_calls_button.configure(text="Model Calls", state="disabled")
        if self.model_calls_window is not None and self.model_calls_window.winfo_exists():
            self.model_calls_window.destroy()
        self.push_button.state(["disabled"])
        if self.stats_tab is not None:
            self.stats_tab.set_busy(True)
        self.refresh_generation_entries()
        self.refresh_start_button()
        self.refresh_task_queue()
        self.retry_button.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.test_check.state(["disabled"])
        self.local_check.state(["disabled"])
        for metric in self.metrics.values():
            metric.set("—")
        self.stage.set(label)
        self.current.set(label if transfer_rejections else f"{label} ({self.upload_platform.get()})")
        self.count.set("0 / 0 assets prepared")
        self.bar.configure(value=0)
        self.git_status.set("Not used")
        self.browser_status.set("Not checked" if needs_uploads else "Not used")
        self.set_commit()
        self.main_tabs.select(self.batch_frame)

        python = Path(sys.executable)
        if os.name == "nt" and python.name.casefold() == "pythonw.exe":
            python = python.with_name("python.exe")
        args = [str(python), str(Path(__file__).resolve()), "--worker", str(run_dir), *worker_flags]
        threading.Thread(target=self.read_worker, args=(args,), daemon=True).start()

    def read_worker(self, args):
        redact = redactor(ROOT)
        try:
            with subprocess.Popen(args, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
                self.worker_input = child.stdin
                for line in child.stdout:
                    try:
                        event = json.loads(line)
                        if not isinstance(event, dict):
                            raise ValueError()
                    except ValueError:
                        # Unstructured dependency diagnostics can contain request
                        # material. Keep only redacted application events.
                        continue
                    self.events.put(event)
                exit_code = child.wait()
        except Exception as exc:
            self.events.put({"message": redact(exc)})
            exit_code = 1
        finally:
            self.worker_input = None
        self.events.put({"exit": exit_code})

    def read_appended_task_preview(self, draft, commit_time):
        settings = draft.settings
        try:
            from stock_pipeline.manager_lanes import preview_for_platforms

            # This preview only reads the current checkout and progress. The next worker
            # acquires the production lock and rechecks the reviewed JSONs before starting.
            rows, _ = preview_for_platforms(ROOT, commit_time, {}, settings.route,
                                            upload_platform=settings.upload_platform)
            lanes = ("cloud", "local") if settings.route == "both" else (settings.route,)
            self.events.put({"task_draft": draft, "task_preview": {
                "queues": rows, "lanes": lanes, "upload_platform": settings.upload_platform,
                "max_images": int(settings.image_limit) if settings.image_limit else None,
            }})
        except Exception as exc:
            self.events.put({"task_draft": draft, "task_preview_error": redactor(ROOT)(exc)})

    def show_task_queue(self):
        from tkinter import ttk

        if self.task_queue_window is not None and self.task_queue_window.winfo_exists():
            self.task_queue_window.lift()
            return
        dialog = self.task_queue_window = self.tk.Toplevel(self.window)
        dialog.title("任务队列")
        dialog.geometry("790x330")
        dialog.minsize(610, 230)
        dialog.transient(self.window)
        frame = ttk.Frame(dialog, padding=14)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="在 Queue Preview 勾选 JSON 后，点击 Add to Run Queue。任务按列表顺序执行。").pack(anchor="w")
        listing = ttk.Frame(frame)
        listing.pack(fill="both", expand=True, pady=8)
        columns = ("position", "platform", "route", "limit", "files")
        table = self.task_table = ttk.Treeview(listing, columns=columns, show="headings", selectmode="browse")
        for column, title, width in zip(columns, ("顺序", "上传平台", "生图模式", "新图上限", "JSON 文件"),
                                        (80, 125, 100, 80, 365)):
            table.heading(column, text=title)
            table.column(column, width=width, minwidth=width if column != "files" else 150, stretch=column == "files")
        scroll = ttk.Scrollbar(listing, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        controls = ttk.Frame(frame)
        controls.pack(fill="x")
        self.task_status_label = ttk.Label(controls)
        self.task_status_label.pack(side="left")
        self.task_start_button = ttk.Button(controls, text="启动队列", command=self.start_task_queue, style="Start.TButton")
        self.task_start_button.pack(side="right")
        self.task_remove_button = ttk.Button(controls, text="移除选中任务", command=self.remove_queued_task)
        self.task_remove_button.pack(side="right", padx=8)
        table.bind("<<TreeviewSelect>>", lambda _event: self.refresh_task_queue_controls())
        self.refresh_task_queue()

    def refresh_task_queue_controls(self):
        idle = not (self.active or self.pushing or self.closing)
        self.task_start_button.state(["!disabled" if idle and not self.task_draft and self.tasks else "disabled"])
        self.task_remove_button.state(["!disabled" if idle and self.task_table.selection() else "disabled"])

    def refresh_task_queue(self):
        label = f"任务队列 ({len(self.tasks)})"
        if self.running_task:
            label += f" · {UPLOAD_PLATFORM_LABELS[self.running_task.settings.upload_platform]}"
        self.task_queue_button.configure(text=label)
        if self.task_queue_window is None or not self.task_queue_window.winfo_exists():
            return
        table = self.task_table
        selected = table.selection()
        table.delete(*table.get_children())
        for index, task in enumerate(self.tasks, start=1):
            paths = sorted({path for selected_paths in task.selected.values() for path in selected_paths})
            files = [Path(path).name for path in paths[:2]]
            file_summary = ", ".join(files) if len(paths) <= 2 else f"{files[0]} 等 {len(paths)} 个文件"
            settings = task.settings
            table.insert("", "end", iid=str(id(task)), values=(
                "执行中" if task is self.running_task else index, UPLOAD_PLATFORM_LABELS[settings.upload_platform],
                settings.route.title(), settings.image_limit or "不限", file_summary,
            ))
        if selected and table.exists(selected[0]):
            table.selection_set(selected[0])
        self.task_status_label.configure(text=self.task_queue_status)
        self.refresh_task_queue_controls()

    def remove_queued_task(self):
        if self.active or self.pushing or self.closing or not self.task_table.selection():
            return
        selected_id = self.task_table.selection()[0]
        self.tasks = deque(task for task in self.tasks if str(id(task)) != selected_id)
        self.task_queue_status = ""
        self.refresh_task_queue()

    def start_task_queue(self):
        if self.active or self.pushing or self.closing or not self.tasks:
            return
        self.running_task = self.tasks[0]
        settings = self.running_task.settings
        platform = UPLOAD_PLATFORM_LABELS[settings.upload_platform]
        self.task_queue_status = f"正在执行 {platform}"
        self.append(f"Run queue: starting {platform} ({len(self.tasks)} task(s) left including this one).")
        if not self.launch_worker(settings):
            self.running_task = None
            self.task_queue_status = "已暂停 · 无法启动任务"
            self.refresh_task_queue()

    def finish_queued_task(self, status, exit_code):
        completed = exit_code == 0 and status in FINISHED_TASK_STATUSES
        stopping = self.closing or (self.run_dir / "stop.request").exists()
        if self.task_draft and (stopping or not completed):
            self.task_draft.auto_start = False
        follow = self.running_task is not None or self.follow_manual_run
        self.follow_manual_run = False
        if not follow:
            self.refresh_task_queue()
            return
        if self.running_task and completed:
            self.tasks.popleft()
        self.running_task = None
        if completed and not self.tasks:
            self.task_queue_status = "全部任务已完成"
        elif completed and not stopping:
            self.start_task_queue()
            return
        else:
            reason = "已停止" if stopping else (status or f"Exit {exit_code}")
            self.task_queue_status = f"已暂停 · {reason}"
        self.append(self.task_queue_status)
        self.refresh_task_queue()

    def enqueue_task(self, task, *, follow_active=False):
        self.tasks.append(task)
        platform = UPLOAD_PLATFORM_LABELS[task.settings.upload_platform]
        self.task_queue_status = f"已加入 {platform}"
        self.append(f"Added {platform} to the run queue ({len(task.source_hashes)} JSON).")
        if follow_active:
            if not self.active:
                self.start_task_queue()
                return
            if self.running_task is None:
                self.follow_manual_run = True
                self.refresh_start_button()
        self.refresh_task_queue()

    def send_worker_selection(self, payload):
        stream = self.worker_input
        if stream is None or stream.closed:
            raise OSError("The worker is no longer waiting for confirmation.")
        stream.write(json.dumps(payload) + "\n" if payload is not None else "\n")
        stream.flush()

    def record_active_selection(self, platform, selected):
        self.active_run_selection = {"upload_platform": platform, "selected": selected}
        self.active_run_status = None
        self.refresh_generation_entries()
        self.refresh_start_button()

    def confirm_queued_task(self):
        task = self.running_task
        try:
            self.send_worker_selection({"selected": task.selected, "source_hashes": task.source_hashes})
        except (OSError, ValueError) as exc:
            self.append(f"Could not start queued task: {exc}")
            self.stop()
            return
        self.record_active_selection(task.settings.upload_platform, task.selected)
        self.stage.set("Starting queued task")

    def show_preview(self, preview, *, task_draft=None):
        from tkinter import ttk

        rows = preview["queues"]
        lanes = preview["lanes"]
        pending = [row for row in rows if row["selectable"]]
        eligible = {lane: {row["source_file"] for row in pending if row["lanes"][lane]["selectable"]} for lane in lanes}
        statuses = {row["lanes"][lane]["status"] for row in rows for lane in lanes}
        ready_status = "Ready to upload"
        all_statuses, ungenerated = "全部状态", "未生成"
        selected = {lane: set() for lane in lanes}
        upload_platform = preview.get("upload_platform", "adobe")
        preselect = getattr(self, "pending_preselect_queue", None)
        self.pending_preselect_queue = None
        failed_selection = getattr(self, "last_failed_selection", None) or load_failed_selection(ROOT)
        preselected, preselect_reason = resolve_preview_preselection(
            lanes, eligible, upload_platform, explicit_queue=preselect, failed_selection=failed_selection,
        )
        for lane in lanes:
            selected[lane].update(preselected[lane])
        restored_files = {path for paths in preselected.values() for path in paths}
        new = sum(row["git_change"] == "New" for row in rows)
        updated = sum(row["git_change"] == "Updated" for row in rows)
        invalid = sum(any(data["status"] == "Invalid" for data in row["lanes"].values()) for row in rows)
        runnable_images = sum(data["total"] for row in pending for data in row["lanes"].values() if data["selectable"])
        dialog = self.tk.Toplevel(self.window)
        if task_draft:
            self.task_preview_window = dialog
            dialog.title("追加任务 · Queue Preview")
        else:
            self.preview_window = dialog
            dialog.title("Queue Preview")
        dialog.geometry("1260x690")
        dialog.minsize(820, 537)
        dialog.transient(self.window)
        if not task_draft:
            dialog.grab_set()
        panel = ttk.Frame(dialog, padding=16)
        panel.pack(fill="both", expand=True)
        git_summary = "" if task_draft else f"Pulled {new} new and {updated} updated JSON files  •  "
        ttk.Label(panel, text=f"{git_summary}"
                             f"{len(pending)} runnable queues / {runnable_images} images"
                             f"  •  {invalid} invalid").pack(anchor="w")
        platform = "Dreamstime" if upload_platform == "dreamstime" else "Adobe Stock"
        backfill = any(row["lanes"][lane].get("backfill") for row in pending for lane in lanes)
        hint = "  •  Select older queues to generate new Dreamstime images" if backfill else ""
        action = "Add to Run Queue adds a task for" if task_draft else "Start Selected uploads to"
        ttk.Label(panel, text=f"{action} {platform}{hint}").pack(anchor="w")
        if preselect_reason == "retry_failed" and restored_files:
            ttk.Label(
                panel,
                text=f"已自动勾选上次上传失败的 {len(restored_files)} 个队列 JSON，可手动增减。",
                foreground="#194f70",
            ).pack(anchor="w")
            self.append(f"Auto-selected {len(restored_files)} queue(s) from the previous failed run.")
        route_label = " + ".join(lane.title() for lane in lanes)
        legend = f"平台进度说明（{route_label}）：生a/b = 已生图 a 张（共 b 张） · 传c/b = 已上传 c 张 · ✓ = 全部已传 · — = 不适用"
        ttk.Label(panel, text=legend).pack(anchor="w", pady=(0, 10))
        filters = ttk.Frame(panel)
        filters.pack(fill="x", pady=(0, 6))
        ttk.Label(filters, text="状态").pack(side="left", padx=(0, 6))
        status_filter = self.tk.StringVar(master=dialog, value=all_statuses)
        status_picker = ttk.Combobox(
            filters, textvariable=status_filter, state="readonly", width=20,
            values=(all_statuses, ungenerated, *sorted(statuses)),
        )
        status_picker.pack(side="left", padx=(0, 8))
        table_box = ttk.Frame(panel)
        table_box.pack(fill="both", expand=True)
        platforms = ("adobe", "dreamstime")
        platform_names = {"adobe": "Adobe Stock", "dreamstime": "Dreamstime"}
        platform_headers = {"adobe": "Adobe Stock (生图/上传)", "dreamstime": "Dreamstime (生图/上传)"}
        columns = ("file", "date", "themes", "git", *lanes, *platforms)
        table = ttk.Treeview(table_box, show="headings", selectmode="browse", columns=columns)
        scroll = ttk.Scrollbar(table_box, orient="vertical", command=table.yview)
        horizontal = ttk.Scrollbar(table_box, orient="horizontal", command=table.xview)
        table.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        table_box.columnconfigure(0, weight=1)
        table_box.rowconfigure(0, weight=1)
        table.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        for key, title, width in (
            ("file", "JSON file", 250), ("date", "Queue date (local)", 150),
            ("themes", "Themes", 220), ("git", "Git", 55),
            *((lane, f"{lane.title()} status", 135) for lane in lanes),
            *((key, platform_headers[key], 160) for key in platforms),
        ):
            table.heading(key, text=title)
            table.column(key, width=width, minwidth=55, stretch=key in {"file", "themes"},
                         anchor="center" if key in platforms else "w")
        table.tag_configure("planned", background="#dcecf3")

        queue_times = {}
        for index, row in enumerate(rows):
            item = str(index)
            queue_time = datetime.fromisoformat(row["queue_time"].replace("Z", "+00:00")).astimezone()
            queue_times[item] = queue_time.timestamp()
            table.insert("", "end", iid=item, values=(
                row["source_file"].removeprefix("queues/incoming/"), queue_time.strftime("%Y-%m-%d %H:%M:%S"),
                ", ".join(row["themes"]),
                row["git_change"], *(row["lanes"][lane]["status"] for lane in lanes),
                *(format_platform_progress(row["platform_progress"][key].values()) for key in platforms),
            ))

        newest_first = True

        def sort_by_date(descending):
            nonlocal newest_first
            newest_first = descending
            for position, item in enumerate(sorted(table.get_children(), key=queue_times.__getitem__, reverse=newest_first)):
                table.move(item, "", position)
            arrow = "↓" if newest_first else "↑"
            table.heading("date", text=f"Queue date (local) {arrow}", command=lambda: sort_by_date(not newest_first))

        sort_by_date(True)
        detail_box = ttk.Frame(panel)
        detail_box.pack(fill="x", pady=(6, 6))
        detail = self.tk.Text(detail_box, height=9, wrap="word", font=("Segoe UI", 10), state="disabled")
        detail_scroll = ttk.Scrollbar(detail_box, orient="vertical", command=detail.yview)
        detail.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side="right", fill="y")
        detail.pack(side="left", fill="x", expand=True)

        def show_details(_event=None):
            selection = table.selection()
            detail.configure(state="normal")
            detail.delete("1.0", "end")
            if selection:
                row = rows[int(selection[0])]
                lines = [row["source_file"]]
                for key in platforms:
                    for lane, data in row["platform_progress"][key].items():
                        label = platform_names[key]
                        if len(lanes) > 1:
                            label += f" ({lane.title()})"
                        lines.append(f"{label}  •  {data['status']}  •  {format_platform_detail(data)}")
                lines.append("")
                lines.extend(f"{number}. {theme}" for number, theme in enumerate(row["themes"], start=1))
                if row["error"]:
                    lines.append(row["error"])
                detail.insert("end", "\n".join(lines))
            detail.yview_moveto(0)
            detail.configure(state="disabled")

        table.bind("<<TreeviewSelect>>", show_details)
        controls = ttk.Frame(panel)
        controls.pack(fill="x")
        selection_summary = ttk.Frame(panel)
        selection_summary.pack(fill="x", pady=(6, 0))
        summary = ttk.Label(selection_summary)

        def close_preview():
            if task_draft:
                self.dismiss_task_preview()
            else:
                self.stop()

        def confirm(*, enqueue=False):
            if not any(selected.values()):
                return
            confirmed_payload = {lane: sorted(paths) for lane, paths in selected.items()}
            if not task_draft:
                try:
                    self.send_worker_selection(None if enqueue else confirmed_payload)
                except (OSError, ValueError) as exc:
                    self.append(f"Could not confirm selection: {exc}")
                    return
            if enqueue:
                paths = {path for chosen in confirmed_payload.values() for path in chosen}
                hashes = {row["source_file"]: row["sha256"] for row in rows if row["source_file"] in paths}
                settings = task_draft.settings if task_draft else self.run_settings
                if task_draft:
                    self.dismiss_task_preview()
                self.enqueue_task(QueuedTask(settings, confirmed_payload, hashes),
                                  follow_active=task_draft.auto_start if task_draft else not self.tasks)
            else:
                self.record_active_selection(upload_platform, confirmed_payload)
                self.stage.set("Starting selected queues")
            if not task_draft:
                self.dismiss_preview()

        ttk.Button(controls, text="Cancel" if pending else "Close", command=close_preview).pack(side="right")
        buttons = []
        if not task_draft:
            start = ttk.Button(controls, text="Start Selected", command=confirm, style="Start.TButton")
            start.pack(side="right", padx=8)
            buttons.append(start)
        add_task = ttk.Button(controls, text="Add to Run Queue", command=lambda: confirm(enqueue=True))
        add_task.pack(side="right", padx=(0, 8) if task_draft else 0)
        buttons.append(add_task)

        def matches_status(data):
            status = status_filter.get()
            if status == ungenerated:
                return data["selectable"] and data["generated"] == 0
            return status == all_statuses or data["status"] == status

        def matching_files(lane):
            return {row["source_file"] for row in pending
                    if row["source_file"] in eligible[lane] and matches_status(row["lanes"][lane])}

        def update_selection():
            for button in buttons:
                button.state(["!disabled" if any(selected.values()) else "disabled"])
            for index, row in enumerate(rows):
                path = row["source_file"]
                for lane in lanes:
                    status = row["lanes"][lane]["status"]
                    if path in eligible[lane]:
                        checked = "☑" if path in selected[lane] else "☐"
                        status = f"{checked}  {status}"
                    table.set(str(index), lane, status)
                table.item(str(index), tags=("planned",) if any(path in paths for paths in selected.values()) else ())
            totals = []
            outside_filter = 0
            for lane in lanes:
                chosen = [row["lanes"][lane] for row in pending if row["source_file"] in selected[lane]]
                outside_filter += sum(not matches_status(data) for data in chosen)
                new_images = sum(data["new_images"] for data in chosen)
                limit = preview["max_images"]
                if limit is not None:
                    new_images = min(new_images, limit)
                totals.append(f"{lane.title()}  {len(chosen)} JSON / {sum(data['total'] for data in chosen)} images ({new_images} new)")
            if outside_filter:
                totals.append(f"{outside_filter} 个勾选项在筛选范围外")
            summary.configure(text="  •  ".join(totals))

        def apply_filter(status=None):
            if status is not None:
                status_filter.set(status)
            shown = [str(index) for index, row in enumerate(rows)
                     if any(matches_status(row["lanes"][lane]) for lane in lanes)]
            shown_set = set(shown)
            for item in set(table.get_children()) - shown_set:
                table.detach(item)
            for item in shown:
                table.reattach(item, "", "end")
            sort_by_date(newest_first)
            table.selection_remove(*set(table.selection()).difference(shown_set))
            show_details()
            update_selection()

        def select_filtered(status=None):
            if status is not None:
                apply_filter(status)
            for lane in lanes:
                selected[lane] = matching_files(lane)
            update_selection()

        status_picker.bind("<<ComboboxSelected>>", lambda _event: apply_filter())
        for label, status in ((ungenerated, ungenerated), (ready_status, ready_status), ("全部", all_statuses)):
            ttk.Button(filters, text=label, command=lambda status=status: apply_filter(status)).pack(side="left", padx=(0, 4))
        ttk.Button(filters, text="全选筛选结果", command=select_filtered).pack(side="left", padx=(8, 0))
        ttk.Button(filters, text="全选未生成", command=lambda: select_filtered(ungenerated)).pack(side="left", padx=(4, 0))
        ttk.Button(selection_summary, text="Select All Ready to Upload", command=lambda: select_filtered(ready_status),
                   state="normal" if any(row["lanes"][lane]["selectable"] and row["lanes"][lane]["status"] == ready_status
                                         for row in pending for lane in lanes)
                   else "disabled").pack(side="right")
        summary.pack(side="left")

        def select_lane(lane, all_files):
            selected[lane] = matching_files(lane) if all_files else set()
            update_selection()

        def toggle(lane, row_id):
            row = rows[int(row_id)]
            path = row["source_file"]
            if path in eligible[lane]:
                selected[lane].symmetric_difference_update({path})
                update_selection()

        def click_status(event):
            row_id = table.identify_row(event.y)
            column = table.identify_column(event.x)
            if row_id and column:
                lane = columns[int(column[1:]) - 1]
                if lane in lanes:
                    toggle(lane, row_id)

        table.bind("<ButtonRelease-1>", click_status)
        for lane in lanes:
            for label, all_files in (("All", True), ("Clear", False)):
                ttk.Button(controls, text=f"{lane.title()} {label}", padding=(5, 4),
                           command=lambda lane=lane, all_files=all_files: select_lane(lane, all_files)).pack(side="left", padx=(0, 4))
            table.bind(f"<KeyPress-{lane[0]}>",
                       lambda _event, lane=lane: toggle(lane, table.focus()) if table.focus() else None)
        if restored_files:
            for item_id in table.get_children():
                if rows[int(item_id)]["source_file"] in restored_files:
                    table.selection_set(item_id)
                    table.focus(item_id)
                    table.see(item_id)
                    show_details()
                    break
        update_selection()
        dialog.protocol("WM_DELETE_WINDOW", close_preview)
        dialog.bind("<Escape>", lambda _event: close_preview())

    def dismiss_preview(self):
        if self.preview_window:
            self.preview_window.destroy()
            self.preview_window = None

    def dismiss_task_preview(self):
        if self.task_preview_window is not None:
            self.task_preview_window.destroy()
            self.task_preview_window = None
        self.task_draft = None
        if not (self.active or self.pushing or self.closing):
            self.push_button.state(["!disabled"])
        self.refresh_start_button()
        self.refresh_task_queue()

    def dismiss_verification_alert(self):
        if self.verification_window is not None:
            self.verification_window.destroy()
            self.verification_window = None

    def show_verification_alert(self, *, simulated=False):
        from tkinter import ttk

        self.dismiss_verification_alert()
        alert = self.verification_window = self.tk.Toplevel(self.window)
        alert.title("Offline Test · Dreamstime Upload History" if simulated else "Dreamstime Upload History needs attention")
        alert.attributes("-topmost", True)
        alert.resizable(False, False)
        alert.protocol("WM_DELETE_WINDOW", self.dismiss_verification_alert)
        panel = ttk.Frame(alert, padding=16)
        panel.pack(fill="both", expand=True)
        message = ("The simulated Uploads history table disappeared. The test pauses until it returns in about six seconds."
                   if simulated else
                   "Open Uploads history in the Dreamstime Edge tab. Complete Press & Hold if prompted.\n"
                   "The upload resumes when Original Filename and Status are visible. This run waits up to 15 minutes.")
        ttk.Label(panel, text=message, wraplength=420).pack(anchor="w")
        ttk.Button(panel, text="Dismiss", command=self.dismiss_verification_alert).pack(anchor="e", pady=(12, 0))
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except (ImportError, RuntimeError):
            self.window.bell()

    def _record_run_outcome(self, *, status=None, exit_code=None):
        active = getattr(self, "active_run_selection", None)
        args = getattr(getattr(self, "run_settings", None), "args", ())
        if "--prepare-only" in args:
            active = None
        if status is not None:
            self.active_run_status = status
            if active:
                if status in FAILED_RUN_STATUSES:
                    self.last_failed_selection = save_failed_selection(
                        ROOT, active["upload_platform"], active["selected"], status=status,
                    )
                elif status in {"COMPLETE", "NO_WORK"}:
                    clear_failed_selection(ROOT)
                    self.last_failed_selection = None
        if exit_code is not None:
            if exit_code and active and getattr(self, "active_run_status", None) not in {"COMPLETE", "NO_WORK"}:
                self.last_failed_selection = save_failed_selection(
                    ROOT, active["upload_platform"], active["selected"],
                    status=getattr(self, "active_run_status", None) or "FAILED",
                )
            self.active_run_selection = None
            self.active_run_status = None

    def poll(self):
        for _ in range(100):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if event.get("message"):
                self.append(event["message"], event.get("time"))
            if "waiting_for_git" in event:
                if event["waiting_for_git"]:
                    self.stop_button.configure(text="Cancel Queue Check")
                else:
                    self.refresh_start_button()
            settings = getattr(self, "run_settings", None)
            default_lane = (
                "cloud" if getattr(self, "recovery_run", False)
                else ("local" if self.local_run or (settings and settings.route == "local") else "cloud")
            )
            lane = event.get("lane", default_lane)
            panel = self.progress_panels.get(lane)
            if event.get("asset_progress") and panel:
                panel.update_asset_card(event["asset_progress"])
            if event.get("countdown"):
                cd_ev = event["countdown"]
                if panel:
                    panel.update_countdown(cd_ev)
                if cd_ev.get("key") == "gflow:rotation":
                    self.gflow_rotation_deadline = cd_ev.get("deadline")
                    self._update_gflow_pool_summary(time.time())
            if "gflow_profiles" in event:
                self.update_gflow_profile_status(event["gflow_profiles"])
            if "gflow_profiles_detected" in event:
                self.detecting_gflow_profiles = False
                self.gflow_detect_button.configure(text="读取本机")
                self.refresh_generation_entries()
                if event.get("gflow_profiles_error"):
                    err = event["gflow_profiles_error"]
                    self.append(f"gflow profile detection failed: {err}")
                    self.gflow_pool_summary.configure(text=f"读取失败：{err}", fg="#b91c1c")
                else:
                    detected = parse_gflow_profiles(event.get("gflow_profiles_detected") or ())
                    msg = event.get("gflow_profiles_message") or ""
                    if detected:
                        saved = save_gflow_profiles_pref(ROOT, detected)
                        self._maybe_default_fallback_for_profiles(saved)
                        self.gflow_profiles_var.set(", ".join(saved))
                        self._reset_gflow_profile_status(saved)
                        self.append(f"{msg}: {', '.join(saved)}")
                    else:
                        self.append(msg or "No gflow profiles detected.")
                        self.gflow_pool_summary.configure(text=msg or "未检测到 gflow profile", fg="#b45309")
            if upload_progress := event.get("upload_progress"):
                if panel:
                    panel.update_upload_panel(upload_progress)
                upload_stage = upload_progress["stage"]
                if upload_stage == "dreamstime_verification" and not self.closing:
                    self.show_verification_alert(simulated=upload_progress.get("simulated", False))
                elif upload_stage in {"dreamstime_verification_complete", "incomplete", "stopped"}:
                    self.dismiss_verification_alert()
            if event.get("phase") and panel:
                panel.summary.configure(text=event["phase"])

            for field, var in (("github", self.git_status), ("browser", self.browser_status), ("phase", self.stage)):
                if event.get(field) and (field != "phase" or not event.get("asset")):
                    var.set("Production running" if field == "phase" and event.get("lane") and settings and not settings.offline_test
                            else event[field])
            if event.get("commit"):
                self.set_commit(event["commit"], event.get("on_github", False))
            if event.get("push_done"):
                self.pushing = False
                self.refresh_task_queue()
                self.push_button.configure(text="Push to main", state="normal")
                self.refresh_start_button()
                if event.get("retry_enabled"):
                    self.retry_button.state(["!disabled"])
                stats_tab = getattr(self, "stats_tab", None)
                if stats_tab is not None:
                    stats_tab.set_busy(False)
                pushed_commit = event.get("pushed_commit")
                if pushed_commit and (not self.active or self.commit_sha == pushed_commit):
                    self.set_commit(pushed_commit, True)
            if event.get("cli_scan_done"):
                self.scanning_cli_models = False
                self.scan_cli_models_button.configure(text="扫描 CLI 模型", state="normal")
                if event.get("cli_scan_error"):
                    err = event["cli_scan_error"]
                    self.append(f"CLI model scan failed: {err}")
                    self.current.set(f"模型扫描失败：{err}")
                elif event.get("cli_scan_result"):
                    self.on_cli_models_scanned(event["cli_scan_result"], from_self=True)
            if event.get("source"):
                self.current.set(event["source"])
            if "total" in event:
                done, total = event.get("completed", 0), event["total"]
                if event.get("lane"):
                    self.lane_totals[lane] = (done, total)
                    done = sum(value[0] for value in self.lane_totals.values())
                    total = sum(value[1] for value in self.lane_totals.values())
                self.bar.configure(maximum=max(total, 1), value=done)
                unit = "local previews saved" if self.local_run else "assets prepared"
                self.count.set(f"{done} / {total} {unit}")
            if event.get("overview"):
                self.lane_overviews[lane] = event["overview"]
                if panel:
                    panel.update_overview(event["overview"])
                for key, variable in self.metrics.items():
                    variable.set(str(sum(value.get(key, 0) for value in self.lane_overviews.values())))
            if event.get("report"):
                report = event["report"]
                if event.get("lane"):
                    if panel:
                        panel.finish(report["status"], report.get("last_error", ""))
                    continue
                self._record_run_outcome(status=report.get("status"))
                if "model_calls" in report:
                    self.model_calls = report["model_calls"]
                    total_calls = sum(row["calls"] for row in self.model_calls)
                    self.model_calls_button.configure(text=f"Model Calls ({total_calls})", state="normal")
                    if self.model_calls and not (self.closing or self.running_task):
                        self.show_model_calls()
                self.stage.set(report["status"].replace("_", " ").title())
                if "lanes" not in report and panel:
                    panel.finish(report["status"], report.get("last_error", ""))
                if self.local_run:
                    saved, total = report.get("generated", 0), report.get("total_assets", 0)
                    self.count.set(f"{saved} / {total} local previews saved")
                    if report.get("last_error"):
                        self.current.set(report["last_error"])
                elif report["status"] == "TEST_PASSED":
                    self.bar.configure(maximum=report["total_assets"], value=report["total_assets"])
                    self.count.set(f"{report['total_assets']} assets validated; 0 generated")
                    self.current.set(TEST_QUEUE)
                else:
                    imported = "Metadata imported" if report.get("upload_platform") == "dreamstime" else "Drafts saved"
                    self.current.set(f"Generated {report.get('generated', 0)}  •  Failed {report.get('failed_assets', 0)}"
                                 f"  •  {imported} {report.get('uploaded', 0)}"
                                 f"  •  Already uploaded {report.get('already_uploaded', 0)}")
            if (draft := event.get("task_draft")) and draft is self.task_draft and not self.closing:
                if error := event.get("task_preview_error"):
                    self.append(f"Could not check queues for the next task: {error}")
                    self.current.set(error)
                    self.dismiss_task_preview()
                else:
                    self.show_preview(event["task_preview"], task_draft=draft)
            if event.get("preview") and not (self.closing or (self.run_dir / "stop.request").exists()):
                self.run_commit_time = event["preview"].get("commit_time")
                if self.running_task:
                    self.confirm_queued_task()
                else:
                    self.show_preview(event["preview"])
            if event.get("preview_closed") and self.follow_manual_run:
                self.active_run_status = "NO_WORK"
            if "exit" in event:
                exit_code = event["exit"]
                status = self.active_run_status
                self._record_run_outcome(exit_code=exit_code)
                for panel in self.progress_panels.values():
                    panel.clear_countdowns()
                    for asset_id in list(panel.asset_slots):
                        panel.update_asset_card({"asset_id": asset_id, "stage": "interrupted"})
                self.dismiss_preview()
                self.dismiss_verification_alert()
                self.active = False
                self.recovery_run = False
                self.recovery_title = ""
                self.gflow_rotation_deadline = None
                self._update_gflow_pool_summary(time.time())
                self.refresh_generation_entries()
                self.push_button.state(["disabled" if self.task_draft else "!disabled"])
                transfer_rejections = ADOBE_REJECTIONS_MODE in getattr(settings, "args", ())
                self.retry_button.state(
                    ["!disabled"] if exit_code and not self.running_task and not transfer_rejections else ["disabled"]
                )
                self.stop_button.state(["disabled"])
                self.test_check.state(["!disabled"])
                self.local_check.state(["!disabled"])
                if exit_code:
                    self.append(f"Worker stopped (exit {exit_code}). See Open Logs.")
                self.finish_queued_task(status, exit_code)
                self.refresh_start_button()
                stats_tab = getattr(self, "stats_tab", None)
                if stats_tab is not None:
                    stats_tab.set_busy(self.active or self.pushing or bool(self.task_draft))
                    stats_tab.refresh()
            if self.closing and not (self.active or self.pushing):
                self.window.destroy()
                return
        for panel in self.progress_panels.values():
            panel.tick()
        self._tick_gflow_profile_pills()
        self.window.after(75, self.poll)

    def stop(self):
        if self.active and self.run_dir:
            try:
                (self.run_dir / "stop.request").touch()
                stream = self.worker_input
                if stream is not None and not stream.closed:
                    stream.close()
            except OSError as exc:
                self.append(f"Could not request stop: {exc}")
                return
            self.dismiss_preview()
            if self.task_draft:
                self.task_draft.auto_start = False
            self.stop_button.state(["disabled"])
            self.refresh_start_button()
            self.refresh_generation_entries()
            self.append("Stopping the local image test." if self.local_run else
                        "Stop requested. Waiting for the current operation to reach a safe boundary.")

    def handoff_planned_queue(self, queue_path: Path):
        try:
            rel = queue_path.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:
            rel = queue_path.as_posix()
        self.append(f"Prepared manual prompt queue: {rel}")
        if getattr(self, "main_tabs", None) is not None and getattr(self, "batch_frame", None) is not None:
            self.main_tabs.select(self.batch_frame)
        if self.active or self.pushing:
            self.append("A Batch Manager operation is already active; check this queue on the next Check Queues.")
            return
        self.pending_preselect_queue = rel
        self.offline_test.set(False)
        self.local_test.set(False)
        self.refresh_start_button()
        self.refresh_generation_entries()
        self.reset_asset_cards()
        self.start()

    def handoff_planned_video_queue(self, queue_path: Path):
        try:
            rel = queue_path.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:
            rel = queue_path.as_posix()
        self.append(f"Prepared manual video queue: {rel}")
        if getattr(self, "main_tabs", None) is not None and getattr(self, "video_frame", None) is not None:
            self.main_tabs.select(self.video_frame)
        if getattr(self, "video_tab", None) is not None:
            self.video_tab.select_queue_file(queue_path)

    def close(self):
        if getattr(self, "planner_tab", None) is not None:
            self.planner_tab.cancel()
        if getattr(self, "video_tab", None) is not None:
            self.video_tab.stop()
        if self.active or self.pushing:
            self.closing = True
            if self.task_draft:
                self.dismiss_task_preview()
            if self.active:
                self.stop()
        else:
            self.window.destroy()

    def open_path(self, path):
        try:
            path.mkdir(parents=True, exist_ok=True)
            open_desktop_target(str(path))
        except OSError as exc:
            self.append(str(exc))

    def open_error_in_chatgpt(self):
        from tkinter import TclError

        try:
            log = recent_error_log(ROOT, self.run_dir)
            if not log:
                self.append("No current activity or failed run log was found.")
                return
            self.window.clipboard_clear()
            self.window.clipboard_append(log)
            self.window.update_idletasks()
        except (OSError, ValueError, TclError) as exc:
            self.append(f"Could not copy the error log: {exc}")
            return
        try:
            link = (ROOT / SUPPORT_CHAT_FILE).read_text(encoding="utf-8-sig").strip()
            if not link.startswith(CHAT_LINK_PREFIX):
                raise ValueError()
            thread_id = UUID(link.removeprefix(CHAT_LINK_PREFIX))
            open_desktop_target(CHAT_LINK_PREFIX + str(thread_id))
        except (OSError, ValueError):
            self.append(f"Error log copied. To open the support chat automatically, check {SUPPORT_CHAT_FILE}.")
        else:
            shortcut = "Command+V" if sys.platform == "darwin" else "Ctrl+V"
            self.append(f"Error log copied. Press {shortcut} in the ChatGPT message box to review it.")

    def sign_in_to_gflow(self):
        from tkinter import messagebox

        executable = discover_gflow_executable()
        if not executable:
            messagebox.showerror(TITLE, "gflow is missing from the project's Python environment.", parent=self.window)
            return
        try:
            launcher = ROOT / "output" / "stock_manager" / "Sign in to Google Flow.command"
            launcher.parent.mkdir(parents=True, exist_ok=True)
            launcher.write_text(
                f"#!/bin/sh\ncd {shlex.quote(str(ROOT))} || exit 1\n"
                f"exec {shlex.quote(executable)} auth login --browser chrome\n", encoding="utf-8",
            )
            launcher.chmod(0o700)
            subprocess.run(["/usr/bin/open", "-a", "/System/Applications/Utilities/Terminal.app", str(launcher)],
                           check=True)
            self.append("Sign in to Google Flow in Chrome, then click 读取本机 to refresh the profiles.")
        except (OSError, subprocess.CalledProcessError) as exc:
            messagebox.showerror(TITLE, str(exc), parent=self.window)

    def sign_in_to_adobe(self):
        from tkinter import messagebox

        try:
            cdp = validate_cdp(self.endpoint.get().strip() or "http://127.0.0.1:9222")
        except ValueError as exc:
            messagebox.showerror(TITLE, str(exc), parent=self.window)
            return
        self.endpoint.set(cdp)
        profile = os.environ.get("ADOBE_USER_DATA_DIR")

        def log(message, **fields):
            self.events.put({"message": message, **fields})

        def connect():
            try:
                open_adobe_sign_in(ROOT, cdp, profile, log=log)
                log("Sign in to Adobe Stock in the Edge tab. Draft uploads will reuse this profile.")
            except (OSError, RuntimeError, ValueError) as exc:
                log(f"Could not open Adobe Stock sign-in: {redactor(ROOT)(exc)}", browser="Disconnected")

        threading.Thread(target=connect, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--cdp", help=argparse.SUPPRESS)
    parser.add_argument("--profile", help=argparse.SUPPRESS)
    parser.add_argument("--offline-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--local-queue", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--local-text-encoder", choices=("Q2", "Q4"), help=argparse.SUPPRESS)
    from stock_pipeline.local_image_test import LOCAL_IMAGE_MODELS

    parser.add_argument("--local-image-model", choices=tuple(LOCAL_IMAGE_MODELS), default="Q4", help=argparse.SUPPRESS)
    parser.add_argument("--generation-route", choices=("cloud", "local", "both"), default="cloud", help=argparse.SUPPRESS)
    parser.add_argument("--prepare-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--upload-platform", choices=tuple(UPLOAD_PLATFORMS.values()), default="adobe",
                        help=argparse.SUPPRESS)
    parser.add_argument("--image-model", choices=tuple(IMAGE_MODELS.values()), help=argparse.SUPPRESS)
    parser.add_argument("--image-thinking-level", choices=("MINIMAL", "MEDIUM", "HIGH"), help=argparse.SUPPRESS)
    parser.add_argument("--metadata-model", help=argparse.SUPPRESS)
    parser.add_argument("--metadata-chain", help=argparse.SUPPRESS)
    parser.add_argument("--metadata-provider", choices=("auto_chain", "codex_cli", "agy_cli", "vertex", "gemini-developer", "nim"),
                        help=argparse.SUPPRESS)
    parser.add_argument("--temperature", type=float, default=1.0, help=argparse.SUPPRESS)
    parser.add_argument("--top-p", type=float, default=0.95, help=argparse.SUPPRESS)
    parser.add_argument("--max-images", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--max-workers", type=int, choices=(1, 2, 3), default=1, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-pacing", nargs=5, type=int, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-activity-pause", nargs=2, type=int, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-profile-switch", nargs=2, type=int, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-fallback", choices=GFLOW_FALLBACK_MODES, default=GFLOW_FALLBACK_VERTEX,
                        help=argparse.SUPPRESS)
    parser.add_argument("--gflow-profiles", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-browser-visibility", choices=GFLOW_BROWSER_VISIBILITIES,
                        default=GFLOW_VISIBILITY_AUTO, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-browser-engine", choices=GFLOW_BROWSER_ENGINES,
                        default=GFLOW_ENGINE_PLAYWRIGHT, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-transport", choices=GFLOW_TRANSPORTS,
                        default=GFLOW_TRANSPORT_AUTO, help=argparse.SUPPRESS)
    parser.add_argument("--gflow-no-reuse-project", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--recovery-mode", choices=("images", "metadata", "uploads", "all", ADOBE_REJECTIONS_MODE),
                        help=argparse.SUPPRESS)
    parser.add_argument("--snapshot-baseline", action="store_true",
                        help="Skip the current incoming JSON snapshot in live runs, excluding the r02 test queue.")
    args = parser.parse_args()
    if args.snapshot_baseline:
        print(f"Snapshotted {snapshot_baseline(ROOT)} files; excluded {TEST_QUEUE}")
        return 0
    if args.worker:
        try:
            pacing = GFlowPacing(*args.gflow_pacing) if args.gflow_pacing is not None else None
            if args.gflow_activity_pause is not None:
                minimum, maximum = args.gflow_activity_pause
                pacing = replace(pacing or GFlowPacing(), activity_min_minutes=minimum, activity_max_minutes=maximum)
            if args.gflow_profile_switch is not None:
                sw_min, sw_max = args.gflow_profile_switch
                pacing = replace(
                    pacing or GFlowPacing(),
                    profile_switch_min_minutes=sw_min,
                    profile_switch_max_minutes=sw_max,
                )
            parsed_profiles = parse_gflow_profiles(args.gflow_profiles) if args.gflow_profiles else ()
        except ValueError as exc:
            parser.error(str(exc))
        return worker(args.worker, args.cdp, args.profile, args.offline_test, args.image_model, args.metadata_model,
                      metadata_provider=args.metadata_provider, metadata_chain=args.metadata_chain,
                      temperature=args.temperature,
                      top_p=args.top_p, max_images=args.max_images, max_workers=args.max_workers,
                      local_queue=args.local_queue, generation_route=args.generation_route,
                      text_encoder=args.local_text_encoder, image_quant=args.local_image_model,
                      image_thinking_level=args.image_thinking_level, upload_platform=args.upload_platform,
                      gflow_pacing=pacing, gflow_fallback=args.gflow_fallback, gflow_profiles=parsed_profiles,
                      gflow_browser_visibility=args.gflow_browser_visibility,
                      gflow_browser_engine=args.gflow_browser_engine,
                      gflow_transport=args.gflow_transport,
                      gflow_reuse_project=not args.gflow_no_reuse_project,
                      recovery_mode=args.recovery_mode, prepare_only=args.prepare_only)
    import tkinter as tk
    window = tk.Tk()
    icon = ROOT / "config" / "stock_manager.ico"
    if os.name == "nt" and icon.is_file():
        window.iconbitmap(default=str(icon))
    Desktop(window)
    window.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
