"""Unified usage monitoring, ledger persistence, local session scanning, and post-task reporting for `agy` and `codex` CLIs."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from .google_trends import now_kl_iso, now_kl_stamp, write_json_atomic

VALID_CLI_TOOLS = ("agy", "codex")
DEFAULT_LEDGER_REL = Path("output/usage/cli_usage.jsonl")
DEFAULT_TASKS_DIR_REL = Path("output/usage/cli_tasks")
DEFAULT_LIMITS_FILE_REL = Path("work_io/cli_usage_limits.json")
DEFAULT_WARN_RATIO = 0.8

_LEDGER_LOCK = threading.Lock()
_CODEX_TEXT_TOKENS_RE = re.compile(r"tokens\s+used\s*[:\r\n]+\s*([0-9][0-9,]*)", re.IGNORECASE)
_UUID_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.IGNORECASE)
_LIMIT_ENV_KEYS = frozenset(
    {
        "AGY_DAILY_TOKEN_LIMIT",
        "AGY_WEEKLY_TOKEN_LIMIT",
        "CODEX_DAILY_TOKEN_LIMIT",
        "CODEX_WEEKLY_TOKEN_LIMIT",
        "CLI_USAGE_WARN_RATIO",
    }
)


def _as_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def _first_int(mapping: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key in mapping and mapping[key] is not None and not isinstance(mapping[key], bool):
            try:
                return max(0, int(round(float(mapping[key]))))
            except (TypeError, ValueError):
                continue
    return None


def _parse_iso_local(raw: Any) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt.astimezone()


def _format_int(value: int) -> str:
    return f"{int(value):,}"


def _format_duration(seconds: float) -> str:
    sec = max(0.0, float(seconds or 0.0))
    if sec < 60:
        return f"{sec:.1f}s"
    mins, rem = divmod(sec, 60.0)
    if mins < 60:
        return f"{int(mins)}m{rem:04.1f}s"
    hours, mins = divmod(mins, 60.0)
    return f"{int(hours)}h{int(mins):02d}m"


def _empty_bucket() -> dict[str, Any]:
    return {
        "calls": 0,
        "succeeded_calls": 0,
        "failed_calls": 0,
        "num_turns": 0,
        "input_tokens": 0,
        "cached_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "total_tokens": 0,
        "duration_seconds": 0.0,
        "wall_seconds": 0.0,
        "models": {},
    }


def _accumulate_bucket(bucket: dict[str, Any], rec: dict[str, Any]) -> None:
    calls = max(1, _as_int(rec.get("calls"), 1))
    status = str(rec.get("status") or "succeeded").strip().lower()
    bucket["calls"] += calls
    if status in {"succeeded", "success", "ok", "completed"}:
        bucket["succeeded_calls"] += _as_int(rec.get("succeeded_calls"), calls)
    else:
        bucket["failed_calls"] += _as_int(rec.get("failed_calls"), calls)
    bucket["num_turns"] += _as_int(rec.get("num_turns"), 0)
    bucket["input_tokens"] += _as_int(rec.get("input_tokens"), 0)
    bucket["cached_tokens"] += _as_int(rec.get("cached_tokens"), 0)
    bucket["output_tokens"] += _as_int(rec.get("output_tokens"), 0)
    bucket["thinking_tokens"] += _as_int(rec.get("thinking_tokens"), 0)
    bucket["total_tokens"] += _as_int(rec.get("total_tokens"), 0)
    bucket["duration_seconds"] = round(bucket["duration_seconds"] + _as_float(rec.get("duration_seconds"), 0.0), 3)
    bucket["wall_seconds"] = round(bucket["wall_seconds"] + _as_float(rec.get("wall_seconds"), 0.0), 3)
    model = str(rec.get("model") or "default").strip() or "default"
    bucket["models"][model] = bucket["models"].get(model, 0) + calls


def _extract_agy_usage_dict(obj: dict[str, Any]) -> dict[str, Any] | None:
    for key in ("usage", "usage_metadata", "usageMetadata", "token_usage"):
        val = obj.get(key)
        if isinstance(val, dict) and val:
            return val
    # Handle Gemini CLI / older AGY `stats.models.<model>.tokens` shape
    stats = obj.get("stats")
    if isinstance(stats, dict):
        models = stats.get("models")
        if isinstance(models, dict) and models:
            agg = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "total_tokens": 0}
            found_any = False
            for m_data in models.values():
                if not isinstance(m_data, dict):
                    continue
                tokens = m_data.get("tokens")
                if not isinstance(tokens, dict):
                    continue
                found_any = True
                agg["input_tokens"] += _as_int(tokens.get("prompt") or tokens.get("input"))
                agg["cached_tokens"] += _as_int(tokens.get("cached") or tokens.get("cache_read"))
                agg["output_tokens"] += _as_int(tokens.get("candidates") or tokens.get("output"))
                agg["thinking_tokens"] += _as_int(tokens.get("thoughts") or tokens.get("thinking"))
                agg["total_tokens"] += _as_int(tokens.get("total"))
            if found_any:
                return agg
    return None


def parse_agy_output_usage(
    raw_stdout: str,
    *,
    requested_model: str = "",
    wall_seconds: float = 0.0,
    prompt_chars: int = 0,
) -> dict[str, Any]:
    """Extract token usage and execution metadata from `agy --output-format json` or `stream-json` stdout."""
    text = (raw_stdout or "").strip()
    parsed_objs: list[dict[str, Any]] = []
    if text:
        try:
            direct = json.loads(text)
            if isinstance(direct, dict):
                parsed_objs.append(direct)
        except json.JSONDecodeError:
            for line in text.splitlines():
                line_s = line.strip()
                if not line_s or not line_s.startswith("{"):
                    continue
                try:
                    item = json.loads(line_s)
                    if isinstance(item, dict):
                        parsed_objs.append(item)
                except json.JSONDecodeError:
                    continue

    envelope: dict[str, Any] = {}
    usage_dict: dict[str, Any] | None = None
    session_id = ""
    model = requested_model.strip()
    num_turns = 0
    duration_seconds = 0.0
    cli_status = ""
    error_text = ""
    output_chars = len(text)

    for obj in parsed_objs:
        candidate = obj.get("result") if isinstance(obj.get("result"), dict) else obj
        if not isinstance(candidate, dict):
            continue
        if candidate.get("conversation_id") or candidate.get("session_id"):
            session_id = str(candidate.get("conversation_id") or candidate.get("session_id") or "").strip()
        if candidate.get("model"):
            model = str(candidate.get("model")).strip()
        elif isinstance(candidate.get("stats"), dict) and isinstance(candidate["stats"].get("models"), dict):
            model_names = [str(k) for k in candidate["stats"]["models"].keys() if k]
            if model_names and not model:
                model = ",".join(model_names[:2])
        if candidate.get("num_turns") is not None:
            num_turns = max(num_turns, _as_int(candidate.get("num_turns")))
        if candidate.get("duration_seconds") is not None:
            duration_seconds = max(duration_seconds, _as_float(candidate.get("duration_seconds")))
        if candidate.get("status"):
            cli_status = str(candidate.get("status")).strip()
        if candidate.get("error"):
            error_text = str(candidate.get("error")).strip()
        if isinstance(candidate.get("response"), str):
            output_chars = len(candidate["response"])
        elif isinstance(candidate.get("structured_output"), dict):
            output_chars = len(json.dumps(candidate["structured_output"], ensure_ascii=False))
        found_usage = _extract_agy_usage_dict(candidate)
        if found_usage is not None:
            usage_dict = found_usage
            envelope = candidate

    input_tokens = 0
    cached_tokens = 0
    output_tokens = 0
    thinking_tokens = 0
    total_tokens = 0
    usage_source = "unavailable"

    if usage_dict is not None:
        in_val = _first_int(usage_dict, "input_tokens", "prompt_tokens", "prompt_token_count", "input")
        cache_val = _first_int(
            usage_dict,
            "cache_read_tokens",
            "cached_tokens",
            "cached_input_tokens",
            "cached_content_token_count",
            "cached",
        )
        out_val = _first_int(
            usage_dict,
            "output_tokens",
            "completion_tokens",
            "candidates_token_count",
            "output",
        )
        think_val = _first_int(
            usage_dict,
            "thinking_tokens",
            "thoughts_tokens",
            "thoughts_token_count",
            "reasoning_tokens",
            "thinking",
        )
        total_val = _first_int(usage_dict, "total_tokens", "total_token_count", "total")

        input_tokens = in_val or 0
        cached_tokens = cache_val or 0
        output_tokens = out_val or 0
        thinking_tokens = think_val or 0
        if total_val is not None and total_val > 0:
            total_tokens = total_val
        else:
            # If cache_read_tokens exceeds input_tokens, input_tokens is uncached delta; otherwise cached is subset
            eff_input = (input_tokens + cached_tokens) if cached_tokens > input_tokens else input_tokens
            total_tokens = eff_input + output_tokens + thinking_tokens
        if any(v is not None for v in (in_val, cache_val, out_val, think_val, total_val)):
            usage_source = "reported"

    if duration_seconds <= 0.0:
        duration_seconds = round(max(0.0, float(wall_seconds)), 3)
    if num_turns <= 0 and (usage_source == "reported" or envelope):
        num_turns = 1

    return {
        "tool": "agy",
        "model": model or "default",
        "session_id": session_id,
        "cli_status": cli_status,
        "num_turns": num_turns,
        "duration_seconds": round(duration_seconds, 3),
        "wall_seconds": round(max(0.0, float(wall_seconds)), 3),
        "input_tokens": input_tokens,
        "cached_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "total_tokens": total_tokens,
        "prompt_chars": max(0, int(prompt_chars)),
        "output_chars": max(0, int(output_chars)),
        "usage_source": usage_source,
        "error": error_text,
    }


def normalize_codex_rate_limits(raw: Any, *, observed_at: str = "") -> dict[str, Any] | None:
    """Normalize Codex local rate_limits payloads across flat and nested JSONL schemas."""
    if not isinstance(raw, dict) or not raw:
        return None
    primary = raw.get("primary") if isinstance(raw.get("primary"), dict) else {}
    secondary = raw.get("secondary") if isinstance(raw.get("secondary"), dict) else {}

    p_used = raw.get("primary_used_percent")
    if p_used is None:
        p_used = primary.get("used_percent")
    s_used = raw.get("secondary_used_percent")
    if s_used is None:
        s_used = secondary.get("used_percent")

    plan_type = str(raw.get("plan_type") or raw.get("plan") or "").strip()
    p_window = raw.get("primary_window_minutes") or primary.get("window_minutes")
    s_window = raw.get("secondary_window_minutes") or secondary.get("window_minutes")
    p_reset = raw.get("primary_resets_at") or primary.get("resets_at") or primary.get("resets_in_seconds")
    s_reset = raw.get("secondary_resets_at") or secondary.get("resets_at") or secondary.get("resets_in_seconds")

    if p_used is None and s_used is None and not plan_type:
        return None
    result: dict[str, Any] = {
        "plan_type": plan_type or "unknown",
        "observed_at": observed_at,
    }
    if p_used is not None:
        try:
            result["primary_used_percent"] = round(float(p_used), 1)
        except (TypeError, ValueError):
            pass
    if s_used is not None:
        try:
            result["secondary_used_percent"] = round(float(s_used), 1)
        except (TypeError, ValueError):
            pass
    if p_window is not None:
        result["primary_window_minutes"] = _as_int(p_window)
    if s_window is not None:
        result["secondary_window_minutes"] = _as_int(s_window)
    if p_reset is not None:
        result["primary_resets_at"] = p_reset
    if s_reset is not None:
        result["secondary_resets_at"] = s_reset
    return result


def _extract_codex_item_text(item: dict[str, Any]) -> str:
    if not isinstance(item, dict):
        return ""
    itype = str(item.get("type") or "").strip().lower()
    role = str(item.get("role") or "").strip().lower()
    if itype in {"agent_message", "assistant_message"} or (itype == "message" and role in {"", "assistant"}):
        if isinstance(item.get("text"), str) and item["text"].strip():
            return item["text"].strip()
        content = item.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
        if isinstance(content, list):
            chunks: list[str] = []
            for block in content:
                if isinstance(block, dict):
                    txt = block.get("text") or block.get("output_text")
                    if isinstance(txt, str) and txt.strip():
                        chunks.append(txt.strip())
            if chunks:
                return "\n".join(chunks)
    return ""


def parse_codex_output_usage(
    raw_stdout: str,
    raw_stderr: str = "",
    *,
    final_text: str = "",
    requested_model: str = "",
    wall_seconds: float = 0.0,
    prompt_chars: int = 0,
) -> tuple[dict[str, Any], str]:
    """Parse `codex exec --json` JSONL events (or plain fallback) into usage metrics + assistant message text."""
    session_id = ""
    model = requested_model.strip()
    num_turns = 0
    input_tokens = 0
    cached_tokens = 0
    output_tokens = 0
    thinking_tokens = 0
    total_tokens = 0
    usage_source = "unavailable"
    error_text = ""
    rate_limits: dict[str, Any] | None = None
    assistant_messages: list[str] = []

    for line in (raw_stdout or "").splitlines():
        line_s = line.strip()
        if not line_s or not line_s.startswith("{"):
            continue
        try:
            event = json.loads(line_s)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue

        ev_type = str(event.get("type") or "").strip().lower()
        if ev_type == "thread.started":
            session_id = str(event.get("thread_id") or event.get("session_id") or session_id).strip()
        if event.get("model") and not model:
            model = str(event.get("model")).strip()

        if ev_type == "turn.completed":
            num_turns += 1
            usage = event.get("usage")
            if isinstance(usage, dict):
                t_in = _first_int(usage, "input_tokens", "prompt_tokens") or 0
                t_cache = _first_int(usage, "cached_input_tokens", "cached_tokens", "cache_read_tokens") or 0
                t_out = _first_int(usage, "output_tokens", "completion_tokens") or 0
                t_reason = _first_int(usage, "reasoning_output_tokens", "reasoning_tokens", "thinking_tokens") or 0
                t_total = _first_int(usage, "total_tokens")
                input_tokens += t_in
                cached_tokens += t_cache
                output_tokens += t_out
                thinking_tokens += t_reason
                total_tokens += t_total if (t_total is not None and t_total > 0) else (t_in + t_out)
                usage_source = "reported"
            rl = normalize_codex_rate_limits(event.get("rate_limits"), observed_at=now_kl_iso())
            if rl is not None:
                rate_limits = rl
        elif ev_type == "item.completed":
            msg = _extract_codex_item_text(event.get("item") or {})
            if msg:
                assistant_messages.append(msg)
        elif ev_type in {"turn.failed", "error"}:
            err = event.get("error")
            if isinstance(err, dict):
                error_text = str(err.get("message") or err).strip()
            else:
                error_text = str(err or event.get("message") or "").strip()
        elif ev_type == "event_msg":
            payload = event.get("payload")
            if isinstance(payload, dict) and payload.get("type") == "token_count":
                rl = normalize_codex_rate_limits(payload.get("rate_limits"), observed_at=now_kl_iso())
                if rl is not None:
                    rate_limits = rl

    extracted_text = (final_text or "").strip()
    if not extracted_text and assistant_messages:
        extracted_text = assistant_messages[-1]

    # Fallback: plain-text Codex footer (`tokens used\n12,345`) when `--json` wasn't used
    if usage_source == "unavailable":
        combined = f"{raw_stdout or ''}\n{raw_stderr or ''}"
        matches = _CODEX_TEXT_TOKENS_RE.findall(combined)
        if matches:
            total_tokens = int(matches[-1].replace(",", ""))
            usage_source = "reported_summary"
            if num_turns == 0:
                num_turns = 1

    output_chars = len(extracted_text) if extracted_text else len((raw_stdout or "").strip())
    record = {
        "tool": "codex",
        "model": model or "default",
        "session_id": session_id,
        "cli_status": "FAILED" if error_text else "SUCCESS",
        "num_turns": num_turns,
        "duration_seconds": round(max(0.0, float(wall_seconds)), 3),
        "wall_seconds": round(max(0.0, float(wall_seconds)), 3),
        "input_tokens": input_tokens,
        "cached_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "total_tokens": total_tokens,
        "prompt_chars": max(0, int(prompt_chars)),
        "output_chars": max(0, int(output_chars)),
        "usage_source": usage_source,
        "error": error_text,
    }
    if rate_limits is not None:
        record["rate_limits"] = rate_limits
    return record, extracted_text


def _read_dotenv_limit_overrides(project_root: Path) -> dict[str, str]:
    env_path = project_root / ".env"
    if not env_path.is_file():
        return {}
    found: dict[str, str] = {}
    try:
        for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if key not in _LIMIT_ENV_KEYS:
                continue
            found[key] = val.strip().strip('"').strip("'")
    except OSError:
        return {}
    return found


def load_usage_limits(project_root: Path) -> dict[str, Any]:
    """Load optional daily/weekly token thresholds from work_io/cli_usage_limits.json and env/.env."""
    limits: dict[str, Any] = {
        "warn_ratio": DEFAULT_WARN_RATIO,
        "agy": {"daily_tokens": 0, "weekly_tokens": 0},
        "codex": {"daily_tokens": 0, "weekly_tokens": 0},
        "config_path": str(project_root / DEFAULT_LIMITS_FILE_REL),
        "configured": False,
    }
    cfg_path = project_root / DEFAULT_LIMITS_FILE_REL
    if cfg_path.is_file():
        try:
            doc = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            if isinstance(doc, dict):
                if doc.get("warn_ratio") is not None:
                    ratio = _as_float(doc.get("warn_ratio"), DEFAULT_WARN_RATIO)
                    if 0.05 <= ratio <= 1.0:
                        limits["warn_ratio"] = ratio
                for tool in VALID_CLI_TOOLS:
                    t_cfg = doc.get(tool)
                    if isinstance(t_cfg, dict):
                        limits[tool]["daily_tokens"] = _as_int(t_cfg.get("daily_tokens"), 0)
                        limits[tool]["weekly_tokens"] = _as_int(t_cfg.get("weekly_tokens"), 0)
        except (OSError, UnicodeError, json.JSONDecodeError):
            pass

    dotenv_vals = _read_dotenv_limit_overrides(project_root)

    def _env_or_dotenv(key: str) -> str | None:
        if key in os.environ and str(os.environ[key]).strip():
            return str(os.environ[key]).strip()
        if key in dotenv_vals and dotenv_vals[key]:
            return dotenv_vals[key]
        return None

    ratio_raw = _env_or_dotenv("CLI_USAGE_WARN_RATIO")
    if ratio_raw:
        ratio = _as_float(ratio_raw, DEFAULT_WARN_RATIO)
        if 0.05 <= ratio <= 1.0:
            limits["warn_ratio"] = ratio

    for tool in VALID_CLI_TOOLS:
        prefix = tool.upper()
        d_raw = _env_or_dotenv(f"{prefix}_DAILY_TOKEN_LIMIT")
        w_raw = _env_or_dotenv(f"{prefix}_WEEKLY_TOKEN_LIMIT")
        if d_raw:
            limits[tool]["daily_tokens"] = _as_int(d_raw, limits[tool]["daily_tokens"])
        if w_raw:
            limits[tool]["weekly_tokens"] = _as_int(w_raw, limits[tool]["weekly_tokens"])

    limits["configured"] = any(
        limits[t]["daily_tokens"] > 0 or limits[t]["weekly_tokens"] > 0 for t in VALID_CLI_TOOLS
    )
    return limits


def evaluate_limit_warnings(
    *,
    today_by_tool: dict[str, dict[str, Any]],
    last_7d_by_tool: dict[str, dict[str, Any]],
    limits: dict[str, Any],
    codex_rate_limits: dict[str, Any] | None = None,
) -> list[str]:
    warnings: list[str] = []
    warn_ratio = float(limits.get("warn_ratio") or DEFAULT_WARN_RATIO)

    for tool in VALID_CLI_TOOLS:
        t_limits = limits.get(tool) or {}
        daily_cap = _as_int(t_limits.get("daily_tokens"), 0)
        weekly_cap = _as_int(t_limits.get("weekly_tokens"), 0)
        daily_used = _as_int((today_by_tool.get(tool) or {}).get("total_tokens"), 0)
        weekly_used = _as_int((last_7d_by_tool.get(tool) or {}).get("total_tokens"), 0)

        if daily_cap > 0 and daily_used >= daily_cap:
            pct = (daily_used / daily_cap) * 100.0
            warnings.append(
                f"[ALERT] {tool} 今日累计用量已超阈值：{_format_int(daily_used)} / {_format_int(daily_cap)} tokens ({pct:.0f}%)"
            )
        elif daily_cap > 0 and daily_used >= daily_cap * warn_ratio:
            pct = (daily_used / daily_cap) * 100.0
            warnings.append(
                f"[WARN] {tool} 今日累计用量接近阈值：{_format_int(daily_used)} / {_format_int(daily_cap)} tokens ({pct:.0f}%)"
            )

        if weekly_cap > 0 and weekly_used >= weekly_cap:
            pct = (weekly_used / weekly_cap) * 100.0
            warnings.append(
                f"[ALERT] {tool} 近7天累计用量已超阈值：{_format_int(weekly_used)} / {_format_int(weekly_cap)} tokens ({pct:.0f}%)"
            )
        elif weekly_cap > 0 and weekly_used >= weekly_cap * warn_ratio:
            pct = (weekly_used / weekly_cap) * 100.0
            warnings.append(
                f"[WARN] {tool} 近7天累计用量接近阈值：{_format_int(weekly_used)} / {_format_int(weekly_cap)} tokens ({pct:.0f}%)"
            )

    if isinstance(codex_rate_limits, dict):
        for key, label in (("primary_used_percent", "主窗口"), ("secondary_used_percent", "次窗口/周窗口")):
            val = codex_rate_limits.get(key)
            if isinstance(val, (int, float)):
                if val >= 95.0:
                    warnings.append(f"[ALERT] codex 本地限额{label}已使用 {val:.1f}%（接近上限）")
                elif val >= warn_ratio * 100.0:
                    warnings.append(f"[WARN] codex 本地限额{label}已使用 {val:.1f}%")
    return warnings


def read_project_ledger(project_root: Path) -> list[dict[str, Any]]:
    ledger_path = project_root / DEFAULT_LEDGER_REL
    if not ledger_path.is_file():
        return []
    records: list[dict[str, Any]] = []
    try:
        for raw_line in ledger_path.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and str(rec.get("tool") or "").lower() in VALID_CLI_TOOLS:
                records.append(rec)
    except OSError:
        return []
    return records


def append_project_ledger(project_root: Path, record: dict[str, Any]) -> Path:
    ledger_path = project_root / DEFAULT_LEDGER_REL
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    with _LEDGER_LOCK:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with ledger_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
    return ledger_path


def _resolve_codex_sessions_dir(codex_home: Path | None = None) -> Path:
    if codex_home is not None:
        base = codex_home
    elif os.environ.get("CODEX_HOME"):
        base = Path(os.environ["CODEX_HOME"])
    else:
        base = Path.home() / ".codex"
    return base / "sessions"


def _parse_single_codex_session_file(path: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Parse one ~/.codex/sessions/**/*.jsonl rollout file without double-counting cumulative snapshots."""
    session_id = ""
    model = ""
    first_ts = ""
    last_ts = ""
    max_total = 0
    best_usage: dict[str, int] = {}
    turns = 0
    prev_total = -1
    latest_rl: dict[str, Any] | None = None

    try:
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(ev, dict):
                    continue
                ts = str(ev.get("timestamp") or "").strip()
                if ts:
                    if not first_ts:
                        first_ts = ts
                    last_ts = ts

                ev_type = str(ev.get("type") or "").strip().lower()
                payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}

                if ev_type == "session_meta":
                    session_id = str(payload.get("id") or session_id).strip()
                    if payload.get("model"):
                        model = str(payload.get("model")).strip()
                    if payload.get("timestamp") and not first_ts:
                        first_ts = str(payload.get("timestamp")).strip()
                elif ev_type == "turn_context":
                    if payload.get("model"):
                        model = str(payload.get("model")).strip()
                elif ev_type == "thread.started":
                    session_id = str(ev.get("thread_id") or session_id).strip()
                elif ev_type == "event_msg" and str(payload.get("type") or "").lower() == "token_count":
                    rl = normalize_codex_rate_limits(payload.get("rate_limits"), observed_at=last_ts or first_ts)
                    if rl is not None:
                        latest_rl = rl
                    info = payload.get("info") if isinstance(payload.get("info"), dict) else {}
                    ttu = info.get("total_token_usage") if isinstance(info.get("total_token_usage"), dict) else None
                    if ttu:
                        in_tok = _first_int(ttu, "input_tokens", "prompt_tokens") or 0
                        cache_tok = _first_int(ttu, "cached_input_tokens", "cached_tokens") or 0
                        out_tok = _first_int(ttu, "output_tokens", "completion_tokens") or 0
                        reason_tok = _first_int(ttu, "reasoning_output_tokens", "reasoning_tokens") or 0
                        tot_tok = _first_int(ttu, "total_tokens")
                        eff_tot = tot_tok if (tot_tok is not None and tot_tok > 0) else (in_tok + out_tok)
                        if eff_tot > prev_total:
                            turns += 1
                            prev_total = eff_tot
                        if eff_tot >= max_total:
                            max_total = eff_tot
                            best_usage = {
                                "input_tokens": in_tok,
                                "cached_tokens": cache_tok,
                                "output_tokens": out_tok,
                                "thinking_tokens": reason_tok,
                                "total_tokens": eff_tot,
                            }
                elif ev_type == "turn.completed" and isinstance(ev.get("usage"), dict):
                    u = ev["usage"]
                    in_tok = _first_int(u, "input_tokens") or 0
                    cache_tok = _first_int(u, "cached_input_tokens") or 0
                    out_tok = _first_int(u, "output_tokens") or 0
                    reason_tok = _first_int(u, "reasoning_output_tokens") or 0
                    tot_tok = _first_int(u, "total_tokens") or (in_tok + out_tok)
                    turns += 1
                    best_usage["input_tokens"] = best_usage.get("input_tokens", 0) + in_tok
                    best_usage["cached_tokens"] = best_usage.get("cached_tokens", 0) + cache_tok
                    best_usage["output_tokens"] = best_usage.get("output_tokens", 0) + out_tok
                    best_usage["thinking_tokens"] = best_usage.get("thinking_tokens", 0) + reason_tok
                    best_usage["total_tokens"] = best_usage.get("total_tokens", 0) + tot_tok
                    max_total = best_usage["total_tokens"]
    except OSError:
        return None, None

    if not session_id:
        m = _UUID_RE.search(path.name)
        session_id = m.group(1) if m else path.stem

    if not best_usage or best_usage.get("total_tokens", 0) <= 0:
        return None, latest_rl

    mtime_dt = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).astimezone()
    dt_first = _parse_iso_local(first_ts)
    dt_last = _parse_iso_local(last_ts)
    eff_ts = (dt_last or dt_first or mtime_dt).isoformat(timespec="seconds")
    dur = max(0.0, (dt_last - dt_first).total_seconds()) if (dt_first and dt_last and dt_last >= dt_first) else 0.0

    rec = {
        "schema_version": 1,
        "timestamp": eff_ts,
        "source": "machine_codex_sessions",
        "task_id": f"CODEX_SESSION_{session_id[:12]}",
        "task_type": "machine_session",
        "task_label": path.name,
        "tool": "codex",
        "model": model or "default",
        "status": "succeeded",
        "calls": 1,
        "succeeded_calls": 1,
        "failed_calls": 0,
        "session_id": session_id,
        "num_turns": max(1, turns),
        "duration_seconds": round(dur, 3),
        "wall_seconds": round(dur, 3),
        **best_usage,
        "usage_source": "machine_session_log",
    }
    return rec, latest_rl


def scan_codex_sessions(
    codex_home: Path | None = None,
    *,
    since_days: int | None = 30,
    max_files: int = 400,
) -> dict[str, Any]:
    """Read-only scan of local ~/.codex/sessions/**/*.jsonl rollout logs (never reads auth.json)."""
    sessions_dir = _resolve_codex_sessions_dir(codex_home)
    if not sessions_dir.is_dir():
        return {"records": [], "latest_rate_limits": None, "scanned_files": 0, "sessions_dir": str(sessions_dir)}

    cutoff_ts = None
    if since_days is not None and since_days > 0:
        cutoff_ts = (datetime.now().astimezone() - timedelta(days=since_days)).timestamp()

    files: list[tuple[float, Path]] = []
    try:
        for path in sessions_dir.rglob("*.jsonl"):
            if not path.is_file():
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if cutoff_ts is not None and mtime < cutoff_ts:
                continue
            files.append((mtime, path))
    except OSError:
        pass

    files.sort(key=lambda pair: pair[0], reverse=True)
    records: list[dict[str, Any]] = []
    latest_rl: dict[str, Any] | None = None
    for _mtime, path in files[: max(1, int(max_files))]:
        rec, rl = _parse_single_codex_session_file(path)
        if latest_rl is None and rl is not None:
            latest_rl = rl
        if rec is not None:
            records.append(rec)

    return {
        "records": records,
        "latest_rate_limits": latest_rl,
        "scanned_files": min(len(files), max(1, int(max_files))),
        "sessions_dir": str(sessions_dir),
    }


def read_latest_codex_rate_limits(codex_home: Path | None = None, *, max_files: int = 25) -> dict[str, Any] | None:
    """Fast bounded lookup of the newest non-null Codex rate_limits snapshot in ~/.codex/sessions/."""
    sessions_dir = _resolve_codex_sessions_dir(codex_home)
    if not sessions_dir.is_dir():
        return None
    files: list[tuple[float, Path]] = []
    try:
        for path in sessions_dir.rglob("*.jsonl"):
            if not path.is_file():
                continue
            try:
                files.append((path.stat().st_mtime, path))
            except OSError:
                continue
    except OSError:
        return None
    files.sort(key=lambda pair: pair[0], reverse=True)
    for _mtime, path in files[: max(1, int(max_files))]:
        _rec, rl = _parse_single_codex_session_file(path)
        if rl is not None:
            return rl
    return None


def _parse_single_agy_transcript(path: Path, *, source_tag: str) -> dict[str, Any] | None:
    """Parse one Antigravity CLI transcript.jsonl (summing per-step MODEL token counts)."""
    conv_id = path.parent.parent.parent.name if len(path.parents) >= 3 else path.stem
    input_uncached = 0
    cached_tokens = 0
    output_tokens = 0
    thinking_tokens = 0
    turns = 0
    model = ""
    first_ts = ""
    last_ts = ""

    try:
        with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    step = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(step, dict):
                    continue
                ts = str(step.get("created_at") or step.get("timestamp") or "").strip()
                if ts:
                    if not first_ts:
                        first_ts = ts
                    last_ts = ts
                if str(step.get("source") or "").upper() != "MODEL":
                    continue
                in_val = _first_int(step, "input_tokens", "prompt_tokens")
                cache_val = _first_int(step, "cache_read_tokens", "cached_tokens")
                out_val = _first_int(step, "output_tokens", "completion_tokens")
                think_val = _first_int(step, "thinking_tokens", "thoughts_tokens")
                if all(v is None for v in (in_val, cache_val, out_val, think_val)):
                    continue
                turns += 1
                input_uncached += in_val or 0
                cached_tokens += cache_val or 0
                output_tokens += out_val or 0
                thinking_tokens += think_val or 0
                if step.get("model"):
                    model = str(step.get("model")).strip()
    except OSError:
        return None

    if turns == 0:
        return None
    # In Antigravity transcript.jsonl, `input_tokens` is uncached prompt input and `cache_read_tokens` is cached prefix.
    total_input = input_uncached + cached_tokens
    total_tokens = total_input + output_tokens + thinking_tokens
    mtime_dt = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).astimezone()
    dt_first = _parse_iso_local(first_ts)
    dt_last = _parse_iso_local(last_ts)
    eff_ts = (dt_last or dt_first or mtime_dt).isoformat(timespec="seconds")
    dur = max(0.0, (dt_last - dt_first).total_seconds()) if (dt_first and dt_last and dt_last >= dt_first) else 0.0

    return {
        "schema_version": 1,
        "timestamp": eff_ts,
        "source": source_tag,
        "task_id": f"AGY_SESSION_{conv_id[:12]}",
        "task_type": "machine_session",
        "task_label": f"agy session {conv_id[:8]}",
        "tool": "agy",
        "model": model or "default",
        "status": "succeeded",
        "calls": 1,
        "succeeded_calls": 1,
        "failed_calls": 0,
        "session_id": conv_id,
        "num_turns": turns,
        "duration_seconds": round(dur, 3),
        "wall_seconds": round(dur, 3),
        "input_tokens": total_input,
        "cached_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "thinking_tokens": thinking_tokens,
        "total_tokens": total_tokens,
        "usage_source": "machine_transcript",
    }


def scan_agy_transcripts(
    agy_cli_brain: Path | None = None,
    *,
    include_agy_app: bool = False,
    since_days: int | None = 30,
    max_files: int = 300,
) -> dict[str, Any]:
    """Read-only scan of local ~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl."""
    roots: list[tuple[Path, str]] = [
        (agy_cli_brain or (Path.home() / ".gemini" / "antigravity-cli" / "brain"), "machine_agy_cli_transcript")
    ]
    if include_agy_app:
        roots.append((Path.home() / ".gemini" / "antigravity" / "brain", "machine_agy_app_transcript"))

    cutoff_ts = None
    if since_days is not None and since_days > 0:
        cutoff_ts = (datetime.now().astimezone() - timedelta(days=since_days)).timestamp()

    candidates: list[tuple[float, Path, str]] = []
    for root, source_tag in roots:
        if not root.is_dir():
            continue
        try:
            for conv_dir in root.iterdir():
                if not conv_dir.is_dir():
                    continue
                tr_path = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
                if not tr_path.is_file():
                    continue
                try:
                    mtime = tr_path.stat().st_mtime
                except OSError:
                    continue
                if cutoff_ts is not None and mtime < cutoff_ts:
                    continue
                candidates.append((mtime, tr_path, source_tag))
        except OSError:
            continue

    candidates.sort(key=lambda item: item[0], reverse=True)
    records: list[dict[str, Any]] = []
    for _mtime, tr_path, source_tag in candidates[: max(1, int(max_files))]:
        rec = _parse_single_agy_transcript(tr_path, source_tag=source_tag)
        if rec is not None:
            records.append(rec)

    return {
        "records": records,
        "scanned_files": min(len(candidates), max(1, int(max_files))),
        "brain_dirs": [str(r) for r, _ in roots],
    }


def _aggregate_records_by_window(
    records: Iterable[dict[str, Any]],
    *,
    now: datetime,
    days: int | None = None,
) -> dict[str, Any]:
    today_date = now.date()
    cutoff_7d = now - timedelta(days=7)
    cutoff_30d = now - timedelta(days=30)
    cutoff_custom = (now - timedelta(days=days)) if (days is not None and days > 0) else None

    def _new_group() -> dict[str, dict[str, Any]]:
        return {"agy": _empty_bucket(), "codex": _empty_bucket(), "combined": _empty_bucket()}

    today = _new_group()
    last_7d = _new_group()
    last_30d = _new_group()
    all_time = _new_group()
    window = _new_group() if cutoff_custom is not None else None

    for rec in records:
        tool = str(rec.get("tool") or "").strip().lower()
        if tool not in VALID_CLI_TOOLS:
            continue
        _accumulate_bucket(all_time[tool], rec)
        _accumulate_bucket(all_time["combined"], rec)

        dt = _parse_iso_local(rec.get("timestamp"))
        if dt is None:
            continue
        if dt.date() == today_date:
            _accumulate_bucket(today[tool], rec)
            _accumulate_bucket(today["combined"], rec)
        if dt >= cutoff_7d:
            _accumulate_bucket(last_7d[tool], rec)
            _accumulate_bucket(last_7d["combined"], rec)
        if dt >= cutoff_30d:
            _accumulate_bucket(last_30d[tool], rec)
            _accumulate_bucket(last_30d["combined"], rec)
        if window is not None and cutoff_custom is not None and dt >= cutoff_custom:
            _accumulate_bucket(window[tool], rec)
            _accumulate_bucket(window["combined"], rec)

    return {
        "today": today,
        "last_7d": last_7d,
        "last_30d": last_30d,
        "all_time": all_time,
        "window": window,
    }


def _group_recent_tasks(records: Sequence[dict[str, Any]], *, limit: int = 20) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for rec in records:
        tool = str(rec.get("tool") or "").strip().lower()
        if tool not in VALID_CLI_TOOLS:
            continue
        tid = str(rec.get("task_id") or rec.get("session_id") or rec.get("timestamp") or "unknown")
        key = f"{tool}:{tid}"
        entry = grouped.get(key)
        ts = str(rec.get("timestamp") or "")
        if entry is None:
            entry = {
                "task_id": tid,
                "tool": tool,
                "source": str(rec.get("source") or "project_ledger"),
                "task_type": str(rec.get("task_type") or ""),
                "task_label": str(rec.get("task_label") or ""),
                "timestamp": ts,
                "model": str(rec.get("model") or "default"),
                "status": str(rec.get("status") or "succeeded"),
                "calls": 0,
                "succeeded_calls": 0,
                "failed_calls": 0,
                "num_turns": 0,
                "input_tokens": 0,
                "cached_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "total_tokens": 0,
                "duration_seconds": 0.0,
                "wall_seconds": 0.0,
                "usage_source": str(rec.get("usage_source") or "unavailable"),
                "output_file": str(rec.get("output_file") or ""),
            }
            grouped[key] = entry

        if ts >= entry["timestamp"]:
            entry["timestamp"] = ts
            entry["status"] = str(rec.get("status") or entry["status"])
            if rec.get("output_file"):
                entry["output_file"] = str(rec["output_file"])
        if entry["model"] == "default" and rec.get("model") and rec.get("model") != "default":
            entry["model"] = str(rec["model"])
        rec_source = str(rec.get("usage_source") or "").strip()
        if entry["usage_source"] == "unavailable" and rec_source and rec_source != "unavailable":
            entry["usage_source"] = rec_source

        calls = max(1, _as_int(rec.get("calls"), 1))
        entry["calls"] += calls
        st = str(rec.get("status") or "succeeded").lower()
        if st in {"succeeded", "success", "ok", "completed"}:
            entry["succeeded_calls"] += _as_int(rec.get("succeeded_calls"), calls)
        else:
            entry["failed_calls"] += _as_int(rec.get("failed_calls"), calls)
        entry["num_turns"] += _as_int(rec.get("num_turns"), 0)
        entry["input_tokens"] += _as_int(rec.get("input_tokens"), 0)
        entry["cached_tokens"] += _as_int(rec.get("cached_tokens"), 0)
        entry["output_tokens"] += _as_int(rec.get("output_tokens"), 0)
        entry["thinking_tokens"] += _as_int(rec.get("thinking_tokens"), 0)
        entry["total_tokens"] += _as_int(rec.get("total_tokens"), 0)
        entry["duration_seconds"] = round(entry["duration_seconds"] + _as_float(rec.get("duration_seconds"), 0.0), 3)
        entry["wall_seconds"] = round(entry["wall_seconds"] + _as_float(rec.get("wall_seconds"), 0.0), 3)

    ordered = sorted(grouped.values(), key=lambda row: row["timestamp"], reverse=True)
    return ordered[: max(1, int(limit))]


def build_usage_summary(
    project_root: Path,
    *,
    scope: str = "project",
    days: int | None = None,
    tool_filter: str | None = None,
    recent_limit: int = 20,
    include_agy_app: bool = False,
    codex_home: Path | None = None,
    agy_cli_brain: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a complete usage summary across project ledger and/or local machine CLI session logs."""
    norm_scope = str(scope or "project").strip().lower()
    if norm_scope not in {"project", "all", "machine"}:
        raise ValueError(f"scope must be one of ('project', 'all', 'machine'), got {scope!r}")
    norm_tool = str(tool_filter or "").strip().lower() or None
    if norm_tool is not None and norm_tool not in VALID_CLI_TOOLS:
        raise ValueError(f"tool_filter must be one of {VALID_CLI_TOOLS}, got {tool_filter!r}")

    current_time = (now or datetime.now().astimezone()).astimezone()
    project_records = read_project_ledger(project_root) if norm_scope in {"project", "all"} else []
    known_sessions = {
        (str(r.get("tool") or "").lower(), str(r.get("session_id") or "").strip())
        for r in project_records
        if str(r.get("session_id") or "").strip()
    }

    machine_records: list[dict[str, Any]] = []
    codex_rate_limits: dict[str, Any] | None = None
    machine_meta: dict[str, Any] = {"codex_scanned": 0, "agy_scanned": 0, "deduped_sessions": 0}

    if norm_scope in {"all", "machine"}:
        scan_days = max(30, int(days or 30))
        if norm_tool in {None, "codex"}:
            c_scan = scan_codex_sessions(codex_home=codex_home, since_days=scan_days)
            codex_rate_limits = c_scan["latest_rate_limits"]
            machine_meta["codex_scanned"] = c_scan["scanned_files"]
            for rec in c_scan["records"]:
                sid = str(rec.get("session_id") or "").strip()
                if norm_scope == "all" and sid and ("codex", sid) in known_sessions:
                    machine_meta["deduped_sessions"] += 1
                    continue
                machine_records.append(rec)
        if norm_tool in {None, "agy"}:
            a_scan = scan_agy_transcripts(
                agy_cli_brain=agy_cli_brain,
                include_agy_app=include_agy_app,
                since_days=scan_days,
            )
            machine_meta["agy_scanned"] = a_scan["scanned_files"]
            for rec in a_scan["records"]:
                sid = str(rec.get("session_id") or "").strip()
                if norm_scope == "all" and sid and ("agy", sid) in known_sessions:
                    machine_meta["deduped_sessions"] += 1
                    continue
                machine_records.append(rec)
    else:
        if norm_tool in {None, "codex"}:
            codex_rate_limits = read_latest_codex_rate_limits(codex_home=codex_home)

    combined_records = [*project_records, *machine_records]
    if norm_tool is not None:
        combined_records = [r for r in combined_records if str(r.get("tool") or "").lower() == norm_tool]

    agg = _aggregate_records_by_window(combined_records, now=current_time, days=days)
    limits = load_usage_limits(project_root)
    warnings = evaluate_limit_warnings(
        today_by_tool=agg["today"],
        last_7d_by_tool=agg["last_7d"],
        limits=limits,
        codex_rate_limits=codex_rate_limits,
    )

    return {
        "generated_at": current_time.isoformat(timespec="seconds"),
        "scope": norm_scope,
        "tool_filter": norm_tool,
        "days": days,
        "ledger_path": str(project_root / DEFAULT_LEDGER_REL),
        "project_record_count": len(project_records),
        "machine_record_count": len(machine_records),
        "machine_scan": machine_meta,
        "today": agg["today"],
        "last_7d": agg["last_7d"],
        "last_30d": agg["last_30d"],
        "all_time": agg["all_time"],
        "window": agg["window"],
        "limits": limits,
        "codex_rate_limits": codex_rate_limits,
        "warnings": warnings,
        "recent_tasks": _group_recent_tasks(combined_records, limit=recent_limit),
    }


class CliUsageTracker:
    """Tracks all `agy` / `codex` CLI invocations for one task and emits a post-task usage report."""

    def __init__(
        self,
        *,
        project_root: Path,
        tool: str,
        task_type: str,
        task_label: str = "",
        task_id: str | None = None,
        persist: bool = True,
        codex_home: Path | None = None,
    ) -> None:
        norm_tool = tool.strip().lower()
        if norm_tool not in VALID_CLI_TOOLS:
            raise ValueError(f"tool must be one of {VALID_CLI_TOOLS}, got {tool!r}")
        self.project_root = project_root
        self.tool = norm_tool
        self.task_type = task_type
        self.task_label = task_label
        self.task_id = task_id or f"{task_type.upper()}_{norm_tool.upper()}_{now_kl_stamp()}"
        self.persist = persist
        self.codex_home = codex_home
        self.started_at = now_kl_iso()
        self.records: list[dict[str, Any]] = []
        self.final_report: dict[str, Any] | None = None

    def record_call(
        self,
        parsed_usage: dict[str, Any],
        *,
        status: str = "succeeded",
        chunk_index: int = 1,
        attempt: int = 1,
        output_file: str = "",
        error: str = "",
    ) -> dict[str, Any]:
        rec = {
            "schema_version": 1,
            "timestamp": now_kl_iso(),
            "source": "project_ledger",
            "task_id": self.task_id,
            "task_type": self.task_type,
            "task_label": self.task_label,
            "tool": self.tool,
            "model": str(parsed_usage.get("model") or "default").strip() or "default",
            "status": status,
            "calls": 1,
            "succeeded_calls": 1 if status in {"succeeded", "success", "ok"} else 0,
            "failed_calls": 0 if status in {"succeeded", "success", "ok"} else 1,
            "chunk_index": int(chunk_index),
            "attempt": int(attempt),
            "session_id": str(parsed_usage.get("session_id") or "").strip(),
            "num_turns": _as_int(parsed_usage.get("num_turns"), 0),
            "duration_seconds": round(_as_float(parsed_usage.get("duration_seconds"), 0.0), 3),
            "wall_seconds": round(_as_float(parsed_usage.get("wall_seconds"), 0.0), 3),
            "input_tokens": _as_int(parsed_usage.get("input_tokens"), 0),
            "cached_tokens": _as_int(parsed_usage.get("cached_tokens"), 0),
            "output_tokens": _as_int(parsed_usage.get("output_tokens"), 0),
            "thinking_tokens": _as_int(parsed_usage.get("thinking_tokens"), 0),
            "total_tokens": _as_int(parsed_usage.get("total_tokens"), 0),
            "prompt_chars": _as_int(parsed_usage.get("prompt_chars"), 0),
            "output_chars": _as_int(parsed_usage.get("output_chars"), 0),
            "usage_source": str(parsed_usage.get("usage_source") or "unavailable"),
            "error": (error or str(parsed_usage.get("error") or "")).strip()[:400],
            "output_file": str(output_file or ""),
        }
        if isinstance(parsed_usage.get("rate_limits"), dict):
            rec["rate_limits"] = parsed_usage["rate_limits"]
        self.records.append(rec)
        if self.persist:
            append_project_ledger(self.project_root, rec)
        return rec

    def finalize(
        self,
        *,
        status: str = "succeeded",
        output_file: str = "",
        error: str = "",
        summary_out_path: Path | None = None,
    ) -> dict[str, Any]:
        ended_at = now_kl_iso()
        bucket = _empty_bucket()
        session_ids: list[str] = []
        usage_sources: list[str] = []
        prompt_chars = 0
        output_chars = 0
        inline_rl: dict[str, Any] | None = None

        for rec in self.records:
            _accumulate_bucket(bucket, rec)
            sid = str(rec.get("session_id") or "").strip()
            if sid and sid not in session_ids:
                session_ids.append(sid)
            usrc = str(rec.get("usage_source") or "unavailable")
            if usrc not in usage_sources:
                usage_sources.append(usrc)
            prompt_chars += _as_int(rec.get("prompt_chars"), 0)
            output_chars += _as_int(rec.get("output_chars"), 0)
            if isinstance(rec.get("rate_limits"), dict):
                inline_rl = rec["rate_limits"]

        codex_rl = inline_rl
        if codex_rl is None and self.tool == "codex":
            codex_rl = read_latest_codex_rate_limits(codex_home=self.codex_home)

        if self.persist:
            ledger_records = read_project_ledger(self.project_root)
        else:
            ledger_records = list(self.records)

        agg = _aggregate_records_by_window(ledger_records, now=datetime.now().astimezone())
        limits = load_usage_limits(self.project_root)
        warnings = evaluate_limit_warnings(
            today_by_tool=agg["today"],
            last_7d_by_tool=agg["last_7d"],
            limits=limits,
            codex_rate_limits=codex_rl,
        )

        if "reported" in usage_sources:
            eff_source = "reported"
        elif "reported_summary" in usage_sources:
            eff_source = "reported_summary"
        else:
            eff_source = "unavailable"

        models_used = list(bucket["models"].keys()) or ["default"]
        task_report: dict[str, Any] = {
            "schema_version": 1,
            "task_id": self.task_id,
            "task_type": self.task_type,
            "task_label": self.task_label,
            "tool": self.tool,
            "status": status,
            "started_at": self.started_at,
            "ended_at": ended_at,
            "output_file": str(output_file or ""),
            "error": str(error or "")[:400],
            "models_used": models_used,
            "session_ids": session_ids,
            "usage_source": eff_source,
            "task_usage": {
                "calls": bucket["calls"],
                "succeeded_calls": bucket["succeeded_calls"],
                "failed_calls": bucket["failed_calls"],
                "num_turns": bucket["num_turns"],
                "input_tokens": bucket["input_tokens"],
                "cached_tokens": bucket["cached_tokens"],
                "output_tokens": bucket["output_tokens"],
                "thinking_tokens": bucket["thinking_tokens"],
                "total_tokens": bucket["total_tokens"],
                "duration_seconds": bucket["duration_seconds"],
                "wall_seconds": bucket["wall_seconds"],
                "prompt_chars": prompt_chars,
                "output_chars": output_chars,
            },
            "today_totals": agg["today"],
            "last_7d_totals": agg["last_7d"],
            "limits": limits,
            "codex_rate_limits": codex_rl,
            "warnings": warnings,
            "ledger_path": str(self.project_root / DEFAULT_LEDGER_REL),
            "task_report_path": "",
            "calls_detail": list(self.records),
        }

        if self.persist:
            task_path = self.project_root / DEFAULT_TASKS_DIR_REL / f"{self.task_id}.json"
            task_report["task_report_path"] = str(task_path)
            write_json_atomic(task_report, task_path)
        if summary_out_path is not None:
            resolved_out = summary_out_path if summary_out_path.is_absolute() else self.project_root / summary_out_path
            write_json_atomic(task_report, resolved_out)

        self.final_report = task_report
        return task_report


def compact_queue_usage_meta(task_report: dict[str, Any] | None) -> dict[str, Any]:
    """Return a concise usage metadata dict safe to store inside queue JSON `research.cli_usage`."""
    if not isinstance(task_report, dict):
        return {}
    u = task_report.get("task_usage") or {}
    return {
        "task_id": task_report.get("task_id", ""),
        "tool": task_report.get("tool", ""),
        "models_used": list(task_report.get("models_used") or []),
        "calls": _as_int(u.get("calls")),
        "num_turns": _as_int(u.get("num_turns")),
        "input_tokens": _as_int(u.get("input_tokens")),
        "cached_tokens": _as_int(u.get("cached_tokens")),
        "output_tokens": _as_int(u.get("output_tokens")),
        "thinking_tokens": _as_int(u.get("thinking_tokens")),
        "total_tokens": _as_int(u.get("total_tokens")),
        "duration_seconds": _as_float(u.get("duration_seconds")),
        "usage_source": str(task_report.get("usage_source") or "unavailable"),
    }


def _format_rate_limits_inline(rl: dict[str, Any] | None) -> str:
    if not isinstance(rl, dict) or not rl:
        return ""
    parts: list[str] = []
    if rl.get("plan_type") and rl.get("plan_type") != "unknown":
        parts.append(f"plan={rl['plan_type']}")
    if rl.get("primary_used_percent") is not None:
        win = f"/{rl['primary_window_minutes']}m" if rl.get("primary_window_minutes") else ""
        parts.append(f"primary={rl['primary_used_percent']:.1f}%{win}")
    if rl.get("secondary_used_percent") is not None:
        win = f"/{rl['secondary_window_minutes']}m" if rl.get("secondary_window_minutes") else ""
        parts.append(f"secondary={rl['secondary_used_percent']:.1f}%{win}")
    return ", ".join(parts)


def format_task_usage_report(task_report: dict[str, Any], *, compact: bool = False) -> str:
    """Format a human-readable post-task usage report block for CLI stdout/logs."""
    tool = str(task_report.get("tool") or "cli")
    status = str(task_report.get("status") or "succeeded")
    u = task_report.get("task_usage") or {}
    models = ", ".join(task_report.get("models_used") or ["default"])
    usrc = str(task_report.get("usage_source") or "unavailable")
    calls = _as_int(u.get("calls"))
    ok_calls = _as_int(u.get("succeeded_calls"))
    fail_calls = _as_int(u.get("failed_calls"))
    turns = _as_int(u.get("num_turns"))
    dur = _format_duration(_as_float(u.get("duration_seconds")) or _as_float(u.get("wall_seconds")))

    if usrc == "reported":
        tok_line = (
            f"in={_format_int(u.get('input_tokens', 0))} "
            f"(cached={_format_int(u.get('cached_tokens', 0))}) | "
            f"out={_format_int(u.get('output_tokens', 0))} | "
            f"think={_format_int(u.get('thinking_tokens', 0))} | "
            f"total={_format_int(u.get('total_tokens', 0))}"
        )
    elif usrc == "reported_summary":
        tok_line = f"total={_format_int(u.get('total_tokens', 0))} (CLI summary total)"
    else:
        tok_line = (
            f"CLI 未返回 token 明细 (prompt={_format_int(u.get('prompt_chars', 0))} chars, "
            f"output={_format_int(u.get('output_chars', 0))} chars)"
        )

    today = task_report.get("today_totals") or {}
    week = task_report.get("last_7d_totals") or {}
    agy_t = today.get("agy") or _empty_bucket()
    cdx_t = today.get("codex") or _empty_bucket()
    comb_w = week.get("combined") or _empty_bucket()

    if compact:
        base = (
            f"[CLI USAGE] {tool} ({status}) | model={models} | calls={calls} turns={turns} time={dur} | "
            f"{tok_line} | today: agy={_format_int(agy_t['total_tokens'])}({agy_t['calls']}), "
            f"codex={_format_int(cdx_t['total_tokens'])}({cdx_t['calls']})"
        )
        warns = task_report.get("warnings") or []
        if warns:
            base += " | " + " ; ".join(warns)
        return base

    lines = [
        f"========== CLI USAGE REPORT ({tool}) ==========",
        f"Task      : {task_report.get('task_id', '')} ({task_report.get('task_type', '')} · {status})",
        f"Model     : {models} | Calls: {calls} (ok={ok_calls}, fail={fail_calls}) | Turns: {turns} | Time: {dur}",
        f"Tokens    : {tok_line}",
        (
            f"Today     : agy={_format_int(agy_t['total_tokens'])} tok ({agy_t['calls']} calls) | "
            f"codex={_format_int(cdx_t['total_tokens'])} tok ({cdx_t['calls']} calls)"
        ),
        (
            f"Last 7d   : agy={_format_int((week.get('agy') or _empty_bucket())['total_tokens'])} tok | "
            f"codex={_format_int((week.get('codex') or _empty_bucket())['total_tokens'])} tok | "
            f"combined={_format_int(comb_w['total_tokens'])} tok ({comb_w['calls']} calls)"
        ),
    ]
    rl_str = _format_rate_limits_inline(task_report.get("codex_rate_limits"))
    if rl_str:
        lines.append(f"CodexLimit: {rl_str}")
    for warn in task_report.get("warnings") or []:
        lines.append(f"Alert     : {warn}")
    if task_report.get("ledger_path"):
        lines.append(f"Ledger    : {task_report['ledger_path']}")
    lines.append("=" * len(lines[0]))
    return "\n".join(lines)


def format_gui_usage_line(task_report: dict[str, Any] | None) -> str:
    """Build a scannable Chinese usage summary line for Batch Manager Tab 1."""
    if not isinstance(task_report, dict):
        return ""
    tool = str(task_report.get("tool") or "cli")
    u = task_report.get("task_usage") or {}
    usrc = str(task_report.get("usage_source") or "unavailable")
    dur = _format_duration(_as_float(u.get("duration_seconds")) or _as_float(u.get("wall_seconds")))
    calls = _as_int(u.get("calls"))
    turns = _as_int(u.get("num_turns"))

    if usrc == "reported":
        tok_part = (
            f"总计 {_format_int(u.get('total_tokens', 0))} tok"
            f"（输入 {_format_int(u.get('input_tokens', 0))} / 缓存 {_format_int(u.get('cached_tokens', 0))}"
            f" / 输出 {_format_int(u.get('output_tokens', 0))}"
            + (f" / 思考 {_format_int(u.get('thinking_tokens', 0))}" if _as_int(u.get("thinking_tokens")) else "")
            + "）"
        )
    elif usrc == "reported_summary":
        tok_part = f"总计 {_format_int(u.get('total_tokens', 0))} tok"
    else:
        tok_part = (
            f"未返回 token 明细（输入 {_format_int(u.get('prompt_chars', 0))} 字符 / "
            f"输出 {_format_int(u.get('output_chars', 0))} 字符）"
        )

    today = task_report.get("today_totals") or {}
    week = task_report.get("last_7d_totals") or {}
    agy_t = today.get("agy") or _empty_bucket()
    cdx_t = today.get("codex") or _empty_bucket()
    agy_w = week.get("agy") or _empty_bucket()
    cdx_w = week.get("codex") or _empty_bucket()

    lines = [
        f"本次用量 ({tool})：{tok_part}  |  调用 {calls} 次 / {turns} 轮  |  耗时 {dur}",
        (
            f"今日累计：agy {_format_int(agy_t['total_tokens'])} tok ({agy_t['calls']}次) · "
            f"codex {_format_int(cdx_t['total_tokens'])} tok ({cdx_t['calls']}次)  |  "
            f"近7天：agy {_format_int(agy_w['total_tokens'])} · codex {_format_int(cdx_w['total_tokens'])} tok"
        ),
    ]
    rl_str = _format_rate_limits_inline(task_report.get("codex_rate_limits"))
    if rl_str:
        lines.append(f"Codex 本地限额窗口：{rl_str}")
    for warn in task_report.get("warnings") or []:
        lines.append(f"用量提醒：{warn}")
    return "\n".join(lines)


def format_usage_dashboard_text(summary: dict[str, Any], *, markdown: bool = False) -> str:
    """Format an aggregate `agy` & `codex` monitoring report for terminal or Markdown export."""
    scope = summary.get("scope", "project")
    scope_zh = {
        "project": "仅本项目台账 (output/usage/cli_usage.jsonl)",
        "all": "本项目台账 + 本机全部 agy/codex 会话（已自动按 session_id 去重）",
        "machine": "仅本机历史会话日志",
    }.get(scope, scope)

    periods: list[tuple[str, dict[str, Any]]] = [
        ("今日 (Today)", summary["today"]),
        ("近 7 天 (7d)", summary["last_7d"]),
        ("近 30 天 (30d)", summary["last_30d"]),
        ("全部累计 (All)", summary["all_time"]),
    ]
    if summary.get("window") is not None and summary.get("days"):
        periods.insert(1, (f"近 {summary['days']} 天 ({summary['days']}d)", summary["window"]))

    lines: list[str] = []
    if markdown:
        lines.append("# CLI Usage Report (`agy` & `codex`)")
        lines.append("")
        lines.append(f"- **Generated At**: `{summary.get('generated_at', '')}`")
        lines.append(f"- **Scope**: {scope_zh}")
        lines.append(
            f"- **Records**: project={summary.get('project_record_count', 0)}, "
            f"machine={summary.get('machine_record_count', 0)} "
            f"(deduped={summary.get('machine_scan', {}).get('deduped_sessions', 0)})"
        )
        rl_str = _format_rate_limits_inline(summary.get("codex_rate_limits"))
        if rl_str:
            lines.append(f"- **Codex Local Rate Limits**: `{rl_str}`")
        lines.append("")
        lines.append("## Summary by Period & CLI")
        lines.append("")
        lines.append("| Period | CLI | Calls (OK/Fail) | Turns | Input | Cached | Output | Thinking | Total Tokens | Duration |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for p_label, group in periods:
            for tool_key in ("agy", "codex", "combined"):
                if summary.get("tool_filter") and tool_key != summary["tool_filter"]:
                    continue
                b = group[tool_key]
                lines.append(
                    f"| {p_label} | `{tool_key}` | {b['calls']} ({b['succeeded_calls']}/{b['failed_calls']}) | "
                    f"{b['num_turns']} | {_format_int(b['input_tokens'])} | {_format_int(b['cached_tokens'])} | "
                    f"{_format_int(b['output_tokens'])} | {_format_int(b['thinking_tokens'])} | "
                    f"**{_format_int(b['total_tokens'])}** | {_format_duration(b['duration_seconds'])} |"
                )
        warns = summary.get("warnings") or []
        if warns:
            lines.append("")
            lines.append("## Alerts")
            for w in warns:
                lines.append(f"- {w}")
        recent = summary.get("recent_tasks") or []
        if recent:
            lines.append("")
            lines.append(f"## Recent Tasks (Latest {len(recent)})")
            lines.append("")
            lines.append("| Time | CLI | Source | Task | Model | Calls | Total Tokens | Duration | Status |")
            lines.append("| --- | --- | --- | --- | --- | ---: | ---: | ---: | --- |")
            for row in recent:
                ts_short = str(row.get("timestamp") or "")[:19].replace("T", " ")
                label = row.get("task_label") or row.get("task_type") or row.get("task_id")
                lines.append(
                    f"| {ts_short} | `{row['tool']}` | {row['source']} | {label} | `{row['model']}` | "
                    f"{row['calls']} | {_format_int(row['total_tokens'])} | "
                    f"{_format_duration(row['duration_seconds'])} | {row['status']} |"
                )
        return "\n".join(lines)

    # Plain terminal format
    lines.append("================ CLI USAGE MONITOR (agy & codex) ================")
    lines.append(f"Time   : {summary.get('generated_at', '')}")
    lines.append(f"Scope  : {scope_zh}")
    lines.append(
        f"Records: project={summary.get('project_record_count', 0)}, "
        f"machine={summary.get('machine_record_count', 0)} "
        f"(deduped={summary.get('machine_scan', {}).get('deduped_sessions', 0)})"
    )
    rl_str = _format_rate_limits_inline(summary.get("codex_rate_limits"))
    if rl_str:
        lines.append(f"Codex  : Local rate limits -> {rl_str}")
    limits = summary.get("limits") or {}
    if limits.get("configured"):
        lines.append(
            f"Limits : agy(day={_format_int(limits['agy']['daily_tokens'])}, 7d={_format_int(limits['agy']['weekly_tokens'])}) | "
            f"codex(day={_format_int(limits['codex']['daily_tokens'])}, 7d={_format_int(limits['codex']['weekly_tokens'])}) | "
            f"warn>={int(float(limits.get('warn_ratio', DEFAULT_WARN_RATIO)) * 100)}%"
        )
    lines.append("")
    for p_label, group in periods:
        lines.append(f"[{p_label}]")
        for tool_key in ("agy", "codex", "combined"):
            if summary.get("tool_filter") and tool_key != summary["tool_filter"]:
                continue
            b = group[tool_key]
            lines.append(
                f"  {tool_key:<8} | calls={b['calls']:>3} (ok={b['succeeded_calls']}/fail={b['failed_calls']}) | "
                f"turns={b['num_turns']:>3} | in={_format_int(b['input_tokens']):>10} "
                f"(cached={_format_int(b['cached_tokens']):>9}) | out={_format_int(b['output_tokens']):>8} | "
                f"think={_format_int(b['thinking_tokens']):>7} | total={_format_int(b['total_tokens']):>10} | "
                f"time={_format_duration(b['duration_seconds'])}"
            )
    warns = summary.get("warnings") or []
    if warns:
        lines.append("")
        lines.append("[ALERTS]")
        for w in warns:
            lines.append(f"  {w}")
    recent = summary.get("recent_tasks") or []
    if recent:
        lines.append("")
        lines.append(f"[RECENT TASKS (latest {len(recent)})]")
        for row in recent:
            ts_short = str(row.get("timestamp") or "")[:19].replace("T", " ")
            label = str(row.get("task_label") or row.get("task_type") or row.get("task_id"))
            if len(label) > 42:
                label = label[:39].rstrip() + "..."
            lines.append(
                f"  {ts_short} | {row['tool']:<5} | {row['status']:<9} | calls={row['calls']} | "
                f"total={_format_int(row['total_tokens']):>9} | {_format_duration(row['duration_seconds']):>7} | "
                f"{row['model']} | {label}"
            )
    lines.append("=================================================================")
    return "\n".join(lines)
