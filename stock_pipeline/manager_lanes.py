"""Independent generation lanes sharing the repository's production pipeline."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
import time

from .batch_manager import model_call_rows, preview_queues, run_manager
from .gflow_image import (
    DEFAULT_GFLOW_BROWSER_ENGINE,
    GFLOW_FALLBACK_LOCAL,
    GFLOW_FALLBACK_PAUSE,
    GFLOW_TRANSPORT_AUTO,
    GFLOW_VISIBILITY_AUTO,
)
from .local_image_test import (
    ANSI_ESCAPE,
    LOCAL_IMAGE_MODELS,
    STEP_LINE,
    STEPS,
    generate_local_image_bytes,
    local_command,
    run_sd_cli,
)
from .manager_queues import adopt_existing_finder_run, dreamstime_sources, runtime_queue, unnumbered_variant
from .manager_runtime import redactor
from .metadata_generator import (
    AUTO_METADATA_CHAIN_PRESET,
    NEMOTRON_VL_MODEL,
    NIM_METADATA_MODELS,
    NIM_METADATA_PRESET,
)
from .orchestrator import StockPipeline
from .registry import Registry, now_iso


def preview_for_route(root, commit_time, changes, route, *, upload_platform="adobe"):
    cloud, sources = preview_queues(root, commit_time, changes, upload_platform=upload_platform)
    if route == "cloud":
        return [{**row, "lanes": {"cloud": preview_lane(row)}} for row in cloud], sources
    local, _ = preview_queues(root, commit_time, changes, source_transform=local_sources,
                              upload_platform=upload_platform)
    if route == "local":
        return [{**row, "lanes": {"local": preview_lane(row)}} for row in local], sources
    local_rows = {row["source_file"]: row for row in local}
    combined = []
    for row in cloud:
        peer = None if row["upload_only"] else local_rows.get(row["source_file"])
        if peer is None:
            peer = {**row, "status": "", "selectable": False, "total": 0, "new_images": 0,
                    "generated": 0, "uploaded": 0, "error": ""}
        combined.append({**row, "selectable": row["selectable"] or peer["selectable"],
                         "total": row["total"] + peer["total"],
                         "new_images": row["new_images"] + peer["new_images"],
                         "lanes": {"cloud": preview_lane(row), "local": preview_lane(peer)},
                         "error": row["error"] or peer["error"]})
    return combined, sources


def preview_lane(row):
    return {key: row[key] for key in ("status", "selectable", "total", "new_images", "generated", "uploaded", "backfill")}


def preview_for_platforms(root, commit_time, changes, route, *, upload_platform="adobe"):
    rows, sources = preview_for_route(root, commit_time, changes, route, upload_platform=upload_platform)
    other_platform = "dreamstime" if upload_platform == "adobe" else "adobe"
    other_rows, _ = preview_for_route(root, commit_time, changes, route, upload_platform=other_platform)
    other_by_path = {row["source_file"]: row["lanes"] for row in other_rows}
    for row in rows:
        row["platform_progress"] = {
            upload_platform: row["lanes"],
            other_platform: other_by_path.get(row["source_file"], {}),
        }
    return rows, sources


def local_sources(sources):
    result = []
    for source in sources:
        if source.upload_only:
            continue
        if source.error or source.example or source.data is None or source.duplicate:
            result.append(replace(source))
            continue
        result.append(unnumbered_variant(source, "TF_LOCAL_"))
    return result


class LocalStockPipeline(StockPipeline):
    image_generation_provider = "local"

    def __init__(self, *, should_stop, text_encoder=None, image_quant="Q4", local_gpu_lock=None, **kwargs):
        self.should_stop = should_stop
        self.text_encoder = text_encoder
        self.image_quant = image_quant
        self.local_gpu_lock = local_gpu_lock
        self.local_started = 0
        self.local_step = 0
        kwargs.update(image_model=LOCAL_IMAGE_MODELS[image_quant], image_generate_bytes=self.generate_local)
        super().__init__(**kwargs)

    def process_asset(self, asset, **kwargs):
        self.local_aid = asset["asset_id"]
        self.local_step = 0
        self.local_started = time.monotonic()
        return super().process_asset(asset, **kwargs)

    def _emit_progress(self, asset_id, message, *, stage=None):
        if stage is not None and self.asset_stage is not None:
            self.asset_stage(asset_id, stage, local=True, step=self.local_step, steps=STEPS,
                             elapsed_seconds=time.monotonic() - self.local_started)
        super()._emit_progress(asset_id, message)

    def generate_local(self, *, prompt, aspect_ratio, resolution, **_kwargs):
        def on_stage(stage, *, step, steps, elapsed_seconds):
            self.local_step = step
            if self.asset_stage is not None:
                self.asset_stage(self.local_aid, stage, local=True, step=step, steps=steps,
                                 elapsed_seconds=elapsed_seconds)

        return generate_local_image_bytes(
            project_root=self.project_root,
            work_dir=self._asset_dir(self.local_aid),
            prompt=prompt,
            aspect_ratio=aspect_ratio,
            resolution=resolution,
            text_encoder=self.text_encoder,
            image_quant=self.image_quant,
            should_stop=self.should_stop,
            on_stage=on_stage,
            on_line=lambda line: super(LocalStockPipeline, self)._emit_progress(self.local_aid, line),
            command_builder=local_command,
            runner=run_sd_cli,
            gpu_lock=self.local_gpu_lock,
        )


def run_lanes(root, commit, commit_time, run_dir, sources, *, route, emit, should_stop, stop_file,
              cdp, profile, image_model, metadata_model, metadata_provider, temperature, top_p,
              max_images, max_workers, selected_by_lane=None, text_encoder=None, image_quant="Q4",
              image_thinking_level=None, manager=run_manager, upload_platform="adobe", gflow_pacing=None,
              metadata_chain=None, gflow_fallback=GFLOW_FALLBACK_PAUSE, gflow_profiles=None,
              gflow_browser_visibility=GFLOW_VISIBILITY_AUTO,
              gflow_browser_engine=DEFAULT_GFLOW_BROWSER_ENGINE,
              gflow_transport=GFLOW_TRANSPORT_AUTO,
              gflow_reuse_project=True,
              prepare_only=False,
              prefer_gflow=None,
              gflow_only: bool = False,
              skip_upload: bool = False):
    lanes = ("cloud", "local") if route == "both" else (route,)
    if prepare_only and route != "local":
        raise ValueError("Only the Local route supports preparation without upload.")
    plans = {lane: [source for source in sources
                    if selected_by_lane is None or source.source_file in selected_by_lane[lane]] for lane in lanes}
    if plans.get("local") and not cdp and not prepare_only:
        cdp = "http://127.0.0.1:9222"
    if "local" in plans:
        plans["local"] = local_sources(plans["local"])
    # Allocate every lane's identifiers before concurrent registry writes begin.
    redact = redactor(root)
    with Registry(root / "data/stock_pipeline.sqlite") as registry:
        if upload_platform == "dreamstime":
            plans = {lane: dreamstime_sources(registry, planned) for lane, planned in plans.items()}
        for planned in plans.values():
            for source in planned:
                if not (source.error or source.example or source.baseline or source.duplicate):
                    try:
                        adopt_existing_finder_run(registry, source)
                        runtime_queue(root, registry, source)
                    except Exception as exc:
                        source.error = redact(exc)
    event_lock = Lock()
    upload_lock = Lock()
    local_gpu_lock = Lock()
    metadata_fallback = Event() if metadata_model == NEMOTRON_VL_MODEL else None
    is_chain = bool(metadata_chain) or metadata_model == AUTO_METADATA_CHAIN_PRESET or metadata_provider == AUTO_METADATA_CHAIN_PRESET
    nim_unavailable = (
        {model: Event() for model in NIM_METADATA_MODELS}
        if (metadata_model == NIM_METADATA_PRESET or is_chain)
        else None
    )
    metadata_unavailable = (
        {key: Event() for key in ("codex_cli", "agy_cli", "vertex:gemini-4-hydrogen", "vertex:gemini-3.8-flash")}
        if is_chain
        else None
    )

    @contextmanager
    def upload_slot(on_wait):
        acquired = upload_lock.acquire(blocking=False)
        try:
            if not acquired and not should_stop():
                on_wait()
                while not acquired and not should_stop():
                    acquired = upload_lock.acquire(timeout=0.2)
            yield acquired
        finally:
            if acquired:
                upload_lock.release()

    def send(lane, event):
        with event_lock:
            if event.get("message"):
                with (run_dir / "activity.log").open("a", encoding="utf-8") as stream:
                    stream.write(f"{event.get('time', now_iso())} [{lane}] {event['message']}\n")
            emit({**event, "lane": lane})

    def run(lane):
        directory = run_dir / lane
        directory.mkdir()
        options = dict(should_stop=should_stop, emit=lambda event: send(lane, event),
                       stop_file=stop_file, sources=plans[lane], max_images=max_images,
                       max_workers=max_workers if lane == "cloud" else 1,
                       temperature=temperature, top_p=top_p, cdp=cdp, profile=profile,
                       metadata_model=metadata_model, metadata_provider=metadata_provider)
        if route == "both":
            options["upload_slot"] = upload_slot
        if prepare_only:
            options["prepare_only"] = True
        if upload_platform != "adobe":
            options["upload_platform"] = upload_platform
        if metadata_fallback is not None:
            options["metadata_fallback"] = metadata_fallback
        if nim_unavailable is not None:
            options["nim_unavailable"] = nim_unavailable
        if metadata_chain is not None:
            options["metadata_chain"] = metadata_chain
        if metadata_unavailable is not None:
            options["metadata_unavailable"] = metadata_unavailable
        if skip_upload:
            options["skip_upload"] = True
        if lane == "local":
            options.update(pipeline_factory=lambda **kwargs: LocalStockPipeline(
                               should_stop=should_stop, text_encoder=text_encoder, image_quant=image_quant,
                               local_gpu_lock=local_gpu_lock, **kwargs),
                           image_model=LOCAL_IMAGE_MODELS[image_quant], receipt_subdir="local")
        else:
            effective_prefer_gflow = bool(image_model) if prefer_gflow is None else bool(prefer_gflow)
            options.update(image_model=image_model, prefer_gflow=effective_prefer_gflow)
            if gflow_only:
                options["gflow_only"] = True
            if gflow_pacing is not None:
                options["gflow_pacing"] = gflow_pacing
            if gflow_profiles:
                options["gflow_profiles"] = gflow_profiles
            if gflow_browser_visibility != GFLOW_VISIBILITY_AUTO:
                options["gflow_browser_visibility"] = gflow_browser_visibility
            if gflow_browser_engine != DEFAULT_GFLOW_BROWSER_ENGINE:
                options["gflow_browser_engine"] = gflow_browser_engine
            if gflow_transport != GFLOW_TRANSPORT_AUTO:
                options["gflow_transport"] = gflow_transport
            if not gflow_reuse_project:
                options["gflow_reuse_project"] = False
            if gflow_fallback != GFLOW_FALLBACK_PAUSE or gflow_profiles:
                options["gflow_fallback"] = gflow_fallback
            if gflow_fallback == GFLOW_FALLBACK_LOCAL or gflow_profiles:
                options["local_gpu_lock"] = local_gpu_lock
            if image_thinking_level is not None:
                options["image_thinking_level"] = image_thinking_level
        try:
            return manager(root, commit, commit_time, directory, **options)
        except Exception as exc:
            report = {"status": "FAILED", "last_error": redact(exc)}
            send(lane, {"report": report})
            return report

    reports = {}
    for lane in lanes:
        if not plans[lane]:
            reports[lane] = {"status": "NO_WORK"}
            send(lane, {"report": reports[lane]})
    with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
        pending = {pool.submit(run, lane): lane for lane in lanes if plans[lane]}
        for future in as_completed(pending):
            reports[pending[future]] = future.result()
    success = {"COMPLETE", "NO_WORK", "STOPPED", "LIMIT_REACHED", "PREPARED", "PAUSED_COOLDOWN"}
    lane_statuses = {report["status"] for report in reports.values()}
    status = "COMPLETE"
    if lane_statuses - success:
        status = "FAILED"
        if upload_platform == "dreamstime" and lane_statuses <= success | {"UPLOAD_INCOMPLETE"}:
            status = "UPLOAD_INCOMPLETE"
    elif "STOPPED" in lane_statuses:
        status = "STOPPED"
    elif "PAUSED_COOLDOWN" in lane_statuses:
        status = "PAUSED_COOLDOWN"
    elif "LIMIT_REACHED" in lane_statuses:
        status = "LIMIT_REACHED"
    elif prepare_only:
        status = "PREPARED" if "PREPARED" in lane_statuses else "NO_WORK"
    from .batch_manager import COUNTERS
    calls = Counter()
    for report in reports.values():
        for row in report.get("model_calls", []):
            for outcome in ("succeeded", "failed", "cancelled"):
                if count := row.get(outcome, 0):
                    calls[row["operation"], row["provider"], row["model"], outcome] += count
    return {**{key: sum(report.get(key, 0) for report in reports.values()) for key in COUNTERS},
            "status": status, "git_commit": commit, "lanes": reports, "upload_platform": upload_platform,
            "model_calls": model_call_rows(calls),
            "model_calls_persisted": True,
            "completed_at": now_iso(),
            "last_error": " | ".join(
                f"{lane}: {report['last_error']}" for lane, report in reports.items() if report.get("last_error"))}
