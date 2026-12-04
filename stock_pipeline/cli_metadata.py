"""CLI-based vision metadata generation (`codex` & `agy`) and configurable fallback-chain manager.

Supports:
- Vision metadata via local `codex exec --image <jpg> --output-schema <schema>`
- Vision metadata via local `agy -p ...` inspecting a workspace-local downscaled preview JPEG
- Persistent user-editable metadata fallback order in `output/stock_manager/metadata_chain.json`
  (default enabled order: Codex CLI -> AGY CLI -> NVIDIA NIM, with optional Vertex AI steps)
- Reusable Tkinter order/effort editor dialog shared by Tab 2 (Images) and Tab 3 (Videos)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Sequence
from uuid import uuid4

from .cli_models import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    VALID_CLI_EFFORTS,
    get_cli_effort_choices,
    get_cli_model_choices,
    label_for_cli_model_id,
    load_cli_models_state,
    resolve_cli_model_value,
    scan_all_cli_models,
)
from .cli_usage import (
    CliUsageTracker,
    parse_agy_output_usage,
    parse_codex_output_usage,
)
from .metadata_generator import (
    MISTRAL_LARGE_4_MODEL,
    NEMOTRON_VL_MODEL,
    NIM_METADATA_MODELS,
    STEP_5_PREVIEW_MODEL,
    metadata_response_schema,
)
from .queue_planner import (
    discover_cli_executable,
    extract_json_payload,
    inspect_cli_help,
)


METADATA_CHAIN_FILE = Path("output/stock_manager/metadata_chain.json")
AUTO_METADATA_CHAIN_PRESET = "auto_chain"
CODEX_CLI_PROVIDER = "codex_cli"
AGY_CLI_PROVIDER = "agy_cli"
CODEX_CLI_MODEL = "codex-cli"
AGY_CLI_MODEL = "agy-cli"
CLI_METADATA_PROVIDERS = frozenset({CODEX_CLI_PROVIDER, AGY_CLI_PROVIDER})

DEFAULT_METADATA_CHAIN_ORDER: tuple[str, ...] = (
    "codex_cli",
    "agy_cli",
    "nim",
    "vertex_flash",
    "vertex_hydrogen",
)
DEFAULT_METADATA_CHAIN_ENABLED: tuple[str, ...] = (
    "codex_cli",
    "agy_cli",
    "nim",
)

METADATA_STEP_SPECS: dict[str, dict[str, str]] = {
    "codex_cli": {
        "short": "Codex CLI",
        "label_zh": "Codex CLI（本机订阅 · --image 看图）",
        "provider": CODEX_CLI_PROVIDER,
    },
    "agy_cli": {
        "short": "AGY CLI",
        "label_zh": "AGY CLI（本机订阅 · 读图生成）",
        "provider": AGY_CLI_PROVIDER,
    },
    "nim": {
        "short": "NIM",
        "label_zh": "NVIDIA NIM（step-5 / nemotron）",
        "provider": "nim",
    },
    "vertex_hydrogen": {
        "short": "Vertex Hydrogen",
        "label_zh": "Vertex AI · gemini-4-hydrogen",
        "provider": "vertex",
    },
    "vertex_flash": {
        "short": "Vertex Flash",
        "label_zh": "Vertex AI · gemini-3.8-flash",
        "provider": "vertex",
    },
}

_UNAVAILABLE_PATTERNS = (
    "not found on path",
    "not logged in",
    "login required",
    "unauthorized",
    "authentication failed",
    "401",
    "403",
    "429",
    "rate limit",
    "quota",
    "usage limit",
    "limit reached",
    "too many requests",
    "insufficient_quota",
)


class CliMetadataError(RuntimeError):
    """Raised when `codex` or `agy` CLI metadata generation fails."""

    def __init__(self, message: str, *, unavailable: bool = False):
        super().__init__(message)
        self.cli_unavailable = unavailable


def default_metadata_chain_config() -> dict[str, Any]:
    return {
        "order": list(DEFAULT_METADATA_CHAIN_ORDER),
        "enabled": list(DEFAULT_METADATA_CHAIN_ENABLED),
        "codex_model": "",
        "codex_effort": "low",
        "agy_model": DEFAULT_AGY_MODEL,
        "agy_effort": DEFAULT_AGY_EFFORT,
    }


def normalize_metadata_chain_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = default_metadata_chain_config()
    if not isinstance(raw, dict):
        return base

    valid = set(METADATA_STEP_SPECS)
    raw_order = raw.get("order")
    order: list[str] = []
    if isinstance(raw_order, (list, tuple)):
        for item in raw_order:
            key = str(item or "").strip().lower()
            if key in valid and key not in order:
                order.append(key)
    for key in DEFAULT_METADATA_CHAIN_ORDER:
        if key not in order:
            order.append(key)

    raw_enabled = raw.get("enabled")
    enabled_set: set[str] = set()
    if isinstance(raw_enabled, (list, tuple)):
        for item in raw_enabled:
            key = str(item or "").strip().lower()
            if key in valid:
                enabled_set.add(key)
    enabled = [key for key in order if key in enabled_set]
    if not enabled:
        enabled = [key for key in order if key in DEFAULT_METADATA_CHAIN_ENABLED]

    codex_effort = str(raw.get("codex_effort") or "low").strip().lower()
    if codex_effort not in VALID_CLI_EFFORTS:
        codex_effort = "low"
    agy_effort = str(raw.get("agy_effort") or DEFAULT_AGY_EFFORT).strip().lower()
    if agy_effort not in VALID_CLI_EFFORTS:
        agy_effort = DEFAULT_AGY_EFFORT
    if "agy_model" in raw and raw.get("agy_model") is not None:
        agy_model = str(raw.get("agy_model") or "").strip()
    else:
        agy_model = DEFAULT_AGY_MODEL

    return {
        "order": order,
        "enabled": enabled,
        "codex_model": str(raw.get("codex_model") or "").strip(),
        "codex_effort": codex_effort,
        "agy_model": agy_model,
        "agy_effort": agy_effort,
    }


def load_metadata_chain_config(root: Path) -> dict[str, Any]:
    path = root / METADATA_CHAIN_FILE
    if not path.is_file():
        return default_metadata_chain_config()
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return default_metadata_chain_config()
    return normalize_metadata_chain_config(data)


def save_metadata_chain_config(root: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_metadata_chain_config(cfg)
    target = root / METADATA_CHAIN_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + f".{uuid4().hex}.tmp")
    temp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(target)
    return normalized


def active_metadata_chain_ids(cfg: dict[str, Any]) -> list[str]:
    norm = normalize_metadata_chain_config(cfg)
    enabled = set(norm["enabled"])
    return [step for step in norm["order"] if step in enabled]


def parse_metadata_chain_spec(raw: str | Sequence[str] | None) -> list[str]:
    if raw is None:
        return []
    tokens = [raw] if isinstance(raw, str) else list(raw)
    steps: list[str] = []
    aliases = {
        "codex": "codex_cli",
        "codex-cli": "codex_cli",
        "codex_cli": "codex_cli",
        "agy": "agy_cli",
        "agy-cli": "agy_cli",
        "agy_cli": "agy_cli",
        "nim": "nim",
        "hydrogen": "vertex_hydrogen",
        "gemini-4-hydrogen": "vertex_hydrogen",
        "vertex_hydrogen": "vertex_hydrogen",
        "flash": "vertex_flash",
        "gemini-3.8-flash": "vertex_flash",
        "vertex_flash": "vertex_flash",
        "vertex": "vertex_flash",
    }
    for entry in tokens:
        for part in re.split(r"(?:->|=>|[,;\s>+→])+", str(entry or "").strip()):
            key = aliases.get(part.strip().lower(), part.strip().lower())
            if not key:
                continue
            if key not in METADATA_STEP_SPECS:
                raise ValueError(
                    f"Unsupported metadata chain step {part!r}. Valid steps: {', '.join(METADATA_STEP_SPECS)}"
                )
            if key not in steps:
                steps.append(key)
    return steps


def format_metadata_chain_short(chain_ids: Sequence[str]) -> str:
    labels = [METADATA_STEP_SPECS[step]["short"] for step in chain_ids if step in METADATA_STEP_SPECS]
    return " → ".join(labels) if labels else "Codex CLI → AGY CLI → NIM"


def format_auto_chain_dropdown_label(chain_ids: Sequence[str]) -> str:
    return f"Auto Chain: {format_metadata_chain_short(chain_ids)}"


def expand_metadata_chain_routes(
    chain_ids: Sequence[str],
    *,
    platform: str = "adobe",
    codex_model: str = "",
    agy_model: str = "",
) -> list[tuple[str, str]]:
    """Expand high-level ordered step IDs into concrete `(provider, model)` routes."""
    is_dreamstime = str(platform or "adobe").strip().lower() == "dreamstime"
    routes: list[tuple[str, str]] = []
    for step in chain_ids:
        if step == "codex_cli":
            routes.append((CODEX_CLI_PROVIDER, codex_model.strip() or CODEX_CLI_MODEL))
        elif step == "agy_cli":
            routes.append((AGY_CLI_PROVIDER, agy_model.strip() or AGY_CLI_MODEL))
        elif step == "nim":
            for model in NIM_METADATA_MODELS:
                if not is_dreamstime and model == MISTRAL_LARGE_4_MODEL:
                    continue
                routes.append(("nim", model))
        elif step == "vertex_hydrogen":
            routes.append(("vertex", "gemini-4-hydrogen"))
        elif step == "vertex_flash":
            routes.append(("vertex", "gemini-3.8-flash"))
    return routes


def _looks_unavailable_error(text: str) -> bool:
    lower = (text or "").lower()
    return any(pattern in lower for pattern in _UNAVAILABLE_PATTERNS)


def _prepare_cli_vision_image(
    image_path: Path,
    *,
    project_root: Path | None,
    asset_id: str | None = None,
    max_edge: int = 1024,
) -> tuple[Path, bool]:
    """Create a lightweight JPEG copy inside workspace `output/tmp_metadata/` for fast CLI vision."""
    base_dir = (
        (Path(project_root) / "output" / "tmp_metadata")
        if project_root is not None
        else Path(tempfile.gettempdir()) / "stock_cli_metadata"
    )
    safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", str(asset_id or image_path.stem))[:28] or "asset"
    try:
        from PIL import Image

        base_dir.mkdir(parents=True, exist_ok=True)
        out_path = base_dir / f"{safe_id}_{uuid4().hex[:8]}.jpg"
        with Image.open(image_path) as img:
            rgb = img.convert("RGB")
            if max(rgb.size) > max_edge:
                rgb.thumbnail((max_edge, max_edge))
            rgb.save(out_path, format="JPEG", quality=85, optimize=True)
        return out_path, True
    except Exception:
        return image_path, False


def _workspace_relative_or_abs(path: Path, project_root: Path | None) -> str:
    if project_root is not None:
        try:
            return path.resolve().relative_to(Path(project_root).resolve()).as_posix()
        except ValueError:
            pass
    return path.resolve().as_posix()


def _extract_metadata_json_string(raw_output: str) -> str:
    """Extract the metadata JSON object string from CLI stdout/last-message output."""
    text = (raw_output or "").strip()
    if not text:
        raise CliMetadataError("CLI returned empty metadata output")
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    candidate = fenced.group(1).strip() if fenced else text
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict) and ("title" in parsed and "keywords" in parsed):
        return json.dumps(parsed, ensure_ascii=False)
    try:
        unwrapped = extract_json_payload(text)
    except Exception as exc:
        raise CliMetadataError(f"CLI metadata output did not contain valid JSON: {exc}") from exc
    if isinstance(unwrapped, dict) and ("title" in unwrapped and "keywords" in unwrapped):
        return json.dumps(unwrapped, ensure_ascii=False)
    # Fallback: recursively unwrap nested string/dict envelopes that hold title+keywords
    queue: list[Any] = [unwrapped]
    seen_ids: set[int] = set()
    while queue:
        cur = queue.pop(0)
        if id(cur) in seen_ids:
            continue
        seen_ids.add(id(cur))
        if isinstance(cur, dict):
            if "title" in cur and "keywords" in cur:
                return json.dumps(cur, ensure_ascii=False)
            for key in ("structured_output", "structuredOutput", "data", "response", "result", "output", "text", "content", "message"):
                val = cur.get(key)
                if isinstance(val, dict):
                    queue.append(val)
                elif isinstance(val, str) and "{" in val:
                    try:
                        queue.append(extract_json_payload(val))
                    except Exception:
                        pass
    return json.dumps(unwrapped, ensure_ascii=False)


def _record_cli_metadata_usage(
    *,
    project_root: Path | None,
    tool: str,
    asset_id: str | None,
    parsed_usage: dict[str, Any],
    status: str,
    error: str = "",
    usage_callback: Callable[[dict[str, int | float]], None] | None = None,
) -> None:
    if usage_callback is not None:
        usage_callback(
            {
                "prompt_tokens": int(parsed_usage.get("input_tokens") or 0),
                "output_tokens": int(parsed_usage.get("output_tokens") or 0),
                "total_tokens": int(parsed_usage.get("total_tokens") or 0),
            }
        )
    if project_root is None:
        return
    try:
        tracker = CliUsageTracker(
            project_root=Path(project_root),
            tool=tool,
            task_type="metadata_generation",
            task_label=f"metadata {asset_id or 'asset'}",
            persist=True,
        )
        tracker.record_call(parsed_usage, status=status, error=error)
        tracker.finalize(status=status, error=error)
    except Exception:
        pass


def generate_codex_cli_metadata_text(
    *,
    image_path: Path,
    user_prompt: str,
    system_prompt: str,
    model: str | None = None,
    effort: str = "low",
    platform: str = "Adobe Stock",
    asset_id: str | None = None,
    project_root: Path | None = None,
    usage_callback: Callable[[dict[str, int | float]], None] | None = None,
    timeout_seconds: int = 180,
    executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    **_ignored: Any,
) -> str:
    """Invoke local `codex exec --image` in read-only mode to inspect an image and emit metadata JSON."""
    exe = executable or discover_cli_executable("codex")
    if not exe:
        raise CliMetadataError(
            "OpenAI Codex CLI (`codex`) was not found on PATH.",
            unavailable=True,
        )

    eff_model = "" if (not model or str(model).strip().lower() in {CODEX_CLI_MODEL, "codex", "default"}) else str(model).strip()
    eff_effort = str(effort or "low").strip().lower()
    if eff_effort not in VALID_CLI_EFFORTS:
        eff_effort = "low"

    help_text = inspect_cli_help(exe, ("exec", "--help"), run_fn=run_fn)
    supports_ephemeral = "--ephemeral" in help_text
    supports_json = "--json" in help_text
    supports_output_schema = "--output-schema" in help_text
    supports_output_last = "--output-last-message" in help_text
    supports_image = ("--image" in help_text) or ("-i," in help_text) or (not help_text)

    if not supports_image:
        raise CliMetadataError(
            "Installed `codex exec` does not advertise `--image` support.",
            unavailable=True,
        )

    preview_path, cleanup_preview = _prepare_cli_vision_image(
        image_path, project_root=project_root, asset_id=asset_id
    )
    schema = metadata_response_schema(platform)
    combined_prompt = (
        f"{system_prompt.strip()}\n\n"
        f"{user_prompt.strip()}\n\n"
        "IMPORTANT EXECUTION RULES:\n"
        "- Inspect the attached image directly as the primary source of truth.\n"
        "- Do NOT run shell commands, do NOT search the web, and do NOT create or modify any files.\n"
        "- Output ONLY one valid JSON object matching the required schema (no markdown fences, no commentary)."
    )
    cwd = str(Path(project_root).resolve() if project_root is not None else image_path.resolve().parent)

    try:
        with tempfile.TemporaryDirectory(prefix="stock-codex-meta-") as tmpdir:
            tmp_path = Path(tmpdir)
            schema_path = tmp_path / "metadata_schema.json"
            out_msg_path = tmp_path / "last_message.json"
            schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")

            def _build_cmd(include_json: bool, include_effort: bool) -> list[str]:
                cmd = [exe, "exec", "--sandbox", "read-only"]
                if supports_ephemeral:
                    cmd.append("--ephemeral")
                if include_json:
                    cmd.append("--json")
                if eff_model:
                    cmd.extend(["--model", eff_model])
                if include_effort and eff_effort != "default":
                    cmd.extend(["-c", f'model_reasoning_effort="{eff_effort}"'])
                cmd.extend(["--image", str(preview_path)])
                if supports_output_schema:
                    cmd.extend(["--output-schema", str(schema_path)])
                if supports_output_last:
                    cmd.extend(["--output-last-message", str(out_msg_path)])
                cmd.append("-")
                return cmd

            started = time.monotonic()
            proc = run_fn(
                _build_cmd(include_json=supports_json, include_effort=True),
                cwd=cwd,
                input=combined_prompt,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            wall_s = time.monotonic() - started

            if proc.returncode != 0:
                combined_err = f"{proc.stderr or ''} {proc.stdout or ''}".lower()
                if any(tok in combined_err for tok in ("unknown option", "unexpected argument", "unrecognized", "reasoning_effort")):
                    started = time.monotonic()
                    proc = run_fn(
                        _build_cmd(include_json=False, include_effort=False),
                        cwd=cwd,
                        input=combined_prompt,
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout_seconds,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    wall_s = time.monotonic() - started

            last_msg = out_msg_path.read_text(encoding="utf-8").strip() if (supports_output_last and out_msg_path.is_file()) else ""
            parsed_usage, extracted_text = parse_codex_output_usage(
                proc.stdout or "",
                proc.stderr or "",
                final_text=last_msg,
                requested_model=eff_model,
                wall_seconds=wall_s,
                prompt_chars=len(combined_prompt),
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                _record_cli_metadata_usage(
                    project_root=project_root,
                    tool="codex",
                    asset_id=asset_id,
                    parsed_usage=parsed_usage,
                    status="failed",
                    error=detail[:400],
                    usage_callback=usage_callback,
                )
                raise CliMetadataError(
                    f"codex CLI metadata failed (exit {proc.returncode}): {detail[:500]}",
                    unavailable=_looks_unavailable_error(detail),
                )

            _record_cli_metadata_usage(
                project_root=project_root,
                tool="codex",
                asset_id=asset_id,
                parsed_usage=parsed_usage,
                status="succeeded",
                usage_callback=usage_callback,
            )
            return _extract_metadata_json_string(extracted_text or proc.stdout or "")
    finally:
        if cleanup_preview:
            try:
                preview_path.unlink(missing_ok=True)
            except OSError:
                pass


def generate_agy_cli_metadata_text(
    *,
    image_path: Path,
    user_prompt: str,
    system_prompt: str,
    model: str | None = None,
    effort: str = DEFAULT_AGY_EFFORT,
    platform: str = "Adobe Stock",
    asset_id: str | None = None,
    project_root: Path | None = None,
    usage_callback: Callable[[dict[str, int | float]], None] | None = None,
    timeout_seconds: int = 180,
    executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    **_ignored: Any,
) -> str:
    """Invoke local `agy` CLI in read-only mode to inspect a local preview image and emit metadata JSON."""
    exe = executable or discover_cli_executable("agy")
    if not exe:
        raise CliMetadataError(
            "Antigravity CLI (`agy`) was not found on PATH.",
            unavailable=True,
        )

    eff_model = "" if (not model or str(model).strip().lower() in {AGY_CLI_MODEL, "agy", "default"}) else str(model).strip()
    eff_effort = str(effort or DEFAULT_AGY_EFFORT).strip().lower()
    if eff_effort not in VALID_CLI_EFFORTS:
        eff_effort = DEFAULT_AGY_EFFORT

    help_text = inspect_cli_help(exe, ("--help",), run_fn=run_fn)
    supports_output_format = ("--output-format" in help_text) or (not help_text)
    supports_json_schema = "--json-schema" in help_text
    supports_model = ("--model" in help_text) or (not help_text)
    supports_effort = ("--effort" in help_text) or (not help_text)
    supports_disable_slash = "--disable-slash-commands" in help_text
    supports_image_flag = "--image" in help_text

    preview_path, cleanup_preview = _prepare_cli_vision_image(
        image_path, project_root=project_root, asset_id=asset_id
    )
    rel_img = _workspace_relative_or_abs(preview_path, project_root)
    schema = metadata_response_schema(platform)
    cwd = str(Path(project_root).resolve() if project_root is not None else image_path.resolve().parent)

    brief_dir = (
        Path(project_root) / "output" / "tmp_metadata"
        if project_root is not None
        else Path(tempfile.gettempdir()) / "stock_cli_metadata"
    )
    brief_dir.mkdir(parents=True, exist_ok=True)
    brief_path = brief_dir / f"meta_brief_{uuid4().hex[:10]}.json"
    schema_path = brief_dir / f"meta_schema_{uuid4().hex[:10]}.json"

    brief_payload = {
        "platform": platform,
        "image_file": rel_img,
        "system_instructions": system_prompt.strip(),
        "user_request": user_prompt.strip(),
        "output_schema": schema,
    }
    brief_path.write_text(json.dumps(brief_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")

    rel_brief = _workspace_relative_or_abs(brief_path, project_root)
    prompt_arg = (
        f"Read the image file at {rel_img} and the metadata instructions JSON at {rel_brief}. "
        "Visually inspect the image as the primary source of truth, and return ONLY one valid JSON object "
        "matching output_schema (no markdown fences, no commentary). "
        "Do NOT run shell commands, do NOT access the network, and do NOT create or modify any files."
    )

    def _build_cmd(include_schema: bool, include_effort: bool) -> list[str]:
        cmd = [exe]
        if supports_output_format:
            cmd.extend(["--output-format", "json"])
        if supports_disable_slash:
            cmd.append("--disable-slash-commands")
        if eff_model and supports_model:
            cmd.extend(["--model", eff_model])
        if include_effort and supports_effort and eff_effort != "default":
            cmd.extend(["--effort", eff_effort])
        if include_schema and supports_json_schema:
            cmd.extend(["--json-schema", str(schema_path)])
        if supports_image_flag:
            cmd.extend(["--image", str(preview_path)])
        cmd.extend(["-p", prompt_arg])
        return cmd

    try:
        started = time.monotonic()
        proc = run_fn(
            _build_cmd(include_schema=supports_json_schema, include_effort=True),
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        wall_s = time.monotonic() - started

        if proc.returncode != 0 and (supports_json_schema or supports_effort):
            combined_err = f"{proc.stderr or ''} {proc.stdout or ''}".lower()
            if any(tok in combined_err for tok in ("json-schema", "schema", "effort", "unknown option", "unexpected argument")):
                started = time.monotonic()
                proc = run_fn(
                    _build_cmd(include_schema=False, include_effort=False),
                    cwd=cwd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_seconds,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                wall_s = time.monotonic() - started

        parsed_usage = parse_agy_output_usage(
            proc.stdout or "",
            requested_model=eff_model,
            wall_seconds=wall_s,
            prompt_chars=len(prompt_arg),
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            _record_cli_metadata_usage(
                project_root=project_root,
                tool="agy",
                asset_id=asset_id,
                parsed_usage=parsed_usage,
                status="failed",
                error=detail[:400],
                usage_callback=usage_callback,
            )
            raise CliMetadataError(
                f"agy CLI metadata failed (exit {proc.returncode}): {detail[:500]}",
                unavailable=_looks_unavailable_error(detail),
            )

        _record_cli_metadata_usage(
            project_root=project_root,
            tool="agy",
            asset_id=asset_id,
            parsed_usage=parsed_usage,
            status="succeeded",
            usage_callback=usage_callback,
        )
        return _extract_metadata_json_string(proc.stdout or "")
    finally:
        for temp_file in (brief_path, schema_path):
            try:
                temp_file.unlink(missing_ok=True)
            except OSError:
                pass
        if cleanup_preview:
            try:
                preview_path.unlink(missing_ok=True)
            except OSError:
                pass


def open_metadata_chain_dialog(
    parent,
    root: Path,
    *,
    on_saved: Callable[[dict[str, Any]], None] | None = None,
    on_models_scanned: Callable[[dict[str, Any]], None] | None = None,
) -> Any:
    """Open a reusable Tkinter dialog to reorder/toggle Metadata providers, pick CLI models, and scan for new models."""
    import tkinter as tk
    from tkinter import ttk

    cfg = load_metadata_chain_config(root)
    models_state = load_cli_models_state(root)
    order: list[str] = list(cfg["order"])
    enabled: set[str] = set(cfg["enabled"])

    dialog = tk.Toplevel(parent)
    dialog.title("Metadata 顺序与 CLI 设置")
    dialog.geometry("690x520")
    dialog.minsize(610, 470)
    dialog.transient(parent)
    dialog.grab_set()
    dialog.bind("<Escape>", lambda _e: dialog.destroy())

    panel = ttk.Frame(dialog, padding=14)
    panel.pack(fill="both", expand=True)

    ttk.Label(
        panel,
        text="调整 Metadata 生成回退顺序（图/视通用，按从上到下依次尝试，成功即止）",
        font=("Segoe UI Semibold", 10),
    ).pack(anchor="w", pady=(0, 4))
    preview_var = tk.StringVar()
    ttk.Label(panel, textvariable=preview_var, foreground="#194f70", wraplength=580).pack(anchor="w", pady=(0, 8))

    body = ttk.Frame(panel)
    body.pack(fill="both", expand=True, pady=(0, 8))

    tree = ttk.Treeview(
        body,
        show="headings",
        selectmode="browse",
        columns=("pri", "en", "name"),
        height=6,
    )
    tree.heading("pri", text="顺序")
    tree.heading("en", text="启用")
    tree.heading("name", text="Metadata 引擎")
    tree.column("pri", width=46, anchor="center", stretch=False)
    tree.column("en", width=48, anchor="center", stretch=False)
    tree.column("name", width=360, anchor="w", stretch=True)
    tree.pack(side="left", fill="both", expand=True)

    btn_col = ttk.Frame(body)
    btn_col.pack(side="right", fill="y", padx=(8, 0))

    def _refresh(select_id: str | None = None):
        for iid in tree.get_children():
            tree.delete(iid)
        active = [step for step in order if step in enabled]
        for idx, step in enumerate(order, start=1):
            spec = METADATA_STEP_SPECS[step]
            mark = "☑" if step in enabled else "☐"
            tree.insert("", "end", iid=step, values=(str(idx), mark, spec["label_zh"]))
        if select_id and tree.exists(select_id):
            tree.selection_set(select_id)
            tree.focus(select_id)
        if active:
            preview_var.set("当前生效顺序：" + format_metadata_chain_short(active))
        else:
            preview_var.set("⚠ 至少需要启用 1 个 Metadata 引擎。")

    def _selected_id() -> str | None:
        sel = tree.selection()
        return sel[0] if sel else None

    def _move(delta: int):
        sid = _selected_id()
        if not sid or sid not in order:
            return
        idx = order.index(sid)
        new_idx = idx + delta
        if not 0 <= new_idx < len(order):
            return
        order[idx], order[new_idx] = order[new_idx], order[idx]
        _refresh(select_id=sid)

    def _toggle(sid: str | None = None):
        target = sid or _selected_id()
        if not target or target not in order:
            return
        if target in enabled:
            enabled.remove(target)
        else:
            enabled.add(target)
        _refresh(select_id=target)

    def _on_tree_click(event):
        row_id = tree.identify_row(event.y)
        col = tree.identify_column(event.x)
        if row_id and col == "#2":
            _toggle(row_id)

    def _apply_preset(new_order: Sequence[str], new_enabled: Sequence[str]):
        order.clear()
        for item in new_order:
            if item in METADATA_STEP_SPECS and item not in order:
                order.append(item)
        for item in DEFAULT_METADATA_CHAIN_ORDER:
            if item not in order:
                order.append(item)
        enabled.clear()
        enabled.update(item for item in new_enabled if item in METADATA_STEP_SPECS)
        _refresh(select_id=order[0])

    tree.bind("<ButtonRelease-1>", _on_tree_click)
    tree.bind("<Double-1>", lambda _e: _toggle())
    tree.bind("<space>", lambda _e: _toggle())

    ttk.Button(btn_col, text="上移 ↑", width=11, command=lambda: _move(-1)).pack(fill="x", pady=(0, 5))
    ttk.Button(btn_col, text="下移 ↓", width=11, command=lambda: _move(1)).pack(fill="x", pady=(0, 5))
    ttk.Button(btn_col, text="启用 / 禁用", width=11, command=_toggle).pack(fill="x", pady=(0, 12))
    ttk.Label(btn_col, text="快捷预设:").pack(anchor="w", pady=(0, 4))
    ttk.Button(
        btn_col,
        text="Codex→AGY→NIM",
        command=lambda: _apply_preset(
            ("codex_cli", "agy_cli", "nim", "vertex_flash", "vertex_hydrogen"),
            ("codex_cli", "agy_cli", "nim"),
        ),
    ).pack(fill="x", pady=(0, 4))
    ttk.Button(
        btn_col,
        text="AGY→Codex→NIM",
        command=lambda: _apply_preset(
            ("agy_cli", "codex_cli", "nim", "vertex_flash", "vertex_hydrogen"),
            ("agy_cli", "codex_cli", "nim"),
        ),
    ).pack(fill="x", pady=(0, 4))
    ttk.Button(
        btn_col,
        text="NIM→Vertex",
        command=lambda: _apply_preset(
            ("nim", "vertex_hydrogen", "vertex_flash", "codex_cli", "agy_cli"),
            ("nim", "vertex_hydrogen", "vertex_flash"),
        ),
    ).pack(fill="x")

    cli_box = ttk.LabelFrame(panel, text="CLI Metadata 思考深度与模型选择（下拉可选已扫描模型，也可手动输入；选 CLI 默认即沿用本机配置）", padding=(10, 8))
    cli_box.pack(fill="x", pady=(0, 8))

    state_holder: dict[str, Any] = {"state": models_state, "codex_map": {}, "agy_map": {}, "scanning": False}
    codex_model_var = tk.StringVar()
    codex_effort_var = tk.StringVar(value=cfg["codex_effort"])
    agy_model_var = tk.StringVar()
    agy_effort_var = tk.StringVar(value=cfg["agy_effort"])
    scan_info_var = tk.StringVar()

    r_scan = ttk.Frame(cli_box)
    r_scan.pack(fill="x", pady=(0, 6))
    scan_btn = ttk.Button(r_scan, text="扫描/更新 CLI 模型", padding=(8, 2))
    scan_btn.pack(side="left", padx=(0, 8))
    ttk.Label(r_scan, textvariable=scan_info_var, foreground="#194f70", wraplength=480).pack(side="left", fill="x", expand=True)

    r_codex = ttk.Frame(cli_box)
    r_codex.pack(fill="x", pady=(0, 5))
    ttk.Label(r_codex, text="Codex CLI Effort:", width=16).pack(side="left")
    codex_effort_cb = ttk.Combobox(
        r_codex, textvariable=codex_effort_var, values=VALID_CLI_EFFORTS, width=9, state="readonly"
    )
    codex_effort_cb.pack(side="left", padx=(0, 10))
    ttk.Label(r_codex, text="模型:").pack(side="left", padx=(0, 5))
    codex_model_cb = ttk.Combobox(r_codex, textvariable=codex_model_var)
    codex_model_cb.pack(side="left", fill="x", expand=True)

    r_agy = ttk.Frame(cli_box)
    r_agy.pack(fill="x")
    ttk.Label(r_agy, text="AGY CLI Effort:", width=16).pack(side="left")
    agy_effort_cb = ttk.Combobox(
        r_agy, textvariable=agy_effort_var, values=VALID_CLI_EFFORTS, width=9, state="readonly"
    )
    agy_effort_cb.pack(side="left", padx=(0, 10))
    ttk.Label(r_agy, text="模型:").pack(side="left", padx=(0, 5))
    agy_model_cb = ttk.Combobox(r_agy, textvariable=agy_model_var)
    agy_model_cb.pack(side="left", fill="x", expand=True)

    def _sync_effort_options(*_args):
        st = state_holder["state"]
        c_id = resolve_cli_model_value(codex_model_var.get(), state_holder["codex_map"])
        a_id = resolve_cli_model_value(agy_model_var.get(), state_holder["agy_map"])
        c_effs = get_cli_effort_choices(st, "codex", c_id)
        a_effs = get_cli_effort_choices(st, "agy", a_id)
        codex_effort_cb.configure(values=c_effs)
        agy_effort_cb.configure(values=a_effs)
        if codex_effort_var.get() not in c_effs:
            codex_effort_var.set("low" if "low" in c_effs else "default")
        if agy_effort_var.get() not in a_effs:
            agy_effort_var.set(DEFAULT_AGY_EFFORT if DEFAULT_AGY_EFFORT in a_effs else "default")

    def _populate_cli_model_pickers(st: dict[str, Any], *, target_codex: str | None = None, target_agy: str | None = None):
        state_holder["state"] = st
        cur_codex = (
            target_codex
            if target_codex is not None
            else resolve_cli_model_value(codex_model_var.get(), state_holder["codex_map"])
        )
        cur_agy = (
            target_agy
            if target_agy is not None
            else resolve_cli_model_value(agy_model_var.get(), state_holder["agy_map"])
        )
        c_choices = get_cli_model_choices(st, "codex", include_default=True, extra_model=cur_codex)
        a_choices = get_cli_model_choices(st, "agy", include_default=True, extra_model=cur_agy)
        state_holder["codex_map"] = dict(c_choices)
        state_holder["agy_map"] = dict(a_choices)
        codex_model_cb.configure(values=tuple(label for label, _ in c_choices))
        agy_model_cb.configure(values=tuple(label for label, _ in a_choices))
        codex_model_var.set(label_for_cli_model_id(c_choices, cur_codex))
        agy_model_var.set(label_for_cli_model_id(a_choices, cur_agy))
        _sync_effort_options()
        scanned_at = str(st.get("scanned_at") or "").strip()
        a_cnt = len(((st.get("tools") or {}).get("agy") or {}).get("models") or ())
        c_cnt = len(((st.get("tools") or {}).get("codex") or {}).get("models") or ())
        if scanned_at:
            scan_info_var.set(f"已加载：AGY {a_cnt} 个 · Codex {c_cnt} 个（上次扫描：{scanned_at[:19].replace('T', ' ')}）")
        else:
            scan_info_var.set(f"当前：AGY {a_cnt} 个 · Codex {c_cnt} 个（点击左侧按钮扫描最新模型）")

    codex_model_cb.bind("<<ComboboxSelected>>", _sync_effort_options)
    agy_model_cb.bind("<<ComboboxSelected>>", _sync_effort_options)
    _populate_cli_model_pickers(models_state, target_codex=cfg["codex_model"], target_agy=cfg["agy_model"])

    def _run_model_scan():
        if state_holder["scanning"]:
            return
        state_holder["scanning"] = True
        scan_btn.state(["disabled"])
        scan_info_var.set("正在扫描 codex CLI 与 agy CLI 可用模型，请稍候…")

        def _worker():
            try:
                res = scan_all_cli_models(root)
            except Exception as exc:
                err_msg = str(exc)

                def _on_err():
                    state_holder["scanning"] = False
                    if dialog.winfo_exists():
                        scan_btn.state(["!disabled"])
                        scan_info_var.set(f"扫描失败：{err_msg}")

                dialog.after(0, _on_err)
                return

            def _on_ok():
                state_holder["scanning"] = False
                if on_models_scanned is not None:
                    on_models_scanned(res)
                if not dialog.winfo_exists():
                    return
                scan_btn.state(["!disabled"])
                _populate_cli_model_pickers(res["state"])
                msg = res["summary_text"]
                if res.get("warnings"):
                    msg += "  |  " + "；".join(res["warnings"][:1])
                scan_info_var.set(msg)

            dialog.after(0, _on_ok)

        threading.Thread(target=_worker, daemon=True).start()

    scan_btn.configure(command=_run_model_scan)

    status_var = tk.StringVar(
        value=f"提示：AGY CLI 默认已设为 {DEFAULT_AGY_MODEL} ({DEFAULT_AGY_EFFORT})；Codex CLI 默认 low effort（可按需调整）。"
    )
    ttk.Label(panel, textvariable=status_var, foreground="#486073", wraplength=640).pack(anchor="w", pady=(0, 8))

    footer = ttk.Frame(panel)
    footer.pack(fill="x")

    def _save():
        active = [step for step in order if step in enabled]
        if not active:
            status_var.set("⚠ 请至少勾选启用 1 个 Metadata 引擎后再保存。")
            return
        saved = save_metadata_chain_config(
            root,
            {
                "order": order,
                "enabled": active,
                "codex_model": resolve_cli_model_value(codex_model_var.get(), state_holder["codex_map"]),
                "codex_effort": codex_effort_var.get().strip().lower(),
                "agy_model": resolve_cli_model_value(agy_model_var.get(), state_holder["agy_map"]),
                "agy_effort": agy_effort_var.get().strip().lower(),
            },
        )
        if on_saved is not None:
            on_saved(saved)
        dialog.destroy()

    ttk.Button(footer, text="取消", command=dialog.destroy).pack(side="right")
    ttk.Button(footer, text="保存顺序设置", command=_save, style="Start.TButton").pack(side="right", padx=(0, 8))

    _refresh(select_id=order[0])
    return dialog
