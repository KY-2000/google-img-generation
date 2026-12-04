"""Model discovery, diff tracking, and persistent CLI model/thinking preferences for `agy` and `codex` CLIs.

Discovery sources (all read-only, never touching secret credential files such as `auth.json`):
- **Codex CLI**:
  1. Local `~/.codex/models_cache.json` (respecting `$CODEX_HOME`) — official model catalog cached by Codex CLI
     including `slug`, `display_name`, `default_reasoning_level`, `supported_reasoning_levels`, `visibility`, `priority`.
  2. Local `~/.codex/config.toml` — active configured `model` and `model_reasoning_effort`.
  3. Optional `codex models` CLI probe only if `codex --help` advertises a `models` subcommand.
- **AGY CLI (`agy`)**:
  1. Live `agy models` command (tries `--json` / `--output-format json` when advertised in `agy models --help`,
     otherwise parses plain/table terminal output with ANSI stripping).
  2. Local `~/.gemini/antigravity-cli/settings.json` (respecting `$ANTIGRAVITY_GEMINI_DIR`) for active `model`/`effort`.
  3. Graceful local fallback (non-secret plugin catalog + curated seed list) if `agy` is unavailable.

Discovered models and user planner preferences are persisted to `output/stock_manager/cli_models.json`
(gitignored under `output/`).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Sequence
from uuid import uuid4

from .google_trends import now_kl_iso


CLI_MODELS_CATALOG_FILE = Path("output/stock_manager/cli_models.json")

DEFAULT_AGY_MODEL = "gemini-4-neon"
DEFAULT_AGY_EFFORT = "high"
DEFAULT_CODEX_MODEL = ""
DEFAULT_CODEX_PLANNER_EFFORT = "default"
DEFAULT_CODEX_METADATA_EFFORT = "low"

VALID_CLI_EFFORTS: tuple[str, ...] = ("default", "low", "medium", "high", "xhigh", "max", "ultra")
COMMON_AGY_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
COMMON_CODEX_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SLUG_TOKEN_RE = re.compile(
    r"\b("
    r"(?:gemini|claude|gpt|o[134]|orchestrator|qwen|deepseek|llama|mistral|kimi|glm)"
    r"[a-z0-9._-]*(?:-[a-z0-9._]+)*"
    r")\b",
    re.IGNORECASE,
)
_DISPLAY_MODEL_RE = re.compile(
    r"(Orchestrator\s*\([^)]+\)|(?:Gemini|Claude|GPT|Orchestrator)\s+[A-Za-z0-9._-]+(?:\s+[A-Za-z0-9._-]+){0,3}(?:\s*\([^)]+\))?)"
)
_EFFORT_WORD_RE = re.compile(r"\b(low|medium|high|xhigh|max|ultra)\b", re.IGNORECASE)
_TOML_STRING_RE = re.compile(r'^\s*([A-Za-z0-9_.-]+)\s*=\s*["\']([^"\']+)["\']')
_TIER_SUFFIX_RE = re.compile(r"-(?:xhigh|high|medium|low|max|tiered|extra-low|worker-agy)$", re.IGNORECASE)

AGY_SEED_MODELS: tuple[dict[str, Any], ...] = (
    {
        "id": "gemini-4-neon",
        "display_name": "Gemini 4 Neon",
        "efforts": ["low", "medium", "high", "xhigh"],
        "default_effort": "high",
        "source": "builtin",
    },
    {
        "id": "gemini-4-carbon",
        "display_name": "Gemini 4 Carbon",
        "efforts": ["low", "medium", "high"],
        "default_effort": "high",
        "source": "builtin",
    },
    {
        "id": "gemini-4-hydrogen",
        "display_name": "Gemini 4 Hydrogen",
        "efforts": ["low", "medium", "high", "xhigh"],
        "default_effort": "medium",
        "source": "builtin",
    },
    {
        "id": "gemini-4-argon",
        "display_name": "Gemini 4 Argon",
        "efforts": ["low", "medium", "high"],
        "default_effort": "medium",
        "source": "builtin",
    },
    {
        "id": "gemini-4-helix",
        "display_name": "Gemini 4 Helix",
        "efforts": ["low", "medium", "high"],
        "default_effort": "medium",
        "source": "builtin",
    },
    {
        "id": "gemini-3.8-flash",
        "display_name": "Gemini 3.8 Flash",
        "efforts": ["low", "medium", "high"],
        "default_effort": "medium",
        "source": "builtin",
    },
    {
        "id": "claude-opus-5-5",
        "display_name": "Claude Opus 5.5",
        "efforts": ["low", "medium", "high", "max"],
        "default_effort": "high",
        "source": "builtin",
    },
    {
        "id": "claude-sonnet-5-5",
        "display_name": "Claude Sonnet 5.5",
        "efforts": ["low", "medium", "high", "max"],
        "default_effort": "medium",
        "source": "builtin",
    },
    {
        "id": "orchestrator-neon",
        "display_name": "Orchestrator (Neon)",
        "efforts": [],
        "default_effort": "",
        "source": "builtin",
    },
    {
        "id": "orchestrator-carbon",
        "display_name": "Orchestrator (Carbon)",
        "efforts": [],
        "default_effort": "",
        "source": "builtin",
    },
)

CODEX_SEED_MODELS: tuple[dict[str, Any], ...] = (
    {
        "id": "gpt-6.2-sol",
        "display_name": "GPT-6.2-Sol",
        "efforts": ["low", "medium", "high", "xhigh", "max", "ultra"],
        "default_effort": "medium",
        "source": "builtin",
    },
)


def strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text or "")


def normalize_cli_effort(raw: Any, *, default: str = "default") -> str:
    val = str(raw or "").strip().lower()
    if val in VALID_CLI_EFFORTS:
        return val
    return default if default in VALID_CLI_EFFORTS else "default"


def _normalize_effort_list(raw_efforts: Any, *, fallback: Sequence[str] = ()) -> list[str]:
    out: list[str] = []
    if isinstance(raw_efforts, (list, tuple)):
        for item in raw_efforts:
            if isinstance(item, dict):
                val = str(item.get("effort") or item.get("id") or item.get("name") or "").strip().lower()
            else:
                val = str(item or "").strip().lower()
            if val in VALID_CLI_EFFORTS and val != "default" and val not in out:
                out.append(val)
    if not out and fallback:
        out = [e for e in fallback if e in VALID_CLI_EFFORTS and e != "default"]
    return out


def _normalize_model_entry(raw: dict[str, Any], *, default_source: str = "unknown") -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    model_id = str(
        raw.get("id")
        or raw.get("slug")
        or raw.get("model")
        or raw.get("model_id")
        or raw.get("modelId")
        or raw.get("name")
        or ""
    ).strip()
    if not model_id:
        return None
    display_name = str(
        raw.get("display_name")
        or raw.get("displayName")
        or raw.get("label")
        or raw.get("title")
        or model_id
    ).strip() or model_id
    efforts = _normalize_effort_list(
        raw.get("efforts")
        or raw.get("supported_reasoning_levels")
        or raw.get("supported_efforts")
        or raw.get("thinking_levels")
    )
    default_effort = str(
        raw.get("default_effort") or raw.get("default_reasoning_level") or ""
    ).strip().lower()
    if default_effort not in VALID_CLI_EFFORTS or default_effort == "default":
        default_effort = ""
    return {
        "id": model_id,
        "display_name": display_name,
        "description": str(raw.get("description") or "").strip()[:160],
        "efforts": efforts,
        "default_effort": default_effort,
        "is_active": bool(raw.get("is_active", False)),
        "is_new": bool(raw.get("is_new", False)),
        "source": str(raw.get("source") or default_source).strip() or default_source,
    }


def _dedupe_models(models: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for entry in models:
        norm = _normalize_model_entry(entry)
        if norm is None:
            continue
        key = norm["id"].casefold()
        if key not in by_key:
            by_key[key] = norm
            order.append(key)
        else:
            existing = by_key[key]
            if existing["display_name"] == existing["id"] and norm["display_name"] != norm["id"]:
                existing["display_name"] = norm["display_name"]
            if not existing["description"] and norm["description"]:
                existing["description"] = norm["description"]
            if norm["efforts"] and len(norm["efforts"]) > len(existing["efforts"]):
                existing["efforts"] = norm["efforts"]
            if not existing["default_effort"] and norm["default_effort"]:
                existing["default_effort"] = norm["default_effort"]
            if norm["is_active"]:
                existing["is_active"] = True
            if norm["is_new"]:
                existing["is_new"] = True
    return [by_key[k] for k in order]


def _resolve_codex_home(codex_home: Path | None = None) -> Path:
    if codex_home is not None:
        return Path(codex_home)
    env_home = os.environ.get("CODEX_HOME", "").strip()
    if env_home:
        return Path(env_home)
    return Path.home() / ".codex"


def _resolve_gemini_base(gemini_dir: Path | None = None) -> Path:
    if gemini_dir is not None:
        return Path(gemini_dir)
    env_dir = os.environ.get("ANTIGRAVITY_GEMINI_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".gemini"


def read_codex_cli_config(codex_home: Path | None = None) -> dict[str, str]:
    """Read active non-secret `model` and `model_reasoning_effort` from `~/.codex/config.toml`."""
    cfg_path = _resolve_codex_home(codex_home) / "config.toml"
    out = {"model": "", "effort": "", "config_path": str(cfg_path)}
    if not cfg_path.is_file():
        return out
    try:
        for raw_line in cfg_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("["):
                # Stop at first section header; top-level model & effort live before sections.
                break
            m = _TOML_STRING_RE.match(stripped)
            if not m:
                continue
            key, val = m.group(1).strip().lower(), m.group(2).strip()
            if key == "model" and not out["model"]:
                out["model"] = val
            elif key == "model_reasoning_effort" and not out["effort"]:
                out["effort"] = val.lower()
    except OSError:
        pass
    return out


def read_agy_cli_settings(gemini_dir: Path | None = None) -> dict[str, str]:
    """Read non-secret active `model` and `effort` from `~/.gemini/antigravity-cli/settings.json`."""
    settings_path = _resolve_gemini_base(gemini_dir) / "antigravity-cli" / "settings.json"
    out = {"model": "", "effort": "", "settings_path": str(settings_path)}
    if not settings_path.is_file():
        return out
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    raw_model = data.get("model") or data.get("defaultModel") or ""
    if isinstance(raw_model, str):
        out["model"] = raw_model.strip()
    raw_effort = data.get("effort") or data.get("thinkingLevel") or ""
    if isinstance(raw_effort, str):
        out["effort"] = raw_effort.strip().lower()
    return out


def parse_codex_models_cache(
    data: Any,
    *,
    active_model: str = "",
) -> tuple[list[dict[str, Any]], str]:
    """Parse Codex `~/.codex/models_cache.json` payload into normalized model entries."""
    if not isinstance(data, dict):
        return [], ""
    fetched_at = str(data.get("fetched_at") or "").strip()
    raw_models = data.get("models")
    if not isinstance(raw_models, list):
        return [], fetched_at

    active_key = active_model.strip().casefold()
    ranked: list[tuple[int, str, dict[str, Any]]] = []
    for idx, entry in enumerate(raw_models):
        if not isinstance(entry, dict):
            continue
        slug = str(entry.get("slug") or entry.get("id") or "").strip()
        if not slug:
            continue
        visibility = str(entry.get("visibility") or "list").strip().lower()
        is_active = bool(active_key and slug.casefold() == active_key)
        if visibility and visibility not in {"list", "public", "visible", "default"} and not is_active:
            continue
        try:
            priority = int(entry.get("priority")) if entry.get("priority") is not None else (1000 + idx)
        except (TypeError, ValueError):
            priority = 1000 + idx
        efforts = _normalize_effort_list(
            entry.get("supported_reasoning_levels"),
            fallback=COMMON_CODEX_EFFORTS,
        )
        norm = _normalize_model_entry(
            {
                "id": slug,
                "display_name": str(entry.get("display_name") or slug).strip(),
                "description": str(entry.get("description") or "").strip(),
                "efforts": efforts,
                "default_effort": str(entry.get("default_reasoning_level") or "").strip().lower(),
                "is_active": is_active,
                "source": "codex_models_cache",
            },
            default_source="codex_models_cache",
        )
        if norm is not None:
            ranked.append((priority, slug.casefold(), norm))

    ranked.sort(key=lambda row: (row[0], row[1]))
    models = [row[2] for row in ranked]
    if active_model and not any(m["id"].casefold() == active_key for m in models):
        models.insert(
            0,
            {
                "id": active_model,
                "display_name": active_model,
                "description": "Configured in ~/.codex/config.toml",
                "efforts": list(COMMON_CODEX_EFFORTS),
                "default_effort": "",
                "is_active": True,
                "is_new": False,
                "source": "codex_config",
            },
        )
    return _dedupe_models(models), fetched_at


def _normalize_display_to_agy_slug(display: str) -> str:
    """Convert display names like `Gemini 4 Neon` or `Orchestrator (Neon)` to a clean slug when no raw slug exists."""
    cleaned = re.sub(r"\s*\((?:default|current|active|recommended)\)\s*", "", display, flags=re.IGNORECASE).strip()
    orch = re.fullmatch(r"Orchestrator\s*\(\s*([^)]+?)\s*\)", cleaned, flags=re.IGNORECASE)
    if orch:
        inner = re.sub(r"[^a-z0-9.-]+", "-", orch.group(1).strip().lower()).strip("-")
        return f"orchestrator-{inner}" if inner else cleaned
    # Remove trailing tier annotation like "(High)" only if we keep base slug; preserve otherwise if explicit
    cleaned_no_tier = re.sub(r"\s*\((?:low|medium|high|xhigh|max)\)\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    slug = re.sub(r"[^a-z0-9.-]+", "-", cleaned_no_tier.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    return slug or display.strip()


def parse_agy_models_output(raw_output: str, *, active_model: str = "") -> list[dict[str, Any]]:
    """Parse `agy models` stdout across JSON, table, and bulleted terminal formats."""
    cleaned = strip_ansi(raw_output or "").strip()
    if not cleaned:
        return []

    active_key = active_model.strip().casefold()

    # 1. Try structured JSON (direct array or object with `models`/`items`/`data`)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        parsed = None

    if parsed is not None:
        raw_list: list[Any] = []
        if isinstance(parsed, list):
            raw_list = parsed
        elif isinstance(parsed, dict):
            for key in ("models", "items", "data", "available_models", "availableModels"):
                val = parsed.get(key)
                if isinstance(val, list):
                    raw_list = val
                    break
        out: list[dict[str, Any]] = []
        for entry in raw_list:
            if isinstance(entry, str) and entry.strip():
                mid = entry.strip()
                out.append(
                    {
                        "id": mid,
                        "display_name": mid,
                        "efforts": list(COMMON_AGY_EFFORTS),
                        "default_effort": "",
                        "is_active": bool(active_key and mid.casefold() == active_key),
                        "source": "agy_cli",
                    }
                )
            elif isinstance(entry, dict):
                norm = _normalize_model_entry(entry, default_source="agy_cli")
                if norm is not None:
                    if entry.get("default") or entry.get("current") or entry.get("active") or (
                        active_key and norm["id"].casefold() == active_key
                    ):
                        norm["is_active"] = True
                    if not norm["efforts"] and not norm["id"].lower().startswith("orchestrator"):
                        norm["efforts"] = list(COMMON_AGY_EFFORTS)
                    out.append(norm)
        if out:
            return _dedupe_models(out)

    # 2. Parse human-readable lines / tables / bullet lists
    found: list[dict[str, Any]] = []
    skip_prefixes = (
        "available models",
        "models:",
        "usage:",
        "tip:",
        "note:",
        "run ",
        "use ",
        "id ",
        "model ",
        "name ",
        "slug ",
    )
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if set(line) <= set("-=_|+│─┌┐└┘├┤┬┴┼ "):
            continue
        lower = line.lower()
        if any(lower.startswith(prefix) for prefix in skip_prefixes):
            # Still inspect if a real slug appears after a colon (e.g. "Default model: gemini-4-neon")
            if ":" not in line or not _SLUG_TOKEN_RE.search(line.split(":", 1)[1]):
                continue
        if re.match(r"^(?:id|slug|model|name)\s{2,}(?:display|name|label|effort|thinking|tier|status)", lower):
            continue

        is_marked_active = bool(
            re.match(r"^[*✓✔●▶>]", line)
            or re.search(r"\((?:default|current|active)\)|\[(?:default|current|active)\]", line, re.IGNORECASE)
        )
        efforts_found = list(dict.fromkeys(m.group(1).lower() for m in _EFFORT_WORD_RE.finditer(line)))

        slug_match = _SLUG_TOKEN_RE.search(line)
        display_match = _DISPLAY_MODEL_RE.search(line)
        model_id = ""
        display_name = ""

        if slug_match:
            candidate = slug_match.group(1).strip(".,;:()[]{}")
            # Reject single generic words like "gemini" or "claude" or "gpt" without version/variant
            if "-" in candidate or "." in candidate or re.search(r"\d", candidate):
                model_id = candidate
        if display_match:
            display_name = display_match.group(1).strip()

        if not model_id and display_name:
            model_id = _normalize_display_to_agy_slug(display_name)
        if not model_id:
            continue

        if not display_name:
            # Try grabbing text from second table column if separated by 2+ spaces or `|`
            parts = [p.strip() for p in re.split(r"\s{2,}|\s*\|\s*|\s+·\s+", re.sub(r"^[*✓✔●▶>\-\s]+", "", line)) if p.strip()]
            for part in parts:
                if part.casefold() != model_id.casefold() and not re.fullmatch(
                    r"(?:default|current|active|available|low|medium|high|xhigh|max|[\s,/|]+)+",
                    part,
                    re.IGNORECASE,
                ):
                    display_name = part
                    break
        if not display_name:
            display_name = model_id

        found.append(
            {
                "id": model_id,
                "display_name": display_name,
                "efforts": efforts_found if len(efforts_found) >= 2 else (
                    [] if model_id.lower().startswith("orchestrator") else list(COMMON_AGY_EFFORTS)
                ),
                "default_effort": "",
                "is_active": is_marked_active or bool(active_key and model_id.casefold() == active_key),
                "source": "agy_cli",
            }
        )

    return _dedupe_models(found)


def _load_agy_plugin_catalog_fallback(gemini_dir: Path | None = None) -> list[dict[str, Any]]:
    """Optional non-secret local fallback from installed usage-monitor `pricing-catalog.json`."""
    catalog_path = _resolve_gemini_base(gemini_dir) / "config" / "plugins" / "usage-monitor" / "pricing-catalog.json"
    if not catalog_path.is_file():
        return []
    try:
        data = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return []
    pricing = data.get("pricing") if isinstance(data, dict) else None
    if not isinstance(pricing, dict):
        return []
    seen_base: set[str] = set()
    models: list[dict[str, Any]] = []
    for raw_key, meta in pricing.items():
        if not isinstance(raw_key, str) or not isinstance(meta, dict):
            continue
        key = raw_key.strip().lower()
        if not key or "image" in key or "worker" in key or "trial" in key or "disabled" in key:
            continue
        family = str(meta.get("family") or "").strip().lower()
        if family not in {"gemini", "claude"}:
            continue
        base = _TIER_SUFFIX_RE.sub("", key)
        if not base or base in seen_base:
            continue
        # Only include current flagship/active families (Gemini 3.8+/4, Claude 5+, Orchestrators)
        if not (
            base.startswith("gemini-4-")
            or base.startswith("gemini-3.8-")
            or base.startswith("claude-opus-5")
            or base.startswith("claude-sonnet-5")
            or base.startswith("orchestrator-")
        ):
            continue
        seen_base.add(base)
        models.append(
            {
                "id": base,
                "display_name": base,
                "efforts": [] if base.startswith("orchestrator-") else list(COMMON_AGY_EFFORTS),
                "default_effort": "high" if base == DEFAULT_AGY_MODEL else "",
                "is_active": False,
                "source": "local_catalog_fallback",
            }
        )
    return _dedupe_models(models)


def scan_codex_cli_models(
    *,
    codex_home: Path | None = None,
    executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    probe_cli: bool = True,
) -> dict[str, Any]:
    """Scan available Codex CLI models from `~/.codex/models_cache.json`, `config.toml`, and optional CLI probe."""
    cfg = read_codex_cli_config(codex_home)
    active_model = cfg["model"]
    active_effort = cfg["effort"]

    models: list[dict[str, Any]] = []
    source = "builtin_seed"
    fetched_at = ""
    warning = ""

    cache_path = _resolve_codex_home(codex_home) / "models_cache.json"
    if cache_path.is_file():
        try:
            cache_data = json.loads(cache_path.read_text(encoding="utf-8-sig"))
            models, fetched_at = parse_codex_models_cache(cache_data, active_model=active_model)
            if models:
                source = "codex_models_cache"
        except (OSError, UnicodeError, ValueError) as exc:
            warning = f"读取 models_cache.json 失败：{exc}"

    # Optional future-proof CLI probe if `codex --help` advertises a `models` subcommand
    if probe_cli and not models:
        from .queue_planner import discover_cli_executable, inspect_cli_help

        exe = executable or discover_cli_executable("codex")
        if exe:
            top_help = inspect_cli_help(exe, ("--help",), run_fn=run_fn)
            if re.search(r"^\s*models\b", top_help, flags=re.MULTILINE):
                try:
                    proc = run_fn(
                        [exe, "models"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=20,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if proc.returncode == 0:
                        cli_models = parse_agy_models_output(proc.stdout or "", active_model=active_model)
                        if cli_models:
                            for m in cli_models:
                                m["source"] = "codex_cli"
                            models = cli_models
                            source = "codex_cli"
                except Exception as exc:
                    warning = f"codex models 调用失败：{exc}"

    if not models:
        fallback_entries = [dict(m) for m in CODEX_SEED_MODELS]
        if active_model and not any(m["id"].casefold() == active_model.casefold() for m in fallback_entries):
            fallback_entries.insert(
                0,
                {
                    "id": active_model,
                    "display_name": active_model,
                    "efforts": list(COMMON_CODEX_EFFORTS),
                    "default_effort": active_effort,
                    "is_active": True,
                    "source": "codex_config",
                },
            )
        models = _dedupe_models(fallback_entries)
        if not warning:
            warning = "未找到 ~/.codex/models_cache.json，已回退显示 config.toml / 内置模型。"

    return {
        "tool": "codex",
        "models": models,
        "active_model": active_model,
        "active_effort": active_effort,
        "source": source,
        "cache_fetched_at": fetched_at,
        "warning": warning,
    }


def scan_agy_cli_models(
    *,
    gemini_dir: Path | None = None,
    executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    probe_cli: bool = True,
) -> dict[str, Any]:
    """Scan available Antigravity CLI (`agy`) models via `agy models` with safe local fallback."""
    settings = read_agy_cli_settings(gemini_dir)
    active_model = settings["model"]
    active_effort = settings["effort"]

    models: list[dict[str, Any]] = []
    source = "builtin_seed"
    warning = ""

    if probe_cli:
        from .queue_planner import discover_cli_executable, inspect_cli_help

        exe = executable or discover_cli_executable("agy")
        if exe:
            models_help = inspect_cli_help(exe, ("models", "--help"), run_fn=run_fn)
            candidate_cmds: list[list[str]] = []
            if "--json" in models_help:
                candidate_cmds.append([exe, "models", "--json"])
            elif "--output-format" in models_help:
                candidate_cmds.append([exe, "models", "--output-format", "json"])
            candidate_cmds.append([exe, "models"])

            last_err = ""
            for cmd in candidate_cmds:
                try:
                    proc = run_fn(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=25,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    combined = proc.stdout or ""
                    if proc.returncode == 0 and combined.strip():
                        parsed = parse_agy_models_output(combined, active_model=active_model)
                        if parsed:
                            models = parsed
                            source = "agy_cli"
                            break
                    last_err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:220]
                except Exception as exc:
                    last_err = str(exc)[:220]
            if not models and last_err:
                warning = f"`agy models` 未返回可解析列表，已使用本地目录回退（{last_err}）"
        else:
            warning = "PATH 中未找到 `agy` 可执行文件，已使用内置模型目录。"

    if not models:
        merged_fallback = [dict(m) for m in AGY_SEED_MODELS]
        merged_fallback.extend(_load_agy_plugin_catalog_fallback(gemini_dir))
        models = _dedupe_models(merged_fallback)
        if active_model:
            for item in models:
                if item["id"].casefold() == active_model.casefold():
                    item["is_active"] = True

    # Keep default `gemini-4-neon` selectable even if an older offline fallback omitted it
    if not any(m["id"].casefold() == DEFAULT_AGY_MODEL for m in models) and source != "agy_cli":
        models.insert(0, dict(AGY_SEED_MODELS[0]))

    return {
        "tool": "agy",
        "models": models,
        "active_model": active_model,
        "active_effort": active_effort,
        "source": source,
        "warning": warning,
    }


def default_planner_cli_prefs() -> dict[str, str]:
    return {
        "agy_model": DEFAULT_AGY_MODEL,
        "agy_effort": DEFAULT_AGY_EFFORT,
        "codex_model": DEFAULT_CODEX_MODEL,
        "codex_effort": DEFAULT_CODEX_PLANNER_EFFORT,
    }


def normalize_planner_cli_prefs(raw: dict[str, Any] | None) -> dict[str, str]:
    base = default_planner_cli_prefs()
    if not isinstance(raw, dict):
        return base
    agy_model = str(raw.get("agy_model") if raw.get("agy_model") is not None else base["agy_model"]).strip()
    agy_effort = normalize_cli_effort(raw.get("agy_effort"), default=base["agy_effort"])
    codex_model = str(raw.get("codex_model") or "").strip()
    codex_effort = normalize_cli_effort(raw.get("codex_effort"), default=base["codex_effort"])
    return {
        "agy_model": agy_model,
        "agy_effort": agy_effort,
        "codex_model": codex_model,
        "codex_effort": codex_effort,
    }


def _default_tool_state(tool: str) -> dict[str, Any]:
    seeds = AGY_SEED_MODELS if tool == "agy" else CODEX_SEED_MODELS
    models = _dedupe_models([dict(m) for m in seeds])
    return {
        "models": models,
        "known_ids": [m["id"] for m in models],
        "new_ids": [],
        "removed_ids": [],
        "active_model": "",
        "active_effort": "",
        "source": "builtin_seed",
        "warning": "",
    }


def load_cli_models_state(
    root: Path,
    *,
    passive_codex_cache: bool = True,
    codex_home: Path | None = None,
    gemini_dir: Path | None = None,
) -> dict[str, Any]:
    """Load persisted CLI model catalog & planner prefs (instant, zero subprocess)."""
    path = root / CLI_MODELS_CATALOG_FILE
    data: dict[str, Any] | None = None
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, UnicodeError, ValueError):
            data = None

    if data is None:
        agy_state = _default_tool_state("agy")
        agy_settings = read_agy_cli_settings(gemini_dir)
        agy_state["active_model"] = agy_settings["model"]
        agy_state["active_effort"] = agy_settings["effort"]

        if passive_codex_cache:
            codex_scan = scan_codex_cli_models(codex_home=codex_home, probe_cli=False)
            codex_state = {
                "models": codex_scan["models"],
                "known_ids": [m["id"] for m in codex_scan["models"]],
                "new_ids": [],
                "removed_ids": [],
                "active_model": codex_scan["active_model"],
                "active_effort": codex_scan["active_effort"],
                "source": codex_scan["source"],
                "warning": "",
            }
        else:
            codex_state = _default_tool_state("codex")

        return {
            "schema_version": 1,
            "scanned_at": "",
            "tools": {"agy": agy_state, "codex": codex_state},
            "planner_prefs": default_planner_cli_prefs(),
        }

    tools_raw = data.get("tools") if isinstance(data.get("tools"), dict) else {}
    tools_out: dict[str, dict[str, Any]] = {}
    for tool in ("agy", "codex"):
        t_raw = tools_raw.get(tool)
        if not isinstance(t_raw, dict):
            tools_out[tool] = _default_tool_state(tool)
            continue
        models = _dedupe_models(t_raw.get("models") or [])
        if not models:
            models = _default_tool_state(tool)["models"]
        known_ids = [str(x).strip() for x in (t_raw.get("known_ids") or []) if str(x).strip()]
        if not known_ids:
            known_ids = [m["id"] for m in models]
        new_ids = [str(x).strip() for x in (t_raw.get("new_ids") or []) if str(x).strip()]
        removed_ids = [str(x).strip() for x in (t_raw.get("removed_ids") or []) if str(x).strip()]
        tools_out[tool] = {
            "models": models,
            "known_ids": known_ids,
            "new_ids": new_ids,
            "removed_ids": removed_ids,
            "active_model": str(t_raw.get("active_model") or "").strip(),
            "active_effort": str(t_raw.get("active_effort") or "").strip().lower(),
            "source": str(t_raw.get("source") or "saved").strip(),
            "warning": str(t_raw.get("warning") or "").strip(),
        }

    return {
        "schema_version": 1,
        "scanned_at": str(data.get("scanned_at") or "").strip(),
        "tools": tools_out,
        "planner_prefs": normalize_planner_cli_prefs(data.get("planner_prefs")),
    }


def save_cli_models_state(root: Path, state: dict[str, Any]) -> dict[str, Any]:
    target = root / CLI_MODELS_CATALOG_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + f".{uuid4().hex}.tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(target)
    return state


def save_planner_cli_prefs(root: Path, prefs: dict[str, Any]) -> dict[str, str]:
    state = load_cli_models_state(root)
    merged = {**state.get("planner_prefs", {}), **(prefs or {})}
    state["planner_prefs"] = normalize_planner_cli_prefs(merged)
    save_cli_models_state(root, state)
    return state["planner_prefs"]


def scan_all_cli_models(
    root: Path,
    *,
    codex_home: Path | None = None,
    gemini_dir: Path | None = None,
    agy_executable: str | None = None,
    codex_executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> dict[str, Any]:
    """Scan both `agy` CLI and `codex` CLI for available & newly added models, then persist catalog."""
    prev_file_exists = (root / CLI_MODELS_CATALOG_FILE).is_file()
    prev_state = load_cli_models_state(
        root,
        passive_codex_cache=False,
        codex_home=codex_home,
        gemini_dir=gemini_dir,
    )

    agy_scan = scan_agy_cli_models(gemini_dir=gemini_dir, executable=agy_executable, run_fn=run_fn, probe_cli=True)
    codex_scan = scan_codex_cli_models(codex_home=codex_home, executable=codex_executable, run_fn=run_fn, probe_cli=True)

    scanned_at = now_kl_iso()
    updated_tools: dict[str, dict[str, Any]] = {}
    new_summary_parts: list[str] = []
    total_new = 0

    for tool, scan in (("agy", agy_scan), ("codex", codex_scan)):
        prev_tool = (prev_state.get("tools") or {}).get(tool) or {}
        prev_known = [str(x).strip() for x in (prev_tool.get("known_ids") or []) if str(x).strip()]
        prev_known_lower = {x.casefold() for x in prev_known}

        cur_models = _dedupe_models(scan.get("models") or [])
        cur_ids = [m["id"] for m in cur_models]
        cur_ids_lower = {mid.casefold() for mid in cur_ids}

        # On subsequent scans, diff strictly against previous scan; on first scan, diff against seed baseline.
        new_ids = [mid for mid in cur_ids if mid.casefold() not in prev_known_lower]
        removed_ids = (
            [mid for mid in prev_known if mid.casefold() not in cur_ids_lower]
            if prev_file_exists
            else []
        )
        new_lower = {mid.casefold() for mid in new_ids}
        for model in cur_models:
            model["is_new"] = model["id"].casefold() in new_lower

        total_new += len(new_ids)
        if new_ids:
            new_summary_parts.append(f"{tool} 发现 {len(new_ids)} 个新模型 ({', '.join(new_ids[:4])}{'…' if len(new_ids) > 4 else ''})")

        updated_tools[tool] = {
            "models": cur_models,
            "known_ids": cur_ids,
            "new_ids": new_ids,
            "removed_ids": removed_ids,
            "active_model": scan.get("active_model", ""),
            "active_effort": scan.get("active_effort", ""),
            "source": scan.get("source", ""),
            "warning": scan.get("warning", ""),
        }

    new_state = {
        "schema_version": 1,
        "scanned_at": scanned_at,
        "tools": updated_tools,
        "planner_prefs": normalize_planner_cli_prefs(prev_state.get("planner_prefs")),
    }
    save_cli_models_state(root, new_state)

    agy_cnt = len(updated_tools["agy"]["models"])
    codex_cnt = len(updated_tools["codex"]["models"])
    base_msg = f"模型扫描完成：AGY {agy_cnt} 个 · Codex {codex_cnt} 个"
    if new_summary_parts:
        summary_text = f"{base_msg}  |  🆕 " + "；".join(new_summary_parts)
    else:
        summary_text = f"{base_msg}（暂无新增模型）"

    warnings = [
        f"{tool}: {updated_tools[tool]['warning']}"
        for tool in ("agy", "codex")
        if updated_tools[tool].get("warning")
    ]
    return {
        "state": new_state,
        "scanned_at": scanned_at,
        "total_new": total_new,
        "summary_text": summary_text,
        "warnings": warnings,
    }


def get_cli_model_choices(
    state: dict[str, Any],
    tool: str,
    *,
    include_default: bool = True,
    extra_model: str = "",
) -> list[tuple[str, str]]:
    """Build `(dropdown_label, raw_model_id)` pairs for a CLI tool (`agy` or `codex`)."""
    norm_tool = str(tool or "agy").strip().lower()
    tool_state = ((state or {}).get("tools") or {}).get(norm_tool) or _default_tool_state(norm_tool)
    active_model = str(tool_state.get("active_model") or "").strip()
    choices: list[tuple[str, str]] = []
    seen_ids: set[str] = set()

    if include_default:
        default_label = f"CLI 默认 ({active_model})" if active_model else "CLI 默认"
        choices.append((default_label, ""))
        seen_ids.add("")

    for entry in tool_state.get("models") or ():
        mid = str(entry.get("id") or "").strip()
        if not mid or mid.casefold() in seen_ids:
            continue
        seen_ids.add(mid.casefold())
        disp = str(entry.get("display_name") or mid).strip()
        prefix = "[NEW] " if entry.get("is_new") else ""
        suffix = " (CLI当前)" if entry.get("is_active") else ""
        if disp.casefold() != mid.casefold():
            label = f"{prefix}{mid} · {disp}{suffix}"
        else:
            label = f"{prefix}{mid}{suffix}"
        choices.append((label, mid))

    clean_extra = str(extra_model or "").strip()
    if clean_extra and clean_extra.casefold() not in seen_ids:
        choices.append((clean_extra, clean_extra))

    return choices


def resolve_cli_model_value(raw_value: str, choice_map: dict[str, str]) -> str:
    """Resolve either a dropdown display label or a raw user-typed model ID into the CLI `--model` string."""
    text = str(raw_value or "").strip()
    if not text:
        return ""
    if text in choice_map:
        return choice_map[text]
    if text.startswith("CLI 默认"):
        return ""
    # Strip optional `[NEW] ` prefix and ` · Display` / ` (CLI当前)` suffix if user copied/edited a label
    cleaned = re.sub(r"^\[NEW\]\s*", "", text)
    cleaned = cleaned.split(" · ", 1)[0]
    cleaned = re.sub(r"\s*\(CLI当前\)\s*$", "", cleaned).strip()
    return cleaned


def label_for_cli_model_id(choices: Sequence[tuple[str, str]], model_id: str) -> str:
    target = str(model_id or "").strip()
    for label, mid in choices:
        if mid.casefold() == target.casefold():
            return label
    return target or (choices[0][0] if choices else "")


def get_cli_effort_choices(state: dict[str, Any], tool: str, model_id: str = "") -> tuple[str, ...]:
    """Return available thinking/effort choices for `(tool, model_id)`."""
    norm_tool = str(tool or "agy").strip().lower()
    tool_state = ((state or {}).get("tools") or {}).get(norm_tool) or {}
    target = str(model_id or tool_state.get("active_model") or "").strip().casefold()
    for entry in tool_state.get("models") or ():
        if str(entry.get("id") or "").strip().casefold() == target:
            effs = _normalize_effort_list(entry.get("efforts"))
            if effs:
                return ("default", *effs)
            break
    fallback = COMMON_CODEX_EFFORTS if norm_tool == "codex" else COMMON_AGY_EFFORTS
    return ("default", *fallback)


def format_cli_models_report(scan_result: dict[str, Any]) -> str:
    """Human-readable summary of scanned Codex & AGY models (for CLI output or dialogs)."""
    state = scan_result.get("state") or scan_result
    tools = state.get("tools") or {}
    lines: list[str] = []
    if scan_result.get("summary_text"):
        lines.append(str(scan_result["summary_text"]))
    for tool in ("agy", "codex"):
        info = tools.get(tool) or {}
        models = info.get("models") or []
        active = info.get("active_model") or "default"
        effort = info.get("active_effort") or "default"
        lines.append(
            f"[{tool}] source={info.get('source', 'unknown')} | active={active} (effort={effort}) | count={len(models)}"
        )
        for m in models:
            tag = " [NEW]" if m.get("is_new") else ""
            eff = f" efforts={','.join(m['efforts'])}" if m.get("efforts") else ""
            lines.append(f"  - {m['id']} ({m.get('display_name') or m['id']}){tag}{eff}")
        if info.get("warning"):
            lines.append(f"  ! warning: {info['warning']}")
    return "\n".join(lines)
