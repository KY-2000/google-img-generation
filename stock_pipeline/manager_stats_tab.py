"""Tkinter Statistics & Recovery tab for the Adobe Stock Batch Manager desktop UI."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

from .manager_stats import RECOVERY_LABELS, TIME_RANGES, collect_statistics

OPERATION_LABELS = {
    "image_generation": "Image generation",
    "image_upscale": "Image upscale",
    "metadata_generation": "Metadata",
}
PROVIDER_LABELS = {
    "vertex": "Vertex AI",
    "gflow": "gflow",
    "nim": "NIM",
    "local": "Local",
    "codex_cli": "Codex CLI",
    "agy_cli": "AGY CLI",
    "auto_chain": "Auto Chain",
    "gemini-developer": "Gemini API",
    "openrouter": "OpenRouter",
}
PLATFORM_LABELS = {
    "adobe": "Adobe Stock",
    "dreamstime": "Dreamstime",
}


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

        style = ttk.Style(parent.winfo_toplevel())
        style.configure("StatsMuted.TLabel", background="#edf0f3", foreground="#536879", font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background="#ffffff", foreground="#536879", font=("Segoe UI", 9))
        style.configure("CardTitle.TLabel", background="#ffffff", foreground="#162230", font=("Segoe UI Semibold", 11))
        style.configure("StatsMetric.TLabel", background="#ffffff", foreground="#162230", font=("Segoe UI Semibold", 20))
        style.configure("Range.TButton", background="#ffffff", foreground="#162230", font=("Segoe UI", 9), padding=(10, 5))
        style.map("Range.TButton", background=[("active", "#dce7ee")])
        style.configure(
            "RangeActive.TButton",
            background="#194f70",
            foreground="#ffffff",
            font=("Segoe UI Semibold", 9),
            padding=(10, 5),
        )
        style.map("RangeActive.TButton", background=[("active", "#246489")], foreground=[("active", "#ffffff")])
        style.configure("Recover.TButton", font=("Segoe UI Semibold", 9), padding=(11, 7))
        style.configure(
            "RecoverAll.TButton",
            background="#194f70",
            foreground="#ffffff",
            font=("Segoe UI Semibold", 9),
            padding=(13, 7),
            borderwidth=0,
        )
        style.map(
            "RecoverAll.TButton",
            background=[("disabled", "#a4b3bd"), ("active", "#246489")],
            foreground=[("disabled", "#ffffff")],
        )

        self.frame = ttk.Frame(parent, padding=(10, 10))
        self.frame.pack(fill="both", expand=True)

        # Row 1: Time range selector + Refresh button
        range_bar = ttk.Frame(self.frame)
        range_bar.pack(fill="x", pady=(0, 4))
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
        self.refresh_button = ttk.Button(range_bar, text="Refresh", command=self.refresh, padding=(10, 5))
        self.refresh_button.pack(side="right")

        # Row 2: Window info caption
        caption_bar = ttk.Frame(self.frame)
        caption_bar.pack(fill="x", pady=(0, 8))
        self.window_var = tk.StringVar(value="Window: All recorded history")
        self.updated_var = tk.StringVar(value="")
        ttk.Label(caption_bar, textvariable=self.window_var, style="StatsMuted.TLabel").pack(side="left")
        ttk.Label(caption_bar, textvariable=self.updated_var, style="StatsMuted.TLabel").pack(side="right")

        # Row 3: 6 KPI Cards (2 rows x 3 columns)
        kpi_grid = ttk.Frame(self.frame)
        kpi_grid.pack(fill="x", pady=(0, 8))
        for col in range(3):
            kpi_grid.columnconfigure(col, weight=1, uniform="stats_kpi")

        kpi_specs = (
            ("attempted_images", "Attempted Images"),
            ("images_generated", "Images Generated"),
            ("metadata_generated", "Metadata Generated"),
            ("uploaded_images", "Uploaded Images"),
            ("image_model_calls", "Image Model Calls"),
            ("metadata_model_calls", "Metadata Model Calls"),
        )
        self.kpi_values: dict[str, tk.StringVar] = {}
        self.kpi_subtitles: dict[str, tk.StringVar] = {}
        for index, (key, label) in enumerate(kpi_specs):
            row_idx, col_idx = divmod(index, 3)
            card = ttk.Frame(kpi_grid, style="Card.TFrame", padding=(12, 7))
            card.grid(
                row=row_idx,
                column=col_idx,
                sticky="nsew",
                padx=(0, 8 if col_idx < 2 else 0),
                pady=(0, 8 if row_idx == 0 else 0),
            )
            ttk.Label(card, text=label, style="Card.TLabel").pack(anchor="w")
            val_var = tk.StringVar(value="0")
            sub_var = tk.StringVar(value="—")
            self.kpi_values[key] = val_var
            self.kpi_subtitles[key] = sub_var
            ttk.Label(card, textvariable=val_var, style="StatsMetric.TLabel").pack(anchor="w")
            ttk.Label(card, textvariable=sub_var, style="CardMuted.TLabel").pack(anchor="w")

        # Row 4: Model Calls Breakdown Card
        calls_card = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        calls_card.pack(fill="x", pady=(0, 8))
        calls_header = ttk.Frame(calls_card, style="Card.TFrame")
        calls_header.pack(fill="x", pady=(0, 4))
        ttk.Label(calls_header, text="Model Calls Breakdown", style="CardTitle.TLabel").pack(side="left")
        self.calls_summary_var = tk.StringVar(value="Total: 0 calls")
        ttk.Label(calls_header, textvariable=self.calls_summary_var, style="CardMuted.TLabel").pack(side="right")

        calls_box = ttk.Frame(calls_card, style="Card.TFrame")
        calls_box.pack(fill="x")
        call_columns = (
            ("step", "Step", 130, "w", False),
            ("source", "Source", 90, "w", False),
            ("model", "Model", 300, "w", True),
            ("calls", "Calls", 65, "e", False),
            ("succeeded", "Succeeded", 85, "e", False),
            ("failed", "Failed", 65, "e", False),
            ("cancelled", "Cancelled", 80, "e", False),
        )
        self.calls_tree = ttk.Treeview(
            calls_box,
            show="headings",
            columns=[col[0] for col in call_columns],
            height=4,
            selectmode="none",
        )
        calls_scroll = ttk.Scrollbar(calls_box, orient="vertical", command=self.calls_tree.yview)
        self.calls_tree.configure(yscrollcommand=calls_scroll.set)
        calls_scroll.pack(side="right", fill="y")
        self.calls_tree.pack(side="left", fill="x", expand=True)
        for col_id, heading, width, anchor, stretch in call_columns:
            self.calls_tree.heading(col_id, text=heading)
            self.calls_tree.column(col_id, width=width, minwidth=55, anchor=anchor, stretch=stretch)

        # Row 5: Failure & Upload Recovery Card
        recovery_card = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 8))
        recovery_card.pack(fill="both", expand=True)
        rec_header = ttk.Frame(recovery_card, style="Card.TFrame")
        rec_header.pack(fill="x", pady=(0, 6))
        ttk.Label(rec_header, text="Failed & Pending Recovery", style="CardTitle.TLabel").pack(side="left")
        self.recovery_info_var = tk.StringVar(value="Platform: Adobe Stock")
        ttk.Label(rec_header, textvariable=self.recovery_info_var, style="CardMuted.TLabel").pack(side="right")

        actions_row = ttk.Frame(recovery_card, style="Card.TFrame")
        actions_row.pack(fill="x", pady=(0, 6))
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
            height=6,
            selectmode="browse",
        )
        rec_scroll = ttk.Scrollbar(rec_box, orient="vertical", command=self.recovery_tree.yview)
        self.recovery_tree.configure(yscrollcommand=rec_scroll.set)
        rec_scroll.pack(side="right", fill="y")
        self.recovery_tree.pack(side="left", fill="both", expand=True)
        for col_id, heading, width, anchor, stretch in rec_columns:
            self.recovery_tree.heading(col_id, text=heading)
            self.recovery_tree.column(col_id, width=width, minwidth=60, anchor=anchor, stretch=stretch)
        self.recovery_tree.tag_configure("images", foreground="#a33232")
        self.recovery_tree.tag_configure("metadata", foreground="#71571f")
        self.recovery_tree.tag_configure("uploads", foreground="#194f70")
        self.recovery_tree.tag_configure("empty", foreground="#536879")

        self.refresh()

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

    def refresh(self) -> dict:
        platform = self.get_upload_platform()
        data = collect_statistics(self.root, self.range_key, upload_platform=platform)
        self.last_data = data
        metrics = data["metrics"]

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
        img_parts = [f"{metrics['image_model_succeeded']} ok", f"{metrics['image_model_failed']} fail"]
        if metrics["image_model_cancelled"]:
            img_parts.append(f"{metrics['image_model_cancelled']} cancel")
        self.kpi_subtitles["image_model_calls"].set("  ·  ".join(img_parts))

        self.kpi_values["metadata_model_calls"].set(str(meta_calls))
        meta_parts = [f"{metrics['metadata_model_succeeded']} ok", f"{metrics['metadata_model_failed']} fail"]
        if metrics["metadata_model_cancelled"]:
            meta_parts.append(f"{metrics['metadata_model_cancelled']} cancel")
        self.kpi_subtitles["metadata_model_calls"].set("  ·  ".join(meta_parts))

        # Populate Model Calls table
        self.calls_summary_var.set(f"Total: {metrics['total_model_calls']} call(s)")
        for item in self.calls_tree.get_children():
            self.calls_tree.delete(item)
        if data["model_calls"]:
            for row in data["model_calls"]:
                self.calls_tree.insert(
                    "",
                    "end",
                    values=(
                        OPERATION_LABELS.get(row["operation"], row["operation"]),
                        PROVIDER_LABELS.get(row["provider"], row["provider"]),
                        row["model"],
                        row["calls"],
                        row["succeeded"],
                        row["failed"],
                        row.get("cancelled", 0),
                    ),
                )
        else:
            self.calls_tree.insert("", "end", values=("—", "—", "No model calls recorded in this window", 0, 0, 0, 0))

        # Populate Recovery table & buttons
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
        return data
