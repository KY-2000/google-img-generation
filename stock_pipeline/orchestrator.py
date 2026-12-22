from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Any, Callable, Sequence

from .cli_metadata import (
    AGY_CLI_PROVIDER,
    CLI_METADATA_PROVIDERS,
    CODEX_CLI_PROVIDER,
    expand_metadata_chain_routes,
)
from .contracts import validate_topic_queue
from .filenames import map_upload_filename
from .gflow_image import (
    GFLOW_LOCAL_FALLBACK_ENCODER,
    GFLOW_LOCAL_FALLBACK_QUANT,
    GFLOW_LOCAL_FALLBACK_RESOLUTION,
    GFLOW_MINIMUM_PIXELS,
    GFLOW_RESOLUTION,
    FlowSubmitUncertain,
    GFlowDeferred,
    GFlowImages,
)
from .image_generator import NANO_BANANA_3_MODEL, generate_original_image, save_original_image
from .image_qc import inspect_image
from .local_image_test import LOCAL_IMAGE_MODELS, LocalGenerationStopped
from .logging import AssetLogger
from .metadata_generator import (
    MISTRAL_LARGE_4_MODEL, NEMOTRON_VL_MODEL, NIM_METADATA_MODELS, NIM_METADATA_PRESET,
    generate_metadata_for_asset, parse_metadata_json,
)
from .metadata_validator import DEFAULT_MIN_KEYWORDS, enrich_metadata, parse_categories, validate_metadata
from .pipeline import process_batch
from .prompt_builder import render_image_prompt_file
from .registry import Registry, now_iso
from .staging import stage_ready_assets


FLASH_METADATA_FALLBACK = ("vertex", "gemini-3.8-flash")
HYDROGEN_METADATA_FALLBACK = ("vertex", "gemini-4-hydrogen")


class StockPipeline:
    image_generation_provider = "vertex"

    def __init__(
        self, *, project_root: Path, registry: Registry,
        image_generate_bytes: Callable[..., bytes] | None = None,
        gflow: GFlowImages | None = None,
        metadata_generate_text: Callable[..., str] | None = None,
        image_model: str = "gemini-3-pro-image-preview",
        metadata_provider: str = "google",
        metadata_model: str = "gemini-2.5-flash",
        minimum_resolution: int | None = None,
        temperature: float = 1.0, top_p: float = 0.95,
        image_thinking_level: str | None = None,
        max_attempts: int = 4, retry_initial_wait: float = 1.0,
        progress: Callable[[str], None] | None = None,
        usage_recorder: Callable[..., Any] | None = None,
        model_call_recorder: Callable[[str, str, str, str], None] | None = None,
        config: dict[str, Any] | None = None,
        redact_error: Callable[[str], str] = str,
        metadata_fallback: Event | None = None,
        nim_unavailable: dict[str, Event] | None = None,
        metadata_chain: Sequence[str] | None = None,
        metadata_unavailable: dict[str, Event] | None = None,
        cli_metadata_options: dict[str, str] | None = None,
        on_image_rate_limit: Callable[[str], bool] | None = None,
        asset_stage: Callable[..., None] | None = None,
        metadata_platform: str = "adobe",
        local_fallback_generate: Callable[..., bytes] | None = None,
        local_fallback_model: str | None = None,
        local_fallback_encoder: str = GFLOW_LOCAL_FALLBACK_ENCODER,
        local_fallback_resolution: str = GFLOW_LOCAL_FALLBACK_RESOLUTION,
    ):
        self.project_root = project_root
        self.registry = registry
        self.image_generate_bytes = image_generate_bytes
        self.gflow = gflow
        self.local_fallback_generate = local_fallback_generate
        self.local_fallback_model = local_fallback_model or LOCAL_IMAGE_MODELS[GFLOW_LOCAL_FALLBACK_QUANT]
        self.local_fallback_encoder = local_fallback_encoder
        self.local_fallback_resolution = local_fallback_resolution
        self.metadata_generate_text = metadata_generate_text
        self.image_model = image_model
        self.metadata_provider = metadata_provider
        self.metadata_model = metadata_model
        self.metadata_platform = metadata_platform
        self.metadata_chain = list(metadata_chain) if metadata_chain else None
        self.cli_metadata_options = dict(cli_metadata_options or {})
        self._metadata_fallback = metadata_fallback if metadata_fallback is not None else Event()
        self._nim_unavailable = nim_unavailable if nim_unavailable is not None else {
            model: Event() for model in NIM_METADATA_MODELS
        }
        self._metadata_unavailable = metadata_unavailable if metadata_unavailable is not None else {}
        self.on_image_rate_limit = on_image_rate_limit
        self.asset_stage = asset_stage
        config = config or {}
        image_config = config.get("image", {})
        metadata_config = config.get("metadata", {})
        adobe_config = config.get("adobe", {})
        self.minimum_resolution = minimum_resolution or int(image_config.get("minimum_resolution", 2048))
        self.aspect_ratio = str(image_config.get("aspect_ratio", "1:1"))
        self.resolution = str(image_config.get("resolution", "2K"))
        self.max_title_chars = int(metadata_config.get("max_title_chars", 70))
        self.min_expected_keywords = int(metadata_config.get("min_expected_keywords", DEFAULT_MIN_KEYWORDS))
        self.hard_max_keywords = int(metadata_config.get("hard_max_keywords", 49))
        self.max_filename_chars = int(adobe_config.get("max_filename_chars", 30))
        self.temperature = temperature
        self.image_thinking_level = image_thinking_level
        self.top_p = top_p
        self.max_attempts = max_attempts
        self.retry_initial_wait = retry_initial_wait
        self.progress = progress
        self.redact_error = redact_error
        self.usage_recorder = usage_recorder
        self.model_call_recorder = model_call_recorder
        self._image_client: Any = None
        self._global_image_client: Any = None
        self._metadata_client: Any = None
        self._metadata_clients: dict[str, Any] = {}
        self.source_root = Path(__file__).resolve().parents[1]

    def _emit_progress(self, asset_id: str, message: str, *, stage: str | None = None) -> None:
        if stage is not None and self.asset_stage is not None:
            self.asset_stage(asset_id, stage)
        if self.progress is not None:
            self.progress(f"[{asset_id}] {message}")

    def _record_usage(
        self,
        *,
        asset_id: str,
        operation: str,
        provider: str,
        model: str,
        usage: dict[str, int | float],
        resolution: str | None = None,
    ) -> None:
        if self.usage_recorder is not None:
            self.usage_recorder(
                asset_id=asset_id,
                operation=operation,
                provider=provider,
                model=model,
                usage=usage,
                resolution=resolution,
            )

    def _record_model_call(
        self,
        operation: str,
        provider: str,
        model: str,
        outcome: str,
        *,
        asset_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        normalized_provider = "vertex" if provider == "google" else provider
        if hasattr(self.registry, "record_model_call"):
            self.registry.record_model_call(
                operation=operation,
                provider=normalized_provider,
                model=model,
                outcome=outcome,
                asset_id=asset_id,
                run_id=run_id,
            )
        if self.model_call_recorder is not None:
            self.model_call_recorder(operation, normalized_provider, model, outcome)

    def _record_asset_event(
        self,
        asset_id: str,
        event_type: str,
        *,
        run_id: str | None = None,
        platform: str | None = None,
        detail: str | None = None,
    ) -> None:
        if hasattr(self.registry, "record_asset_event"):
            self.registry.record_asset_event(
                asset_id,
                event_type,
                run_id=run_id,
                platform=platform,
                detail=detail,
            )

    def _show_countdown(self, asset_id: str, key: str, label: str, deadline: float | None) -> None:
        if self.asset_stage is not None:
            self.asset_stage(asset_id, "countdown", key=key, label=label, deadline=deadline)

    def _with_retries(self, operation: Callable[[], Any], logger: AssetLogger, step: str, *,
                      on_failure: Callable[[], None],
                      fallback_on_429: bool = False) -> Any:
        import main as legacy

        wait_seconds = self.retry_initial_wait
        for attempt in range(1, self.max_attempts + 1):
            try:
                return operation()
            except Exception as exc:
                on_failure()
                rate_limited = (
                    step == "image_generation" and self.on_image_rate_limit is not None
                    and getattr(exc, "code", None) == 429
                )
                asset_id = logger.asset_dir.name
                first_rate_limit = rate_limited and self.on_image_rate_limit(asset_id)
                fall_back = fallback_on_429 and getattr(exc, "code", None) == 429
                retry = not (rate_limited or fall_back) and legacy.is_retryable_error(exc) and attempt < self.max_attempts
                error = self.redact_error(str(exc))
                logger.event(
                    f"{step}_attempt_failed", attempt=attempt, error=error,
                    retry_wait_seconds=wait_seconds if retry else None,
                )
                self._emit_progress(
                    asset_id,
                    f"{step.replace('_', ' ')} attempt {attempt} failed: {error}",
                )
                if first_rate_limit:
                    self._emit_progress(asset_id, "Vertex AI image generation returned HTTP 429; stopping after active assets")
                if not retry:
                    raise
                if wait_seconds:
                    key = f"{asset_id}:{step}"
                    label = f"{asset_id} · {step.replace('_', ' ').capitalize()} retry"
                    self._show_countdown(asset_id, key, label, time.monotonic() + wait_seconds)
                    try:
                        time.sleep(wait_seconds)
                    finally:
                        self._show_countdown(asset_id, key, "", None)
                wait_seconds *= 2
        raise RuntimeError(f"{step} failed after {self.max_attempts} attempts")

    def _asset_dir(self, asset_id: str) -> Path:
        return self.project_root / "output" / "assets" / asset_id

    def _resource(self, relative: str) -> Path:
        local = self.project_root / relative
        return local if local.exists() else self.source_root / relative

    def _get_image_client(self) -> Any:
        if self.image_generate_bytes is not None:
            return object()
        if self.image_model.rsplit("/", 1)[-1] == NANO_BANANA_3_MODEL:
            import main as legacy

            if self._global_image_client is None:
                self._global_image_client = legacy.build_global_vertex_client(self.project_root)
            return self._global_image_client
        return self._get_google_client()

    def _get_google_client(self) -> Any:
        import main as legacy
        if self._image_client is None:
            mode = legacy.get_google_auth_mode(self.project_root)
            if mode == "adc":
                config = legacy.get_vertex_ai_config(self.project_root)
                self._image_client = legacy.build_google_client(project=config["project"], location=config["location"])
            elif mode == "api_key":
                self._image_client = legacy.build_google_client(api_key=legacy.get_google_api_key(self.project_root))
            else:
                raise ValueError(f"unsupported GOOGLE_AUTH_MODE: {mode}")
        return self._image_client

    def _get_metadata_client(self, provider: str) -> Any:
        if self.metadata_generate_text is not None:
            return object()
        if provider in CLI_METADATA_PROVIDERS:
            return None
        if provider in {"google", "vertex"}:
            return self._get_google_client()
        import main as legacy
        if provider not in self._metadata_clients:
            if provider == "gemini-developer":
                self._metadata_clients[provider] = legacy.build_gemini_developer_client(self.project_root)
            elif provider == "openrouter":
                self._metadata_clients[provider] = legacy.build_openrouter_metadata_client(
                    legacy.get_openrouter_api_key(self.project_root)
                )
            elif provider == "nim":
                self._metadata_clients[provider] = legacy.build_nim_metadata_client(
                    legacy.get_nim_api_key(self.project_root)
                )
            else:
                raise ValueError(f"unsupported metadata provider: {provider}")
            self._metadata_client = self._metadata_clients[provider]
        return self._metadata_clients[provider]

    def _manifest(self, asset_id: str) -> None:
        asset = self.registry.get_asset(asset_id)
        fields = (
            "asset_id", "theme", "domain", "topic_score", "topic_bucket",
            "topic_finder_version", "image_prompt_version", "metadata_prompt_version",
            "image_model", "metadata_model", "status",
        )
        manifest = {field: asset[field] for field in fields}
        if asset.get("image_provider"):
            manifest["image_provider"] = asset["image_provider"]
        if asset.get("asset_type") == "commercial_background" or asset.get("aspect_ratio"):
            manifest.update(json.loads(asset["asset_config_json"]))
        if asset.get("image_provider") == "gflow":
            if "resolution" in manifest:
                manifest["queue_resolution"] = manifest["resolution"]
            manifest["resolution"] = GFLOW_RESOLUTION
        elif asset.get("image_provider") == "local":
            if "resolution" in manifest and manifest["resolution"] != self.local_fallback_resolution:
                manifest["queue_resolution"] = manifest["resolution"]
            manifest["resolution"] = self.local_fallback_resolution
        (self._asset_dir(asset_id) / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    def refresh_manifests(self, asset_ids: list[str]) -> None:
        for asset_id in asset_ids:
            self._manifest(asset_id)

    def process_asset(
        self, asset: dict[str, Any], *, force_image: bool = False,
        force_metadata: bool = False, skip_image_generation: bool = False,
        skip_metadata: bool = False, reserve_image: Callable[[], bool] | None = None,
    ) -> None:
        asset_id = asset["asset_id"]
        asset_dir = self._asset_dir(asset_id)
        asset_dir.mkdir(parents=True, exist_ok=True)
        dreamstime = self.metadata_platform == "dreamstime"
        if dreamstime:
            from tools.prepare_dreamstime_csv import (
                METADATA_FILENAME, METADATA_VERSION, MIN_SR_PRICE_USD, SYSTEM_PROMPT,
                load_categories, make_row, store_metadata,
            )

            dreamstime_path = asset_dir / METADATA_FILENAME
            if force_image or force_metadata:
                dreamstime_path.unlink(missing_ok=True)
        logger = AssetLogger(asset_dir)
        current = self.registry.get_asset(asset_id)
        run_id = current.get("run_id")
        was_image_qc_failed = current["status"] == "IMAGE_QC_FAILED"
        image_generated_this_call = False
        repair_reason = None
        background = current.get("asset_type") == "commercial_background"
        explicit_aspect = str(current.get("aspect_ratio") or "").strip() or None
        aspect_ratio = explicit_aspect if explicit_aspect else self.aspect_ratio
        check_explicit_aspect = background or bool(explicit_aspect and explicit_aspect != "1:1")
        self._emit_progress(asset_id, f"processing status={current['status']}", stage="preparing")
        if force_image and current["generation_prompt"]:
            self.registry.reset_for_image(asset_id)
            current = self.registry.get_asset(asset_id)

        if force_metadata and current["image_path"]:
            self.registry.reset_for_metadata(asset_id)
            current = self.registry.get_asset(asset_id)

        if current["status"] == "FAILED":
            if current["image_path"] and Path(current["image_path"]).exists():
                # A saved image may have failed QC, not metadata. Always recheck
                # it before allowing downstream work; never regenerate on resume.
                self.registry.transition(asset_id, "IMAGE_READY")
            elif (current["error"] or "").startswith(FlowSubmitUncertain.PREFIX):
                raise FlowSubmitUncertain(current["error"])
            elif current["generation_prompt"]:
                self.registry.reset_for_image(asset_id)
            current = self.registry.get_asset(asset_id)
        elif current["status"] == "IMAGE_QC_FAILED":
            self.registry.transition(asset_id, "IMAGE_READY")
            current = self.registry.get_asset(asset_id)
        elif current["status"] == "METADATA_QC_FAILED":
            repair_reason = current["error"] or "The previous metadata failed quality checks."
            self.registry.transition(asset_id, "METADATA_PENDING")
            current = self.registry.get_asset(asset_id)
        elif current["status"] == "IMAGE_GENERATING":
            if current["image_path"] and Path(current["image_path"]).exists():
                if not current["generated_at"]:
                    written_at = datetime.fromtimestamp(Path(current["image_path"]).stat().st_mtime, timezone.utc)
                    self.registry.update_asset(asset_id, generated_at=written_at.isoformat())
                self.registry.transition(asset_id, "IMAGE_READY")
            else:
                self.registry.reset_for_image(asset_id)
            current = self.registry.get_asset(asset_id)
        elif current["status"] == "STAGED":
            self.registry.transition(asset_id, "READY_TO_UPLOAD")
            current = self.registry.get_asset(asset_id)

        if skip_metadata and current["status"] == "METADATA_PENDING":
            self._manifest(asset_id)
            return

        if current["status"] in {"QUEUED", "FAILED"}:
            self._emit_progress(asset_id, "prompt 1/1 started type=image_generation")
            started = time.perf_counter()
            prompt = render_image_prompt_file(self._resource("config/prompts/image_prompt_v1.txt"), current)
            (asset_dir / "generation_prompt.txt").write_text(prompt + "\n", encoding="utf-8")
            self.registry.update_asset(
                asset_id, generation_prompt=prompt, image_prompt_version="DIRECT_V1" if background else "IMG_V1",
                image_model=self.image_model, metadata_prompt_version=METADATA_VERSION if dreamstime else "META_V2",
                metadata_model=self.metadata_model,
                upload_filename=map_upload_filename(asset_id, max_chars=self.max_filename_chars),
            )
            self.registry.transition(asset_id, "PROMPT_READY")
            logger.event("prompt_build", duration_seconds=round(time.perf_counter() - started, 3))
            self._emit_progress(
                asset_id,
                f"prompt 1/1 completed path={asset_dir / 'generation_prompt.txt'}",
            )
            current = self.registry.get_asset(asset_id)

        if current["status"] == "PROMPT_READY":
            if skip_image_generation or (reserve_image is not None and not reserve_image()):
                self._manifest(asset_id)
                return
            original_path = asset_dir / "original.png"
            image_begun = False

            def begin_image():
                nonlocal image_begun
                switched_local = (
                    self.gflow is not None
                    and self.local_fallback_generate is not None
                    and getattr(self.gflow, "switched_to_local", False)
                )
                active_model = self.local_fallback_model if switched_local else self.image_model
                self._emit_progress(asset_id, f"image 1/1 started model={active_model}", stage="image")
                # Record a new target before the request so resume can reuse an atomic write.
                # An older image left by an explicit force run is not that target.
                self.registry.update_asset(asset_id, image_model=active_model,
                                           image_path=str(original_path) if not original_path.exists() else None)
                self.registry.transition(asset_id, "IMAGE_GENERATING")
                image_begun = True
                self._record_asset_event(asset_id, "image_attempt", run_id=run_id, detail=active_model)

            started = time.perf_counter()
            flow_bytes = None
            used_local_fallback = False
            try:
                if self.gflow is None:
                    begin_image()
                else:
                    try:
                        flow_bytes = self.gflow.generate(
                            asset_id=asset_id, prompt=current["generation_prompt"], aspect_ratio=aspect_ratio,
                            thinking_level=self.image_thinking_level, begin=begin_image,
                            progress=lambda message: self._emit_progress(asset_id, message),
                            on_wait=lambda kind, label, deadline: self._show_countdown(
                                asset_id, f"gflow:{kind}",
                                f"{asset_id} · {label}" if label and kind in {"activity", "upscale"} else label,
                                deadline,
                            ),
                            on_result=lambda operation, outcome: self._record_model_call(
                                operation, "gflow", self.image_model, outcome,
                                asset_id=asset_id, run_id=run_id),
                        )
                    except GFlowDeferred:
                        if image_begun:
                            self.registry.reset_for_image(asset_id)
                        self._manifest(asset_id)
                        return
                if flow_bytes is not None:
                    self.registry.update_asset(asset_id, image_provider="gflow")
                    save_original_image(flow_bytes, original_path)
                elif self.gflow is not None and self.local_fallback_generate is not None:
                    used_local_fallback = True
                    fallback_model = self.local_fallback_model
                    fallback_resolution = self.local_fallback_resolution
                    self.registry.update_asset(asset_id, image_provider="local", image_model=fallback_model)
                    self._emit_progress(
                        asset_id,
                        f"image source=Local ({fallback_model}, encoder {self.local_fallback_encoder}): "
                        f"generating directly at {fallback_resolution}",
                    )
                    try:
                        local_bytes = self.local_fallback_generate(
                            asset_id=asset_id,
                            asset_dir=asset_dir,
                            prompt=current["generation_prompt"],
                            aspect_ratio=aspect_ratio,
                            resolution=fallback_resolution,
                            on_stage=lambda stage, **fields: (
                                self.asset_stage(asset_id, stage, local=True, **fields)
                                if self.asset_stage is not None else None
                            ),
                            on_line=lambda message: self._emit_progress(asset_id, message),
                        )
                        save_original_image(local_bytes, original_path)
                    except LocalGenerationStopped as exc:
                        if exc.started:
                            self._record_model_call(
                                "image_generation", "local", fallback_model, "cancelled",
                                asset_id=asset_id, run_id=run_id)
                        elif self.gflow.on_defer is not None:
                            self.gflow.on_defer()
                        if image_begun:
                            self.registry.reset_for_image(asset_id)
                        self._manifest(asset_id)
                        return
                    except Exception:
                        self._record_model_call(
                            "image_generation", "local", fallback_model, "failed",
                            asset_id=asset_id, run_id=run_id)
                        raise
                    self._record_model_call(
                        "image_generation", "local", fallback_model, "succeeded",
                        asset_id=asset_id, run_id=run_id)
                else:
                    api_resolution = current["resolution"] if background else self.resolution
                    if self.gflow is not None:
                        self.registry.update_asset(asset_id, image_provider="vertex")
                        self._emit_progress(asset_id, f"image source=Vertex AI API: generating at {api_resolution}")
                    image_client = self._get_image_client()
                    generator = self.image_generate_bytes
                    if generator is None:
                        import main as legacy
                        generator = legacy.generate_image_bytes
                    self._with_retries(
                        lambda: generate_original_image(
                            generate_bytes=generator, client=image_client,
                            prompt=current["generation_prompt"], model=self.image_model,
                            output_path=original_path, temperature=self.temperature, top_p=self.top_p,
                            aspect_ratio=aspect_ratio, resolution=api_resolution,
                            thinking_level=self.image_thinking_level,
                            usage_callback=(
                                lambda usage: self._record_usage(
                                    asset_id=asset_id, operation="image_generation", provider="vertex",
                                    model=self.image_model, usage=usage, resolution=api_resolution,
                                )
                            ) if self.usage_recorder is not None else None,
                        ),
                        logger, "image_generation",
                        on_failure=lambda: self._record_model_call(
                            "image_generation", self.image_generation_provider, self.image_model, "failed",
                            asset_id=asset_id, run_id=run_id),
                    )
                    self._record_model_call(
                        "image_generation", self.image_generation_provider, self.image_model, "succeeded",
                        asset_id=asset_id, run_id=run_id,
                    )
                self.registry.update_asset(asset_id, image_path=str(original_path), generated_at=now_iso())
                self.registry.transition(asset_id, "IMAGE_READY")
                image_generated_this_call = True
            except Exception as exc:
                if image_begun:
                    self._record_asset_event(
                        asset_id, "image_failed", run_id=run_id, detail=self.redact_error(str(exc)),
                    )
                raise
            logger.event("image_generation", duration_seconds=round(time.perf_counter() - started, 3))
            if flow_bytes is not None:
                source = f" source=gflow resolution={GFLOW_RESOLUTION}"
            elif used_local_fallback:
                source = f" source=local model={self.local_fallback_model} resolution={self.local_fallback_resolution}"
            else:
                source = ""
            self._emit_progress(asset_id, f"image 1/1 completed{source} path={original_path}")
            current = self.registry.get_asset(asset_id)

        if current["status"] == "IMAGE_READY":
            provider = current.get("image_provider")
            source = {"gflow": "gflow", "vertex": "Vertex AI API", "local": "Local MiniMax H3"}.get(provider)
            self._emit_progress(asset_id, f"image QC started source={source}" if source else "image QC started",
                                stage="qc")
            started = time.perf_counter()
            from_gflow = provider == "gflow"
            qc = inspect_image(asset_id, Path(current["image_path"]), self.minimum_resolution,
                               aspect_ratio=aspect_ratio if check_explicit_aspect else None,
                               minimum_pixels=GFLOW_MINIMUM_PIXELS if from_gflow else None)
            (asset_dir / "qc.json").write_text(json.dumps(qc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            logger.event("image_qc", duration_seconds=round(time.perf_counter() - started, 3))
            if not all((qc["image_valid"], qc["aspect_ratio_valid"] if check_explicit_aspect else qc["square"], qc["resolution_valid"], qc["format_valid"])):
                edge = "long edge" if check_explicit_aspect else "each edge"
                minimum = "4,000,000 pixels" if from_gflow else f"{edge}={self.minimum_resolution}px"
                error = (f"image QC failed: actual={qc.get('width', '?')}x{qc.get('height', '?')}; "
                         f"expected={'aspect ratio ' + aspect_ratio if check_explicit_aspect else 'square'}, "
                         f"minimum {minimum}; "
                         "original preserved; resume will recheck without regenerating")
                self.registry.transition(asset_id, "IMAGE_QC_FAILED", error=error)
                self._record_asset_event(asset_id, "image_failed", run_id=run_id, detail=error)
                self._emit_progress(asset_id, error)
                raise ValueError(f"{asset_id}: {error}")
            self.registry.transition(asset_id, "METADATA_PENDING")
            if image_generated_this_call or was_image_qc_failed:
                self._record_asset_event(
                    asset_id, "image_succeeded", run_id=run_id, detail=current.get("image_model") or self.image_model,
                )
            self._emit_progress(asset_id, "image QC completed")
            current = self.registry.get_asset(asset_id)

        if skip_metadata and current["status"] == "METADATA_PENDING":
            self._manifest(asset_id)
            return

        if current["status"] == "METADATA_PENDING":
            cached_raw = None
            metadata_platform = "dreamstime" if dreamstime else "adobe"
            if dreamstime:
                categories = load_categories(self.project_root)
                category_text = "\n".join(f"{code} {name}" for code, name in categories.items())
                system_prompt = SYSTEM_PROMPT
                if dreamstime_path.is_file():
                    cached_raw = dreamstime_path.read_text(encoding="utf-8")
            else:
                category_text = self._resource("category-code.txt").read_text(encoding="utf-8").strip()
                system_prompt = self._resource("config/prompts/metadata_v2.txt").read_text(encoding="utf-8").strip()
            generator = self.metadata_generate_text or generate_metadata_for_asset
            metadata_phase = "Dreamstime metadata prompt 1/1" if dreamstime else "metadata prompt 1/1"
            custom_chain = bool(self.metadata_chain)
            nim_chain = (not custom_chain) and self.metadata_provider == "nim" and self.metadata_model == NIM_METADATA_PRESET
            adobe_nim_chain = nim_chain and not dreamstime

            def request_metadata(provider: str, model: str, prompt: str) -> str:
                self.registry.update_asset(asset_id, metadata_model=model)
                self._emit_progress(asset_id, f"{metadata_phase} · {model} started provider={provider}",
                                    stage="metadata")
                metadata_kwargs = dict(
                    client=self._get_metadata_client(provider), provider=provider,
                    image_path=Path(current["image_path"]), theme=current["theme"],
                    generation_prompt=current["generation_prompt"], category_list=category_text,
                    system_prompt=prompt, model=model,
                    temperature=0.2, top_p=0.9, asset_id=asset_id,
                    project_root=self.project_root,
                )
                if dreamstime:
                    metadata_kwargs["platform"] = "Dreamstime"
                if provider == "nim" and self.metadata_generate_text is None:
                    metadata_kwargs["response_progress"] = lambda message: self._emit_progress(asset_id, message)
                if provider in CLI_METADATA_PROVIDERS and self.metadata_generate_text is None:
                    effort_key = "codex_effort" if provider == CODEX_CLI_PROVIDER else "agy_effort"
                    if self.cli_metadata_options.get(effort_key):
                        metadata_kwargs["effort"] = self.cli_metadata_options[effort_key]
                if self.usage_recorder is not None:
                    metadata_kwargs["usage_callback"] = lambda usage: self._record_usage(
                        asset_id=asset_id, operation="metadata_generation", provider=provider, model=model,
                        usage=usage,
                    )
                return self._with_retries(
                    lambda: generator(**metadata_kwargs), logger, "metadata_generation",
                    on_failure=lambda: self._record_model_call(
                        "metadata_generation", provider, model, "failed",
                        asset_id=asset_id, run_id=run_id),
                    fallback_on_429=(
                        custom_chain
                        or (provider == "nim" and (nim_chain or model == NEMOTRON_VL_MODEL))
                        or (adobe_nim_chain and (provider, model) == HYDROGEN_METADATA_FALLBACK)
                    ),
                )

            validation_error = None
            last_provider_error = None
            metadata_used_cache = False
            metadata_succeeded_model = self.metadata_model
            attempts = 1 if repair_reason else 2
            routes = [(self.metadata_provider, self.metadata_model)] * attempts
            if custom_chain:
                routes = expand_metadata_chain_routes(
                    self.metadata_chain or (),
                    platform=self.metadata_platform,
                    codex_model=self.cli_metadata_options.get("codex_model", ""),
                    agy_model=self.cli_metadata_options.get("agy_model", ""),
                )
                if len(routes) == 1:
                    routes = routes * attempts
            elif nim_chain:
                routes = [("nim", model) for model in NIM_METADATA_MODELS
                          if not adobe_nim_chain or model != MISTRAL_LARGE_4_MODEL]
                if adobe_nim_chain:
                    routes.append(HYDROGEN_METADATA_FALLBACK)
                routes.extend([FLASH_METADATA_FALLBACK] * attempts)

            def _is_route_unavailable(provider: str, model: str) -> bool:
                if provider == "nim" and model in self._nim_unavailable and self._nim_unavailable[model].is_set():
                    return True
                if provider in self._metadata_unavailable and self._metadata_unavailable[provider].is_set():
                    return True
                route_key = f"{provider}:{model}"
                if route_key in self._metadata_unavailable and self._metadata_unavailable[route_key].is_set():
                    return True
                return False

            try:
                for route_idx, (provider, model) in enumerate(routes):
                    if (nim_chain or custom_chain) and _is_route_unavailable(provider, model):
                        continue
                    if not custom_chain and self._metadata_fallback.is_set():
                        provider, model = FLASH_METADATA_FALLBACK
                    prompt = system_prompt
                    if repair_reason:
                        self._emit_progress(asset_id, f"Repairing metadata on the saved image: {repair_reason}")
                        prompt += (
                            f"\n\nA previous attempt failed validation: {repair_reason}\n"
                            "Re-assess the actual image and write a fresh title and keyword list. "
                            "Use visually supported details and remove overlapping terms and inferred context."
                        )
                        if not dreamstime:
                            prompt += " Reassess all QC flags honestly after revising the metadata."
                    started = time.perf_counter()
                    used_cache = cached_raw is not None
                    if used_cache:
                        raw, cached_raw = cached_raw, None
                        self._emit_progress(asset_id, "Using saved Dreamstime metadata")
                    else:
                        try:
                            raw = request_metadata(provider, model, prompt)
                        except Exception as exc:
                            code = getattr(exc, "code", None)
                            if custom_chain:
                                last_provider_error = exc
                                if provider == "nim" and code in {403, 404, 410, 429} and model in self._nim_unavailable:
                                    self._nim_unavailable[model].set()
                                elif provider in CLI_METADATA_PROVIDERS and getattr(exc, "cli_unavailable", False):
                                    self._metadata_unavailable.setdefault(provider, Event()).set()
                                elif provider == "vertex" and code in {429, 503}:
                                    self._metadata_unavailable.setdefault(f"{provider}:{model}", Event()).set()
                                has_remaining = any(
                                    not _is_route_unavailable(np, nm) for np, nm in routes[route_idx + 1:]
                                )
                                if has_remaining:
                                    self._emit_progress(
                                        asset_id,
                                        f"Metadata route {provider} ({model}) failed; trying next configured provider",
                                    )
                                    continue
                                raise
                            if nim_chain and provider == "nim":
                                if code in {403, 404, 410, 429}:
                                    self._nim_unavailable[model].set()
                                self._emit_progress(asset_id, f"NIM model {model} failed; trying the next metadata model")
                                continue
                            if adobe_nim_chain and (provider, model) == HYDROGEN_METADATA_FALLBACK:
                                self._emit_progress(asset_id, f"{model} failed; trying gemini-3.8-flash (Vertex AI)")
                                continue
                            if provider == "nim" and model == NEMOTRON_VL_MODEL and code == 429:
                                reason = "NVIDIA NIM returned HTTP 429"
                            elif (provider in {"google", "vertex", "gemini-developer"}
                                  and model.removeprefix("models/") == "gemini-4-hydrogen"
                                  and code == 503):
                                reason = "Hydrogen returned HTTP 503"
                            else:
                                raise
                            self._metadata_fallback.set()
                            self._emit_progress(
                                asset_id, f"{reason}; switching remaining metadata to gemini-3.8-flash (Vertex AI)",
                            )
                            provider, model = FLASH_METADATA_FALLBACK
                            raw = request_metadata(provider, model, prompt)
                        filename = "dreamstime_metadata_raw.txt" if dreamstime else "metadata_raw.txt"
                        (asset_dir / filename).write_bytes(raw.encode("utf-8"))
                        logger.event("metadata_generation", duration_seconds=round(time.perf_counter() - started, 3))
                        self._emit_progress(asset_id, f"{metadata_phase} · {model} completed")
                    started = time.perf_counter()
                    self._emit_progress(asset_id, "metadata validation started", stage="metadata_check")
                    try:
                        model_output = parse_metadata_json(raw)
                        if dreamstime:
                            row = make_row(f"{asset_id}.jpg", model_output, categories, MIN_SR_PRICE_USD)
                            metadata = {
                                "title": row["Image Name"], "keywords": row["keywords"].split(","),
                                "category_code": row["Category 1"], "category_name": "AI generated",
                            }
                        else:
                            metadata = validate_metadata(
                                enrich_metadata(model_output, asset_id),
                                asset_id, parse_categories(category_text),
                                max_title_chars=self.max_title_chars,
                                min_expected_keywords=self.min_expected_keywords,
                                hard_max_keywords=self.hard_max_keywords,
                            )
                    except (TypeError, ValueError) as exc:
                        if not used_cache:
                            self._record_model_call(
                                "metadata_generation", provider, model, "failed",
                                asset_id=asset_id, run_id=run_id)
                        validation_error = exc
                        repair_reason = str(exc)
                        logger.event("metadata_validation_failed", error=repair_reason)
                        self._emit_progress(asset_id, f"metadata validation failed: {repair_reason}")
                    else:
                        metadata_used_cache = used_cache
                        metadata_succeeded_model = model
                        if not used_cache:
                            self._record_model_call(
                                "metadata_generation", provider, model, "succeeded",
                                asset_id=asset_id, run_id=run_id)
                        break
                else:
                    if validation_error is not None:
                        self.registry.transition(asset_id, "METADATA_QC_FAILED", error=repair_reason)
                        raise validation_error
                    raise last_provider_error or RuntimeError("All configured metadata providers failed or were unavailable")
            except Exception as exc:
                self._record_asset_event(
                    asset_id, "metadata_failed", run_id=run_id, platform=metadata_platform,
                    detail=self.redact_error(str(exc)),
                )
                raise
            if dreamstime:
                store_metadata(dreamstime_path, model_output)
                self.registry.update_asset(asset_id, metadata_prompt_version=METADATA_VERSION)
            else:
                (asset_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            self.registry.update_asset(
                asset_id, title=metadata["title"], keywords_json=json.dumps(metadata["keywords"]),
                category_code=metadata["category_code"], category_name=metadata["category_name"],
                metadata_generated_at=now_iso(),
            )
            self.registry.transition(asset_id, "METADATA_READY")
            self.registry.transition(asset_id, "READY_TO_STAGE")
            if not metadata_used_cache:
                self._record_asset_event(
                    asset_id, "metadata_succeeded", run_id=run_id, platform=metadata_platform,
                    detail=metadata_succeeded_model,
                )
            logger.event("metadata_validation", duration_seconds=round(time.perf_counter() - started, 3))
            self._emit_progress(asset_id, "ready to stage")
        self._manifest(asset_id)

    def run_queue(
        self, queue: dict[str, Any], *, resume: bool = False,
        force_image: bool = False, force_metadata: bool = False,
        skip_image_generation: bool = False, skip_metadata: bool = False,
        skip_staging: bool = False, batch_id: str | None = None,
        should_stop: Callable[[], bool] | None = None,
        asset_finished: Callable[[str], None] | None = None,
        reserve_image: Callable[[], bool] | None = None,
    ) -> dict[str, int]:
        queue = validate_topic_queue(queue)
        self.registry.register_queue(queue)
        queue_asset_ids = {asset["asset_id"] for asset in queue["assets"]}

        def effective_should_stop() -> bool:
            if should_stop is not None and should_stop():
                return True
            return self.gflow is not None and bool(
                getattr(self.gflow, "should_stop_batch", False)
                or getattr(self.gflow, "is_paused", False)
                or getattr(self.gflow, "is_halted", False)
            )

        summary = process_batch(
            self.registry,
            lambda asset: self.process_asset(
                asset, force_image=force_image, force_metadata=force_metadata,
                skip_image_generation=skip_image_generation, skip_metadata=skip_metadata,
                reserve_image=reserve_image,
            ),
            resume=resume and not (force_image or force_metadata),
            asset_ids=queue_asset_ids,
            should_stop=effective_should_stop,
            asset_finished=asset_finished,
            redact_error=self.redact_error,
        )
        for asset in self.registry.list_assets():
            if asset["asset_id"] not in queue_asset_ids or not self._asset_dir(asset["asset_id"]).is_dir():
                continue
            self._manifest(asset["asset_id"])
        ready_for_queue = [
            asset for asset in self.registry.list_assets("READY_TO_STAGE")
            if asset["asset_id"] in queue_asset_ids
        ]
        if not skip_staging and ready_for_queue:
            stage_ready_assets(
                self.registry, batch_id or queue["run_id"].replace("TF_", "BATCH_"),
                self.project_root / "output" / "adobe_batches",
                asset_ids=queue_asset_ids,
            )
        states = [asset for asset in self.registry.list_assets() if asset["asset_id"] in queue_asset_ids]
        summary["ready_to_upload"] = sum(a["status"] in {"READY_TO_UPLOAD", "UPLOADED_DRAFT"} for a in states)
        summary["needs_review"] = sum(a["status"] in {"IMAGE_QC_FAILED", "METADATA_QC_FAILED", "FAILED"} for a in states)
        return summary
