#!/usr/bin/env python3
"""Plan fresh Adobe Stock image or video queues using local `agy` (default) or `codex` CLI."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.cli_usage import format_task_usage_report
from stock_pipeline.gflow_video import DEFAULT_VIDEO_MODEL, DEFAULT_VIDEO_SCALE
from stock_pipeline.queue_planner import (
    VALID_BRIEF_MODES,
    VALID_IMAGE_TYPES,
    VALID_KINDS,
    VALID_PLANNERS,
    VALID_REMIX_MODES,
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
        required=True,
        help="Target queue type: `image` (queues/incoming/) or `video` (queues/video/).",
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
        help="For --kind video: preferred duration in seconds (5-15, default: 8).",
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
        help="Optional explicit model override passed to `agy --model` or `codex --model`.",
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
        default=2,
        help="Maximum planner attempts with automatic validation repair feedback (default: 2).",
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
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    log_fn = (lambda _msg: None) if args.quiet else (lambda msg: print(msg, flush=True))
    trends_paths = list(args.trends)
    if args.trends_keywords.strip():
        kws = parse_trends_keywords(args.trends_keywords)
        if kws:
            report_path, _summary, warnings = run_manual_trends_research(
                PROJECT_ROOT,
                keywords=kws,
                geo=args.trends_geo,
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
            video_model=args.video_model,
            video_scale=args.video_scale,
            video_duration=args.video_duration,
            planner=args.planner,
            planner_model=args.planner_model,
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
        extra = f" | {item.get('duration')}s {item.get('scale')}" if result.kind == "video" else f" | {item.get('source_type')}"
        print(f"  - [{label}] ({aspect}{extra}) {item.get('theme')}")
    if result.usage_report and not args.no_usage_report:
        print()
        print(format_task_usage_report(result.usage_report), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
