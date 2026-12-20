"""Generate and download one Flow image using the installed gflow CLI."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sysconfig
import tempfile
from dataclasses import dataclass
from pathlib import Path
from random import choice, randint
from threading import Lock
from time import monotonic, sleep, time as wall_time
from typing import Callable, Sequence
from uuid import UUID, uuid4

from PIL import Image

from .image_qc import inspect_image
from .image_generator import NANO_BANANA_3_MODEL


GFLOW_NANO3_MODEL = "nano3"
GFLOW_MODELS = {
    "gemini-3-pro-image": "nano-pro",
    "gemini-nano-banana-2.1": "nano2",
    NANO_BANANA_3_MODEL: "nano3",
    GFLOW_NANO3_MODEL: "nano3",
}
GFLOW_DIRECT_ASPECTS = frozenset({"1:1", "16:9", "9:16", "4:3", "3:4"})
GFLOW_DIRECT_ALL_ASPECT_MODELS = frozenset({"nano2"})
GFLOW_DIRECT_9_16_MODELS = frozenset({"nano3", "nano-pro"})
GFLOW_DIRECT_UPSCALE_SCALES = frozenset({"2k", "4k", "8k"})
GFLOW_RETIRING_MODELS: dict[str, str] = {
    "nano-pro": "2026-12-22",
    "gemini-3-pro-image": "2026-12-22",
}
GFLOW_RESOLUTION = "2K"
GFLOW_MINIMUM_PIXELS = 4_000_000
GFLOW_RETRY_MINUTES = 5
GFLOW_QUOTA_COOLDOWN_MINUTES = 60
GFLOW_RETRIED_PACING_FLOOR_SECONDS = 300
GFLOW_FALLBACK_VERTEX = "vertex"
GFLOW_FALLBACK_LOCAL = "local"
GFLOW_FALLBACK_MODES = (GFLOW_FALLBACK_VERTEX, GFLOW_FALLBACK_LOCAL)
GFLOW_LOCAL_FALLBACK_QUANT = "Q8"
GFLOW_LOCAL_FALLBACK_ENCODER = "Q4"
GFLOW_LOCAL_FALLBACK_RESOLUTION = "4K"
GFLOW_PROFILE_COOLDOWN_FILE = Path("output/stock_manager/gflow_profile_cooldown.json")
GFLOW_PROFILE_PROJECTS_FILE = Path("output/stock_manager/gflow_profile_projects.json")

GFLOW_VISIBILITY_AUTO = "auto"
GFLOW_VISIBILITY_HEADED = "headed"
GFLOW_VISIBILITY_HEADLESS = "headless"
GFLOW_BROWSER_VISIBILITIES = (GFLOW_VISIBILITY_AUTO, GFLOW_VISIBILITY_HEADED, GFLOW_VISIBILITY_HEADLESS)

GFLOW_ENGINE_PLAYWRIGHT = "playwright"
GFLOW_ENGINE_PATCHRIGHT = "patchright"
GFLOW_BROWSER_ENGINES = (GFLOW_ENGINE_PLAYWRIGHT, GFLOW_ENGINE_PATCHRIGHT)

GFLOW_TRANSPORT_AUTO = "auto"
GFLOW_TRANSPORT_UI = "ui_automation"
GFLOW_TRANSPORTS = (GFLOW_TRANSPORT_AUTO, GFLOW_TRANSPORT_UI)

GFLOW_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{0,63}$")
GFLOW_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,128}$")
_HTTP_403_RE = re.compile(
    r"(?:\bhttp\s+403\b|\bstatus(?:_code)?\s*[:=]\s*403\b|\b403\s+forbidden\b|"
    r"\berror\s+403\b|\"code\"\s*:\s*403\b|\btier-?403\b)",
    re.IGNORECASE,
)


def resolve_gflow_model_name(model: str) -> str:
    """Resolve an app model ID or alias into the gflow CLI model name."""
    key = str(model or "").rsplit("/", 1)[-1].strip()
    return GFLOW_MODELS.get(key, key)


def supports_gflow_direct_http(model: str, aspect_ratio: str = "1:1") -> bool:
    """Return True when gflow-cli 0.120+ can serve this model and aspect via fast direct_http."""
    gflow_model = resolve_gflow_model_name(model)
    aspect = str(aspect_ratio or "").strip()
    if gflow_model in GFLOW_DIRECT_ALL_ASPECT_MODELS:
        return aspect in GFLOW_DIRECT_ASPECTS
    if gflow_model in GFLOW_DIRECT_9_16_MODELS:
        return aspect == "9:16"
    return False


def describe_gflow_route_hint(model: str, aspect_ratio: str = "1:1") -> str:
    """Return a concise gflow 0.120+ routing hint for logs and UI notices."""
    gflow_model = resolve_gflow_model_name(model)
    if gflow_model == "nano2":
        return "nano2 · 1:1/16:9/9:16/4:3/3:4 及 2K 放大均走直连 direct_http（推荐）"
    if gflow_model == "nano3":
        if str(aspect_ratio or "").strip() == "9:16":
            return "nano3 · 原生 2K（9:16 走直连 direct_http，其余比例走 UI；1K/2K 配额池分离）"
        return "nano3 · 原生 2K（9:16 直连，1:1/16:9 走 UI；1K/2K 配额池分离）"
    if gflow_model == "nano-pro":
        retires = GFLOW_RETIRING_MODELS.get("nano-pro", "")
        return f"nano-pro · 将于 {retires} 退役，建议改用 Nano Banana 2.1 (直连) 或 Nano Banana 3"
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

    # Prefer a real executable installed in the active Python environment (e.g. .venv/Scripts/gflow.exe)
    # over another real global/uv shim earlier on PATH, while preserving mocked non-file paths in tests.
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

    # If gflow is a uv tool shim (e.g. ~/.local/bin/gflow.exe), inspect uv's gflow-cli tool venv.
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
    """Read unexpired per-profile cooldown entries from disk (also reads legacy single-profile format)."""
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
            if status not in {"cooldown_403", "cooldown_quota", "cooldown_error"}:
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
            default_stage = (
                "Hit 403" if status == "cooldown_403"
                else ("配额耗尽" if status == "cooldown_quota" else "异常冷却")
            )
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

    # Legacy single-profile cooldown file format: {"profile": "...", "until": 123456.0}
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
    """Atomically persist active per-profile error/403 cooldowns so they survive worker restarts."""
    if path is None:
        return
    current_epoch = wall_time() if now_epoch is None else float(now_epoch)
    persisted = read_gflow_profile_cooldowns(path, now_epoch=current_epoch)
    for name, state in states.items():
        if state.in_error_cooldown(now_mono) and state.cooldown_until_epoch and state.cooldown_until_epoch > current_epoch:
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
    """Query `gflow project list --profile <p> --json` (local catalog only, zero browser) for a reusable project ID."""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["GFLOW_CLI_PROFILE"] = profile
    try:
        proc = subprocess.run(
            [executable, "project", "list", "--profile", profile, "--limit", "5", "--json"],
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
    # gflow may emit structlog lines alongside the JSON payload; inspect JSON lines/blocks from the end.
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
                found = _extract_profile_names_from_json(json.loads(text[start:end + 1]))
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
    executable: str | None = None, *, timeout_seconds: int = 15
) -> tuple[tuple[str, ...], str]:
    """Query `gflow auth list` to discover configured local gflow profiles."""
    exe = executable or discover_gflow_executable()
    if not exe:
        return (), "未找到 gflow 可执行文件（请确认已安装 gflow-cli）"
    last_detail = ""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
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
            if cleaned and cleaned not in seen and GFLOW_PROFILE_NAME_RE.fullmatch(cleaned):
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


@dataclass(frozen=True)
class GFlowPacing:
    upscale_min_seconds: int = 5
    upscale_max_seconds: int = 20
    pause_after_images: int = 10
    pause_min_minutes: int = 15
    pause_max_minutes: int = 30
    activity_min_minutes: int = 30
    activity_max_minutes: int = 60
    profile_switch_min_minutes: int = 3
    profile_switch_max_minutes: int = 5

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
            raise ValueError("gflow profile rotation cooldown must have 0 ≤ minimum ≤ maximum (minutes).")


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
        return self.status in {"ready", "cooldown_403", "cooldown_quota", "cooldown_error", "batch_pause", "pacing"}

    def in_error_cooldown(self, now: float) -> bool:
        return (
            self.status in {"cooldown_403", "cooldown_quota", "cooldown_error"}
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
    """A stop request arrived before a Flow request could start or retry."""


class FlowActivityRejected(RuntimeError):
    """Google Flow refused the request with HTTP 403 or unusual activity."""


class FlowModelQuotaReached(RuntimeError):
    """Profile exhausted its quota pool for the selected Flow image model (exit 47)."""


class FlowUploadConsentRequired(RuntimeError):
    """Google Flow requires the account owner to accept upload terms before continuing (exit 46)."""


class FlowCapabilityUnavailable(RuntimeError):
    """Flow refused an unavailable capability or server-side action (exit 22, non-WAF)."""


class FlowThinkingControlUnavailable(RuntimeError):
    """Flow could not apply the requested thinking level before submission."""


class FlowImageModelUnavailable(RuntimeError):
    """Flow's model picker refused the explicitly selected image model."""


class FlowSubmitUncertain(RuntimeError):
    """The generation request may already have created an image in Flow."""

    PREFIX = "Check the Flow project before retrying this asset."


class FlowPatchrightUnavailable(RuntimeError):
    """Requested patchright browser engine is not installed in the gflow environment (exit 24)."""


class GFlowImages:
    def __init__(self, model: str, *, redact=str, pacing=GFlowPacing(), should_stop=lambda: False,
                 on_defer=lambda: None, allow_fallback: bool = True,
                 fallback_mode: str = GFLOW_FALLBACK_VERTEX,
                 profiles: Sequence[str] | str | None = None,
                 cooldown_path: Path | None = None,
                 project_store_path: Path | None = None,
                 browser_visibility: str = GFLOW_VISIBILITY_AUTO,
                 browser_engine: str = GFLOW_ENGINE_PLAYWRIGHT,
                 transport: str = GFLOW_TRANSPORT_AUTO,
                 on_profile_status: Callable[[list[dict]], None] | None = None):
        if fallback_mode not in GFLOW_FALLBACK_MODES:
            raise ValueError(f"Unsupported gflow fallback mode: {fallback_mode!r}")
        if browser_visibility not in GFLOW_BROWSER_VISIBILITIES:
            raise ValueError(f"Unsupported gflow browser visibility: {browser_visibility!r}")
        if browser_engine not in GFLOW_BROWSER_ENGINES:
            raise ValueError(f"Unsupported gflow browser engine: {browser_engine!r}")
        if transport not in GFLOW_TRANSPORTS:
            raise ValueError(f"Unsupported gflow transport: {transport!r}")
        self.model = GFLOW_MODELS[model]
        self._model_error: FlowImageModelUnavailable | None = None
        self.redact = redact
        self.pacing = pacing
        self.should_stop = should_stop
        self.on_defer = on_defer
        self.allow_fallback = allow_fallback and model != GFLOW_NANO3_MODEL
        self.fallback_mode = fallback_mode
        self.profiles: tuple[str, ...] = parse_gflow_profiles(profiles)
        self.cooldown_path = cooldown_path
        self.project_store_path = project_store_path
        self.browser_visibility = browser_visibility
        self.browser_engine = browser_engine
        self._effective_browser_engine = browser_engine
        self.transport = transport
        self.on_profile_status = on_profile_status
        self.last_used_profile: str | None = None
        self._executable = discover_gflow_executable()
        self._lock = Lock()
        self._retry_at: float | None = None
        self._finished_since_pause = 0
        self._pause_until = 0.0
        self._next_profile_switch_at = 0.0
        self._thinking_control_unavailable: set[str | None] = set()
        self._upscale_profile_flag_unsupported = False
        self._upscale_json_flag_unsupported = False
        self._project_flag_unsupported = False
        self._project_name_flag_unsupported = False
        self._retiring_model_warned = False
        self._profile_projects: dict[str, str] = (
            read_gflow_profile_projects(project_store_path) if project_store_path is not None else {}
        )
        self._profile_project_probed: set[str] = set()
        self._profile_states: dict[str, GFlowProfileState] = {
            name: GFlowProfileState(name=name, project_id=self._profile_projects.get(name, ""))
            for name in self.profiles
        }
        if self._profile_states and self.cooldown_path is not None:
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
                state.consecutive_403 = int(entry.get("consecutive_403") or (max(1, state.hits_403) if state.status == "cooldown_403" else 0))
                state.backoff_multiplier = int(entry.get("backoff_multiplier") or max(1, min(state.consecutive_403, 4)))
                state.last_stage = str(entry.get("last_stage") or "Hit 403")
                state.last_error = str(entry.get("last_error") or "")

    def _choose_per_profile_pacing_seconds(self, *, retried: bool = False) -> int:
        min_sec = self.pacing.profile_switch_min_minutes * 60
        max_sec = self.pacing.profile_switch_max_minutes * 60
        delay = randint(min_sec, max_sec) if max_sec > 0 else 0
        if retried:
            delay = max(delay, GFLOW_RETRIED_PACING_FLOOR_SECONDS)
        return delay

    def _warn_if_retiring_model(self, progress) -> None:
        if self._retiring_model_warned:
            return
        retires_on = GFLOW_RETIRING_MODELS.get(self.model)
        if retires_on:
            self._retiring_model_warned = True
            progress(
                f"gflow deprecation warning: model '{self.model}' (GEM_PIX_2) retires on {retires_on}; "
                "switch to 'gemini-nano-banana-2.1' (nano2, direct_http + 2K upscale) "
                "or 'gemini-nano-banana-3' (nano3, native 2K)."
            )

    def _resolve_thinking_args(
        self,
        thinking_level: str | None,
        *,
        aspect_ratio: str,
        profile: str | None,
        progress,
    ) -> list[str]:
        if not thinking_level or profile in self._thinking_control_unavailable:
            return []
        if self.transport == GFLOW_TRANSPORT_AUTO and supports_gflow_direct_http(self.model, aspect_ratio):
            prof_tag = f" [profile={profile}]" if profile else ""
            progress(
                f"image source=gflow{prof_tag}: omitting --thinking-level {thinking_level} "
                f"for {self.model} ({aspect_ratio}) to keep fast direct_http route "
                "(set transport=ui_automation to force thinking-level control)"
            )
            return []
        level = thinking_level.lower()
        return ["--thinking-level", "low" if level == "minimal" else level]

    def _schedule_profile_switch_cooldown(self, now: float) -> int:
        min_sec = self.pacing.profile_switch_min_minutes * 60
        max_sec = self.pacing.profile_switch_max_minutes * 60
        if max_sec <= 0:
            self._next_profile_switch_at = 0.0
            return 0
        delay = randint(min_sec, max_sec)
        self._next_profile_switch_at = now + delay
        return delay

    def _wait_for_profile_switch(self, *, asset_id: str, progress, on_wait, reason: str = "") -> None:
        deadline = self._next_profile_switch_at
        if not deadline:
            return
        now = monotonic()
        remaining = deadline - now
        if remaining <= 0:
            self._next_profile_switch_at = 0.0
            return
        mins, secs = divmod(max(1, int(round(remaining))), 60)
        label = f"gflow 轮转冷却 · {reason}" if reason else "gflow 轮转冷却 · 等待切换下一个 profile"
        if not self.should_stop():
            progress(
                f"gflow profile rotation cooldown: waiting {mins}m{secs:02d}s "
                f"before switching profile for {asset_id}"
            )
        on_wait("rotation", label, deadline)
        try:
            self._wait_until(deadline)
        finally:
            on_wait("rotation", "", None)
        self._next_profile_switch_at = 0.0

    def _save_profile_cooldowns(self, now_mono: float, progress=None) -> None:
        if self.cooldown_path is None or not self._profile_states:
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
        return [state.to_dict(now) for state in self._profile_states.values()]

    def _emit_profile_status(self) -> None:
        if self.on_profile_status is not None and self._profile_states:
            now = monotonic()
            self.on_profile_status([state.to_dict(now) for state in self._profile_states.values()])

    def _refresh_profiles(self, now: float, progress=None) -> bool:
        recovered = False
        recovered_from_error = False
        for state in self._profile_states.values():
            prev_status = state.status
            if state.refresh_if_expired(now):
                recovered = True
                if prev_status in {"cooldown_403", "cooldown_quota", "cooldown_error"}:
                    recovered_from_error = True
                if progress is not None:
                    reason = {
                        "cooldown_403": "403 cooldown",
                        "cooldown_quota": "model quota cooldown",
                        "batch_pause": "batch pause",
                        "pacing": "per-profile rest",
                    }.get(prev_status, "cooldown")
                    progress(f"gflow profile [{state.name}] {reason} ended; available again")
        if recovered_from_error:
            self._save_profile_cooldowns(now, progress=progress)
        if recovered:
            self._emit_profile_status()
        return recovered

    def _all_profiles_unhealthy(self, now: float) -> bool:
        if not self._profile_states:
            return False
        return all(state.in_error_cooldown(now) for state in self._profile_states.values())

    @property
    def switched_to_local(self) -> bool:
        if not (self.allow_fallback and self.fallback_mode == GFLOW_FALLBACK_LOCAL):
            return False
        if self._profile_states:
            return self._all_profiles_unhealthy(monotonic())
        return self._retry_at is not None and monotonic() < self._retry_at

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
        if profile:
            env["GFLOW_CLI_PROFILE"] = profile
        if self.browser_visibility != GFLOW_VISIBILITY_AUTO:
            env["GFLOW_CLI_BROWSER_VISIBILITY"] = self.browser_visibility
        if self._effective_browser_engine != GFLOW_ENGINE_PLAYWRIGHT:
            env["GFLOW_CLI_BROWSER_ENGINE"] = self._effective_browser_engine
        elif self.browser_engine == GFLOW_ENGINE_PATCHRIGHT:
            # Explicit downgrade after exit 24 must override any shell-level patchright env var.
            env["GFLOW_CLI_BROWSER_ENGINE"] = GFLOW_ENGINE_PLAYWRIGHT
        if self.transport != GFLOW_TRANSPORT_AUTO:
            env["GFLOW_CLI_TRANSPORT"] = self.transport
        return env

    def _run(self, stage: str, *args: str, profile: str | None = None) -> str:
        if self._executable is None:
            raise RuntimeError("gflow executable was not found")
        timeout = 300 if self.model == "nano3" and stage == "gflow generation" else 180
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
            if stage == "gflow generation":
                raise FlowSubmitUncertain(f"{FlowSubmitUncertain.PREFIX}\n{message}") from exc
            raise RuntimeError(message) from exc
        if result.returncode:
            output = " ".join(f"{result.stderr} {result.stdout}".split())
            message = f"{stage} failed (exit {result.returncode}){self._error_output(result.stderr, result.stdout)}"
            if stage == "gflow generation" and result.returncode == 9 and (
                re.search(r'"next_action"\s*:\s*"reconcile"', output) or "of clicking submit" in output
            ):
                raise FlowSubmitUncertain(f"{FlowSubmitUncertain.PREFIX}\n{message}")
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
            if result.returncode == 11 and "renders no thinking-level control for image model" in output:
                raise FlowThinkingControlUnavailable(message)
            if (stage == "gflow generation" and result.returncode == 11
                    and re.search(r"image model ['\"].+?['\"] matched 0 entries on the migrated host", output)):
                self._model_error = FlowImageModelUnavailable(message)
                raise self._model_error
            raise RuntimeError(message)
        return result.stdout

    def _run_with_engine_fallback(self, stage: str, *args: str, profile: str | None = None, progress=None) -> str:
        def _invoke() -> str:
            if profile is None:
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
                    'gflow patchright engine is not installed in gflow\'s environment (exit 24); '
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
        if profile not in self._profile_project_probed and self._executable is not None:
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
                    progress(f"gflow profile [{profile}]: reusing standing project {found}")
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
            progress(f"gflow profile [{profile}]: pinned standing project {clean} for future generations")
        return clean

    def _capture_profile_project(self, state: GFlowProfileState, *, progress=None) -> str | None:
        if self.project_store_path is None or self._executable is None:
            return None
        profile = state.name
        found = discover_gflow_profile_project(self._executable, profile)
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
                progress(f"gflow profile [{profile}]: cleared stale standing project {old}; will create/refresh on retry")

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

    def _wait_until(self, deadline: float) -> None:
        while not self.should_stop():
            remaining = deadline - monotonic() if deadline else 0
            if remaining <= 0:
                return
            sleep(min(remaining, 1))
        self.on_defer()
        raise GFlowDeferred()

    def _run_with_activity_retry(self, operation, stage, *args, progress, on_result, on_wait) -> str:
        try:
            return self._run_with_engine_fallback(stage, *args, progress=progress)
        except FlowActivityRejected as exc:
            if self.allow_fallback and self.fallback_mode == GFLOW_FALLBACK_LOCAL:
                raise
            if on_result is not None:
                on_result(operation, "failed")
            minutes = randint(self.pacing.activity_min_minutes, self.pacing.activity_max_minutes)
            progress(f"gflow unusual activity: waiting {minutes} minutes before retrying {stage}; {self.redact(exc)}")
            deadline = monotonic() + minutes * 60
            on_wait("activity", f"Unusual activity · waiting to retry {stage}", deadline)
            try:
                self._wait_until(deadline)
            finally:
                on_wait("activity", "", None)
            progress(f"gflow unusual activity pause ended; retrying {stage}")
            return self._run_with_engine_fallback(stage, *args, progress=progress)

    def _run_profile_upscale(
        self, media_id: str, scale: str, folder: str, profile: str, *, project_id: str | None = None, progress=None
    ) -> str:
        def _build_args() -> list[str]:
            cmd = ["upscale", media_id, "--scale", scale, "--out", folder]
            if not self._upscale_json_flag_unsupported:
                cmd.append("--json")
            if not self._upscale_profile_flag_unsupported:
                cmd.extend(("--profile", profile))
            if project_id and not self._project_flag_unsupported:
                cmd.extend(("--project", project_id))
            return cmd

        for _ in range(4):
            try:
                return self._run_with_engine_fallback(
                    "gflow 2K upscale", *_build_args(), profile=profile, progress=progress
                )
            except RuntimeError as exc:
                if not self._upscale_json_flag_unsupported and self._is_unknown_option(exc, "--json"):
                    self._upscale_json_flag_unsupported = True
                    continue
                if not self._upscale_profile_flag_unsupported and self._is_unknown_option(exc, "--profile"):
                    self._upscale_profile_flag_unsupported = True
                    continue
                if project_id and not self._project_flag_unsupported and self._is_unknown_option(exc, "--project"):
                    self._project_flag_unsupported = True
                    continue
                raise
        return self._run_with_engine_fallback(
            "gflow 2K upscale", *_build_args(), profile=profile, progress=progress
        )

    def _generation_output_args(self, folder: str) -> list[str]:
        if self.model == "nano3":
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
        stage_label: str,
        aspect_ratio: str,
        state: GFlowProfileState | None,
        progress,
    ) -> bool:
        prof_tag = f" [profile={state.name}]" if state is not None else ""
        if state is not None:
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
            and supports_gflow_direct_http(self.model, aspect_ratio)
        ):
            progress(
                f"image source=gflow{prof_tag}: notice — expected direct_http for {self.model} ({aspect_ratio}), "
                "but gflow fell back to UI automation"
            )
        if meta.retried:
            progress(
                f"image source=gflow{prof_tag}: early WAF warning — gflow retried via headed fallback on {stage_label}; "
                "adding extra per-profile pacing cushion"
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
                progress(f"image source=gflow [profile={profile}{probe_tag}{proj_tag}]: generating with {self.model}")
                thinking = self._resolve_thinking_args(
                    thinking_level, aspect_ratio=aspect_ratio, profile=profile, progress=progress
                )
                operation = "image_generation"

                def _build_t2i_args(use_project: str | None, use_thinking: list[str], use_project_name: bool) -> list[str]:
                    cmd = [
                        "t2i", "--model", self.model, "--aspect", aspect_ratio,
                        "--count", "1", "--json", *self._generation_output_args(folder),
                        "--profile", profile,
                    ]
                    if use_project and not self._project_flag_unsupported:
                        cmd.extend(("--project", use_project))
                    elif (
                        use_project_name
                        and self.project_store_path is not None
                        and not self._project_name_flag_unsupported
                    ):
                        cmd.extend(("--project-name", f"stock-batch-{profile}"))
                    cmd.extend(use_thinking)
                    cmd.extend(("--", prompt))
                    return cmd

                def _exec_t2i(use_thinking: list[str]) -> str:
                    nonlocal project_id
                    try:
                        return self._run_with_engine_fallback(
                            "gflow generation",
                            *_build_t2i_args(project_id, use_thinking, use_project_name=project_id is None),
                            profile=profile,
                            progress=progress,
                        )
                    except RuntimeError as exc:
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
                                    FlowUploadConsentRequired,
                                    FlowCapabilityUnavailable,
                                    FlowThinkingControlUnavailable,
                                    FlowImageModelUnavailable,
                                    FlowSubmitUncertain,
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

                try:
                    result = _exec_t2i(thinking)
                except FlowThinkingControlUnavailable as exc:
                    if not thinking:
                        raise
                    if on_result is not None:
                        on_result(operation, "failed")
                    self._thinking_control_unavailable.add(profile)
                    progress(f"{exc}\nretrying gflow [profile={profile}] without --thinking-level")
                    self._wait_until(0)
                    result = _exec_t2i([])
                meta = parse_gflow_generation_output(result)
                if not meta.media_id:
                    raise RuntimeError("gflow did not return a single image ID")
                media_id = meta.media_id
                self._record_run_telemetry(
                    meta, stage_label="t2i", aspect_ratio=aspect_ratio, state=state, progress=progress
                )
                if on_result is not None:
                    on_result(operation, "succeeded")
                operation = None
                if self.project_store_path is not None and not project_id:
                    if meta.project_id:
                        project_id = self._pin_profile_project(state, meta.project_id, progress=progress)
                    else:
                        project_id = self._capture_profile_project(state, progress=progress)

                if self.model == "nano3":
                    return self._read_2k_image(asset_id, aspect_ratio, list(Path(folder).glob("original.*")), "2K original")

                delay = randint(self.pacing.upscale_min_seconds, self.pacing.upscale_max_seconds)
                progress(f"image source=gflow [profile={profile}]: waiting {delay} seconds before 2K upscale")
                if delay:
                    state.last_stage = f"等待 2K 放大 ({delay}s)"
                    self._emit_profile_status()
                    on_wait("upscale", f"gflow [{profile}] · waiting before 2K upscale", monotonic() + delay)
                    try:
                        sleep(delay)
                    finally:
                        on_wait("upscale", "", None)
                state.last_stage = "2K 放大中"
                self._emit_profile_status()
                progress(f"image source=gflow [profile={profile}]: downloading the 2K upscale")
                scale = GFLOW_RESOLUTION.lower()
                operation = "image_upscale"
                upscale_stdout = self._run_profile_upscale(
                    media_id, scale, folder, profile, project_id=project_id, progress=progress
                )
                upscale_meta = parse_gflow_generation_output(upscale_stdout)
                self._record_run_telemetry(
                    upscale_meta, stage_label="2K upscale", aspect_ratio=aspect_ratio, state=state, progress=progress
                )
                files = list(Path(folder).glob(f"images/*/{media_id}_{scale}.*"))
                if not files and upscale_meta.path and Path(upscale_meta.path).is_file():
                    files = [Path(upscale_meta.path)]
                image_bytes = self._read_2k_image(asset_id, aspect_ratio, files, "2K upscale")
        except GFlowDeferred:
            state.status = "ready"
            state.last_stage = "已停止"
            self._emit_profile_status()
            raise
        except (OSError, RuntimeError, ValueError):
            if on_result is not None and operation is not None and self._executable is not None:
                on_result(operation, "failed")
            raise
        if on_result is not None and operation is not None:
            on_result(operation, "succeeded")
        return image_bytes

    def _wait_for_resting_profiles(
        self,
        resting: list[GFlowProfileState],
        *,
        asset_id: str,
        now: float,
        progress,
        on_wait,
    ) -> float:
        earliest_state = min(
            (s for s in resting if s.cooldown_until is not None),
            key=lambda s: float(s.cooldown_until),
        )
        earliest = float(earliest_state.cooldown_until)
        remaining = earliest - now
        if remaining > 0:
            is_pacing = earliest_state.status == "pacing"
            wait_kind = "rotation" if is_pacing else "batch"
            mins, secs = divmod(max(1, int(round(remaining))), 60)
            if not self.should_stop():
                if is_pacing:
                    progress(
                        f"gflow per-profile rest: waiting {mins}m{secs:02d}s "
                        f"for profile [{earliest_state.name}] to become ready for {asset_id}"
                    )
                else:
                    progress(f"gflow batch pause: waiting {remaining:.0f} seconds for a resting profile")
            label = (
                f"gflow 间隔休息 · 等待 {earliest_state.name} 就绪"
                if is_pacing
                else "gflow batch pause · waiting for profile"
            )
            on_wait(wait_kind, label, earliest)
            try:
                self._wait_until(earliest)
            finally:
                on_wait(wait_kind, "", None)
        now = monotonic()
        self._refresh_profiles(now, progress=progress)
        return now

    def _generate_multi_profile(
        self,
        *,
        asset_id: str,
        prompt: str,
        aspect_ratio: str,
        thinking_level: str | None,
        progress,
        on_result,
        begin,
        on_wait,
    ) -> bytes | None:
        now = monotonic()
        self._refresh_profiles(now, progress=progress)
        self._wait_until(0)

        # Honor any explicit external rotation deadline unless every profile is already in error cooldown.
        if (
            self._executable is not None
            and self._next_profile_switch_at > now
            and not self._all_profiles_unhealthy(now)
        ):
            self._wait_for_profile_switch(
                asset_id=asset_id,
                progress=progress,
                on_wait=on_wait,
                reason="等待流转到下一个 profile",
            )
            now = monotonic()
            self._refresh_profiles(now, progress=progress)

        # If no profile is immediately ready, but some are only in voluntary per-profile pacing or batch pause,
        # wait for the earliest resting profile to expire instead of falling back unnecessarily.
        ready_now = [s for s in self._profile_states.values() if s.is_ready(now)]
        if not ready_now:
            resting = [
                s for s in self._profile_states.values()
                if s.in_pacing_cooldown(now) or s.in_batch_pause(now)
            ]
            if resting:
                now = self._wait_for_resting_profiles(
                    resting, asset_id=asset_id, now=now, progress=progress, on_wait=on_wait
                )

        begin()
        if self._executable is None:
            exc = RuntimeError("gflow executable was not found")
            if not self.allow_fallback:
                progress(f"{self.redact(exc)}\nVertex AI fallback disabled (--gflow-only); failing asset.")
                raise exc
            fallback = (
                f"gflow executable missing; using local MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT} "
                f"(Encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, {GFLOW_LOCAL_FALLBACK_RESOLUTION}) for {asset_id}"
                if self.fallback_mode == GFLOW_FALLBACK_LOCAL
                else f"gflow executable missing; using Vertex AI API for {asset_id}"
            )
            progress(f"{self.redact(exc)}\n{fallback}")
            return None

        tried: set[str] = set()
        last_exc: Exception | None = None
        total_profiles = len(self._profile_states)

        while True:
            self._wait_until(0)
            now = monotonic()
            self._refresh_profiles(now, progress=progress)
            candidates = [
                state for state in self._profile_states.values()
                if state.name not in tried and state.is_ready(now)
            ]
            if not candidates:
                resting_untried = [
                    state for state in self._profile_states.values()
                    if state.name not in tried and (state.in_pacing_cooldown(now) or state.in_batch_pause(now))
                ]
                if resting_untried:
                    self._wait_for_resting_profiles(
                        resting_untried, asset_id=asset_id, now=now, progress=progress, on_wait=on_wait
                    )
                    continue
                self._emit_profile_status()
                if not self.allow_fallback:
                    if last_exc is not None:
                        progress(f"{self.redact(last_exc)}\nFallback disabled (--gflow-only); failing asset.")
                        raise last_exc
                    raise RuntimeError("All gflow profiles are in cooldown and fallback is disabled")
                soonest = min(
                    (s.cooldown_until - now for s in self._profile_states.values()
                     if s.cooldown_until is not None and s.cooldown_until > now),
                    default=0.0,
                )
                soonest_note = f" (earliest profile recovers in ~{max(1, round(soonest / 60))} min)" if soonest > 0 else ""
                if self.fallback_mode == GFLOW_FALLBACK_LOCAL:
                    progress(
                        f"All {total_profiles} gflow profile(s) unavailable/cooling down{soonest_note}; "
                        f"falling back to local MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT} "
                        f"(text encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, {GFLOW_LOCAL_FALLBACK_RESOLUTION}) "
                        f"for {asset_id}"
                    )
                else:
                    progress(
                        f"All {total_profiles} gflow profile(s) unavailable/cooling down{soonest_note}; "
                        f"falling back to Vertex AI API for {asset_id}"
                    )
                return None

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
            except (FlowImageModelUnavailable, FlowSubmitUncertain, FlowUploadConsentRequired) as exc:
                chosen.status = "ready"
                if isinstance(exc, FlowUploadConsentRequired):
                    chosen.last_stage = "需确认上传条款"
                elif isinstance(exc, FlowSubmitUncertain):
                    chosen.last_stage = "待核对 Flow 结果"
                else:
                    chosen.last_stage = "模型不可用"
                self._emit_profile_status()
                raise
            except FlowModelQuotaReached as exc:
                last_exc = exc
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
                    1 for s in self._profile_states.values()
                    if s.name not in tried and (s.is_ready(now) or s.in_pacing_cooldown(now))
                )
                self._emit_profile_status()
                if remaining_ready > 0:
                    progress(
                        f"gflow profile [{chosen.name}] reached {self.model} quota (exit 47); "
                        f"cooling down {GFLOW_QUOTA_COOLDOWN_MINUTES} min. "
                        f"Switching immediately to remaining {remaining_ready} healthy profile(s) for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                else:
                    progress(
                        f"gflow profile [{chosen.name}] reached {self.model} quota (exit 47); "
                        f"cooling down {GFLOW_QUOTA_COOLDOWN_MINUTES} min. "
                        f"No healthy gflow profiles left for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                continue
            except FlowActivityRejected as exc:
                last_exc = exc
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
                remaining_ready = sum(
                    1 for s in self._profile_states.values()
                    if s.name not in tried and (s.is_ready(now) or s.in_pacing_cooldown(now))
                )
                self._emit_profile_status()
                backoff_note = (
                    f" ({multiplier}× backoff after failed probe)" if was_probe
                    else (f" ({multiplier}× backoff)" if multiplier > 1 else "")
                )
                if remaining_ready > 0:
                    progress(
                        f"gflow profile [{chosen.name}] hit 403 / unusual activity{backoff_note}; "
                        f"cooling down {minutes} min. "
                        f"Switching to remaining {remaining_ready} healthy profile(s) for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                else:
                    progress(
                        f"gflow profile [{chosen.name}] hit 403 / unusual activity{backoff_note}; "
                        f"cooling down {minutes} min. "
                        f"No healthy gflow profiles left for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                continue
            except (OSError, RuntimeError, ValueError) as exc:
                last_exc = exc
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
                    1 for s in self._profile_states.values()
                    if s.name not in tried and (s.is_ready(now) or s.in_pacing_cooldown(now))
                )
                self._emit_profile_status()
                if remaining_ready > 0:
                    progress(
                        f"gflow profile [{chosen.name}] failed; cooling down {GFLOW_RETRY_MINUTES} min. "
                        f"Switching to remaining {remaining_ready} healthy profile(s) for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                else:
                    progress(
                        f"gflow profile [{chosen.name}] failed; cooling down {GFLOW_RETRY_MINUTES} min. "
                        f"No healthy gflow profiles left for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                continue

            # Success!
            now = monotonic()
            was_probe = chosen.needs_probe
            retried_this_call = chosen.retried_hits > retried_before
            self.last_used_profile = chosen.name
            chosen.succeeded += 1
            chosen.consecutive_403 = 0
            chosen.backoff_multiplier = 1
            chosen.needs_probe = False
            chosen.last_error = ""
            if was_probe:
                progress(f"gflow profile [{chosen.name}] post-403 probe succeeded on {asset_id}; back to healthy")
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
                        progress(
                            f"gflow profile [{chosen.name}] completed {self.pacing.pause_after_images} images "
                            f"with 2K upscale; resting this profile for {minutes} minutes"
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
                        f"gflow profile [{chosen.name}] finished {asset_id}; "
                        f"resting this profile for {mins}m{secs:02d}s "
                        "(other ready profiles can continue immediately)"
                    )
                else:
                    chosen.status = "ready"
                    chosen.last_stage = "正常"
            self._emit_profile_status()
            return image_bytes

    def generate(self, *, asset_id, prompt, aspect_ratio, thinking_level, progress, on_result=None,
                 begin=lambda: None, on_wait=lambda *_: None) -> bytes | None:
        # Serialize CLI operations across worker threads so profile selection,
        # cooldown transitions, and local gflow catalog writes never race.
        with self._lock:
            if self._model_error is not None:
                raise FlowImageModelUnavailable(str(self._model_error))
            if self._profile_states:
                return self._generate_multi_profile(
                    asset_id=asset_id,
                    prompt=prompt,
                    aspect_ratio=aspect_ratio,
                    thinking_level=thinking_level,
                    progress=progress,
                    on_result=on_result,
                    begin=begin,
                    on_wait=on_wait,
                )
            remaining = self._pause_until - monotonic() if self._pause_until else 0
            if remaining > 0 and not self.should_stop():
                progress(f"gflow batch pause: waiting {remaining:.0f} seconds before the next image")
            self._wait_until(self._pause_until)
            self._pause_until = 0.0
            begin()
            retrying = self._retry_at is not None
            if self._retry_at is not None:
                if monotonic() < self._retry_at:
                    if not self.allow_fallback:
                        raise RuntimeError("gflow is paused/in cooldown and Vertex AI fallback is disabled")
                    return None
                progress("gflow cooldown ended; testing generation and 2K upscale on this image")
            operation = None
            try:
                with tempfile.TemporaryDirectory(prefix="stock-gflow-") as folder:
                    self._warn_if_retiring_model(progress)
                    progress(f"image source=gflow: generating with {self.model}")
                    thinking = self._resolve_thinking_args(
                        thinking_level, aspect_ratio=aspect_ratio, profile=None, progress=progress
                    )
                    operation = "image_generation"
                    generation_args = (
                        operation, "gflow generation", "t2i", "--model", self.model, "--aspect", aspect_ratio,
                        "--count", "1", "--json", *self._generation_output_args(folder),
                    )
                    try:
                        result = self._run_with_activity_retry(
                            *generation_args, *thinking, "--", prompt, progress=progress, on_result=on_result,
                            on_wait=on_wait,
                        )
                    except FlowThinkingControlUnavailable as exc:
                        if not thinking:
                            raise
                        if on_result is not None:
                            on_result(operation, "failed")
                        self._thinking_control_unavailable.add(None)
                        progress(f"{exc}\nretrying gflow without --thinking-level")
                        self._wait_until(0)
                        result = self._run_with_activity_retry(
                            *generation_args, "--", prompt, progress=progress, on_result=on_result,
                            on_wait=on_wait,
                        )
                    meta = parse_gflow_generation_output(result)
                    if not meta.media_id:
                        raise RuntimeError("gflow did not return a single image ID")
                    media_id = meta.media_id
                    self._record_run_telemetry(
                        meta, stage_label="t2i", aspect_ratio=aspect_ratio, state=None, progress=progress
                    )
                    if on_result is not None:
                        on_result(operation, "succeeded")
                    operation = None
                    if self.model == "nano3":
                        image_bytes = self._read_2k_image(asset_id, aspect_ratio, list(Path(folder).glob("original.*")), "2K original")
                    else:
                        delay = randint(self.pacing.upscale_min_seconds, self.pacing.upscale_max_seconds)
                        progress(f"image source=gflow: waiting {delay} seconds before 2K upscale")
                        if delay:
                            on_wait("upscale", "gflow · waiting before 2K upscale", monotonic() + delay)
                            try:
                                sleep(delay)
                            finally:
                                on_wait("upscale", "", None)
                        progress("image source=gflow: downloading the 2K upscale")
                        scale = GFLOW_RESOLUTION.lower()
                        operation = "image_upscale"
                        upscale_args = ["upscale", media_id, "--scale", scale, "--out", folder]
                        if not self._upscale_json_flag_unsupported:
                            upscale_args.append("--json")
                        try:
                            upscale_stdout = self._run_with_activity_retry(
                                operation, "gflow 2K upscale", *upscale_args,
                                progress=progress, on_result=on_result, on_wait=on_wait,
                            )
                        except RuntimeError as exc:
                            if not self._upscale_json_flag_unsupported and self._is_unknown_option(exc, "--json"):
                                self._upscale_json_flag_unsupported = True
                                upscale_stdout = self._run_with_activity_retry(
                                    operation, "gflow 2K upscale", "upscale", media_id, "--scale", scale, "--out", folder,
                                    progress=progress, on_result=on_result, on_wait=on_wait,
                                )
                            else:
                                raise
                        upscale_meta = parse_gflow_generation_output(upscale_stdout)
                        self._record_run_telemetry(
                            upscale_meta, stage_label="2K upscale", aspect_ratio=aspect_ratio, state=None, progress=progress
                        )
                        files = list(Path(folder).glob(f"images/*/{media_id}_{scale}.*"))
                        if not files and upscale_meta.path and Path(upscale_meta.path).is_file():
                            files = [Path(upscale_meta.path)]
                        image_bytes = self._read_2k_image(asset_id, aspect_ratio, files, "2K upscale")
            except (OSError, RuntimeError, ValueError) as exc:
                if on_result is not None and operation is not None and self._executable is not None:
                    on_result(operation, "failed")
                if isinstance(exc, (FlowImageModelUnavailable, FlowSubmitUncertain, FlowUploadConsentRequired)):
                    raise
                if not self.allow_fallback:
                    if self._executable is None or isinstance(exc, (FlowActivityRejected, FlowModelQuotaReached)):
                        self._retry_at = float("inf")
                    progress(f"{self.redact(exc)}\nVertex AI fallback disabled (--gflow-only); failing asset.")
                    raise
                if self.fallback_mode == GFLOW_FALLBACK_LOCAL:
                    self._retry_at = float("inf")
                    fallback = (
                        "gflow failed; switching directly to local image generation "
                        f"(MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT}, text encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, "
                        f"{GFLOW_LOCAL_FALLBACK_RESOLUTION}) for the rest of this run"
                    )
                elif self._executable is None or isinstance(exc, (FlowActivityRejected, FlowModelQuotaReached)):
                    self._retry_at = float("inf")
                    reason = (
                        f"gflow model '{self.model}' quota reached (exit 47); "
                        if isinstance(exc, FlowModelQuotaReached)
                        else ""
                    )
                    fallback = f"{reason}gflow paused for the rest of this run; using Vertex AI API"
                else:
                    self._retry_at = monotonic() + GFLOW_RETRY_MINUTES * 60
                    fallback = (f"using Vertex AI API during a {GFLOW_RETRY_MINUTES}-minute cooldown; "
                                "the next new image after cooldown will try gflow")
                    on_wait("cooldown", "gflow cooldown · Vertex AI in use", self._retry_at)
                progress(f"{self.redact(exc)}\n{fallback}")
                return None
            if on_result is not None and operation is not None:
                on_result(operation, "succeeded")
            self._retry_at = None
            if retrying:
                progress("gflow recovered; resuming gflow for new images")
            if self.pacing.pause_after_images:
                self._finished_since_pause += 1
                if self._finished_since_pause == self.pacing.pause_after_images:
                    minutes = randint(self.pacing.pause_min_minutes, self.pacing.pause_max_minutes)
                    if minutes:
                        self._pause_until = monotonic() + minutes * 60
                        on_wait("batch", "gflow batch pause · before the next image", self._pause_until)
                    self._finished_since_pause = 0
                    image_stage = "native 2K images" if self.model == "nano3" else "images with 2K upscale"
                    progress(f"gflow completed {self.pacing.pause_after_images} {image_stage}; "
                             f"pausing new gflow images for {minutes} minutes")
            return image_bytes
