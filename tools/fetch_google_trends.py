#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.google_trends import (
    DEFAULT_CACHE_DIR,
    DEFAULT_CACHE_TTL_SECONDS,
    DEFAULT_DELAY_MAX,
    DEFAULT_DELAY_MIN,
    DEFAULT_DISCOVERY_CATEGORIES,
    DEFAULT_MAX_RATE_LIMIT_ERRORS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_RELATED_DELAY_MAX,
    DEFAULT_RELATED_DELAY_MIN,
    DEFAULT_RSS_GEOS,
    GEO_PRESETS,
    KEYWORD_PRESETS,
    MAX_BATCH_SIZE,
    VALID_BACKENDS,
    VALID_TRENDSPYG_ENGINES,
    VIDEO_DISCOVERY_CATEGORIES,
    GoogleTrendsCollector,
    normalize_keywords,
    now_kl_stamp,
    write_json_atomic,
)


def load_keywords_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        if isinstance(data, list):
            return [str(item) for item in data]
        if isinstance(data, dict) and isinstance(data.get("keywords"), list):
            return [str(item) for item in data["keywords"]]
        raise ValueError("JSON keywords file must be a list of strings or an object with a 'keywords' list.")
    keywords: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        keywords.append(stripped)
    return keywords


def resolve_keywords(
    cli_keywords: Iterable[str],
    keywords_file: Path | None,
    *,
    preset: str | None = None,
) -> list[str]:
    combined: list[str] = []
    if preset and preset != "none":
        combined.extend(KEYWORD_PRESETS[preset])
    if keywords_file is not None:
        source = keywords_file if keywords_file.is_absolute() else PROJECT_ROOT / keywords_file
        combined.extend(load_keywords_file(source))
    for entry in cli_keywords:
        if "," in entry:
            combined.extend(part.strip() for part in entry.split(","))
        else:
            combined.append(entry)
    return normalize_keywords(combined)


def parse_args(argv=None):
    preset_choices = [*sorted(KEYWORD_PRESETS.keys()), "none"]
    default_cat_desc = ", ".join(f"{cid}={name}" for cid, name in DEFAULT_DISCOVERY_CATEGORIES.items())
    video_cat_desc = ", ".join(f"{cid}={name}" for cid, name in VIDEO_DISCOVERY_CATEGORIES.items())
    parser = argparse.ArgumentParser(
        description=(
            "Fetch free local Google Trends signals via official RSS "
            "(https://trends.google.com/trending/rss?geo=US) + trendspy/trendspyg "
            "with zero-keyword --discover auto-scanning, 5-keyword batching, "
            "random jitter delays, and on-disk caching."
        )
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help=(
            "Auto-discover current trends without providing keywords: scans official RSS "
            "(with sports/news noise filtering), scans rising queries in stock-relevant "
            "Google Trends categories, and compares the built-in stock_radar preset. "
            "Automatically enabled when no --keywords/--keywords-file/--preset/--rss-only is given."
        ),
    )
    parser.add_argument(
        "--video",
        action="store_true",
        help=(
            "Switch auto-discovery defaults to stock-video research: uses 'video_radar' "
            "(or 'video_discover_seeds' with --backend trendspyg) and video categories "
            f"({video_cat_desc}). Combine with --gprop youtube to scan YouTube search demand."
        ),
    )
    parser.add_argument(
        "--preset",
        choices=preset_choices,
        default=None,
        help=(
            "Built-in commercial stock keyword radar preset "
            f"({', '.join(preset_choices)}). Defaults to 'stock_radar' in --discover mode."
        ),
    )
    parser.add_argument(
        "--list-presets",
        action="store_true",
        help="List all built-in seed keyword presets and exit without making network requests.",
    )
    parser.add_argument(
        "--discover-cats",
        nargs="+",
        type=int,
        default=None,
        help=f"Google Trends category IDs to scan without seed keywords (default in --discover: {default_cat_desc}).",
    )
    parser.add_argument(
        "--discover-timeframe",
        default="today 3-m",
        help="Timeframe for unseeded category rising-query scans (default: 'today 3-m').",
    )
    parser.add_argument(
        "--skip-categories",
        action="store_true",
        help="Skip unseeded Google Trends category scans even when --discover is active.",
    )
    parser.add_argument(
        "--keywords",
        nargs="+",
        default=[],
        help="Optional seed keywords to compare in batches of up to 5.",
    )
    parser.add_argument(
        "--keywords-file",
        type=Path,
        help="Optional .txt (one keyword per line) or .json file of seed keywords.",
    )
    parser.add_argument(
        "--geo-preset",
        choices=sorted(GEO_PRESETS.keys()),
        default=None,
        help=(
            "Built-in region preset for RSS (and primary/multi Explore geo): "
            f"{', '.join(sorted(GEO_PRESETS.keys()))}. Default RSS uses global_stock (US + GB/DE/FR/NL + MY)."
        ),
    )
    parser.add_argument(
        "--geo",
        default=None,
        help="Primary region code for Explore keyword/category queries (default: US, or first geo of --geo-preset; pass '' for worldwide).",
    )
    parser.add_argument(
        "--explore-geos",
        nargs="+",
        default=None,
        help="Optional multiple region codes to run Explore queries across (e.g. --explore-geos US GB DE FR).",
    )
    parser.add_argument(
        "--explore-preset-geos",
        action="store_true",
        help="Run Explore queries across every region in --geo-preset (or global_stock if omitted).",
    )
    parser.add_argument(
        "--rss-geos",
        nargs="+",
        default=None,
        help=f"One or more region codes for Google Trends RSS feed (default: {' '.join(DEFAULT_RSS_GEOS)}).",
    )
    parser.add_argument(
        "--timeframe",
        default="today 12-m",
        help="Google Trends timeframe for keyword interest (e.g. 'today 12-m', 'today 3-m', '2025-01-01 2025-12-31').",
    )
    parser.add_argument("--cat", type=int, default=0, help="Google Trends category ID for keyword queries (default: 0).")
    parser.add_argument("--gprop", default="", help="Google property filter: '', 'images', 'news', 'youtube', 'froogle'.")
    parser.add_argument(
        "--include-related",
        action="store_true",
        help="Also fetch related top/rising queries per keyword (adds 1 uncached request per keyword).",
    )
    parser.add_argument("--skip-rss", action="store_true", help="Skip fetching Google Trends RSS feeds.")
    parser.add_argument(
        "--rss-only",
        action="store_true",
        help="Fetch only the free official Google Trends RSS feeds without querying Explore.",
    )
    parser.add_argument(
        "--backend",
        choices=list(VALID_BACKENDS),
        default="auto",
        help="Keyword/category query backend: auto (prefers trendspy, then trendspyg), trendspy, trendspyg, or rss_only.",
    )
    parser.add_argument(
        "--trendspyg-engine",
        choices=list(VALID_TRENDSPYG_ENGINES),
        default="http",
        help="Engine for trendspyg backend: http (default, pure HTTP), auto (falls back to Chrome), or browser.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=MAX_BATCH_SIZE,
        help=f"Keywords per interest_over_time batch (1-{MAX_BATCH_SIZE}, default: {MAX_BATCH_SIZE}).",
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=None,
        help=(
            f"Minimum random delay in seconds between live requests "
            f"(default: {DEFAULT_DELAY_MIN}s, auto-widens to {DEFAULT_RELATED_DELAY_MIN}s when fetching Rising/related queries)."
        ),
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=None,
        help=(
            f"Maximum random delay in seconds between live requests "
            f"(default: {DEFAULT_DELAY_MAX}s, auto-widens to {DEFAULT_RELATED_DELAY_MAX}s when fetching Rising/related queries)."
        ),
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Directory for on-disk JSON cache (default: {DEFAULT_CACHE_DIR}).",
    )
    parser.add_argument(
        "--cache-ttl-hours",
        type=float,
        default=DEFAULT_CACHE_TTL_SECONDS / 3600.0,
        help="TTL in hours for rolling keyword/category queries (default: 168h / 7 days; closed historical ranges stay cached until --refresh).",
    )
    parser.add_argument(
        "--rss-ttl-minutes",
        type=float,
        default=30.0,
        help="TTL in minutes for RSS cache entries (default: 30).",
    )
    parser.add_argument("--refresh", action="store_true", help="Bypass on-disk cache and re-fetch live data.")
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help=f"Max retries on HTTP 429 before giving up on a batch (default: {DEFAULT_MAX_RETRIES}).",
    )
    parser.add_argument(
        "--max-rate-limit-errors",
        type=int,
        default=DEFAULT_MAX_RATE_LIMIT_ERRORS,
        help=f"Stop issuing new Explore queries after N rate-limited batches (default: {DEFAULT_MAX_RATE_LIMIT_ERRORS}).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Output JSON path (default: work_io/topic_finder/google_trends_YYYYMMDD_rHHMMSS.json).",
    )
    parser.add_argument("--quiet", action="store_true", help="Only print the output file path.")
    return parser.parse_args(argv)


def format_summary(report: dict, output_path: Path) -> str:
    stats = report["stats"]
    highlights = report.get("discover_highlights") or {}
    lines = [
        f"Saved Google Trends report to {output_path}",
        (
            f"Backend: {report['backend']} | "
            f"Network requests: {stats['network_requests']} | "
            f"Cache hits: {stats['cache_hits']} | "
            f"Sleep: {stats['total_sleep_seconds']}s | "
            f"Rate limited: {stats['rate_limited']}"
        ),
    ]
    for section in report.get("rss", []):
        top_titles = [item["title"] for item in section.get("items", [])[:5]]
        preview = ", ".join(top_titles) if top_titles else "(none)"
        cache_tag = "cache" if section.get("from_cache") else "live"
        lines.append(
            f"RSS [{section['geo']}] ({section['status']}, {cache_tag}, {section['item_count']} items): {preview}"
        )

    rss_counts = highlights.get("rss_counts") or {}
    if sum(rss_counts.values()) > 0:
        lines.append(
            "RSS commercial filter: "
            f"CANDIDATE={rss_counts.get('CANDIDATE', 0)}, "
            f"REVIEW={rss_counts.get('REVIEW', 0)}, "
            f"NOISE={rss_counts.get('NOISE', 0)}"
        )
        non_noise = highlights.get("rss_candidates") or []
        for item in non_noise[:6]:
            lines.append(
                f"  [{item['commercial_fit']}] ({item['geo']}) {item['title']} "
                f"({item.get('approx_traffic') or 'n/a'}) - {item.get('commercial_reason')}"
            )

    cat_rising = highlights.get("category_rising") or []
    if cat_rising:
        lines.append(f"Category rising queries (top {min(10, len(cat_rising))}):")
        for row in cat_rising[:10]:
            growth = row.get("formatted_value") or row.get("value")
            lines.append(f"  - [{row['category_name']}] {row['query']} ({growth})")

    regional_explore = report.get("regional_explore") or {}
    if regional_explore:
        lines.append(f"Multi-region Explore comparison ({', '.join(regional_explore.keys())}):")
        for geo_code, reg in regional_explore.items():
            ranked = reg.get("radar_ranked") or []
            top_movers = []
            for entry in ranked[:5]:
                m = entry.get("momentum_pct")
                m_str = f"{m:+.1f}%" if isinstance(m, (int, float)) else "n/a"
                top_movers.append(f"{entry['keyword']}({entry.get('latest')}, {m_str})")
            lines.append(f"  [{geo_code}] Top momentum: {', '.join(top_movers) if top_movers else '(none)'}")
            reg_rising = reg.get("related_rising") or []
            if reg_rising:
                rising_preview = ", ".join(
                    f"{r['query']} ({r.get('formatted_value') or r.get('value')})" for r in reg_rising[:5]
                )
                lines.append(f"  [{geo_code}] Rising: {rising_preview}")
    else:
        related_rising = highlights.get("related_rising") or []
        filtered_rel = int((highlights.get("filtered_counts") or {}).get("related_rising") or 0)
        if related_rising:
            filter_note = f"; filtered {filtered_rel} IP/noise" if filtered_rel else ""
            lines.append(f"Related rising queries (top {min(25, len(related_rising))}{filter_note}):")
            for row in related_rising[:25]:
                growth = row.get("formatted_value") or row.get("value")
                lines.append(f"  - [{row['seed_keyword']}] {row['query']} ({growth})")
        elif filtered_rel:
            lines.append(f"Related rising queries: 0 clean commercial hits (filtered {filtered_rel} IP/noise)")

        radar_ranked = highlights.get("radar_ranked") or []
        if radar_ranked:
            lines.append(f"Keyword interest ranked by momentum ({len(radar_ranked)} keywords):")
            for entry in radar_ranked:
                momentum = entry.get("momentum_pct")
                momentum_str = f"{momentum:+.1f}%" if isinstance(momentum, (int, float)) else "n/a"
                cache_tag = "cache" if entry.get("from_cache") else "live"
                lines.append(
                    f"  - {entry['keyword']}: latest={entry.get('latest')} mean={entry.get('mean')} "
                    f"max={entry.get('max')} momentum={momentum_str} ({cache_tag})"
                )

    if report.get("warnings"):
        lines.append("Warnings:")
        for warning in report["warnings"]:
            lines.append(f"  ! {warning}")
    return "\n".join(lines)


def format_presets() -> str:
    lines = ["Available local Google Trends seed presets (--preset):"]
    for name in sorted(KEYWORD_PRESETS.keys()):
        kws = KEYWORD_PRESETS[name]
        lines.append(f"  - {name} ({len(kws)} keywords): {', '.join(kws)}")
    lines.append("")
    lines.append("Available region presets (--geo-preset):")
    for name in sorted(GEO_PRESETS.keys()):
        geos = GEO_PRESETS[name]
        lines.append(f"  - {name} ({len(geos)} regions): {', '.join(geos)}")
    return "\n".join(lines)


def resolve_delay_bounds(
    delay_min: float | None,
    delay_max: float | None,
    *,
    include_related: bool,
) -> tuple[float, float]:
    default_min = DEFAULT_RELATED_DELAY_MIN if include_related else DEFAULT_DELAY_MIN
    default_max = DEFAULT_RELATED_DELAY_MAX if include_related else DEFAULT_DELAY_MAX
    eff_min = default_min if delay_min is None else float(delay_min)
    if delay_max is None:
        eff_max = max(eff_min, default_max)
    else:
        eff_max = float(delay_max)
    return eff_min, eff_max


def main(argv=None, *, collector: GoogleTrendsCollector | None = None) -> int:
    args = parse_args(argv)
    if args.list_presets:
        print(format_presets())
        return 0
    effective_backend = "rss_only" if args.rss_only else args.backend
    cache_dir = args.cache_dir if args.cache_dir.is_absolute() else PROJECT_ROOT / args.cache_dir
    is_video_run = bool(args.video or (args.preset and args.preset.startswith("video_")))
    file_prefix = "google_trends_video" if is_video_run else "google_trends"
    output_path = (
        (args.output if args.output.is_absolute() else PROJECT_ROOT / args.output)
        if args.output is not None
        else PROJECT_ROOT / "work_io" / "topic_finder" / f"{file_prefix}_{now_kl_stamp()}.json"
    )

    preset_geos = list(GEO_PRESETS[args.geo_preset]) if args.geo_preset else list(DEFAULT_RSS_GEOS)
    effective_rss_geos = list(args.rss_geos) if args.rss_geos is not None else preset_geos
    if args.explore_geos is not None:
        effective_explore_geos: list[str] | None = list(args.explore_geos)
        effective_geo = effective_explore_geos[0]
    elif args.explore_preset_geos:
        effective_explore_geos = list(preset_geos)
        effective_geo = effective_explore_geos[0]
    elif args.geo is not None:
        effective_geo = args.geo
        effective_explore_geos = None
    elif args.geo_preset is not None:
        effective_geo = preset_geos[0]
        effective_explore_geos = None
    else:
        effective_geo = "US"
        effective_explore_geos = None

    has_manual_inputs = bool(args.keywords or args.keywords_file or args.preset or args.discover_cats)
    auto_discover = (not args.rss_only) and (args.discover or not has_manual_inputs)
    trendspyg_seed_discover = auto_discover and effective_backend == "trendspyg"

    effective_preset = args.preset
    if auto_discover and effective_preset is None and not args.keywords and not args.keywords_file:
        if args.video:
            effective_preset = "video_discover_seeds" if trendspyg_seed_discover else "video_radar"
        else:
            effective_preset = "discover_seeds" if trendspyg_seed_discover else "stock_radar"

    effective_include_related = args.include_related or trendspyg_seed_discover

    default_discovery_cats = VIDEO_DISCOVERY_CATEGORIES if args.video else DEFAULT_DISCOVERY_CATEGORIES
    if args.rss_only or args.skip_categories:
        discovery_categories: list[int] = []
    elif args.discover_cats is not None:
        discovery_categories = list(args.discover_cats)
    elif auto_discover and not trendspyg_seed_discover:
        discovery_categories = list(default_discovery_cats.keys())
    else:
        discovery_categories = []

    keywords = (
        []
        if args.rss_only
        else resolve_keywords(args.keywords, args.keywords_file, preset=effective_preset)
    )

    effective_delay_min, effective_delay_max = resolve_delay_bounds(
        args.delay_min,
        args.delay_max,
        include_related=effective_include_related,
    )

    active_collector = collector or GoogleTrendsCollector(
        cache_dir=cache_dir,
        backend=effective_backend,
        trendspyg_engine=args.trendspyg_engine,
        batch_size=args.batch_size,
        delay_min=effective_delay_min,
        delay_max=effective_delay_max,
        cache_ttl_seconds=args.cache_ttl_hours * 3600.0,
        rss_ttl_seconds=args.rss_ttl_minutes * 60.0,
        max_retries=args.max_retries,
        max_rate_limit_errors=args.max_rate_limit_errors,
    )
    report = active_collector.collect(
        keywords=keywords,
        geo=effective_geo,
        explore_geos=effective_explore_geos,
        rss_geos=effective_rss_geos,
        timeframe=args.timeframe,
        cat=args.cat,
        gprop=args.gprop,
        include_rss=not args.skip_rss,
        include_related=effective_include_related,
        discovery_categories=discovery_categories,
        discovery_timeframe=args.discover_timeframe,
        refresh=args.refresh,
    )
    write_json_atomic(report, output_path)
    if args.quiet:
        print(output_path)
    else:
        print(format_summary(report, output_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
