#!/usr/bin/env python3
"""Minimal end-to-end Adobe Stock video production runner powered by gflow-cli."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.adobe_csv import build_adobe_csv, validate_csv_videos
from stock_pipeline.adobe_uploader import upload_video_draft
from stock_pipeline.gflow_video import (
    DEFAULT_VIDEO_MODEL,
    DEFAULT_VIDEO_SCALE,
    GFlowVideoPacing,
    GFlowVideos,
    validate_video_generation_request,
)
from stock_pipeline.google_trends import now_kl_iso, write_json_atomic
from stock_pipeline.metadata_generator import (
    NEMOTRON_VL_MODEL,
    NIM_METADATA_PRESET,
    STEP_5_PREVIEW_MODEL,
    generate_metadata_for_asset,
    parse_metadata_json,
)
from stock_pipeline.metadata_validator import enrich_metadata, parse_categories, validate_metadata
from stock_pipeline.video_qc import (
    ADOBE_VIDEO_MAX_FILENAME_CHARS,
    extract_contact_sheet,
    inspect_video,
    nearest_allowed_fps,
    prepare_adobe_video,
)


ASSET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,25}$")
ADOBE_VIDEO_METADATA_ROUTES: tuple[tuple[str, str], ...] = (
    ("nim", STEP_5_PREVIEW_MODEL),
    ("nim", NEMOTRON_VL_MODEL),
    ("vertex", "gemini-4-hydrogen"),
    ("vertex", "gemini-3.8-flash"),
)


def load_video_queue(queue_path: Path) -> dict[str, Any]:
    data = json.loads(queue_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("video queue JSON must be an object with 'run_id' and 'videos'")
    run_id = str(data.get("run_id") or "").strip()
    if not run_id:
        raise ValueError("video queue must specify a non-empty 'run_id'")
    videos = data.get("videos")
    if not isinstance(videos, list) or not videos:
        raise ValueError("video queue must contain a non-empty 'videos' list")
    return data


def _resolve_optional_path(raw: str | None, *, base_dir: Path) -> Path | None:
    if not raw:
        return None
    p = Path(raw)
    if p.is_absolute():
        return p
    rel_to_queue = base_dir / p
    if rel_to_queue.exists():
        return rel_to_queue
    return PROJECT_ROOT / p


def normalize_and_validate_queue(
    queue: dict[str, Any],
    *,
    queue_dir: Path,
    default_model: str,
    default_scale: str,
    default_max_credits: int | None,
    check_files_exist: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    seen_ids: set[str] = set()
    normalized: list[dict[str, Any]] = []
    all_warnings: list[str] = []

    for idx, raw in enumerate(queue["videos"], start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"videos[{idx - 1}] must be a JSON object")
        asset_id = str(raw.get("asset_id") or "").strip()
        if not asset_id or not ASSET_ID_RE.fullmatch(asset_id):
            raise ValueError(
                f"videos[{idx - 1}].asset_id {asset_id!r} must match {ASSET_ID_RE.pattern} "
                f"(so <asset_id>.mp4 stays within Adobe's {ADOBE_VIDEO_MAX_FILENAME_CHARS}-char limit)"
            )
        if asset_id in seen_ids:
            raise ValueError(f"duplicate asset_id in queue: {asset_id}")
        seen_ids.add(asset_id)

        theme = str(raw.get("theme") or "").strip()
        prompt = str(raw.get("prompt") or "").strip()
        if not theme or not prompt:
            raise ValueError(f"{asset_id}: 'theme' and 'prompt' are required")

        mode = str(raw.get("mode") or "t2v").strip().lower()
        model = str(raw.get("model") or default_model).strip()
        scale = str(raw.get("scale") or default_scale).strip().lower()
        aspect_ratio = str(raw.get("aspect_ratio") or "16:9").strip()
        duration = int(raw.get("duration") if raw.get("duration") is not None else 8)
        loop = bool(raw.get("loop", False))
        item_max_credits = (
            int(raw["max_credits"]) if raw.get("max_credits") is not None else default_max_credits
        )
        initial_frame = _resolve_optional_path(raw.get("initial_frame"), base_dir=queue_dir)
        end_frame = _resolve_optional_path(raw.get("end_frame"), base_dir=queue_dir)

        warnings = validate_video_generation_request(
            mode=mode,
            model=model,
            aspect_ratio=aspect_ratio,
            duration=duration,
            scale=scale,
            initial_frame=initial_frame,
            end_frame=end_frame,
            loop=loop,
            max_credits=item_max_credits,
            check_files_exist=check_files_exist,
        )
        all_warnings.extend(f"[{asset_id}] {w}" for w in warnings)

        upload_filename = f"{asset_id}.mp4"
        if len(upload_filename) > ADOBE_VIDEO_MAX_FILENAME_CHARS:
            raise ValueError(
                f"{asset_id}: upload filename {upload_filename!r} exceeds {ADOBE_VIDEO_MAX_FILENAME_CHARS} chars"
            )

        normalized.append(
            {
                "asset_id": asset_id,
                "theme": theme,
                "prompt": prompt,
                "mode": mode,
                "model": model,
                "scale": scale,
                "aspect_ratio": aspect_ratio,
                "duration": duration,
                "loop": loop,
                "initial_frame": initial_frame,
                "end_frame": initial_frame if (loop and end_frame is None) else end_frame,
                "max_credits": item_max_credits,
                "upload_filename": upload_filename,
            }
        )

    return normalized, all_warnings


def _build_metadata_client(provider: str) -> Any:
    import main as legacy

    if provider in {"google", "vertex"}:
        mode = legacy.get_google_auth_mode(PROJECT_ROOT)
        if mode == "adc":
            cfg = legacy.get_vertex_ai_config(PROJECT_ROOT)
            return legacy.build_google_client(project=cfg["project"], location=cfg["location"])
        if mode == "api_key":
            return legacy.build_google_client(api_key=legacy.get_google_api_key(PROJECT_ROOT))
        raise ValueError(f"unsupported GOOGLE_AUTH_MODE: {mode}")
    if provider == "nim":
        return legacy.build_nim_metadata_client(legacy.get_nim_api_key(PROJECT_ROOT))
    if provider == "openrouter":
        return legacy.build_openrouter_metadata_client(legacy.get_openrouter_api_key(PROJECT_ROOT))
    raise ValueError(f"unsupported metadata provider: {provider}")


_VERTICAL_TAGS = frozenset({"vertical video", "vertical", "portrait video", "9:16", "9x16"})
_HORIZONTAL_TAGS = frozenset({"horizontal video", "widescreen", "landscape video", "16:9", "16x9"})
_FOUR_K_TAGS = frozenset({"4k", "4k video", "4k footage", "uhd", "ultra hd", "2160p"})
_LOOP_TAGS = frozenset({"seamless loop", "loop", "looping", "loop background", "endless loop"})


def sanitize_video_metadata_tags(
    parsed: dict[str, Any],
    *,
    qc_report: dict[str, Any],
    aspect_ratio: str,
    loop: bool,
) -> dict[str, Any]:
    """Strip factually contradictory technical tags (orientation, 4K, loop) before validation."""
    keywords = parsed.get("keywords")
    if not isinstance(keywords, list):
        return parsed
    width = int(qc_report.get("width") or 0)
    height = int(qc_report.get("height") or 0)
    is_vertical = (height > width) if (width and height) else (aspect_ratio == "9:16")
    is_4k = max(width, height) >= 3840

    banned: set[str] = set()
    if not is_vertical:
        banned.update(_VERTICAL_TAGS)
    else:
        banned.update(_HORIZONTAL_TAGS)
    if not is_4k:
        banned.update(_FOUR_K_TAGS)
    if not loop:
        banned.update(_LOOP_TAGS)

    cleaned = [kw for kw in keywords if not (isinstance(kw, str) and kw.strip().lower() in banned)]
    return {**parsed, "keywords": cleaned}


def generate_validated_video_metadata(
    *,
    item: dict[str, Any],
    qc_report: dict[str, Any],
    contact_sheet_path: Path,
    metadata_provider: str,
    metadata_model: str | None,
    categories: dict[int, str],
    category_text: str,
    system_prompt: str,
    metadata_fn: Callable[..., str] | None = None,
    client_factory: Callable[[str], Any] | None = None,
    progress=print,
) -> tuple[dict[str, Any], str]:
    """Run vision metadata on the 3-frame contact sheet and validate against Adobe Stock rules."""
    asset_id = item["asset_id"]
    spec_context = (
        f"Video technical spec (verified by ffprobe): "
        f"resolution={qc_report.get('width')}x{qc_report.get('height')}, "
        f"aspect_ratio={item['aspect_ratio']}, "
        f"duration={qc_report.get('duration_seconds')}s, "
        f"fps={qc_report.get('fps')}, "
        f"audio={'none (stripped)' if qc_report.get('audio_stripped') else 'present'}, "
        f"loop={str(item['loop']).lower()}.\n\n"
        f"Video generation prompt:\n{item['prompt']}"
    )

    if metadata_provider == NIM_METADATA_PRESET and not metadata_model:
        routes: list[tuple[str, str]] = list(ADOBE_VIDEO_METADATA_ROUTES)
    else:
        resolved_model = metadata_model or (
            STEP_5_PREVIEW_MODEL if metadata_provider == "nim" else "gemini-3.8-flash"
        )
        routes = [(metadata_provider, resolved_model), (metadata_provider, resolved_model)]

    generator = metadata_fn or generate_metadata_for_asset
    make_client = client_factory or _build_metadata_client
    clients: dict[str, Any] = {}
    repair_reason: str | None = None
    last_error: Exception | None = None

    for provider, model in routes:
        prompt_text = system_prompt
        if repair_reason:
            prompt_text += (
                f"\n\nA previous attempt failed validation: {repair_reason}\n"
                "Re-assess the 3-frame contact sheet and write a fresh title and 35-49 unique keywords."
            )
        try:
            if provider not in clients:
                clients[provider] = make_client(provider) if metadata_fn is None else object()
            progress(f"[{asset_id}] metadata -> {provider}:{model}")
            raw = generator(
                client=clients[provider],
                provider=provider,
                image_path=contact_sheet_path,
                theme=item["theme"],
                generation_prompt=spec_context,
                category_list=category_text,
                system_prompt=prompt_text,
                model=model,
                temperature=0.2,
                top_p=0.9,
                asset_id=asset_id,
                project_root=PROJECT_ROOT,
                platform="Adobe Stock",
            )
            parsed = sanitize_video_metadata_tags(
                parse_metadata_json(raw),
                qc_report=qc_report,
                aspect_ratio=item["aspect_ratio"],
                loop=bool(item["loop"]),
            )
            validated = validate_metadata(
                enrich_metadata(parsed, asset_id),
                asset_id,
                categories,
                max_title_chars=70,
                min_expected_keywords=35,
                hard_max_keywords=49,
            )
            return validated, raw
        except Exception as exc:
            last_error = exc
            repair_reason = str(exc)
            progress(f"[{asset_id}] metadata attempt {provider}:{model} failed: {repair_reason}")

    raise RuntimeError(f"[{asset_id}] metadata generation failed across all routes: {last_error}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Generate Adobe Stock-ready videos with gflow-cli (omni-1.2-flash), "
            "strip AI audio with ffmpeg, validate Adobe technical allow-lists with ffprobe, "
            "generate 3-frame vision metadata, and stage videos + UTF-8 CSV for SFTP/web upload."
        )
    )
    parser.add_argument("--queue", type=Path, required=True, help="Path to video queue JSON file.")
    parser.add_argument(
        "--model",
        default=DEFAULT_VIDEO_MODEL,
        help=f"Default gflow video model when omitted per item (default: {DEFAULT_VIDEO_MODEL}).",
    )
    parser.add_argument(
        "--scale",
        choices=("1080p", "4k"),
        default=DEFAULT_VIDEO_SCALE,
        help=f"Target Flow export resolution (default: {DEFAULT_VIDEO_SCALE}; 720p is rejected by Adobe Stock).",
    )
    parser.add_argument(
        "--max-credits",
        type=int,
        default=None,
        help="Optional per-video hard credit cap passed to gflow --max-credits.",
    )
    parser.add_argument(
        "--upscale-delay-min",
        type=int,
        default=30,
        help="Minimum random wait in seconds between generation and upscale (default: 30).",
    )
    parser.add_argument(
        "--upscale-delay-max",
        type=int,
        default=120,
        help="Maximum random wait in seconds between generation and upscale (default: 120).",
    )
    parser.add_argument(
        "--pause-every",
        type=int,
        default=5,
        help="Pause 15-30 min after every N videos (default: 5; 0 disables batch pauses).",
    )
    parser.add_argument(
        "--metadata-provider",
        choices=("nim", "vertex", "google", "openrouter", "skip"),
        default="nim",
        help="Vision metadata provider for 3-frame contact sheet tagging (default: nim).",
    )
    parser.add_argument(
        "--metadata-model",
        default=None,
        help="Optional explicit metadata model override (defaults to Adobe fallback chain when provider=nim).",
    )
    parser.add_argument(
        "--keep-audio",
        action="store_true",
        help="Keep original audio track instead of stripping AI audio (not recommended for Adobe Stock).",
    )
    parser.add_argument(
        "--auto-fix-fps",
        action="store_true",
        help="If ffprobe detects a non-standard FPS, re-encode to the nearest Adobe-accepted CFR with libx264.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory (default: output/stock_videos/<run_id>).",
    )
    parser.add_argument("--resume", action="store_true", help="Reuse already generated videos and validated metadata.")
    parser.add_argument("--dry-run", action="store_true", help="Validate queue and print planned gflow steps only.")
    parser.add_argument(
        "--upload-draft",
        action="store_true",
        help="Upload staged MP4s + CSV as Adobe Stock drafts via existing Playwright uploader (never clicks Submit).",
    )
    parser.add_argument(
        "--upload-dry-run",
        action="store_true",
        help="Run Playwright uploader in --dry-run mode after staging (validates files/CSV without opening Adobe).",
    )
    parser.add_argument("--cdp", default=None, help="Existing Edge/Chrome CDP endpoint, e.g. http://127.0.0.1:9222.")
    parser.add_argument("--user-data-dir", default=None, help="Persistent Edge profile directory when --cdp is omitted.")
    parser.add_argument(
        "--upload-timeout",
        type=int,
        default=300000,
        help="Playwright timeout in ms for Adobe video upload/CSV processing (default: 300000).",
    )
    return parser.parse_args(argv)


def run_video_queue(
    *,
    queue_path: Path,
    default_model: str = DEFAULT_VIDEO_MODEL,
    default_scale: str = DEFAULT_VIDEO_SCALE,
    max_credits: int | None = None,
    pacing: GFlowVideoPacing = GFlowVideoPacing(),
    metadata_provider: str = "nim",
    metadata_model: str | None = None,
    strip_audio: bool = True,
    auto_fix_fps: bool = False,
    output_dir: Path | None = None,
    resume: bool = False,
    dry_run: bool = False,
    upload_draft: bool = False,
    upload_dry_run: bool = False,
    cdp: str | None = None,
    user_data_dir: str | None = None,
    upload_timeout_ms: int = 300000,
    video_runner: GFlowVideos | None = None,
    prepare_fn: Callable[..., Path] = prepare_adobe_video,
    inspect_fn: Callable[..., dict[str, Any]] = inspect_video,
    contact_sheet_fn: Callable[..., Path] = extract_contact_sheet,
    metadata_fn: Callable[..., str] | None = None,
    client_factory: Callable[[str], Any] | None = None,
    upload_fn: Callable[..., None] = upload_video_draft,
    progress=print,
) -> dict[str, Any]:
    resolved_queue = queue_path if queue_path.is_absolute() else PROJECT_ROOT / queue_path
    queue = load_video_queue(resolved_queue)
    run_id = str(queue["run_id"]).strip()
    items, warnings = normalize_and_validate_queue(
        queue,
        queue_dir=resolved_queue.parent,
        default_model=default_model,
        default_scale=default_scale,
        default_max_credits=max_credits,
        check_files_exist=not dry_run,
    )
    for warning in warnings:
        progress(f"WARNING: {warning}")

    out_root = (
        (output_dir if output_dir.is_absolute() else PROJECT_ROOT / output_dir)
        if output_dir is not None
        else PROJECT_ROOT / "output" / "stock_videos" / run_id
    )

    if dry_run:
        progress(f"Dry run OK: run_id={run_id}, videos={len(items)}, output={out_root}")
        for item in items:
            progress(
                f"  - {item['asset_id']} | mode={item['mode']} | model={item['model']} | "
                f"aspect={item['aspect_ratio']} | duration={item['duration']}s | "
                f"scale={item['scale']} | loop={item['loop']} | file={item['upload_filename']}"
            )
        return {
            "run_id": run_id,
            "dry_run": True,
            "total": len(items),
            "succeeded": len(items),
            "failed": 0,
            "warnings": warnings,
            "output_dir": str(out_root),
        }

    runner = video_runner or GFlowVideos(
        model=default_model,
        scale=default_scale,
        max_credits=max_credits,
        pacing=pacing,
    )

    category_text = (PROJECT_ROOT / "category-code.txt").read_text(encoding="utf-8")
    categories = parse_categories(category_text)
    system_prompt = (PROJECT_ROOT / "config" / "prompts" / "video_metadata_v1.txt").read_text(encoding="utf-8")

    assets_root = out_root / "assets"
    staging_dir = out_root / "adobe_upload"
    assets_root.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    staged_records: list[dict[str, Any]] = []
    manifest_items: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for item in items:
        asset_id = item["asset_id"]
        asset_dir = assets_root / asset_id
        asset_dir.mkdir(parents=True, exist_ok=True)
        raw_video_path = asset_dir / "raw_gflow.mp4"
        final_video_path = asset_dir / item["upload_filename"]
        qc_path = asset_dir / "qc.json"
        sheet_path = asset_dir / "contact_sheet.jpg"
        meta_path = asset_dir / "metadata.json"
        meta_raw_path = asset_dir / "metadata_raw.txt"

        try:
            media_id: str | None = None
            if not (resume and raw_video_path.is_file()):
                gen_result = runner.generate(
                    asset_id=asset_id,
                    prompt=item["prompt"],
                    output_path=raw_video_path,
                    mode=item["mode"],
                    aspect_ratio=item["aspect_ratio"],
                    duration=item["duration"],
                    scale=item["scale"],
                    model=item["model"],
                    initial_frame=item["initial_frame"],
                    end_frame=item["end_frame"],
                    loop=item["loop"],
                    max_credits=item["max_credits"],
                    progress=progress,
                )
                media_id = gen_result.media_id
            else:
                progress(f"[{asset_id}] resuming with existing raw video {raw_video_path.name}")

            if not (resume and final_video_path.is_file()):
                prepare_fn(raw_video_path, final_video_path, strip_audio=strip_audio, normalize_fps=None)

            qc_report = inspect_fn(
                asset_id,
                final_video_path,
                aspect_ratio=item["aspect_ratio"],
                require_no_audio=strip_audio,
            )

            if not qc_report["all_passed"] and auto_fix_fps and not qc_report.get("fps_valid") and qc_report.get("video_valid"):
                target_fps = nearest_allowed_fps(qc_report.get("fps"))
                progress(
                    f"[{asset_id}] non-standard FPS {qc_report.get('fps')} -> re-encoding to {target_fps:g} fps CFR"
                )
                prepare_fn(raw_video_path, final_video_path, strip_audio=strip_audio, normalize_fps=target_fps)
                qc_report = inspect_fn(
                    asset_id,
                    final_video_path,
                    aspect_ratio=item["aspect_ratio"],
                    require_no_audio=strip_audio,
                )

            write_json_atomic(qc_report, qc_path)
            if not qc_report["all_passed"]:
                raise RuntimeError(f"video QC failed: {'; '.join(qc_report.get('issues') or ['unknown QC error'])}")

            if not (resume and sheet_path.is_file()):
                contact_sheet_fn(
                    final_video_path,
                    sheet_path,
                    duration_seconds=float(qc_report.get("duration_seconds") or item["duration"]),
                )

            metadata: dict[str, Any] | None = None
            if metadata_provider != "skip":
                if resume and meta_path.is_file():
                    cached_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    metadata = validate_metadata(
                        cached_meta,
                        asset_id,
                        categories,
                        max_title_chars=70,
                        min_expected_keywords=35,
                        hard_max_keywords=49,
                    )
                    progress(f"[{asset_id}] reused validated metadata.json")
                else:
                    metadata, raw_meta = generate_validated_video_metadata(
                        item=item,
                        qc_report=qc_report,
                        contact_sheet_path=sheet_path,
                        metadata_provider=metadata_provider,
                        metadata_model=metadata_model,
                        categories=categories,
                        category_text=category_text,
                        system_prompt=system_prompt,
                        metadata_fn=metadata_fn,
                        client_factory=client_factory,
                        progress=progress,
                    )
                    meta_raw_path.write_text(raw_meta, encoding="utf-8")
                    write_json_atomic(metadata, meta_path)

            staged_video = staging_dir / item["upload_filename"]
            shutil.copy2(final_video_path, staged_video)
            if metadata is not None:
                staged_records.append(
                    {
                        "asset_id": asset_id,
                        "upload_filename": item["upload_filename"],
                        "metadata": metadata,
                    }
                )
            manifest_items.append(
                {
                    "asset_id": asset_id,
                    "status": "READY_FOR_SFTP",
                    "media_id": media_id,
                    "upload_filename": item["upload_filename"],
                    "mode": item["mode"],
                    "model": item["model"],
                    "scale": item["scale"],
                    "aspect_ratio": item["aspect_ratio"],
                    "loop": item["loop"],
                    "qc": qc_report,
                    "staged_video": str(staged_video),
                    "contact_sheet": str(sheet_path),
                    "metadata_path": str(meta_path) if metadata is not None else None,
                }
            )
            succeeded += 1
            progress(f"[{asset_id}] READY_FOR_SFTP -> {staged_video.name}")
        except Exception as exc:
            failed += 1
            manifest_items.append(
                {
                    "asset_id": asset_id,
                    "status": "FAILED",
                    "error": str(exc),
                }
            )
            progress(f"[{asset_id}] FAILED: {exc}")

    csv_path: Path | None = None
    if staged_records:
        csv_path = staging_dir / "adobe_stock_video_metadata.csv"
        build_adobe_csv(staged_records, csv_path)
        if failed == 0 and len(staged_records) == len(items):
            validate_csv_videos(csv_path, staging_dir)

    uploaded_draft = False
    if upload_draft or upload_dry_run:
        if failed > 0:
            progress("[video] Adobe draft upload skipped: one or more videos failed processing/QC.")
        elif csv_path is None:
            progress("[video] Adobe draft upload skipped: no metadata CSV was generated.")
        else:
            validate_csv_videos(csv_path, staging_dir)
            progress(
                f"[video] launching Adobe Playwright uploader ({'dry-run' if upload_dry_run else 'draft upload'}) "
                f"for {len(staged_records)} clip(s)..."
            )
            upload_fn(
                PROJECT_ROOT,
                staging_dir,
                csv_path=csv_path,
                cdp=cdp,
                user_data_dir=user_data_dir,
                timeout_ms=upload_timeout_ms,
                dry_run=upload_dry_run,
            )
            uploaded_draft = not upload_dry_run

    summary = {
        "run_id": run_id,
        "generated_at": now_kl_iso(),
        "dry_run": False,
        "total": len(items),
        "succeeded": succeeded,
        "failed": failed,
        "uploaded_draft": uploaded_draft,
        "warnings": warnings,
        "output_dir": str(out_root),
        "staging_dir": str(staging_dir),
        "csv_path": str(csv_path) if csv_path is not None else None,
        "upload_method": "adobe_upload_playwright",
        "items": manifest_items,
    }
    write_json_atomic(summary, staging_dir / "batch_manifest.json")
    return summary


def main(argv=None) -> int:
    args = parse_args(argv)
    pacing = GFlowVideoPacing(
        upscale_min_seconds=args.upscale_delay_min,
        upscale_max_seconds=args.upscale_delay_max,
        pause_after_videos=args.pause_every,
    )
    summary = run_video_queue(
        queue_path=args.queue,
        default_model=args.model,
        default_scale=args.scale,
        max_credits=args.max_credits,
        pacing=pacing,
        metadata_provider=args.metadata_provider,
        metadata_model=args.metadata_model,
        strip_audio=not args.keep_audio,
        auto_fix_fps=args.auto_fix_fps,
        output_dir=args.output_dir,
        resume=args.resume,
        dry_run=args.dry_run,
        upload_draft=args.upload_draft,
        upload_dry_run=args.upload_dry_run,
        cdp=args.cdp,
        user_data_dir=args.user_data_dir,
        upload_timeout_ms=args.upload_timeout,
    )
    print(
        f"Done: total={summary['total']} succeeded={summary['succeeded']} "
        f"failed={summary['failed']} output={summary['output_dir']}"
    )
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
