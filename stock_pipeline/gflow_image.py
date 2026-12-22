"""Unified Google Flow image generator (Plan A) using the installed gflow CLI.

Single canonical execution path across Desktop GUI, CLI, recovery, and cron:
- Plan A: starts with `nano3 --resolution 2k` (when selected) and automatically
  switches the remaining batch to `nano2` + direct_http 2K upscale on exit 47
  (ModelQuotaReachedError), utilizing both independent daily quota pools.
- Per-profile standing `--project` reuse, `--json` telemetry (`route`, `visibility`,
  `retried`, `project_id`), and pre-submit JSONL audit logging.
- Durable per-profile cooldown & pacing persistence (`gflow_profile_cooldown.json`)
  surviving restarts, with ZERO blocking long sleeps (no sleep(3600)): when no
  profile is immediately ready and fallback is disabled, raises `GFlowCooldownPaused`
  so the run exits cleanly and resumes on the next trigger.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from random import choice, randint
from threading import Lock
from time import monotonic, sleep, time as wall_time
from typing import Callable, Sequence
from uuid import UUID, uuid4

from PIL import Image

from .image_generator import NANO_BANANA_3_MODEL
from .image_qc import inspect_image


GFLOW_NANO3_MODEL = "nano3"
GFLOW_NANO2_MODEL = "nano2"
GFLOW_MODELS = {
    "gemini-3-pro-image": "nano-pro",
    "gemini-nano-banana-2.1": GFLOW_NANO2_MODEL,
    NANO_BANANA_3_MODEL: GFLOW_NANO3_MODEL,
    GFLOW_NANO3_MODEL: GFLOW_NANO3_MODEL,
}
GFLOW_DIRECT_ASPECTS = frozenset({"1:1", "16:9", "9:16", "4:3", "3:4"})
GFLOW_DIRECT_ALL_ASPECT_MODELS = frozenset({GFLOW_NANO2_MODEL})
GFLOW_DIRECT_9_16_MODELS = frozenset({GFLOW_NANO3_MODEL, "nano-pro"})
GFLOW_DIRECT_UPSCALE_SCALES = frozenset({"2k", "4k", "8k"})
GFLOW_RETIRING_MODELS: dict[str, str] = {
    "nano-pro": "2026-12-22",
    "gemini-3-pro-image": "2026-12-22",
}
GFLOW_RESOLUTION = "2K"
GFLOW_MINIMUM_PIXELS = 4_000_000
GFLOW_RETRY_MINUTES = 5
GFLOW_QUOTA_COOLDOWN_MINUTES = 60
GFLOW_RETRIED_PACING_FLOOR_SECONDS = 15 * 60

GFLOW_FALLBACK_PAUSE = "pause"
GFLOW_FALLBACK_VERTEX = "vertex"
GFLOW_FALLBACK_LOCAL = "local"
GFLOW_FALLBACK_MODES = (GFLOW_FALLBACK_PAUSE, GFLOW_FALLBACK_VERTEX, GFLOW_FALLBACK_LOCAL)

GFLOW_LOCAL_FALLBACK_QUANT = "Q8"
GFLOW_LOCAL_FALLBACK_ENCODER = "Q4"
GFLOW_LOCAL_FALLBACK_RESOLUTION = "4K"

GFLOW_DEFAULT_PROFILE = "__default__"
GFLOW_PROFILE_COOLDOWN_FILE = Path("output/stock_manager/gflow_profile_cooldown.json")
GFLOW_PROFILE_PROJECTS_FILE = Path("output/stock_manager/gflow_profile_projects.json")
GFLOW_SUBMIT_AUDIT_FILE = Path("output/stock_manager/gflow_submit_audit.jsonl")

GFLOW_VISIBILITY_AUTO = "auto"
GFLOW_VISIBILITY_HEADED = "headed"
GFLOW_VISIBILITY_HEADLESS = "headless"
GFLOW_BROWSER_VISIBILITIES = (GFLOW_VISIBILITY_AUTO, GFLOW_VISIBILITY_HEADED, GFLOW_VISIBILITY_HEADLESS)

GFLOW_ENGINE_PLAYWRIGHT = "playwright"
GFLOW_ENGINE_PATCHRIGHT = "patchright"
GFLOW_BROWSER_ENGINES = (GFLOW_ENGINE_PLAYWRIGHT, GFLOW_ENGINE_PATCHRIGHT)
DEFAULT_GFLOW_BROWSER_ENGINE = (
    GFLOW_ENGINE_PLAYWRIGHT if sys.platform == "darwin" else GFLOW_ENGINE_PATCHRIGHT
)

GFLOW_TRANSPORT_AUTO = "auto"
GFLOW_TRANSPORT_UI = "ui_automation"
GFLOW_TRANSPORTS = (GFLOW_TRANSPORT_AUTO, GFLOW_TRANSPORT_UI)

GFLOW_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{0,63}$")
GFLOW_BACKUP_PROFILE_RE = re.compile(r"\.bak(?:[_.-]\w+)?$", re.IGNORECASE)
GFLOW_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,128}$")
_HTTP_403_RE = re.compile(
    r"(?:\bhttp\s+403\b|\bstatus(?:_code)?\s*[:=]\s*403\b|\b403\s+forbidden\b|"
    r"\berror\s+403\b|\"code\"\s*:\s*403\b|\btier-?403\b)",
    re.IGNORECASE,
)

_PERSISTED_COOLDOWN_STATUSES = frozenset(
    {"cooldown_403", "cooldown_quota", "cooldown_error", "pacing", "batch_pause"}
)
_ERROR_COOLDOWN_STATUSES = frozenset({"cooldown_403", "cooldown_quota", "cooldown_error"})


def resolve_gflow_model_name(model: str) -> str:
    """Resolve an app model ID or alias into the gflow CLI model name."""
    key = str(model or "").rsplit("/", 1)[-1].strip()
    return GFLOW_MODELS.get(key, key)


def supports_gflow_direct_http(model: str, aspect_ratio: str = "1:1", *, explicit_resolution: bool = False) -> bool:
    """Return True when gflow-cli 0.120+ can serve this model and aspect via fast direct_http."""
    if explicit_resolution:
        return False
    gflow_model = resolve_gflow_model_name(model)
    aspect = str(aspect_ratio or "").strip()
    if gflow_model in GFLOW_DIRECT_ALL_ASPECT_MODELS:
        return aspect in GFLOW_DIRECT_ASPECTS
    if gflow_model in GFLOW_DIRECT_9_16_MODELS:
        return aspect == "9:16"
    return False


def describe_gflow_route_hint(model: str, aspect_ratio: str = "1:1") -> str:
    """Return a concise gflow 0.120+ Plan A routing hint for logs and UI notices."""
    gflow_model = resolve_gflow_model_name(model)
    if gflow_model == GFLOW_NANO3_MODEL:
        return "方案A · nano3 原生 2K（--resolution 2k）→ 遇配额满(exit 47)自动切 nano2 直连+2K放大"
    if gflow_model == GFLOW_NANO2_MODEL:
        return "nano2 · 1:1/16:9/9:16/4:3/3:4 及 2K 放大全程走 direct_http 无头直连"
    if gflow_model == "nano-pro":
        retires = GFLOW_RETIRING_MODELS.get("nano-pro", "")
        return f"nano-pro · 已于 {retires} 退役，请改用 Nano Banana 3 (方案A) 或 Nano Banana 2.1"
    return f"{gflow_model} · gflow"


@dataclass(frozen=True)
class GFlowRunMeta:
    media_id: str | None = None
    project_id: str = ""
    route: str = ""
    visibility: str = ""
    retried: bool = False
    path: str = ""


def _valid_uuid(value) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return str(UUID(cleaned))
    except ValueError:
        return None


def _parse_gflow_json_payload(stdout: str) -> dict | None:
    text = (stdout or "").strip()
    if not text:
        return None
    candidates = [text]
    candidates.extend(ln.strip() for ln in reversed(text.splitlines()) if ln.strip().startswith("{"))
    start, end = text.rfind("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(payload, dict):
            return payload
    return None


def parse_gflow_generation_output(stdout: str) -> GFlowRunMeta:
    """Parse `gflow image t2i/upscale --json` stdout with legacy plain-UUID fallback."""
    payload = _parse_gflow_json_payload(stdout)
    if payload is not None:
        media_id = None
        images = payload.get("images")
        if isinstance(images, list) and images:
            first = images[0]
            if isinstance(first, dict):
                for key in ("media_name", "media_id", "id"):
                    media_id = _valid_uuid(first.get(key))
                    if media_id:
                        break
        if not media_id:
            for key in ("media_name", "media_id", "id"):
                media_id = _valid_uuid(payload.get(key))
                if media_id:
                    break
        raw_pid = payload.get("project_id") or payload.get("flow_project_id") or ""
        project_id = (
            raw_pid.strip()
            if isinstance(raw_pid, str) and GFLOW_PROJECT_ID_RE.fullmatch(raw_pid.strip())
            else ""
        )
        route = str(payload.get("route") or "").strip().lower()
        visibility = str(payload.get("visibility") or "").strip().lower()
        retried = bool(payload.get("retried", False))
        path = str(payload.get("path") or "").strip()
        return GFlowRunMeta(
            media_id=media_id,
            project_id=project_id,
            route=route,
            visibility=visibility,
            retried=retried,
            path=path,
        )
    legacy_id = _valid_uuid(stdout)
    if legacy_id:
        return GFlowRunMeta(media_id=legacy_id)
    return GFlowRunMeta()


def discover_gflow_executable() -> str | None:
    """Locate gflow, preferring the active Python environment's Scripts install over stale global shims."""
    script_name = "gflow.exe" if os.name == "nt" else "gflow"
    scripts_dir = sysconfig.get_path("scripts")
    installed_executable = (Path(scripts_dir) / script_name) if scripts_dir else None
    path_executable = shutil.which("gflow")

    if installed_executable is not None and installed_executable.is_file():
        if path_executable is None or Path(path_executable).is_file():
            return str(installed_executable)

    if path_executable is not None:
        return path_executable

    windows_uv_executable = Path.home() / ".local/bin/gflow.exe"
    if windows_uv_executable.is_file():
        return str(windows_uv_executable)
    return None


def _venv_has_patchright(venv_root: Path) -> bool:
    if (venv_root / "Lib" / "site-packages" / "patchright").is_dir():
        return True
    lib_dir = venv_root / "lib"
    if lib_dir.is_dir():
        for site in lib_dir.glob("python*/site-packages/patchright"):
            if site.is_dir():
                return True
    return False


def detect_gflow_patchright(executable: str | None = None) -> bool:
    """Return True if patchright is installed in the resolved gflow executable's own Python environment."""
    exe = executable or discover_gflow_executable()
    if not exe:
        return False
    try:
        exe_path = Path(exe).resolve()
    except OSError:
        return False

    scripts_dir = sysconfig.get_path("scripts")
    if scripts_dir:
        try:
            if exe_path.parent == Path(scripts_dir).resolve():
                if importlib.util.find_spec("patchright") is not None:
                    return True
        except (ImportError, OSError, ValueError):
            pass

    if _venv_has_patchright(exe_path.parent.parent):
        return True

    uv_tool_roots: list[Path] = []
    if os.environ.get("UV_TOOL_DIR"):
        uv_tool_roots.append(Path(os.environ["UV_TOOL_DIR"]) / "gflow-cli")
    if os.environ.get("APPDATA"):
        uv_tool_roots.append(Path(os.environ["APPDATA"]) / "uv" / "tools" / "gflow-cli")
    uv_tool_roots.extend((
        Path.home() / "AppData" / "Roaming" / "uv" / "tools" / "gflow-cli",
        Path.home() / ".local" / "share" / "uv" / "tools" / "gflow-cli",
    ))
    if exe_path.parent.name.lower() == "bin" and exe_path.parent.parent.name == ".local":
        for tool_venv in uv_tool_roots:
            if _venv_has_patchright(tool_venv):
                return True
    return False


def parse_gflow_profiles(raw: str | Sequence[str] | None) -> tuple[str, ...]:
    """Parse, deduplicate, and validate gflow profile names from text or a sequence."""
    if raw is None:
        return ()
    tokens: list[str] = []
    if isinstance(raw, str):
        tokens.extend(re.split(r"[,，;；\n\r\t ]+", raw.strip()))
    else:
        for item in raw:
            if item is None:
                continue
            tokens.extend(re.split(r"[,，;；\n\r\t ]+", str(item).strip()))
    seen: set[str] = set()
    profiles: list[str] = []
    for token in tokens:
        name = token.strip()
        if not name:
            continue
        if not GFLOW_PROFILE_NAME_RE.fullmatch(name):
            raise ValueError(
                f"Invalid gflow profile name: {name!r}. "
                "Use plain profile names (letters, digits, '.', '_', '-', '@', '+')."
            )
        folded = name.casefold()
        if folded not in seen:
            seen.add(folded)
            profiles.append(name)
    return tuple(profiles)


def read_gflow_profile_cooldowns(
    path: Path | None, *, now_epoch: float | None = None
) -> dict[str, dict]:
    """Read unexpired per-profile cooldown and pacing entries from disk."""
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    current = wall_time() if now_epoch is None else float(now_epoch)
    result: dict[str, dict] = {}

    raw_profiles = payload.get("profiles")
    if isinstance(raw_profiles, dict):
        for name, entry in raw_profiles.items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            try:
                until = float(entry.get("until") or 0.0)
            except (TypeError, ValueError):
                continue
            if until <= current:
                continue
            status = str(entry.get("status") or "cooldown_403")
            if status not in _PERSISTED_COOLDOWN_STATUSES:
                status = "cooldown_403"
            try:
                hits_403 = max(0, int(entry.get("hits_403") or (1 if status == "cooldown_403" else 0)))
            except (TypeError, ValueError):
                hits_403 = 1 if status == "cooldown_403" else 0
            try:
                consecutive_403 = max(
                    0,
                    int(entry.get("consecutive_403") or (max(1, hits_403) if status == "cooldown_403" else 0)),
                )
            except (TypeError, ValueError):
                consecutive_403 = max(1, hits_403) if status == "cooldown_403" else 0
            try:
                backoff_multiplier = max(1, int(entry.get("backoff_multiplier") or max(1, min(consecutive_403, 4))))
            except (TypeError, ValueError):
                backoff_multiplier = max(1, min(consecutive_403, 4))
            default_stage = {
                "cooldown_403": "Hit 403",
                "cooldown_quota": "配额耗尽",
                "cooldown_error": "异常冷却",
                "pacing": "间隔休息",
                "batch_pause": "批次休息",
            }.get(status, "冷却中")
            result[name] = {
                "status": status,
                "until": until,
                "hits_403": hits_403,
                "consecutive_403": consecutive_403,
                "backoff_multiplier": backoff_multiplier,
                "last_stage": str(entry.get("last_stage") or default_stage),
                "last_error": str(entry.get("last_error") or ""),
            }
        return result

    legacy_name = payload.get("profile")
    try:
        legacy_until = float(payload.get("until") or 0.0)
    except (TypeError, ValueError):
        legacy_until = 0.0
    if isinstance(legacy_name, str) and legacy_name.strip() and legacy_until > current:
        result[legacy_name.strip()] = {
            "status": "cooldown_403",
            "until": legacy_until,
            "hits_403": 1,
            "consecutive_403": 1,
            "backoff_multiplier": 1,
            "last_stage": "Hit 403",
            "last_error": "",
        }
    return result


def write_gflow_profile_cooldowns(
    path: Path | None,
    states: dict[str, "GFlowProfileState"],
    *,
    now_mono: float,
    now_epoch: float | None = None,
) -> None:
    """Atomically persist active per-profile cooldowns and pacing windows across restarts."""
    if path is None:
        return
    current_epoch = wall_time() if now_epoch is None else float(now_epoch)
    persisted = read_gflow_profile_cooldowns(path, now_epoch=current_epoch)
    for name, state in states.items():
        if state.in_any_cooldown(now_mono) and state.cooldown_until_epoch and state.cooldown_until_epoch > current_epoch:
            persisted[name] = {
                "status": state.status,
                "until": float(state.cooldown_until_epoch),
                "hits_403": int(state.hits_403),
                "consecutive_403": int(state.consecutive_403),
                "backoff_multiplier": int(state.backoff_multiplier),
                "last_stage": state.last_stage,
                "last_error": state.last_error,
            }
        else:
            persisted.pop(name, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    temporary.write_text(json.dumps({"profiles": persisted}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def append_gflow_submit_audit(path: Path | None, record: dict) -> None:
    """Append one pre-submit or outcome JSONL audit record for resume reconciliation."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError:
        pass


def read_gflow_profile_projects(path: Path | None) -> dict[str, str]:
    """Read standing Flow project IDs mapped per gflow profile from disk."""
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    raw_map = payload.get("profiles") if isinstance(payload.get("profiles"), dict) else payload
    result: dict[str, str] = {}
    for name, value in raw_map.items():
        if not isinstance(name, str) or not name.strip():
            continue
        project_id = value.get("project_id") if isinstance(value, dict) else value
        if isinstance(project_id, str) and GFLOW_PROJECT_ID_RE.fullmatch(project_id.strip()):
            result[name.strip()] = project_id.strip()
    return result


def write_gflow_profile_projects(path: Path | None, mapping: dict[str, str]) -> None:
    """Atomically persist per-profile standing Flow project IDs."""
    if path is None:
        return
    clean = {
        name: pid.strip()
        for name, pid in mapping.items()
        if isinstance(name, str) and name.strip() and isinstance(pid, str) and GFLOW_PROJECT_ID_RE.fullmatch(pid.strip())
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    temporary.write_text(json.dumps({"profiles": clean}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _extract_project_id_from_json(stdout: str, *, preferred_title_prefix: str = "stock-batch-") -> str | None:
    text = (stdout or "").strip()
    if not text:
        return None
    candidates_raw: list = []
    for candidate_text in (text, *[ln.strip() for ln in reversed(text.splitlines()) if ln.strip().startswith("{")]):
        try:
            payload = json.loads(candidate_text)
        except ValueError:
            continue
        if isinstance(payload, dict):
            if isinstance(payload.get("projects"), list):
                candidates_raw = payload["projects"]
                break
            pid = payload.get("project_id") or payload.get("flow_project_id")
            if isinstance(pid, str) and GFLOW_PROJECT_ID_RE.fullmatch(pid.strip()):
                return pid.strip()
    if not candidates_raw:
        return None
    fallback_id: str | None = None
    for entry in candidates_raw:
        if not isinstance(entry, dict):
            continue
        pid = entry.get("project_id") or entry.get("flow_project_id") or entry.get("id")
        if not isinstance(pid, str) or not GFLOW_PROJECT_ID_RE.fullmatch(pid.strip()):
            continue
        clean_pid = pid.strip()
        title = str(entry.get("title") or "")
        if preferred_title_prefix and title.startswith(preferred_title_prefix):
            return clean_pid
        if fallback_id is None:
            fallback_id = clean_pid
    return fallback_id


def discover_gflow_profile_project(
    executable: str, profile: str, *, timeout_seconds: int = 15
) -> str | None:
    """Query `gflow project list --json` (local catalog only, zero browser) for a reusable project ID."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["GFLOW_CLI_UPDATE_CHECK"] = "0"
    cmd = [executable, "project", "list", "--limit", "5", "--json"]
    if profile and profile != GFLOW_DEFAULT_PROFILE:
        env["GFLOW_CLI_PROFILE"] = profile
        cmd = [executable, "project", "list", "--profile", profile, "--limit", "5", "--json"]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    return _extract_project_id_from_json(proc.stdout)


def _extract_profile_names_from_json(payload) -> list[str]:
    names: list[str] = []
    if isinstance(payload, list):
        for entry in payload:
            if isinstance(entry, str):
                names.append(entry)
            elif isinstance(entry, dict):
                for key in ("name", "profile", "id"):
                    val = entry.get(key)
                    if isinstance(val, str) and val.strip():
                        names.append(val.strip())
                        break
    elif isinstance(payload, dict):
        if "profiles" in payload:
            inner = payload["profiles"]
            if isinstance(inner, dict):
                names.extend(str(k) for k in inner.keys())
            else:
                names.extend(_extract_profile_names_from_json(inner))
        elif "data" in payload:
            names.extend(_extract_profile_names_from_json(payload["data"]))
        else:
            for key in ("name", "profile"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    names.append(val.strip())
                    break
    return names


def _parse_json_candidates(stdout: str) -> list[str]:
    text = (stdout or "").strip()
    if not text:
        return []
    try:
        return _extract_profile_names_from_json(json.loads(text))
    except ValueError:
        pass
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in reversed(lines):
        if line.startswith(("{", "[")):
            try:
                found = _extract_profile_names_from_json(json.loads(line))
                if found:
                    return found
            except ValueError:
                continue
    for opener, closer in (("[", "]"), ("{", "}")):
        start = text.rfind(opener)
        end = text.rfind(closer)
        if start != -1 and end > start:
            try:
                found = _extract_profile_names_from_json(json.loads(text[start : end + 1]))
                if found:
                    return found
            except ValueError:
                continue
    return []


def _parse_text_auth_list(stdout: str) -> list[str]:
    names: list[str] = []
    skip_words = {"profile", "profiles", "name", "account", "status", "default", "active", "none", "no"}
    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("{", "[", "-", "=", "+", "─", "━", "┌", "└", "├", "┐", "┘", "┤", "┬", "┴")):
            continue
        cleaned = re.sub(r"^[│|*•▸>✓✔\s]+", "", line)
        parts = re.split(r"[│|\s]+", cleaned)
        if not parts:
            continue
        candidate = parts[0].strip().rstrip(":*")
        if not candidate or candidate.casefold() in skip_words:
            continue
        if GFLOW_PROFILE_NAME_RE.fullmatch(candidate):
            names.append(candidate)
    return names


def discover_gflow_profiles(
    executable: str | None = None, *, timeout_seconds: int = 15, include_backups: bool = False
) -> tuple[tuple[str, ...], str]:
    """Query `gflow auth list` to discover active local gflow profiles (filtering out `.bak_*` backups)."""
    exe = executable or discover_gflow_executable()
    if not exe:
        return (), "未找到 gflow 可执行文件（请确认已安装 gflow-cli）"
    last_detail = ""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["GFLOW_CLI_UPDATE_CHECK"] = "0"
    for args, is_json in ((("auth", "list", "--json"), True), (("auth", "list"), False)):
        try:
            proc = subprocess.run(
                [exe, *args],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:
            last_detail = str(exc)
            continue
        if proc.returncode != 0:
            last_detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            continue
        raw_names = _parse_json_candidates(proc.stdout) if is_json else _parse_text_auth_list(proc.stdout)
        valid_names: list[str] = []
        seen: set[str] = set()
        for name in raw_names:
            cleaned = str(name).strip()
            if not cleaned or cleaned in seen or not GFLOW_PROFILE_NAME_RE.fullmatch(cleaned):
                continue
            if not include_backups and GFLOW_BACKUP_PROFILE_RE.search(cleaned):
                continue
            seen.add(cleaned)
            valid_names.append(cleaned)
        if valid_names:
            return tuple(valid_names), f"已读取 {len(valid_names)} 个 gflow profile"
    if last_detail:
        first_line = next((ln.strip() for ln in last_detail.splitlines() if ln.strip()), last_detail)
        return (), f"未能自动读取 gflow profiles：{first_line}"
    return (), "未检测到已登录的 gflow profile（请先运行 gflow auth login --profile <name>）"


def is_flow_403_or_activity_rejection(returncode: int, stderr: str, stdout: str) -> bool:
    """Return True when gflow output/exit code signals HTTP 403 or unusual-activity WAF refusal.

    In gflow-cli 0.120+:
    - exit 10 is WafRejectionError (PUBLIC_ERROR_UNUSUAL_ACTIVITY).
    - exit 22 is ServerCancelUnavailableError / tier capability gate (e.g. upscale-unavailable),
      NOT a 403 WAF ban unless explicit HTTP 403 / tier-403 text is present.
    """
    combined = f"{stderr or ''}\n{stdout or ''}"
    upper = combined.upper()
    if "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in upper or "WAFREJECTIONERROR" in upper:
        return True
    if returncode == 10:
        return True
    return bool(_HTTP_403_RE.search(combined))


def is_flow_model_quota_reached(returncode: int, stderr: str, stdout: str) -> bool:
    """Return True when gflow reports per-model quota exhaustion (exit 47 in gflow-cli 0.120+)."""
    if returncode == 47:
        return True
    combined = f"{stderr or ''}\n{stdout or ''}".lower()
    return "modelquotareachederror" in combined or "model_quota_reached" in combined


def is_flow_upload_consent_required(returncode: int, stderr: str, stdout: str) -> bool:
    """Return True when gflow requires one-time upload terms consent (exit 46 in gflow-cli 0.120+)."""
    if returncode == 46:
        return True
    combined = f"{stderr or ''}\n{stdout or ''}".lower()
    return "uploadconsentrequirederror" in combined or '"next_action":"consent"' in combined.replace(" ", "")


def _compact_error(text: str, limit: int = 160) -> str:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    summary = lines[0] if lines else ""
    if len(summary) > limit:
        return summary[: limit - 1] + "…"
    return summary


def _format_resume_clock(epoch: float | None) -> str:
    if epoch is None:
        return ""
    try:
        return datetime.fromtimestamp(float(epoch)).astimezone().strftime("%H:%M:%S")
    except (OSError, OverflowError, ValueError):
        return ""


@dataclass(frozen=True)
class GFlowPacing:
    upscale_min_seconds: int = 5
    upscale_max_seconds: int = 20
    pause_after_images: int = 10
    pause_min_minutes: int = 15
    pause_max_minutes: int = 30
    activity_min_minutes: int = 30
    activity_max_minutes: int = 60
    profile_switch_min_minutes: int = 8
    profile_switch_max_minutes: int = 10

    def __post_init__(self):
        if not 0 <= self.upscale_min_seconds <= self.upscale_max_seconds:
            raise ValueError("gflow wait before upscale must have minimum ≤ maximum (nonnegative seconds).")
        if self.pause_after_images < 0:
            raise ValueError("gflow images per pause must be nonnegative. Use 0 to disable.")
        if not 0 <= self.pause_min_minutes <= self.pause_max_minutes:
            raise ValueError("gflow batch pause must have minimum ≤ maximum (nonnegative minutes).")
        if not 1 <= self.activity_min_minutes <= self.activity_max_minutes:
            raise ValueError("gflow unusual activity pause must have 1 ≤ minimum ≤ maximum (minutes).")
        if not 0 <= self.profile_switch_min_minutes <= self.profile_switch_max_minutes:
            raise ValueError("gflow per-profile cooldown must have 0 ≤ minimum ≤ maximum (minutes).")


@dataclass
class GFlowProfileState:
    name: str
    status: str = "ready"
    cooldown_until: float | None = None
    cooldown_until_epoch: float | None = None
    cooldown_duration_seconds: int = 0
    hits_403: int = 0
    consecutive_403: int = 0
    backoff_multiplier: int = 1
    needs_probe: bool = False
    project_id: str = ""
    succeeded: int = 0
    failed: int = 0
    finished_since_pause: int = 0
    last_asset_id: str = ""
    last_stage: str = "正常"
    last_error: str = ""
    last_route: str = ""
    last_visibility: str = ""
    retried_hits: int = 0

    def refresh_if_expired(self, now: float) -> bool:
        if self.cooldown_until is not None and now >= self.cooldown_until:
            was_403 = self.status == "cooldown_403"
            self.status = "ready"
            self.cooldown_until = None
            self.cooldown_until_epoch = None
            self.cooldown_duration_seconds = 0
            if was_403:
                self.needs_probe = True
                self.last_stage = "待探针"
            else:
                self.last_stage = "正常"
            return True
        return False

    def is_ready(self, now: float) -> bool:
        if self.cooldown_until is not None and now < self.cooldown_until:
            return False
        return self.status in ({"ready"} | _PERSISTED_COOLDOWN_STATUSES)

    def in_error_cooldown(self, now: float) -> bool:
        return (
            self.status in _ERROR_COOLDOWN_STATUSES
            and self.cooldown_until is not None
            and now < self.cooldown_until
        )

    def in_any_cooldown(self, now: float) -> bool:
        return (
            self.status in _PERSISTED_COOLDOWN_STATUSES
            and self.cooldown_until is not None
            and now < self.cooldown_until
        )

    def in_pacing_cooldown(self, now: float) -> bool:
        return (
            self.status == "pacing"
            and self.cooldown_until is not None
            and now < self.cooldown_until
        )

    def in_batch_pause(self, now: float) -> bool:
        return (
            self.status == "batch_pause"
            and self.cooldown_until is not None
            and now < self.cooldown_until
        )

    def set_cooldown(self, status: str, seconds: int, *, now: float, stage: str, error: str = "") -> None:
        self.status = status
        self.cooldown_until = now + seconds
        self.cooldown_until_epoch = wall_time() + seconds
        self.cooldown_duration_seconds = seconds
        self.last_stage = stage
        self.last_error = error

    def to_dict(self, now: float) -> dict:
        remaining = max(0, int(round(self.cooldown_until - now))) if self.cooldown_until is not None else 0
        return {
            "name": self.name,
            "status": self.status,
            "cooldown_remaining_seconds": remaining,
            "cooldown_until_epoch": self.cooldown_until_epoch if remaining > 0 else None,
            "cooldown_duration_seconds": self.cooldown_duration_seconds if remaining > 0 else 0,
            "hits_403": self.hits_403,
            "consecutive_403": self.consecutive_403,
            "backoff_multiplier": self.backoff_multiplier,
            "needs_probe": self.needs_probe,
            "project_id": self.project_id,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "last_asset_id": self.last_asset_id,
            "last_stage": self.last_stage,
            "last_error": self.last_error,
            "last_route": self.last_route,
            "last_visibility": self.last_visibility,
            "retried_hits": self.retried_hits,
        }


class GFlowDeferred(Exception):
    """A stop request or cooldown pause arrived before a Flow request could start."""


class GFlowCooldownPaused(GFlowDeferred):
    """All gflow profiles are resting or cooling down; pause cleanly and resume later (zero long sleep)."""

    def __init__(
        self,
        message: str,
        *,
        resume_at_epoch: float | None = None,
        remaining_seconds: int = 0,
        reason: str = "cooldown",
    ):
        super().__init__(message)
        self.resume_at_epoch = resume_at_epoch
        self.remaining_seconds = max(0, int(remaining_seconds))
        self.reason = reason


class FlowActivityRejected(RuntimeError):
    """Google Flow refused the request with HTTP 403 or unusual activity."""


class FlowModelQuotaReached(RuntimeError):
    """Profile exhausted its quota pool for the selected Flow image model (exit 47)."""


class FlowBatchHalt(RuntimeError):
    """A CLI error that must stop the batch before any further submission."""


class FlowUploadConsentRequired(FlowBatchHalt):
    """Google Flow requires the account owner to accept upload terms before continuing (exit 46)."""


class FlowCapabilityUnavailable(RuntimeError):
    """Flow refused an unavailable capability or server-side action (exit 22, non-WAF)."""


class FlowConfigurationError(FlowBatchHalt):
    """The gflow command configuration must be corrected before retrying (exit 11)."""


class FlowImageModelUnavailable(FlowConfigurationError):
    """Flow's model picker refused the explicitly selected image model."""


class FlowSubmitUncertain(FlowBatchHalt):
    """The generation request may already have created an image in Flow."""

    PREFIX = "Check the Flow project before retrying this asset."


class FlowPatchrightUnavailable(RuntimeError):
    """Requested patchright browser engine is not installed in the gflow environment (exit 24)."""


class GFlowImages:
    """Single unified Plan A gflow image client (no blocking long sleeps)."""

    def __init__(
        self,
        model: str,
        *,
        redact=str,
        pacing: GFlowPacing = GFlowPacing(),
        should_stop=lambda: False,
        on_defer=lambda: None,
        allow_fallback: bool = True,
        fallback_mode: str = GFLOW_FALLBACK_PAUSE,
        profiles: Sequence[str] | str | None = None,
        cooldown_path: Path | None = None,
        project_store_path: Path | None = None,
        audit_log_path: Path | None = None,
        browser_visibility: str = GFLOW_VISIBILITY_AUTO,
        browser_engine: str = DEFAULT_GFLOW_BROWSER_ENGINE,
        transport: str = GFLOW_TRANSPORT_AUTO,
        quota_fallback_model: str | None = GFLOW_NANO2_MODEL,
        on_profile_status: Callable[[list[dict]], None] | None = None,
    ):
        if fallback_mode not in GFLOW_FALLBACK_MODES:
            raise ValueError(f"Unsupported gflow fallback mode: {fallback_mode!r}")
        if browser_visibility not in GFLOW_BROWSER_VISIBILITIES:
            raise ValueError(f"Unsupported gflow browser visibility: {browser_visibility!r}")
        if browser_engine not in GFLOW_BROWSER_ENGINES:
            raise ValueError(f"Unsupported gflow browser engine: {browser_engine!r}")
        if transport not in GFLOW_TRANSPORTS:
            raise ValueError(f"Unsupported gflow transport: {transport!r}")
        self.model = GFLOW_MODELS[model]
        self._active_model = self.model
        self.quota_fallback_model = (
            resolve_gflow_model_name(quota_fallback_model)
            if (self.model == GFLOW_NANO3_MODEL and quota_fallback_model)
            else None
        )
        self.redact = redact
        self.pacing = pacing
        self.should_stop = should_stop
        self.on_defer = on_defer
        self.fallback_mode = fallback_mode
        self.allow_fallback = (
            allow_fallback
            and fallback_mode != GFLOW_FALLBACK_PAUSE
            and self.model != GFLOW_NANO3_MODEL
        )
        self.profiles: tuple[str, ...] = parse_gflow_profiles(profiles)
        self.cooldown_path = cooldown_path
        self.project_store_path = project_store_path
        self.audit_log_path = audit_log_path
        self.browser_visibility = browser_visibility
        self.browser_engine = browser_engine
        self._effective_browser_engine = browser_engine
        self.transport = transport
        self.on_profile_status = on_profile_status
        self.last_used_profile: str | None = None
        self._executable = discover_gflow_executable()
        self._lock = Lock()
        self._paused = False
        self._paused_until_epoch: float | None = None
        self._paused_reason: str = ""
        self._paused_message: str = ""
        self._halted_error: Exception | None = None
        self._upscale_profile_flag_unsupported = False
        self._upscale_json_flag_unsupported = False
        self._resolution_flag_unsupported = False
        self._project_flag_unsupported = False
        self._project_name_flag_unsupported = False
        self._retiring_model_warned = False
        self._profile_projects: dict[str, str] = (
            read_gflow_profile_projects(project_store_path) if project_store_path is not None else {}
        )
        self._profile_project_probed: set[str] = set()
        pool_names = self.profiles if self.profiles else (GFLOW_DEFAULT_PROFILE,)
        self._profile_states: dict[str, GFlowProfileState] = {
            name: GFlowProfileState(name=name, project_id=self._profile_projects.get(name, ""))
            for name in pool_names
        }
        if self.cooldown_path is not None:
            now_mono = monotonic()
            now_epoch = wall_time()
            persisted = read_gflow_profile_cooldowns(self.cooldown_path, now_epoch=now_epoch)
            for name, entry in persisted.items():
                state = self._profile_states.get(name)
                if state is None:
                    continue
                remaining = float(entry["until"]) - now_epoch
                if remaining <= 0:
                    continue
                state.status = entry["status"]
                state.cooldown_until = now_mono + remaining
                state.cooldown_until_epoch = float(entry["until"])
                state.cooldown_duration_seconds = max(1, int(round(remaining)))
                state.hits_403 = int(entry.get("hits_403") or 0)
                state.consecutive_403 = int(
                    entry.get("consecutive_403")
                    or (max(1, state.hits_403) if state.status == "cooldown_403" else 0)
                )
                state.backoff_multiplier = int(
                    entry.get("backoff_multiplier") or max(1, min(state.consecutive_403, 4))
                )
                state.last_stage = str(entry.get("last_stage") or "冷却中")
                state.last_error = str(entry.get("last_error") or "")

    @property
    def active_model(self) -> str:
        """Current gflow model (may switch from nano3 -> nano2 under Plan A on exit 47)."""
        return self._active_model

    @property
    def is_paused(self) -> bool:
        return bool(self._paused)

    @property
    def paused_until_epoch(self) -> float | None:
        return self._paused_until_epoch if self._paused else None

    @property
    def paused_reason(self) -> str:
        return self._paused_reason if self._paused else ""

    @property
    def paused_message(self) -> str:
        return self._paused_message if self._paused else ""

    @property
    def is_halted(self) -> bool:
        return self._halted_error is not None

    @property
    def halted_error(self) -> Exception | None:
        return self._halted_error

    @property
    def should_stop_batch(self) -> bool:
        return self.is_paused or self.is_halted

    def _display_profile(self, profile: str) -> str:
        return "default" if profile == GFLOW_DEFAULT_PROFILE else profile

    def _choose_per_profile_pacing_seconds(self, *, retried: bool = False) -> int:
        min_sec = self.pacing.profile_switch_min_minutes * 60
        max_sec = self.pacing.profile_switch_max_minutes * 60
        delay = randint(min_sec, max_sec) if max_sec > 0 else 0
        if retried:
            delay = max(delay * 2 if delay > 0 else 0, GFLOW_RETRIED_PACING_FLOOR_SECONDS)
        return delay

    def _warn_if_retiring_model(self, progress) -> None:
        if self._retiring_model_warned:
            return
        retires_on = GFLOW_RETIRING_MODELS.get(self._active_model)
        if retires_on:
            self._retiring_model_warned = True
            progress(
                f"gflow deprecation warning: model '{self._active_model}' (GEM_PIX_2) retired on {retires_on}; "
                "switch to 'gemini-nano-banana-3' (Plan A) or 'gemini-nano-banana-2.1' (nano2 direct_http)."
            )

    def _resolve_thinking_args(
        self,
        thinking_level: str | None,
        *,
        active_model: str,
        aspect_ratio: str,
        explicit_resolution: bool,
        profile: str,
        progress,
    ) -> list[str]:
        if not thinking_level:
            return []
        if self.transport == GFLOW_TRANSPORT_AUTO and supports_gflow_direct_http(
            active_model, aspect_ratio, explicit_resolution=explicit_resolution
        ):
            prof_tag = f" [profile={self._display_profile(profile)}]" if self.profiles else ""
            progress(
                f"image source=gflow{prof_tag}: omitting --thinking-level {thinking_level} "
                f"for {active_model} ({aspect_ratio}) to keep fast direct_http route "
                "(set transport=ui_automation to force thinking-level control)"
            )
            return []
        level = thinking_level.lower()
        return ["--thinking-level", "low" if level == "minimal" else level]

    def _save_profile_cooldowns(self, now_mono: float, progress=None) -> None:
        if self.cooldown_path is None:
            return
        try:
            write_gflow_profile_cooldowns(self.cooldown_path, self._profile_states, now_mono=now_mono)
        except OSError as exc:
            if progress is not None:
                progress(f"gflow could not save profile cooldowns for the next run: {self.redact(exc)}")

    def profile_snapshots(self) -> list[dict]:
        now = monotonic()
        for state in self._profile_states.values():
            state.refresh_if_expired(now)
        if not self.profiles:
            return []
        return [state.to_dict(now) for state in self._profile_states.values()]

    def _emit_profile_status(self) -> None:
        if self.on_profile_status is not None and self.profiles:
            now = monotonic()
            self.on_profile_status([state.to_dict(now) for state in self._profile_states.values()])

    def _refresh_profiles(self, now: float, progress=None) -> bool:
        recovered = False
        for state in self._profile_states.values():
            prev_status = state.status
            if state.refresh_if_expired(now):
                recovered = True
                if progress is not None:
                    reason = {
                        "cooldown_403": "403 cooldown",
                        "cooldown_quota": "model quota cooldown",
                        "batch_pause": "batch pause",
                        "pacing": "per-profile rest",
                    }.get(prev_status, "cooldown")
                    prof_label = self._display_profile(state.name)
                    progress(f"gflow profile [{prof_label}] {reason} ended; available again")
        if recovered:
            self._save_profile_cooldowns(now, progress=progress)
            self._emit_profile_status()
        return recovered

    def _active_403_states(self, now: float) -> list[GFlowProfileState]:
        return [
            s for s in self._profile_states.values()
            if s.status == "cooldown_403" and s.cooldown_until is not None and s.cooldown_until > now
        ]

    def _all_profiles_unhealthy(self, now: float) -> bool:
        if not self._profile_states:
            return False
        if self._active_403_states(now):
            return True
        return all(state.in_error_cooldown(now) for state in self._profile_states.values())

    @property
    def switched_to_local(self) -> bool:
        if not (self.allow_fallback and self.fallback_mode == GFLOW_FALLBACK_LOCAL):
            return False
        return self._all_profiles_unhealthy(monotonic())

    def _error_output(self, stderr, stdout) -> str:
        blocks = []
        for label, output in (("stderr", stderr), ("stdout", stdout)):
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            if output and output.strip():
                blocks.append(f"\ngflow {label}:\n{self.redact(output.rstrip())}")
        return "".join(blocks)

    def _build_env(self, profile: str | None = None) -> dict[str, str]:
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["GFLOW_CLI_UPDATE_CHECK"] = "0"
        if profile and profile != GFLOW_DEFAULT_PROFILE:
            env["GFLOW_CLI_PROFILE"] = profile
        if self.browser_visibility != GFLOW_VISIBILITY_AUTO:
            env["GFLOW_CLI_BROWSER_VISIBILITY"] = self.browser_visibility
        if self._effective_browser_engine != GFLOW_ENGINE_PLAYWRIGHT:
            env["GFLOW_CLI_BROWSER_ENGINE"] = self._effective_browser_engine
        elif self.browser_engine == GFLOW_ENGINE_PATCHRIGHT:
            env["GFLOW_CLI_BROWSER_ENGINE"] = GFLOW_ENGINE_PLAYWRIGHT
        if self.transport != GFLOW_TRANSPORT_AUTO:
            env["GFLOW_CLI_TRANSPORT"] = self.transport
        return env

    def _run(self, stage: str, *args: str, profile: str | None = None) -> str:
        if self._executable is None:
            raise RuntimeError("gflow executable was not found")
        timeout = 300 if self._active_model == GFLOW_NANO3_MODEL and stage == "gflow generation" else 180
        run_kwargs: dict = dict(
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=self._build_env(profile),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            result = subprocess.run([self._executable, "image", *args], **run_kwargs)
        except subprocess.TimeoutExpired as exc:
            output = self._error_output(exc.stderr, exc.stdout)
            message = f"{stage} timed out after {timeout} seconds{output}"
            raise FlowSubmitUncertain(f"{FlowSubmitUncertain.PREFIX}\n{message}") from exc
        if result.returncode:
            output = " ".join(f"{result.stderr} {result.stdout}".split())
            message = f"{stage} failed (exit {result.returncode}){self._error_output(result.stderr, result.stdout)}"
            if result.returncode == 9:
                raise FlowSubmitUncertain(f"{FlowSubmitUncertain.PREFIX}\n{message}")
            if result.returncode == 11:
                if stage == "gflow generation" and re.search(
                    r"image model ['\"].+?['\"] matched 0 entries on the migrated host", output
                ):
                    raise FlowImageModelUnavailable(message)
                raise FlowConfigurationError(message)
            if result.returncode == 24 and (
                self._effective_browser_engine == GFLOW_ENGINE_PATCHRIGHT
                or "patchright" in output.lower()
            ):
                raise FlowPatchrightUnavailable(message)
            if is_flow_upload_consent_required(result.returncode, result.stderr, result.stdout):
                raise FlowUploadConsentRequired(message)
            if is_flow_model_quota_reached(result.returncode, result.stderr, result.stdout):
                raise FlowModelQuotaReached(message)
            if is_flow_403_or_activity_rejection(result.returncode, result.stderr, result.stdout):
                raise FlowActivityRejected(message)
            if result.returncode == 22:
                raise FlowCapabilityUnavailable(message)
            raise RuntimeError(message)
        return result.stdout

    def _run_with_engine_fallback(self, stage: str, *args: str, profile: str | None = None, progress=None) -> str:
        def _invoke() -> str:
            if profile is None or profile == GFLOW_DEFAULT_PROFILE:
                return self._run(stage, *args)
            return self._run(stage, *args, profile=profile)

        try:
            return _invoke()
        except FlowPatchrightUnavailable as exc:
            if self._effective_browser_engine != GFLOW_ENGINE_PATCHRIGHT:
                raise
            self._effective_browser_engine = GFLOW_ENGINE_PLAYWRIGHT
            if progress is not None:
                progress(
                    "gflow patchright engine is not installed in gflow's environment (exit 24); "
                    'install with `pip install "gflow-cli[patchright]"` (patchright==1.64.4). '
                    f"Falling back to playwright for this run.\n{self.redact(exc)}"
                )
            return _invoke()

    def _resolve_profile_project(self, state: GFlowProfileState, *, progress=None) -> str | None:
        if self.project_store_path is None or self._project_flag_unsupported:
            return None
        profile = state.name
        cached = self._profile_projects.get(profile)
        if cached:
            state.project_id = cached
            return cached
        if self.profiles and profile not in self._profile_project_probed and self._executable is not None:
            self._profile_project_probed.add(profile)
            found = discover_gflow_profile_project(self._executable, profile)
            if found:
                self._profile_projects[profile] = found
                state.project_id = found
                try:
                    write_gflow_profile_projects(self.project_store_path, self._profile_projects)
                except OSError:
                    pass
                if progress is not None:
                    progress(f"gflow profile [{self._display_profile(profile)}]: reusing standing project {found}")
                return found
        return None

    def _pin_profile_project(self, state: GFlowProfileState, project_id: str, *, progress=None) -> str | None:
        clean = str(project_id or "").strip()
        if not clean or not GFLOW_PROJECT_ID_RE.fullmatch(clean):
            return None
        profile = state.name
        self._profile_projects[profile] = clean
        state.project_id = clean
        if self.project_store_path is not None:
            try:
                write_gflow_profile_projects(self.project_store_path, self._profile_projects)
            except OSError:
                pass
        if progress is not None:
            progress(f"gflow profile [{self._display_profile(profile)}]: pinned standing project {clean} for future generations")
        return clean

    def _capture_profile_project(self, state: GFlowProfileState, *, progress=None) -> str | None:
        if not self.profiles or self.project_store_path is None or self._executable is None:
            return None
        found = discover_gflow_profile_project(self._executable, state.name)
        if found:
            return self._pin_profile_project(state, found, progress=progress)
        return None

    def _invalidate_profile_project(self, state: GFlowProfileState, *, progress=None) -> None:
        profile = state.name
        old = self._profile_projects.pop(profile, None)
        state.project_id = ""
        if old and self.project_store_path is not None:
            try:
                write_gflow_profile_projects(self.project_store_path, self._profile_projects)
            except OSError:
                pass
            if progress is not None:
                progress(
                    f"gflow profile [{self._display_profile(profile)}]: cleared stale standing project {old}; "
                    "will create/refresh on retry"
                )

    @staticmethod
    def _is_unknown_option(exc: Exception, flag: str) -> bool:
        lowered = str(exc).lower()
        return any(
            marker in lowered
            for marker in (
                f"no such option: {flag}",
                f"unrecognized arguments: {flag}",
                f"unknown option: {flag}",
            )
        )

    @staticmethod
    def _is_invalid_project_error(exc: Exception) -> bool:
        lowered = str(exc).lower()
        return any(
            marker in lowered
            for marker in (
                "project not found",
                "cannot open that project",
                "belongs to another profile",
                "recorded only under another",
                "reason=project",
                "invalid project",
            )
        )

    def _sleep_short_interruptible(self, seconds: int) -> None:
        """Short (seconds-level) pre-upscale delay only; never used for multi-minute cooldowns."""
        if self.should_stop():
            self.on_defer()
            raise GFlowDeferred()
        if seconds <= 0:
            return
        sleep(seconds)
        if self.should_stop():
            self.on_defer()
            raise GFlowDeferred()

    def _run_profile_upscale(
        self, media_id: str, scale: str, folder: str, profile: str, *, project_id: str | None = None, progress=None
    ) -> str:
        explicit_profile = profile != GFLOW_DEFAULT_PROFILE

        def _build_args() -> list[str]:
            cmd = ["upscale", media_id, "--scale", scale, "--out", folder]
            if not self._upscale_json_flag_unsupported:
                cmd.append("--json")
            if explicit_profile and not self._upscale_profile_flag_unsupported:
                cmd.extend(("--profile", profile))
            if project_id and not self._project_flag_unsupported:
                cmd.extend(("--project", project_id))
            return cmd

        for _ in range(4):
            try:
                return self._run_with_engine_fallback(
                    "gflow 2K upscale", *_build_args(), profile=profile, progress=progress
                )
            except FlowBatchHalt:
                raise
            except RuntimeError as exc:
                if not self._upscale_json_flag_unsupported and self._is_unknown_option(exc, "--json"):
                    self._upscale_json_flag_unsupported = True
                    continue
                if explicit_profile and not self._upscale_profile_flag_unsupported and self._is_unknown_option(exc, "--profile"):
                    self._upscale_profile_flag_unsupported = True
                    continue
                if project_id and not self._project_flag_unsupported and self._is_unknown_option(exc, "--project"):
                    self._project_flag_unsupported = True
                    continue
                raise
        return self._run_with_engine_fallback(
            "gflow 2K upscale", *_build_args(), profile=profile, progress=progress
        )

    @staticmethod
    def _generation_output_args(active_model: str, folder: str) -> list[str]:
        if active_model == GFLOW_NANO3_MODEL:
            return ["--out-file", str(Path(folder) / "original.png")]
        return ["--out", folder]

    @staticmethod
    def _read_2k_image(asset_id: str, aspect_ratio: str, files: list[Path], source: str) -> bytes:
        if len(files) != 1:
            raise RuntimeError(f"gflow {source} did not save one image")
        qc = inspect_image(asset_id, files[0], aspect_ratio=aspect_ratio, minimum_pixels=GFLOW_MINIMUM_PIXELS)
        if not all(qc.get(key) for key in ("image_valid", "aspect_ratio_valid", "format_valid", "resolution_valid")):
            dimensions = f"{qc.get('width', '?')}x{qc.get('height', '?')}"
            raise ValueError(f"gflow {source} {dimensions} did not pass {aspect_ratio} and 4 MP checks")
        buffer = io.BytesIO()
        with Image.open(files[0]) as image:
            image.convert("RGB").save(buffer, format="PNG")
        return buffer.getvalue()

    def _record_run_telemetry(
        self,
        meta: GFlowRunMeta,
        *,
        active_model: str,
        explicit_resolution: bool,
        stage_label: str,
        aspect_ratio: str,
        state: GFlowProfileState,
        progress,
    ) -> bool:
        prof_tag = f" [profile={self._display_profile(state.name)}]" if self.profiles else ""
        if meta.route:
            state.last_route = meta.route
        if meta.visibility:
            state.last_visibility = meta.visibility
        if meta.retried:
            state.retried_hits += 1
        if meta.route or meta.visibility or meta.retried:
            parts = []
            if meta.route:
                parts.append(f"route={meta.route}")
            if meta.visibility:
                parts.append(f"visibility={meta.visibility}")
            if meta.retried:
                parts.append("retried=True")
            progress(f"image source=gflow{prof_tag}: {stage_label} ok ({', '.join(parts)})")
        if (
            stage_label == "t2i"
            and meta.route == "ui"
            and self.transport == GFLOW_TRANSPORT_AUTO
            and supports_gflow_direct_http(active_model, aspect_ratio, explicit_resolution=explicit_resolution)
        ):
            progress(
                f"image source=gflow{prof_tag}: notice — expected direct_http for {active_model} ({aspect_ratio}), "
                "but gflow fell back to UI automation"
            )
        if meta.retried:
            progress(
                f"image source=gflow{prof_tag}: early WAF warning — gflow retried via fallback on {stage_label}; "
                "widening per-profile rest cushion"
            )
        return meta.retried

    def _generate_with_profile(
        self,
        state: GFlowProfileState,
        *,
        asset_id: str,
        prompt: str,
        aspect_ratio: str,
        thinking_level: str | None,
        progress,
        on_result,
        on_wait,
    ) -> bytes:
        operation: str | None = None
        profile = state.name
        explicit_profile = profile != GFLOW_DEFAULT_PROFILE
        display_profile = self._display_profile(profile)
        active_model = self._active_model
        use_resolution_2k = active_model == GFLOW_NANO3_MODEL and not self._resolution_flag_unsupported
        project_id: str | None = None
        try:
            with tempfile.TemporaryDirectory(prefix="stock-gflow-") as folder:
                self._warn_if_retiring_model(progress)
                state.status = "active"
                state.last_asset_id = asset_id
                state.last_stage = "探针生图中" if state.needs_probe else "生图中"
                state.last_error = ""
                self._emit_profile_status()
                project_id = self._resolve_profile_project(state, progress=progress)
                probe_tag = " [probe]" if state.needs_probe else ""
                proj_tag = f" project={project_id}" if project_id else ""
                prof_prefix = f" [profile={display_profile}{probe_tag}{proj_tag}]" if explicit_profile else (
                    f" [project={project_id}]" if project_id else ""
                )
                res_tag = " --resolution 2k" if use_resolution_2k else ""
                progress(f"image source=gflow{prof_prefix}: generating with {active_model}{res_tag}")
                thinking = self._resolve_thinking_args(
                    thinking_level,
                    active_model=active_model,
                    aspect_ratio=aspect_ratio,
                    explicit_resolution=use_resolution_2k,
                    profile=profile,
                    progress=progress,
                )
                operation = "image_generation"

                def _build_t2i_args(use_project: str | None, use_thinking: list[str], use_project_name: bool) -> list[str]:
                    cmd = ["t2i", "--model", active_model]
                    if active_model == GFLOW_NANO3_MODEL and not self._resolution_flag_unsupported:
                        cmd.extend(("--resolution", "2k"))
                    cmd.extend((
                        "--aspect", aspect_ratio,
                        "--count", "1",
                        "--json",
                        *self._generation_output_args(active_model, folder),
                    ))
                    if explicit_profile:
                        cmd.extend(("--profile", profile))
                    if use_project and not self._project_flag_unsupported:
                        cmd.extend(("--project", use_project))
                    elif (
                        use_project_name
                        and self.project_store_path is not None
                        and not self._project_name_flag_unsupported
                    ):
                        title_suffix = profile if explicit_profile else "default"
                        cmd.extend(("--project-name", f"stock-batch-{title_suffix}"))
                    cmd.extend(use_thinking)
                    cmd.extend(("--", prompt))
                    return cmd

                def _exec_t2i(use_thinking: list[str]) -> str:
                    nonlocal project_id
                    append_gflow_submit_audit(
                        self.audit_log_path,
                        {
                            "event": "submit",
                            "asset_id": asset_id,
                            "profile": display_profile,
                            "project_id": project_id or "",
                            "model": active_model,
                            "aspect_ratio": aspect_ratio,
                            "resolution": "2k" if (active_model == GFLOW_NANO3_MODEL and not self._resolution_flag_unsupported) else "default",
                        },
                    )
                    try:
                        return self._run_with_engine_fallback(
                            "gflow generation",
                            *_build_t2i_args(project_id, use_thinking, use_project_name=project_id is None),
                            profile=profile,
                            progress=progress,
                        )
                    except FlowBatchHalt:
                        raise
                    except RuntimeError as exc:
                        if active_model == GFLOW_NANO3_MODEL and not self._resolution_flag_unsupported and self._is_unknown_option(exc, "--resolution"):
                            self._resolution_flag_unsupported = True
                            return self._run_with_engine_fallback(
                                "gflow generation",
                                *_build_t2i_args(project_id, use_thinking, use_project_name=project_id is None),
                                profile=profile,
                                progress=progress,
                            )
                        if project_id and self._is_unknown_option(exc, "--project"):
                            self._project_flag_unsupported = True
                            project_id = None
                            return self._run_with_engine_fallback(
                                "gflow generation",
                                *_build_t2i_args(None, use_thinking, use_project_name=False),
                                profile=profile,
                                progress=progress,
                            )
                        if project_id is None and self._is_unknown_option(exc, "--project-name"):
                            self._project_name_flag_unsupported = True
                            return self._run_with_engine_fallback(
                                "gflow generation",
                                *_build_t2i_args(None, use_thinking, use_project_name=False),
                                profile=profile,
                                progress=progress,
                            )
                        if (
                            project_id
                            and not isinstance(
                                exc,
                                (
                                    FlowActivityRejected,
                                    FlowModelQuotaReached,
                                    FlowCapabilityUnavailable,
                                ),
                            )
                            and self._is_invalid_project_error(exc)
                        ):
                            self._invalidate_profile_project(state, progress=progress)
                            project_id = None
                            return self._run_with_engine_fallback(
                                "gflow generation",
                                *_build_t2i_args(None, use_thinking, use_project_name=True),
                                profile=profile,
                                progress=progress,
                            )
                        raise

                result = _exec_t2i(thinking)
                meta = parse_gflow_generation_output(result)
                if not meta.media_id:
                    raise RuntimeError("gflow did not return a single image ID")
                media_id = meta.media_id
                self._record_run_telemetry(
                    meta,
                    active_model=active_model,
                    explicit_resolution=(active_model == GFLOW_NANO3_MODEL and not self._resolution_flag_unsupported),
                    stage_label="t2i",
                    aspect_ratio=aspect_ratio,
                    state=state,
                    progress=progress,
                )
                if on_result is not None:
                    on_result(operation, "succeeded")
                operation = None
                if self.project_store_path is not None and not project_id:
                    if meta.project_id:
                        project_id = self._pin_profile_project(state, meta.project_id, progress=progress)
                    else:
                        project_id = self._capture_profile_project(state, progress=progress)

                if active_model == GFLOW_NANO3_MODEL:
                    image_bytes = self._read_2k_image(
                        asset_id, aspect_ratio, list(Path(folder).glob("original.*")), "2K original"
                    )
                else:
                    delay = randint(self.pacing.upscale_min_seconds, self.pacing.upscale_max_seconds)
                    prof_label = f" [profile={display_profile}]" if explicit_profile else ""
                    progress(f"image source=gflow{prof_label}: waiting {delay} seconds before 2K upscale")
                    if delay:
                        state.last_stage = f"等待 2K 放大 ({delay}s)"
                        self._emit_profile_status()
                        on_wait("upscale", f"gflow [{display_profile}] · waiting before 2K upscale", monotonic() + delay)
                        try:
                            self._sleep_short_interruptible(delay)
                        finally:
                            on_wait("upscale", "", None)
                    state.last_stage = "2K 放大中"
                    self._emit_profile_status()
                    progress(f"image source=gflow{prof_label}: downloading the 2K upscale")
                    scale = GFLOW_RESOLUTION.lower()
                    operation = "image_upscale"
                    upscale_stdout = self._run_profile_upscale(
                        media_id, scale, folder, profile, project_id=project_id, progress=progress
                    )
                    upscale_meta = parse_gflow_generation_output(upscale_stdout)
                    self._record_run_telemetry(
                        upscale_meta,
                        active_model=active_model,
                        explicit_resolution=False,
                        stage_label="2K upscale",
                        aspect_ratio=aspect_ratio,
                        state=state,
                        progress=progress,
                    )
                    files = list(Path(folder).glob(f"images/*/{media_id}_{scale}.*"))
                    if not files and upscale_meta.path and Path(upscale_meta.path).is_file():
                        files = [Path(upscale_meta.path)]
                    image_bytes = self._read_2k_image(asset_id, aspect_ratio, files, "2K upscale")
                append_gflow_submit_audit(
                    self.audit_log_path,
                    {
                        "event": "result",
                        "asset_id": asset_id,
                        "profile": display_profile,
                        "project_id": project_id or "",
                        "model": active_model,
                        "outcome": "succeeded",
                        "media_id": media_id,
                        "route": state.last_route,
                        "visibility": state.last_visibility,
                        "retried": meta.retried,
                    },
                )
        except GFlowDeferred:
            state.status = "ready"
            state.last_stage = "已停止"
            self._emit_profile_status()
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            outcome = (
                "uncertain" if isinstance(exc, FlowSubmitUncertain)
                else "403" if isinstance(exc, FlowActivityRejected)
                else "quota" if isinstance(exc, FlowModelQuotaReached)
                else "consent" if isinstance(exc, FlowUploadConsentRequired)
                else "failed"
            )
            append_gflow_submit_audit(
                self.audit_log_path,
                {
                    "event": "result",
                    "asset_id": asset_id,
                    "profile": display_profile,
                    "project_id": project_id or "",
                    "model": active_model,
                    "outcome": outcome,
                    "error": _compact_error(self.redact(exc)),
                },
            )
            if on_result is not None and operation is not None and self._executable is not None:
                on_result(operation, "failed")
            raise
        if on_result is not None and operation is not None:
            on_result(operation, "succeeded")
        return image_bytes

    def _pause_for_cooldown(
        self,
        *,
        asset_id: str,
        now: float,
        progress,
        trigger_state: GFlowProfileState | None = None,
    ) -> GFlowCooldownPaused:
        """Persist cooldowns and raise GFlowCooldownPaused immediately (ZERO long sleep)."""
        self._save_profile_cooldowns(now, progress=progress)
        self._emit_profile_status()
        if trigger_state is not None and trigger_state.cooldown_until is not None and trigger_state.cooldown_until > now:
            chosen_state = trigger_state
        else:
            cooling = [s for s in self._profile_states.values() if s.cooldown_until is not None and s.cooldown_until > now]
            chosen_state = min(cooling, key=lambda s: float(s.cooldown_until)) if cooling else None
        if chosen_state is not None and chosen_state.cooldown_until is not None:
            remaining = max(1, int(round(float(chosen_state.cooldown_until) - now)))
            resume_epoch = chosen_state.cooldown_until_epoch or (wall_time() + remaining)
            reason = chosen_state.status
        else:
            remaining = 0
            resume_epoch = None
            reason = "cooldown"
        mins, secs = divmod(remaining, 60)
        clock_str = _format_resume_clock(resume_epoch)
        clock_note = f"（预计 {clock_str} 恢复，约 {mins}m{secs:02d}s）" if remaining > 0 else ""
        total = len(self._profile_states)
        if reason == "cooldown_403" and chosen_state is not None:
            prof_label = self._display_profile(chosen_state.name)
            message = (
                f"gflow paused on anti-abuse 403 ([{prof_label}] cooling down{clock_note}): "
                f"stopping all Flow submissions for this run before {asset_id} without rotating profiles or sleeping — "
                "rerun or cron will resume after cooldown."
            )
        else:
            message = (
                f"gflow paused for cooldown: all {total} profile(s) resting/cooling down{clock_note}; "
                f"stopping cleanly before {asset_id} without sleeping — rerun or cron will resume automatically."
            )
        self._paused = True
        self._paused_until_epoch = resume_epoch
        self._paused_reason = reason
        self._paused_message = message
        progress(message)
        self.on_defer()
        return GFlowCooldownPaused(
            message,
            resume_at_epoch=resume_epoch,
            remaining_seconds=remaining,
            reason=reason,
        )

    def _fallback_notice(self, *, asset_id: str, now: float, progress, missing_exe: bool = False) -> None:
        if missing_exe:
            exc = RuntimeError("gflow executable was not found")
            fallback = (
                f"gflow executable missing; using local MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT} "
                f"(Encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, {GFLOW_LOCAL_FALLBACK_RESOLUTION}) for {asset_id}"
                if self.fallback_mode == GFLOW_FALLBACK_LOCAL
                else f"gflow executable missing; using Vertex AI API for {asset_id}"
            )
            progress(f"{self.redact(exc)}\n{fallback}")
            return
        total_profiles = len(self._profile_states)
        soonest = min(
            (
                s.cooldown_until - now
                for s in self._profile_states.values()
                if s.cooldown_until is not None and s.cooldown_until > now
            ),
            default=0.0,
        )
        soonest_note = f" (earliest profile recovers in ~{max(1, round(soonest / 60))} min)" if soonest > 0 else ""
        if self.fallback_mode == GFLOW_FALLBACK_LOCAL:
            progress(
                f"All {total_profiles} gflow profile(s) unavailable/cooling down{soonest_note}; "
                f"switching directly to local image generation "
                f"(MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT}, text encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, "
                f"{GFLOW_LOCAL_FALLBACK_RESOLUTION}) for {asset_id}"
            )
        else:
            progress(
                f"All {total_profiles} gflow profile(s) unavailable/cooling down{soonest_note}; "
                f"falling back to Vertex AI API for {asset_id}"
            )

    def generate(
        self,
        *,
        asset_id: str,
        prompt: str,
        aspect_ratio: str,
        thinking_level: str | None,
        progress,
        on_result=None,
        begin=lambda: None,
        on_wait=lambda *_: None,
    ) -> bytes | None:
        # Serialize CLI operations across worker threads so profile selection,
        # cooldown persistence, and local gflow catalog writes never race.
        with self._lock:
            if self._paused and (self._paused_until_epoch is None or wall_time() >= self._paused_until_epoch):
                self._paused = False
                self._paused_until_epoch = None
                self._paused_reason = ""
                self._paused_message = ""
            if self._halted_error is not None:
                self.on_defer()
                raise GFlowDeferred()
            if self.should_stop():
                self.on_defer()
                raise GFlowDeferred()
            now = monotonic()
            self._refresh_profiles(now, progress=progress)

            if self._executable is None:
                begin()
                if not self.allow_fallback:
                    exc = RuntimeError("gflow executable was not found")
                    progress(f"{self.redact(exc)}\nFallback disabled; failing asset.")
                    raise exc
                self._fallback_notice(asset_id=asset_id, now=now, progress=progress, missing_exe=True)
                return None

            active_403 = self._active_403_states(now)
            if active_403:
                latest_403 = max(active_403, key=lambda s: float(s.cooldown_until))
                if self.allow_fallback:
                    begin()
                    self._fallback_notice(asset_id=asset_id, now=now, progress=progress)
                    return None
                raise self._pause_for_cooldown(
                    asset_id=asset_id, now=now, progress=progress, trigger_state=latest_403
                )

            ready_now = [s for s in self._profile_states.values() if s.is_ready(now)]
            if not ready_now:
                if self._all_profiles_unhealthy(now) and self.allow_fallback:
                    begin()
                    self._fallback_notice(asset_id=asset_id, now=now, progress=progress)
                    return None
                raise self._pause_for_cooldown(asset_id=asset_id, now=now, progress=progress)

            begin()
            tried: set[str] = set()

            while True:
                if self.should_stop():
                    self.on_defer()
                    raise GFlowDeferred()
                now = monotonic()
                self._refresh_profiles(now, progress=progress)
                candidates = [
                    state for state in self._profile_states.values()
                    if state.name not in tried and state.is_ready(now)
                ]
                if not candidates:
                    if self._all_profiles_unhealthy(now) and self.allow_fallback:
                        self._emit_profile_status()
                        self._fallback_notice(asset_id=asset_id, now=now, progress=progress)
                        return None
                    raise self._pause_for_cooldown(asset_id=asset_id, now=now, progress=progress)

                chosen = choice(candidates)
                tried.add(chosen.name)
                retried_before = chosen.retried_hits
                try:
                    image_bytes = self._generate_with_profile(
                        chosen,
                        asset_id=asset_id,
                        prompt=prompt,
                        aspect_ratio=aspect_ratio,
                        thinking_level=thinking_level,
                        progress=progress,
                        on_result=on_result,
                        on_wait=on_wait,
                    )
                except FlowBatchHalt as exc:
                    self._halted_error = exc
                    chosen.status = "ready"
                    if isinstance(exc, FlowUploadConsentRequired):
                        chosen.last_stage = "需确认上传条款"
                    elif isinstance(exc, FlowSubmitUncertain):
                        chosen.last_stage = "待核对 Flow 结果"
                    elif isinstance(exc, FlowImageModelUnavailable):
                        chosen.last_stage = "模型不可用"
                    else:
                        chosen.last_stage = "配置错误"
                    self._emit_profile_status()
                    progress(
                        f"gflow hard-stopping remaining batch after {type(exc).__name__} on {asset_id} "
                        f"(no further assets will be submitted in this run).\n{self.redact(exc)}"
                    )
                    raise
                except FlowModelQuotaReached as exc:
                    # Plan A: when nano3 2K daily quota is reached, switch the remaining batch
                    # seamlessly to nano2 + direct_http 2K upscale (independent quota pool).
                    if self._active_model == GFLOW_NANO3_MODEL and self.quota_fallback_model:
                        next_model = self.quota_fallback_model
                        self._active_model = next_model
                        chosen.status = "ready"
                        chosen.last_stage = f"已切 {next_model}"
                        tried.discard(chosen.name)
                        self._emit_profile_status()
                        progress(
                            f"gflow Plan A: {GFLOW_NANO3_MODEL} 2K quota reached (exit 47) on "
                            f"[{self._display_profile(chosen.name)}]; switching remaining images to "
                            f"{next_model} + direct_http 2K upscale (separate quota pool).\n"
                            f"{self.redact(exc)}"
                        )
                        continue
                    now = monotonic()
                    chosen.failed += 1
                    chosen.set_cooldown(
                        "cooldown_quota",
                        GFLOW_QUOTA_COOLDOWN_MINUTES * 60,
                        now=now,
                        stage="配额耗尽",
                        error=_compact_error(self.redact(exc)),
                    )
                    self._save_profile_cooldowns(now, progress=progress)
                    remaining_ready = sum(
                        1 for s in self._profile_states.values() if s.name not in tried and s.is_ready(now)
                    )
                    self._emit_profile_status()
                    switch_msg = (
                        f"Switching immediately to remaining {remaining_ready} healthy profile(s) for {asset_id}."
                        if remaining_ready > 0
                        else f"No healthy gflow profiles left for {asset_id}."
                    )
                    progress(
                        f"gflow profile [{self._display_profile(chosen.name)}] reached {self._active_model} "
                        f"quota (exit 47); cooling down {GFLOW_QUOTA_COOLDOWN_MINUTES} min. {switch_msg}\n"
                        f"{self.redact(exc)}"
                    )
                    continue
                except FlowActivityRejected as exc:
                    now = monotonic()
                    was_probe = chosen.needs_probe
                    chosen.hits_403 += 1
                    chosen.consecutive_403 += 1
                    chosen.failed += 1
                    chosen.needs_probe = False
                    multiplier = min(chosen.consecutive_403, 4)
                    chosen.backoff_multiplier = multiplier
                    minutes = randint(
                        self.pacing.activity_min_minutes * multiplier,
                        self.pacing.activity_max_minutes * multiplier,
                    )
                    stage_tag = f"Hit 403 ({multiplier}×退避)" if multiplier > 1 else "Hit 403"
                    chosen.set_cooldown(
                        "cooldown_403",
                        minutes * 60,
                        now=now,
                        stage=stage_tag,
                        error=_compact_error(self.redact(exc)),
                    )
                    self._save_profile_cooldowns(now, progress=progress)
                    self._emit_profile_status()
                    backoff_note = (
                        f" ({multiplier}× backoff after failed probe)" if was_probe
                        else (f" ({multiplier}× backoff)" if multiplier > 1 else "")
                    )
                    progress(
                        f"gflow profile [{self._display_profile(chosen.name)}] hit 403 / unusual activity"
                        f"{backoff_note}; cooling down {minutes} min (persisted; no sleep). "
                        f"Stopping Flow submissions for this run without rotating profiles.\n"
                        f"{self.redact(exc)}"
                    )
                    if self.allow_fallback:
                        self._fallback_notice(asset_id=asset_id, now=now, progress=progress)
                        return None
                    raise self._pause_for_cooldown(
                        asset_id=asset_id, now=now, progress=progress, trigger_state=chosen
                    )
                except (OSError, RuntimeError, ValueError) as exc:
                    now = monotonic()
                    chosen.failed += 1
                    stage_tag = "能力不可用 (exit 22)" if isinstance(exc, FlowCapabilityUnavailable) else "异常冷却"
                    chosen.set_cooldown(
                        "cooldown_error",
                        GFLOW_RETRY_MINUTES * 60,
                        now=now,
                        stage=stage_tag,
                        error=_compact_error(self.redact(exc)),
                    )
                    self._save_profile_cooldowns(now, progress=progress)
                    remaining_ready = sum(
                        1 for s in self._profile_states.values() if s.name not in tried and s.is_ready(now)
                    )
                    self._emit_profile_status()
                    switch_msg = (
                        f"Switching immediately to remaining {remaining_ready} healthy profile(s) for {asset_id}."
                        if remaining_ready > 0
                        else f"No healthy gflow profiles left for {asset_id}."
                    )
                    progress(
                        f"gflow profile [{self._display_profile(chosen.name)}] failed; cooling down "
                        f"{GFLOW_RETRY_MINUTES} min (persisted; no sleep). {switch_msg}\n{self.redact(exc)}"
                    )
                    continue

                # Success!
                now = monotonic()
                was_probe = chosen.needs_probe
                retried_this_call = chosen.retried_hits > retried_before
                self.last_used_profile = chosen.name if self.profiles else None
                chosen.succeeded += 1
                chosen.consecutive_403 = 0
                chosen.backoff_multiplier = 1
                chosen.needs_probe = False
                chosen.last_error = ""
                if was_probe:
                    progress(
                        f"gflow profile [{self._display_profile(chosen.name)}] post-403 probe succeeded "
                        f"on {asset_id}; back to healthy"
                    )
                in_batch_pause = False
                if self.pacing.pause_after_images:
                    chosen.finished_since_pause += 1
                    if chosen.finished_since_pause >= self.pacing.pause_after_images:
                        minutes = randint(self.pacing.pause_min_minutes, self.pacing.pause_max_minutes)
                        chosen.finished_since_pause = 0
                        if minutes > 0:
                            in_batch_pause = True
                            chosen.set_cooldown(
                                "batch_pause",
                                minutes * 60,
                                now=now,
                                stage=f"批次休息 {minutes}m",
                            )
                            image_stage = "native 2K images" if self._active_model == GFLOW_NANO3_MODEL else "images with 2K upscale"
                            progress(
                                f"gflow profile [{self._display_profile(chosen.name)}] completed "
                                f"{self.pacing.pause_after_images} {image_stage}; resting this profile for {minutes} minutes"
                            )
                if not in_batch_pause:
                    pacing_delay = self._choose_per_profile_pacing_seconds(retried=retried_this_call)
                    if pacing_delay > 0:
                        mins, secs = divmod(pacing_delay, 60)
                        stage_txt = (
                            f"软风控缓冲 {mins}m{secs:02d}s"
                            if retried_this_call
                            else f"间隔休息 {mins}m{secs:02d}s"
                        )
                        chosen.set_cooldown("pacing", pacing_delay, now=now, stage=stage_txt)
                        progress(
                            f"gflow profile [{self._display_profile(chosen.name)}] finished {asset_id}; "
                            f"resting this profile for {mins}m{secs:02d}s (persisted; other ready profiles continue immediately)"
                        )
                    else:
                        chosen.status = "ready"
                        chosen.last_stage = "正常"
                self._save_profile_cooldowns(now, progress=progress)
                self._emit_profile_status()
                return image_bytes


def build_gflow_client(
    root: Path,
    model: str,
    *,
    redact=str,
    pacing: GFlowPacing | None = None,
    should_stop=lambda: False,
    on_defer=lambda: None,
    allow_fallback: bool = True,
    fallback_mode: str = GFLOW_FALLBACK_PAUSE,
    profiles: Sequence[str] | str | None = None,
    browser_visibility: str = GFLOW_VISIBILITY_AUTO,
    browser_engine: str = DEFAULT_GFLOW_BROWSER_ENGINE,
    transport: str = GFLOW_TRANSPORT_AUTO,
    reuse_project: bool = True,
    quota_fallback_model: str | None = GFLOW_NANO2_MODEL,
    on_profile_status: Callable[[list[dict]], None] | None = None,
    client_cls: type[GFlowImages] = GFlowImages,
) -> GFlowImages:
    """Single canonical factory used by Desktop GUI, CLI, recovery, and cron."""
    resolved_profiles = parse_gflow_profiles(profiles)
    return client_cls(
        model,
        redact=redact,
        pacing=pacing or GFlowPacing(),
        should_stop=should_stop,
        on_defer=on_defer,
        allow_fallback=allow_fallback,
        fallback_mode=fallback_mode,
        profiles=resolved_profiles,
        cooldown_path=root / GFLOW_PROFILE_COOLDOWN_FILE,
        project_store_path=(root / GFLOW_PROFILE_PROJECTS_FILE) if reuse_project else None,
        audit_log_path=root / GFLOW_SUBMIT_AUDIT_FILE,
        browser_visibility=browser_visibility,
        browser_engine=browser_engine,
        transport=transport,
        quota_fallback_model=quota_fallback_model,
        on_profile_status=on_profile_status if resolved_profiles else None,
    )
