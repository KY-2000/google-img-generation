"""Generate and download one Flow image using the installed gflow CLI."""
from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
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


class FlowActivityRejected(RuntimeError):
    """Google Flow refused the request for unusual activity."""


class GFlowImages:
    def __init__(self, model: str, *, redact=str):
        self.model = GFLOW_MODELS[model]
        self.redact = redact
        self._executable = shutil.which("gflow")
        if self._executable is None:
            windows_uv_executable = Path.home() / ".local/bin/gflow.exe"
            if windows_uv_executable.is_file():
                self._executable = str(windows_uv_executable)
        self._lock = Lock()
        self._retry_at: float | None = None
        self._activity_rejected = False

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
            raise RuntimeError(f"{stage} timed out after 180 seconds") from exc
        if result.returncode:
            lines = result.stderr.strip().splitlines() or result.stdout.strip().splitlines()
            detail = f": {self.redact(lines[-1])[:240]}" if lines else ""
            message = f"{stage} failed (exit {result.returncode}){detail}"
            if "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in result.stderr or "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in result.stdout:
                raise FlowActivityRejected(message)
            raise RuntimeError(message)
        return result.stdout

    def generate(self, *, asset_id, prompt, aspect_ratio, thinking_level, progress, on_result=None) -> bytes | None:
        # A shared Flow login only supports one CLI operation at a time.
        with self._lock:
            retrying = self._retry_at is not None
            if self._retry_at is not None:
                if monotonic() < self._retry_at:
                    return None
                progress("gflow cooldown ended; testing generation and 2K upscale on this image")
            operation = None
            try:
                with tempfile.TemporaryDirectory(prefix="stock-gflow-") as folder:
                    progress(f"image source=gflow: generating with {self.model}")
                    thinking = []
                    if thinking_level:
                        level = thinking_level.lower()
                        thinking = ["--thinking-level", "low" if level == "minimal" else level]
                    operation = "image_generation"
                    result = self._run(
                        "gflow generation", "t2i", "--model", self.model, "--aspect", aspect_ratio,
                        "--count", "1", "--output", "id", "--out", folder, *thinking, "--", prompt,
                    )
                    try:
                        media_id = str(UUID(result.strip()))
                    except ValueError as exc:
                        raise RuntimeError("gflow did not return a single image ID") from exc
                    if on_result is not None:
                        on_result(operation, "succeeded")
                    operation = None
                    delay = randint(30, 120)
                    progress(f"image source=gflow: waiting {delay} seconds before 2K upscale")
                    sleep(delay)
                    progress("image source=gflow: downloading the 2K upscale")
                    scale = GFLOW_RESOLUTION.lower()
                    operation = "image_upscale"
                    self._run("gflow 2K upscale", "upscale", media_id, "--scale", scale, "--out", folder)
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
                activity_rejected = isinstance(exc, FlowActivityRejected)
                if self._executable is None or (activity_rejected and self._activity_rejected):
                    self._retry_at = float("inf")
                    fallback = "gflow paused for the rest of this run; using Vertex AI API"
                else:
                    self._retry_at = monotonic() + GFLOW_RETRY_MINUTES * 60
                    fallback = (f"using Vertex AI API during a {GFLOW_RETRY_MINUTES}-minute cooldown; "
                                "the next new image after cooldown will try gflow")
                self._activity_rejected |= activity_rejected
                progress(f"{self.redact(exc)}; {fallback}")
                return None
            if on_result is not None:
                on_result(operation, "succeeded")
            self._retry_at = None
            if retrying:
                progress("gflow recovered; resuming gflow for new images")
            return image_bytes
