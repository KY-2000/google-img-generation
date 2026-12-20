"""Cross-platform Cron Job store & OS scheduler sync (Windows Task Scheduler, macOS launchd, Linux crontab)."""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
from typing import Any, Callable, Iterable, Sequence
import uuid

from .creative_catalogs import AUTO_PRESET_ID, load_visual_styles_catalog
from .gflow_image import GFLOW_NANO3_MODEL
from .skill_rules import SKILL_TRENDS_PRESET_ID

CRON_JOBS_FILE = Path("output/stock_manager/cron_jobs.json")
CRON_LOGS_DIR = Path("output/stock_manager/cron_logs")
CRON_RUNS_DIR = Path("output/stock_manager/cron_runs")

WINDOWS_TASK_PREFIX = "StockBatchManager_"
MACOS_LABEL_PREFIX = "com.ky2000.stockbatchmanager."
LINUX_CRON_BEGIN = "# >>> StockBatchManager Managed Jobs >>>"
LINUX_CRON_END = "# <<< StockBatchManager Managed Jobs <<<"

JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,48}$")
TIME_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")

TASK_TYPES: dict[str, str] = {
    "generate": "生图与上传",
    "research": "选题调研与出队列",
    "research_and_generate": "选题调研 + 生图一条龙",
}

RESEARCH_MODES: dict[str, str] = {
    "fresh": "新的选题（按 Trends / 题材全新调研）",
    "remix": "Remix（沿用旧队列 JSON 风格换主题）",
}

REMIX_MODES: dict[str, str] = {
    "style_expand": "风格母版裂变（按条数生成新系列）",
    "batch_swap": "整批 1:1 对应改写（逐条换主体）",
}

GENERATION_METHODS: dict[str, str] = {
    "gflow": "gflow (云端 + 已配回退)",
    "gflow_only": "仅 gflow (不切 Vertex)",
    "vertex": "Vertex AI API",
    "local": "本地生图 (MiniMax H3)",
}

PLATFORM_TARGETS: dict[str, str] = {
    "adobe": "Adobe Stock",
    "dreamstime": "Dreamstime",
    "both": "Adobe + Dreamstime (双平台)",
}

IMAGE_MODEL_CHOICES: dict[str, str] = {
    "gemini-nano-banana-2.1": "Nano Banana 2.1 (推荐 · 直连)",
    GFLOW_NANO3_MODEL: "Nano Banana 3 (仅 gflow)",
    "gemini-3-pro-image": "Nano Banana Pro (2026-12-22 退役)",
}

LOCAL_QUANT_CHOICES: tuple[str, ...] = ("Q4", "Q8")

PLANNER_CHOICES: dict[str, str] = {
    "agy": "AGY CLI",
    "codex": "Codex CLI",
}

RESEARCH_IMAGE_TYPES: dict[str, str] = {
    "icon_set": "4-Icon 设计师套件 (icon_set)",
    "commercial_background": "商业背景插画 (commercial_background)",
    "isolated_clipart": "独立白底剪贴画 (isolated_clipart)",
    "seamless_pattern": "无缝循环纹样 (seamless_pattern)",
    "editorial_illustration": "杂志风格插画 (editorial_illustration)",
}

TRENDS_PRESET_CHOICES: dict[str, str] = {
    "stylized_discover_seeds": "风格化发现词包 (stylized_discover_seeds)",
    SKILL_TRENDS_PRESET_ID: "Skill 风格化词包 (stock-2d-json-rules)",
    "icon_sets_stylized": "2D/3D 图标与插画词包 (icon_sets_stylized)",
    "none": "不使用预设 (none)",
}

TRENDS_GEO_CHOICES: dict[str, str] = {
    "US": "美国 (US)",
    "GB": "英国 (GB)",
    "DE": "德国 (DE)",
    "MY": "马来西亚 (MY)",
    "": "全球 (Worldwide)",
}

WEEKDAY_KEYS: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEKDAY_LABELS_ZH: dict[str, str] = {
    "mon": "周一",
    "tue": "周二",
    "wed": "周三",
    "thu": "周四",
    "fri": "周五",
    "sat": "周六",
    "sun": "周日",
}
WEEKDAY_WINDOWS_NAMES: dict[str, str] = {
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
    "sun": "Sunday",
}
# macOS launchd StartCalendarInterval Weekday: 0 and 7 are Sunday, 1=Mon .. 6=Sat
WEEKDAY_LAUNCHD_NUMS: dict[str, int] = {
    "sun": 0,
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
}
# Python datetime.weekday(): 0=Mon .. 6=Sun
WEEKDAY_PYTHON_INDEX: dict[str, int] = {day: idx for idx, day in enumerate(WEEKDAY_KEYS)}


def now_local_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def new_job_id() -> str:
    return f"job_{uuid.uuid4().hex[:8]}"


def parse_times(raw: str | Sequence[str]) -> list[str]:
    """Parse one or more HH:MM daily execution times into a sorted, unique list."""
    if isinstance(raw, str):
        tokens = [t.strip() for t in re.split(r"[,，;；\s]+", raw.strip()) if t.strip()]
    else:
        tokens = []
        for item in raw:
            tokens.extend(t.strip() for t in re.split(r"[,，;；\s]+", str(item or "").strip()) if t.strip())
    if not tokens:
        raise ValueError("请至少填写 1 个执行时间（例如 09:00 或 09:00, 15:00, 21:30）。")

    parsed: set[tuple[int, int]] = set()
    for token in tokens:
        m = TIME_HHMM_RE.match(token)
        if not m:
            raise ValueError(f"时间格式无效：{token!r}（请使用 24 小时制 HH:MM，例如 08:30, 21:00）")
        hour, minute = int(m.group(1)), int(m.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"时间超出范围：{token!r}（小时 00-23，分钟 00-59）")
        parsed.add((hour, minute))
    return [f"{h:02d}:{m:02d}" for h, m in sorted(parsed)]


def normalize_weekdays(raw: Sequence[str] | None) -> list[str]:
    if not raw:
        return list(WEEKDAY_KEYS)
    normalized = [str(d).strip().lower()[:3] for d in raw if str(d).strip()]
    valid = [day for day in WEEKDAY_KEYS if day in set(normalized)]
    if not valid:
        raise ValueError("请至少选择 1 个星期执行日。")
    return valid


def format_weekdays_zh(weekdays: Sequence[str]) -> str:
    days = [d for d in WEEKDAY_KEYS if d in set(weekdays)]
    if len(days) == 7 or not days:
        return "每天"
    if days == ["mon", "tue", "wed", "thu", "fri"]:
        return "工作日"
    if days == ["sat", "sun"]:
        return "周末"
    return "、".join(WEEKDAY_LABELS_ZH[d] for d in days)


def format_schedule_summary(times: Sequence[str], weekdays: Sequence[str]) -> str:
    day_text = format_weekdays_zh(weekdays)
    time_list = list(times)
    if len(time_list) <= 3:
        time_text = ", ".join(time_list)
    else:
        time_text = f"{', '.join(time_list[:3])} … 共{len(time_list)}次/天"
    suffix = f" ({len(time_list)}次/天)" if len(time_list) > 1 and len(time_list) <= 3 else ""
    return f"{day_text} · {time_text}{suffix}"


@dataclass
class CronJob:
    id: str = field(default_factory=new_job_id)
    name: str = "每日定时任务"
    enabled: bool = True
    task_type: str = "generate"
    times: list[str] = field(default_factory=lambda: ["09:00"])
    weekdays: list[str] = field(default_factory=lambda: list(WEEKDAY_KEYS))
    generation_method: str = "gflow"
    platform: str = "adobe"
    image_model: str = "gemini-nano-banana-2.1"
    local_image_quant: str = "Q4"
    max_images: int | None = 4
    upload_draft: bool = True
    planner: str = "agy"
    research_mode: str = "fresh"
    research_image_type: str = "icon_set"
    research_visual_style: str = AUTO_PRESET_ID
    research_count: int = 8
    research_idea: str = ""
    remix_source_file: str = ""
    remix_mode: str = "style_expand"
    remix_items: str = "all"
    remix_instruction: str = ""
    remix_lock_palette: bool = False
    strict_skill_audit: bool = True
    trends_preset: str = "stylized_discover_seeds"
    trends_geo: str = "US"
    skip_trends: bool = False
    created_at: str = field(default_factory=now_local_iso)
    updated_at: str = field(default_factory=now_local_iso)
    last_run_at: str | None = None
    last_status: str = ""
    last_summary: str = ""
    last_log_path: str = ""

    def validate(self) -> "CronJob":
        job_id = str(self.id or "").strip() or new_job_id()
        if not JOB_ID_RE.match(job_id):
            raise ValueError(f"无效的任务 ID：{job_id!r}（仅允许字母、数字、下划线和短横线）")
        name = " ".join(str(self.name or "").split()).strip()
        if not name:
            raise ValueError("任务名称不能为空。")
        task_type = str(self.task_type or "generate").strip().lower()
        if task_type not in TASK_TYPES:
            raise ValueError(f"不支持的任务类型：{task_type!r}")
        times = parse_times(self.times)
        weekdays = normalize_weekdays(self.weekdays)
        generation_method = str(self.generation_method or "gflow").strip().lower()
        if generation_method not in GENERATION_METHODS:
            raise ValueError(f"不支持的生图方式：{generation_method!r}")
        platform = str(self.platform or "adobe").strip().lower()
        if platform not in PLATFORM_TARGETS:
            raise ValueError(f"不支持的目标平台：{platform!r}")
        image_model = str(self.image_model or "gemini-nano-banana-2.1").strip()
        if image_model not in IMAGE_MODEL_CHOICES:
            image_model = "gemini-nano-banana-2.1"
        # Nano Banana 3 only works on gflow; auto-adjust when user picks Vertex
        if generation_method == "vertex" and image_model == GFLOW_NANO3_MODEL:
            image_model = "gemini-nano-banana-2.1"
        local_quant = str(self.local_image_quant or "Q4").strip().upper()
        if local_quant not in LOCAL_QUANT_CHOICES:
            local_quant = "Q4"
        max_images = self.max_images
        if max_images in ("", None):
            max_images = None
        else:
            try:
                max_images = int(max_images)
            except (TypeError, ValueError) as exc:
                raise ValueError("单次最多生图张数必须为正整数或留空。") from exc
            if max_images < 1:
                raise ValueError("单次最多生图张数必须大于等于 1（留空表示不限）。")
        planner = str(self.planner or "agy").strip().lower()
        if planner not in PLANNER_CHOICES:
            planner = "agy"
        research_mode = str(self.research_mode or "fresh").strip().lower()
        if research_mode not in RESEARCH_MODES:
            raise ValueError(f"不支持的选题调研模式：{research_mode!r}")
        research_image_type = str(self.research_image_type or "icon_set").strip().lower()
        if research_image_type not in RESEARCH_IMAGE_TYPES:
            research_image_type = "icon_set"
        research_visual_style = str(self.research_visual_style or AUTO_PRESET_ID).strip().lower() or AUTO_PRESET_ID
        try:
            valid_styles = set(load_visual_styles_catalog().get("valid_style_ids") or ())
            if valid_styles and research_visual_style not in valid_styles:
                research_visual_style = AUTO_PRESET_ID
        except Exception:
            pass
        try:
            research_count = int(self.research_count)
        except (TypeError, ValueError) as exc:
            raise ValueError("每次调研条数必须为正整数。") from exc
        if research_count < 1:
            raise ValueError("每次调研条数必须大于等于 1。")
        research_idea = str(self.research_idea or "").strip()
        remix_source_file = str(self.remix_source_file or "").strip().replace("\\", "/")
        remix_mode = str(self.remix_mode or "style_expand").strip().lower()
        if remix_mode not in REMIX_MODES:
            remix_mode = "style_expand"
        remix_items = str(self.remix_items or "all").strip()
        if not remix_items or remix_items.lower() in {"all", "*", "全部", "全部条目"}:
            remix_items = "all"
        remix_instruction = str(self.remix_instruction or "").strip()
        if task_type in {"research", "research_and_generate"} and research_mode == "remix" and not remix_source_file:
            raise ValueError("Remix 模式必须选择一份旧队列 JSON 作为风格来源。")
        trends_preset = str(self.trends_preset or "stylized_discover_seeds").strip()
        if trends_preset not in TRENDS_PRESET_CHOICES:
            trends_preset = "stylized_discover_seeds"
        trends_geo = str(self.trends_geo or "").strip().upper()
        if trends_geo not in TRENDS_GEO_CHOICES:
            trends_geo = "US"

        self.id = job_id
        self.name = name
        self.enabled = bool(self.enabled)
        self.task_type = task_type
        self.times = times
        self.weekdays = weekdays
        self.generation_method = generation_method
        self.platform = platform
        self.image_model = image_model
        self.local_image_quant = local_quant
        self.max_images = max_images
        self.upload_draft = bool(self.upload_draft)
        self.planner = planner
        self.research_mode = research_mode
        self.research_image_type = research_image_type
        self.research_visual_style = research_visual_style
        self.research_count = research_count
        self.research_idea = research_idea
        self.remix_source_file = remix_source_file
        self.remix_mode = remix_mode
        self.remix_items = remix_items
        self.remix_instruction = remix_instruction
        self.remix_lock_palette = bool(self.remix_lock_palette)
        self.strict_skill_audit = bool(self.strict_skill_audit)
        self.trends_preset = trends_preset
        self.trends_geo = trends_geo
        self.skip_trends = bool(self.skip_trends)
        self.created_at = str(self.created_at or now_local_iso())
        self.updated_at = str(self.updated_at or now_local_iso())
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "CronJob":
        known = {f for f in cls.__dataclass_fields__}
        filtered = {k: v for k, v in dict(raw or {}).items() if k in known}
        return cls(**filtered).validate()

    def includes_generation(self) -> bool:
        return self.task_type in {"generate", "research_and_generate"}

    def includes_research(self) -> bool:
        return self.task_type in {"research", "research_and_generate"}

    def is_remix_research(self) -> bool:
        return self.includes_research() and self.research_mode == "remix"


def format_task_type_short(job: CronJob) -> str:
    """Return a concise Chinese task-type label distinguishing Fresh vs Remix research."""
    if job.task_type == "generate":
        return "生图与上传"
    if job.task_type == "research":
        return "Remix 调研" if job.research_mode == "remix" else "新选题调研"
    if job.task_type == "research_and_generate":
        return "Remix + 生图" if job.research_mode == "remix" else "新选题 + 生图"
    return job.task_type


def compute_next_run(job: CronJob, *, now: datetime | None = None) -> datetime | None:
    """Compute the next scheduled local datetime for an enabled job."""
    if not job.enabled or not job.times or not job.weekdays:
        return None
    ref = now or datetime.now().astimezone()
    allowed_days = {WEEKDAY_PYTHON_INDEX[d] for d in job.weekdays if d in WEEKDAY_PYTHON_INDEX}
    if not allowed_days:
        return None
    parsed_hm = [tuple(int(part) for part in t.split(":")) for t in job.times]
    for offset in range(0, 8):
        candidate_day = (ref + timedelta(days=offset)).date()
        if candidate_day.weekday() not in allowed_days:
            continue
        for hour, minute in parsed_hm:
            candidate_dt = ref.replace(
                year=candidate_day.year,
                month=candidate_day.month,
                day=candidate_day.day,
                hour=hour,
                minute=minute,
                second=0,
                microsecond=0,
            )
            if candidate_dt > ref:
                return candidate_dt
    return None


def format_next_run_zh(next_dt: datetime | None, *, now: datetime | None = None) -> str:
    if next_dt is None:
        return "已停用"
    ref = now or datetime.now().astimezone()
    delta_days = (next_dt.date() - ref.date()).days
    hm = next_dt.strftime("%H:%M")
    if delta_days == 0:
        return f"今天 {hm}"
    if delta_days == 1:
        return f"明天 {hm}"
    wd = WEEKDAY_LABELS_ZH[WEEKDAY_KEYS[next_dt.weekday()]]
    return f"{next_dt.strftime('%m-%d')} {wd} {hm}"


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def load_cron_jobs(root: Path) -> list[CronJob]:
    path = Path(root) / CRON_JOBS_FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    raw_jobs = data.get("jobs") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    jobs: list[CronJob] = []
    seen: set[str] = set()
    for item in raw_jobs or []:
        if not isinstance(item, dict):
            continue
        try:
            job = CronJob.from_dict(item)
        except ValueError:
            continue
        if job.id in seen:
            continue
        seen.add(job.id)
        jobs.append(job)
    return jobs


def save_cron_jobs(root: Path, jobs: Sequence[CronJob]) -> list[CronJob]:
    validated = [job.validate() for job in jobs]
    payload = {
        "version": 1,
        "updated_at": now_local_iso(),
        "jobs": [job.to_dict() for job in validated],
    }
    _write_json_atomic(Path(root) / CRON_JOBS_FILE, payload)
    return validated


def get_cron_job(root: Path, job_id: str) -> CronJob | None:
    for job in load_cron_jobs(root):
        if job.id == job_id:
            return job
    return None


def upsert_cron_job(root: Path, job: CronJob) -> list[CronJob]:
    job.validate()
    job.updated_at = now_local_iso()
    jobs = load_cron_jobs(root)
    replaced = False
    for idx, existing in enumerate(jobs):
        if existing.id == job.id:
            job.created_at = existing.created_at
            if not job.last_run_at and existing.last_run_at:
                job.last_run_at = existing.last_run_at
                job.last_status = existing.last_status
                job.last_summary = existing.last_summary
                job.last_log_path = existing.last_log_path
            jobs[idx] = job
            replaced = True
            break
    if not replaced:
        jobs.append(job)
    return save_cron_jobs(root, jobs)


def delete_cron_job(root: Path, job_id: str) -> list[CronJob]:
    jobs = [job for job in load_cron_jobs(root) if job.id != job_id]
    return save_cron_jobs(root, jobs)


def update_cron_job_run_state(
    root: Path,
    job_id: str,
    *,
    last_run_at: str | None = None,
    last_status: str = "",
    last_summary: str = "",
    last_log_path: str = "",
) -> CronJob | None:
    jobs = load_cron_jobs(root)
    updated: CronJob | None = None
    for job in jobs:
        if job.id == job_id:
            if last_run_at is not None:
                job.last_run_at = last_run_at
            job.last_status = last_status
            job.last_summary = last_summary
            if last_log_path:
                job.last_log_path = last_log_path
            updated = job
            break
    if updated is not None:
        save_cron_jobs(root, jobs)
    return updated


def resolve_python_executable(root: Path, platform_name: str | None = None) -> str:
    """Resolve the project's venv Python on Windows/macOS/Linux, falling back to sys.executable."""
    plat = platform_name or sys.platform
    root_path = Path(root).resolve()
    candidates = (
        [root_path / ".venv" / "Scripts" / "python.exe"]
        if plat.startswith("win")
        else [root_path / ".venv" / "bin" / "python", root_path / ".venv" / "bin" / "python3"]
    )
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return sys.executable


def _ps_single_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _ps_encoded_command(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _default_run_cmd(cmd: Sequence[str], *, input_text: str | None = None) -> subprocess.CompletedProcess:
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "check": False,
    }
    if input_text is not None:
        kwargs["input"] = input_text
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(list(cmd), **kwargs)


RunCmdFn = Callable[..., subprocess.CompletedProcess]


def windows_task_name(job_id: str) -> str:
    return f"{WINDOWS_TASK_PREFIX}{job_id}"


def macos_agent_label(job_id: str) -> str:
    return f"{MACOS_LABEL_PREFIX}{job_id}"


def build_windows_register_script(root: Path, job: CronJob, python_exe: str) -> str:
    """Build PowerShell script to register a multi-trigger Windows Scheduled Task for a CronJob."""
    job.validate()
    task_name = windows_task_name(job.id)
    root_str = str(Path(root).resolve())
    runner_str = str((Path(root).resolve() / "tools" / "run_scheduled_job.py"))
    arg_str = f'"{runner_str}" --job-id {job.id}'

    is_daily = len(job.weekdays) == 7
    days_csv = ",".join(WEEKDAY_WINDOWS_NAMES[d] for d in job.weekdays)
    trigger_lines: list[str] = []
    for hm in job.times:
        dt_expr = f"[datetime]::ParseExact({_ps_single_quote(hm)}, 'HH:mm', [System.Globalization.CultureInfo]::InvariantCulture)"
        if is_daily:
            trigger_lines.append(f"  (New-ScheduledTaskTrigger -Daily -At ({dt_expr}))")
        else:
            trigger_lines.append(f"  (New-ScheduledTaskTrigger -Weekly -DaysOfWeek {days_csv} -At ({dt_expr}))")
    triggers_block = "@(\n" + ",\n".join(trigger_lines) + "\n)"

    desc = (
        f"Stock Batch Manager cron job [{job.name}] "
        f"({TASK_TYPES[job.task_type]} / {GENERATION_METHODS[job.generation_method]} / {PLATFORM_TARGETS[job.platform]})"
    )
    return "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            f"$taskName = {_ps_single_quote(task_name)}",
            f"$pythonExe = {_ps_single_quote(python_exe)}",
            f"$arguments = {_ps_single_quote(arg_str)}",
            f"$workDir = {_ps_single_quote(root_str)}",
            f"$description = {_ps_single_quote(desc)}",
            f"$triggers = {triggers_block}",
            "$action = New-ScheduledTaskAction -Execute $pythonExe -Argument $arguments -WorkingDirectory $workDir",
            "$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name",
            "$principal = New-ScheduledTaskPrincipal -UserId $currentUser -LogonType Interactive -RunLevel Limited",
            "$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 4) -MultipleInstances IgnoreNew",
            "Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description $description -Force | Out-Null",
        ]
    )


def build_windows_unregister_script(job_id: str) -> str:
    task_name = windows_task_name(job_id)
    return "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            f"$existing = Get-ScheduledTask -TaskName {_ps_single_quote(task_name)} -ErrorAction SilentlyContinue",
            "if ($existing) {",
            f"  Unregister-ScheduledTask -TaskName {_ps_single_quote(task_name)} -Confirm:$false",
            "}",
        ]
    )


def build_windows_list_script() -> str:
    prefix_like = f"{WINDOWS_TASK_PREFIX}*"
    return "\n".join(
        [
            "$ErrorActionPreference = 'SilentlyContinue'",
            f"$tasks = @(Get-ScheduledTask -TaskName {_ps_single_quote(prefix_like)})",
            "$rows = @()",
            "foreach ($t in $tasks) {",
            "  $info = Get-ScheduledTaskInfo -TaskName $t.TaskName -ErrorAction SilentlyContinue",
            "  $rows += [pscustomobject]@{",
            "    TaskName = [string]$t.TaskName",
            "    State = [string]$t.State",
            "    NextRunTime = if ($info -and $info.NextRunTime) { $info.NextRunTime.ToString('yyyy-MM-dd HH:mm') } else { '' }",
            "    LastTaskResult = if ($info) { [int]$info.LastTaskResult } else { 0 }",
            "  }",
            "}",
            "if ($rows.Count -eq 0) { '[]' } else { ConvertTo-Json -InputObject $rows -Compress }",
        ]
    )


def build_macos_plist_dict(
    root: Path,
    job: CronJob,
    python_exe: str,
    *,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Build macOS launchd LaunchAgent plist dict with native multi-time StartCalendarInterval."""
    job.validate()
    root_resolved = Path(root).resolve()
    runner_path = root_resolved / "tools" / "run_scheduled_job.py"
    log_dir = root_resolved / CRON_LOGS_DIR
    label = macos_agent_label(job.id)
    is_daily = len(job.weekdays) == 7

    intervals: list[dict[str, int]] = []
    if is_daily:
        for hm in job.times:
            hour, minute = (int(x) for x in hm.split(":"))
            intervals.append({"Hour": hour, "Minute": minute})
    else:
        for day in job.weekdays:
            wd_num = WEEKDAY_LAUNCHD_NUMS[day]
            for hm in job.times:
                hour, minute = (int(x) for x in hm.split(":"))
                intervals.append({"Weekday": wd_num, "Hour": hour, "Minute": minute})

    home_str = str(home_dir or Path.home())
    env_path_parts = [
        str(Path(python_exe).parent),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
        f"{home_str}/.local/bin",
    ]
    dedup_path = ":".join(dict.fromkeys(p for p in env_path_parts if p))

    return {
        "Label": label,
        "ProgramArguments": [python_exe, str(runner_path), "--job-id", job.id],
        "WorkingDirectory": str(root_resolved),
        "StartCalendarInterval": intervals,
        "StandardOutPath": str(log_dir / f"{job.id}.stdout.log"),
        "StandardErrorPath": str(log_dir / f"{job.id}.stderr.log"),
        "EnvironmentVariables": {
            "PATH": dedup_path,
            "HOME": home_str,
            "PYTHONUNBUFFERED": "1",
            "LANG": "en_US.UTF-8",
        },
        "ProcessType": "Interactive",
    }


def build_linux_cron_lines(root: Path, job: CronJob, python_exe: str) -> list[str]:
    """Build crontab entries for a single CronJob (one line per daily time slot)."""
    job.validate()
    if not job.enabled:
        return []
    root_resolved = Path(root).resolve()
    runner = root_resolved / "tools" / "run_scheduled_job.py"
    log_file = root_resolved / CRON_LOGS_DIR / f"{job.id}.log"
    dow = "*" if len(job.weekdays) == 7 else ",".join(str(WEEKDAY_LAUNCHD_NUMS[d]) for d in job.weekdays)
    lines: list[str] = []
    for hm in job.times:
        hour, minute = (int(x) for x in hm.split(":"))
        lines.append(
            f"{minute} {hour} * * {dow} cd '{root_resolved}' && '{python_exe}' '{runner}' "
            f"--job-id {job.id} >> '{log_file}' 2>&1 # StockBatchManager:{job.id}"
        )
    return lines


def merge_linux_crontab(existing_text: str, managed_lines: Sequence[str]) -> str:
    """Replace or append the managed StockBatchManager block while preserving unrelated user cron lines."""
    kept: list[str] = []
    inside = False
    for line in (existing_text or "").splitlines():
        if line.strip() == LINUX_CRON_BEGIN:
            inside = True
            continue
        if line.strip() == LINUX_CRON_END:
            inside = False
            continue
        if not inside:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    if managed_lines:
        if kept:
            kept.append("")
        kept.append(LINUX_CRON_BEGIN)
        kept.extend(managed_lines)
        kept.append(LINUX_CRON_END)
    return ("\n".join(kept) + "\n") if kept else ""


class BaseOSchedulerBackend:
    engine_name: str = "Unknown"

    def __init__(self, *, run_cmd: RunCmdFn = _default_run_cmd):
        self.run_cmd = run_cmd

    def sync_job(self, root: Path, job: CronJob) -> tuple[bool, str]:
        raise NotImplementedError

    def remove_job(self, root: Path, job_id: str) -> tuple[bool, str]:
        raise NotImplementedError

    def list_installed_statuses(self, root: Path) -> dict[str, dict[str, Any]]:
        raise NotImplementedError

    def sync_all_jobs(self, root: Path, jobs: Sequence[CronJob]) -> tuple[bool, str]:
        errors: list[str] = []
        valid_ids = {job.id for job in jobs}
        for job in jobs:
            ok, msg = self.sync_job(root, job)
            if not ok:
                errors.append(f"{job.name}: {msg}")
        installed = self.list_installed_statuses(root)
        for existing_id in sorted(installed):
            if existing_id not in valid_ids:
                ok, msg = self.remove_job(root, existing_id)
                if not ok:
                    errors.append(f"清理过期任务 {existing_id}: {msg}")
        if errors:
            return False, "；".join(errors)
        enabled_count = sum(1 for j in jobs if j.enabled)
        return True, f"已同步到 {self.engine_name}（启用 {enabled_count} / 总计 {len(jobs)} 个任务）"


class WindowsTaskSchedulerBackend(BaseOSchedulerBackend):
    engine_name = "Windows Task Scheduler"

    def _run_ps(self, script: str) -> subprocess.CompletedProcess:
        encoded = _ps_encoded_command(script)
        return self.run_cmd(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded]
        )

    def sync_job(self, root: Path, job: CronJob) -> tuple[bool, str]:
        job.validate()
        if not job.enabled:
            return self.remove_job(root, job.id)
        python_exe = resolve_python_executable(root, "win32")
        script = build_windows_register_script(root, job, python_exe)
        res = self._run_ps(script)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            return False, f"Windows 计划任务注册失败：{err}"
        return True, f"已注册 Windows 计划任务 {windows_task_name(job.id)}（{len(job.times)} 个每日触发点）"

    def remove_job(self, root: Path, job_id: str) -> tuple[bool, str]:
        script = build_windows_unregister_script(job_id)
        res = self._run_ps(script)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            return False, f"Windows 计划任务删除失败：{err}"
        return True, f"已移除 Windows 计划任务 {windows_task_name(job_id)}"

    def list_installed_statuses(self, root: Path) -> dict[str, dict[str, Any]]:
        res = self._run_ps(build_windows_list_script())
        if res.returncode != 0 or not (res.stdout or "").strip():
            return {}
        try:
            raw = json.loads(res.stdout.strip())
        except ValueError:
            return {}
        rows = [raw] if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        statuses: dict[str, dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            tname = str(row.get("TaskName") or "")
            if not tname.startswith(WINDOWS_TASK_PREFIX):
                continue
            jid = tname[len(WINDOWS_TASK_PREFIX):]
            statuses[jid] = {
                "installed": True,
                "state": str(row.get("State") or "Ready"),
                "next_run": str(row.get("NextRunTime") or ""),
                "last_result": row.get("LastTaskResult"),
            }
        return statuses


class MacOSLaunchdBackend(BaseOSchedulerBackend):
    engine_name = "macOS launchd (LaunchAgents)"

    def __init__(
        self,
        *,
        run_cmd: RunCmdFn = _default_run_cmd,
        launch_agents_dir: Path | None = None,
        uid_provider: Callable[[], int] | None = None,
    ):
        super().__init__(run_cmd=run_cmd)
        self.launch_agents_dir = launch_agents_dir or (Path.home() / "Library" / "LaunchAgents")
        self.uid_provider = uid_provider or (lambda: os.getuid() if hasattr(os, "getuid") else 501)

    def plist_path(self, job_id: str) -> Path:
        return self.launch_agents_dir / f"{macos_agent_label(job_id)}.plist"

    def _bootout(self, plist: Path) -> None:
        uid = self.uid_provider()
        res = self.run_cmd(["launchctl", "bootout", f"gui/{uid}", str(plist)])
        if res.returncode != 0:
            self.run_cmd(["launchctl", "unload", "-w", str(plist)])

    def sync_job(self, root: Path, job: CronJob) -> tuple[bool, str]:
        job.validate()
        if not job.enabled:
            return self.remove_job(root, job.id)
        python_exe = resolve_python_executable(root, "darwin")
        (Path(root) / CRON_LOGS_DIR).mkdir(parents=True, exist_ok=True)
        self.launch_agents_dir.mkdir(parents=True, exist_ok=True)
        plist = self.plist_path(job.id)
        payload = build_macos_plist_dict(root, job, python_exe, home_dir=self.launch_agents_dir.parent.parent)
        plist_bytes = plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)
        plist.write_bytes(plist_bytes)

        self._bootout(plist)
        uid = self.uid_provider()
        res = self.run_cmd(["launchctl", "bootstrap", f"gui/{uid}", str(plist)])
        if res.returncode != 0:
            fallback = self.run_cmd(["launchctl", "load", "-w", str(plist)])
            if fallback.returncode != 0:
                err = (res.stderr or fallback.stderr or res.stdout or f"exit {res.returncode}").strip()
                return False, f"macOS launchd 加载失败：{err}"
        return True, f"已同步 macOS LaunchAgent ({plist.name}，{len(payload['StartCalendarInterval'])} 个触发点)"

    def remove_job(self, root: Path, job_id: str) -> tuple[bool, str]:
        plist = self.plist_path(job_id)
        if plist.is_file():
            self._bootout(plist)
            plist.unlink(missing_ok=True)
        return True, f"已卸载 macOS LaunchAgent ({plist.name})"

    def list_installed_statuses(self, root: Path) -> dict[str, dict[str, Any]]:
        statuses: dict[str, dict[str, Any]] = {}
        loaded_labels: set[str] = set()
        res = self.run_cmd(["launchctl", "list"])
        if res.returncode == 0 and res.stdout:
            for line in res.stdout.splitlines():
                parts = line.split()
                if parts and parts[-1].startswith(MACOS_LABEL_PREFIX):
                    loaded_labels.add(parts[-1])
        if self.launch_agents_dir.is_dir():
            for plist in sorted(self.launch_agents_dir.glob(f"{MACOS_LABEL_PREFIX}*.plist")):
                label = plist.stem
                jid = label[len(MACOS_LABEL_PREFIX):]
                statuses[jid] = {
                    "installed": True,
                    "state": "Loaded" if label in loaded_labels else "PlistReady",
                    "plist": str(plist),
                }
        return statuses


class LinuxCrontabBackend(BaseOSchedulerBackend):
    engine_name = "Linux crontab"

    def _read_crontab(self) -> str:
        res = self.run_cmd(["crontab", "-l"])
        if res.returncode != 0:
            return ""
        return res.stdout or ""

    def _write_crontab(self, content: str) -> tuple[bool, str]:
        res = self.run_cmd(["crontab", "-"], input_text=content)
        if res.returncode != 0:
            err = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            return False, f"写入 crontab 失败：{err}"
        return True, "ok"

    def sync_all_jobs(self, root: Path, jobs: Sequence[CronJob]) -> tuple[bool, str]:
        (Path(root) / CRON_LOGS_DIR).mkdir(parents=True, exist_ok=True)
        python_exe = resolve_python_executable(root, "linux")
        managed: list[str] = []
        for job in jobs:
            job.validate()
            managed.extend(build_linux_cron_lines(root, job, python_exe))
        merged = merge_linux_crontab(self._read_crontab(), managed)
        ok, msg = self._write_crontab(merged)
        if not ok:
            return False, msg
        enabled_count = sum(1 for j in jobs if j.enabled)
        return True, f"已同步到 {self.engine_name}（启用 {enabled_count} / 总计 {len(jobs)} 个任务）"

    def sync_job(self, root: Path, job: CronJob) -> tuple[bool, str]:
        jobs = load_cron_jobs(root)
        by_id = {j.id: j for j in jobs}
        by_id[job.id] = job
        return self.sync_all_jobs(root, list(by_id.values()))

    def remove_job(self, root: Path, job_id: str) -> tuple[bool, str]:
        jobs = [j for j in load_cron_jobs(root) if j.id != job_id]
        return self.sync_all_jobs(root, jobs)

    def list_installed_statuses(self, root: Path) -> dict[str, dict[str, Any]]:
        text = self._read_crontab()
        statuses: dict[str, dict[str, Any]] = {}
        marker_re = re.compile(r"#\s*StockBatchManager:([A-Za-z0-9_-]+)\s*$")
        for line in text.splitlines():
            m = marker_re.search(line)
            if m:
                jid = m.group(1)
                statuses[jid] = {"installed": True, "state": "Active"}
        return statuses


def get_os_scheduler_backend(
    platform_name: str | None = None,
    *,
    run_cmd: RunCmdFn = _default_run_cmd,
    launch_agents_dir: Path | None = None,
) -> BaseOSchedulerBackend:
    plat = platform_name or sys.platform
    if plat.startswith("win"):
        return WindowsTaskSchedulerBackend(run_cmd=run_cmd)
    if plat == "darwin":
        return MacOSLaunchdBackend(run_cmd=run_cmd, launch_agents_dir=launch_agents_dir)
    return LinuxCrontabBackend(run_cmd=run_cmd)
