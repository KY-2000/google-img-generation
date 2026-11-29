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
    DEFAULT_DELAY_MAX,
    DEFAULT_DELAY_MIN,
    DEFAULT_MAX_RATE_LIMIT_ERRORS,
    DEFAULT_MAX_RETRIES,
    MAX_BATCH_SIZE,
    VALID_BACKENDS,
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


def resolve_keywords(cli_keywords: Iterable[str], keywords_file: Path | None) -> list[str]:
    combined: list[str] = []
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
    parser = argparse.ArgumentParser(
        description=(
            "Fetch free local Google Trends signals via official RSS "
            "(https://trends.google.com/trending/rss?geo=US) + trendspy/trendspyg "
            "with 5-keyword batching, random jitter delays, and on-disk caching."
        )
    )
    parser.add_argument(
        "--keywords",
        nargs="+",
        default=[],
        help="Seed keywords to compare in batches of up to 5 (e.g. --keywords 'floral pattern' 'coffee illustration').",
    )
    parser.add_argument(
        "--keywords-file",
        type=Path,
        help="Optional .txt (one keyword per line) or .json file of seed keywords.",
    )
    parser.add_argument(
        "--geo",
        default="US",
        help="Region code for keyword interest queries (default: US; pass '' for worldwide).",
    )
    parser.add_argument(
        "--rss-geos",
        nargs="+",
        default=["US"],
        help="One or more region codes for Google Trends RSS feed (default: US).",
    )
    parser.add_argument(
        "--timeframe",
        default="today 12-m",
        help="Google Trends timeframe (e.g. 'today 12-m', 'today 3-m', '2025-01-01 2025-12-31').",
    )
    parser.add_argument("--cat", type=int, default=0, help="Google Trends category ID (default: 0).")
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
        help="Keyword query backend: auto (prefers trendspy, then trendspyg), trendspy, trendspyg, or rss_only.",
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
        default=DEFAULT_DELAY_MIN,
        help=f"Minimum random delay in seconds between live requests (default: {DEFAULT_DELAY_MIN}).",
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=DEFAULT_DELAY_MAX,
        help=f"Maximum random delay in seconds between live requests (default: {DEFAULT_DELAY_MAX}).",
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
        default=24.0,
        help="TTL in hours for rolling keyword queries (closed historical ranges stay cached until --refresh).",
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
    kw_map = report.get("interest_over_time", {}).get("keywords", {})
    if kw_map:
        lines.append(f"Keyword interest summaries ({len(kw_map)} keywords):")
        for kw, entry in kw_map.items():
            summary = entry["summary"]
            momentum = summary.get("momentum_pct")
            momentum_str = f"{momentum:+.1f}%" if isinstance(momentum, (int, float)) else "n/a"
            cache_tag = "cache" if entry.get("from_cache") else "live"
            lines.append(
                f"  - {kw}: latest={summary.get('latest')} mean={summary.get('mean')} "
                f"max={summary.get('max')} momentum={momentum_str} ({cache_tag})"
            )
    if report.get("warnings"):
        lines.append("Warnings:")
        for warning in report["warnings"]:
            lines.append(f"  ! {warning}")
    return "\n".join(lines)


def main(argv=None, *, collector: GoogleTrendsCollector | None = None) -> int:
    args = parse_args(argv)
    effective_backend = "rss_only" if args.rss_only else args.backend
    cache_dir = args.cache_dir if args.cache_dir.is_absolute() else PROJECT_ROOT / args.cache_dir
    output_path = (
        (args.output if args.output.is_absolute() else PROJECT_ROOT / args.output)
        if args.output is not None
        else PROJECT_ROOT / "work_io" / "topic_finder" / f"google_trends_{now_kl_stamp()}.json"
    )
    keywords = [] if args.rss_only else resolve_keywords(args.keywords, args.keywords_file)

    active_collector = collector or GoogleTrendsCollector(
        cache_dir=cache_dir,
        backend=effective_backend,
        batch_size=args.batch_size,
        delay_min=args.delay_min,
        delay_max=args.delay_max,
        cache_ttl_seconds=args.cache_ttl_hours * 3600.0,
        rss_ttl_seconds=args.rss_ttl_minutes * 60.0,
        max_retries=args.max_retries,
        max_rate_limit_errors=args.max_rate_limit_errors,
    )
    report = active_collector.collect(
        keywords=keywords,
        geo=args.geo,
        rss_geos=args.rss_geos,
        timeframe=args.timeframe,
        cat=args.cat,
        gprop=args.gprop,
        include_rss=not args.skip_rss,
        include_related=args.include_related,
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
