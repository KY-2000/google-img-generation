"""Generate and download one Flow image using the installed gflow CLI."""
from __future__ import annotations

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


GFLOW_MODELS = {"gemini-3-pro-image": "nano-pro", "gemini-nano-banana-2.1": "nano2"}
GFLOW_RESOLUTION = "2K"
GFLOW_MINIMUM_PIXELS = 4_000_000
GFLOW_RETRY_MINUTES = 5
GFLOW_FALLBACK_VERTEX = "vertex"
GFLOW_FALLBACK_LOCAL = "local"
GFLOW_FALLBACK_MODES = (GFLOW_FALLBACK_VERTEX, GFLOW_FALLBACK_LOCAL)
GFLOW_LOCAL_FALLBACK_QUANT = "Q8"
GFLOW_LOCAL_FALLBACK_ENCODER = "Q4"
GFLOW_LOCAL_FALLBACK_RESOLUTION = "4K"
GFLOW_PROFILE_COOLDOWN_FILE = Path("output/stock_manager/gflow_profile_cooldown.json")

GFLOW_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]{0,63}$")
_HTTP_403_RE = re.compile(
    r"(?:\bhttp\s+403\b|\bstatus(?:_code)?\s*[:=]\s*403\b|\b403\s+forbidden\b|"
    r"\berror\s+403\b|\"code\"\s*:\s*403\b|\btier-?403\b)",
    re.IGNORECASE,
)


def discover_gflow_executable() -> str | None:
    """Locate the installed gflow CLI executable across PATH, venv scripts, and uv bin."""
    executable = shutil.which("gflow")
    if executable is not None:
        return executable
    script_name = "gflow.exe" if os.name == "nt" else "gflow"
    installed_executable = Path(sysconfig.get_path("scripts")) / script_name
    if installed_executable.is_file():
        return str(installed_executable)
    windows_uv_executable = Path.home() / ".local/bin/gflow.exe"
    if windows_uv_executable.is_file():
        return str(windows_uv_executable)
    return None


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
            if status not in {"cooldown_403", "cooldown_error"}:
                status = "cooldown_403"
            try:
                hits_403 = max(0, int(entry.get("hits_403") or (1 if status == "cooldown_403" else 0)))
            except (TypeError, ValueError):
                hits_403 = 1 if status == "cooldown_403" else 0
            result[name] = {
                "status": status,
                "until": until,
                "hits_403": hits_403,
                "last_stage": str(entry.get("last_stage") or ("Hit 403" if status == "cooldown_403" else "异常冷却")),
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
                "last_stage": state.last_stage,
                "last_error": state.last_error,
            }
        else:
            persisted.pop(name, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    temporary.write_text(json.dumps({"profiles": persisted}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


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
    for args, is_json in ((("auth", "list", "--json"), True), (("auth", "list"), False)):
        try:
            proc = subprocess.run(
                [exe, *args],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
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
    """Return True when gflow output/exit code signals HTTP 403 or unusual-activity WAF refusal."""
    combined = f"{stderr or ''}\n{stdout or ''}"
    upper = combined.upper()
    if "PUBLIC_ERROR_UNUSUAL_ACTIVITY" in upper or "WAFREJECTIONERROR" in upper:
        return True
    if returncode in {10, 22}:
        return True
    return bool(_HTTP_403_RE.search(combined))


def _compact_error(text: str, limit: int = 160) -> str:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    summary = lines[0] if lines else ""
    if len(summary) > limit:
        return summary[: limit - 1] + "…"
    return summary


@dataclass(frozen=True)
class GFlowPacing:
    upscale_min_seconds: int = 30
    upscale_max_seconds: int = 120
    pause_after_images: int = 10
    pause_min_minutes: int = 15
    pause_max_minutes: int = 30
    activity_min_minutes: int = 30
    activity_max_minutes: int = 60
    profile_switch_min_minutes: int = 2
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
    succeeded: int = 0
    failed: int = 0
    finished_since_pause: int = 0
    last_asset_id: str = ""
    last_stage: str = "正常"
    last_error: str = ""

    def refresh_if_expired(self, now: float) -> bool:
        if self.cooldown_until is not None and now >= self.cooldown_until:
            self.status = "ready"
            self.cooldown_until = None
            self.cooldown_until_epoch = None
            self.cooldown_duration_seconds = 0
            self.last_stage = "正常"
            return True
        return False

    def is_ready(self, now: float) -> bool:
        if self.cooldown_until is not None and now < self.cooldown_until:
            return False
        return self.status in {"ready", "cooldown_403", "cooldown_error", "batch_pause"}

    def in_error_cooldown(self, now: float) -> bool:
        return (
            self.status in {"cooldown_403", "cooldown_error"}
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
            "succeeded": self.succeeded,
            "failed": self.failed,
            "last_asset_id": self.last_asset_id,
            "last_stage": self.last_stage,
            "last_error": self.last_error,
        }


class GFlowDeferred(Exception):
    """A stop request arrived before a Flow request could start or retry."""


class FlowActivityRejected(RuntimeError):
    """Google Flow refused the request with HTTP 403 or unusual activity."""


class FlowThinkingControlUnavailable(RuntimeError):
    """Flow could not apply the requested thinking level before submission."""


class GFlowImages:
    def __init__(self, model: str, *, redact=str, pacing=GFlowPacing(), should_stop=lambda: False,
                 on_defer=lambda: None, allow_fallback: bool = True,
                 fallback_mode: str = GFLOW_FALLBACK_VERTEX,
                 profiles: Sequence[str] | str | None = None,
                 cooldown_path: Path | None = None,
                 on_profile_status: Callable[[list[dict]], None] | None = None):
        if fallback_mode not in GFLOW_FALLBACK_MODES:
            raise ValueError(f"Unsupported gflow fallback mode: {fallback_mode!r}")
        self.model = GFLOW_MODELS[model]
        self.redact = redact
        self.pacing = pacing
        self.should_stop = should_stop
        self.on_defer = on_defer
        self.allow_fallback = allow_fallback
        self.fallback_mode = fallback_mode
        self.profiles: tuple[str, ...] = parse_gflow_profiles(profiles)
        self.cooldown_path = cooldown_path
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
        self._profile_states: dict[str, GFlowProfileState] = {
            name: GFlowProfileState(name=name) for name in self.profiles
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
                state.last_stage = str(entry.get("last_stage") or "Hit 403")
                state.last_error = str(entry.get("last_error") or "")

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
                if prev_status in {"cooldown_403", "cooldown_error"}:
                    recovered_from_error = True
                if progress is not None:
                    reason = "403 cooldown" if prev_status == "cooldown_403" else (
                        "batch pause" if prev_status == "batch_pause" else "cooldown"
                    )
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

    def _run(self, stage: str, *args: str, profile: str | None = None) -> str:
        if self._executable is None:
            raise RuntimeError("gflow executable was not found")
        run_kwargs: dict = dict(
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if profile:
            env = dict(os.environ)
            env["GFLOW_CLI_PROFILE"] = profile
            run_kwargs["env"] = env
        try:
            result = subprocess.run([self._executable, "image", *args], **run_kwargs)
        except subprocess.TimeoutExpired as exc:
            output = self._error_output(exc.stderr, exc.stdout)
            raise RuntimeError(f"{stage} timed out after 180 seconds{output}") from exc
        if result.returncode:
            output = " ".join(f"{result.stderr} {result.stdout}".split())
            message = f"{stage} failed (exit {result.returncode}){self._error_output(result.stderr, result.stdout)}"
            if is_flow_403_or_activity_rejection(result.returncode, result.stderr, result.stdout):
                raise FlowActivityRejected(message)
            if result.returncode == 11 and "renders no thinking-level control for image model" in output:
                raise FlowThinkingControlUnavailable(message)
            raise RuntimeError(message)
        return result.stdout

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
            return self._run(stage, *args)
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
            return self._run(stage, *args)

    def _run_profile_upscale(self, media_id: str, scale: str, folder: str, profile: str) -> str:
        base_args = ("upscale", media_id, "--scale", scale, "--out", folder)
        if self._upscale_profile_flag_unsupported:
            return self._run("gflow 2K upscale", *base_args, profile=profile)
        try:
            return self._run("gflow 2K upscale", *base_args, "--profile", profile, profile=profile)
        except RuntimeError as exc:
            lowered = str(exc).lower()
            if any(
                marker in lowered
                for marker in (
                    "no such option: --profile",
                    "unrecognized arguments: --profile",
                    "unknown option: --profile",
                )
            ):
                self._upscale_profile_flag_unsupported = True
                return self._run("gflow 2K upscale", *base_args, profile=profile)
            raise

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
                state.status = "active"
                state.last_asset_id = asset_id
                state.last_stage = "生图中"
                state.last_error = ""
                self._emit_profile_status()
                progress(f"image source=gflow [profile={profile}]: generating with {self.model}")
                thinking: list[str] = []
                if thinking_level and profile not in self._thinking_control_unavailable:
                    level = thinking_level.lower()
                    thinking = ["--thinking-level", "low" if level == "minimal" else level]
                operation = "image_generation"
                t2i_base = (
                    "t2i", "--model", self.model, "--aspect", aspect_ratio,
                    "--count", "1", "--output", "id", "--out", folder,
                    "--profile", profile,
                )
                try:
                    result = self._run("gflow generation", *t2i_base, *thinking, "--", prompt, profile=profile)
                except FlowThinkingControlUnavailable as exc:
                    if not thinking:
                        raise
                    if on_result is not None:
                        on_result(operation, "failed")
                    self._thinking_control_unavailable.add(profile)
                    progress(f"{exc}\nretrying gflow [profile={profile}] without --thinking-level")
                    self._wait_until(0)
                    result = self._run("gflow generation", *t2i_base, "--", prompt, profile=profile)
                try:
                    media_id = str(UUID(result.strip()))
                except ValueError as exc:
                    raise RuntimeError("gflow did not return a single image ID") from exc
                if on_result is not None:
                    on_result(operation, "succeeded")
                operation = None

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
                self._run_profile_upscale(media_id, scale, folder, profile)
                files = list(Path(folder).glob(f"images/*/{media_id}_{scale}.*"))
                if len(files) != 1:
                    raise RuntimeError("gflow 2K upscale did not save one image")
                qc = inspect_image(asset_id, files[0], aspect_ratio=aspect_ratio, minimum_pixels=GFLOW_MINIMUM_PIXELS)
                if not all(qc.get(key) for key in ("image_valid", "aspect_ratio_valid", "format_valid", "resolution_valid")):
                    dimensions = f"{qc.get('width', '?')}x{qc.get('height', '?')}"
                    raise ValueError(f"gflow 2K result {dimensions} did not pass {aspect_ratio} and 4 MP checks")
                buffer = io.BytesIO()
                with Image.open(files[0]) as image:
                    image.convert("RGB").save(buffer, format="PNG")
                image_bytes = buffer.getvalue()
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

        # Wait out any inter-image profile rotation cooldown before claiming the next asset,
        # unless every profile is already in 403/error cooldown (where we fall back immediately).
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

        # If no profile is immediately ready, but some are only in voluntary batch pause (not 403/error),
        # wait for the earliest batch pause to expire instead of falling back unnecessarily.
        ready_now = [s for s in self._profile_states.values() if s.is_ready(now)]
        if not ready_now:
            paused = [s for s in self._profile_states.values() if s.in_batch_pause(now)]
            if paused:
                earliest = min(s.cooldown_until for s in paused if s.cooldown_until is not None)
                remaining = earliest - now
                if remaining > 0 and not self.should_stop():
                    progress(f"gflow batch pause: waiting {remaining:.0f} seconds for a resting profile")
                    on_wait("batch", "gflow batch pause · waiting for profile", earliest)
                try:
                    self._wait_until(earliest)
                finally:
                    on_wait("batch", "", None)
                now = monotonic()
                self._refresh_profiles(now, progress=progress)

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
            except FlowActivityRejected as exc:
                last_exc = exc
                now = monotonic()
                minutes = randint(self.pacing.activity_min_minutes, self.pacing.activity_max_minutes)
                chosen.hits_403 += 1
                chosen.failed += 1
                chosen.set_cooldown(
                    "cooldown_403",
                    minutes * 60,
                    now=now,
                    stage="Hit 403",
                    error=_compact_error(self.redact(exc)),
                )
                self._save_profile_cooldowns(now, progress=progress)
                remaining_ready = sum(
                    1 for s in self._profile_states.values()
                    if s.name not in tried and s.is_ready(now)
                )
                self._emit_profile_status()
                if remaining_ready > 0:
                    switch_delay = self._schedule_profile_switch_cooldown(now)
                    progress(
                        f"gflow profile [{chosen.name}] hit 403 / unusual activity; cooling down {minutes} min. "
                        f"Switching to remaining {remaining_ready} healthy profile(s) for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                    if switch_delay > 0:
                        self._wait_for_profile_switch(
                            asset_id=asset_id,
                            progress=progress,
                            on_wait=on_wait,
                            reason=f"{chosen.name} Hit 403，等待切下一个 profile",
                        )
                else:
                    self._next_profile_switch_at = 0.0
                    progress(
                        f"gflow profile [{chosen.name}] hit 403 / unusual activity; cooling down {minutes} min. "
                        f"No healthy gflow profiles left for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                continue
            except (OSError, RuntimeError, ValueError) as exc:
                last_exc = exc
                now = monotonic()
                chosen.failed += 1
                chosen.set_cooldown(
                    "cooldown_error",
                    GFLOW_RETRY_MINUTES * 60,
                    now=now,
                    stage="异常冷却",
                    error=_compact_error(self.redact(exc)),
                )
                self._save_profile_cooldowns(now, progress=progress)
                remaining_ready = sum(
                    1 for s in self._profile_states.values()
                    if s.name not in tried and s.is_ready(now)
                )
                self._emit_profile_status()
                if remaining_ready > 0:
                    switch_delay = self._schedule_profile_switch_cooldown(now)
                    progress(
                        f"gflow profile [{chosen.name}] failed; cooling down {GFLOW_RETRY_MINUTES} min. "
                        f"Switching to remaining {remaining_ready} healthy profile(s) for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                    if switch_delay > 0:
                        self._wait_for_profile_switch(
                            asset_id=asset_id,
                            progress=progress,
                            on_wait=on_wait,
                            reason=f"{chosen.name} 异常，等待切下一个 profile",
                        )
                else:
                    self._next_profile_switch_at = 0.0
                    progress(
                        f"gflow profile [{chosen.name}] failed; cooling down {GFLOW_RETRY_MINUTES} min. "
                        f"No healthy gflow profiles left for {asset_id}.\n"
                        f"{self.redact(exc)}"
                    )
                continue

            # Success!
            now = monotonic()
            self.last_used_profile = chosen.name
            chosen.succeeded += 1
            chosen.last_error = ""
            if self.pacing.pause_after_images:
                chosen.finished_since_pause += 1
                if chosen.finished_since_pause >= self.pacing.pause_after_images:
                    minutes = randint(self.pacing.pause_min_minutes, self.pacing.pause_max_minutes)
                    chosen.finished_since_pause = 0
                    if minutes > 0:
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
                    else:
                        chosen.status = "ready"
                        chosen.last_stage = "正常"
                else:
                    chosen.status = "ready"
                    chosen.last_stage = "正常"
            else:
                chosen.status = "ready"
                chosen.last_stage = "正常"
            switch_delay = self._schedule_profile_switch_cooldown(now)
            if switch_delay > 0:
                mins, secs = divmod(switch_delay, 60)
                progress(
                    f"gflow profile [{chosen.name}] finished {asset_id}; "
                    f"next profile rotation cooldown set to {mins}m{secs:02d}s"
                )
            self._emit_profile_status()
            return image_bytes

    def generate(self, *, asset_id, prompt, aspect_ratio, thinking_level, progress, on_result=None,
                 begin=lambda: None, on_wait=lambda *_: None) -> bytes | None:
        # Serialize CLI operations across worker threads so profile selection,
        # cooldown transitions, and local gflow catalog writes never race.
        with self._lock:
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
                    progress(f"image source=gflow: generating with {self.model}")
                    thinking = []
                    if thinking_level and None not in self._thinking_control_unavailable:
                        level = thinking_level.lower()
                        thinking = ["--thinking-level", "low" if level == "minimal" else level]
                    operation = "image_generation"
                    generation_args = (
                        operation, "gflow generation", "t2i", "--model", self.model, "--aspect", aspect_ratio,
                        "--count", "1", "--output", "id", "--out", folder,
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
                    try:
                        media_id = str(UUID(result.strip()))
                    except ValueError as exc:
                        raise RuntimeError("gflow did not return a single image ID") from exc
                    if on_result is not None:
                        on_result(operation, "succeeded")
                    operation = None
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
                    self._run_with_activity_retry(
                        operation, "gflow 2K upscale", "upscale", media_id, "--scale", scale, "--out", folder,
                        progress=progress, on_result=on_result, on_wait=on_wait,
                    )
                    files = list(Path(folder).glob(f"images/*/{media_id}_{scale}.*"))
                    if len(files) != 1:
                        raise RuntimeError("gflow 2K upscale did not save one image")
                    qc = inspect_image(asset_id, files[0], aspect_ratio=aspect_ratio, minimum_pixels=GFLOW_MINIMUM_PIXELS)
                    if not all(qc.get(key) for key in ("image_valid", "aspect_ratio_valid", "format_valid", "resolution_valid")):
                        dimensions = f"{qc.get('width', '?')}x{qc.get('height', '?')}"
                        raise ValueError(f"gflow 2K result {dimensions} did not pass {aspect_ratio} and 4 MP checks")
                    buffer = io.BytesIO()
                    with Image.open(files[0]) as image:
                        image.convert("RGB").save(buffer, format="PNG")
                    image_bytes = buffer.getvalue()
            except (OSError, RuntimeError, ValueError) as exc:
                if on_result is not None and operation is not None and self._executable is not None:
                    on_result(operation, "failed")
                if not self.allow_fallback:
                    if self._executable is None or isinstance(exc, FlowActivityRejected):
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
                elif self._executable is None or isinstance(exc, FlowActivityRejected):
                    self._retry_at = float("inf")
                    fallback = "gflow paused for the rest of this run; using Vertex AI API"
                else:
                    self._retry_at = monotonic() + GFLOW_RETRY_MINUTES * 60
                    fallback = (f"using Vertex AI API during a {GFLOW_RETRY_MINUTES}-minute cooldown; "
                                "the next new image after cooldown will try gflow")
                    on_wait("cooldown", "gflow cooldown · Vertex AI in use", self._retry_at)
                progress(f"{self.redact(exc)}\n{fallback}")
                return None
            if on_result is not None:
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
                    progress(f"gflow completed {self.pacing.pause_after_images} images with 2K upscale; "
                             f"pausing new gflow images for {minutes} minutes")
            return image_bytes
