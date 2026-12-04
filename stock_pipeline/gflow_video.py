"""Generate and upscale stock videos using the installed gflow CLI."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sysconfig
import tempfile
from dataclasses import dataclass
from pathlib import Path
from random import randint
from threading import Lock
from time import monotonic, sleep
from typing import Sequence
from uuid import UUID

from .gflow_image import FlowActivityRejected, GFlowDeferred
from .video_qc import ADOBE_VIDEO_MIN_DURATION_SECONDS


DEFAULT_VIDEO_MODEL = "omni-1.2-flash"
DEFAULT_VIDEO_SCALE = "1080p"
VALID_VIDEO_MODES = ("t2v", "i2v", "r2v")
VALID_VIDEO_ASPECTS = ("16:9", "9:16")
VALID_ADOBE_VIDEO_SCALES = ("1080p", "4k")

RETIRING_VIDEO_MODELS: dict[str, str] = {
    "omni_flash": "2026-12-05",
    "omni-flash": "2026-12-05",
    "veo_3_1_fast": "2026-12-05",
    "veo-fast": "2026-12-05",
    "veo_3_1_quality": "2026-12-05",
    "veo-quality": "2026-12-05",
}

NO_1080P_VIDEO_MODELS: frozenset[str] = frozenset(
    {
        "veo_3_1_lite",
        "veo-lite",
        "veo_3_1_lite_lower_priority",
        "veo-lite-lp",
    }
)

MODEL_MAX_DURATION: dict[str, int] = {
    "omni_1_2_flash": 15,
    "omni-1.2-flash": 15,
    "omni-1.2": 15,
    "omni_flash": 10,
    "omni-flash": 10,
    "veo_3_1_lite": 8,
    "veo-lite": 8,
    "veo_3_1_lite_lower_priority": 8,
    "veo-lite-lp": 8,
    "veo_3_1_fast": 8,
    "veo-fast": 8,
    "veo_3_1_quality": 8,
    "veo-quality": 8,
}

MODEL_REF_CAP: dict[str, int] = {
    "omni_1_2_flash": 7,
    "omni-1.2-flash": 7,
    "omni-1.2": 7,
    "omni_flash": 7,
    "omni-flash": 7,
    "veo_3_1_lite": 3,
    "veo-lite": 3,
    "veo_3_1_lite_lower_priority": 3,
    "veo-lite-lp": 3,
    "veo_3_1_fast": 3,
    "veo-fast": 3,
    "veo_3_1_quality": 0,
    "veo-quality": 0,
}

END_FRAME_MAX_DURATION = 10
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class GFlowVideoPacing:
    upscale_min_seconds: int = 30
    upscale_max_seconds: int = 120
    pause_after_videos: int = 5
    pause_min_minutes: int = 15
    pause_max_minutes: int = 30
    activity_min_minutes: int = 30
    activity_max_minutes: int = 60

    def __post_init__(self):
        if not 0 <= self.upscale_min_seconds <= self.upscale_max_seconds:
            raise ValueError("gflow wait before upscale must have minimum <= maximum (nonnegative seconds).")
        if self.pause_after_videos < 0:
            raise ValueError("gflow videos per pause must be nonnegative. Use 0 to disable.")
        if not 0 <= self.pause_min_minutes <= self.pause_max_minutes:
            raise ValueError("gflow batch pause must have minimum <= maximum (nonnegative minutes).")
        if not 1 <= self.activity_min_minutes <= self.activity_max_minutes:
            raise ValueError("gflow unusual activity pause must have 1 <= minimum <= maximum (minutes).")


@dataclass(frozen=True)
class GFlowVideoResult:
    media_id: str
    output_path: Path
    model: str
    mode: str
    scale: str
    aspect_ratio: str
    duration: int


def validate_video_generation_request(
    *,
    mode: str,
    model: str,
    aspect_ratio: str,
    duration: int,
    scale: str,
    initial_frame: Path | None = None,
    end_frame: Path | None = None,
    reference_images: Sequence[Path] | None = None,
    loop: bool = False,
    max_credits: int | None = None,
    check_files_exist: bool = True,
    require_media_inputs: bool = True,
) -> list[str]:
    """Validate a gflow video request against Flow & Adobe Stock constraints before spending credits."""
    warnings: list[str] = []
    norm_mode = mode.strip().lower()
    norm_model = model.strip().lower()
    norm_scale = scale.strip().lower()
    refs = list(reference_images or ())

    if norm_mode not in VALID_VIDEO_MODES:
        raise ValueError(f"mode must be one of {VALID_VIDEO_MODES}, got {mode!r}")
    if aspect_ratio not in VALID_VIDEO_ASPECTS:
        raise ValueError(f"aspect_ratio must be one of {VALID_VIDEO_ASPECTS}, got {aspect_ratio!r}")
    if norm_scale not in VALID_ADOBE_VIDEO_SCALES:
        raise ValueError(
            f"scale must be one of {VALID_ADOBE_VIDEO_SCALES} for Adobe Stock (720p is rejected), got {scale!r}"
        )
    if norm_model in NO_1080P_VIDEO_MODELS and norm_scale == "1080p":
        raise ValueError(
            f"model {model!r} does not offer 1080p export on Flow (only 720p or Ultra 4k). "
            f"Use {DEFAULT_VIDEO_MODEL!r} for 0-credit 1080p or switch scale to '4k'."
        )
    if norm_model in RETIRING_VIDEO_MODELS:
        warnings.append(
            f"model {model!r} retires on {RETIRING_VIDEO_MODELS[norm_model]}; prefer {DEFAULT_VIDEO_MODEL!r}."
        )
    if duration < int(ADOBE_VIDEO_MIN_DURATION_SECONDS):
        raise ValueError(
            f"duration must be at least {int(ADOBE_VIDEO_MIN_DURATION_SECONDS)}s for Adobe Stock, got {duration}s"
        )
    max_dur = MODEL_MAX_DURATION.get(norm_model, 15)
    if duration > max_dur:
        raise ValueError(f"duration {duration}s exceeds model {model!r} maximum of {max_dur}s")

    effective_end_frame = initial_frame if (loop and end_frame is None) else end_frame
    if norm_mode == "i2v":
        if refs:
            raise ValueError("reference_images are only valid in r2v mode")
        if initial_frame is None:
            if require_media_inputs:
                raise ValueError("i2v mode requires initial_frame")
        elif check_files_exist and not initial_frame.is_file():
            raise ValueError(f"initial_frame does not exist: {initial_frame}")
        if effective_end_frame is not None or loop:
            if effective_end_frame is not None and check_files_exist and not effective_end_frame.is_file():
                raise ValueError(f"end_frame does not exist: {effective_end_frame}")
            if duration > END_FRAME_MAX_DURATION:
                raise ValueError(
                    f"duration with end_frame/loop cannot exceed {END_FRAME_MAX_DURATION}s on Flow, got {duration}s"
                )
    elif norm_mode == "r2v":
        if loop or initial_frame is not None or end_frame is not None:
            raise ValueError("initial_frame, end_frame, and loop=True are only valid in i2v mode")
        ref_cap = MODEL_REF_CAP.get(norm_model, 3)
        if ref_cap <= 0:
            raise ValueError(f"model {model!r} does not support reference images (r2v mode)")
        if not refs:
            if require_media_inputs:
                raise ValueError("r2v mode requires at least one reference_images file")
        else:
            if len(refs) > ref_cap:
                raise ValueError(
                    f"r2v mode accepts at most {ref_cap} reference image(s) for model {model!r}, got {len(refs)}"
                )
            if check_files_exist:
                for ref in refs:
                    if not ref.is_file():
                        raise ValueError(f"reference_image does not exist: {ref}")
    else:
        if loop or initial_frame is not None or end_frame is not None:
            raise ValueError("initial_frame, end_frame, and loop=True are only valid in i2v mode")
        if refs:
            raise ValueError("reference_images are only valid in r2v mode")

    if max_credits is not None and max_credits < 0:
        raise ValueError(f"max_credits must be >= 0, got {max_credits}")

    return warnings


def check_gflow_auth(executable: str | None = None, *, timeout_seconds: int = 20) -> tuple[bool, str]:
    """Check whether gflow-cli is installed and authenticated."""
    exe = executable or _discover_gflow_executable()
    if not exe:
        return False, "未找到 gflow 可执行文件（请确认已安装 gflow-cli 并在 PATH 或 .venv/Scripts 中）"
    try:
        proc = subprocess.run(
            [exe, "auth", "status"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        return False, f"检查 gflow 登录失败：{exc}"
    detail = (proc.stdout or proc.stderr or "").strip()
    first_line = next((line.strip() for line in detail.splitlines() if line.strip()), "")
    if proc.returncode == 0:
        return True, first_line or "gflow auth OK"
    return False, first_line or f"gflow auth status exited {proc.returncode}"


def _discover_gflow_executable() -> str | None:
    executable = shutil.which("gflow")
    if executable is not None:
        return executable
    script_name = "gflow.exe" if os.name == "nt" else "gflow"
    installed_executable = Path(sysconfig.get_path("scripts")) / script_name
    if installed_executable.is_file():
        return str(installed_executable)
    windows_uv_executable = Path.home() / ".local/bin/gflow.exe"
    if windows_uv_executable.is_file():
        return str(windows_uv_executable)
    return None


def _extract_media_id(stdout: str) -> str:
    stripped = stdout.strip()
    try:
        return str(UUID(stripped))
    except ValueError:
        pass
    matches = _UUID_RE.findall(stripped)
    if len(matches) == 1:
        return str(UUID(matches[0]))
    raise RuntimeError(f"gflow did not return a single video media ID (got: {stripped[:200]!r})")


def _find_exported_video(folder: Path, media_id: str, scale: str) -> Path:
    patterns = (
        f"videos/*/{media_id}_{scale}.*",
        f"videos/**/*{media_id}*{scale}*.*",
        f"**/*{media_id}*{scale}*.*",
        f"videos/**/*{media_id}*.*",
        f"**/*{media_id}*.*",
    )
    video_exts = {".mp4", ".mov", ".mpg", ".webm", ".mkv"}
    for pattern in patterns:
        matches = [p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() in video_exts]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            matches.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return matches[0]
    all_videos = [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in video_exts]
    if len(all_videos) == 1:
        return all_videos[0]
    raise RuntimeError(f"gflow {scale} upscale did not save a video file for {media_id} under {folder}")


class GFlowVideos:
    """Serialized, rate-limit-aware wrapper around `gflow video` generation and upscaling."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_VIDEO_MODEL,
        scale: str = DEFAULT_VIDEO_SCALE,
        max_credits: int | None = None,
        pacing: GFlowVideoPacing = GFlowVideoPacing(),
        executable: str | None = None,
        redact=str,
        should_stop=lambda: False,
        on_defer=lambda: None,
        sleep_fn=sleep,
        timeout_seconds: int = 600,
    ):
        self.model = model
        self.scale = scale.lower()
        self.max_credits = max_credits
        self.pacing = pacing
        self.redact = redact
        self.should_stop = should_stop
        self.on_defer = on_defer
        self._sleep = sleep_fn
        self.timeout_seconds = int(timeout_seconds)
        self._executable = executable or _discover_gflow_executable()
        self._lock = Lock()
        self._finished_since_pause = 0
        self._pause_until = 0.0
        self._help_cache: dict[str, str] = {}
        self._i2v_frame_flag: str | None = None
        self._r2v_ref_flag: str | None = None

    def _error_output(self, stderr, stdout) -> str:
        blocks = []
        for label, output in (("stderr", stderr), ("stdout", stdout)):
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            if output and output.strip():
                blocks.append(f"\ngflow {label}:\n{self.redact(output.rstrip())}")
        return "".join(blocks)

    def _run_raw(self, *args: str, timeout: int | None = None) -> subprocess.CompletedProcess[str]:
        if self._executable is None:
            raise RuntimeError("gflow executable was not found")
        return subprocess.run(
            [self._executable, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout or self.timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def _run_video(self, stage: str, *args: str) -> str:
        try:
            result = self._run_raw("video", *args)
        except subprocess.TimeoutExpired as exc:
            output = self._error_output(exc.stderr, exc.stdout)
            raise RuntimeError(f"{stage} timed out after {self.timeout_seconds} seconds{output}") from exc
        if result.returncode:
            message = f"{stage} failed (exit {result.returncode}){self._error_output(result.stderr, result.stdout)}"
            if "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in result.stderr or "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in result.stdout:
                raise FlowActivityRejected(message)
            raise RuntimeError(message)
        return result.stdout

    def _get_subcommand_help(self, subcmd: str) -> str:
        if subcmd not in self._help_cache:
            try:
                proc = self._run_raw("video", subcmd, "--help", timeout=20)
                self._help_cache[subcmd] = f"{proc.stdout}\n{proc.stderr}"
            except Exception:
                self._help_cache[subcmd] = ""
        return self._help_cache[subcmd]

    def _detect_out_dir_flag(self, subcmd: str) -> str:
        help_text = self._get_subcommand_help(subcmd)
        if "--out-dir" in help_text:
            return "--out-dir"
        if re.search(r"--out(?![-\w])", help_text):
            return "--out"
        return "--out-dir"

    def _detect_i2v_frame_flag(self) -> str:
        """Inspect `gflow video i2v --help` once to choose --initial-frame vs --start-frame vs positional."""
        if self._i2v_frame_flag is not None:
            return self._i2v_frame_flag
        help_text = self._get_subcommand_help("i2v")
        if "--initial-frame" in help_text:
            self._i2v_frame_flag = "--initial-frame"
        elif "--start-frame" in help_text:
            self._i2v_frame_flag = "--start-frame"
        elif help_text:
            self._i2v_frame_flag = "positional"
        else:
            self._i2v_frame_flag = "--initial-frame"
        return self._i2v_frame_flag

    def _detect_r2v_ref_flag(self) -> str:
        """Inspect `gflow video r2v --help` once to choose --ref / --reference / --reference-image / positional."""
        if self._r2v_ref_flag is not None:
            return self._r2v_ref_flag
        help_text = self._get_subcommand_help("r2v")
        if "--reference-image" in help_text:
            self._r2v_ref_flag = "--reference-image"
        elif "--reference" in help_text:
            self._r2v_ref_flag = "--reference"
        elif re.search(r"--ref(?![-\w])", help_text):
            self._r2v_ref_flag = "--ref"
        elif re.search(r"--image(?![-\w])", help_text):
            self._r2v_ref_flag = "--image"
        elif help_text:
            self._r2v_ref_flag = "positional"
        else:
            self._r2v_ref_flag = "--ref"
        return self._r2v_ref_flag

    def _wait_until(self, deadline: float) -> None:
        while not self.should_stop():
            remaining = deadline - monotonic() if deadline else 0
            if remaining <= 0:
                return
            self._sleep(min(remaining, 1))
        self.on_defer()
        raise GFlowDeferred()

    def _run_with_activity_retry(self, stage: str, *args: str, progress) -> str:
        try:
            return self._run_video(stage, *args)
        except FlowActivityRejected as exc:
            minutes = randint(self.pacing.activity_min_minutes, self.pacing.activity_max_minutes)
            progress(f"gflow unusual activity: waiting {minutes} minutes before retrying {stage}; {self.redact(exc)}")
            self._wait_until(monotonic() + minutes * 60)
            progress(f"gflow unusual activity pause ended; retrying {stage}")
            return self._run_video(stage, *args)

    def build_generation_args(
        self,
        *,
        mode: str,
        prompt: str,
        aspect_ratio: str,
        duration: int,
        out_folder: Path,
        model: str | None = None,
        initial_frame: Path | None = None,
        end_frame: Path | None = None,
        reference_images: Sequence[Path] | None = None,
        loop: bool = False,
        max_credits: int | None = None,
    ) -> list[str]:
        norm_mode = mode.strip().lower()
        eff_model = model or self.model
        eff_max_credits = self.max_credits if max_credits is None else max_credits
        eff_end_frame = initial_frame if (loop and end_frame is None) else end_frame

        out_dir_flag = self._detect_out_dir_flag(norm_mode)
        common = [
            "--model",
            eff_model,
            "--aspect",
            aspect_ratio,
            "--duration",
            str(int(duration)),
            "--count",
            "1",
            "--output",
            "id",
            out_dir_flag,
            str(out_folder),
        ]
        if eff_max_credits is not None:
            common.extend(["--max-credits", str(int(eff_max_credits))])

        if norm_mode == "t2v":
            return ["t2v", *common, "--", prompt]

        if norm_mode == "r2v":
            refs = list(reference_images or ())
            if not refs:
                raise ValueError("r2v mode requires at least one reference_images file")
            ref_flag = self._detect_r2v_ref_flag()
            if ref_flag == "positional":
                return ["r2v", *common, "--", *(str(ref) for ref in refs), prompt]
            ref_args: list[str] = []
            for ref in refs:
                ref_args.extend([ref_flag, str(ref)])
            return ["r2v", *ref_args, *common, "--", prompt]

        if initial_frame is None:
            raise ValueError("i2v mode requires initial_frame")
        frame_flag = self._detect_i2v_frame_flag()
        if eff_end_frame is not None:
            common.extend(["--end-frame", str(eff_end_frame)])
        if frame_flag == "positional":
            return ["i2v", *common, "--", str(initial_frame), prompt]
        return ["i2v", frame_flag, str(initial_frame), *common, "--", prompt]

    def generate(
        self,
        *,
        asset_id: str,
        prompt: str,
        output_path: Path,
        mode: str = "t2v",
        aspect_ratio: str = "16:9",
        duration: int = 8,
        scale: str | None = None,
        model: str | None = None,
        initial_frame: Path | None = None,
        end_frame: Path | None = None,
        reference_images: Sequence[Path] | None = None,
        loop: bool = False,
        max_credits: int | None = None,
        progress=print,
    ) -> GFlowVideoResult:
        eff_model = model or self.model
        eff_scale = (scale or self.scale).lower()
        refs = list(reference_images or ())
        warnings = validate_video_generation_request(
            mode=mode,
            model=eff_model,
            aspect_ratio=aspect_ratio,
            duration=duration,
            scale=eff_scale,
            initial_frame=initial_frame,
            end_frame=end_frame,
            reference_images=refs,
            loop=loop,
            max_credits=self.max_credits if max_credits is None else max_credits,
            check_files_exist=True,
        )
        for warning in warnings:
            progress(f"[{asset_id}] warning: {warning}")

        with self._lock:
            remaining = self._pause_until - monotonic() if self._pause_until else 0
            if remaining > 0 and not self.should_stop():
                progress(f"[{asset_id}] gflow batch pause: waiting {remaining:.0f}s before next video")
            self._wait_until(self._pause_until)
            self._pause_until = 0.0

            with tempfile.TemporaryDirectory(prefix="stock-gflow-video-") as tmpdir:
                folder = Path(tmpdir)
                gen_args = self.build_generation_args(
                    mode=mode,
                    prompt=prompt,
                    aspect_ratio=aspect_ratio,
                    duration=duration,
                    out_folder=folder,
                    model=eff_model,
                    initial_frame=initial_frame,
                    end_frame=end_frame,
                    reference_images=refs,
                    loop=loop,
                    max_credits=max_credits,
                )
                extra_info = f" refs={len(refs)}" if refs else f" loop={loop}"
                progress(
                    f"[{asset_id}] gflow video {mode}: model={eff_model} aspect={aspect_ratio} "
                    f"duration={duration}s{extra_info}"
                )
                stdout = self._run_with_activity_retry("gflow video generation", *gen_args, progress=progress)
                media_id = _extract_media_id(stdout)
                progress(f"[{asset_id}] gflow video generated media_id={media_id}")

                delay = randint(self.pacing.upscale_min_seconds, self.pacing.upscale_max_seconds)
                if delay > 0:
                    progress(f"[{asset_id}] waiting {delay}s before {eff_scale} upscale")
                    self._wait_until(monotonic() + delay)

                progress(f"[{asset_id}] gflow video upscale -> {eff_scale}")
                upscale_out_flag = self._detect_out_dir_flag("upscale")
                self._run_with_activity_retry(
                    f"gflow video {eff_scale} upscale",
                    "upscale",
                    media_id,
                    "--scale",
                    eff_scale,
                    upscale_out_flag,
                    str(folder),
                    progress=progress,
                )
                exported = _find_exported_video(folder, media_id, eff_scale)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(exported, output_path)

            if self.pacing.pause_after_videos:
                self._finished_since_pause += 1
                if self._finished_since_pause == self.pacing.pause_after_videos:
                    minutes = randint(self.pacing.pause_min_minutes, self.pacing.pause_max_minutes)
                    if minutes > 0:
                        self._pause_until = monotonic() + minutes * 60
                    self._finished_since_pause = 0
                    progress(
                        f"[{asset_id}] gflow completed {self.pacing.pause_after_videos} videos; "
                        f"pausing next video for {minutes} minutes"
                    )

            return GFlowVideoResult(
                media_id=media_id,
                output_path=output_path,
                model=eff_model,
                mode=mode,
                scale=eff_scale,
                aspect_ratio=aspect_ratio,
                duration=duration,
            )
