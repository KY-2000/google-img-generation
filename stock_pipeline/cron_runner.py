"""Cross-platform headless executor for scheduled Stock Batch Manager cron jobs."""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Callable, Sequence

from .cli_metadata import active_metadata_chain_ids, load_metadata_chain_config
from .cron_scheduler import (
    CRON_RUNS_DIR,
    GENERATION_METHODS,
    PLATFORM_TARGETS,
    TASK_TYPES,
    CronJob,
    get_cron_job,
    now_local_iso,
    resolve_python_executable,
    update_cron_job_run_state,
)
from .gflow_image import (
    GFLOW_ENGINE_PATCHRIGHT,
    GFLOW_ENGINE_PLAYWRIGHT,
    GFLOW_FALLBACK_LOCAL,
    GFLOW_FALLBACK_MODES,
    GFLOW_FALLBACK_VERTEX,
    GFLOW_TRANSPORT_AUTO,
    GFLOW_VISIBILITY_AUTO,
    GFlowPacing,
    parse_gflow_profiles,
)
from .manager_lanes import preview_for_route, run_lanes
from .manager_runtime import GitWorktreeDirty, ManagerBusyError, git_sync, manager_lock, redactor
from .metadata_generator import AUTO_METADATA_CHAIN_PRESET

GFLOW_FALLBACK_PREF_FILE = Path("output/stock_manager/gflow_fallback.json")
GFLOW_PROFILES_PREF_FILE = Path("output/stock_manager/gflow_profiles.json")


def _load_saved_gflow_prefs(root: Path) -> dict[str, Any]:
    """Read Batch Manager's saved gflow profile, rotation, fallback, and safety preferences."""
    default_engine = GFLOW_ENGINE_PLAYWRIGHT if sys.platform == "darwin" else GFLOW_ENGINE_PATCHRIGHT
    defaults = GFlowPacing()
    prefs: dict[str, Any] = {
        "profiles": (),
        "switch_min": defaults.profile_switch_min_minutes,
        "switch_max": defaults.profile_switch_max_minutes,
        "browser_visibility": GFLOW_VISIBILITY_AUTO,
        "browser_engine": default_engine,
        "transport": GFLOW_TRANSPORT_AUTO,
        "reuse_project": True,
        "fallback": GFLOW_FALLBACK_VERTEX,
    }
    pfile = root / GFLOW_PROFILES_PREF_FILE
    if pfile.is_file():
        try:
            data = json.loads(pfile.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            try:
                prefs["profiles"] = parse_gflow_profiles(data.get("gflow_profiles"))
            except ValueError:
                prefs["profiles"] = ()
            try:
                sw_min = int(data.get("profile_switch_min_minutes", defaults.profile_switch_min_minutes))
                sw_max = int(data.get("profile_switch_max_minutes", defaults.profile_switch_max_minutes))
                if 0 <= sw_min <= sw_max:
                    prefs["switch_min"] = sw_min
                    prefs["switch_max"] = sw_max
            except (TypeError, ValueError):
                pass
            if data.get("browser_visibility"):
                prefs["browser_visibility"] = str(data["browser_visibility"]).strip().lower()
            if data.get("browser_engine"):
                prefs["browser_engine"] = str(data["browser_engine"]).strip().lower()
            if data.get("transport"):
                prefs["transport"] = str(data["transport"]).strip().lower()
            if "reuse_project" in data:
                prefs["reuse_project"] = bool(data["reuse_project"])

    ffile = root / GFLOW_FALLBACK_PREF_FILE
    if ffile.is_file():
        try:
            fdata = json.loads(ffile.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            fdata = {}
        mode = str((fdata or {}).get("gflow_fallback") or "").strip().lower()
        if mode in GFLOW_FALLBACK_MODES:
            prefs["fallback"] = mode
    elif prefs["profiles"]:
        prefs["fallback"] = GFLOW_FALLBACK_LOCAL
    return prefs


def resolve_generation_dispatch(job: CronJob) -> dict[str, Any]:
    """Translate CronJob.generation_method into exact run_lanes routing parameters."""
    method = job.generation_method
    if method == "local":
        return {
            "route": "local",
            "prefer_gflow": False,
            "gflow_only": False,
            "image_model": None,
            "image_quant": job.local_image_quant,
            "text_encoder": "Q4",
        }
    if method == "vertex":
        return {
            "route": "cloud",
            "prefer_gflow": False,
            "gflow_only": False,
            "image_model": job.image_model,
            "image_quant": job.local_image_quant,
            "text_encoder": "Q4",
        }
    if method == "gflow_only":
        return {
            "route": "cloud",
            "prefer_gflow": True,
            "gflow_only": True,
            "image_model": job.image_model,
            "image_quant": job.local_image_quant,
            "text_encoder": "Q4",
        }
    # Default: gflow (cloud gflow with saved fallback policy)
    return {
        "route": "cloud",
        "prefer_gflow": True,
        "gflow_only": False,
        "image_model": job.image_model,
        "image_quant": job.local_image_quant,
        "text_encoder": "Q4",
    }


def resolve_target_platforms(platform: str) -> tuple[str, ...]:
    norm = str(platform or "adobe").strip().lower()
    if norm == "both":
        return ("adobe", "dreamstime")
    if norm == "dreamstime":
        return ("dreamstime",)
    return ("adobe",)


def _default_subprocess_run(cmd: Sequence[str], *, cwd: Path) -> subprocess.CompletedProcess:
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "check": False,
    }
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(list(cmd), **kwargs)


def run_cron_job(
    root: Path,
    job_or_id: CronJob | str,
    *,
    dry_run: bool = False,
    progress: Callable[[str], None] | None = None,
    subprocess_runner: Callable[..., subprocess.CompletedProcess] = _default_subprocess_run,
    lanes_runner=run_lanes,
    preview_fn=preview_for_route,
    git_sync_fn=git_sync,
) -> dict[str, Any]:
    """Execute one scheduled CronJob end-to-end and persist its run log & summary."""
    root = Path(root).resolve()
    job = get_cron_job(root, job_or_id) if isinstance(job_or_id, str) else job_or_id
    if job is None:
        raise ValueError(f"找不到定时任务：{job_or_id!r}")
    job.validate()

    stamp = datetime.now().astimezone().strftime("%Y%m%d_r%H%M%S")
    run_dir = root / CRON_RUNS_DIR / job.id / stamp
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "activity.log"
    redact = redactor(root)
    started_iso = now_local_iso()
    started_mono = time.monotonic()

    def log(msg: str) -> None:
        clean = redact(msg)
        line = f"{now_local_iso()} {clean}"
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        if progress is not None:
            progress(line)

    report: dict[str, Any] = {
        "job_id": job.id,
        "job_name": job.name,
        "task_type": job.task_type,
        "generation_method": job.generation_method,
        "platform": job.platform,
        "dry_run": dry_run,
        "started_at": started_iso,
        "status": "RUNNING",
        "summary": "",
        "log_path": str(log_path),
        "research": None,
        "generation": {},
    }

    update_cron_job_run_state(
        root,
        job.id,
        last_run_at=started_iso,
        last_status="RUNNING",
        last_summary="执行中…",
        last_log_path=str(log_path),
    )

    log(
        f"[cron] 开始执行任务 [{job.name}] ({job.id}) | 类型={TASK_TYPES[job.task_type]} | "
        f"生图方式={GENERATION_METHODS[job.generation_method]} | 平台={PLATFORM_TARGETS[job.platform]}"
    )

    planned_queue_rel: str | None = None
    python_exe = resolve_python_executable(root)

    try:
        # ------------------------------------------------------------------
        # Step 1: Research / Topic Discovery & Queue Planning
        # ------------------------------------------------------------------
        if job.includes_research():
            trends_path: str | None = None
            if not job.skip_trends and job.trends_preset != "none":
                trends_cmd = [
                    python_exe,
                    str(root / "tools" / "fetch_google_trends.py"),
                    "--backend",
                    "trendspyg",
                    "--preset",
                    job.trends_preset,
                    "--gprop",
                    "images",
                    "--geo",
                    job.trends_geo,
                    "--skip-rss",
                    "--skip-categories",
                    "--include-related",
                    "--quiet",
                ]
                log(f"[cron:research] 拉取 Google Trends：preset={job.trends_preset}, geo={job.trends_geo or 'Worldwide'}")
                if dry_run:
                    log(f"[cron:dry-run] 跳过真实 Trends 请求：{' '.join(trends_cmd)}")
                else:
                    tr = subprocess_runner(trends_cmd, cwd=root)
                    if tr.returncode == 0 and (tr.stdout or "").strip():
                        trends_path = [ln.strip() for ln in tr.stdout.splitlines() if ln.strip()][-1]
                        log(f"[cron:research] Trends 报告已保存：{trends_path}")
                    else:
                        err = (tr.stderr or tr.stdout or f"exit {tr.returncode}").strip()
                        log(f"[cron:research] Trends 拉取未成功（将继续复用缓存/无趋势规划）：{err[:300]}")

            plan_cmd = [
                python_exe,
                str(root / "tools" / "plan_stock_queue.py"),
                "--kind",
                "image",
                "--image-type",
                job.research_image_type,
                "--count",
                str(job.research_count),
                "--planner",
                job.planner,
                "--allow-no-trends",
                "--quiet",
            ]
            if trends_path:
                plan_cmd.extend(["--trends", trends_path])

            log(
                f"[cron:research] 启动主题调研规划：planner={job.planner}, "
                f"type={job.research_image_type}, count={job.research_count}"
            )
            if dry_run:
                log(f"[cron:dry-run] 跳过真实规划调用：{' '.join(plan_cmd)}")
                report["research"] = {"status": "DRY_RUN", "trends_path": trends_path, "queue_path": None}
            else:
                pr = subprocess_runner(plan_cmd, cwd=root)
                if pr.returncode != 0:
                    err = (pr.stderr or pr.stdout or f"exit {pr.returncode}").strip()
                    raise RuntimeError(f"主题调研规划失败 (exit {pr.returncode}): {err[:400]}")
                lines = [ln.strip() for ln in (pr.stdout or "").splitlines() if ln.strip()]
                queue_path_str = lines[-1] if lines else ""
                if queue_path_str:
                    qp = Path(queue_path_str)
                    try:
                        planned_queue_rel = qp.resolve().relative_to(root).as_posix()
                    except ValueError:
                        planned_queue_rel = queue_path_str.replace("\\", "/")
                report["research"] = {
                    "status": "COMPLETE",
                    "trends_path": trends_path,
                    "queue_path": planned_queue_rel,
                }
                log(f"[cron:research] 新队列已生成：{planned_queue_rel or '(未返回路径)'}")

        # ------------------------------------------------------------------
        # Step 2: Image Generation & Platform Upload
        # ------------------------------------------------------------------
        if job.includes_generation():
            dispatch = resolve_generation_dispatch(job)
            platforms = resolve_target_platforms(job.platform)
            gflow_prefs = _load_saved_gflow_prefs(root)
            chain_cfg = load_metadata_chain_config(root)
            active_chain = active_metadata_chain_ids(chain_cfg)

            log(
                f"[cron:generate] 路由={dispatch['route']} | prefer_gflow={dispatch['prefer_gflow']} | "
                f"gflow_only={dispatch['gflow_only']} | model={dispatch['image_model'] or dispatch['image_quant']} | "
                f"max_images={job.max_images or '不限'} | 平台={','.join(platforms)} | 草稿上传={job.upload_draft}"
            )

            if dry_run:
                for plat in platforms:
                    report["generation"][plat] = {
                        "status": "DRY_RUN",
                        "route": dispatch["route"],
                        "prefer_gflow": dispatch["prefer_gflow"],
                        "gflow_only": dispatch["gflow_only"],
                    }
                log("[cron:dry-run] 已跳过真实生图与上传。")
            else:
                with manager_lock(root / "output" / "stock_manager" / "manager.lock"):
                    sha = "local"
                    commit_time = now_local_iso()
                    changes: dict[str, Any] = {}
                    # Only attempt git_sync for standalone generation; if dirty/offline, safely scan local incoming queues
                    if job.task_type == "generate":
                        try:
                            sha, commit_time = git_sync_fn(root, incoming_changes=changes)
                            log(f"[cron:generate] Git 已同步：{sha[:10]}")
                        except GitWorktreeDirty:
                            log("[cron:generate] 检测到本地工作区有未提交改动，跳过 git pull，直接扫描本地 queues/incoming/。")
                        except Exception as exc:
                            log(f"[cron:generate] Git 同步跳过（{redact(exc)}），直接扫描本地 queues/incoming/。")

                    pacing = GFlowPacing(
                        profile_switch_min_minutes=gflow_prefs["switch_min"],
                        profile_switch_max_minutes=gflow_prefs["switch_max"],
                    )
                    cdp = os.environ.get("ADOBE_CDP", "http://127.0.0.1:9222")

                    for plat in platforms:
                        plat_run_dir = run_dir / plat
                        plat_run_dir.mkdir(parents=True, exist_ok=True)
                        rows, sources = preview_fn(root, commit_time, changes, dispatch["route"], upload_platform=plat)
                        selectable = [row["source_file"] for row in rows if row.get("selectable")]
                        if planned_queue_rel and planned_queue_rel in selectable:
                            chosen = {planned_queue_rel}
                        else:
                            chosen = set(selectable)
                        if not chosen:
                            log(f"[cron:generate:{plat}] 当前无待跑队列（NO_WORK）。")
                            report["generation"][plat] = {"status": "NO_WORK", "generated": 0, "uploaded": 0}
                            continue

                        log(f"[cron:generate:{plat}] 选中 {len(chosen)} 个待跑队列，开始执行…")
                        lane_key = dispatch["route"]
                        lane_report = lanes_runner(
                            root,
                            sha,
                            commit_time,
                            plat_run_dir,
                            sources=sources,
                            route=dispatch["route"],
                            selected_by_lane={lane_key: chosen},
                            emit=lambda ev, _plat=plat: (
                                log(f"[{_plat}] {ev['message']}") if ev.get("message") else None
                            ),
                            should_stop=lambda: False,
                            stop_file=plat_run_dir / "stop.request",
                            cdp=cdp,
                            profile=None,
                            image_model=dispatch["image_model"],
                            metadata_model=AUTO_METADATA_CHAIN_PRESET,
                            metadata_provider=AUTO_METADATA_CHAIN_PRESET,
                            metadata_chain=active_chain,
                            temperature=1.0,
                            top_p=0.95,
                            max_images=job.max_images,
                            max_workers=1,
                            text_encoder=dispatch["text_encoder"],
                            image_quant=dispatch["image_quant"],
                            upload_platform=plat,
                            gflow_pacing=pacing,
                            gflow_fallback=gflow_prefs["fallback"],
                            gflow_profiles=gflow_prefs["profiles"] if dispatch["prefer_gflow"] else None,
                            gflow_browser_visibility=gflow_prefs["browser_visibility"],
                            gflow_browser_engine=gflow_prefs["browser_engine"],
                            gflow_transport=gflow_prefs["transport"],
                            gflow_reuse_project=gflow_prefs["reuse_project"],
                            prefer_gflow=dispatch["prefer_gflow"],
                            gflow_only=dispatch["gflow_only"],
                            skip_upload=not job.upload_draft,
                        )
                        report["generation"][plat] = {
                            "status": lane_report.get("status", "UNKNOWN"),
                            "generated": lane_report.get("generated", 0),
                            "uploaded": lane_report.get("uploaded", 0),
                            "failed_assets": lane_report.get("failed_assets", 0),
                            "last_error": lane_report.get("last_error", ""),
                        }
                        log(
                            f"[cron:generate:{plat}] 完成：status={lane_report.get('status')} "
                            f"generated={lane_report.get('generated', 0)} uploaded={lane_report.get('uploaded', 0)}"
                        )

        # Compute overall status & crisp summary
        if dry_run:
            overall_status = "DRY_RUN_OK"
            summary = "演练通过（未消耗模型额度）"
        else:
            gen_statuses = [g.get("status", "") for g in report["generation"].values()]
            ok_set = {"COMPLETE", "NO_WORK", "LIMIT_REACHED", "STOPPED"}
            if gen_statuses and any(s not in ok_set for s in gen_statuses):
                overall_status = "FAILED"
            elif gen_statuses and all(s == "NO_WORK" for s in gen_statuses) and not report["research"]:
                overall_status = "NO_WORK"
            elif "LIMIT_REACHED" in gen_statuses:
                overall_status = "LIMIT_REACHED"
            else:
                overall_status = "COMPLETE"

            parts: list[str] = []
            if report["research"]:
                qname = Path(report["research"].get("queue_path") or "").name
                parts.append(f"调研产出 {qname or 'OK'}")
            for plat, g in report["generation"].items():
                parts.append(f"{plat}: {g.get('status')} (生成{g.get('generated', 0)}/上传{g.get('uploaded', 0)})")
            summary = " | ".join(parts) or overall_status

        report["status"] = overall_status
        report["summary"] = summary
    except ManagerBusyError as exc:
        report["status"] = "BUSY_SKIPPED"
        report["summary"] = f"已有任务运行中，本次跳过：{redact(exc)}"
        log(f"[cron] {report['summary']}")
    except Exception as exc:
        report["status"] = "FAILED"
        report["summary"] = redact(exc)
        log(f"[cron] 执行失败：{report['summary']}")
    finally:
        report["finished_at"] = now_local_iso()
        report["elapsed_seconds"] = round(time.monotonic() - started_mono, 2)
        (run_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        update_cron_job_run_state(
            root,
            job.id,
            last_run_at=started_iso,
            last_status=report["status"],
            last_summary=report["summary"],
            last_log_path=str(log_path),
        )
        log(f"[cron] 结束：status={report['status']} elapsed={report['elapsed_seconds']}s")

    return report
