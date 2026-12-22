"""Cross-platform Tkinter Cron Job Scheduler tab for the Adobe Stock Batch Manager desktop UI."""
from __future__ import annotations

from pathlib import Path
import queue
import threading
from typing import Any, Callable

from .cron_runner import run_cron_job
from .cron_scheduler import (
    CRON_RUNS_DIR,
    GENERATION_METHODS,
    IMAGE_MODEL_CHOICES,
    LOCAL_QUANT_CHOICES,
    PLANNER_CHOICES,
    PLATFORM_TARGETS,
    REMIX_MODES,
    RESEARCH_IMAGE_TYPES,
    RESEARCH_MODES,
    TASK_TYPES,
    TRENDS_GEO_CHOICES,
    TRENDS_PRESET_CHOICES,
    WEEKDAY_KEYS,
    WEEKDAY_LABELS_ZH,
    BaseOSchedulerBackend,
    CronJob,
    compute_next_run,
    delete_cron_job,
    format_next_run_zh,
    format_schedule_summary,
    format_task_type_short,
    get_os_scheduler_backend,
    load_cron_jobs,
    new_job_id,
    parse_times,
    upsert_cron_job,
)
from .creative_catalogs import AUTO_PRESET_ID, get_visual_style_choices
from .gflow_image import GFLOW_NANO3_MODEL
from .manager_runtime import open_desktop_target
from .queue_planner import list_remixable_queue_files, load_remix_source_queue

_DEFAULT_IMAGE_MODEL = GFLOW_NANO3_MODEL

_SHORT_METHOD_LABELS = {
    "gflow": "gflow",
    "gflow_only": "仅 gflow",
    "vertex": "Vertex AI",
    "local": "本地 MiniMax",
}
_SHORT_PLATFORM_LABELS = {
    "adobe": "Adobe Stock",
    "dreamstime": "Dreamstime",
    "both": "Adobe + Dreamstime",
}


def _reverse_map(mapping: dict[str, str]) -> dict[str, str]:
    return {label: key for key, label in mapping.items()}


class CronSchedulerTab:
    """GUI tab for adding, editing, toggling, running, and deleting cross-platform cron jobs."""

    def __init__(
        self,
        parent,
        root: Path,
        *,
        on_log: Callable[[str], None] | None = None,
        backend: BaseOSchedulerBackend | None = None,
        job_runner=run_cron_job,
    ):
        import tkinter as tk
        from tkinter import messagebox, ttk

        self.tk = tk
        self.ttk = ttk
        self.messagebox = messagebox
        self.parent = parent
        self.root = Path(root)
        self.on_log = on_log or (lambda _msg: None)
        self.backend = backend or get_os_scheduler_backend()
        self.job_runner = job_runner

        self.jobs: list[CronJob] = []
        self.os_statuses: dict[str, dict[str, Any]] = {}
        self.editing_job_id: str | None = None
        self.running_job_id: str | None = None
        self._run_results: queue.Queue[tuple[str, bool]] = queue.Queue()

        self._task_label_to_key = _reverse_map(TASK_TYPES)
        self._method_label_to_key = _reverse_map(GENERATION_METHODS)
        self._platform_label_to_key = _reverse_map(PLATFORM_TARGETS)
        self._model_label_to_key = _reverse_map(IMAGE_MODEL_CHOICES)
        self._planner_label_to_key = _reverse_map(PLANNER_CHOICES)
        self._rtype_label_to_key = _reverse_map(RESEARCH_IMAGE_TYPES)
        self._visual_style_choices = get_visual_style_choices(self.root, kind="image")
        self._vstyle_label_to_key = dict(self._visual_style_choices)
        self._vstyle_key_to_label = {key: label for label, key in self._visual_style_choices}
        self._rmode_label_to_key = _reverse_map(RESEARCH_MODES)
        self._remix_mode_label_to_key = _reverse_map(REMIX_MODES)
        self._tpreset_label_to_key = _reverse_map(TRENDS_PRESET_CHOICES)
        self._tgeo_label_to_key = _reverse_map(TRENDS_GEO_CHOICES)

        # Summary & status vars
        self.engine_var = tk.StringVar(value=f"系统定时引擎：{self.backend.engine_name}")
        self.summary_var = tk.StringVar(value="共 0 个任务 · 已启用 0 个 · 系统已注册 0 个")
        self.feedback_var = tk.StringVar(value="提示：修改或新增后点击「保存并同步到系统定时」，Windows 与 macOS 均会自动生效。")
        self.mode_var = tk.StringVar(value="新增定时任务")

        # Form vars
        self.name_var = tk.StringVar(value="")
        self.enabled_var = tk.BooleanVar(value=True)
        self.task_type_var = tk.StringVar(value=TASK_TYPES["generate"])
        self.times_var = tk.StringVar(value="09:00, 21:00")
        self.add_hour_var = tk.StringVar(value="14")
        self.add_minute_var = tk.StringVar(value="30")
        self.weekday_vars: dict[str, Any] = {d: tk.BooleanVar(value=True) for d in WEEKDAY_KEYS}

        self.method_var = tk.StringVar(value=GENERATION_METHODS["gflow"])
        self.platform_var = tk.StringVar(value=PLATFORM_TARGETS["adobe"])
        self.image_model_var = tk.StringVar(value=IMAGE_MODEL_CHOICES[_DEFAULT_IMAGE_MODEL])
        self.local_quant_var = tk.StringVar(value="Q4")
        self.max_images_var = tk.StringVar(value="4")
        self.upload_draft_var = tk.BooleanVar(value=True)

        self.planner_var = tk.StringVar(value=PLANNER_CHOICES["agy"])
        self.research_mode_var = tk.StringVar(value="fresh")
        self.research_type_var = tk.StringVar(value=RESEARCH_IMAGE_TYPES["icon_set"])
        self.research_visual_style_var = tk.StringVar(
            value=self._vstyle_key_to_label.get(AUTO_PRESET_ID, self._visual_style_choices[0][0])
        )
        self.research_count_var = tk.StringVar(value="8")
        self.research_idea_var = tk.StringVar(value="")
        self.strict_skill_audit_var = tk.BooleanVar(value=True)
        self.remix_file_choices: dict[str, Path] = {}
        self.remix_file_label = tk.StringVar(value="")
        self.remix_source_path: Path | None = None
        self.remix_mode_var = tk.StringVar(value=REMIX_MODES["style_expand"])
        self.remix_items_var = tk.StringVar(value="全部条目")
        self.remix_instruction_var = tk.StringVar(value="")
        self.remix_lock_palette_var = tk.BooleanVar(value=False)
        self.remix_summary_var = tk.StringVar(value="请选择一份已有队列 JSON 作为 Remix 美术风格来源")
        self.trends_preset_var = tk.StringVar(value=TRENDS_PRESET_CHOICES["stylized_discover_seeds"])
        self.trends_geo_var = tk.StringVar(value=TRENDS_GEO_CHOICES["US"])
        self.skip_trends_var = tk.BooleanVar(value=False)

        self._build_ui()
        self.start_new_job()
        self.refresh()

    def _build_ui(self) -> None:
        tk, ttk = self.tk, self.ttk

        # Scrollable canvas matching Batch Manager desktop style
        self.canvas = tk.Canvas(self.parent, bg="#edf0f3", highlightthickness=0, borderwidth=0)
        self.vscroll = ttk.Scrollbar(self.parent, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vscroll.set)
        self.vscroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.body = ttk.Frame(self.canvas, padding=(4, 2, 6, 8))
        self._canvas_window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._sync_scrollregion)
        self.canvas.bind("<Configure>", self._sync_canvas_width)
        toplevel = self.parent.winfo_toplevel()
        toplevel.bind("<MouseWheel>", self._on_mousewheel, add="+")
        toplevel.bind("<Button-4>", self._on_mousewheel, add="+")
        toplevel.bind("<Button-5>", self._on_mousewheel, add="+")

        # ------------------------------------------------------------------
        # Card 1: OS Scheduler Status Banner
        # ------------------------------------------------------------------
        header = ttk.Frame(self.body, style="Card.TFrame", padding=(12, 8))
        header.pack(fill="x", pady=(0, 6))
        h_left = ttk.Frame(header, style="Card.TFrame")
        h_left.pack(side="left", fill="x", expand=True)
        ttk.Label(h_left, textvariable=self.engine_var, style="AssetTitle.TLabel").pack(anchor="w")
        ttk.Label(h_left, textvariable=self.summary_var, style="Card.TLabel").pack(anchor="w", pady=(2, 0))

        h_right = ttk.Frame(header, style="Card.TFrame")
        h_right.pack(side="right")
        self.sync_all_btn = ttk.Button(h_right, text="全部同步到系统定时", command=self.sync_all_to_os)
        self.sync_all_btn.pack(side="left", padx=(0, 6))
        self.refresh_btn = ttk.Button(h_right, text="刷新状态", command=self.refresh)
        self.refresh_btn.pack(side="left", padx=(0, 6))
        self.open_logs_btn = ttk.Button(h_right, text="打开任务日志", command=self.open_logs_folder)
        self.open_logs_btn.pack(side="left")

        # ------------------------------------------------------------------
        # Card 2: Cron Job List + Quick Actions
        # ------------------------------------------------------------------
        list_card = ttk.Frame(self.body, style="Card.TFrame", padding=(12, 8))
        list_card.pack(fill="x", pady=(0, 6))

        list_top = ttk.Frame(list_card, style="Card.TFrame")
        list_top.pack(fill="x", pady=(0, 6))
        ttk.Label(list_top, text="已配置的定时任务（支持一天多次、多任务并行配置）", style="AssetTitle.TLabel").pack(side="left")

        btn_bar = ttk.Frame(list_top, style="Card.TFrame")
        btn_bar.pack(side="right")
        self.new_btn = ttk.Button(btn_bar, text="+ 新增任务", command=self.start_new_job)
        self.new_btn.pack(side="left", padx=(0, 5))
        self.clone_btn = ttk.Button(btn_bar, text="复制选中", command=self.clone_selected_job)
        self.clone_btn.pack(side="left", padx=(0, 5))
        self.toggle_btn = ttk.Button(btn_bar, text="启用 / 停用", command=self.toggle_selected_job)
        self.toggle_btn.pack(side="left", padx=(0, 5))
        self.run_now_btn = ttk.Button(btn_bar, text="立即运行一次", command=self.run_selected_now)
        self.run_now_btn.pack(side="left", padx=(0, 5))
        self.delete_btn = ttk.Button(btn_bar, text="删除任务", command=self.delete_selected_job)
        self.delete_btn.pack(side="left")

        tree_wrap = ttk.Frame(list_card, style="Card.TFrame")
        tree_wrap.pack(fill="x")
        cols = ("enabled", "name", "task_type", "schedule", "method", "platform", "os_sync", "next_run", "last_result")
        self.tree = ttk.Treeview(tree_wrap, columns=cols, show="headings", height=6, selectmode="browse")
        col_specs = [
            ("enabled", "状态", 58, "center"),
            ("name", "任务名称", 155, "w"),
            ("task_type", "任务类型", 104, "center"),
            ("schedule", "执行计划（可一天多次）", 190, "w"),
            ("method", "生图方式", 92, "center"),
            ("platform", "目标平台", 108, "center"),
            ("os_sync", "系统同步", 72, "center"),
            ("next_run", "下次执行", 92, "center"),
            ("last_result", "上次结果", 118, "w"),
        ]
        for key, heading, width, anchor in col_specs:
            self.tree.heading(key, text=heading)
            self.tree.column(key, width=width, minwidth=50, anchor=anchor)
        self.tree.tag_configure("enabled", background="#ffffff", foreground="#162230")
        self.tree.tag_configure("disabled", background="#f8fafc", foreground="#64748b")
        self.tree.tag_configure("failed", background="#fef2f2", foreground="#991b1b")
        t_scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=t_scroll.set)
        self.tree.pack(side="left", fill="x", expand=True)
        t_scroll.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # ------------------------------------------------------------------
        # Card 3: Add / Edit Cron Job Form
        # ------------------------------------------------------------------
        form = ttk.Frame(self.body, style="Card.TFrame", padding=(12, 10))
        form.pack(fill="x", pady=(0, 6))

        form_hdr = ttk.Frame(form, style="Card.TFrame")
        form_hdr.pack(fill="x", pady=(0, 8))
        ttk.Label(form_hdr, textvariable=self.mode_var, style="AssetTitle.TLabel").pack(side="left")
        ttk.Checkbutton(
            form_hdr,
            text="启用此定时任务（保存后自动同步到系统定时）",
            variable=self.enabled_var,
            style="Card.TCheckbutton",
        ).pack(side="right")

        # Row 1: Name + Task Type
        r1 = ttk.Frame(form, style="Card.TFrame")
        r1.pack(fill="x", pady=(0, 8))
        ttk.Label(r1, text="任务名称：", style="Card.TLabel").pack(side="left")
        self.name_entry = ttk.Entry(r1, textvariable=self.name_var, width=28)
        self.name_entry.pack(side="left", padx=(4, 16))
        ttk.Label(r1, text="任务类型：", style="Card.TLabel").pack(side="left")
        self.task_type_picker = ttk.Combobox(
            r1,
            textvariable=self.task_type_var,
            values=tuple(TASK_TYPES.values()),
            state="readonly",
            width=22,
        )
        self.task_type_picker.pack(side="left", padx=(4, 0))
        self.task_type_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_form_states())

        # Row 2: Daily times (multiple times per day!)
        sched_box = ttk.LabelFrame(form, text="执行时间与星期（同一任务支持一天多次触发）", padding=(10, 8))
        sched_box.pack(fill="x", pady=(0, 8))

        t_row = ttk.Frame(sched_box)
        t_row.pack(fill="x", pady=(0, 6))
        ttk.Label(t_row, text="每日时间点 (HH:MM，逗号分隔)：").pack(side="left")
        self.times_entry = ttk.Entry(t_row, textvariable=self.times_var, width=32)
        self.times_entry.pack(side="left", padx=(4, 10))

        ttk.Label(t_row, text="添加时间：").pack(side="left")
        self.hour_spin = ttk.Spinbox(t_row, from_=0, to=23, width=3, textvariable=self.add_hour_var, format="%02.0f")
        self.hour_spin.pack(side="left")
        ttk.Label(t_row, text=":").pack(side="left", padx=2)
        self.min_spin = ttk.Spinbox(t_row, from_=0, to=59, width=3, textvariable=self.add_minute_var, format="%02.0f")
        self.min_spin.pack(side="left")
        self.add_time_btn = ttk.Button(t_row, text="+ 加入", command=self.add_time_point)
        self.add_time_btn.pack(side="left", padx=(6, 0))

        preset_row = ttk.Frame(sched_box)
        preset_row.pack(fill="x", pady=(0, 6))
        ttk.Label(preset_row, text="快捷频次：").pack(side="left", padx=(0, 6))
        for label, value in (
            ("一天1次 (09:00)", "09:00"),
            ("一天2次 (09:00, 21:00)", "09:00, 21:00"),
            ("一天3次 (08:30, 14:30, 21:00)", "08:30, 14:30, 21:00"),
            ("一天4次 (08:00, 12:00, 16:00, 20:00)", "08:00, 12:00, 16:00, 20:00"),
        ):
            ttk.Button(preset_row, text=label, command=lambda v=value: self.times_var.set(v)).pack(side="left", padx=(0, 6))

        wd_row = ttk.Frame(sched_box)
        wd_row.pack(fill="x")
        ttk.Label(wd_row, text="执行星期：").pack(side="left", padx=(0, 6))
        ttk.Button(wd_row, text="每天", command=lambda: self._set_weekdays(WEEKDAY_KEYS)).pack(side="left", padx=(0, 4))
        ttk.Button(
            wd_row, text="工作日", command=lambda: self._set_weekdays(("mon", "tue", "wed", "thu", "fri"))
        ).pack(side="left", padx=(0, 4))
        ttk.Button(wd_row, text="周末", command=lambda: self._set_weekdays(("sat", "sun"))).pack(side="left", padx=(0, 12))
        for day in WEEKDAY_KEYS:
            ttk.Checkbutton(wd_row, text=WEEKDAY_LABELS_ZH[day], variable=self.weekday_vars[day]).pack(
                side="left", padx=(0, 8)
            )

        # Row 3: Generation & Platform settings
        self.gen_box = ttk.LabelFrame(form, text="生图方式与目标平台（仅「生图」或「调研+生图」生效）", padding=(10, 8))
        self.gen_box.pack(fill="x", pady=(0, 8))

        g1 = ttk.Frame(self.gen_box)
        g1.pack(fill="x", pady=(0, 6))
        ttk.Label(g1, text="生图方式：").pack(side="left")
        self.method_picker = ttk.Combobox(
            g1,
            textvariable=self.method_var,
            values=tuple(GENERATION_METHODS.values()),
            state="readonly",
            width=24,
        )
        self.method_picker.pack(side="left", padx=(4, 14))
        self.method_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_form_states())

        ttk.Label(g1, text="目标平台：").pack(side="left")
        self.platform_picker = ttk.Combobox(
            g1,
            textvariable=self.platform_var,
            values=tuple(PLATFORM_TARGETS.values()),
            state="readonly",
            width=26,
        )
        self.platform_picker.pack(side="left", padx=(4, 0))

        g2 = ttk.Frame(self.gen_box)
        g2.pack(fill="x")
        ttk.Label(g2, text="云端模型：").pack(side="left")
        self.image_model_picker = ttk.Combobox(
            g2,
            textvariable=self.image_model_var,
            values=tuple(IMAGE_MODEL_CHOICES.values()),
            state="readonly",
            width=22,
        )
        self.image_model_picker.pack(side="left", padx=(4, 12))

        ttk.Label(g2, text="本地量化：").pack(side="left")
        self.local_quant_picker = ttk.Combobox(
            g2,
            textvariable=self.local_quant_var,
            values=LOCAL_QUANT_CHOICES,
            state="readonly",
            width=6,
        )
        self.local_quant_picker.pack(side="left", padx=(4, 12))

        ttk.Label(g2, text="单次最多张数（留空不限）：").pack(side="left")
        self.max_images_entry = ttk.Entry(g2, textvariable=self.max_images_var, width=6)
        self.max_images_entry.pack(side="left", padx=(4, 14))

        self.upload_draft_check = ttk.Checkbutton(
            g2,
            text="自动草稿上传（不点最终提交）",
            variable=self.upload_draft_var,
        )
        self.upload_draft_check.pack(side="left")

        # Row 4: Research settings (explicitly split into 新的选题 vs Remix)
        self.research_box = ttk.LabelFrame(
            form,
            text="选题调研服务配置（区分「新的选题」与「Remix」，仅调研类任务生效）",
            padding=(10, 8),
        )
        self.research_box.pack(fill="x", pady=(0, 8))

        rs_mode = ttk.Frame(self.research_box)
        rs_mode.pack(fill="x", pady=(0, 6))
        ttk.Label(rs_mode, text="选题调研服务：").pack(side="left", padx=(0, 6))
        self.research_fresh_radio = ttk.Radiobutton(
            rs_mode,
            text="新的选题（按 Trends / 题材全新调研）",
            value="fresh",
            variable=self.research_mode_var,
            command=self._on_research_mode_changed,
        )
        self.research_fresh_radio.pack(side="left", padx=(0, 12))
        self.research_remix_radio = ttk.Radiobutton(
            rs_mode,
            text="Remix（沿用旧队列 JSON 风格换主题）",
            value="remix",
            variable=self.research_mode_var,
            command=self._on_research_mode_changed,
        )
        self.research_remix_radio.pack(side="left", padx=(0, 12))

        self.planner_picker = ttk.Combobox(
            rs_mode,
            textvariable=self.planner_var,
            values=tuple(PLANNER_CHOICES.values()),
            state="readonly",
            width=12,
        )
        self.planner_picker.pack(side="right")
        ttk.Label(rs_mode, text="调研规划器：").pack(side="right", padx=(0, 4))

        # Dynamic panel host so Fresh vs Remix sub-panels swap cleanly in place
        self.research_panel_host = ttk.Frame(self.research_box)
        self.research_panel_host.pack(fill="x", pady=(0, 6))

        # Sub-panel A: Fresh Topic Research (新的选题)
        self.fresh_research_frame = ttk.LabelFrame(
            self.research_panel_host,
            text="新的选题配置（从零调研全新商业题材）",
            padding=(8, 6),
        )
        fr1 = ttk.Frame(self.fresh_research_frame)
        fr1.pack(fill="x", pady=(0, 6))
        ttk.Label(fr1, text="队列题材类型：").pack(side="left")
        self.research_type_picker = ttk.Combobox(
            fr1,
            textvariable=self.research_type_var,
            values=tuple(RESEARCH_IMAGE_TYPES.values()),
            state="readonly",
            width=32,
        )
        self.research_type_picker.pack(side="left", padx=(4, 14))

        ttk.Label(fr1, text="每次调研条数：").pack(side="left")
        self.research_count_spin = ttk.Spinbox(fr1, from_=1, to=60, width=5, textvariable=self.research_count_var)
        self.research_count_spin.pack(side="left", padx=(4, 14))

        ttk.Label(fr1, text="视觉风格：").pack(side="left")
        self.research_visual_style_picker = ttk.Combobox(
            fr1,
            textvariable=self.research_visual_style_var,
            values=tuple(label for label, _ in self._visual_style_choices),
            state="readonly",
            width=36,
        )
        self.research_visual_style_picker.pack(side="left", fill="x", expand=True, padx=(4, 0))

        fr2 = ttk.Frame(self.fresh_research_frame)
        fr2.pack(fill="x")
        ttk.Label(fr2, text="选题方向 / 补充提示（可选，留空按 Trends 自动选题）：").pack(side="left")
        self.research_idea_entry = ttk.Entry(fr2, textvariable=self.research_idea_var)
        self.research_idea_entry.pack(side="left", fill="x", expand=True, padx=(4, 0))

        # Sub-panel B: Style-Locked Remix (旧队列 JSON 风格换主题)
        self.remix_research_frame = ttk.LabelFrame(
            self.research_panel_host,
            text="Remix 配置（锁定旧队列 JSON 画风并替换主题 / 主体）",
            padding=(8, 6),
        )
        rm1 = ttk.Frame(self.remix_research_frame)
        rm1.pack(fill="x", pady=(0, 6))
        ttk.Label(rm1, text="源队列 JSON：").pack(side="left")
        self.remix_file_picker = ttk.Combobox(
            rm1,
            textvariable=self.remix_file_label,
            state="readonly",
            width=46,
        )
        self.remix_file_picker.pack(side="left", fill="x", expand=True, padx=(4, 6))
        self.remix_file_picker.bind("<<ComboboxSelected>>", self._on_remix_file_selected)
        self.remix_browse_btn = ttk.Button(rm1, text="浏览…", command=self._browse_remix_file)
        self.remix_browse_btn.pack(side="left", padx=(0, 4))
        self.remix_refresh_btn = ttk.Button(rm1, text="刷新", command=self._refresh_remix_files)
        self.remix_refresh_btn.pack(side="left")

        rm2 = ttk.Frame(self.remix_research_frame)
        rm2.pack(fill="x", pady=(0, 6))
        ttk.Label(rm2, text="改写方式：").pack(side="left")
        self.remix_mode_picker = ttk.Combobox(
            rm2,
            textvariable=self.remix_mode_var,
            values=tuple(REMIX_MODES.values()),
            state="readonly",
            width=30,
        )
        self.remix_mode_picker.pack(side="left", padx=(4, 10))
        self.remix_mode_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_form_states())

        ttk.Label(rm2, text="参考条目：").pack(side="left")
        self.remix_items_picker = ttk.Combobox(
            rm2,
            textvariable=self.remix_items_var,
            values=("全部条目",),
            width=18,
        )
        self.remix_items_picker.pack(side="left", padx=(4, 10))

        ttk.Label(rm2, text="裂变条数：").pack(side="left")
        self.remix_count_spin = ttk.Spinbox(rm2, from_=1, to=60, width=5, textvariable=self.research_count_var)
        self.remix_count_spin.pack(side="left", padx=(4, 10))

        self.remix_lock_palette_check = ttk.Checkbutton(
            rm2,
            text="严格锁死原配色",
            variable=self.remix_lock_palette_var,
        )
        self.remix_lock_palette_check.pack(side="left")

        rm3 = ttk.Frame(self.remix_research_frame)
        rm3.pack(fill="x", pady=(0, 4))
        ttk.Label(rm3, text="换题指令（可选，留空自动结合 Trends 换新主题）：").pack(side="left")
        self.remix_instruction_entry = ttk.Entry(rm3, textvariable=self.remix_instruction_var)
        self.remix_instruction_entry.pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.remix_summary_label = ttk.Label(
            self.remix_research_frame,
            textvariable=self.remix_summary_var,
            foreground="#2b5572",
            wraplength=880,
        )
        self.remix_summary_label.pack(anchor="w")

        # Shared Google Trends row (usable by BOTH 新的选题 and Remix)
        rs2 = ttk.Frame(self.research_box)
        rs2.pack(fill="x")
        ttk.Label(rs2, text="Trends 词包：").pack(side="left")
        self.trends_preset_picker = ttk.Combobox(
            rs2,
            textvariable=self.trends_preset_var,
            values=tuple(TRENDS_PRESET_CHOICES.values()),
            state="readonly",
            width=32,
        )
        self.trends_preset_picker.pack(side="left", padx=(4, 12))

        ttk.Label(rs2, text="Trends 地区：").pack(side="left")
        self.trends_geo_picker = ttk.Combobox(
            rs2,
            textvariable=self.trends_geo_var,
            values=tuple(TRENDS_GEO_CHOICES.values()),
            state="readonly",
            width=16,
        )
        self.trends_geo_picker.pack(side="left", padx=(4, 12))

        self.skip_trends_check = ttk.Checkbutton(
            rs2,
            text="跳过 Google Trends 实时拉取",
            variable=self.skip_trends_var,
        )
        self.skip_trends_check.pack(side="left", padx=(0, 12))

        self.strict_skill_audit_check = ttk.Checkbutton(
            rs2,
            text="启用 Skill 0-Token 门禁 (stock-2d-json-rules)",
            variable=self.strict_skill_audit_var,
        )
        self.strict_skill_audit_check.pack(side="left")

        # Footer buttons & feedback
        footer = ttk.Frame(form, style="Card.TFrame")
        footer.pack(fill="x", pady=(4, 4))
        self.save_btn = ttk.Button(
            footer, text="保存并同步到系统定时", command=self.save_form_job, style="Start.TButton"
        )
        self.save_btn.pack(side="left", padx=(0, 8))
        self.reset_btn = ttk.Button(footer, text="重置为新增", command=self.start_new_job)
        self.reset_btn.pack(side="left", padx=(0, 8))
        self.view_log_btn = ttk.Button(footer, text="打开选中任务最新日志", command=self.open_selected_job_log)
        self.view_log_btn.pack(side="right")

        self.feedback_label = ttk.Label(form, textvariable=self.feedback_var, style="Card.TLabel", wraplength=920)
        self.feedback_label.pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------------
    # Scroll handling (Windows + macOS + Linux)
    # ------------------------------------------------------------------
    def _sync_scrollregion(self, _event=None) -> None:
        if getattr(self, "canvas", None) is not None and self.canvas.winfo_exists():
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _sync_canvas_width(self, event) -> None:
        if getattr(self, "canvas", None) is not None and self.canvas.winfo_exists():
            self.canvas.itemconfigure(self._canvas_window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        canvas = getattr(self, "canvas", None)
        if canvas is None or not canvas.winfo_exists() or not canvas.winfo_ismapped():
            return
        widget_path = str(event.widget)
        canvas_path = str(canvas)
        if widget_path != canvas_path and not widget_path.startswith(canvas_path + "."):
            return
        bbox = canvas.bbox("all")
        if not bbox or bbox[3] <= canvas.winfo_height():
            return
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        elif abs(getattr(event, "delta", 0)) >= 120:
            delta = -int(event.delta / 120)
        else:
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
        canvas.yview_scroll(delta, "units")

    # ------------------------------------------------------------------
    # Form helpers
    # ------------------------------------------------------------------
    def _set_weekdays(self, days: tuple[str, ...]) -> None:
        selected = set(days)
        for day, var in self.weekday_vars.items():
            var.set(day in selected)

    def add_time_point(self) -> None:
        try:
            hour = int(self.add_hour_var.get().strip())
            minute = int(self.add_minute_var.get().strip())
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError
        except ValueError:
            self._set_feedback("请输入有效的小时 (00-23) 和分钟 (00-59)。", error=True)
            return
        new_hm = f"{hour:02d}:{minute:02d}"
        raw = self.times_var.get().strip()
        try:
            merged = parse_times(f"{raw}, {new_hm}" if raw else new_hm)
        except ValueError as exc:
            self._set_feedback(str(exc), error=True)
            return
        self.times_var.set(", ".join(merged))
        self._set_feedback(f"已添加时间点 {new_hm}，当前共 {len(merged)} 次/天。")

    def _format_remix_label(self, path: Path) -> str:
        try:
            return path.resolve().relative_to((self.root / "queues").resolve()).as_posix()
        except ValueError:
            try:
                return path.resolve().relative_to(self.root.resolve()).as_posix()
            except ValueError:
                return path.name

    def _to_repo_relative_posix(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    def _refresh_remix_files(self, *, auto_select: bool = True) -> None:
        files = list_remixable_queue_files(self.root, kind="image")
        mapping: dict[str, Path] = {}
        for path in files:
            mapping[self._format_remix_label(path)] = path
        if self.remix_source_path is not None and self.remix_source_path.is_file():
            if self.remix_source_path not in mapping.values():
                mapping[self._format_remix_label(self.remix_source_path)] = self.remix_source_path
        self.remix_file_choices = mapping
        labels = tuple(mapping.keys())
        self.remix_file_picker.configure(values=labels)
        if not labels:
            self.remix_file_label.set("")
            self.remix_source_path = None
            self.remix_items_picker.configure(values=("全部条目",))
            self.remix_items_var.set("全部条目")
            self.remix_summary_var.set("未在 queues/incoming/ 或 queues/production/ 找到旧队列 JSON，可点击「浏览…」选择文件。")
            return
        current = self.remix_file_label.get().strip()
        if current in mapping:
            self._load_remix_file(mapping[current], preserve_items=True)
        elif auto_select:
            self.remix_file_label.set(labels[0])
            self._load_remix_file(mapping[labels[0]], preserve_items=False)

    def _on_remix_file_selected(self, _event=None) -> None:
        chosen = self.remix_file_label.get().strip()
        path = self.remix_file_choices.get(chosen)
        if path is not None:
            self._load_remix_file(path, preserve_items=False)

    def _browse_remix_file(self) -> None:
        from tkinter import filedialog

        init_dir = self.root / "queues" / "incoming"
        if not init_dir.is_dir():
            init_dir = self.root
        selected = filedialog.askopenfilename(
            title="选择作为 Remix 风格来源的旧队列 JSON",
            initialdir=str(init_dir),
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not selected:
            return
        path = Path(selected)
        label = self._format_remix_label(path)
        self.remix_file_choices[label] = path
        self.remix_file_picker.configure(values=tuple(self.remix_file_choices.keys()))
        self.remix_file_label.set(label)
        self._load_remix_file(path, preserve_items=False)

    def _load_remix_file(self, path: Path, *, preserve_items: bool = False) -> None:
        prev_items = self.remix_items_var.get().strip() if preserve_items else ""
        try:
            info = load_remix_source_queue(path)
        except Exception as exc:
            self.remix_source_path = path
            self.remix_items_picker.configure(values=("全部条目",))
            if not preserve_items:
                self.remix_items_var.set("全部条目")
            self.remix_summary_var.set(f"无法读取该 JSON 预览：{exc}")
            return
        if info.get("kind") != "image":
            self.remix_source_path = None
            self.remix_items_picker.configure(values=("全部条目",))
            self.remix_items_var.set("全部条目")
            self.remix_summary_var.set("所选 JSON 不是图片队列，请选择图片队列 JSON（queues/incoming/ 或 queues/production/）。")
            return
        self.remix_source_path = path
        self.remix_summary_var.set(f"已加载：{info['style_summary']}")
        item_choices = ["全部条目"]
        for item in info.get("items") or ():
            aid = f"{item['asset_id']} · " if item.get("asset_id") else ""
            theme = item["theme"] if len(item["theme"]) <= 34 else item["theme"][:31].rstrip() + "…"
            item_choices.append(f"#{item['index']} · {aid}{theme}")
        self.remix_items_picker.configure(values=tuple(item_choices))
        self.remix_items_var.set(prev_items if prev_items else "全部条目")

    def _on_research_mode_changed(self) -> None:
        if self.research_mode_var.get() == "remix" and not self.remix_file_label.get().strip():
            self._refresh_remix_files(auto_select=True)
        self._sync_form_states()

    def _sync_form_states(self) -> None:
        task_type = self._task_label_to_key.get(self.task_type_var.get(), "generate")
        method = self._method_label_to_key.get(self.method_var.get(), "gflow")
        research_mode = self.research_mode_var.get() or "fresh"
        remix_mode = self._remix_mode_label_to_key.get(self.remix_mode_var.get(), "style_expand")
        has_gen = task_type in {"generate", "research_and_generate"}
        has_research = task_type in {"research", "research_and_generate"}
        is_local = method == "local"
        is_remix = research_mode == "remix"

        gen_state = "readonly" if has_gen else "disabled"
        self.method_picker.configure(state=gen_state)
        self.platform_picker.configure(state=gen_state)
        self.image_model_picker.configure(state=("readonly" if (has_gen and not is_local) else "disabled"))
        self.local_quant_picker.configure(state=("readonly" if (has_gen and is_local) else "disabled"))
        self.max_images_entry.configure(state=("normal" if has_gen else "disabled"))
        self.upload_draft_check.configure(state=("normal" if has_gen else "disabled"))

        # Swap visible sub-panel cleanly between 新的选题 and Remix
        if is_remix:
            self.fresh_research_frame.pack_forget()
            if not self.remix_research_frame.winfo_manager():
                self.remix_research_frame.pack(fill="x")
        else:
            self.remix_research_frame.pack_forget()
            if not self.fresh_research_frame.winfo_manager():
                self.fresh_research_frame.pack(fill="x")

        res_state = "readonly" if has_research else "disabled"
        res_normal = "normal" if has_research else "disabled"
        self.research_fresh_radio.configure(state=res_normal)
        self.research_remix_radio.configure(state=res_normal)
        self.planner_picker.configure(state=res_state)

        fresh_active = has_research and not is_remix
        self.research_type_picker.configure(state=("readonly" if fresh_active else "disabled"))
        self.research_visual_style_picker.configure(state=("readonly" if fresh_active else "disabled"))
        self.research_count_spin.configure(state=("normal" if fresh_active else "disabled"))
        self.research_idea_entry.configure(state=("normal" if fresh_active else "disabled"))

        remix_active = has_research and is_remix
        self.remix_file_picker.configure(state=("readonly" if remix_active else "disabled"))
        self.remix_browse_btn.configure(state=("normal" if remix_active else "disabled"))
        self.remix_refresh_btn.configure(state=("normal" if remix_active else "disabled"))
        self.remix_mode_picker.configure(state=("readonly" if remix_active else "disabled"))
        self.remix_items_picker.configure(state=("normal" if remix_active else "disabled"))
        self.remix_count_spin.configure(
            state=("normal" if (remix_active and remix_mode == "style_expand") else "disabled")
        )
        self.remix_lock_palette_check.configure(state=("normal" if remix_active else "disabled"))
        self.remix_instruction_entry.configure(state=("normal" if remix_active else "disabled"))

        self.trends_preset_picker.configure(state=res_state)
        self.trends_geo_picker.configure(state=res_state)
        self.skip_trends_check.configure(state=res_normal)
        self.strict_skill_audit_check.configure(state=res_normal)
        self._sync_scrollregion()

    def _set_feedback(self, text: str, *, error: bool = False) -> None:
        self.feedback_var.set(text)
        self.feedback_label.configure(foreground=("#b91c1c" if error else "#166534"))
        self.on_log(f"[Cron] {text}")

    def start_new_job(self) -> None:
        self.editing_job_id = None
        if self.tree.selection():
            self.tree.selection_remove(self.tree.selection())
        self.mode_var.set("新增定时任务")
        self.name_var.set("每日生图任务")
        self.enabled_var.set(True)
        self.task_type_var.set(TASK_TYPES["generate"])
        self.times_var.set("09:00, 21:00")
        self._set_weekdays(WEEKDAY_KEYS)
        self.method_var.set(GENERATION_METHODS["gflow"])
        self.platform_var.set(PLATFORM_TARGETS["adobe"])
        self.image_model_var.set(IMAGE_MODEL_CHOICES[_DEFAULT_IMAGE_MODEL])
        self.local_quant_var.set("Q4")
        self.max_images_var.set("4")
        self.upload_draft_var.set(True)
        self.planner_var.set(PLANNER_CHOICES["agy"])
        self.research_mode_var.set("fresh")
        self.research_type_var.set(RESEARCH_IMAGE_TYPES["icon_set"])
        self.research_visual_style_var.set(
            self._vstyle_key_to_label.get(AUTO_PRESET_ID, self._visual_style_choices[0][0])
        )
        self.research_count_var.set("8")
        self.research_idea_var.set("")
        self.strict_skill_audit_var.set(True)
        self.remix_source_path = None
        self.remix_file_label.set("")
        self.remix_mode_var.set(REMIX_MODES["style_expand"])
        self.remix_items_var.set("全部条目")
        self.remix_items_picker.configure(values=("全部条目",))
        self.remix_instruction_var.set("")
        self.remix_lock_palette_var.set(False)
        self.remix_summary_var.set("请选择一份已有队列 JSON 作为 Remix 美术风格来源")
        self._refresh_remix_files(auto_select=False)
        self.trends_preset_var.set(TRENDS_PRESET_CHOICES["stylized_discover_seeds"])
        self.trends_geo_var.set(TRENDS_GEO_CHOICES["US"])
        self.skip_trends_var.set(False)
        self._sync_form_states()

    def load_job_into_form(self, job: CronJob) -> None:
        self.editing_job_id = job.id
        self.mode_var.set(f"正在编辑：{job.name} ({job.id})")
        self.name_var.set(job.name)
        self.enabled_var.set(job.enabled)
        self.task_type_var.set(TASK_TYPES.get(job.task_type, TASK_TYPES["generate"]))
        self.times_var.set(", ".join(job.times))
        self._set_weekdays(tuple(job.weekdays))
        self.method_var.set(GENERATION_METHODS.get(job.generation_method, GENERATION_METHODS["gflow"]))
        self.platform_var.set(PLATFORM_TARGETS.get(job.platform, PLATFORM_TARGETS["adobe"]))
        self.image_model_var.set(IMAGE_MODEL_CHOICES.get(job.image_model, IMAGE_MODEL_CHOICES[_DEFAULT_IMAGE_MODEL]))
        self.local_quant_var.set(job.local_image_quant)
        self.max_images_var.set("" if job.max_images is None else str(job.max_images))
        self.upload_draft_var.set(job.upload_draft)
        self.planner_var.set(PLANNER_CHOICES.get(job.planner, PLANNER_CHOICES["agy"]))
        self.research_mode_var.set(job.research_mode if job.research_mode in RESEARCH_MODES else "fresh")
        self.research_type_var.set(RESEARCH_IMAGE_TYPES.get(job.research_image_type, RESEARCH_IMAGE_TYPES["icon_set"]))
        self.research_visual_style_var.set(
            self._vstyle_key_to_label.get(
                job.research_visual_style,
                self._vstyle_key_to_label.get(AUTO_PRESET_ID, self._visual_style_choices[0][0]),
            )
        )
        self.research_count_var.set(str(job.research_count))
        self.research_idea_var.set(job.research_idea)
        self.strict_skill_audit_var.set(bool(job.strict_skill_audit))
        self.remix_mode_var.set(REMIX_MODES.get(job.remix_mode, REMIX_MODES["style_expand"]))
        self.remix_items_var.set("全部条目" if (not job.remix_items or job.remix_items == "all") else job.remix_items)
        self.remix_instruction_var.set(job.remix_instruction)
        self.remix_lock_palette_var.set(bool(job.remix_lock_palette))
        self.remix_source_path = None
        self.remix_file_label.set("")
        self._refresh_remix_files(auto_select=False)
        if job.remix_source_file:
            raw_p = Path(job.remix_source_file)
            resolved = raw_p if raw_p.is_absolute() else (self.root / raw_p)
            label = self._format_remix_label(resolved) if resolved.is_file() else job.remix_source_file
            self.remix_file_choices[label] = resolved
            self.remix_file_picker.configure(values=tuple(self.remix_file_choices.keys()))
            self.remix_file_label.set(label)
            if resolved.is_file():
                self._load_remix_file(resolved, preserve_items=True)
            else:
                self.remix_source_path = resolved
                self.remix_summary_var.set(f"已绑定源路径（本机暂未找到文件）：{job.remix_source_file}")
        self.trends_preset_var.set(
            TRENDS_PRESET_CHOICES.get(job.trends_preset, TRENDS_PRESET_CHOICES["stylized_discover_seeds"])
        )
        self.trends_geo_var.set(TRENDS_GEO_CHOICES.get(job.trends_geo, TRENDS_GEO_CHOICES["US"]))
        self.skip_trends_var.set(job.skip_trends)
        self._sync_form_states()

    def build_job_from_form(self) -> CronJob:
        weekdays = [d for d in WEEKDAY_KEYS if self.weekday_vars[d].get()]
        max_raw = self.max_images_var.get().strip()
        research_mode = self.research_mode_var.get().strip().lower() or "fresh"
        chosen_remix_label = self.remix_file_label.get().strip()
        remix_source_rel = ""
        if chosen_remix_label:
            mapped = self.remix_file_choices.get(chosen_remix_label)
            if mapped is not None:
                remix_source_rel = self._to_repo_relative_posix(mapped)
            else:
                remix_source_rel = chosen_remix_label.replace("\\", "/")
        elif self.remix_source_path is not None:
            remix_source_rel = self._to_repo_relative_posix(self.remix_source_path)
        raw_items = self.remix_items_var.get().strip()
        remix_items = "all" if (not raw_items or raw_items in {"全部条目", "全部", "*"}) else raw_items
        job = CronJob(
            id=self.editing_job_id or new_job_id(),
            name=self.name_var.get(),
            enabled=bool(self.enabled_var.get()),
            task_type=self._task_label_to_key.get(self.task_type_var.get(), "generate"),
            times=parse_times(self.times_var.get()),
            weekdays=weekdays,
            generation_method=self._method_label_to_key.get(self.method_var.get(), "gflow"),
            platform=self._platform_label_to_key.get(self.platform_var.get(), "adobe"),
            image_model=self._model_label_to_key.get(self.image_model_var.get(), _DEFAULT_IMAGE_MODEL),
            local_image_quant=self.local_quant_var.get().strip() or "Q4",
            max_images=(None if not max_raw else int(max_raw)),
            upload_draft=bool(self.upload_draft_var.get()),
            planner=self._planner_label_to_key.get(self.planner_var.get(), "agy"),
            research_mode=research_mode,
            research_image_type=self._rtype_label_to_key.get(self.research_type_var.get(), "icon_set"),
            research_visual_style=self._vstyle_label_to_key.get(self.research_visual_style_var.get(), AUTO_PRESET_ID),
            research_count=int(self.research_count_var.get().strip() or "8"),
            research_idea=self.research_idea_var.get().strip(),
            remix_source_file=remix_source_rel,
            remix_mode=self._remix_mode_label_to_key.get(self.remix_mode_var.get(), "style_expand"),
            remix_items=remix_items,
            remix_instruction=self.remix_instruction_var.get().strip(),
            remix_lock_palette=bool(self.remix_lock_palette_var.get()),
            strict_skill_audit=bool(self.strict_skill_audit_var.get()),
            trends_preset=self._tpreset_label_to_key.get(self.trends_preset_var.get(), "stylized_discover_seeds"),
            trends_geo=self._tgeo_label_to_key.get(self.trends_geo_var.get(), "US"),
            skip_trends=bool(self.skip_trends_var.get()),
        )
        return job.validate()

    # ------------------------------------------------------------------
    # CRUD + OS Sync Actions
    # ------------------------------------------------------------------
    def _selected_job(self) -> CronJob | None:
        sel = self.tree.selection()
        if not sel:
            return None
        jid = sel[0]
        for job in self.jobs:
            if job.id == jid:
                return job
        return None

    def _on_tree_select(self, _event=None) -> None:
        job = self._selected_job()
        if job is not None:
            self.load_job_into_form(job)

    def refresh(self) -> None:
        self.jobs = load_cron_jobs(self.root)
        try:
            self.os_statuses = self.backend.list_installed_statuses(self.root)
        except Exception:
            self.os_statuses = {}

        prev_selected = self.editing_job_id
        for item in self.tree.get_children():
            self.tree.delete(item)

        enabled_count = 0
        synced_count = 0
        for job in self.jobs:
            if job.enabled:
                enabled_count += 1
            os_info = self.os_statuses.get(job.id)
            if job.enabled:
                if os_info and os_info.get("installed"):
                    os_text = "已同步 ✓"
                    synced_count += 1
                else:
                    os_text = "未同步"
            else:
                os_text = "已卸载" if not (os_info and os_info.get("installed")) else "待清理"

            method_text = _SHORT_METHOD_LABELS.get(job.generation_method, job.generation_method) if job.includes_generation() else "—"
            platform_text = _SHORT_PLATFORM_LABELS.get(job.platform, job.platform) if job.includes_generation() else "—"
            next_text = format_next_run_zh(compute_next_run(job))
            if job.last_status:
                short_ts = (job.last_run_at or "")[5:16].replace("T", " ")
                last_text = f"{job.last_status} {short_ts}".strip()
            else:
                last_text = "尚未运行"

            tag = "disabled" if not job.enabled else ("failed" if job.last_status == "FAILED" else "enabled")
            self.tree.insert(
                "",
                "end",
                iid=job.id,
                values=(
                    "启用 ✓" if job.enabled else "停用",
                    job.name,
                    format_task_type_short(job),
                    format_schedule_summary(job.times, job.weekdays),
                    method_text,
                    platform_text,
                    os_text,
                    next_text,
                    last_text,
                ),
                tags=(tag,),
            )

        self.summary_var.set(
            f"共 {len(self.jobs)} 个任务 · 已启用 {enabled_count} 个 · 系统已注册 {synced_count} 个"
        )
        if prev_selected and self.tree.exists(prev_selected):
            self.tree.selection_set(prev_selected)

    def save_form_job(self) -> CronJob | None:
        try:
            job = self.build_job_from_form()
        except ValueError as exc:
            self._set_feedback(f"参数校验失败：{exc}", error=True)
            return None

        upsert_cron_job(self.root, job)
        ok, msg = self.backend.sync_job(self.root, job)
        self.editing_job_id = job.id
        self.refresh()
        self.load_job_into_form(job)
        if ok:
            self._set_feedback(f"已保存「{job.name}」并同步：{msg}")
        else:
            self._set_feedback(f"任务已保存到本地 JSON，但系统定时同步失败：{msg}", error=True)
        return job

    def clone_selected_job(self) -> None:
        job = self._selected_job()
        if job is None:
            self._set_feedback("请先在上方列表中选中要复制的任务。", error=True)
            return
        cloned = CronJob.from_dict(job.to_dict())
        cloned.id = new_job_id()
        cloned.name = f"{job.name} (副本)"
        cloned.last_run_at = None
        cloned.last_status = ""
        cloned.last_summary = ""
        cloned.last_log_path = ""
        self.load_job_into_form(cloned)
        self.editing_job_id = None  # Treat as a new job until user clicks Save
        self.mode_var.set(f"复制为新任务：{cloned.name}")
        self._set_feedback("已复制参数到表单，可修改时间/生图方式/平台后点击「保存并同步到系统定时」。")

    def toggle_selected_job(self) -> None:
        job = self._selected_job()
        if job is None:
            self._set_feedback("请先选中一个任务再启用或停用。", error=True)
            return
        job.enabled = not job.enabled
        upsert_cron_job(self.root, job)
        ok, msg = self.backend.sync_job(self.root, job)
        self.refresh()
        self.load_job_into_form(job)
        action = "启用" if job.enabled else "停用"
        if ok:
            self._set_feedback(f"已{action}「{job.name}」：{msg}")
        else:
            self._set_feedback(f"已{action}本地配置，但系统定时同步失败：{msg}", error=True)

    def delete_selected_job(self, *, confirm: bool = True) -> bool:
        job = self._selected_job()
        if job is None:
            self._set_feedback("请先选中要删除的任务。", error=True)
            return False
        if confirm:
            ok_confirm = self.messagebox.askyesno(
                "删除定时任务",
                f"确认删除定时任务「{job.name}」并同步从 {self.backend.engine_name} 移除吗？",
                parent=self.parent.winfo_toplevel(),
            )
            if not ok_confirm:
                return False
        delete_cron_job(self.root, job.id)
        ok, msg = self.backend.remove_job(self.root, job.id)
        if self.editing_job_id == job.id:
            self.start_new_job()
        self.refresh()
        if ok:
            self._set_feedback(f"已删除「{job.name}」：{msg}")
        else:
            self._set_feedback(f"已从配置中删除「{job.name}」，但系统移除报错：{msg}", error=True)
        return True

    def sync_all_to_os(self) -> None:
        jobs = load_cron_jobs(self.root)
        ok, msg = self.backend.sync_all_jobs(self.root, jobs)
        self.refresh()
        self._set_feedback(msg, error=not ok)

    def run_selected_now(self) -> None:
        job = self._selected_job()
        if job is None:
            self._set_feedback("请先选中一个任务再执行。", error=True)
            return
        if self.running_job_id is not None:
            self._set_feedback(f"任务 {self.running_job_id} 正在执行中，请等待完成后再触发。", error=True)
            return
        self.running_job_id = job.id
        self.run_now_btn.configure(state="disabled")
        self._set_feedback(f"正在后台运行「{job.name}」…")

        def _worker() -> None:
            try:
                report = self.job_runner(self.root, job.id, progress=self.on_log)
                status = report.get("status", "UNKNOWN")
                summary = report.get("summary", "")
                is_err = status == "FAILED"
                msg = f"「{job.name}」运行完成：{status} — {summary}"
            except Exception as exc:
                is_err = True
                msg = f"「{job.name}」运行异常：{exc}"
            self._run_results.put((msg, is_err))

        threading.Thread(target=_worker, daemon=True, name=f"cron-run-{job.id}").start()
        self.parent.after(50, self._poll_run_results)

    def _poll_run_results(self) -> None:
        if not self.parent.winfo_exists():
            return
        try:
            msg, is_err = self._run_results.get_nowait()
        except queue.Empty:
            if self.running_job_id is not None:
                self.parent.after(60, self._poll_run_results)
            return
        self.running_job_id = None
        if self.run_now_btn.winfo_exists():
            self.run_now_btn.configure(state="normal")
        self.refresh()
        self._set_feedback(msg, error=is_err)

    def open_logs_folder(self) -> None:
        target = self.root / CRON_RUNS_DIR
        target.mkdir(parents=True, exist_ok=True)
        open_desktop_target(target)

    def open_selected_job_log(self) -> None:
        job = self._selected_job()
        if job is None or not job.last_log_path:
            self._set_feedback("该任务暂无历史运行日志。", error=True)
            return
        log_path = Path(job.last_log_path)
        if not log_path.exists():
            self._set_feedback(f"日志文件不存在：{log_path}", error=True)
            return
        open_desktop_target(log_path)
