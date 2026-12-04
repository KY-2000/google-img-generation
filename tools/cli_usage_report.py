#!/usr/bin/env python3
"""View, export, or configure usage monitoring reports for `agy` and `codex` CLIs."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.cli_usage import (
    DEFAULT_LIMITS_FILE_REL,
    DEFAULT_WARN_RATIO,
    VALID_CLI_TOOLS,
    build_usage_summary,
    format_usage_dashboard_text,
    load_usage_limits,
)
from stock_pipeline.google_trends import write_json_atomic


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Inspect and export `agy` & `codex` CLI usage (today / 7d / 30d / all-time), "
            "optional machine-wide session logs, Codex local rate_limits, and token threshold alerts."
        )
    )
    parser.add_argument(
        "--scope",
        choices=("all", "project", "machine"),
        default="all",
        help="Data scope: `all` (project ledger + local machine sessions deduped, default), `project`, or `machine`.",
    )
    parser.add_argument(
        "--tool",
        choices=VALID_CLI_TOOLS,
        default=None,
        help="Filter report to a single CLI (`agy` or `codex`).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Optional custom rolling window in days (shown alongside Today / 7d / 30d / All).",
    )
    parser.add_argument(
        "--last",
        type=int,
        default=15,
        help="Maximum number of recent tasks/sessions to include (default: 15).",
    )
    parser.add_argument(
        "--include-agy-app",
        action="store_true",
        help="When scanning machine sessions, also include desktop Antigravity App transcripts (~/.gemini/antigravity/brain).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON instead of formatted text.",
    )
    parser.add_argument(
        "--markdown",
        action="store_true",
        help="Output Markdown tables instead of plain terminal text.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional file path to save the rendered report.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress stdout output (useful with --out).",
    )

    lim_group = parser.add_argument_group("Threshold Configuration (saved to gitignored work_io/cli_usage_limits.json)")
    lim_group.add_argument("--set-limits", action="store_true", help="Update token alert limits before printing the report.")
    lim_group.add_argument("--agy-daily", type=int, default=None, help="Daily token limit for `agy` (0 disables).")
    lim_group.add_argument("--agy-weekly", type=int, default=None, help="7-day token limit for `agy` (0 disables).")
    lim_group.add_argument("--codex-daily", type=int, default=None, help="Daily token limit for `codex` (0 disables).")
    lim_group.add_argument("--codex-weekly", type=int, default=None, help="7-day token limit for `codex` (0 disables).")
    lim_group.add_argument(
        "--warn-ratio",
        type=float,
        default=None,
        help=f"Warning threshold ratio between 0.05 and 1.0 (default: {DEFAULT_WARN_RATIO}).",
    )
    return parser.parse_args(argv)


def _apply_limit_updates(project_root: Path, args: argparse.Namespace) -> Path:
    current = load_usage_limits(project_root)
    payload = {
        "warn_ratio": float(args.warn_ratio) if args.warn_ratio is not None else float(current["warn_ratio"]),
        "agy": {
            "daily_tokens": int(args.agy_daily) if args.agy_daily is not None else int(current["agy"]["daily_tokens"]),
            "weekly_tokens": int(args.agy_weekly) if args.agy_weekly is not None else int(current["agy"]["weekly_tokens"]),
        },
        "codex": {
            "daily_tokens": int(args.codex_daily) if args.codex_daily is not None else int(current["codex"]["daily_tokens"]),
            "weekly_tokens": int(args.codex_weekly) if args.codex_weekly is not None else int(current["codex"]["weekly_tokens"]),
        },
    }
    if not (0.05 <= payload["warn_ratio"] <= 1.0):
        raise ValueError("--warn-ratio must be between 0.05 and 1.0")
    out_path = project_root / DEFAULT_LIMITS_FILE_REL
    write_json_atomic(payload, out_path)
    return out_path


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.set_limits or any(
        val is not None for val in (args.agy_daily, args.agy_weekly, args.codex_daily, args.codex_weekly, args.warn_ratio)
    ):
        saved_cfg = _apply_limit_updates(PROJECT_ROOT, args)
        if not args.quiet:
            print(f"Updated CLI usage limits: {saved_cfg}", flush=True)

    summary = build_usage_summary(
        PROJECT_ROOT,
        scope=args.scope,
        days=args.days,
        tool_filter=args.tool,
        recent_limit=max(1, int(args.last)),
        include_agy_app=bool(args.include_agy_app),
    )

    if args.json:
        rendered = json.dumps(summary, ensure_ascii=False, indent=2)
    else:
        rendered = format_usage_dashboard_text(summary, markdown=bool(args.markdown))

    if args.out is not None:
        out_path = args.out if args.out.is_absolute() else PROJECT_ROOT / args.out
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")

    if not args.quiet:
        print(rendered, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
