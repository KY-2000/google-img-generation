"""Batch Video Generation & Adobe Draft Upload tab (gflow-cli only) for Adobe Stock Batch Manager."""
from __future__ import annotations

import json
import os
import queue
import threading
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .adobe_csv import validate_csv_videos
from .adobe_uploader import upload_video_draft
from .cli_metadata import (
    AGY_CLI_PROVIDER,
    AUTO_METADATA_CHAIN_PRESET,
    CODEX_CLI_PROVIDER,
    active_metadata_chain_ids,
    format_metadata_chain_short,
    load_metadata_chain_config,
    open_metadata_chain_dialog,
)
from .cli_models import scan_all_cli_models
from .gflow_video import (
    DEFAULT_VIDEO_MODEL,
    DEFAULT_VIDEO_SCALE,
    GFlowVideoPacing,
    NO_1080P_VIDEO_MODELS,
    _discover_gflow_executable,
    check_gflow_auth,
)
from .manager_runtime import open_desktop_target, redactor, validate_cdp
from .queue_planner import validate_and_save_video_queue


VIDEO_TAB_MODELS: tuple[str, ...] = (
    "omni-1.2-flash",
    "veo-lite",
    "veo-lite-lp",
)
VIDEO_TAB_SCALES: tuple[str, ...] = ("1080p", "4k")
VIDEO_METADATA_OPTIONS: tuple[tuple[str, tuple[str, str | None]], ...] = (
    ("Codex CLI", (CODEX_CLI_PROVIDER, None)),
    ("AGY CLI", (AGY_CLI_PROVIDER, None)),
    ("NIM (默认链路)", ("nim", None)),
    ("gemini-3.8-flash (Vertex)", ("vertex", "gemini-3.8-flash")),
    ("gemini-4-hydrogen (Vertex)", ("vertex", "gemini-4-hydrogen")),
    ("跳过 Metadata (仅生视频+QC)", ("skip", None)),
)


def list_video_queue_files(root: Path) -> list[Path]:
    """List video queue JSON files under queues/video/, newest first."""
    folder = root / "queues" / "video"
    if not folder.is_dir():
        return []
    files = [p for p in folder.rglob("*.json") if p.is_file()]
    files.sort(
        key=lambda p: (
            not p.name.casefold().endswith(".example.json"),
            p.stat().st_mtime,
            p.name.casefold(),
        ),
        reverse=True,
    )
    return files


def _resolve_media_path(root: Path, queue_dir: Path, raw: str | None) -> Path | None:
    text = str(raw or "").strip()
    if not text:
        return None
    p = Path(text)
    if p.is_absolute():
        return p
    rel_q = queue_dir / p
    if rel_q.exists():
        return rel_q
    return root / p


def inspect_video_queue_state(root: Path, queue_path: Path) -> dict[str, Any]:
    """Inspect a video queue JSON and its existing output/staging cache under output/stock_videos/<run_id>/."""
    resolved = queue_path if queue_path.is_absolute() else root / queue_path
    data = json.loads(resolved.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("videos"), list):
        raise ValueError(f"无效的视频队列 JSON：{resolved.name}（缺少 run_id 或 videos 列表）")
    run_id = str(data.get("run_id") or resolved.stem).strip() or resolved.stem
    out_dir = root / "output" / "stock_videos" / run_id
    assets_dir = out_dir / "assets"
    staging_dir = out_dir / "adobe_upload"
    csv_path = staging_dir / "adobe_stock_video_metadata.csv"

    clips: list[dict[str, Any]] = []
    ready_count = 0
    missing_media_count = 0

    for idx, raw in enumerate(data["videos"], start=1):
        if not isinstance(raw, dict):
            continue
        asset_id = str(raw.get("asset_id") or f"VID{idx:06d}").strip()
        mode = str(raw.get("mode") or "t2v").strip().lower()
        loop = bool(raw.get("loop", False))
        mode_display = "i2v↻" if (mode == "i2v" and loop) else mode
        init_raw = str(raw.get("initial_frame") or "").strip()
        end_raw = str(raw.get("end_frame") or "").strip()
        raw_refs = raw.get("reference_images") or []
        refs_list = [str(r).strip() for r in raw_refs if str(r).strip()] if isinstance(raw_refs, list) else []

        media_missing = False
        if mode == "i2v":
            init_resolved = _resolve_media_path(root, resolved.parent, init_raw)
            end_resolved = _resolve_media_path(root, resolved.parent, end_raw) if (end_raw and not loop) else None
            if not init_raw:
                media_missing = True
                media_label = "⚠ 缺首帧图"
            elif init_resolved is None or not init_resolved.is_file():
                media_missing = True
                media_label = f"⚠ 找不到 {Path(init_raw).name}"
            elif end_raw and not loop and (end_resolved is None or not end_resolved.is_file()):
                media_missing = True
                media_label = f"⚠ 找不到尾帧 {Path(end_raw).name}"
            else:
                media_label = Path(init_raw).name + (f" → {Path(end_raw).name}" if (end_raw and not loop) else (" (循环)" if loop else ""))
        elif mode == "r2v":
            if not refs_list:
                media_missing = True
                media_label = "⚠ 缺参考图"
            else:
                missing_refs = [
                    r for r in refs_list
                    if (_resolve_media_path(root, resolved.parent, r) is None or not _resolve_media_path(root, resolved.parent, r).is_file())
                ]
                if missing_refs:
                    media_missing = True
                    media_label = f"⚠ {len(missing_refs)}/{len(refs_list)} 图缺失"
                else:
                    media_label = f"{len(refs_list)} 张参考图"
        else:
            media_label = "—"

        if media_missing:
            missing_media_count += 1

        clip_dir = assets_dir / asset_id
        cached_raw = (clip_dir / "raw_gflow.mp4").is_file()
        cached_final = (clip_dir / f"{asset_id}.mp4").is_file()
        cached_staged = (staging_dir / f"{asset_id}.mp4").is_file()
        cached_meta = (clip_dir / "metadata.json").is_file()

        if cached_staged and cached_meta:
            status_label = "已暂存"
            ready_count += 1
        elif cached_final or cached_raw:
            status_label = "已生成(待处理)"
        elif media_missing:
            status_label = "缺素材图片"
        else:
            status_label = "待生成"

        clips.append(
            {
                "index": idx - 1,
                "asset_id": asset_id,
                "theme": str(raw.get("theme") or "").strip(),
                "mode": mode,
                "loop": loop,
                "mode_display": mode_display,
                "model": str(raw.get("model") or DEFAULT_VIDEO_MODEL).strip(),
                "scale": str(raw.get("scale") or DEFAULT_VIDEO_SCALE).strip().lower(),
                "aspect_ratio": str(raw.get("aspect_ratio") or "16:9").strip(),
                "duration": int(raw.get("duration") if raw.get("duration") is not None else 8),
                "category_hint": str(raw.get("category_hint") or "").strip(),
                "prompt": str(raw.get("prompt") or "").strip(),
                "initial_frame": init_raw,
                "end_frame": end_raw,
                "reference_images": refs_list,
                "media_missing": media_missing,
                "media_label": media_label,
                "cached_raw": cached_raw,
                "cached_final": cached_final,
                "cached_staged": cached_staged,
                "cached_meta": cached_meta,
                "status_label": status_label,
            }
        )

    return {
        "run_id": run_id,
        "queue_path": resolved,
        "queue_data": data,
        "output_dir": out_dir,
        "staging_dir": staging_dir,
        "csv_path": csv_path,
        "has_staged_csv": csv_path.is_file(),
        "clips": clips,
        "total": len(clips),
        "ready_count": ready_count,
        "missing_media_count": missing_media_count,
    }


def save_video_queue_media_updates(root: Path, queue_path: Path, queue_data: dict[str, Any]) -> Path:
    """Persist updated i2v/r2v media bindings back to the selected video queue JSON."""
    return validate_and_save_video_queue(root, queue_data, output_path=queue_path)


def execute_video_queue_run(
    *,
    queue_path: Path,
    default_model: str = DEFAULT_VIDEO_MODEL,
    default_scale: str = DEFAULT_VIDEO_SCALE,
    override_model_scale: bool = False,
    max_credits: int | None = 100,
    pacing: GFlowVideoPacing = GFlowVideoPacing(),
    metadata_provider: str = AUTO_METADATA_CHAIN_PRESET,
    metadata_model: str | None = None,
    metadata_chain: list[str] | tuple[str, ...] | str | None = None,
    strip_audio: bool = True,
    auto_fix_fps: bool = True,
    resume: bool = True,
    dry_run: bool = False,
    upload_draft: bool = False,
    upload_resume_after: int = 0,
    cdp: str | None = None,
    selected_asset_ids: set[str] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    progress: Callable[[str], None] = print,
    runner_fn=None,
) -> dict[str, Any]:
    """Run gflow-cli video generation + QC + metadata + optional Adobe draft upload."""
    if runner_fn is None:
        from tools.generate_stock_videos import run_video_queue
        runner_fn = run_video_queue

    eff_cdp = validate_cdp(cdp) if (upload_draft and cdp) else None
    user_data_dir = os.environ.get("ADOBE_USER_DATA_DIR") if upload_draft else None
    return runner_fn(
        queue_path=queue_path,
        default_model=default_model,
        default_scale=default_scale,
        override_model=default_model if override_model_scale else None,
        override_scale=default_scale if override_model_scale else None,
        max_credits=max_credits,
        pacing=pacing,
        metadata_provider=metadata_provider,
        metadata_model=metadata_model,
        metadata_chain=metadata_chain,
        strip_audio=strip_audio,
        auto_fix_fps=auto_fix_fps,
        resume=resume,
        dry_run=dry_run,
        upload_draft=upload_draft,
        upload_resume_after=max(0, int(upload_resume_after or 0)),
        cdp=eff_cdp,
        user_data_dir=user_data_dir,
        selected_asset_ids=selected_asset_ids,
        should_stop=should_stop,
        on_event=on_event,
        progress=progress,
    )


def execute_video_draft_upload_only(
    *,
    root: Path,
    staging_dir: Path,
    csv_path: Path | None = None,
    cdp: str | None = None,
    resume_after: int = 0,
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[str], None] = print,
    upload_fn=upload_video_draft,
) -> dict[str, Any]:
    """Upload already-staged MP4 videos + CSV to Adobe Stock drafts (never clicks final Submit)."""
    resolved_csv = csv_path or (staging_dir / "adobe_stock_video_metadata.csv")
    if not resolved_csv.is_file():
        raise FileNotFoundError(f"未找到已暂存的视频元数据 CSV：{resolved_csv}")
    validate_csv_videos(resolved_csv, staging_dir)
    eff_cdp = validate_cdp(cdp) if cdp else None
    user_data_dir = os.environ.get("ADOBE_USER_DATA_DIR")
    progress(
        f"[video] 开始上传已暂存草稿：{staging_dir.name} (resume_after={max(0, int(resume_after or 0))}, 仅保存草稿不提交)…"
    )
    upload_fn(
        root,
        staging_dir,
        csv_path=resolved_csv,
        cdp=eff_cdp,
        user_data_dir=user_data_dir,
        resume_after=max(0, int(resume_after or 0)),
        should_stop=should_stop,
        progress=progress,
    )
    return {
        "status": "UPLOAD_COMPLETE",
        "staging_dir": str(staging_dir),
        "csv_path": str(resolved_csv),
        "uploaded_draft": True,
    }


class VideoManagerTab:
    """Tab 3 workspace: gflow-cli batch video generation, media binding, QC, metadata, and Adobe draft upload."""

    def __init__(
        self,
        parent,
        root: Path,
        *,
        on_log: Callable[[str], None] | None = None,
        on_metadata_chain_changed: Callable[[dict[str, Any]], None] | None = None,
        on_models_scanned: Callable[[dict[str, Any]], None] | None = None,
    ):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.on_log = on_log
        self.on_metadata_chain_changed = on_metadata_chain_changed
        self.on_models_scanned = on_models_scanned
        self.redact = redactor(root)

        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.running = False
        self.scanning_models = False
        self.cancel_event = threading.Event()
        self.queue_choices: dict[str, Path] = {}
        self.current_queue_path: Path | None = None
        self.current_state: dict[str, Any] | None = None
        self.selected_ids: set[str] = set()
        self.media_dirty = False

        self.metadata_chain_cfg = load_metadata_chain_config(root)
        self.metadata_auto_label = self._format_auto_metadata_label(self.metadata_chain_cfg)
        self.metadata_options = self._build_metadata_options(self.metadata_auto_label)
        self.metadata_option_map = dict(self.metadata_options)

        gflow_exe = _discover_gflow_executable()
        gflow_init_text = f"已找到 {Path(gflow_exe).name}（未检查登录）" if gflow_exe else "未找到 gflow 可执行文件"
        self.gflow_status_var = tk.StringVar(value=gflow_init_text)
        self.queue_label_var = tk.StringVar(value="")
        self.queue_info_var = tk.StringVar(value="请选择 queues/video/ 中的视频队列 JSON")

        self.model_var = tk.StringVar(value=DEFAULT_VIDEO_MODEL)
        self.scale_var = tk.StringVar(value=DEFAULT_VIDEO_SCALE)
        self.override_model_var = tk.BooleanVar(value=False)
        self.max_credits_var = tk.StringVar(value="100")
        self.metadata_label_var = tk.StringVar(value=self.metadata_auto_label)

        self.strip_audio_var = tk.BooleanVar(value=True)
        self.auto_fix_fps_var = tk.BooleanVar(value=True)
        self.resume_var = tk.BooleanVar(value=True)
        self.upscale_min_var = tk.StringVar(value="30")
        self.upscale_max_var = tk.StringVar(value="120")
        self.pause_every_var = tk.StringVar(value="5")
        self.pause_min_var = tk.StringVar(value="15")
        self.pause_max_var = tk.StringVar(value="30")

        self.upload_draft_var = tk.BooleanVar(value=False)
        self.cdp_var = tk.StringVar(value=os.environ.get("ADOBE_CDP", "http://127.0.0.1:9222"))
        self.resume_after_var = tk.StringVar(value="0")

        self.stage_var = tk.StringVar(value="Ready (gflow-cli)")
        self.count_var = tk.StringVar(value="0 / 0 clips")
        self.current_var = tk.StringVar(value="选择视频队列并点击「开始生成视频 (gflow)」")
        self.clip_detail_var = tk.StringVar(value="点击上方视频条目可查看提示词或为 i2v / r2v 绑定首帧与参考图片。")
        self.metrics = {
            key: tk.StringVar(value="—")
            for key in ("total", "pending", "generated", "ready", "failed")
        }

        self.frame = ttk.Frame(parent, padding=(6, 8))
        self.frame.pack(fill="both", expand=True)

        self._build_top_bar()
        self._build_metrics_and_progress()
        self._build_settings_card()
        self._build_clips_card()
        self._build_log_card()

        self.refresh_queues()
        if self.frame.winfo_exists():
            self.frame.after(100, self._poll)

    def _build_top_bar(self):
        ttk = self.ttk
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Label(bar, text="视频引擎:", font=("Segoe UI Semibold", 10)).pack(side="left", padx=(0, 4))
        ttk.Label(bar, text="gflow-cli (仅使用 gflow)", foreground="#194f70", font=("Segoe UI Semibold", 10)).pack(
            side="left", padx=(0, 14)
        )
        ttk.Label(bar, text="状态:").pack(side="left", padx=(0, 4))
        ttk.Label(bar, textvariable=self.gflow_status_var).pack(side="left", padx=(0, 10))
        ttk.Button(bar, text="打开视频队列目录", command=lambda: self._open_dir(self.root / "queues" / "video")).pack(
            side="right"
        )
        ttk.Button(bar, text="打开视频输出目录", command=lambda: self._open_dir(self.root / "output" / "stock_videos")).pack(
            side="right", padx=(0, 6)
        )
        self.auth_check_btn = ttk.Button(bar, text="检查 gflow 登录", command=self.check_auth)
        self.auth_check_btn.pack(side="right", padx=(0, 6))
        self.scan_cli_models_btn = ttk.Button(bar, text="扫描 CLI 模型", command=self.scan_cli_models)
        self.scan_cli_models_btn.pack(side="right", padx=(0, 6))

    def _build_metrics_and_progress(self):
        ttk = self.ttk
        stats = ttk.Frame(self.frame)
        stats.pack(fill="x", pady=(0, 6))
        labels = (
            ("total", "Total"),
            ("pending", "Pending"),
            ("generated", "Generated"),
            ("ready", "QC Passed"),
            ("failed", "Failed"),
        )
        for idx, (key, title) in enumerate(labels):
            stats.columnconfigure(idx, weight=1, uniform="vstats")
            tile = ttk.Frame(stats, style="Card.TFrame", padding=(10, 4))
            tile.grid(row=0, column=idx, sticky="nsew", padx=(0, 8 if idx < 4 else 0))
            ttk.Label(tile, text=title, style="Card.TLabel").pack(anchor="w")
            ttk.Label(tile, textvariable=self.metrics[key], style="Metric.TLabel").pack(anchor="w")

        progress = ttk.Frame(self.frame, style="Card.TFrame", padding=(14, 7))
        progress.pack(fill="x", pady=(0, 6))
        header = ttk.Frame(progress, style="Card.TFrame")
        header.pack(fill="x")
        ttk.Label(header, textvariable=self.stage_var, style="Stage.TLabel").pack(side="left")
        ttk.Label(header, textvariable=self.count_var, style="Card.TLabel").pack(side="right")
        ttk.Label(progress, textvariable=self.current_var, style="Card.TLabel", wraplength=920).pack(anchor="w", pady=(1, 4))
        self.bar = ttk.Progressbar(progress, maximum=1, value=0)
        self.bar.pack(fill="x", pady=(0, 6))

        controls = ttk.Frame(progress, style="Card.TFrame")
        controls.pack(fill="x")
        self.start_btn = ttk.Button(
            controls, text="开始生成视频 (gflow)", command=lambda: self.start_run(dry_run=False), style="Start.TButton"
        )
        self.start_btn.pack(side="left", padx=(0, 8))
        self.dry_run_btn = ttk.Button(
            controls, text="仅校验队列 (Dry Run)", command=lambda: self.start_run(dry_run=True)
        )
        self.dry_run_btn.pack(side="left", padx=(0, 8))
        self.stop_btn = ttk.Button(controls, text="停止", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(0, 8))
        self.upload_only_btn = ttk.Button(
            controls, text="仅上传已暂存草稿", command=self.start_upload_only, state="disabled"
        )
        self.upload_only_btn.pack(side="left")
        self.open_staging_btn = ttk.Button(controls, text="打开暂存目录", command=self._open_current_staging)
        self.open_staging_btn.pack(side="right")

    def _build_settings_card(self):
        ttk = self.ttk
        card = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        card.pack(fill="x", pady=(0, 6))

        r1 = ttk.Frame(card, style="Card.TFrame")
        r1.pack(fill="x", pady=(0, 5))
        ttk.Label(r1, text="视频队列 JSON", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.queue_picker = ttk.Combobox(r1, textvariable=self.queue_label_var, width=42, state="readonly")
        self.queue_picker.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.queue_picker.bind("<<ComboboxSelected>>", self._on_queue_selected)
        self.browse_queue_btn = ttk.Button(r1, text="浏览…", padding=(8, 3), command=self._browse_queue)
        self.browse_queue_btn.pack(side="left", padx=(0, 4))
        self.refresh_queue_btn = ttk.Button(r1, text="刷新", padding=(8, 3), command=self.refresh_queues)
        self.refresh_queue_btn.pack(side="left")

        ttk.Label(card, textvariable=self.queue_info_var, style="Card.TLabel", foreground="#2b5572").pack(
            anchor="w", pady=(0, 5)
        )

        r2 = ttk.Frame(card, style="Card.TFrame")
        r2.pack(fill="x", pady=(0, 5))
        ttk.Label(r2, text="默认模型", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.model_picker = ttk.Combobox(
            r2, textvariable=self.model_var, values=VIDEO_TAB_MODELS, width=14, state="readonly"
        )
        self.model_picker.pack(side="left", padx=(0, 8))
        self.model_picker.bind("<<ComboboxSelected>>", self._on_model_changed)

        ttk.Label(r2, text="分辨率", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.scale_picker = ttk.Combobox(
            r2, textvariable=self.scale_var, values=VIDEO_TAB_SCALES, width=6, state="readonly"
        )
        self.scale_picker.pack(side="left", padx=(0, 8))

        self.override_check = ttk.Checkbutton(
            r2, text="强制覆盖队列设置", variable=self.override_model_var, style="Card.TCheckbutton"
        )
        self.override_check.pack(side="left", padx=(0, 10))

        ttk.Label(r2, text="单条积分上限", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.max_credits_entry = ttk.Entry(r2, textvariable=self.max_credits_var, width=6)
        self.max_credits_entry.pack(side="left", padx=(0, 10))

        ttk.Label(r2, text="Metadata", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.metadata_picker = ttk.Combobox(
            r2,
            textvariable=self.metadata_label_var,
            values=tuple(k for k, _ in self.metadata_options),
            width=26,
            state="readonly",
        )
        self.metadata_picker.pack(side="left", padx=(0, 4))
        self.metadata_order_btn = ttk.Button(
            r2, text="顺序…", padding=(6, 2), command=self._open_metadata_order_dialog
        )
        self.metadata_order_btn.pack(side="left")

        r3 = ttk.Frame(card, style="Card.TFrame")
        r3.pack(fill="x", pady=(0, 5))
        self.strip_audio_check = ttk.Checkbutton(
            r3, text="移除 AI 音轨(推荐)", variable=self.strip_audio_var, style="Card.TCheckbutton"
        )
        self.strip_audio_check.pack(side="left", padx=(0, 10))
        self.fix_fps_check = ttk.Checkbutton(
            r3, text="自动修复帧率", variable=self.auto_fix_fps_var, style="Card.TCheckbutton"
        )
        self.fix_fps_check.pack(side="left", padx=(0, 10))
        self.resume_check = ttk.Checkbutton(
            r3, text="断点续传 (--resume)", variable=self.resume_var, style="Card.TCheckbutton"
        )
        self.resume_check.pack(side="left", padx=(0, 14))

        ttk.Label(r3, text="放大前等(s)", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.upscale_min_entry = ttk.Entry(r3, textvariable=self.upscale_min_var, width=4)
        self.upscale_min_entry.pack(side="left", padx=(0, 3))
        ttk.Label(r3, text="-", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.upscale_max_entry = ttk.Entry(r3, textvariable=self.upscale_max_var, width=4)
        self.upscale_max_entry.pack(side="left", padx=(0, 10))
        ttk.Label(r3, text="每", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.pause_every_entry = ttk.Entry(r3, textvariable=self.pause_every_var, width=3)
        self.pause_every_entry.pack(side="left", padx=(0, 3))
        ttk.Label(r3, text="条停(分)", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.pause_min_entry = ttk.Entry(r3, textvariable=self.pause_min_var, width=3)
        self.pause_min_entry.pack(side="left", padx=(0, 3))
        ttk.Label(r3, text="-", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.pause_max_entry = ttk.Entry(r3, textvariable=self.pause_max_var, width=3)
        self.pause_max_entry.pack(side="left")

        r4 = ttk.Frame(card, style="Card.TFrame")
        r4.pack(fill="x")
        self.upload_draft_check = ttk.Checkbutton(
            r4,
            text="完成后自动上传 Adobe 草稿（绝不点击最终提交）",
            variable=self.upload_draft_var,
            style="Card.TCheckbutton",
        )
        self.upload_draft_check.pack(side="left", padx=(0, 12))
        ttk.Label(r4, text="Browser CDP", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.cdp_entry = ttk.Entry(r4, textvariable=self.cdp_var, width=22)
        self.cdp_entry.pack(side="left", padx=(0, 10))
        ttk.Label(r4, text="跳过已传(--resume-after)", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.resume_after_entry = ttk.Entry(r4, textvariable=self.resume_after_var, width=4)
        self.resume_after_entry.pack(side="left")

    def _build_clips_card(self):
        ttk = self.ttk
        card = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        card.pack(fill="both", expand=True, pady=(0, 6))

        top = ttk.Frame(card, style="Card.TFrame")
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="队列视频清单（点击「选」列切换是否执行；选中条目可在下方为 i2v / r2v 绑定图片）", style="AssetTitle.TLabel").pack(
            side="left"
        )

        cols = (
            ("sel", "选", 34, "center"),
            ("id", "Asset ID", 86, "w"),
            ("mode", "模式", 56, "center"),
            ("aspect", "画幅", 52, "center"),
            ("dur", "时长", 46, "center"),
            ("scale", "分辨率", 56, "center"),
            ("media", "首帧 / 参考图", 150, "w"),
            ("theme", "Theme", 280, "w"),
            ("status", "状态", 96, "center"),
        )
        tree_box = ttk.Frame(card, style="Card.TFrame")
        tree_box.pack(fill="both", expand=True)
        self.clips_tree = ttk.Treeview(
            tree_box, show="headings", selectmode="browse", columns=[c[0] for c in cols]
        )
        scroll = ttk.Scrollbar(tree_box, orient="vertical", command=self.clips_tree.yview)
        self.clips_tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.clips_tree.pack(side="left", fill="both", expand=True)
        for col_id, heading, width, anchor in cols:
            self.clips_tree.heading(col_id, text=heading)
            self.clips_tree.column(col_id, width=width, minwidth=30, stretch=(col_id == "theme"), anchor=anchor)
        self.clips_tree.tag_configure("missing", foreground="#a33232")
        self.clips_tree.tag_configure("ready", foreground="#21634d")
        self.clips_tree.bind("<ButtonRelease-1>", self._on_tree_click)
        self.clips_tree.bind("<space>", self._on_tree_space)
        self.clips_tree.bind("<<TreeviewSelect>>", self._on_clip_select)

        tools = ttk.Frame(card, style="Card.TFrame")
        tools.pack(fill="x", pady=(6, 4))
        self.sel_all_btn = ttk.Button(tools, text="全选", padding=(7, 3), command=lambda: self._select_clips("all"))
        self.sel_all_btn.pack(side="left", padx=(0, 4))
        self.sel_none_btn = ttk.Button(tools, text="全不选", padding=(7, 3), command=lambda: self._select_clips("none"))
        self.sel_none_btn.pack(side="left", padx=(0, 4))
        self.sel_pending_btn = ttk.Button(
            tools, text="仅选未暂存", padding=(7, 3), command=lambda: self._select_clips("pending")
        )
        self.sel_pending_btn.pack(side="left")

        self.save_media_btn = ttk.Button(
            tools, text="保存图片绑定", padding=(8, 3), command=self._save_media_bindings, state="disabled"
        )
        self.save_media_btn.pack(side="right")
        self.clear_media_btn = ttk.Button(
            tools, text="清除图片", padding=(7, 3), command=self._clear_selected_clip_media, state="disabled"
        )
        self.clear_media_btn.pack(side="right", padx=(0, 4))
        self.bind_refs_btn = ttk.Button(
            tools, text="绑定参考图(R2V)…", padding=(7, 3), command=self._bind_selected_ref_images, state="disabled"
        )
        self.bind_refs_btn.pack(side="right", padx=(0, 4))
        self.bind_end_btn = ttk.Button(
            tools, text="绑定尾帧(I2V)…", padding=(7, 3), command=self._bind_selected_end_frame, state="disabled"
        )
        self.bind_end_btn.pack(side="right", padx=(0, 4))
        self.bind_init_btn = ttk.Button(
            tools, text="绑定首帧(I2V)…", padding=(7, 3), command=self._bind_selected_initial_frame, state="disabled"
        )
        self.bind_init_btn.pack(side="right", padx=(0, 4))

        ttk.Label(card, textvariable=self.clip_detail_var, style="Card.TLabel", foreground="#3a4e60", wraplength=960).pack(
            anchor="w"
        )

    def _build_log_card(self):
        tk, ttk = self.tk, self.ttk
        card = ttk.Frame(self.frame, style="Card.TFrame", padding=(10, 6))
        card.pack(fill="x")
        ttk.Label(card, text="视频任务实时日志 (gflow / ffmpeg / ffprobe / Adobe)", style="AssetTitle.TLabel").pack(
            anchor="w", pady=(0, 3)
        )
        box = ttk.Frame(card, style="Card.TFrame")
        box.pack(fill="x")
        self.log_text = tk.Text(
            box, height=5, wrap="word", font=("Consolas", 9),
            background="#142331", foreground="#e6eff4", relief="flat", padx=8, pady=5, state="disabled",
        )
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="x", expand=True)

    def append_log(self, message: str):
        clean = self.redact(message)
        stamp = datetime.now().strftime("%H:%M:%S")
        line = f"{stamp}  {clean}\n"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line)
        if int(self.log_text.index("end-1c").split(".")[0]) > 1500:
            self.log_text.delete("1.0", "301.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        if self.on_log:
            self.on_log(f"[Video] {clean}")

    def _open_dir(self, path: Path):
        try:
            path.mkdir(parents=True, exist_ok=True)
            open_desktop_target(str(path))
        except OSError as exc:
            self.append_log(f"无法打开目录：{exc}")

    def _open_current_staging(self):
        if self.current_state is not None:
            self._open_dir(Path(self.current_state["staging_dir"]))
        else:
            self._open_dir(self.root / "output" / "stock_videos")

    def _on_model_changed(self, _event=None):
        if self.model_var.get() in NO_1080P_VIDEO_MODELS and self.scale_var.get() == "1080p":
            self.scale_var.set("4k")
            self.append_log(f"{self.model_var.get()} 在 Flow 上仅支持 4K 导出，已自动切换分辨率为 4k。")

    def check_auth(self):
        if self.running:
            return
        self.auth_check_btn.state(["disabled"])
        self.gflow_status_var.set("正在检查 gflow auth status…")

        def _worker():
            ok, msg = check_gflow_auth()
            self.events.put({"auth_result": (ok, self.redact(msg))})

        threading.Thread(target=_worker, daemon=True).start()

    def scan_cli_models(self):
        if self.running or self.scanning_models:
            return
        self.scanning_models = True
        self.scan_cli_models_btn.state(["disabled"])
        self.current_var.set("正在扫描本机 codex CLI 与 agy CLI 可用模型…")

        def _worker():
            try:
                res = scan_all_cli_models(self.root)
            except Exception as exc:
                self.events.put({"cli_models_scan_error": self.redact(exc)})
            else:
                self.events.put({"cli_models_scanned": res})

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_queues(self, *, prefer_path: Path | None = None):
        files = list_video_queue_files(self.root)
        mapping: dict[str, Path] = {}
        for path in files:
            try:
                rel = path.relative_to(self.root / "queues" / "video").as_posix()
            except ValueError:
                rel = path.name
            mapping[rel] = path
        if prefer_path is not None and prefer_path.is_file() and prefer_path.resolve() not in {p.resolve() for p in mapping.values()}:
            mapping[prefer_path.name] = prefer_path
        self.queue_choices = mapping
        labels = tuple(mapping.keys())
        self.queue_picker.configure(values=labels)
        if not labels:
            self.queue_label_var.set("")
            self.current_queue_path = None
            self.current_state = None
            self.selected_ids.clear()
            self._render_clips()
            self._sync_buttons()
            self.queue_info_var.set("queues/video/ 中暂无视频队列 JSON，可在「主题调研与提示词」Tab 选择视频模式生成。")
            return

        chosen_label = labels[0]
        if prefer_path is not None:
            resolved_pref = prefer_path.resolve()
            for lbl, p in mapping.items():
                if p.resolve() == resolved_pref:
                    chosen_label = lbl
                    break
        elif self.queue_label_var.get() in mapping:
            chosen_label = self.queue_label_var.get()

        self.queue_label_var.set(chosen_label)
        self._load_queue(mapping[chosen_label])

    def select_queue_file(self, queue_path: Path):
        """Public handoff target called when Tab 1 saves a new video queue."""
        self.refresh_queues(prefer_path=queue_path)
        self.append_log(f"已载入来自提示词规划的视频队列：{queue_path.name}")
        if self.current_state and self.current_state.get("missing_media_count", 0) > 0:
            self.current_var.set(
                f"队列已载入：{queue_path.name}（注意：有 {self.current_state['missing_media_count']} 条 i2v/r2v 尚未绑定图片，请在下方绑定并保存后再生成）"
            )
        else:
            self.current_var.set(f"队列已载入：{queue_path.name}，确认参数后点击「开始生成视频 (gflow)」")

    def _on_queue_selected(self, _event=None):
        chosen = self.queue_label_var.get()
        path = self.queue_choices.get(chosen)
        if path is not None:
            self._load_queue(path)

    def _browse_queue(self):
        from tkinter import filedialog

        init_dir = self.root / "queues" / "video"
        if not init_dir.is_dir():
            init_dir = self.root
        selected = filedialog.askopenfilename(
            title="选择视频队列 JSON",
            initialdir=str(init_dir),
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not selected:
            return
        self.select_queue_file(Path(selected))

    def _load_queue(self, path: Path, *, preserve_selection: bool = False):
        try:
            state = inspect_video_queue_state(self.root, path)
        except Exception as exc:
            self.current_queue_path = None
            self.current_state = None
            self.selected_ids.clear()
            self.queue_info_var.set(f"无法解析视频队列：{exc}")
            self._render_clips()
            self._sync_buttons()
            return
        self.current_queue_path = path
        self.current_state = state
        self.media_dirty = False
        valid_ids = {c["asset_id"] for c in state["clips"]}
        if preserve_selection:
            self.selected_ids &= valid_ids
        else:
            self.selected_ids = set(valid_ids)
        missing_txt = f" · ⚠ {state['missing_media_count']} 条缺素材图片" if state["missing_media_count"] else ""
        csv_txt = " · 已有暂存 CSV" if state["has_staged_csv"] else ""
        self.queue_info_var.set(
            f"Run ID: {state['run_id']}  |  共 {state['total']} 条 · 已暂存 {state['ready_count']} 条{csv_txt}{missing_txt}"
        )
        self.metrics["total"].set(str(state["total"]))
        self.metrics["pending"].set(str(max(0, state["total"] - state["ready_count"])))
        self.metrics["generated"].set(str(sum(1 for c in state["clips"] if c["cached_raw"] or c["cached_final"])))
        self.metrics["ready"].set(str(state["ready_count"]))
        self.metrics["failed"].set("0")
        self._render_clips()
        self._sync_buttons()

    def _render_clips(self):
        for iid in self.clips_tree.get_children():
            self.clips_tree.delete(iid)
        if not self.current_state:
            self.clip_detail_var.set("暂无加载的视频队列。")
            self._sync_clip_media_buttons()
            return
        for clip in self.current_state["clips"]:
            aid = clip["asset_id"]
            checked = "☑" if aid in self.selected_ids else "☐"
            tags = ("missing",) if clip["media_missing"] else (("ready",) if clip["cached_staged"] and clip["cached_meta"] else ())
            self.clips_tree.insert(
                "",
                "end",
                iid=aid,
                values=(
                    checked,
                    aid,
                    clip["mode_display"],
                    clip["aspect_ratio"],
                    f"{clip['duration']}s",
                    clip["scale"],
                    clip["media_label"],
                    clip["theme"],
                    clip["status_label"],
                ),
                tags=tags,
            )
        if self.current_state["clips"]:
            first_id = self.current_state["clips"][0]["asset_id"]
            self.clips_tree.selection_set(first_id)
            self.clips_tree.focus(first_id)
            self._on_clip_select()
        else:
            self._sync_clip_media_buttons()

    def _toggle_clip_selection(self, asset_id: str):
        if self.running or not asset_id:
            return
        if asset_id in self.selected_ids:
            self.selected_ids.remove(asset_id)
        else:
            self.selected_ids.add(asset_id)
        if self.clips_tree.exists(asset_id):
            self.clips_tree.set(asset_id, "sel", "☑" if asset_id in self.selected_ids else "☐")
        self._sync_buttons()

    def _on_tree_click(self, event):
        row_id = self.clips_tree.identify_row(event.y)
        col = self.clips_tree.identify_column(event.x)
        if row_id and col == "#1":
            self._toggle_clip_selection(row_id)

    def _on_tree_space(self, _event=None):
        focus_id = self.clips_tree.focus()
        if focus_id:
            self._toggle_clip_selection(focus_id)

    def _select_clips(self, mode: str):
        if self.running or not self.current_state:
            return
        clips = self.current_state["clips"]
        if mode == "all":
            self.selected_ids = {c["asset_id"] for c in clips}
        elif mode == "none":
            self.selected_ids.clear()
        elif mode == "pending":
            self.selected_ids = {c["asset_id"] for c in clips if not (c["cached_staged"] and c["cached_meta"])}
        for c in clips:
            aid = c["asset_id"]
            if self.clips_tree.exists(aid):
                self.clips_tree.set(aid, "sel", "☑" if aid in self.selected_ids else "☐")
        self._sync_buttons()

    def _selected_clip_dict(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        if not self.current_state:
            return None, None
        sel = self.clips_tree.selection()
        if not sel:
            return None, None
        aid = sel[0]
        clip_view = next((c for c in self.current_state["clips"] if c["asset_id"] == aid), None)
        raw_videos = self.current_state["queue_data"].get("videos") or []
        raw_entry = next((v for v in raw_videos if isinstance(v, dict) and str(v.get("asset_id") or "").strip() == aid), None)
        return clip_view, raw_entry

    def _on_clip_select(self, _event=None):
        clip_view, _raw = self._selected_clip_dict()
        if clip_view is None:
            self.clip_detail_var.set("点击上方视频条目可查看提示词或为 i2v / r2v 绑定图片。")
        else:
            prompt_preview = clip_view["prompt"]
            if len(prompt_preview) > 220:
                prompt_preview = prompt_preview[:217].rstrip() + "…"
            self.clip_detail_var.set(
                f"[{clip_view['asset_id']} · {clip_view['mode_display']} · {clip_view['model']}] {prompt_preview}"
            )
        self._sync_clip_media_buttons()

    def _sync_clip_media_buttons(self):
        clip_view, _raw = self._selected_clip_dict()
        if self.running or clip_view is None:
            for btn in (self.bind_init_btn, self.bind_end_btn, self.bind_refs_btn, self.clear_media_btn):
                btn.state(["disabled"])
            self.save_media_btn.state(["disabled"])
            return
        mode = clip_view["mode"]
        self.bind_init_btn.state(["!disabled"] if mode == "i2v" else ["disabled"])
        self.bind_end_btn.state(["!disabled"] if (mode == "i2v" and not clip_view["loop"]) else ["disabled"])
        self.bind_refs_btn.state(["!disabled"] if mode == "r2v" else ["disabled"])
        has_media = bool(clip_view["initial_frame"] or clip_view["end_frame"] or clip_view["reference_images"])
        self.clear_media_btn.state(["!disabled"] if has_media else ["disabled"])
        self.save_media_btn.state(["!disabled"] if self.media_dirty else ["disabled"])

    def _rel_media_str(self, selected: str) -> str:
        p = Path(selected)
        try:
            return p.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()

    def _bind_selected_initial_frame(self):
        from tkinter import filedialog

        clip_view, raw = self._selected_clip_dict()
        if clip_view is None or raw is None or clip_view["mode"] != "i2v":
            return
        selected = filedialog.askopenfilename(
            title=f"为 {clip_view['asset_id']} 绑定首帧图 (I2V initial_frame)",
            initialdir=str(self.root / "output" if (self.root / "output").is_dir() else self.root),
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if not selected:
            return
        raw["initial_frame"] = self._rel_media_str(selected)
        self.media_dirty = True
        self._refresh_in_memory_clips(focus_id=clip_view["asset_id"])

    def _bind_selected_end_frame(self):
        from tkinter import filedialog

        clip_view, raw = self._selected_clip_dict()
        if clip_view is None or raw is None or clip_view["mode"] != "i2v" or clip_view["loop"]:
            return
        selected = filedialog.askopenfilename(
            title=f"为 {clip_view['asset_id']} 绑定尾帧图 (I2V end_frame)",
            initialdir=str(self.root / "output" if (self.root / "output").is_dir() else self.root),
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if not selected:
            return
        raw["end_frame"] = self._rel_media_str(selected)
        self.media_dirty = True
        self._refresh_in_memory_clips(focus_id=clip_view["asset_id"])

    def _bind_selected_ref_images(self):
        from tkinter import filedialog

        clip_view, raw = self._selected_clip_dict()
        if clip_view is None or raw is None or clip_view["mode"] != "r2v":
            return
        selected = filedialog.askopenfilenames(
            title=f"为 {clip_view['asset_id']} 绑定参考图/元素 (R2V，可多选)",
            initialdir=str(self.root / "output" if (self.root / "output").is_dir() else self.root),
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if not selected:
            return
        raw["reference_images"] = [self._rel_media_str(item) for item in selected]
        self.media_dirty = True
        self._refresh_in_memory_clips(focus_id=clip_view["asset_id"])

    def _clear_selected_clip_media(self):
        clip_view, raw = self._selected_clip_dict()
        if clip_view is None or raw is None:
            return
        raw.pop("initial_frame", None)
        raw.pop("end_frame", None)
        raw.pop("reference_images", None)
        self.media_dirty = True
        self._refresh_in_memory_clips(focus_id=clip_view["asset_id"])

    def _refresh_in_memory_clips(self, *, focus_id: str | None = None):
        if self.current_state is None or self.current_queue_path is None:
            return
        # Re-evaluate media labels in-place before saving
        resolved = self.current_queue_path
        data = self.current_state["queue_data"]
        for clip_view, raw in zip(self.current_state["clips"], data.get("videos") or ()):
            mode = clip_view["mode"]
            loop = clip_view["loop"]
            init_raw = str(raw.get("initial_frame") or "").strip()
            end_raw = str(raw.get("end_frame") or "").strip()
            refs_list = [str(r).strip() for r in (raw.get("reference_images") or []) if str(r).strip()]
            clip_view["initial_frame"] = init_raw
            clip_view["end_frame"] = end_raw
            clip_view["reference_images"] = refs_list
            media_missing = False
            if mode == "i2v":
                init_p = _resolve_media_path(self.root, resolved.parent, init_raw)
                if not init_raw or init_p is None or not init_p.is_file():
                    media_missing = True
                    media_label = "⚠ 缺首帧图" if not init_raw else f"⚠ 找不到 {Path(init_raw).name}"
                else:
                    media_label = Path(init_raw).name + (f" → {Path(end_raw).name}" if (end_raw and not loop) else (" (循环)" if loop else ""))
            elif mode == "r2v":
                if not refs_list:
                    media_missing = True
                    media_label = "⚠ 缺参考图"
                else:
                    media_label = f"{len(refs_list)} 张参考图"
            else:
                media_label = "—"
            clip_view["media_missing"] = media_missing
            clip_view["media_label"] = media_label
        self._render_clips()
        if focus_id and self.clips_tree.exists(focus_id):
            self.clips_tree.selection_set(focus_id)
            self.clips_tree.focus(focus_id)
            self._on_clip_select()
        self.save_media_btn.state(["!disabled"])
        self.current_var.set("已更新图片绑定，点击「保存图片绑定」写入队列 JSON（运行前也会自动保存）。")

    def _save_media_bindings(self) -> bool:
        if not self.media_dirty or self.current_queue_path is None or self.current_state is None:
            return True
        try:
            save_video_queue_media_updates(
                self.root, self.current_queue_path, deepcopy(self.current_state["queue_data"])
            )
        except Exception as exc:
            self.append_log(f"保存图片绑定失败：{exc}")
            self.current_var.set(f"保存图片绑定失败：{exc}")
            return False
        self.media_dirty = False
        self.append_log(f"已保存 i2v/r2v 图片绑定到 {self.current_queue_path.name}")
        self._load_queue(self.current_queue_path, preserve_selection=True)
        return True

    def _sync_buttons(self):
        has_queue = self.current_state is not None and bool(self.current_state.get("clips"))
        has_sel = has_queue and bool(self.selected_ids)
        has_csv = bool(self.current_state and self.current_state.get("has_staged_csv"))
        if self.running:
            self.start_btn.state(["disabled"])
            self.dry_run_btn.state(["disabled"])
            self.upload_only_btn.state(["disabled"])
            self.stop_btn.state(["!disabled"])
        else:
            self.start_btn.state(["!disabled"] if has_sel else ["disabled"])
            self.dry_run_btn.state(["!disabled"] if has_sel else ["disabled"])
            self.upload_only_btn.state(["!disabled"] if has_csv else ["disabled"])
            self.stop_btn.state(["disabled"])
        self._sync_clip_media_buttons()

    @staticmethod
    def _format_auto_metadata_label(cfg: dict[str, Any]) -> str:
        return f"自动顺序 ({format_metadata_chain_short(active_metadata_chain_ids(cfg))})"

    @staticmethod
    def _build_metadata_options(auto_label: str) -> tuple[tuple[str, tuple[str, str | None]], ...]:
        return (
            (auto_label, (AUTO_METADATA_CHAIN_PRESET, None)),
            *VIDEO_METADATA_OPTIONS,
        )

    def refresh_metadata_chain_ui(self, cfg: dict[str, Any] | None = None):
        was_auto = self.metadata_label_var.get() == self.metadata_auto_label or self.metadata_label_var.get().startswith("自动顺序")
        self.metadata_chain_cfg = cfg if cfg is not None else load_metadata_chain_config(self.root)
        self.metadata_auto_label = self._format_auto_metadata_label(self.metadata_chain_cfg)
        self.metadata_options = self._build_metadata_options(self.metadata_auto_label)
        self.metadata_option_map = dict(self.metadata_options)
        if hasattr(self, "metadata_picker"):
            self.metadata_picker.configure(values=tuple(k for k, _ in self.metadata_options))
        if was_auto:
            self.metadata_label_var.set(self.metadata_auto_label)

    def _open_metadata_order_dialog(self):
        def _on_saved(saved_cfg: dict[str, Any]):
            self.refresh_metadata_chain_ui(saved_cfg)
            self.metadata_label_var.set(self.metadata_auto_label)
            self.append_log(f"已更新 Metadata 回退顺序：{self.metadata_auto_label}")
            if self.on_metadata_chain_changed is not None:
                self.on_metadata_chain_changed(saved_cfg)

        def _on_scanned(scan_res: dict[str, Any]):
            self.append_log(scan_res.get("summary_text") or "CLI 模型已刷新")
            if self.on_models_scanned is not None:
                self.on_models_scanned(scan_res)

        open_metadata_chain_dialog(
            self.frame.winfo_toplevel(), self.root, on_saved=_on_saved, on_models_scanned=_on_scanned
        )

    def _set_controls_running(self, running: bool):
        self.running = running
        state = ["disabled"] if running else ["!disabled"]
        for widget in (
            self.auth_check_btn, self.scan_cli_models_btn, self.queue_picker, self.browse_queue_btn, self.refresh_queue_btn,
            self.model_picker, self.scale_picker, self.override_check, self.max_credits_entry,
            self.metadata_picker, self.metadata_order_btn, self.strip_audio_check, self.fix_fps_check, self.resume_check,
            self.upscale_min_entry, self.upscale_max_entry, self.pause_every_entry,
            self.pause_min_entry, self.pause_max_entry, self.upload_draft_check,
            self.cdp_entry, self.resume_after_entry,
            self.sel_all_btn, self.sel_none_btn, self.sel_pending_btn,
        ):
            widget.state(state)
        self._sync_buttons()

    def _parse_run_settings(self) -> dict[str, Any]:
        if self.current_queue_path is None or self.current_state is None:
            raise ValueError("请先选择一个视频队列 JSON。")
        if not self.selected_ids:
            raise ValueError("请至少勾选一条视频再运行。")
        raw_credits = self.max_credits_var.get().strip()
        if raw_credits:
            max_credits = int(raw_credits)
            if max_credits < 0:
                raise ValueError("单条积分上限必须为 ≥ 0 的整数，或留空表示不限。")
        else:
            max_credits = None
        pacing = GFlowVideoPacing(
            upscale_min_seconds=int(self.upscale_min_var.get().strip()),
            upscale_max_seconds=int(self.upscale_max_var.get().strip()),
            pause_after_videos=int(self.pause_every_var.get().strip()),
            pause_min_minutes=int(self.pause_min_var.get().strip()),
            pause_max_minutes=int(self.pause_max_var.get().strip()),
        )
        resume_after = int(self.resume_after_var.get().strip() or "0")
        if resume_after < 0:
            raise ValueError("--resume-after 必须为 ≥ 0 的整数。")
        meta_provider, meta_model = self.metadata_option_map.get(
            self.metadata_label_var.get(), (AUTO_METADATA_CHAIN_PRESET, None)
        )
        meta_chain = (
            active_metadata_chain_ids(load_metadata_chain_config(self.root))
            if meta_provider == AUTO_METADATA_CHAIN_PRESET
            else None
        )
        cdp = self.cdp_var.get().strip() or None
        if self.upload_draft_var.get() and cdp:
            cdp = validate_cdp(cdp)
        return {
            "queue_path": self.current_queue_path,
            "default_model": self.model_var.get().strip() or DEFAULT_VIDEO_MODEL,
            "default_scale": self.scale_var.get().strip().lower() or DEFAULT_VIDEO_SCALE,
            "override_model_scale": bool(self.override_model_var.get()),
            "max_credits": max_credits,
            "pacing": pacing,
            "metadata_provider": meta_provider,
            "metadata_model": meta_model,
            "metadata_chain": meta_chain,
            "strip_audio": bool(self.strip_audio_var.get()),
            "auto_fix_fps": bool(self.auto_fix_fps_var.get()),
            "resume": bool(self.resume_var.get()),
            "upload_draft": bool(self.upload_draft_var.get()),
            "upload_resume_after": resume_after,
            "cdp": cdp,
            "selected_asset_ids": set(self.selected_ids),
        }

    def start_run(self, *, dry_run: bool = False):
        if self.running:
            return
        if self.media_dirty and not self._save_media_bindings():
            return
        try:
            cfg = self._parse_run_settings()
        except ValueError as exc:
            self.current_var.set(str(exc))
            self.append_log(f"参数错误：{exc}")
            return

        self.cancel_event = threading.Event()
        self._set_controls_running(True)
        total = len(cfg["selected_asset_ids"])
        self.bar.configure(maximum=max(1, total), value=0)
        self.count_var.set(f"0 / {total} clips")
        self.stage_var.set("Dry Run Validating…" if dry_run else "Starting gflow-cli video pipeline…")
        self.current_var.set(f"队列：{cfg['queue_path'].name}（{total} 条）")
        self.metrics["total"].set(str(total))
        self.metrics["pending"].set(str(total))
        self.metrics["generated"].set("0")
        self.metrics["ready"].set("0")
        self.metrics["failed"].set("0")
        self.append_log(
            f"开始{'校验 (Dry Run)' if dry_run else '生成'}视频队列 {cfg['queue_path'].name} "
            f"(gflow-cli, {total} 条, model={cfg['default_model']}, scale={cfg['default_scale']}, "
            f"max_credits={cfg['max_credits']})"
        )

        def _worker():
            def emit_log(msg: str):
                self.events.put({"log": self.redact(msg)})

            def emit_event(payload: dict[str, Any]):
                self.events.put({"event": payload})

            try:
                summary = execute_video_queue_run(
                    **cfg,
                    dry_run=dry_run,
                    should_stop=self.cancel_event.is_set,
                    on_event=emit_event,
                    progress=emit_log,
                )
            except Exception as exc:
                self.events.put({"error": self.redact(exc)})
            else:
                self.events.put({"done": summary})

        threading.Thread(target=_worker, daemon=True).start()

    def start_upload_only(self):
        if self.running or self.current_state is None:
            return
        staging_dir = Path(self.current_state["staging_dir"])
        csv_path = Path(self.current_state["csv_path"])
        try:
            resume_after = int(self.resume_after_var.get().strip() or "0")
            if resume_after < 0:
                raise ValueError("--resume-after 必须为 ≥ 0 的整数。")
            cdp = self.cdp_var.get().strip() or None
            if cdp:
                cdp = validate_cdp(cdp)
        except ValueError as exc:
            self.current_var.set(str(exc))
            self.append_log(f"参数错误：{exc}")
            return

        self.cancel_event = threading.Event()
        self._set_controls_running(True)
        self.stage_var.set("Uploading Adobe video drafts…")
        self.current_var.set(f"正在上传暂存目录：{staging_dir.name}（仅保存草稿，不点最终提交）")

        def _worker():
            try:
                res = execute_video_draft_upload_only(
                    root=self.root,
                    staging_dir=staging_dir,
                    csv_path=csv_path,
                    cdp=cdp,
                    resume_after=resume_after,
                    should_stop=self.cancel_event.is_set,
                    progress=lambda msg: self.events.put({"log": self.redact(msg)}),
                )
            except Exception as exc:
                self.events.put({"error": self.redact(exc)})
            else:
                self.events.put({"upload_done": res})

        threading.Thread(target=_worker, daemon=True).start()

    def stop(self):
        if self.running:
            self.cancel_event.set()
            self.stop_btn.state(["disabled"])
            self.stage_var.set("Stopping…")
            self.append_log("已请求停止，将在当前安全边界退出。")

    def _poll(self):
        for _ in range(80):
            try:
                msg = self.events.get_nowait()
            except queue.Empty:
                break
            if "auth_result" in msg:
                ok, detail = msg["auth_result"]
                self.gflow_status_var.set(f"已登录 ({detail})" if ok else f"未登录 / 异常：{detail}")
                self.append_log(f"gflow auth status: {'OK - ' if ok else 'FAIL - '}{detail}")
                if not self.running:
                    self.auth_check_btn.state(["!disabled"])
            if "cli_models_scanned" in msg:
                self.scanning_models = False
                if not self.running:
                    self.scan_cli_models_btn.state(["!disabled"])
                res = msg["cli_models_scanned"]
                txt = str(res.get("summary_text") or "CLI 模型扫描完成")
                self.current_var.set(txt)
                self.append_log(txt)
                if self.on_models_scanned is not None:
                    self.on_models_scanned(res)
            elif "cli_models_scan_error" in msg:
                self.scanning_models = False
                if not self.running:
                    self.scan_cli_models_btn.state(["!disabled"])
                err = str(msg["cli_models_scan_error"])
                self.current_var.set(f"扫描 CLI 模型失败：{err}")
                self.append_log(f"ERROR: CLI model scan failed: {err}")
            if "log" in msg:
                self.append_log(msg["log"])
            if "event" in msg:
                ev = msg["event"]
                if ev.get("phase"):
                    self.stage_var.set(str(ev["phase"]))
                aid = ev.get("asset_id")
                if aid and ev.get("clip_status") and self.clips_tree.exists(aid):
                    self.clips_tree.set(aid, "status", str(ev["clip_status"]))
                    self.current_var.set(f"[{aid}] {ev['clip_status']}")
                if "total" in ev:
                    tot = max(1, int(ev["total"]))
                    comp = int(ev.get("completed", 0))
                    self.bar.configure(maximum=tot, value=comp)
                    self.count_var.set(f"{comp} / {ev['total']} clips")
                    self.metrics["total"].set(str(ev["total"]))
                    self.metrics["pending"].set(str(max(0, int(ev["total"]) - comp)))
                if "generated" in ev:
                    self.metrics["generated"].set(str(ev["generated"]))
                if "succeeded" in ev:
                    self.metrics["ready"].set(str(ev["succeeded"]))
                if "failed" in ev:
                    self.metrics["failed"].set(str(ev["failed"]))
            if "error" in msg:
                self._set_controls_running(False)
                err = str(msg["error"])
                self.stage_var.set("Failed")
                self.current_var.set(f"失败：{err}")
                self.append_log(f"ERROR: {err}")
                if self.current_queue_path is not None and self.current_queue_path.is_file():
                    self._load_queue(self.current_queue_path, preserve_selection=True)
            if "done" in msg:
                summary = msg["done"]
                self._set_controls_running(False)
                status = str(summary.get("status") or ("DRY_RUN_OK" if summary.get("dry_run") else "COMPLETE"))
                self.stage_var.set(status.replace("_", " ").title())
                self.bar.configure(maximum=max(1, int(summary.get("total", 1))), value=int(summary.get("succeeded", 0)) + int(summary.get("failed", 0)))
                self.count_var.set(f"{summary.get('succeeded', 0)} / {summary.get('total', 0)} clips OK")
                if summary.get("dry_run"):
                    self.current_var.set(f"Dry Run 校验通过：{summary.get('total', 0)} 条视频均符合 gflow 与 Adobe Stock 规范。")
                else:
                    up_txt = " · 已上传 Adobe 草稿" if summary.get("uploaded_draft") else ""
                    self.current_var.set(
                        f"完成：成功 {summary.get('succeeded', 0)} · 失败 {summary.get('failed', 0)}{up_txt} · 输出 {summary.get('output_dir', '')}"
                    )
                if self.current_queue_path is not None and self.current_queue_path.is_file():
                    self._load_queue(self.current_queue_path, preserve_selection=True)
            if "upload_done" in msg:
                res = msg["upload_done"]
                self._set_controls_running(False)
                self.stage_var.set("Adobe Draft Uploaded")
                self.current_var.set(f"已上传 Adobe 视频草稿（未点击最终提交）：{res.get('staging_dir', '')}")
                self.append_log("Adobe 视频草稿上传与保存完成。")
        if self.frame.winfo_exists():
            self.frame.after(100, self._poll)
