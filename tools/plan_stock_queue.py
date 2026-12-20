#!/usr/bin/env python3
"""Plan fresh Adobe Stock image or video queues using local `agy` (default) or `codex` CLI."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.cli_models import (
    VALID_CLI_EFFORTS,
    format_cli_models_report,
    load_cli_models_state,
    scan_all_cli_models,
)
from stock_pipeline.cli_usage import format_task_usage_report
from stock_pipeline.creative_catalogs import AUTO_PRESET_ID, format_catalog_listing
from stock_pipeline.gflow_video import DEFAULT_VIDEO_MODEL, DEFAULT_VIDEO_SCALE
from stock_pipeline.queue_planner import (
    VALID_BRIEF_MODES,
    VALID_IMAGE_TYPES,
    VALID_KINDS,
    VALID_PLANNERS,
    VALID_REMIX_MODES,
    VALID_VIDEO_PLANNER_MODES,
    VALID_VIDEO_TYPES,
    parse_trends_keywords,
    plan_stock_queue,
    run_manual_trends_research,
)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "Read Google Trends signals + optional style-grammar notes, deduplicate against local "
            "history, invoke local `agy` (default) or `codex` CLI in read-only planning mode, and "
            "write a strictly validated Adobe Stock image or video queue JSON."
        )
    )
    parser.add_argument(
        "--kind",
        choices=VALID_KINDS,
        default=None,
        help="Target queue type: `image` (queues/incoming/) or `video` (queues/video/). Required unless listing catalogs.",
    )
    parser.add_argument(
        "--list-styles",
        action="store_true",
        help="Print all available visual style presets from config/visual_styles.json and exit.",
    )
    parser.add_argument(
        "--list-camera-motions",
        action="store_true",
        help="Print all available camera & subject motion presets from config/camera_motions.json and exit.",
    )
    parser.add_argument(
        "--scan-cli-models",
        action="store_true",
        help="Scan local `agy` CLI and `codex` CLI for available/new models, save to output/stock_manager/cli_models.json, and exit.",
    )
    parser.add_argument(
        "--image-type",
        choices=VALID_IMAGE_TYPES,
        default=None,
        help=f"For --kind image: {', '.join(VALID_IMAGE_TYPES)} (default: commercial_background, or auto-detected from --remix-from).",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="Number of assets/videos to plan (any positive integer; large batches auto-chunk; default: 4 for image, 3 for video).",
    )
    parser.add_argument(
        "--trends",
        type=Path,
        action="append",
        default=[],
        help="Optional Trends JSON path (repeatable). Defaults to the newest matching report in work_io/topic_finder/.",
    )
    parser.add_argument(
        "--allow-no-trends",
        action="store_true",
        help="Allow planning without a local Trends JSON report (uses seasonal window + style refs).",
    )
    parser.add_argument(
        "--style-refs",
        type=Path,
        default=None,
        help="Optional directory of .md/.txt/.json style grammar notes (default: work_io/style_refs/<kind>).",
    )
    parser.add_argument(
        "--aspect-ratios",
        default=None,
        help="Comma-separated allowed aspect ratios (e.g. '16:9,9:16,1:1,4:3,3:4,3:2,2:3,4:5,5:4'; defaults to the selected type's recommended ratio).",
    )
    parser.add_argument(
        "--icons-per-image",
        type=int,
        default=None,
        help="For --image-type icon_set: number of icons per image (e.g. 4, 6, 8, 9, 12, 16; default: 4 or auto-detected from --remix-from).",
    )
    parser.add_argument(
        "--video-mode",
        choices=VALID_VIDEO_PLANNER_MODES,
        default=None,
        help=f"For --kind video: {', '.join(VALID_VIDEO_PLANNER_MODES)} (default: t2v, or auto-detected from --remix-from).",
    )
    parser.add_argument(
        "--video-type",
        choices=VALID_VIDEO_TYPES,
        default=None,
        help=f"For --kind video: {', '.join(VALID_VIDEO_TYPES)} (default: mixed_commercial, or auto-detected from --remix-from).",
    )
    parser.add_argument(
        "--video-model",
        default=DEFAULT_VIDEO_MODEL,
        help=f"For --kind video: gflow video model (default: {DEFAULT_VIDEO_MODEL}).",
    )
    parser.add_argument(
        "--video-scale",
        choices=("1080p", "4k"),
        default=DEFAULT_VIDEO_SCALE,
        help=f"For --kind video: Flow export scale (default: {DEFAULT_VIDEO_SCALE}).",
    )
    parser.add_argument(
        "--video-duration",
        type=int,
        default=8,
        help="For --kind video: preferred duration in seconds (5-15, default: 8; max 10 for i2v_loop/end-frame).",
    )
    parser.add_argument(
        "--initial-frame",
        type=Path,
        default=None,
        help="Optional starting keyframe image path for --kind video --video-mode i2v/i2v_loop.",
    )
    parser.add_argument(
        "--end-frame",
        type=Path,
        default=None,
        help="Optional ending keyframe image path for --kind video --video-mode i2v.",
    )
    parser.add_argument(
        "--reference-image",
        type=Path,
        action="append",
        default=[],
        help="Optional reference/ingredient image path for --kind video --video-mode r2v (repeatable, up to model ref_cap).",
    )
    parser.add_argument(
        "--visual-style",
        default=AUTO_PRESET_ID,
        help="Shared visual style preset ID from config/visual_styles.json (works for BOTH image and video; e.g. auto, mix_variety, claymation_3d, wool_felt_plush, editorial_gouache). Run --list-styles to see all.",
    )
    parser.add_argument(
        "--camera-motion",
        default=AUTO_PRESET_ID,
        help="For --kind video: camera motion preset ID from config/camera_motions.json (e.g. auto, mix_variety, orbit_360, slow_dolly_in, tracking_side_follow). Run --list-camera-motions to see all.",
    )
    parser.add_argument(
        "--subject-motion",
        default=AUTO_PRESET_ID,
        help="For --kind video: subject/entity motion preset ID from config/camera_motions.json (e.g. auto, idle_cute_alive, walking_striding, hero_showcase_turn).",
    )
    parser.add_argument(
        "--planner",
        choices=VALID_PLANNERS,
        default="agy",
        help="Local subscription CLI used for topic/prompt planning (default: agy).",
    )
    parser.add_argument(
        "--planner-model",
        default=None,
        help="Optional explicit model override passed to `agy --model` or `codex --model` (defaults to saved CLI preference; AGY defaults to gemini-4-neon).",
    )
    parser.add_argument(
        "--planner-effort",
        choices=VALID_CLI_EFFORTS,
        default=None,
        help="Optional thinking/reasoning effort passed to `agy --effort` or `codex -c model_reasoning_effort=...` (AGY defaults to high).",
    )
    parser.add_argument(
        "--brief-mode",
        choices=VALID_BRIEF_MODES,
        default="auto",
        help="How `agy` receives the planning brief: auto (default), inline, or file.",
    )
    parser.add_argument(
        "--avoid-topics",
        action="append",
        default=[],
        help="Additional topic/theme keywords to avoid (repeatable).",
    )
    parser.add_argument(
        "--no-default-avoid",
        action="store_true",
        help="Disable the built-in avoid list (only use --avoid-topics).",
    )
    parser.add_argument(
        "--idea",
        default="",
        help="Optional manual topic/creative direction (Chinese or English) for AI research and prompt generation.",
    )
    parser.add_argument(
        "--trends-keywords",
        default="",
        help="Optional comma-separated English keywords to run live local Google Trends research before planning.",
    )
    parser.add_argument(
        "--trends-geo",
        default="US",
        help="Region code for --trends-keywords live lookup (default: US; pass GLOBAL for worldwide).",
    )
    parser.add_argument(
        "--web-research",
        action="store_true",
        help="Allow the planner CLI to perform brief read-only web research on design trends and demand (never stock.adobe.com).",
    )
    parser.add_argument(
        "--extra-instructions",
        default="",
        help="Optional extra art-direction or niche guidance for this batch.",
    )
    parser.add_argument(
        "--remix-from",
        type=Path,
        default=None,
        help="Existing queue JSON path to lock art style from and generate a new queue with swapped theme/object(s).",
    )
    parser.add_argument(
        "--remix-mode",
        choices=VALID_REMIX_MODES,
        default="batch_swap",
        help="With --remix-from: `batch_swap` (1:1 rewrite per selected item) or `style_expand` (unlimited new items in same style).",
    )
    parser.add_argument(
        "--remix-items",
        default=None,
        help="Optional 1-based item selector from --remix-from (e.g. 'all', '1', '1,3', '1-4'; default: all).",
    )
    parser.add_argument(
        "--remix-instruction",
        default="",
        help="Theme/object/holiday swap instruction for --remix-from (Chinese or English; falls back to --idea).",
    )
    parser.add_argument(
        "--lock-palette",
        action="store_true",
        help="With --remix-from: strictly lock exact source palette colors (default adapts hue to new theme while keeping tone/saturation).",
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=None,
        help="Optional SQLite registry path for image history dedupe (default: data/stock_pipeline.sqlite).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output queue JSON path (defaults to queues/incoming/ for image or queues/video/ for video).",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=3,
        help="Maximum planner attempts with automatic validation and surgical partial repair (default: 3).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Timeout in seconds per planner CLI invocation (default: 300).",
    )
    parser.add_argument(
        "--dry-run-prompt",
        action="store_true",
        help="Build and save the planning brief JSON and print prompt stats without invoking agy/codex.",
    )
    parser.add_argument(
        "--strict-skill-audit",
        action="store_true",
        help="Enforce `stock-2d-json-rules` 0-token audit_2d_queue gate during image planning (triggers automatic surgical repair on violations).",
    )
    parser.add_argument(
        "--usage-summary-out",
        type=Path,
        default=None,
        help="Optional path to write this task's structured CLI usage report JSON (in addition to output/usage/cli_usage.jsonl).",
    )
    parser.add_argument(
        "--no-usage-report",
        action="store_true",
        help="Suppress printing the post-task CLI usage report block (usage is still logged to output/usage/cli_usage.jsonl).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Print only the final generated queue JSON path to stdout (useful for shell/PowerShell chaining).",
    )
    args = parser.parse_args(argv)
    if not args.kind and not args.list_styles and not args.list_camera_motions and not args.scan_cli_models:
        parser.error("the following arguments are required: --kind")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.scan_cli_models:
        scan_res = scan_all_cli_models(PROJECT_ROOT)
        print(format_cli_models_report(scan_res))
        return 0
    if args.list_styles or args.list_camera_motions:
        if args.list_styles:
            print(format_catalog_listing(PROJECT_ROOT, catalog="styles"))
        if args.list_styles and args.list_camera_motions:
            print()
        if args.list_camera_motions:
            print(format_catalog_listing(PROJECT_ROOT, catalog="camera"))
        return 0
    log_fn = (lambda _msg: None) if args.quiet else (lambda msg: print(msg, flush=True))
    prefs = load_cli_models_state(PROJECT_ROOT).get("planner_prefs") or {}
    eff_planner_model = (
        args.planner_model
        if args.planner_model is not None
        else (prefs.get(f"{args.planner}_model") or None)
    )
    eff_planner_effort = (
        args.planner_effort
        if args.planner_effort is not None
        else (prefs.get(f"{args.planner}_effort") or None)
    )
    trends_paths = list(args.trends)
    if args.trends_keywords.strip():
        kws = parse_trends_keywords(args.trends_keywords)
        if kws:
            report_path, _summary, warnings = run_manual_trends_research(
                PROJECT_ROOT,
                keywords=kws,
                geo=args.trends_geo,
                kind=args.kind,
                progress=log_fn,
            )
            trends_paths.insert(0, report_path)
            for warning in warnings:
                log_fn(f"[trends] warning: {warning}")
    try:
        result = plan_stock_queue(
            project_root=PROJECT_ROOT,
            kind=args.kind,
            image_type=args.image_type,
            count=args.count,
            trends_paths=trends_paths,
            allow_no_trends=args.allow_no_trends,
            style_refs_dir=args.style_refs,
            aspect_ratios=args.aspect_ratios,
            icons_per_image=args.icons_per_image,
            video_mode=args.video_mode,
            video_type=args.video_type,
            video_model=args.video_model,
            video_scale=args.video_scale,
            video_duration=args.video_duration,
            video_initial_frame=args.initial_frame,
            video_end_frame=args.end_frame,
            video_reference_images=args.reference_image,
            visual_style=args.visual_style,
            camera_motion=args.camera_motion,
            subject_motion=args.subject_motion,
            planner=args.planner,
            planner_model=eff_planner_model,
            planner_effort=eff_planner_effort,
            brief_mode=args.brief_mode,
            avoid_topics=args.avoid_topics,
            include_default_avoid=not args.no_default_avoid,
            user_topic_idea=args.idea,
            enable_web_research=args.web_research,
            extra_instructions=args.extra_instructions,
            remix_from=args.remix_from,
            remix_mode=args.remix_mode,
            remix_item_indices=args.remix_items,
            remix_instruction=args.remix_instruction,
            remix_palette_mode="lock_exact" if args.lock_palette else "adapt_tone",
            output_path=args.output,
            usage_summary_out=args.usage_summary_out,
            database_path=args.database,
            max_attempts=args.max_attempts,
            timeout_seconds=args.timeout,
            dry_run_prompt=args.dry_run_prompt,
            enforce_skill_audit=args.strict_skill_audit,
            progress=log_fn,
        )
    except Exception as exc:
        partial_usage = getattr(exc, "usage_report", None)
        if partial_usage and not args.no_usage_report and not args.quiet:
            print(format_task_usage_report(partial_usage), file=sys.stderr, flush=True)
        raise

    if result.dry_run_prompt:
        if args.quiet:
            print(result.brief_path)
        else:
            print(f"Dry-run brief saved to: {result.brief_path}")
            print(
                f"Kind={result.kind} | Planner={result.planner} | "
                f"Trends={result.trends_files or ['(none)']} | "
                f"StyleRefs={result.style_ref_files or ['(none)']} | "
                f"HistoricalThemes={result.existing_theme_count} | "
                f"InlinePromptChars={len(result.prompt_preview)}"
            )
        return 0

    assert result.output_path is not None and result.queue is not None
    if args.quiet:
        print(result.output_path)
        return 0

    items = result.queue.get("assets") if result.kind == "image" else result.queue.get("videos")
    remix_part = (
        f" | Remix: {result.remix_source_file} ({result.remix_mode}/{result.remix_palette_mode})"
        if result.remix_source_file
        else ""
    )
    print(f"Saved planned {result.kind} queue: {result.output_path}")
    print(
        f"Run ID: {result.queue['run_id']} | Items: {len(items or [])} | "
        f"Planner: {result.planner} (attempts={result.attempts}){remix_part} | "
        f"Trends: {', '.join(result.trends_files) or '(none)'} | "
        f"Deduplicated against {result.existing_theme_count} historical themes"
    )
    for idx, item in enumerate(items or [], start=1):
        label = item.get("asset_id") or f"#{idx}"
        aspect = item.get("aspect_ratio") or ("1:1" if result.image_type == "icon_set" else "")
        if result.kind == "video":
            vmode = f"{item.get('mode', 't2v')}{'-loop' if item.get('loop') else ''}"
            cam_part = f" | cam={item['camera_motion']}" if item.get("camera_motion") else ""
            style_part = f" | style={item['visual_style']}" if item.get("visual_style") else ""
            extra = f" | {vmode} {item.get('duration')}s {item.get('scale')}{cam_part}{style_part}"
        else:
            item_style = (item.get("research") or {}).get("visual_style") if isinstance(item.get("research"), dict) else ""
            style_part = f" | style={item_style}" if item_style else ""
            extra = f" | {item.get('source_type')}{style_part}"
        print(f"  - [{label}] ({aspect}{extra}) {item.get('theme')}")
    if result.usage_report and not args.no_usage_report:
        print()
        print(format_task_usage_report(result.usage_report), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
