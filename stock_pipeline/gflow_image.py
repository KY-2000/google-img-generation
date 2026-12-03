"""Generate and download one Flow image using the installed gflow CLI."""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sysconfig
import tempfile
from dataclasses import dataclass
from pathlib import Path
from random import randint
from threading import Lock
from time import monotonic, sleep
from uuid import UUID

from PIL import Image

from .image_qc import inspect_image


GFLOW_MODELS = {"gemini-3-pro-image": "nano-pro", "gemini-nano-banana-2.1": "nano2"}
GFLOW_RESOLUTION = "2K"
GFLOW_MINIMUM_PIXELS = 4_000_000
GFLOW_RETRY_MINUTES = 5
GFLOW_FALLBACK_VERTEX = "vertex"
GFLOW_FALLBACK_LOCAL = "local"
GFLOW_FALLBACK_MODES = (GFLOW_FALLBACK_VERTEX, GFLOW_FALLBACK_LOCAL)
GFLOW_LOCAL_FALLBACK_QUANT = "Q8"
GFLOW_LOCAL_FALLBACK_ENCODER = "Q4"
GFLOW_LOCAL_FALLBACK_RESOLUTION = "4K"


@dataclass(frozen=True)
class GFlowPacing:
    upscale_min_seconds: int = 30
    upscale_max_seconds: int = 120
    pause_after_images: int = 10
    pause_min_minutes: int = 15
    pause_max_minutes: int = 30
    activity_min_minutes: int = 30
    activity_max_minutes: int = 60

    def __post_init__(self):
        if not 0 <= self.upscale_min_seconds <= self.upscale_max_seconds:
            raise ValueError("gflow wait before upscale must have minimum ≤ maximum (nonnegative seconds).")
        if self.pause_after_images < 0:
            raise ValueError("gflow images per pause must be nonnegative. Use 0 to disable.")
        if not 0 <= self.pause_min_minutes <= self.pause_max_minutes:
            raise ValueError("gflow batch pause must have minimum ≤ maximum (nonnegative minutes).")
        if not 1 <= self.activity_min_minutes <= self.activity_max_minutes:
            raise ValueError("gflow unusual activity pause must have 1 ≤ minimum ≤ maximum (minutes).")


class GFlowDeferred(Exception):
    """A stop request arrived before a Flow request could start or retry."""


class FlowActivityRejected(RuntimeError):
    """Google Flow refused the request for unusual activity."""


class FlowThinkingControlUnavailable(RuntimeError):
    """Flow could not apply the requested thinking level before submission."""


class GFlowImages:
    def __init__(self, model: str, *, redact=str, pacing=GFlowPacing(), should_stop=lambda: False,
                 on_defer=lambda: None, allow_fallback: bool = True,
                 fallback_mode: str = GFLOW_FALLBACK_VERTEX):
        if fallback_mode not in GFLOW_FALLBACK_MODES:
            raise ValueError(f"Unsupported gflow fallback mode: {fallback_mode!r}")
        self.model = GFLOW_MODELS[model]
        self.redact = redact
        self.pacing = pacing
        self.should_stop = should_stop
        self.on_defer = on_defer
        self.allow_fallback = allow_fallback
        self.fallback_mode = fallback_mode
        self._executable = shutil.which("gflow")
        if self._executable is None:
            script_name = "gflow.exe" if os.name == "nt" else "gflow"
            installed_executable = Path(sysconfig.get_path("scripts")) / script_name
            if installed_executable.is_file():
                self._executable = str(installed_executable)
        if self._executable is None:
            windows_uv_executable = Path.home() / ".local/bin/gflow.exe"
            if windows_uv_executable.is_file():
                self._executable = str(windows_uv_executable)
        self._lock = Lock()
        self._retry_at: float | None = None
        self._finished_since_pause = 0
        self._pause_until = 0.0
        self._thinking_control_unavailable = False

    @property
    def switched_to_local(self) -> bool:
        return (
            self.allow_fallback
            and self.fallback_mode == GFLOW_FALLBACK_LOCAL
            and self._retry_at is not None
            and monotonic() < self._retry_at
        )

    def _error_output(self, stderr, stdout) -> str:
        blocks = []
        for label, output in (("stderr", stderr), ("stdout", stdout)):
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            if output and output.strip():
                blocks.append(f"\ngflow {label}:\n{self.redact(output.rstrip())}")
        return "".join(blocks)

    def _run(self, stage: str, *args: str) -> str:
        if self._executable is None:
            raise RuntimeError("gflow executable was not found")
        try:
            result = subprocess.run(
                [self._executable, "image", *args], stdin=subprocess.DEVNULL, capture_output=True,
                encoding="utf-8", errors="replace", timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            output = self._error_output(exc.stderr, exc.stdout)
            raise RuntimeError(f"{stage} timed out after 180 seconds{output}") from exc
        if result.returncode:
            output = " ".join(f"{result.stderr} {result.stdout}".split())
            message = f"{stage} failed (exit {result.returncode}){self._error_output(result.stderr, result.stdout)}"
            if "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in result.stderr or "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in result.stdout:
                raise FlowActivityRejected(message)
            if result.returncode == 11 and "renders no thinking-level control for image model" in output:
                raise FlowThinkingControlUnavailable(message)
            raise RuntimeError(message)
        return result.stdout

    def _wait_until(self, deadline: float) -> None:
        while not self.should_stop():
            remaining = deadline - monotonic() if deadline else 0
            if remaining <= 0:
                return
            sleep(min(remaining, 1))
        self.on_defer()
        raise GFlowDeferred()

    def _run_with_activity_retry(self, operation, stage, *args, progress, on_result, on_wait) -> str:
        try:
            return self._run(stage, *args)
        except FlowActivityRejected as exc:
            if self.allow_fallback and self.fallback_mode == GFLOW_FALLBACK_LOCAL:
                raise
            if on_result is not None:
                on_result(operation, "failed")
            minutes = randint(self.pacing.activity_min_minutes, self.pacing.activity_max_minutes)
            progress(f"gflow unusual activity: waiting {minutes} minutes before retrying {stage}; {self.redact(exc)}")
            deadline = monotonic() + minutes * 60
            on_wait("activity", f"Unusual activity · waiting to retry {stage}", deadline)
            try:
                self._wait_until(deadline)
            finally:
                on_wait("activity", "", None)
            progress(f"gflow unusual activity pause ended; retrying {stage}")
            return self._run(stage, *args)

    def generate(self, *, asset_id, prompt, aspect_ratio, thinking_level, progress, on_result=None,
                 begin=lambda: None, on_wait=lambda *_: None) -> bytes | None:
        # A shared Flow login only supports one CLI operation at a time.
        with self._lock:
            remaining = self._pause_until - monotonic() if self._pause_until else 0
            if remaining > 0 and not self.should_stop():
                progress(f"gflow batch pause: waiting {remaining:.0f} seconds before the next image")
            self._wait_until(self._pause_until)
            self._pause_until = 0.0
            begin()
            retrying = self._retry_at is not None
            if self._retry_at is not None:
                if monotonic() < self._retry_at:
                    if not self.allow_fallback:
                        raise RuntimeError("gflow is paused/in cooldown and Vertex AI fallback is disabled")
                    return None
                progress("gflow cooldown ended; testing generation and 2K upscale on this image")
            operation = None
            try:
                with tempfile.TemporaryDirectory(prefix="stock-gflow-") as folder:
                    progress(f"image source=gflow: generating with {self.model}")
                    thinking = []
                    if thinking_level and not self._thinking_control_unavailable:
                        level = thinking_level.lower()
                        thinking = ["--thinking-level", "low" if level == "minimal" else level]
                    operation = "image_generation"
                    generation_args = (
                        operation, "gflow generation", "t2i", "--model", self.model, "--aspect", aspect_ratio,
                        "--count", "1", "--output", "id", "--out", folder,
                    )
                    try:
                        result = self._run_with_activity_retry(
                            *generation_args, *thinking, "--", prompt, progress=progress, on_result=on_result,
                            on_wait=on_wait,
                        )
                    except FlowThinkingControlUnavailable as exc:
                        if not thinking:
                            raise
                        if on_result is not None:
                            on_result(operation, "failed")
                        self._thinking_control_unavailable = True
                        progress(f"{exc}\nretrying gflow without --thinking-level")
                        self._wait_until(0)
                        result = self._run_with_activity_retry(
                            *generation_args, "--", prompt, progress=progress, on_result=on_result,
                            on_wait=on_wait,
                        )
                    try:
                        media_id = str(UUID(result.strip()))
                    except ValueError as exc:
                        raise RuntimeError("gflow did not return a single image ID") from exc
                    if on_result is not None:
                        on_result(operation, "succeeded")
                    operation = None
                    delay = randint(self.pacing.upscale_min_seconds, self.pacing.upscale_max_seconds)
                    progress(f"image source=gflow: waiting {delay} seconds before 2K upscale")
                    if delay:
                        on_wait("upscale", "gflow · waiting before 2K upscale", monotonic() + delay)
                        try:
                            sleep(delay)
                        finally:
                            on_wait("upscale", "", None)
                    progress("image source=gflow: downloading the 2K upscale")
                    scale = GFLOW_RESOLUTION.lower()
                    operation = "image_upscale"
                    self._run_with_activity_retry(
                        operation, "gflow 2K upscale", "upscale", media_id, "--scale", scale, "--out", folder,
                        progress=progress, on_result=on_result, on_wait=on_wait,
                    )
                    files = list(Path(folder).glob(f"images/*/{media_id}_{scale}.*"))
                    if len(files) != 1:
                        raise RuntimeError("gflow 2K upscale did not save one image")
                    qc = inspect_image(asset_id, files[0], aspect_ratio=aspect_ratio, minimum_pixels=GFLOW_MINIMUM_PIXELS)
                    if not all(qc.get(key) for key in ("image_valid", "aspect_ratio_valid", "format_valid", "resolution_valid")):
                        dimensions = f"{qc.get('width', '?')}x{qc.get('height', '?')}"
                        raise ValueError(f"gflow 2K result {dimensions} did not pass {aspect_ratio} and 4 MP checks")
                    buffer = io.BytesIO()
                    with Image.open(files[0]) as image:
                        image.convert("RGB").save(buffer, format="PNG")
                    image_bytes = buffer.getvalue()
            except (OSError, RuntimeError, ValueError) as exc:
                if on_result is not None and operation is not None and self._executable is not None:
                    on_result(operation, "failed")
                if not self.allow_fallback:
                    if self._executable is None or isinstance(exc, FlowActivityRejected):
                        self._retry_at = float("inf")
                    progress(f"{self.redact(exc)}\nVertex AI fallback disabled (--gflow-only); failing asset.")
                    raise
                if self.fallback_mode == GFLOW_FALLBACK_LOCAL:
                    self._retry_at = float("inf")
                    fallback = (
                        "gflow failed; switching directly to local image generation "
                        f"(MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT}, text encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, "
                        f"{GFLOW_LOCAL_FALLBACK_RESOLUTION}) for the rest of this run"
                    )
                elif self._executable is None or isinstance(exc, FlowActivityRejected):
                    self._retry_at = float("inf")
                    fallback = "gflow paused for the rest of this run; using Vertex AI API"
                else:
                    self._retry_at = monotonic() + GFLOW_RETRY_MINUTES * 60
                    fallback = (f"using Vertex AI API during a {GFLOW_RETRY_MINUTES}-minute cooldown; "
                                "the next new image after cooldown will try gflow")
                    on_wait("cooldown", "gflow cooldown · Vertex AI in use", self._retry_at)
                progress(f"{self.redact(exc)}\n{fallback}")
                return None
            if on_result is not None:
                on_result(operation, "succeeded")
            self._retry_at = None
            if retrying:
                progress("gflow recovered; resuming gflow for new images")
            if self.pacing.pause_after_images:
                self._finished_since_pause += 1
                if self._finished_since_pause == self.pacing.pause_after_images:
                    minutes = randint(self.pacing.pause_min_minutes, self.pacing.pause_max_minutes)
                    if minutes:
                        self._pause_until = monotonic() + minutes * 60
                        on_wait("batch", "gflow batch pause · before the next image", self._pause_until)
                    self._finished_since_pause = 0
                    progress(f"gflow completed {self.pacing.pause_after_images} images with 2K upscale; "
                             f"pausing new gflow images for {minutes} minutes")
            return image_bytes
