#!/usr/bin/env python3
"""Universal monitored wrapper for arbitrary `agy` or `codex` CLI commands.

Records token usage, turns, duration, and status into `output/usage/cli_usage.jsonl`
and prints a post-task usage report immediately after each command completes.

Examples:
    python tools/run_monitored_cli.py --label "summarize readme" agy -p "Summarize README.md"
    python tools/run_monitored_cli.py --label "review planner" codex exec --sandbox read-only "Explain queue_planner.py"
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from stock_pipeline.cli_usage import (
    CliUsageTracker,
    VALID_CLI_TOOLS,
    format_task_usage_report,
    parse_agy_output_usage,
    parse_codex_output_usage,
)
from stock_pipeline.queue_planner import discover_cli_executable


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run any `agy` or `codex` CLI command with automatic usage capture into "
            "output/usage/cli_usage.jsonl and an immediate post-task usage report."
        )
    )
    parser.add_argument("--label", default="", help="Short task label recorded in the usage ledger.")
    parser.add_argument("--task-type", default="cli_task", help="Task category tag (default: cli_task).")
    parser.add_argument("--timeout", type=int, default=600, help="Subprocess timeout in seconds (default: 600).")
    parser.add_argument(
        "--raw-json",
        action="store_true",
        help="Print raw CLI stdout instead of extracting the assistant response text (report prints to stderr).",
    )
    parser.add_argument(
        "--report-stderr",
        action="store_true",
        help="Print the post-task usage report to stderr instead of stdout (useful when piping stdout).",
    )
    parser.add_argument(
        "--no-inject-json",
        action="store_true",
        help="Do not auto-inject `--output-format json` (agy) or `--json` (codex exec).",
    )
    parser.add_argument(
        "--usage-summary-out",
        type=Path,
        default=None,
        help="Optional path to save this task's usage report JSON.",
    )
    parser.add_argument("tool", choices=VALID_CLI_TOOLS, help="CLI to invoke: `agy` or `codex`.")
    parser.add_argument(
        "cli_args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded verbatim to `agy` or `codex` (use `--` if needed).",
    )
    return parser.parse_args(argv)


def _extract_flag_value(args: Sequence[str], flag_names: Sequence[str]) -> str:
    for idx, tok in enumerate(args):
        if tok in flag_names and idx + 1 < len(args):
            return str(args[idx + 1])
        for name in flag_names:
            if tok.startswith(f"{name}="):
                return tok.split("=", 1)[1]
    return ""


def _has_any_flag(args: Sequence[str], flag_names: Sequence[str]) -> bool:
    for tok in args:
        if tok in flag_names:
            return True
        for name in flag_names:
            if tok.startswith(f"{name}="):
                return True
    return False


def _extract_agy_display_text(raw_stdout: str) -> str:
    text = (raw_stdout or "").strip()
    if not text:
        return ""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return raw_stdout
    if isinstance(doc, dict):
        if isinstance(doc.get("structured_output"), (dict, list)):
            return json.dumps(doc["structured_output"], ensure_ascii=False, indent=2)
        if isinstance(doc.get("response"), str):
            return doc["response"]
        if isinstance(doc.get("result"), str):
            return doc["result"]
    return raw_stdout


def run_monitored_command(
    *,
    project_root: Path,
    tool: str,
    cli_args: Sequence[str],
    label: str = "",
    task_type: str = "cli_task",
    timeout_seconds: int = 600,
    inject_json: bool = True,
    raw_json: bool = False,
    usage_summary_out: Path | None = None,
    executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    cwd: Path | None = None,
) -> dict[str, Any]:
    norm_tool = tool.strip().lower()
    forwarded = list(cli_args)
    if forwarded and forwarded[0] == "--":
        forwarded = forwarded[1:]

    exe = executable or discover_cli_executable(norm_tool)
    if not exe:
        raise FileNotFoundError(f"CLI executable `{norm_tool}` was not found on PATH or standard install dirs.")

    requested_model = _extract_flag_value(forwarded, ("--model", "-m"))
    injected_json = False
    tmp_ctx = None
    last_msg_path: Path | None = None

    if norm_tool == "agy":
        is_headless = _has_any_flag(forwarded, ("-p", "--print", "--prompt"))
        if inject_json and is_headless and not _has_any_flag(forwarded, ("--output-format",)):
            forwarded = ["--output-format", "json", *forwarded]
            injected_json = True
        prompt_text = _extract_flag_value(forwarded, ("-p", "--print", "--prompt"))
        cmd = [exe, *forwarded]
    else:
        is_exec = bool(forwarded and forwarded[0] == "exec")
        if inject_json and is_exec and not _has_any_flag(forwarded, ("--json",)):
            forwarded = [forwarded[0], "--json", *forwarded[1:]]
            injected_json = True
        if is_exec and not _has_any_flag(forwarded, ("--output-last-message", "-o")):
            tmp_ctx = tempfile.TemporaryDirectory(prefix="monitored-codex-")
            last_msg_path = Path(tmp_ctx.name) / "last_message.txt"
            forwarded = [forwarded[0], "--output-last-message", str(last_msg_path), *forwarded[1:]]
        prompt_text = " ".join(tok for tok in forwarded[1:] if not tok.startswith("-"))
        cmd = [exe, *forwarded]

    task_label = label.strip() or f"{norm_tool} {' '.join(forwarded[:3])}".strip()
    if len(task_label) > 64:
        task_label = task_label[:61].rstrip() + "..."

    tracker = CliUsageTracker(
        project_root=project_root,
        tool=norm_tool,
        task_type=task_type,
        task_label=task_label,
        persist=True,
    )

    try:
        started = time.monotonic()
        proc = run_fn(
            cmd,
            cwd=str(cwd or project_root),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        wall_s = time.monotonic() - started

        last_msg = ""
        if last_msg_path is not None and last_msg_path.is_file():
            last_msg = last_msg_path.read_text(encoding="utf-8", errors="replace").strip()

        if norm_tool == "agy":
            parsed_usage = parse_agy_output_usage(
                proc.stdout or "",
                requested_model=requested_model,
                wall_seconds=wall_s,
                prompt_chars=len(prompt_text),
            )
            display_out = (proc.stdout or "") if (raw_json or not injected_json) else _extract_agy_display_text(proc.stdout or "")
        else:
            parsed_usage, extracted = parse_codex_output_usage(
                proc.stdout or "",
                proc.stderr or "",
                final_text=last_msg,
                requested_model=requested_model,
                wall_seconds=wall_s,
                prompt_chars=len(prompt_text),
            )
            display_out = (proc.stdout or "") if (raw_json or not injected_json) else (extracted or (proc.stdout or ""))

        status = "succeeded" if proc.returncode == 0 else "failed"
        err_detail = "" if proc.returncode == 0 else ((proc.stderr or proc.stdout or "").strip()[:400])
        tracker.record_call(parsed_usage, status=status, error=err_detail)
        usage_report = tracker.finalize(
            status=status,
            error=err_detail,
            summary_out_path=usage_summary_out,
        )
        return {
            "returncode": int(proc.returncode),
            "display_stdout": display_out,
            "stderr": proc.stderr or "",
            "usage_report": usage_report,
            "cmd": cmd,
        }
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    outcome = run_monitored_command(
        project_root=PROJECT_ROOT,
        tool=args.tool,
        cli_args=args.cli_args,
        label=args.label,
        task_type=args.task_type,
        timeout_seconds=args.timeout,
        inject_json=not args.no_inject_json,
        raw_json=bool(args.raw_json),
        usage_summary_out=args.usage_summary_out,
    )
    if outcome["display_stdout"]:
        print(outcome["display_stdout"], flush=True)
    if outcome["stderr"] and outcome["returncode"] != 0:
        print(outcome["stderr"], file=sys.stderr, flush=True)

    report_text = format_task_usage_report(outcome["usage_report"])
    report_stream = sys.stderr if (args.report_stderr or args.raw_json) else sys.stdout
    print("", file=report_stream)
    print(report_text, file=report_stream, flush=True)
    return int(outcome["returncode"])


if __name__ == "__main__":
    raise SystemExit(main())
