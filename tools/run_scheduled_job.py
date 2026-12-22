#!/usr/bin/env python3
"""Cross-platform CLI entry point invoked by Windows Task Scheduler, macOS launchd, or Linux crontab."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.cron_runner import run_cron_job
from stock_pipeline.cron_scheduler import (
    GENERATION_METHODS,
    PLATFORM_TARGETS,
    format_schedule_summary,
    format_task_type_short,
    load_cron_jobs,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a configured Stock Batch Manager cron job (identical on Windows, macOS, and Linux)."
    )
    parser.add_argument("--job-id", help="Cron job ID from output/stock_manager/cron_jobs.json")
    parser.add_argument("--dry-run", action="store_true", help="Validate & trace execution without calling models.")
    parser.add_argument("--list", action="store_true", help="List all configured cron jobs and exit.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list:
        jobs = load_cron_jobs(PROJECT_ROOT)
        if not jobs:
            print("No scheduled cron jobs configured.")
            return 0
        for job in jobs:
            state = "ON " if job.enabled else "OFF"
            sched = format_schedule_summary(job.times, job.weekdays)
            task_label = format_task_type_short(job)
            if job.is_remix_research() and job.remix_source_file:
                task_label = f"{task_label} ({Path(job.remix_source_file).name})"
            print(
                f"[{state}] {job.id} | {job.name} | {task_label} | {sched} | "
                f"{GENERATION_METHODS[job.generation_method]} | {PLATFORM_TARGETS[job.platform]}"
            )
        return 0
    if not args.job_id:
        print("Error: --job-id is required (or pass --list).", file=sys.stderr)
        return 2
    report = run_cron_job(PROJECT_ROOT, args.job_id, dry_run=args.dry_run, progress=print)
    return 0 if report.get("status") in {"COMPLETE", "NO_WORK", "LIMIT_REACHED", "PAUSED_COOLDOWN", "DRY_RUN_OK", "BUSY_SKIPPED"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
