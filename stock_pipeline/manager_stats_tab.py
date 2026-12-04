"""Tkinter Statistics & Recovery tab for the Adobe Stock Batch Manager desktop UI."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

from .manager_stats import RECOVERY_LABELS, TIME_RANGES, collect_statistics

OPERATION_LABELS = {
    "image_generation": "生图 · Gen",
    "image_upscale": "放大 · Upscale",
    "metadata_generation": "Metadata",
}
PROVIDER_THEME: dict[str, dict[str, str]] = {
    "gflow": {
        "label": "gflow",
        "short": "gflow",
        "chip_bg": "#e0f2fe",
        "chip_border": "#7dd3fc",
        "chip_fg": "#0369a1",
        "row_bg": "#f0f9ff",
        "row_fg": "#0c4a6e",
        "bar": "#0284c7",
    },
    "vertex": {
        "label": "Vertex AI",
        "short": "Vertex",
        "chip_bg": "#ede9fe",
        "chip_border": "#c4b5fd",
        "chip_fg": "#5b21b6",
        "row_bg": "#f5f3ff",
        "row_fg": "#4c1d95",
        "bar": "#7c3aed",
    },
    "local": {
        "label": "本地 Local",
        "short": "本地",
        "chip_bg": "#dcfce7",
        "chip_border": "#86efac",
        "chip_fg": "#15803d",
        "row_bg": "#f0fdf4",
        "row_fg": "#14532d",
        "bar": "#16a34a",
    },
    "codex_cli": {
        "label": "Codex CLI",
        "short": "Codex",
        "chip_bg": "#e0e7ff",
        "chip_border": "#a5b4fc",
        "chip_fg": "#3730a3",
        "row_bg": "#eef2ff",
        "row_fg": "#312e81",
        "bar": "#4f46e5",
    },
    "agy_cli": {
        "label": "AGY CLI",
        "short": "AGY",
        "chip_bg": "#ffedd5",
        "chip_border": "#fdba74",
        "chip_fg": "#9a3412",
        "row_bg": "#fff7ed",
        "row_fg": "#7c2d12",
        "bar": "#ea580c",
    },
    "nim": {
        "label": "NIM",
        "short": "NIM",
        "chip_bg": "#ecfccb",
        "chip_border": "#bef264",
        "chip_fg": "#3f6212",
        "row_bg": "#f7fee7",
        "row_fg": "#365314",
        "bar": "#65a30d",
    },
    "gemini-developer": {
        "label": "Gemini API",
        "short": "Gemini API",
        "chip_bg": "#cffafe",
        "chip_border": "#67e8f9",
        "chip_fg": "#155e75",
        "row_bg": "#ecfeff",
        "row_fg": "#164e63",
        "bar": "#0891b2",
    },
    "openrouter": {
        "label": "OpenRouter",
        "short": "OpenRouter",
        "chip_bg": "#ffe4e6",
        "chip_border": "#fda4af",
        "chip_fg": "#9f1239",
        "row_bg": "#fff1f2",
        "row_fg": "#881337",
        "bar": "#e11d48",
    },
    "auto_chain": {
        "label": "Auto Chain",
        "short": "Chain",
        "chip_bg": "#f1f5f9",
        "chip_border": "#cbd5e1",
        "chip_fg": "#334155",
        "row_bg": "#f8fafc",
        "row_fg": "#334155",
        "bar": "#64748b",
    },
}
DEFAULT_PROVIDER_THEME: dict[str, str] = {
    "label": "Other",
    "short": "Other",
    "chip_bg": "#f1f5f9",
    "chip_border": "#cbd5e1",
    "chip_fg": "#334155",
    "row_bg": "#f8fafc",
    "row_fg": "#334155",
    "bar": "#64748b",
}
INACTIVE_CHIP_COLORS = {
    "chip_bg": "#f8fafc",
    "chip_border": "#e2e8f0",
    "chip_fg": "#94a3b8",
}
PROVIDER_LABELS = {key: theme["label"] for key, theme in PROVIDER_THEME.items()}
PRIMARY_IMAGE_PROVIDERS = ("gflow", "vertex", "local")
PRIMARY_METADATA_PROVIDERS = ("codex_cli", "agy_cli", "nim", "vertex", "gemini-developer", "openrouter")
PLATFORM_LABELS = {
    "adobe": "Adobe Stock",
    "dreamstime": "Dreamstime",
}


def _provider_theme(provider: str) -> dict[str, str]:
    theme = PROVIDER_THEME.get(provider)
    if theme is not None:
        return theme
    return {**DEFAULT_PROVIDER_THEME, "label": provider, "short": provider}


def _provider_tag(provider: str) -> str:
    return f"provider_{provider}"


def _format_rate(succeeded: int, calls: int) -> str:
    if calls <= 0:
        return "—"
    return f"{min(round((succeeded / calls) * 100), 100)}%"


class StatsRecoveryTab:
    """Self-contained Statistics & Recovery tab widget."""

    def __init__(
        self,
        parent,
        root: Path,
        *,
        on_recover: Callable[[str], None],
        get_upload_platform: Callable[[], str],
        is_busy: Callable[[], bool],
    ):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.on_recover = on_recover
        self.get_upload_platform = get_upload_platform
        self.is_busy = is_busy
        self.range_key = "all_time"
        self.busy = False
        self.last_data: dict = {}
        self.image_provider_pills: dict[str, tk.Label] = {}
        self.metadata_provider_pills: dict[str, tk.Label] = {}
        self._image_bar_segments: list[tuple[str, int]] = []
        self._metadata_bar_segments: list[tuple[str, int]] = []

        style = ttk.Style(parent.winfo_toplevel())
        style.configure("StatsMuted.TLabel", background="#edf0f3", foreground="#536879", font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background="#ffffff", foreground="#536879", font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background="#ffffff", foreground="#162230", font=("Segoe UI Semibold", 11))
        style.configure("StatsMetric.TLabel", background="#ffffff", foreground="#162230", font=("Segoe UI Semibold", 18))
        style.configure("Range.TButton", background="#ffffff", foreground="#162230", font=("Segoe UI", 9), padding=(10, 4), width=0)
        style.map("Range.TButton", background=[("active", "#dce7ee")])
        style.configure(
            "RangeActive.TButton",
            background="#194f70",
            foreground="#ffffff",
            font=("Segoe UI Semibold", 9),
            padding=(10, 4),
            width=0,
        )
        style.map("RangeActive.TButton", background=[("active", "#246489")], foreground=[("active", "#ffffff")])
        style.configure("Recover.TButton", font=("Segoe UI Semibold", 9), padding=(11, 6))
        style.configure(
            "RecoverAll.TButton",
            background="#194f70",
            foreground="#ffffff",
            font=("Segoe UI Semibold", 9),
            padding=(13, 6),
            borderwidth=0,
        )
        style.map(
            "RecoverAll.TButton",
            background=[("disabled", "#a4b3bd"), ("active", "#246489")],
            foreground=[("disabled", "#ffffff")],
        )
        style.configure(
            "StatsTable.Treeview",
            background="#ffffff",
            fieldbackground="#ffffff",
            foreground="#162230",
            font=("Segoe UI", 9),
            rowheight=23,
            borderwidth=0,
        )
        style.configure(
            "StatsTable.Treeview.Heading",
            background="#f1f5f9",
            foreground="#334155",
            font=("Segoe UI Semibold", 9),
            relief="flat",
            padding=(6, 3),
        )
        # Ensure Treeview row tag colors render reliably on Tk 8.6 clam theme.
        style.map(
            "StatsTable.Treeview",
            foreground=[elem for elem in style.map("Treeview", query_opt="foreground") if elem[:2] != ("!disabled", "!selected")],
            background=[elem for elem in style.map("Treeview", query_opt="background") if elem[:2] != ("!disabled", "!selected")],
        )

        # Scrollable outer viewport so nothing clips on smaller screens or high DPI.
        outer = ttk.Frame(parent)
        outer.pack(fill="both", expand=True)
        self._canvas = tk.Canvas(outer, bg="#edf0f3", highlightthickness=0, borderwidth=0)
        self._vscroll = ttk.Scrollbar(outer, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._vscroll.set)
        self._vscroll.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self.frame = ttk.Frame(self._canvas, padding=(10, 6))
        self._canvas_window = self._canvas.create_window((0, 0), window=self.frame, anchor="nw")
        self.frame.bind("<Configure>", self._sync_scrollregion)
        self._canvas.bind("<Configure>", self._sync_canvas_width)
        toplevel = parent.winfo_toplevel()
        toplevel.bind("<MouseWheel>", self._on_mousewheel, add="+")
        toplevel.bind("<Button-4>", self._on_mousewheel, add="+")
        toplevel.bind("<Button-5>", self._on_mousewheel, add="+")

        # Row 1: Time range selector + Refresh button
        range_bar = ttk.Frame(self.frame)
        range_bar.pack(fill="x", pady=(0, 2))
        ttk.Label(range_bar, text="Time Range:").pack(side="left", padx=(0, 8))
        self.range_buttons: dict[str, ttk.Button] = {}
        for key, label in TIME_RANGES:
            btn = ttk.Button(
                range_bar,
                text=label,
                style="RangeActive.TButton" if key == self.range_key else "Range.TButton",
                command=lambda k=key: self.select_range(k),
            )
            btn.pack(side="left", padx=(0, 4))
            self.range_buttons[key] = btn
        self.refresh_button = ttk.Button(range_bar, text="Refresh", command=self.refresh, padding=(10, 4))
        self.refresh_button.pack(side="right")

        # Row 2: Window info caption
        caption_bar = ttk.Frame(self.frame)
        caption_bar.pack(fill="x", pady=(0, 5))
        self.window_var = tk.StringVar(value="Window: All recorded history")
        self.updated_var = tk.StringVar(value="")
        ttk.Label(caption_bar, textvariable=self.window_var, style="StatsMuted.TLabel").pack(side="left")
        ttk.Label(caption_bar, textvariable=self.updated_var, style="StatsMuted.TLabel").pack(side="right")

        # Row 3: 6 KPI Cards (2 rows x 3 columns) with color-coded top accents
        kpi_grid = ttk.Frame(self.frame)
        kpi_grid.pack(fill="x", pady=(0, 6))
        for col in range(3):
            kpi_grid.columnconfigure(col, weight=1, uniform="stats_kpi")

        kpi_specs = (
            ("attempted_images", "Attempted Images", "#475569"),
            ("images_generated", "Images Generated", "#15803d"),
            ("metadata_generated", "Metadata Generated", "#0f766e"),
            ("uploaded_images", "Uploaded Images", "#1d4ed8"),
            ("image_model_calls", "Image Model Calls", "#0284c7"),
            ("metadata_model_calls", "Metadata Model Calls", "#7c3aed"),
        )
        self.kpi_values: dict[str, tk.StringVar] = {}
        self.kpi_subtitles: dict[str, tk.StringVar] = {}
        for index, (key, label, accent) in enumerate(kpi_specs):
            row_idx, col_idx = divmod(index, 3)
            card_shell = tk.Frame(kpi_grid, bg="#ffffff", highlightbackground="#dde5ec", highlightthickness=1)
            card_shell.grid(
                row=row_idx,
                column=col_idx,
                sticky="nsew",
                padx=(0, 8 if col_idx < 2 else 0),
                pady=(0, 6 if row_idx == 0 else 0),
            )
            tk.Frame(card_shell, bg=accent, height=3).pack(fill="x")
            card = ttk.Frame(card_shell, style="Card.TFrame", padding=(10, 4))
            card.pack(fill="both", expand=True)
            ttk.Label(card, text=label, style="Card.TLabel").pack(anchor="w")
            val_var = tk.StringVar(value="0")
            sub_var = tk.StringVar(value="—")
            self.kpi_values[key] = val_var
            self.kpi_subtitles[key] = sub_var
            ttk.Label(card, textvariable=val_var, style="StatsMetric.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=sub_var, style="CardMuted.TLabel").pack(anchor="w")

        # Row 4A: Image Model Calls Card (gflow / Vertex AI / Local clearly separated)
        self.image_calls_summary_var = tk.StringVar(value="共 0 次调用")
        self.image_chips_frame, self.image_bar_canvas, self.image_calls_tree = self._build_model_section_card(
            parent=self.frame,
            accent="#0284c7",
            title="生图模型调用  ·  Image Models",
            summary_var=self.image_calls_summary_var,
            columns=(
                ("source", "来源 Source", 112, "w", False),
                ("step", "步骤 Step", 108, "w", False),
                ("model", "模型 Model", 270, "w", True),
                ("calls", "调用", 56, "e", False),
                ("succeeded", "成功", 56, "e", False),
                ("failed", "失败", 56, "e", False),
                ("cancelled", "取消", 56, "e", False),
                ("rate", "成功率", 64, "e", False),
            ),
            on_bar_resize=lambda _e: self._draw_proportion_bar(self.image_bar_canvas, self._image_bar_segments),
        )
        # Keep alias for backwards compatibility with any external code referencing calls_tree.
        self.calls_tree = self.image_calls_tree

        # Row 4B: Metadata Model Calls Card (Codex CLI / AGY CLI / NIM / Vertex AI etc.)
        self.metadata_calls_summary_var = tk.StringVar(value="共 0 次调用")
        self.metadata_chips_frame, self.metadata_bar_canvas, self.metadata_calls_tree = self._build_model_section_card(
            parent=self.frame,
            accent="#7c3aed",
            title="Metadata 模型调用  ·  Metadata Models",
            summary_var=self.metadata_calls_summary_var,
            columns=(
                ("source", "来源 Source", 118, "w", False),
                ("model", "模型 Model", 372, "w", True),
                ("calls", "调用", 56, "e", False),
                ("succeeded", "成功", 56, "e", False),
                ("failed", "失败", 56, "e", False),
                ("cancelled", "取消", 56, "e", False),
                ("rate", "成功率", 64, "e", False),
            ),
            on_bar_resize=lambda _e: self._draw_proportion_bar(self.metadata_bar_canvas, self._metadata_bar_segments),
        )

        # Row 5: Failure & Upload Recovery Card
        rec_shell = tk.Frame(self.frame, bg="#ffffff", highlightbackground="#dde5ec", highlightthickness=1)
        rec_shell.pack(fill="both", expand=True, pady=(0, 4))
        tk.Frame(rec_shell, bg="#194f70", height=3).pack(fill="x")
        recovery_card = ttk.Frame(rec_shell, style="Card.TFrame", padding=(12, 6))
        recovery_card.pack(fill="both", expand=True)

        rec_header = ttk.Frame(recovery_card, style="Card.TFrame")
        rec_header.pack(fill="x", pady=(0, 5))
        ttk.Label(rec_header, text="失败与待处理恢复  ·  Failed & Pending Recovery", style="CardTitle.TLabel").pack(side="left")
        self.recovery_info_var = tk.StringVar(value="Platform: Adobe Stock")
        ttk.Label(rec_header, textvariable=self.recovery_info_var, style="CardMuted.TLabel").pack(side="right")

        actions_row = ttk.Frame(recovery_card, style="Card.TFrame")
        actions_row.pack(fill="x", pady=(0, 5))
        self.recovery_buttons: dict[str, ttk.Button] = {}
        for mode in ("images", "metadata", "uploads", "all"):
            btn_style = "RecoverAll.TButton" if mode == "all" else "Recover.TButton"
            btn = ttk.Button(
                actions_row,
                text=f"{RECOVERY_LABELS[mode]} (0)",
                style=btn_style,
                command=lambda m=mode: self._trigger_recovery(m),
                state="disabled",
            )
            btn.pack(side="left", padx=(0, 8 if mode != "all" else 0))
            self.recovery_buttons[mode] = btn

        rec_box = ttk.Frame(recovery_card, style="Card.TFrame")
        rec_box.pack(fill="both", expand=True)
        rec_columns = (
            ("asset_id", "Asset ID", 90, "w", False),
            ("category", "Category", 125, "w", False),
            ("status", "Status", 135, "w", False),
            ("theme", "Theme", 220, "w", True),
            ("error", "Error / Detail", 260, "w", True),
        )
        self.recovery_tree = ttk.Treeview(
            rec_box,
            show="headings",
            columns=[col[0] for col in rec_columns],
            height=5,
            selectmode="browse",
            style="StatsTable.Treeview",
        )
        rec_scroll = ttk.Scrollbar(rec_box, orient="vertical", command=self.recovery_tree.yview)
        self.recovery_tree.configure(yscrollcommand=rec_scroll.set)
        rec_scroll.pack(side="right", fill="y")
        self.recovery_tree.pack(side="left", fill="both", expand=True)
        for col_id, heading, width, anchor, stretch in rec_columns:
            self.recovery_tree.heading(col_id, text=heading, anchor=anchor)
            self.recovery_tree.column(col_id, width=width, minwidth=60, anchor=anchor, stretch=stretch)
        self.recovery_tree.tag_configure("images", foreground="#a33232", background="#fef2f2")
        self.recovery_tree.tag_configure("metadata", foreground="#92400e", background="#fffbeb")
        self.recovery_tree.tag_configure("uploads", foreground="#194f70", background="#f0f9ff")
        self.recovery_tree.tag_configure("empty", foreground="#64748b", background="#ffffff")

        self.refresh()

    def _build_model_section_card(
        self,
        *,
        parent,
        accent: str,
        title: str,
        summary_var,
        columns: tuple[tuple[str, str, int, str, bool], ...],
        on_bar_resize: Callable,
    ):
        tk, ttk = self.tk, self.ttk
        shell = tk.Frame(parent, bg="#ffffff", highlightbackground="#dde5ec", highlightthickness=1)
        shell.pack(fill="x", pady=(0, 6))
        tk.Frame(shell, bg=accent, height=3).pack(fill="x")
        card = ttk.Frame(shell, style="Card.TFrame", padding=(12, 6))
        card.pack(fill="x")

        header = ttk.Frame(card, style="Card.TFrame")
        header.pack(fill="x", pady=(0, 5))
        ttk.Label(header, text=title, style="CardTitle.TLabel").pack(side="left")
        ttk.Label(header, textvariable=summary_var, style="CardMuted.TLabel").pack(side="right")

        chips_frame = tk.Frame(card, bg="#ffffff")
        chips_frame.pack(fill="x", pady=(0, 4))

        bar_canvas = tk.Canvas(card, height=6, bg="#e2e8f0", highlightthickness=0, borderwidth=0)
        bar_canvas.pack(fill="x", pady=(0, 5))
        bar_canvas.bind("<Configure>", on_bar_resize)

        box = ttk.Frame(card, style="Card.TFrame")
        box.pack(fill="x")
        tree = ttk.Treeview(
            box,
            show="headings",
            columns=[col[0] for col in columns],
            height=3,
            selectmode="none",
            style="StatsTable.Treeview",
        )
        scroll = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(side="left", fill="x", expand=True)
        for col_id, heading, width, anchor, stretch in columns:
            tree.heading(col_id, text=heading, anchor=anchor)
            tree.column(col_id, width=width, minwidth=50, anchor=anchor, stretch=stretch)
        for provider, theme in PROVIDER_THEME.items():
            tree.tag_configure(_provider_tag(provider), background=theme["row_bg"], foreground=theme["row_fg"])
        tree.tag_configure("empty", background="#ffffff", foreground="#64748b")
        return chips_frame, bar_canvas, tree

    def _sync_scrollregion(self, _event=None) -> None:
        if not self._canvas.winfo_exists():
            return
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _sync_canvas_width(self, event) -> None:
        if not self._canvas.winfo_exists():
            return
        self._canvas.itemconfigure(self._canvas_window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        if not self._canvas.winfo_exists() or not self._canvas.winfo_ismapped():
            return
        widget = event.widget
        widget_path = str(widget)
        canvas_path = str(self._canvas)
        if widget_path != canvas_path and not widget_path.startswith(canvas_path + "."):
            return
        if isinstance(widget, self.ttk.Treeview):
            first, last = widget.yview()
            if first > 0.0 or last < 1.0:
                return
        bbox = self._canvas.bbox("all")
        if not bbox or bbox[3] <= self._canvas.winfo_height():
            return
        if getattr(event, "num", None) == 4:
            delta = -1
        elif getattr(event, "num", None) == 5:
            delta = 1
        elif abs(getattr(event, "delta", 0)) >= 120:
            delta = -int(event.delta / 120)
        else:
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
        self._canvas.yview_scroll(delta, "units")

    def _draw_proportion_bar(self, canvas, segments: list[tuple[str, int]]) -> None:
        if not canvas.winfo_exists():
            return
        canvas.delete("all")
        width = canvas.winfo_width()
        height = canvas.winfo_height()
        if width <= 2 or height <= 1:
            return
        canvas.create_rectangle(0, 0, width, height, fill="#e2e8f0", outline="")
        active = [(provider, count) for provider, count in segments if count > 0]
        total = sum(count for _, count in active)
        if total <= 0:
            return
        x = 0.0
        gap = 2 if len(active) > 1 else 0
        usable = max(width - gap * (len(active) - 1), 1)
        for index, (provider, count) in enumerate(active):
            if x >= width:
                break
            color = _provider_theme(provider)["bar"]
            if index == len(active) - 1:
                x_end = width
            else:
                seg_w = max(round(usable * (count / total)), 4)
                x_end = min(x + seg_w, width - gap * (len(active) - 1 - index))
            canvas.create_rectangle(x, 0, max(x_end, x + 1), height, fill=color, outline="")
            x = x_end + gap

    def _render_provider_chips(
        self,
        container,
        storage: dict,
        providers_order: list[str],
        counts_map: dict[str, dict[str, int]],
        *,
        is_image: bool,
    ) -> None:
        tk = self.tk
        for child in container.winfo_children():
            child.destroy()
        storage.clear()

        for provider in providers_order:
            stats = counts_map.get(provider) or {}
            calls = int(stats.get("calls", 0))
            theme = _provider_theme(provider)
            colors = theme if calls > 0 else INACTIVE_CHIP_COLORS
            pill = tk.Frame(
                container,
                bg=colors["chip_bg"],
                highlightbackground=colors["chip_border"],
                highlightthickness=1,
                padx=9,
                pady=3,
            )
            pill.pack(side="left", padx=(0, 8))
            if is_image and calls > 0:
                gen = int(stats.get("generation", 0))
                up = int(stats.get("upscale", 0))
                detail = f" (生图 {gen} · 放大 {up})" if up > 0 else ""
                text = f"● {theme['label']}  {calls} 次{detail}"
            else:
                text = f"● {theme['label']}  {calls} 次"
            lbl = tk.Label(
                pill,
                text=text,
                bg=colors["chip_bg"],
                fg=colors["chip_fg"],
                font=("Segoe UI Semibold" if calls > 0 else "Segoe UI", 9),
            )
            lbl.pack()
            storage[provider] = lbl

    def selected_window(self) -> str:
        return self.range_key

    def select_range(self, range_key: str) -> None:
        self.range_key = range_key
        for key, btn in self.range_buttons.items():
            btn.configure(style="RangeActive.TButton" if key == range_key else "Range.TButton")
        self.refresh()

    def set_busy(self, busy: bool) -> None:
        self.busy = bool(busy)
        self._update_recovery_button_states()

    def _trigger_recovery(self, mode: str) -> None:
        if self.busy or self.is_busy():
            return
        self.on_recover(mode)

    def _update_recovery_button_states(self) -> None:
        counts = (self.last_data.get("recovery") or {}).get("counts") or {}
        locked = self.busy or self.is_busy()
        for mode, btn in self.recovery_buttons.items():
            count = int(counts.get(mode, 0))
            btn.configure(text=f"{RECOVERY_LABELS[mode]} ({count})")
            btn.state(["disabled" if locked or count == 0 else "!disabled"])

    def _format_provider_kpi_subtitle(
        self,
        counts_map: dict[str, dict[str, int]],
        primary_order: tuple[str, ...],
        *,
        succeeded: int,
        failed: int,
        cancelled: int,
    ) -> str:
        active = []
        seen: set[str] = set()
        for provider in (*primary_order, *sorted(counts_map)):
            if provider in seen:
                continue
            seen.add(provider)
            calls = int((counts_map.get(provider) or {}).get("calls", 0))
            if calls > 0:
                active.append(f"{_provider_theme(provider)['short']} {calls}")
        if active:
            return "  ·  ".join(active[:4])
        parts = [f"{succeeded} ok", f"{failed} fail"]
        if cancelled:
            parts.append(f"{cancelled} cancel")
        return "  ·  ".join(parts)

    def refresh(self) -> dict:
        platform = self.get_upload_platform()
        data = collect_statistics(self.root, self.range_key, upload_platform=platform)
        self.last_data = data
        metrics = data["metrics"]
        image_rows = data.get("image_model_calls_rows") or []
        metadata_rows = data.get("metadata_model_calls_rows") or []
        image_by_provider = data.get("image_calls_by_provider") or {}
        metadata_by_provider = data.get("metadata_calls_by_provider") or {}

        self.window_var.set(f"Window: {data['window_description']}")
        self.updated_var.set(f"Updated {datetime.now().strftime('%H:%M:%S')}")

        # Update KPI cards
        attempted = metrics["attempted_images"]
        generated = metrics["images_generated"]
        meta_ok = metrics["metadata_generated"]
        uploaded = metrics["uploaded_images"]
        img_calls = metrics["image_model_calls"]
        meta_calls = metrics["metadata_model_calls"]

        self.kpi_values["attempted_images"].set(str(attempted))
        if metrics["image_failed"]:
            self.kpi_subtitles["attempted_images"].set(f"{metrics['image_failed']} image failure event(s)")
        elif attempted:
            self.kpi_subtitles["attempted_images"].set("Image generation attempts")
        else:
            self.kpi_subtitles["attempted_images"].set("No attempts in range")

        self.kpi_values["images_generated"].set(str(generated))
        if attempted > 0:
            rate = min(round((generated / attempted) * 100), 100)
            self.kpi_subtitles["images_generated"].set(f"{rate}% pass rate")
        else:
            self.kpi_subtitles["images_generated"].set("Passed image QC")

        self.kpi_values["metadata_generated"].set(str(meta_ok))
        if metrics["metadata_failed"]:
            self.kpi_subtitles["metadata_generated"].set(f"{metrics['metadata_failed']} metadata failure event(s)")
        else:
            self.kpi_subtitles["metadata_generated"].set("Validated metadata")

        self.kpi_values["uploaded_images"].set(str(uploaded))
        self.kpi_subtitles["uploaded_images"].set(
            f"Adobe {metrics['uploaded_adobe']}  ·  Dreamstime {metrics['uploaded_dreamstime']}"
        )

        self.kpi_values["image_model_calls"].set(str(img_calls))
        self.kpi_subtitles["image_model_calls"].set(
            self._format_provider_kpi_subtitle(
                image_by_provider,
                PRIMARY_IMAGE_PROVIDERS,
                succeeded=metrics["image_model_succeeded"],
                failed=metrics["image_model_failed"],
                cancelled=metrics["image_model_cancelled"],
            )
        )

        self.kpi_values["metadata_model_calls"].set(str(meta_calls))
        self.kpi_subtitles["metadata_model_calls"].set(
            self._format_provider_kpi_subtitle(
                metadata_by_provider,
                PRIMARY_METADATA_PROVIDERS,
                succeeded=metrics["metadata_model_succeeded"],
                failed=metrics["metadata_model_failed"],
                cancelled=metrics["metadata_model_cancelled"],
            )
        )

        # Section A: Image Model Calls (always show gflow / Vertex AI / Local chips)
        img_summary = f"共 {img_calls} 次  ·  成功 {metrics['image_model_succeeded']}  ·  失败 {metrics['image_model_failed']}"
        if metrics["image_model_cancelled"]:
            img_summary += f"  ·  取消 {metrics['image_model_cancelled']}"
        self.image_calls_summary_var.set(img_summary)

        image_chip_providers = list(PRIMARY_IMAGE_PROVIDERS) + [
            p for p in sorted(image_by_provider) if p not in PRIMARY_IMAGE_PROVIDERS
        ]
        self._render_provider_chips(
            self.image_chips_frame,
            self.image_provider_pills,
            image_chip_providers,
            image_by_provider,
            is_image=True,
        )
        self._image_bar_segments = [
            (provider, int((image_by_provider.get(provider) or {}).get("calls", 0)))
            for provider in image_chip_providers
        ]
        self._draw_proportion_bar(self.image_bar_canvas, self._image_bar_segments)

        for item in self.image_calls_tree.get_children():
            self.image_calls_tree.delete(item)
        if image_rows:
            self.image_calls_tree.configure(height=max(2, min(len(image_rows), 5)))
            for row in image_rows:
                provider = row["provider"]
                theme = _provider_theme(provider)
                tag = _provider_tag(provider)
                if provider not in PROVIDER_THEME:
                    self.image_calls_tree.tag_configure(tag, background=theme["row_bg"], foreground=theme["row_fg"])
                self.image_calls_tree.insert(
                    "",
                    "end",
                    values=(
                        f"● {theme['label']}",
                        OPERATION_LABELS.get(row["operation"], row["operation"]),
                        row["model"],
                        row["calls"],
                        row["succeeded"],
                        row["failed"],
                        row.get("cancelled", 0),
                        _format_rate(row["succeeded"], row["calls"]),
                    ),
                    tags=(tag,),
                )
        else:
            self.image_calls_tree.configure(height=2)
            self.image_calls_tree.insert(
                "", "end", values=("—", "—", "当前时间范围内暂无生图模型调用记录", 0, 0, 0, 0, "—"), tags=("empty",)
            )

        # Section B: Metadata Model Calls (separated card)
        meta_summary = f"共 {meta_calls} 次  ·  成功 {metrics['metadata_model_succeeded']}  ·  失败 {metrics['metadata_model_failed']}"
        if metrics["metadata_model_cancelled"]:
            meta_summary += f"  ·  取消 {metrics['metadata_model_cancelled']}"
        self.metadata_calls_summary_var.set(meta_summary)

        active_meta_providers = [
            p for p in (*PRIMARY_METADATA_PROVIDERS, *sorted(metadata_by_provider))
            if int((metadata_by_provider.get(p) or {}).get("calls", 0)) > 0
        ]
        # Preserve order without duplicates; if empty, show core 4 muted chips.
        meta_chip_providers = list(dict.fromkeys(active_meta_providers)) or ["codex_cli", "agy_cli", "nim", "vertex"]
        self._render_provider_chips(
            self.metadata_chips_frame,
            self.metadata_provider_pills,
            meta_chip_providers,
            metadata_by_provider,
            is_image=False,
        )
        self._metadata_bar_segments = [
            (provider, int((metadata_by_provider.get(provider) or {}).get("calls", 0)))
            for provider in meta_chip_providers
        ]
        self._draw_proportion_bar(self.metadata_bar_canvas, self._metadata_bar_segments)

        for item in self.metadata_calls_tree.get_children():
            self.metadata_calls_tree.delete(item)
        if metadata_rows:
            self.metadata_calls_tree.configure(height=max(2, min(len(metadata_rows), 5)))
            for row in metadata_rows:
                provider = row["provider"]
                theme = _provider_theme(provider)
                tag = _provider_tag(provider)
                if provider not in PROVIDER_THEME:
                    self.metadata_calls_tree.tag_configure(tag, background=theme["row_bg"], foreground=theme["row_fg"])
                self.metadata_calls_tree.insert(
                    "",
                    "end",
                    values=(
                        f"● {theme['label']}",
                        row["model"],
                        row["calls"],
                        row["succeeded"],
                        row["failed"],
                        row.get("cancelled", 0),
                        _format_rate(row["succeeded"], row["calls"]),
                    ),
                    tags=(tag,),
                )
        else:
            self.metadata_calls_tree.configure(height=2)
            self.metadata_calls_tree.insert(
                "", "end", values=("—", "当前时间范围内暂无 Metadata 模型调用记录", 0, 0, 0, 0, "—"), tags=("empty",)
            )

        # Section C: Recovery table & buttons
        recovery = data["recovery"]
        platform_name = PLATFORM_LABELS.get(platform, platform)
        other_count = recovery.get("other_platform_count", 0)
        other_name = PLATFORM_LABELS.get(recovery.get("other_platform", ""), "")
        info_text = f"Platform: {platform_name}  ·  {recovery['counts']['all']} item(s) to recover"
        if other_count and other_name:
            info_text += f"  ({other_name}: {other_count})"
        self.recovery_info_var.set(info_text)

        for item in self.recovery_tree.get_children():
            self.recovery_tree.delete(item)
        if recovery["all"]:
            for entry in recovery["all"]:
                lane_tag = " [local]" if entry.get("lane") == "local" else ""
                detail = entry["error"] or (
                    "Ready for draft upload" if entry["bucket"] == "uploads" else "Waiting for metadata generation"
                )
                self.recovery_tree.insert(
                    "",
                    "end",
                    values=(
                        entry["asset_id"],
                        entry["category"] + lane_tag,
                        entry["status"],
                        entry["theme"],
                        detail,
                    ),
                    tags=(entry["bucket"],),
                )
        else:
            self.recovery_tree.insert(
                "",
                "end",
                values=("—", "All clear", "—", f"No failed or pending items for {platform_name}", ""),
                tags=("empty",),
            )

        self._update_recovery_button_states()
        self._canvas.after_idle(self._sync_scrollregion)
        return data
