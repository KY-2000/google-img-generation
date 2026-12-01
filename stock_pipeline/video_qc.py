"""Adobe Stock video probing, audio stripping, contact-sheet extraction, and QC."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image


ADOBE_VIDEO_ALLOWED_RESOLUTIONS: frozenset[tuple[int, int]] = frozenset(
    {
        # Horizontal 16:9 / 2K / UHD / 4K
        (1920, 1080),
        (2048, 1080),
        (3840, 2160),
        (4096, 2160),
        (4096, 2304),
        # Vertical 9:16
        (1080, 1920),
        (2160, 3840),
        (2160, 4096),
        (2304, 4096),
        # Square 1:1
        (1080, 1080),
        (2160, 2160),
    }
)

ADOBE_VIDEO_ALLOWED_FPS: tuple[float, ...] = (
    23.976,
    24.0,
    25.0,
    29.97,
    30.0,
    50.0,
    59.94,
    60.0,
)
ADOBE_VIDEO_FPS_TOLERANCE = 0.06
ADOBE_VIDEO_MIN_DURATION_SECONDS = 5.0
ADOBE_VIDEO_MAX_DURATION_SECONDS = 60.0
ADOBE_VIDEO_MAX_FILE_SIZE_BYTES = 3_900 * 1024 * 1024
ADOBE_VIDEO_ALLOWED_EXTENSIONS: frozenset[str] = frozenset({".mp4", ".mov", ".mpg"})
ADOBE_VIDEO_MAX_FILENAME_CHARS = 30


def _find_binary(name: str, override: str | None = None) -> str:
    if override:
        return override
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} executable was not found on PATH")
    return found


def parse_frame_rate(raw: str | float | int | None) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if raw > 0 else None
    text = str(raw).strip()
    if not text or text == "0/0":
        return None
    if "/" in text:
        num_str, den_str = text.split("/", 1)
        try:
            num = float(num_str)
            den = float(den_str)
        except ValueError:
            return None
        if den <= 0 or num <= 0:
            return None
        return num / den
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


def is_allowed_fps(fps: float | None) -> bool:
    if fps is None:
        return False
    return any(abs(fps - allowed) <= ADOBE_VIDEO_FPS_TOLERANCE for allowed in ADOBE_VIDEO_ALLOWED_FPS)


def nearest_allowed_fps(fps: float | None, default: float = 24.0) -> float:
    if fps is None:
        return default
    return min(ADOBE_VIDEO_ALLOWED_FPS, key=lambda target: abs(target - fps))


def probe_video(video_path: Path, *, ffprobe_bin: str | None = None) -> dict[str, Any]:
    binary = _find_binary("ffprobe", ffprobe_bin)
    result = subprocess.run(
        [
            binary,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed (exit {result.returncode}): {result.stderr.strip()}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"ffprobe returned invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("ffprobe output must be a JSON object")
    return payload


def _extract_probe_metrics(video_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if video_stream is None:
        raise ValueError("video file contains no video stream")

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    raw_duration = video_stream.get("duration") or fmt.get("duration")
    duration = float(raw_duration) if raw_duration is not None else 0.0
    avg_fps = parse_frame_rate(video_stream.get("avg_frame_rate"))
    r_fps = parse_frame_rate(video_stream.get("r_frame_rate"))
    fps = avg_fps or r_fps
    size_bytes = int(fmt.get("size") or (video_path.stat().st_size if video_path.exists() else 0))

    return {
        "width": width,
        "height": height,
        "duration_seconds": round(duration, 3),
        "fps": round(fps, 3) if fps is not None else None,
        "avg_fps": round(avg_fps, 3) if avg_fps is not None else None,
        "r_fps": round(r_fps, 3) if r_fps is not None else None,
        "codec": str(video_stream.get("codec_name") or ""),
        "pix_fmt": str(video_stream.get("pix_fmt") or ""),
        "has_audio": len(audio_streams) > 0,
        "audio_stream_count": len(audio_streams),
        "file_size_bytes": size_bytes,
        "container": video_path.suffix.lower(),
    }


def inspect_video(
    asset_id: str,
    video_path: Path,
    *,
    aspect_ratio: str | None = None,
    require_no_audio: bool = True,
    probe_data: dict[str, Any] | None = None,
    ffprobe_bin: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "asset_id": asset_id,
        "video_valid": False,
        "format_valid": False,
        "resolution_valid": False,
        "aspect_ratio_valid": True if aspect_ratio is None else False,
        "duration_valid": False,
        "fps_valid": False,
        "audio_stripped": False,
        "file_size_valid": False,
        "filename_valid": len(video_path.name) <= ADOBE_VIDEO_MAX_FILENAME_CHARS,
        "all_passed": False,
        "issues": [],
    }
    if not video_path.exists():
        result["issues"].append("video file does not exist")
        result["error"] = "video file does not exist"
        return result

    try:
        payload = probe_data if probe_data is not None else probe_video(video_path, ffprobe_bin=ffprobe_bin)
        metrics = _extract_probe_metrics(video_path, payload)
    except Exception as exc:
        result["issues"].append(str(exc))
        result["error"] = str(exc)
        return result

    width = metrics["width"]
    height = metrics["height"]
    duration = metrics["duration_seconds"]
    fps = metrics["fps"]
    has_audio = metrics["has_audio"]
    size_bytes = metrics["file_size_bytes"]
    ext = metrics["container"]

    format_valid = ext in ADOBE_VIDEO_ALLOWED_EXTENSIONS
    resolution_valid = (width, height) in ADOBE_VIDEO_ALLOWED_RESOLUTIONS
    duration_valid = ADOBE_VIDEO_MIN_DURATION_SECONDS <= duration <= ADOBE_VIDEO_MAX_DURATION_SECONDS
    fps_valid = is_allowed_fps(fps)
    audio_ok = (not has_audio) if require_no_audio else True
    size_valid = 0 < size_bytes <= ADOBE_VIDEO_MAX_FILE_SIZE_BYTES

    aspect_ok = True
    if aspect_ratio is not None and width > 0 and height > 0:
        num, den = map(int, aspect_ratio.split(":"))
        aspect_ok = abs((width / height) / (num / den) - 1.0) <= 0.02

    issues: list[str] = []
    if not format_valid:
        issues.append(f"unsupported container {ext!r} (expected .mp4, .mov, or .mpg)")
    if not resolution_valid:
        issues.append(f"resolution {width}x{height} is not in Adobe Stock's accepted allow-list (720p is rejected)")
    if not aspect_ok:
        issues.append(f"aspect ratio of {width}x{height} does not match requested {aspect_ratio}")
    if not duration_valid:
        issues.append(
            f"duration {duration:.2f}s outside Adobe Stock range "
            f"[{ADOBE_VIDEO_MIN_DURATION_SECONDS:.0f}s, {ADOBE_VIDEO_MAX_DURATION_SECONDS:.0f}s]"
        )
    if not fps_valid:
        issues.append(f"frame rate {fps} fps is not in Adobe Stock's accepted standard rates")
    if not audio_ok:
        issues.append("video still contains an audio stream (strip AI audio before submitting to Adobe Stock)")
    if not size_valid:
        issues.append(f"file size {size_bytes} bytes is empty or exceeds 3.9 GB limit")
    if not result["filename_valid"]:
        issues.append(f"filename {video_path.name!r} exceeds Adobe Stock 30-character limit")

    all_passed = all(
        (
            format_valid,
            resolution_valid,
            aspect_ok,
            duration_valid,
            fps_valid,
            audio_ok,
            size_valid,
            result["filename_valid"],
        )
    )
    result.update(metrics)
    result.update(
        {
            "video_valid": True,
            "format_valid": format_valid,
            "resolution_valid": resolution_valid,
            "aspect_ratio_valid": aspect_ok,
            "duration_valid": duration_valid,
            "fps_valid": fps_valid,
            "audio_stripped": not has_audio,
            "file_size_valid": size_valid,
            "all_passed": all_passed,
            "issues": issues,
        }
    )
    return result


def prepare_adobe_video(
    source_path: Path,
    output_path: Path,
    *,
    strip_audio: bool = True,
    normalize_fps: float | None = None,
    ffmpeg_bin: str | None = None,
) -> Path:
    """Remux (lossless) or normalize FPS and strip unwanted AI audio for Adobe Stock."""
    binary = _find_binary("ffmpeg", ffmpeg_bin)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [binary, "-y", "-i", str(source_path)]
    if strip_audio:
        cmd.append("-an")
    if normalize_fps is not None:
        cmd.extend(
            [
                "-vf",
                f"fps={normalize_fps:g}",
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-preset",
                "slow",
                "-pix_fmt",
                "yuv420p",
            ]
        )
    else:
        cmd.extend(["-c:v", "copy"])
    cmd.extend(["-movflags", "+faststart", str(output_path)])

    result = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg video preparation failed (exit {result.returncode}): {result.stderr.strip()}")
    if not output_path.is_file():
        raise RuntimeError(f"ffmpeg completed without creating {output_path}")
    return output_path


def extract_contact_sheet(
    video_path: Path,
    output_image_path: Path,
    *,
    duration_seconds: float,
    panel_width: int = 640,
    ffmpeg_bin: str | None = None,
) -> Path:
    """Extract start/middle/end frames (10%, 50%, 90%) into one horizontal JPEG for vision metadata."""
    binary = _find_binary("ffmpeg", ffmpeg_bin)
    output_image_path.parent.mkdir(parents=True, exist_ok=True)
    safe_duration = max(1.0, float(duration_seconds))
    timestamps = [
        round(max(0.1, safe_duration * ratio), 3)
        for ratio in (0.10, 0.50, 0.90)
    ]

    with tempfile.TemporaryDirectory(prefix="stock-video-frames-") as tmpdir:
        frame_paths: list[Path] = []
        for idx, ts in enumerate(timestamps, start=1):
            frame_file = Path(tmpdir) / f"frame_{idx}.jpg"
            proc = subprocess.run(
                [
                    binary,
                    "-y",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    str(frame_file),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not frame_file.is_file():
                raise RuntimeError(
                    f"ffmpeg failed to extract frame at {ts:.2f}s (exit {proc.returncode}): {proc.stderr.strip()}"
                )
            frame_paths.append(frame_file)

        panels: list[Image.Image] = []
        try:
            for path in frame_paths:
                with Image.open(path) as img:
                    rgb = img.convert("RGB")
                    scale = panel_width / max(1, rgb.width)
                    resized = rgb.resize((panel_width, max(1, round(rgb.height * scale))), Image.Resampling.LANCZOS)
                    panels.append(resized)
            gap = 12
            total_width = sum(p.width for p in panels) + gap * (len(panels) - 1)
            max_height = max(p.height for p in panels)
            sheet = Image.new("RGB", (total_width, max_height), (24, 24, 24))
            cursor_x = 0
            for panel in panels:
                sheet.paste(panel, (cursor_x, 0))
                cursor_x += panel.width + gap
            sheet.save(output_image_path, format="JPEG", quality=90)
        finally:
            for panel in panels:
                panel.close()
    return output_image_path
