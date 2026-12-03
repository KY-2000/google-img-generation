"""Interactive Topic Research & Prompt Planner tab for Adobe Stock Batch Manager."""
from __future__ import annotations

import os
import queue
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable, Sequence

from .cli_models import (
    DEFAULT_AGY_EFFORT,
    DEFAULT_AGY_MODEL,
    get_cli_effort_choices,
    get_cli_model_choices,
    label_for_cli_model_id,
    load_cli_models_state,
    resolve_cli_model_value,
    save_planner_cli_prefs,
    scan_all_cli_models,
)
from .cli_usage import (
    _format_duration,
    _format_int,
    _format_rate_limits_inline,
    build_usage_summary,
    format_gui_usage_line,
    format_task_usage_report,
)
from .contracts import VALID_STOCK_ASPECT_RATIOS
from .creative_catalogs import (
    AUTO_PRESET_ID,
    format_preset_label,
    get_camera_motion_choices,
    get_subject_motion_choices,
    get_visual_style_choices,
    resolve_camera_motion_spec,
    resolve_visual_style_spec,
)
from .gflow_video import (
    DEFAULT_VIDEO_MODEL,
    DEFAULT_VIDEO_SCALE,
    END_FRAME_MAX_DURATION,
    MODEL_MAX_DURATION,
    MODEL_REF_CAP,
    NO_1080P_VIDEO_MODELS,
    VALID_VIDEO_ASPECTS,
)
from .manager_runtime import redactor
from .queue_planner import (
    IMAGE_TYPE_SPECS,
    VIDEO_CATEGORY_HINTS,
    VIDEO_MODE_SPECS,
    VIDEO_TYPE_SPECS,
    PlannerCancelledError,
    PlannerRunResult,
    PlannerValidationError,
    default_icon_set_aspects,
    find_latest_trends_report,
    list_remixable_queue_files,
    load_remix_source_queue,
    parse_remix_item_indices,
    parse_trends_keywords,
    plan_stock_queue,
    run_manual_trends_research,
    validate_and_save_image_queue,
    validate_and_save_video_queue,
)

IDEA_PLACEHOLDER = (
    "输入你的主题想法（支持中文或英文），例如：春日极简日系抹茶与手工陶瓷杯商业背景，"
    "柔和自然光，左侧留白适合放海报文案…"
)
VIDEO_IDEA_PLACEHOLDER = (
    "输入你的视频创意（支持中文或英文），例如：软陶黏土风格的圆滚滚小狐狸/小柴犬 360° 环绕展示；"
    "或清晨阳光透过橄榄叶洒在奶油微水泥墙面的竖屏留白动态背景…"
)
REMIX_IDEA_PLACEHOLDER = (
    "输入要替换的新主题 / 主体物件（支持中文或英文），例如：把圣诞节全部改成情人节浪漫干花手作；"
    "或：保留同样的美术风格和留白构图，把猫换成不同品种的居家小狗…"
)

REMIX_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("整批 1:1 对应改写（按原条数逐条换主体）", "batch_swap"),
    ("选作风格母版裂变（自由填张数生成新系列）", "style_expand"),
)

IMAGE_TYPE_CHOICES: tuple[tuple[str, str], ...] = (
    ("商业背景图 / 留白场景", "commercial_background"),
    ("无缝平铺图案 / 花纹壁纸", "seamless_pattern"),
    ("独立抠图元素 / 剪贴画贴纸", "isolated_clipart"),
    ("商业主题插画 / 概念视觉", "editorial_illustration"),
    ("高清材质 / 肌理背景", "texture_material"),
    ("产品展示台 / 空镜 Mockup", "mockup_stage"),
    ("贺卡请柬边框 / 装饰画框", "card_frame_border"),
    ("图标集 (4/6/8/9/12格等)", "icon_set"),
    ("自由定制商业图 (不限模板)", "custom_freeform"),
)
ICON_COUNT_PRESETS: tuple[str, ...] = ("4", "6", "8", "9", "12", "16")

VIDEO_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("T2V 文生视频（纯提示词）", "t2v"),
    ("I2V 图生视频（首帧驱动 / 可选尾帧）", "i2v"),
    ("I2V 首尾帧无缝循环（Start=End, ≤10s）", "i2v_loop"),
    ("R2V 参考图/元素生视频（Ingredients）", "r2v"),
)
VIDEO_TYPE_CHOICES: tuple[tuple[str, str], ...] = (
    ("综合商业混搭（自动平衡热销类型）", "mixed_commercial"),
    ("动态商业背景 / 抽象光影留白", "motion_background"),
    ("竖屏社媒留白背景 (Reels / Shorts)", "reels_backdrop"),
    ("慢动作微距 / 美食咖啡与生活 B-Roll", "broll_lifestyle"),
    ("自然光影 / 植物微风与环境氛围", "nature_ambient"),
    ("极简 3D 材质 / 玻璃流体动效", "abstract_3d_loop"),
    ("产品展示台 / 空镜光影 Mockup 视频", "product_stage_motion"),
    ("科技流体 / 抽象数据光脉背景", "tech_data_visual"),
    ("节日季令 / 贺卡动态场景", "seasonal_motion"),
    ("卡通角色 / 动物与品牌吉祥物", "character_mascot"),
    ("单品实体 / 器物环绕特写展示", "hero_object_showcase"),
    ("微缩景观 / 立体场景漫游", "diorama_architecture"),
    ("自由定制视频（按创意脚本）", "custom_freeform"),
)
VIDEO_ASPECT_CHOICES: tuple[tuple[str, str], ...] = (
    ("自动按类型推荐", ""),
    ("横竖混搭 (16:9 + 9:16)", "16:9,9:16"),
    ("16:9 横屏 (商业背景 / B-Roll)", "16:9"),
    ("9:16 竖屏 (Reels / Shorts)", "9:16"),
)
VIDEO_MODEL_CHOICES: tuple[tuple[str, str], ...] = (
    ("omni-1.2-flash (推荐 · 0积分1080p · 5-15s)", "omni-1.2-flash"),
    ("veo-lite (仅4K · 5-8s)", "veo-lite"),
    ("veo-lite-lp (低优先级 · 仅4K · 5-8s)", "veo-lite-lp"),
)
VIDEO_SCALE_CHOICES: tuple[str, ...] = ("1080p", "4k")
VIDEO_DURATION_PRESETS: tuple[str, ...] = ("5", "6", "8", "10", "12", "15")
VIDEO_COUNT_PRESETS: tuple[str, ...] = ("1", "2", "3", "4", "6", "8", "12")
VIDEO_ITEM_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("t2v", "t2v"),
    ("i2v", "i2v"),
    ("i2v_loop (无缝循环)", "i2v_loop"),
    ("r2v (参考图)", "r2v"),
)

ASPECT_CHOICES: tuple[tuple[str, str], ...] = (
    ("自动按类型推荐", ""),
    ("全主流混搭 (16:9/9:16/1:1/4:3/3:4)", "16:9,9:16,1:1,4:3,3:4"),
    ("横竖混搭 (16:9 + 9:16)", "16:9,9:16"),
    ("16:9 横图 (Banner / PPT)", "16:9"),
    ("9:16 竖图 (Reels / 手机壁纸)", "9:16"),
    ("1:1 方形 (图案 / 贴纸 / 图标)", "1:1"),
    ("4:3 横版 (演示 / 贺卡)", "4:3"),
    ("3:4 竖版 (海报 / 请柬 / 小红书)", "3:4"),
    ("3:2 摄影横版 (Vertex/本地)", "3:2"),
    ("2:3 印刷竖版 (Vertex/本地)", "2:3"),
    ("4:5 社媒竖版 (Vertex/本地)", "4:5"),
    ("5:4 展示横版 (Vertex/本地)", "5:4"),
)
COUNT_PRESETS: tuple[str, ...] = ("2", "4", "6", "8", "12", "20", "30", "50")
TRENDS_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("自动（填词查实时 Trends / 留空用最新本地）", "auto"),
    ("仅复用最新本地 Trends", "latest"),
    ("跳过 Trends（纯按我的想法）", "skip"),
)
GEO_CHOICES: tuple[str, ...] = ("US", "GB", "DE", "FR", "NL", "MY", "GLOBAL")
PLANNER_CHOICES: tuple[str, ...] = ("agy", "codex")


def execute_manual_plan(
    *,
    project_root: Path,
    user_idea: str,
    trends_keywords: str,
    trends_mode: str,
    trends_geo: str,
    image_type: str = "commercial_background",
    count: int = 4,
    aspect_ratios: str = "",
    planner: str = "agy",
    planner_model: str | None = None,
    planner_effort: str | None = None,
    enable_web_research: bool = False,
    icons_per_image: int = 4,
    kind: str = "image",
    video_mode: str = "t2v",
    video_type: str = "mixed_commercial",
    video_model: str = DEFAULT_VIDEO_MODEL,
    video_scale: str = DEFAULT_VIDEO_SCALE,
    video_duration: int = 8,
    video_initial_frame: Path | str | None = None,
    video_end_frame: Path | str | None = None,
    video_reference_images: Sequence[Path | str] = (),
    visual_style: str = AUTO_PRESET_ID,
    camera_motion: str = AUTO_PRESET_ID,
    subject_motion: str = AUTO_PRESET_ID,
    remix_from: Path | None = None,
    remix_mode: str = "batch_swap",
    remix_item_indices: str | list[int] | None = None,
    remix_palette_mode: str = "adapt_tone",
    should_stop: Callable[[], bool] | None = None,
    progress: Callable[[str], None] = print,
    trends_runner=run_manual_trends_research,
    planner_runner=plan_stock_queue,
) -> dict[str, Any]:
    """Run optional live Google Trends lookup + AI commercial planning (image or video, fresh or style-locked remix)."""
    norm_kind = str(kind or "image").strip().lower()
    if norm_kind not in {"image", "video"}:
        raise ValueError(f"Unsupported planning kind: {kind!r}")
    clean_idea = user_idea.strip()
    clean_keywords = parse_trends_keywords(trends_keywords) if trends_keywords.strip() else []
    is_remix = remix_from is not None
    if is_remix and not clean_idea:
        raise ValueError("请输入主题或主体替换要求（例如：猫变成狗、圣诞节变成情人节）。")
    if not is_remix and not clean_idea and trends_mode == "skip":
        raise ValueError("请输入主题想法，或开启 Google Trends 调研。")

    if should_stop is not None and should_stop():
        raise PlannerCancelledError("已取消本次调研与出词。")

    trends_paths: list[Path] = []
    trends_warnings: list[str] = []
    trends_note = ""
    use_latest_trends = trends_mode in {"auto", "latest"}
    allow_no_trends = is_remix or bool(clean_idea) or trends_mode == "skip"

    if trends_mode == "auto" and clean_keywords:
        channel_tag = "YouTube 视频" if norm_kind == "video" else "Web"
        progress(f"正在查询 Google Trends ({channel_tag}) 实时词：{', '.join(clean_keywords)} ({trends_geo})…")
        try:
            trends_call_kwargs: dict[str, Any] = {
                "keywords": clean_keywords,
                "geo": trends_geo,
                "progress": progress,
            }
            if norm_kind == "video":
                trends_call_kwargs["kind"] = "video"
            report_path, _summary, warnings = trends_runner(
                project_root,
                **trends_call_kwargs,
            )
            trends_paths.append(report_path)
            trends_warnings.extend(warnings)
            trends_note = f"实时 Google Trends 调研完成：{report_path.name}"
        except Exception as exc:
            trends_warnings.append(f"实时 Trends 查询受限，已自动回退：{exc}")
            latest = find_latest_trends_report(project_root, kind=norm_kind)
            if latest is not None:
                trends_paths.append(latest)
                trends_note = f"实时 Trends 受限，已回退使用本地最新报告：{latest.name}"
            else:
                trends_note = "实时 Trends 受限，已直接基于你的主题想法继续由 AI 调研。"
                use_latest_trends = False
                allow_no_trends = True
    elif trends_mode == "skip":
        use_latest_trends = False
        allow_no_trends = True
        trends_note = (
            "已跳过 Google Trends（纯按旧 JSON 美术风格与替换要求改写）"
            if is_remix
            else "已跳过 Google Trends（纯按手动主题想法规划）"
        )
    else:
        latest = find_latest_trends_report(project_root, kind=norm_kind)
        if latest is not None:
            trends_paths.append(latest)
            trends_note = f"复用本地最新 Trends 报告：{latest.name}"
        elif clean_idea or is_remix:
            use_latest_trends = False
            allow_no_trends = True
            trends_note = "本地暂无 Trends 报告，直接基于你的需求规划"

    if should_stop is not None and should_stop():
        raise PlannerCancelledError("已取消本次调研与出词。")

    web_label = " + 联网补充调研" if enable_web_research else ""
    kind_zh = f"视频({video_mode})" if norm_kind == "video" else "图片"
    model_bits = [b for b in (str(planner_model or "").strip(), f"effort={planner_effort}" if planner_effort and planner_effort != "default" else "") if b]
    engine_desc = f"{planner} ({', '.join(model_bits)})" if model_bits else planner
    if is_remix:
        mode_zh = "整批 1:1 对应改写" if remix_mode == "batch_swap" else f"风格母版裂变 {count} 条"
        progress(f"正在调用 {engine_desc} 按旧 JSON 风格执行{kind_zh}「{mode_zh}」与历史查重{web_label}…")
    else:
        progress(f"正在调用 {engine_desc} 进行{kind_zh}商业调研、历史查重与提示词生成{web_label}…")
    timeout_seconds = 420 if enable_web_research else 300

    planner_kwargs: dict[str, Any] = {
        "project_root": project_root,
        "kind": norm_kind,
        "count": None if (is_remix and remix_mode == "batch_swap") else count,
        "trends_paths": trends_paths,
        "use_latest_trends": use_latest_trends,
        "allow_no_trends": allow_no_trends,
        "aspect_ratios": aspect_ratios or None,
        "planner": planner,
        "user_topic_idea": clean_idea,
        "enable_web_research": enable_web_research,
        "write_output": False,
        "visual_style": visual_style or AUTO_PRESET_ID,
        "timeout_seconds": timeout_seconds,
        "should_stop": should_stop,
        "progress": progress,
    }
    if planner_model and str(planner_model).strip():
        planner_kwargs["planner_model"] = str(planner_model).strip()
    if planner_effort and str(planner_effort).strip() and str(planner_effort).strip().lower() != "default":
        planner_kwargs["planner_effort"] = str(planner_effort).strip().lower()
    if norm_kind == "image":
        planner_kwargs["image_type"] = image_type
        planner_kwargs["icons_per_image"] = icons_per_image
    else:
        planner_kwargs["video_mode"] = video_mode
        planner_kwargs["video_type"] = video_type
        planner_kwargs["video_model"] = video_model
        planner_kwargs["video_scale"] = video_scale
        planner_kwargs["video_duration"] = int(video_duration)
        planner_kwargs["camera_motion"] = camera_motion or AUTO_PRESET_ID
        planner_kwargs["subject_motion"] = subject_motion or AUTO_PRESET_ID
        if video_initial_frame:
            planner_kwargs["video_initial_frame"] = video_initial_frame
        if video_end_frame:
            planner_kwargs["video_end_frame"] = video_end_frame
        if video_reference_images:
            planner_kwargs["video_reference_images"] = list(video_reference_images)

    if is_remix:
        planner_kwargs.update(
            remix_from=remix_from,
            remix_mode=remix_mode,
            remix_item_indices=remix_item_indices,
            remix_instruction=clean_idea,
            remix_palette_mode=remix_palette_mode,
        )

    result: PlannerRunResult = planner_runner(**planner_kwargs)
    return {
        "result": result,
        "trends_note": trends_note,
        "trends_warnings": trends_warnings,
    }


def format_research_summary(
    result: PlannerRunResult,
    *,
    trends_note: str = "",
    trends_warnings: list[str] | None = None,
) -> str:
    """Build a compact, scannable Chinese summary of Trends signals + AI batch strategy."""
    lines: list[str] = []
    web_tag = "已开启联网补充调研" if result.web_research_enabled else "本地离线快速规划"
    refs = ", ".join(result.style_ref_files) if result.style_ref_files else "无（可点击“打开风格参考目录”添加）"
    kind_part = (
        f"视频 ({result.video_mode or 't2v'} · {result.video_type or 'mixed_commercial'})"
        if result.kind == "video"
        else f"图片 ({result.image_type or 'commercial_background'})"
    )
    engine_extra = [
        x
        for x in (
            result.planner_model,
            f"thinking={result.planner_effort}" if result.planner_effort and result.planner_effort != "default" else "",
        )
        if x
    ]
    engine_label = f"{result.planner} ({' · '.join(engine_extra)})" if engine_extra else result.planner
    lines.append(
        f"类型：{kind_part}  |  引擎：{engine_label}（尝试 {result.attempts} 次）  |  {web_tag}  |  "
        f"历史查重：{result.existing_theme_count} 条  |  风格参考：{refs}"
    )
    creative_parts: list[str] = []
    if result.visual_style:
        creative_parts.append(f"视觉风格：{format_preset_label(None, preset_type='visual_style', preset_id=result.visual_style)}")
    if result.camera_motion:
        creative_parts.append(f"运镜方式：{format_preset_label(None, preset_type='camera_motion', preset_id=result.camera_motion)}")
    if result.subject_motion:
        creative_parts.append(f"主体动作：{format_preset_label(None, preset_type='subject_motion', preset_id=result.subject_motion)}")
    if creative_parts:
        lines.append("创意预设：" + "  |  ".join(creative_parts))
    if result.remix_source_file:
        mode_zh = "整批 1:1 对应改写" if result.remix_mode == "batch_swap" else "风格母版裂变"
        pal_zh = "严格锁死原配色" if result.remix_palette_mode == "lock_exact" else "按新主题微调色相（保留原质感）"
        lines.append(f"旧 JSON 风格锁定：{result.remix_source_file}  |  模式：{mode_zh}  |  配色：{pal_zh}")
    usage_text = format_gui_usage_line(result.usage_report)
    if usage_text:
        lines.append(usage_text)
    if trends_note:
        lines.append(f"Trends：{trends_note}")

    summary = result.trends_summary or {}
    radar = summary.get("radar_ranked") or []
    if radar:
        top_radar = []
        for entry in radar[:5]:
            kw = str(entry.get("keyword") or "").strip()
            momentum = entry.get("momentum_pct")
            m_str = f" {momentum:+.0f}%" if isinstance(momentum, (int, float)) else ""
            if kw:
                top_radar.append(f"{kw}({entry.get('latest')}{m_str})")
        if top_radar:
            lines.append("热门趋势词：" + " · ".join(top_radar))

    rising = summary.get("related_rising") or []
    if rising:
        top_rising = [
            f"{row.get('query')} ({row.get('growth')})"
            for row in rising[:5]
            if row.get("query")
        ]
        if top_rising:
            lines.append("飙升相关词：" + " · ".join(top_rising))

    if result.kind == "video":
        batch_notes = str((result.queue or {}).get("notes") or "").strip()
    else:
        batch_notes = str(((result.queue or {}).get("research") or {}).get("batch_notes") or "").strip()
    if batch_notes:
        lines.append(f"AI 批次调研策略：{batch_notes}")

    for warning in (trends_warnings or [])[:2]:
        lines.append(f"提示：{warning}")

    return "\n".join(lines)


def format_asset_research(asset: dict[str, Any]) -> str:
    """Format one image asset's or video clip's structured AI research notes for the preview pane."""
    research = asset.get("research") if isinstance(asset.get("research"), dict) else {}
    lines: list[str] = []
    remixed = research.get("remixed_from") or asset.get("remixed_from")
    if isinstance(remixed, dict) and remixed.get("source_file"):
        src_file = str(remixed.get("source_file"))
        if remixed.get("source_theme"):
            src_id = f" {remixed['source_asset_id']}" if remixed.get("source_asset_id") else ""
            src_idx = f"#{remixed['source_index']}" if remixed.get("source_index") else ""
            lines.append(f"风格改写自：{src_file} ({src_idx}{src_id} · {remixed['source_theme']})")
        else:
            indices = remixed.get("source_indices") or []
            idx_str = f" · 参考条目 #{','.join(str(i) for i in indices)}" if indices else ""
            lines.append(f"风格母版来源：{src_file}{idx_str}")

    if "mode" in asset and ("duration" in asset or "scale" in asset):
        mode_tag = f"{asset.get('mode', 't2v')}{' (无缝循环)' if asset.get('loop') else ''}"
        lines.append(
            f"视频规格：gflow {mode_tag} · {asset.get('model', DEFAULT_VIDEO_MODEL)} · "
            f"{asset.get('aspect_ratio', '16:9')} · {asset.get('duration', 8)}s · {asset.get('scale', DEFAULT_VIDEO_SCALE)}"
        )
        if asset.get("category_hint"):
            lines.append(f"视频类型：{asset['category_hint']}")
        if asset.get("camera_motion"):
            lines.append(f"运镜方式：{format_preset_label(None, preset_type='camera_motion', preset_id=asset['camera_motion'])}")
        if asset.get("subject_motion"):
            lines.append(f"主体动作：{format_preset_label(None, preset_type='subject_motion', preset_id=asset['subject_motion'])}")
        if asset.get("visual_style"):
            lines.append(f"视觉风格：{format_preset_label(None, preset_type='visual_style', preset_id=asset['visual_style'])}")
        if asset.get("trend_signal"):
            lines.append(f"趋势依据：{asset['trend_signal']}")
        if asset.get("buyer_use_case"):
            lines.append(f"买家场景：{asset['buyer_use_case']}")
        if asset.get("initial_frame"):
            lines.append(f"首帧图片：{asset['initial_frame']}")
        if asset.get("end_frame"):
            lines.append(f"尾帧图片：{asset['end_frame']}")
        refs = asset.get("reference_images")
        if isinstance(refs, list) and refs:
            lines.append(f"参考图 ({len(refs)}张)：" + ", ".join(Path(str(r)).name for r in refs))
        return "\n".join(lines)

    pairs = (
        ("视觉风格", format_preset_label(None, preset_type="visual_style", preset_id=research.get("visual_style"))),
        ("买家画像", research.get("buyer_persona")),
        ("使用场景", research.get("buyer_use_case")),
        ("趋势依据", research.get("trend_signal")),
        ("差异化卖点", research.get("differentiation_reason")),
        ("美术与留白", " | ".join(filter(None, (research.get("art_direction"), research.get("copy_space"))))),
    )
    lines.extend(f"{label}：{str(value).strip()}" for label, value in pairs if str(value or "").strip())
    icons = research.get("icons")
    if isinstance(icons, list) and icons:
        grid = f" · {research['icon_grid']}" if research.get("icon_grid") else ""
        lines.append(
            f"包含图标 ({len(icons)}个{grid})："
            + " · ".join(f"{i}. {str(v).strip()}" for i, v in enumerate(icons, start=1) if str(v).strip())
        )
    seeds = research.get("metadata_seed_keywords")
    if isinstance(seeds, list) and seeds:
        lines.append("关键词种子：" + ", ".join(str(s).strip() for s in seeds if str(s).strip()))
    return "\n".join(lines) if lines else "暂无结构化调研说明。"


class PlannerTab:
    """Tab 1 workspace: manual topic idea -> Trends/AI research -> editable preview -> handoff (image or video)."""

    def __init__(
        self,
        parent,
        root: Path,
        *,
        on_queue_ready: Callable[[Path], None],
        on_video_queue_ready: Callable[[Path], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        on_cli_models_updated: Callable[[dict[str, Any]], None] | None = None,
    ):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.on_queue_ready = on_queue_ready
        self.on_video_queue_ready = on_video_queue_ready
        self.on_log = on_log
        self.on_cli_models_updated = on_cli_models_updated
        self.redact = redactor(root)

        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.running = False
        self.scanning_models = False
        self.cancel_event = threading.Event()
        self.draft_kind: str = "image"
        self.draft_queue: dict[str, Any] | None = None
        self.original_assets: list[dict[str, Any]] = []
        self.selected_index: int | None = None
        self.saved_path: Path | None = None
        self.dirty_since_save = False
        self._loading_editor = False
        self._placeholder_active = True
        self.usage_window = None
        self._usage_refresh_cb = None

        self.image_type_map = dict(IMAGE_TYPE_CHOICES)
        self.image_type_reverse_map = {code: label for label, code in IMAGE_TYPE_CHOICES}
        self.aspect_map = dict(ASPECT_CHOICES)
        self.aspect_map["沿用原 JSON 画幅"] = ""
        self.video_mode_map = dict(VIDEO_MODE_CHOICES)
        self.video_mode_reverse_map = {code: label for label, code in VIDEO_MODE_CHOICES}
        self.video_type_map = dict(VIDEO_TYPE_CHOICES)
        self.video_type_reverse_map = {code: label for label, code in VIDEO_TYPE_CHOICES}
        self.video_aspect_map = dict(VIDEO_ASPECT_CHOICES)
        self.video_aspect_map["沿用原 JSON 画幅"] = ""
        self.video_model_map = dict(VIDEO_MODEL_CHOICES)
        self.video_model_reverse_map = {code: label for label, code in VIDEO_MODEL_CHOICES}
        self.video_item_mode_map = dict(VIDEO_ITEM_MODE_CHOICES)
        self.video_item_mode_reverse_map = {code: label for label, code in VIDEO_ITEM_MODE_CHOICES}
        self.trends_mode_map = dict(TRENDS_MODE_CHOICES)
        self.remix_mode_map = dict(REMIX_MODE_CHOICES)

        self.image_style_choices = get_visual_style_choices(root, kind="image")
        self.image_style_map = dict(self.image_style_choices)
        self.image_style_reverse_map = {code: label for label, code in self.image_style_choices}
        self.video_style_choices = get_visual_style_choices(root, kind="video")
        self.video_style_map = dict(self.video_style_choices)
        self.video_style_reverse_map = {code: label for label, code in self.video_style_choices}
        self.camera_motion_choices = get_camera_motion_choices(root)
        self.camera_motion_map = dict(self.camera_motion_choices)
        self.camera_motion_reverse_map = {code: label for label, code in self.camera_motion_choices}
        self.subject_motion_choices = get_subject_motion_choices(root)
        self.subject_motion_map = dict(self.subject_motion_choices)
        self.subject_motion_reverse_map = {code: label for label, code in self.subject_motion_choices}

        self.asset_kind_var = tk.StringVar(value="image")
        self.planning_mode_var = tk.StringVar(value="fresh")
        self.remix_file_choices: dict[str, Path] = {}
        self.remix_file_label = tk.StringVar(value="")
        self.remix_source_path: Path | None = None
        self.remix_source_info: dict[str, Any] | None = None
        self.remix_mode_label = tk.StringVar(value=REMIX_MODE_CHOICES[0][0])
        self.remix_items_var = tk.StringVar(value="全部条目")
        self.lock_palette_var = tk.BooleanVar(value=False)
        self.remix_summary_var = tk.StringVar(value="请选择一份已有队列 JSON 作为美术风格来源")
        self.idea_header_var = tk.StringVar(value="主题想法（支持中文或英文，留空则按 Google Trends 自动选题）")

        self.image_type_label = tk.StringVar(value=IMAGE_TYPE_CHOICES[0][0])
        self.icons_per_image_var = tk.StringVar(value="4")
        self.count_var = tk.StringVar(value="4")
        self.aspect_label = tk.StringVar(value=ASPECT_CHOICES[0][0])
        self.image_visual_style_label = tk.StringVar(value=self.image_style_choices[0][0])
        self.image_style_hint_var = tk.StringVar(value="可从 config/visual_styles.json 自定义扩展（图片与视频共享）")

        self.video_mode_label = tk.StringVar(value=VIDEO_MODE_CHOICES[0][0])
        self.video_type_label = tk.StringVar(value=VIDEO_TYPE_CHOICES[0][0])
        self.video_count_var = tk.StringVar(value="3")
        self.video_aspect_label = tk.StringVar(value=VIDEO_ASPECT_CHOICES[0][0])
        self.video_model_label = tk.StringVar(value=VIDEO_MODEL_CHOICES[0][0])
        self.video_scale_var = tk.StringVar(value=DEFAULT_VIDEO_SCALE)
        self.video_duration_var = tk.StringVar(value="8")
        self.video_camera_motion_label = tk.StringVar(value=self.camera_motion_choices[0][0])
        self.video_subject_motion_label = tk.StringVar(value=self.subject_motion_choices[0][0])
        self.video_visual_style_label = tk.StringVar(value=self.video_style_choices[0][0])
        self.video_initial_frame_var = tk.StringVar(value="")
        self.video_end_frame_var = tk.StringVar(value="")
        self.video_ref_images_list: list[str] = []
        self.video_ref_images_var = tk.StringVar(value="")

        self.cli_models_state = load_cli_models_state(root)
        self.planner_cli_prefs: dict[str, str] = dict(self.cli_models_state["planner_prefs"])
        self._active_planner_engine = "agy"
        self._planner_model_map: dict[str, str] = {}
        self.planner_var = tk.StringVar(value="agy")
        self.planner_model_var = tk.StringVar(value=self.planner_cli_prefs.get("agy_model", DEFAULT_AGY_MODEL))
        self.planner_effort_var = tk.StringVar(value=self.planner_cli_prefs.get("agy_effort", DEFAULT_AGY_EFFORT))
        self.cli_model_scan_var = tk.StringVar(value="")
        self.trends_mode_label = tk.StringVar(value=TRENDS_MODE_CHOICES[0][0])
        self.trends_geo_var = tk.StringVar(value="US")
        self.trends_keywords_var = tk.StringVar(value="")
        self.web_research_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="输入主题想法，点击「开始调研并生成提示词」")
        self.saved_status_var = tk.StringVar(value="未保存（预览确认后再写入 queues/incoming/）")

        self.edit_theme_var = tk.StringVar()
        self.edit_domain_var = tk.StringVar()
        self.edit_aspect_var = tk.StringVar(value="16:9")
        self.edit_palette_var = tk.StringVar()
        self.edit_icon_vars = [tk.StringVar() for _ in range(4)]

        self.edit_video_id_var = tk.StringVar()
        self.edit_video_mode_label = tk.StringVar(value=VIDEO_ITEM_MODE_CHOICES[0][0])
        self.edit_video_hint_var = tk.StringVar(value="motion_background")
        self.edit_video_model_var = tk.StringVar(value=DEFAULT_VIDEO_MODEL)
        self.edit_video_scale_var = tk.StringVar(value=DEFAULT_VIDEO_SCALE)
        self.edit_video_duration_var = tk.StringVar(value="8")
        self.edit_video_init_frame_var = tk.StringVar(value="")
        self.edit_video_end_frame_var = tk.StringVar(value="")
        self.edit_video_refs_var = tk.StringVar(value="")

        self.frame = ttk.Frame(parent, padding=(4, 6, 4, 4))
        self.frame.pack(fill="both", expand=True)

        self._build_input_card()
        self._build_research_card()
        self._build_editor_area()
        self._build_footer()
        self._sync_planner_model_controls(save_previous=False)
        self._sync_aspect_controls()
        self._set_editor_state(enabled=False)
        if self.frame.winfo_exists():
            self.frame.after(100, self._poll)

    def _build_input_card(self):
        tk, ttk = self.tk, self.ttk
        card = ttk.Frame(self.frame, style="Card.TFrame", padding=(14, 9))
        card.pack(fill="x", pady=(0, 6))

        mode_row = ttk.Frame(card, style="Card.TFrame")
        mode_row.pack(fill="x", pady=(0, 6))
        ttk.Label(mode_row, text="素材类型", style="AssetTitle.TLabel").pack(side="left", padx=(0, 6))
        self.kind_image_radio = ttk.Radiobutton(
            mode_row,
            text="图片",
            value="image",
            variable=self.asset_kind_var,
            command=self._on_kind_changed,
            style="Card.TRadiobutton",
        )
        self.kind_image_radio.pack(side="left", padx=(0, 8))
        self.kind_video_radio = ttk.Radiobutton(
            mode_row,
            text="视频 (gflow)",
            value="video",
            variable=self.asset_kind_var,
            command=self._on_kind_changed,
            style="Card.TRadiobutton",
        )
        self.kind_video_radio.pack(side="left", padx=(0, 14))

        ttk.Label(mode_row, text="|", style="Card.TLabel", foreground="#a4b3bd").pack(side="left", padx=(0, 10))
        ttk.Label(mode_row, text="出词模式", style="AssetTitle.TLabel").pack(side="left", padx=(0, 6))
        self.fresh_radio = ttk.Radiobutton(
            mode_row,
            text="新主题调研出词",
            value="fresh",
            variable=self.planning_mode_var,
            command=self._on_mode_changed,
            style="Card.TRadiobutton",
        )
        self.fresh_radio.pack(side="left", padx=(0, 10))
        self.remix_radio = ttk.Radiobutton(
            mode_row,
            text="沿用旧 JSON 风格换主题/主体",
            value="remix",
            variable=self.planning_mode_var,
            command=self._on_mode_changed,
            style="Card.TRadiobutton",
        )
        self.remix_radio.pack(side="left")
        self.style_refs_button = ttk.Button(mode_row, text="打开风格参考目录", command=self._open_style_refs)
        self.style_refs_button.pack(side="right")
        self.cli_usage_button = ttk.Button(mode_row, text="CLI 用量监控", command=self.open_cli_usage_dialog)
        self.cli_usage_button.pack(side="right", padx=(0, 6))

        self.remix_panel = ttk.Frame(card, style="Card.TFrame")
        remix_r1 = ttk.Frame(self.remix_panel, style="Card.TFrame")
        remix_r1.pack(fill="x", pady=(0, 4))
        ttk.Label(remix_r1, text="旧队列 JSON", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.remix_file_picker = ttk.Combobox(
            remix_r1, textvariable=self.remix_file_label, width=48, state="readonly"
        )
        self.remix_file_picker.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.remix_file_picker.bind("<<ComboboxSelected>>", self._on_remix_file_selected)
        self.remix_browse_btn = ttk.Button(remix_r1, text="浏览…", command=self._browse_remix_file)
        self.remix_browse_btn.pack(side="left", padx=(0, 4))
        self.remix_refresh_btn = ttk.Button(remix_r1, text="刷新", command=self._refresh_remix_files)
        self.remix_refresh_btn.pack(side="left")

        remix_r2 = ttk.Frame(self.remix_panel, style="Card.TFrame")
        remix_r2.pack(fill="x", pady=(0, 4))
        ttk.Label(remix_r2, text="改写方式", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.remix_mode_picker = ttk.Combobox(
            remix_r2,
            textvariable=self.remix_mode_label,
            values=tuple(k for k, _ in REMIX_MODE_CHOICES),
            width=33,
            state="readonly",
        )
        self.remix_mode_picker.pack(side="left", padx=(0, 10))
        self.remix_mode_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        ttk.Label(remix_r2, text="参考条目", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.remix_items_picker = ttk.Combobox(
            remix_r2, textvariable=self.remix_items_var, values=("全部条目",), width=26
        )
        self.remix_items_picker.pack(side="left", padx=(0, 10))
        self.remix_items_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())
        self.remix_items_picker.bind("<KeyRelease>", lambda _e: self._sync_aspect_controls())

        self.lock_palette_check = ttk.Checkbutton(
            remix_r2,
            text="严格锁死原配色",
            variable=self.lock_palette_var,
            command=self._sync_aspect_controls,
            style="Card.TCheckbutton",
        )
        self.lock_palette_check.pack(side="left")

        ttk.Label(
            self.remix_panel,
            textvariable=self.remix_summary_var,
            style="Card.TLabel",
            foreground="#2b5572",
            wraplength=920,
        ).pack(anchor="w", pady=(0, 5))

        self.idea_header_row = ttk.Frame(card, style="Card.TFrame")
        self.idea_header_row.pack(fill="x", pady=(0, 3))
        ttk.Label(self.idea_header_row, textvariable=self.idea_header_var, style="AssetTitle.TLabel").pack(side="left")

        idea_box = ttk.Frame(card, style="Card.TFrame")
        idea_box.pack(fill="x", pady=(0, 5))
        self.idea_text = tk.Text(
            idea_box, height=3, wrap="word", font=("Segoe UI", 10),
            background="#f7f9fb", foreground="#6b7a89", relief="solid", borderwidth=1, padx=8, pady=5,
        )
        idea_scroll = ttk.Scrollbar(idea_box, orient="vertical", command=self.idea_text.yview)
        self.idea_text.configure(yscrollcommand=idea_scroll.set)
        idea_scroll.pack(side="right", fill="y")
        self.idea_text.pack(side="left", fill="x", expand=True)
        self.idea_text.insert("1.0", IDEA_PLACEHOLDER)
        self.idea_text.bind("<FocusIn>", self._on_idea_focus_in)
        self.idea_text.bind("<FocusOut>", self._on_idea_focus_out)

        kw_row = ttk.Frame(card, style="Card.TFrame")
        kw_row.pack(fill="x", pady=(0, 5))
        ttk.Label(kw_row, text="Trends 英文调研词（可选，逗号分隔）", style="Card.TLabel").pack(side="left", padx=(0, 8))
        self.trends_kw_entry = ttk.Entry(kw_row, textvariable=self.trends_keywords_var)
        self.trends_kw_entry.pack(side="left", fill="x", expand=True, padx=(0, 12))
        ttk.Label(kw_row, text="地区", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.geo_picker = ttk.Combobox(
            kw_row, textvariable=self.trends_geo_var, values=GEO_CHOICES, width=7, state="readonly"
        )
        self.geo_picker.pack(side="left")

        self.image_controls_frame = ttk.Frame(card, style="Card.TFrame")
        self.image_controls_frame.pack(fill="x", pady=(0, 5))
        row1 = ttk.Frame(self.image_controls_frame, style="Card.TFrame")
        row1.pack(fill="x", pady=(0, 4))
        ttk.Label(row1, text="图片类型", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.type_picker = ttk.Combobox(
            row1, textvariable=self.image_type_label, values=tuple(k for k, _ in IMAGE_TYPE_CHOICES),
            width=23, state="readonly",
        )
        self.type_picker.pack(side="left", padx=(0, 10))
        self.type_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        self.icon_count_frame = ttk.Frame(row1, style="Card.TFrame")
        ttk.Label(self.icon_count_frame, text="每张图标数", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.icon_count_picker = ttk.Combobox(
            self.icon_count_frame, textvariable=self.icons_per_image_var, values=ICON_COUNT_PRESETS, width=4,
        )
        self.icon_count_picker.pack(side="left", padx=(0, 10))
        self.icon_count_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        self.count_label = ttk.Label(row1, text="张数(可手填)", style="Card.TLabel")
        self.count_label.pack(side="left", padx=(0, 5))
        self.count_picker = ttk.Combobox(
            row1, textvariable=self.count_var, values=COUNT_PRESETS,
            width=5,
        )
        self.count_picker.pack(side="left", padx=(0, 10))

        ttk.Label(row1, text="画幅", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.aspect_picker = ttk.Combobox(
            row1, textvariable=self.aspect_label, values=tuple(k for k, _ in ASPECT_CHOICES),
            width=28, state="readonly",
        )
        self.aspect_picker.pack(side="left")

        img_style_row = ttk.Frame(self.image_controls_frame, style="Card.TFrame")
        img_style_row.pack(fill="x")
        ttk.Label(img_style_row, text="视觉风格", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.image_style_picker = ttk.Combobox(
            img_style_row,
            textvariable=self.image_visual_style_label,
            values=tuple(k for k, _ in self.image_style_choices),
            width=36,
            state="readonly",
        )
        self.image_style_picker.pack(side="left", padx=(0, 8))
        self.image_style_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())
        self.open_catalog_btn = ttk.Button(
            img_style_row, text="打开配置库", padding=(6, 1), command=self._open_creative_catalogs
        )
        self.open_catalog_btn.pack(side="left", padx=(0, 4))
        self.reload_catalog_btn = ttk.Button(
            img_style_row, text="重载", padding=(6, 1), command=self._reload_creative_catalogs
        )
        self.reload_catalog_btn.pack(side="left", padx=(0, 8))
        ttk.Label(
            img_style_row,
            textvariable=self.image_style_hint_var,
            style="Card.TLabel",
            foreground="#486073",
        ).pack(side="left", fill="x", expand=True)

        self.video_controls_frame = ttk.Frame(card, style="Card.TFrame")
        v_row1 = ttk.Frame(self.video_controls_frame, style="Card.TFrame")
        v_row1.pack(fill="x", pady=(0, 5))
        ttk.Label(v_row1, text="视频模式", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_mode_picker = ttk.Combobox(
            v_row1,
            textvariable=self.video_mode_label,
            values=tuple(k for k, _ in VIDEO_MODE_CHOICES),
            width=31,
            state="readonly",
        )
        self.video_mode_picker.pack(side="left", padx=(0, 10))
        self.video_mode_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        ttk.Label(v_row1, text="视频类型", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_type_picker = ttk.Combobox(
            v_row1,
            textvariable=self.video_type_label,
            values=tuple(k for k, _ in VIDEO_TYPE_CHOICES),
            width=29,
            state="readonly",
        )
        self.video_type_picker.pack(side="left", padx=(0, 10))
        self.video_type_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        self.video_count_label = ttk.Label(v_row1, text="条数", style="Card.TLabel")
        self.video_count_label.pack(side="left", padx=(0, 4))
        self.video_count_picker = ttk.Combobox(
            v_row1, textvariable=self.video_count_var, values=VIDEO_COUNT_PRESETS, width=4,
        )
        self.video_count_picker.pack(side="left")

        v_row2 = ttk.Frame(self.video_controls_frame, style="Card.TFrame")
        v_row2.pack(fill="x", pady=(0, 5))
        ttk.Label(v_row2, text="视频画幅", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_aspect_picker = ttk.Combobox(
            v_row2,
            textvariable=self.video_aspect_label,
            values=tuple(k for k, _ in VIDEO_ASPECT_CHOICES),
            width=22,
            state="readonly",
        )
        self.video_aspect_picker.pack(side="left", padx=(0, 10))

        ttk.Label(v_row2, text="gflow 模型", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_model_picker = ttk.Combobox(
            v_row2,
            textvariable=self.video_model_label,
            values=tuple(k for k, _ in VIDEO_MODEL_CHOICES),
            width=33,
            state="readonly",
        )
        self.video_model_picker.pack(side="left", padx=(0, 10))
        self.video_model_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        ttk.Label(v_row2, text="分辨率", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_scale_picker = ttk.Combobox(
            v_row2, textvariable=self.video_scale_var, values=VIDEO_SCALE_CHOICES, width=6, state="readonly"
        )
        self.video_scale_picker.pack(side="left", padx=(0, 10))
        self.video_scale_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        ttk.Label(v_row2, text="时长(秒)", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_duration_picker = ttk.Combobox(
            v_row2, textvariable=self.video_duration_var, values=VIDEO_DURATION_PRESETS, width=4,
        )
        self.video_duration_picker.pack(side="left")

        v_row3 = ttk.Frame(self.video_controls_frame, style="Card.TFrame")
        v_row3.pack(fill="x", pady=(0, 5))
        ttk.Label(v_row3, text="运镜方式", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_camera_picker = ttk.Combobox(
            v_row3,
            textvariable=self.video_camera_motion_label,
            values=tuple(k for k, _ in self.camera_motion_choices),
            width=31,
            state="readonly",
        )
        self.video_camera_picker.pack(side="left", padx=(0, 8))
        self.video_camera_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        ttk.Label(v_row3, text="主体动作", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_subject_picker = ttk.Combobox(
            v_row3,
            textvariable=self.video_subject_motion_label,
            values=tuple(k for k, _ in self.subject_motion_choices),
            width=24,
            state="readonly",
        )
        self.video_subject_picker.pack(side="left", padx=(0, 8))
        self.video_subject_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        ttk.Label(v_row3, text="视觉风格", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_style_picker = ttk.Combobox(
            v_row3,
            textvariable=self.video_visual_style_label,
            values=tuple(k for k, _ in self.video_style_choices),
            width=28,
            state="readonly",
        )
        self.video_style_picker.pack(side="left", padx=(0, 6))
        self.video_style_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_aspect_controls())

        self.video_reload_catalog_btn = ttk.Button(
            v_row3, text="重载库", padding=(5, 1), command=self._reload_creative_catalogs
        )
        self.video_reload_catalog_btn.pack(side="left")

        self.video_i2v_media_row = ttk.Frame(self.video_controls_frame, style="Card.TFrame")
        self.video_init_label = ttk.Label(self.video_i2v_media_row, text="默认首帧图(可选)", style="Card.TLabel")
        self.video_init_label.pack(side="left", padx=(0, 5))
        self.video_init_entry = ttk.Entry(self.video_i2v_media_row, textvariable=self.video_initial_frame_var, width=26)
        self.video_init_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.video_init_browse_btn = ttk.Button(
            self.video_i2v_media_row, text="选图…", padding=(6, 2), command=self._browse_default_initial_frame
        )
        self.video_init_browse_btn.pack(side="left", padx=(0, 8))

        self.video_end_frame_box = ttk.Frame(self.video_i2v_media_row, style="Card.TFrame")
        ttk.Label(self.video_end_frame_box, text="尾帧图(可选)", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_end_entry = ttk.Entry(self.video_end_frame_box, textvariable=self.video_end_frame_var, width=22)
        self.video_end_entry.pack(side="left", padx=(0, 4))
        self.video_end_browse_btn = ttk.Button(
            self.video_end_frame_box, text="选图…", padding=(6, 2), command=self._browse_default_end_frame
        )
        self.video_end_browse_btn.pack(side="left", padx=(0, 6))
        self.video_end_frame_box.pack(side="left")

        self.video_i2v_clear_btn = ttk.Button(
            self.video_i2v_media_row, text="清空", padding=(6, 2), command=self._clear_default_i2v_media
        )
        self.video_i2v_clear_btn.pack(side="left")

        self.video_r2v_media_row = ttk.Frame(self.video_controls_frame, style="Card.TFrame")
        ttk.Label(self.video_r2v_media_row, text="默认参考图/元素(可选)", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.video_refs_entry = ttk.Entry(self.video_r2v_media_row, textvariable=self.video_ref_images_var)
        self.video_refs_entry.pack(side="left", fill="x", expand=True, padx=(0, 5))
        self.video_refs_browse_btn = ttk.Button(
            self.video_r2v_media_row, text="多选图片…", padding=(6, 2), command=self._browse_default_ref_images
        )
        self.video_refs_browse_btn.pack(side="left", padx=(0, 4))
        self.video_refs_clear_btn = ttk.Button(
            self.video_r2v_media_row, text="清空", padding=(6, 2), command=self._clear_default_r2v_media
        )
        self.video_refs_clear_btn.pack(side="left")

        self.trends_row = ttk.Frame(card, style="Card.TFrame")
        self.trends_row.pack(fill="x", pady=(0, 6))
        ttk.Label(self.trends_row, text="趋势调研", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.trends_mode_picker = ttk.Combobox(
            self.trends_row, textvariable=self.trends_mode_label, values=tuple(k for k, _ in TRENDS_MODE_CHOICES),
            width=36, state="readonly",
        )
        self.trends_mode_picker.pack(side="left", padx=(0, 16))
        self.web_research_check = ttk.Checkbutton(
            self.trends_row,
            text="允许 AI 联网补充调研 (Web Search，不访问 Adobe Stock)",
            variable=self.web_research_var,
            style="Card.TCheckbutton",
        )
        self.web_research_check.pack(side="left")

        self.cli_row = ttk.Frame(card, style="Card.TFrame")
        self.cli_row.pack(fill="x", pady=(0, 6))
        ttk.Label(self.cli_row, text="AI 引擎", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.planner_picker = ttk.Combobox(
            self.cli_row, textvariable=self.planner_var, values=PLANNER_CHOICES, width=7, state="readonly"
        )
        self.planner_picker.pack(side="left", padx=(0, 10))
        self.planner_picker.bind("<<ComboboxSelected>>", self._on_planner_engine_changed)
        self.video_planner_picker = self.planner_picker

        ttk.Label(self.cli_row, text="CLI 模型", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.planner_model_picker = ttk.Combobox(
            self.cli_row, textvariable=self.planner_model_var, width=29
        )
        self.planner_model_picker.pack(side="left", padx=(0, 10))
        self.planner_model_picker.bind("<<ComboboxSelected>>", self._on_planner_model_changed)
        self.planner_model_picker.bind("<FocusOut>", self._on_planner_model_changed)

        ttk.Label(self.cli_row, text="思考深度", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.planner_effort_picker = ttk.Combobox(
            self.cli_row, textvariable=self.planner_effort_var, width=9, state="readonly"
        )
        self.planner_effort_picker.pack(side="left", padx=(0, 8))
        self.planner_effort_picker.bind("<<ComboboxSelected>>", self._on_planner_effort_changed)

        self.scan_models_btn = ttk.Button(
            self.cli_row, text="扫描更新模型", padding=(7, 1), command=self.start_cli_model_scan
        )
        self.scan_models_btn.pack(side="left", padx=(0, 8))
        ttk.Label(
            self.cli_row,
            textvariable=self.cli_model_scan_var,
            style="Card.TLabel",
            foreground="#194f70",
        ).pack(side="left", fill="x", expand=True)

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.pack(fill="x")
        self.generate_button = ttk.Button(
            actions, text="开始调研并生成提示词", command=self.start_planning, style="Start.TButton"
        )
        self.generate_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(actions, text="停止", command=self.cancel, state="disabled")
        self.stop_button.pack(side="left", padx=(0, 12))
        self.busy_bar = ttk.Progressbar(actions, mode="indeterminate", length=110)
        self.status_label = ttk.Label(actions, textvariable=self.status_var, style="Card.TLabel", wraplength=540)
        self.status_label.pack(side="left", padx=(6, 0))

    def _build_research_card(self):
        tk, ttk = self.tk, self.ttk
        card = ttk.Frame(self.frame, style="Card.TFrame", padding=(12, 7))
        card.pack(fill="x", pady=(0, 6))
        ttk.Label(card, text="调研摘要与历史查重", style="AssetTitle.TLabel").pack(anchor="w", pady=(0, 3))
        box = ttk.Frame(card, style="Card.TFrame")
        box.pack(fill="x")
        self.research_text = tk.Text(
            box, height=4, wrap="word", font=("Segoe UI", 9),
            background="#f5f8fa", foreground="#1f3142", relief="flat", padx=8, pady=5, state="disabled",
        )
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.research_text.yview)
        self.research_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.research_text.pack(side="left", fill="x", expand=True)

    def _build_editor_area(self):
        tk, ttk = self.tk, self.ttk
        pane = ttk.Panedwindow(self.frame, orient="horizontal")
        pane.pack(fill="both", expand=True, pady=(0, 6))

        left = ttk.Frame(pane, style="Card.TFrame", padding=(10, 8))
        pane.add(left, weight=1)
        ttk.Label(left, text="候选提示词列表", style="AssetTitle.TLabel").pack(anchor="w", pady=(0, 4))
        tree_box = ttk.Frame(left, style="Card.TFrame")
        tree_box.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(
            tree_box, show="headings", selectmode="browse", columns=("idx", "theme", "aspect", "score")
        )
        t_scroll = ttk.Scrollbar(tree_box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=t_scroll.set)
        t_scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for col, heading, width, anchor in (
            ("idx", "#", 30, "center"),
            ("theme", "Theme", 190, "w"),
            ("aspect", "画幅/规格", 68, "center"),
            ("score", "分/态", 44, "center"),
        ):
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, minwidth=28, stretch=(col == "theme"), anchor=anchor)
        self.tree.bind("<<TreeviewSelect>>", self._on_select_item)

        left_btns = ttk.Frame(left, style="Card.TFrame")
        left_btns.pack(fill="x", pady=(6, 0))
        self.delete_item_button = ttk.Button(
            left_btns, text="删除选中项", command=self._delete_selected_item, state="disabled"
        )
        self.delete_item_button.pack(side="left", padx=(0, 6))
        self.reset_item_button = ttk.Button(
            left_btns, text="恢复原提示词", command=self._reset_selected_item, state="disabled"
        )
        self.reset_item_button.pack(side="left")

        right = ttk.Frame(pane, style="Card.TFrame", padding=(12, 8))
        pane.add(right, weight=3)
        ttk.Label(right, text="提示词预览与手动微调（修改自动生效）", style="AssetTitle.TLabel").pack(anchor="w", pady=(0, 5))

        self.meta_image_frame = ttk.Frame(right, style="Card.TFrame")
        self.meta_image_frame.pack(fill="x")
        meta1 = ttk.Frame(self.meta_image_frame, style="Card.TFrame")
        meta1.pack(fill="x", pady=(0, 5))
        ttk.Label(meta1, text="Theme", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.theme_entry = ttk.Entry(meta1, textvariable=self.edit_theme_var)
        self.theme_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        ttk.Label(meta1, text="Domain", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.domain_entry = ttk.Entry(meta1, textvariable=self.edit_domain_var, width=18)
        self.domain_entry.pack(side="left", padx=(0, 10))
        ttk.Label(meta1, text="画幅", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.item_aspect_picker = ttk.Combobox(
            meta1, textvariable=self.edit_aspect_var, values=VALID_STOCK_ASPECT_RATIOS, width=6, state="readonly"
        )
        self.item_aspect_picker.pack(side="left")

        meta2 = ttk.Frame(self.meta_image_frame, style="Card.TFrame")
        meta2.pack(fill="x", pady=(0, 5))
        ttk.Label(meta2, text="Palette", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.palette_entry = ttk.Entry(meta2, textvariable=self.edit_palette_var)
        self.palette_entry.pack(side="left", fill="x", expand=True)

        self.meta_video_frame = ttk.Frame(right, style="Card.TFrame")
        vmeta1 = ttk.Frame(self.meta_video_frame, style="Card.TFrame")
        vmeta1.pack(fill="x", pady=(0, 5))
        ttk.Label(vmeta1, text="ID", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_id_entry = ttk.Entry(vmeta1, textvariable=self.edit_video_id_var, width=11)
        self.video_id_entry.pack(side="left", padx=(0, 8))
        ttk.Label(vmeta1, text="Theme", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_theme_entry = ttk.Entry(vmeta1, textvariable=self.edit_theme_var)
        self.video_theme_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Label(vmeta1, text="画幅", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_aspect_picker = ttk.Combobox(
            vmeta1, textvariable=self.edit_aspect_var, values=VALID_VIDEO_ASPECTS, width=5, state="readonly"
        )
        self.video_item_aspect_picker.pack(side="left")

        vmeta2 = ttk.Frame(self.meta_video_frame, style="Card.TFrame")
        vmeta2.pack(fill="x", pady=(0, 5))
        ttk.Label(vmeta2, text="模式", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_mode_picker = ttk.Combobox(
            vmeta2,
            textvariable=self.edit_video_mode_label,
            values=tuple(k for k, _ in VIDEO_ITEM_MODE_CHOICES),
            width=16,
            state="readonly",
        )
        self.video_item_mode_picker.pack(side="left", padx=(0, 8))
        self.video_item_mode_picker.bind("<<ComboboxSelected>>", lambda _e: self._sync_video_item_media_rows())

        ttk.Label(vmeta2, text="类型", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_hint_picker = ttk.Combobox(
            vmeta2, textvariable=self.edit_video_hint_var, values=VIDEO_CATEGORY_HINTS, width=18, state="readonly"
        )
        self.video_item_hint_picker.pack(side="left", padx=(0, 8))

        ttk.Label(vmeta2, text="模型", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_model_picker = ttk.Combobox(
            vmeta2,
            textvariable=self.edit_video_model_var,
            values=("omni-1.2-flash", "veo-lite", "veo-lite-lp"),
            width=13,
            state="readonly",
        )
        self.video_item_model_picker.pack(side="left", padx=(0, 8))

        ttk.Label(vmeta2, text="分辨率", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_scale_picker = ttk.Combobox(
            vmeta2, textvariable=self.edit_video_scale_var, values=VIDEO_SCALE_CHOICES, width=6, state="readonly"
        )
        self.video_item_scale_picker.pack(side="left", padx=(0, 8))

        ttk.Label(vmeta2, text="秒", style="Card.TLabel").pack(side="left", padx=(0, 3))
        self.video_item_dur_picker = ttk.Combobox(
            vmeta2, textvariable=self.edit_video_duration_var, values=VIDEO_DURATION_PRESETS, width=3,
        )
        self.video_item_dur_picker.pack(side="left")

        self.video_item_i2v_row = ttk.Frame(self.meta_video_frame, style="Card.TFrame")
        ttk.Label(self.video_item_i2v_row, text="首帧图", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_init_entry = ttk.Entry(self.video_item_i2v_row, textvariable=self.edit_video_init_frame_var, width=22)
        self.video_item_init_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.video_item_init_btn = ttk.Button(
            self.video_item_i2v_row, text="选图…", padding=(5, 1), command=self._browse_item_initial_frame
        )
        self.video_item_init_btn.pack(side="left", padx=(0, 6))
        self.video_item_end_box = ttk.Frame(self.video_item_i2v_row, style="Card.TFrame")
        ttk.Label(self.video_item_end_box, text="尾帧", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_end_entry = ttk.Entry(self.video_item_end_box, textvariable=self.edit_video_end_frame_var, width=18)
        self.video_item_end_entry.pack(side="left", padx=(0, 4))
        self.video_item_end_btn = ttk.Button(
            self.video_item_end_box, text="选图…", padding=(5, 1), command=self._browse_item_end_frame
        )
        self.video_item_end_btn.pack(side="left")
        self.video_item_end_box.pack(side="left")

        self.video_item_r2v_row = ttk.Frame(self.meta_video_frame, style="Card.TFrame")
        ttk.Label(self.video_item_r2v_row, text="参考图", style="Card.TLabel").pack(side="left", padx=(0, 4))
        self.video_item_refs_entry = ttk.Entry(self.video_item_r2v_row, textvariable=self.edit_video_refs_var)
        self.video_item_refs_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.video_item_refs_btn = ttk.Button(
            self.video_item_r2v_row, text="多选…", padding=(5, 1), command=self._browse_item_ref_images
        )
        self.video_item_refs_btn.pack(side="left")

        self.item_research_label = ttk.Label(right, text="AI 商业调研依据", style="Card.TLabel")
        self.item_research_label.pack(anchor="w", pady=(0, 2))
        item_res_box = ttk.Frame(right, style="Card.TFrame")
        item_res_box.pack(fill="x", pady=(0, 5))
        self.item_research_text = tk.Text(
            item_res_box, height=3, wrap="word", font=("Segoe UI", 9),
            background="#f5f8fa", foreground="#2b3d4f", relief="flat", padx=8, pady=4, state="disabled",
        )
        ir_scroll = ttk.Scrollbar(item_res_box, orient="vertical", command=self.item_research_text.yview)
        self.item_research_text.configure(yscrollcommand=ir_scroll.set)
        ir_scroll.pack(side="right", fill="y")
        self.item_research_text.pack(side="left", fill="x", expand=True)

        self.bg_editor_frame = ttk.Frame(right, style="Card.TFrame")
        self.bg_editor_frame.pack(fill="both", expand=True)
        ttk.Label(self.bg_editor_frame, text="Image Prompt（英文生图提示词）", style="Card.TLabel").pack(anchor="w")
        prompt_box = ttk.Frame(self.bg_editor_frame, style="Card.TFrame")
        prompt_box.pack(fill="both", expand=True, pady=(2, 5))
        self.prompt_text = tk.Text(
            prompt_box, height=6, wrap="word", font=("Consolas", 10),
            background="#ffffff", foreground="#162230", relief="solid", borderwidth=1, padx=8, pady=6,
        )
        p_scroll = ttk.Scrollbar(prompt_box, orient="vertical", command=self.prompt_text.yview)
        self.prompt_text.configure(yscrollcommand=p_scroll.set)
        p_scroll.pack(side="right", fill="y")
        self.prompt_text.pack(side="left", fill="both", expand=True)

        ttk.Label(self.bg_editor_frame, text="Negative Prompt（反向提示词）", style="Card.TLabel").pack(anchor="w")
        self.neg_prompt_text = tk.Text(
            self.bg_editor_frame, height=2, wrap="word", font=("Consolas", 9),
            background="#ffffff", foreground="#162230", relief="solid", borderwidth=1, padx=8, pady=4,
        )
        self.neg_prompt_text.pack(fill="x", pady=(2, 0))

        self.icon_editor_frame = ttk.Frame(right, style="Card.TFrame")
        self.icon_entries = []
        for idx, var in enumerate(self.edit_icon_vars, start=1):
            row = ttk.Frame(self.icon_editor_frame, style="Card.TFrame")
            row.pack(fill="x", pady=(0, 6))
            ttk.Label(row, text=f"Icon {idx}", style="Card.TLabel", width=8).pack(side="left")
            entry = ttk.Entry(row, textvariable=var)
            entry.pack(side="left", fill="x", expand=True)
            self.icon_entries.append(entry)
        ttk.Label(
            self.icon_editor_frame,
            text="说明：4格图标集在生图阶段会自动套用 config/prompts/image_prompt_v1.txt 模板，并按上方所选画幅自动适配 2×2 或 1×4 排布。",
            style="Card.TLabel", wraplength=540,
        ).pack(anchor="w", pady=(6, 0))

        self.video_editor_frame = ttk.Frame(right, style="Card.TFrame")
        ttk.Label(self.video_editor_frame, text="Video Prompt（英文 gflow 视频提示词）", style="Card.TLabel").pack(anchor="w")
        vprompt_box = ttk.Frame(self.video_editor_frame, style="Card.TFrame")
        vprompt_box.pack(fill="both", expand=True, pady=(2, 4))
        self.video_prompt_text = tk.Text(
            vprompt_box, height=7, wrap="word", font=("Consolas", 10),
            background="#ffffff", foreground="#162230", relief="solid", borderwidth=1, padx=8, pady=6,
        )
        vp_scroll = ttk.Scrollbar(vprompt_box, orient="vertical", command=self.video_prompt_text.yview)
        self.video_prompt_text.configure(yscrollcommand=vp_scroll.set)
        vp_scroll.pack(side="right", fill="y")
        self.video_prompt_text.pack(side="left", fill="both", expand=True)
        ttk.Label(
            self.video_editor_frame,
            text="提示：保存后会写入 queues/video/（不污染 Git）。如选择 i2v / r2v 模式，可在此处或切换到「批量视频生成」Tab 后逐条绑定首帧/参考图。",
            style="Card.TLabel", foreground="#486073", wraplength=580,
        ).pack(anchor="w")

        for var in (
            self.edit_theme_var, self.edit_domain_var, self.edit_aspect_var, self.edit_palette_var,
            *self.edit_icon_vars,
            self.edit_video_id_var, self.edit_video_mode_label, self.edit_video_hint_var,
            self.edit_video_model_var, self.edit_video_scale_var, self.edit_video_duration_var,
            self.edit_video_init_frame_var, self.edit_video_end_frame_var, self.edit_video_refs_var,
        ):
            var.trace_add("write", lambda *_args: self._mark_dirty())
        self.prompt_text.bind("<KeyRelease>", lambda _e: self._mark_dirty())
        self.neg_prompt_text.bind("<KeyRelease>", lambda _e: self._mark_dirty())
        self.video_prompt_text.bind("<KeyRelease>", lambda _e: self._mark_dirty())

    def _build_footer(self):
        ttk = self.ttk
        footer = ttk.Frame(self.frame)
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.saved_status_var).pack(side="left")
        self.save_and_run_button = ttk.Button(
            footer, text="保存并去生成 →", command=self._save_and_handoff, style="Start.TButton", state="disabled"
        )
        self.save_and_run_button.pack(side="right")
        self.save_only_button = ttk.Button(
            footer, text="仅保存队列 JSON", command=self._save_only, state="disabled"
        )
        self.save_only_button.pack(side="right", padx=(0, 8))

    def _is_video_kind(self) -> bool:
        return self.asset_kind_var.get() == "video"

    def _current_placeholder(self) -> str:
        if self.planning_mode_var.get() == "remix":
            return REMIX_IDEA_PLACEHOLDER
        return VIDEO_IDEA_PLACEHOLDER if self._is_video_kind() else IDEA_PLACEHOLDER

    def _refresh_placeholder_text(self):
        if not self._placeholder_active:
            return
        prev_state = str(self.idea_text.cget("state"))
        if prev_state == "disabled":
            self.idea_text.configure(state="normal")
        self.idea_text.delete("1.0", "end")
        self.idea_text.insert("1.0", self._current_placeholder())
        self.idea_text.configure(foreground="#6b7a89")
        if prev_state == "disabled":
            self.idea_text.configure(state="disabled")

    def _on_idea_focus_in(self, _event=None):
        if self._placeholder_active:
            self.idea_text.delete("1.0", "end")
            self.idea_text.configure(foreground="#162230")
            self._placeholder_active = False

    def _on_idea_focus_out(self, _event=None):
        if not self.idea_text.get("1.0", "end").strip():
            self.idea_text.delete("1.0", "end")
            self.idea_text.insert("1.0", self._current_placeholder())
            self.idea_text.configure(foreground="#6b7a89")
            self._placeholder_active = True

    def _on_kind_changed(self):
        is_video = self._is_video_kind()
        if is_video:
            img_style = self.image_style_map.get(self.image_visual_style_label.get(), AUTO_PRESET_ID)
            if img_style in self.video_style_reverse_map:
                self.video_visual_style_label.set(self.video_style_reverse_map[img_style])
            if self.image_controls_frame.winfo_ismapped():
                self.image_controls_frame.pack_forget()
            if not self.video_controls_frame.winfo_ismapped():
                self.video_controls_frame.pack(fill="x", pady=(0, 5), before=self.trends_row)
            if not self.draft_queue:
                self.saved_status_var.set("未保存（预览确认后再写入 queues/video/）")
        else:
            vid_style = self.video_style_map.get(self.video_visual_style_label.get(), AUTO_PRESET_ID)
            if vid_style in self.image_style_reverse_map:
                self.image_visual_style_label.set(self.image_style_reverse_map[vid_style])
            if self.video_controls_frame.winfo_ismapped():
                self.video_controls_frame.pack_forget()
            if not self.image_controls_frame.winfo_ismapped():
                self.image_controls_frame.pack(fill="x", pady=(0, 5), before=self.trends_row)
            if not self.draft_queue:
                self.saved_status_var.set("未保存（预览确认后再写入 queues/incoming/）")

        if self.planning_mode_var.get() == "remix":
            self.remix_source_path = None
            self.remix_source_info = None
            self.remix_file_label.set("")
            self._refresh_remix_files()
        else:
            self.idea_header_var.set(
                "视频创意想法（支持中文或英文，留空则按 YouTube/Web Trends 自动选题）"
                if is_video
                else "主题想法（支持中文或英文，留空则按 Google Trends 自动选题）"
            )
        self._refresh_placeholder_text()
        self._sync_aspect_controls()

    def _on_mode_changed(self):
        is_remix = self.planning_mode_var.get() == "remix"
        is_video = self._is_video_kind()
        if is_remix:
            if not self.remix_panel.winfo_ismapped():
                self.remix_panel.pack(fill="x", before=self.idea_header_row)
            self.idea_header_var.set(
                "主题 / 主体替换要求（支持中文或英文，例如：猫变成狗；圣诞节变成情人节；咖啡馆改法式花店）"
            )
            self.generate_button.configure(text="按旧风格生成新提示词")
            if self.trends_mode_label.get() == TRENDS_MODE_CHOICES[0][0] and not self.trends_keywords_var.get().strip():
                self.trends_mode_label.set(TRENDS_MODE_CHOICES[2][0])
            self._refresh_remix_files()
        else:
            if self.remix_panel.winfo_ismapped():
                self.remix_panel.pack_forget()
            self.idea_header_var.set(
                "视频创意想法（支持中文或英文，留空则按 YouTube/Web Trends 自动选题）"
                if is_video
                else "主题想法（支持中文或英文，留空则按 Google Trends 自动选题）"
            )
            self.generate_button.configure(text="开始调研并生成提示词")
            if self.trends_mode_label.get() == TRENDS_MODE_CHOICES[2][0]:
                self.trends_mode_label.set(TRENDS_MODE_CHOICES[0][0])
        self._refresh_placeholder_text()
        self._sync_aspect_controls()

    def _refresh_remix_files(self):
        target_kind = "video" if self._is_video_kind() else "image"
        files = list_remixable_queue_files(self.root, kind=target_kind)
        mapping: dict[str, Path] = {}
        for path in files:
            try:
                rel = path.relative_to(self.root / "queues").as_posix()
            except ValueError:
                rel = path.name
            mapping[rel] = path
        if self.remix_source_path is not None and self.remix_source_path.is_file():
            if self.remix_source_path not in mapping.values():
                mapping[self.remix_source_path.name] = self.remix_source_path
        self.remix_file_choices = mapping
        labels = tuple(mapping.keys())
        self.remix_file_picker.configure(values=labels)
        if not labels:
            self.remix_file_label.set("")
            self.remix_source_path = None
            self.remix_source_info = None
            folder_hint = "queues/video/" if target_kind == "video" else "queues/incoming/"
            self.remix_summary_var.set(f"未在 {folder_hint} 找到旧队列 JSON，可点击「浏览…」选择文件。")
            return
        current = self.remix_file_label.get()
        chosen = current if current in mapping else labels[0]
        self.remix_file_label.set(chosen)
        self._load_remix_file(mapping[chosen])

    def _on_remix_file_selected(self, _event=None):
        chosen = self.remix_file_label.get()
        path = self.remix_file_choices.get(chosen)
        if path is not None:
            self._load_remix_file(path)

    def _browse_remix_file(self):
        from tkinter import filedialog

        sub = "video" if self._is_video_kind() else "incoming"
        init_dir = self.root / "queues" / sub
        if not init_dir.is_dir():
            init_dir = self.root
        selected = filedialog.askopenfilename(
            title="选择作为风格来源的旧队列 JSON",
            initialdir=str(init_dir),
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not selected:
            return
        path = Path(selected)
        try:
            label = path.relative_to(self.root / "queues").as_posix()
        except ValueError:
            label = path.name
        self.remix_file_choices[label] = path
        self.remix_file_picker.configure(values=tuple(self.remix_file_choices.keys()))
        self.remix_file_label.set(label)
        self._load_remix_file(path)

    def _load_remix_file(self, path: Path):
        expected_kind = "video" if self._is_video_kind() else "image"
        try:
            info = load_remix_source_queue(path)
        except Exception as exc:
            self.remix_source_path = None
            self.remix_source_info = None
            self.remix_summary_var.set(f"无法读取该 JSON：{exc}")
            self.remix_items_picker.configure(values=("全部条目",))
            self.remix_items_var.set("全部条目")
            return
        if info["kind"] != expected_kind:
            self.remix_source_path = None
            self.remix_source_info = None
            other_zh = "视频" if info["kind"] == "video" else "图片"
            self.remix_summary_var.set(f"该文件是{other_zh}队列 JSON，请先在顶部将「素材类型」切换到「{other_zh}」。")
            return
        self.remix_source_path = path
        self.remix_source_info = info
        self.remix_summary_var.set(f"已加载：{info['style_summary']}")
        item_choices = ["全部条目"]
        for item in info["items"]:
            aid = f"{item['asset_id']} · " if item.get("asset_id") else ""
            theme = item["theme"] if len(item["theme"]) <= 38 else item["theme"][:35].rstrip() + "…"
            item_choices.append(f"#{item['index']} · {aid}{theme}")
        self.remix_items_picker.configure(values=tuple(item_choices))
        self.remix_items_var.set("全部条目")

        if expected_kind == "image":
            det_type = info.get("detected_image_type") or "commercial_background"
            if det_type in self.image_type_reverse_map:
                self.image_type_label.set(self.image_type_reverse_map[det_type])
            if det_type == "icon_set":
                self.icons_per_image_var.set(str(info.get("detected_icons_per_image") or 4))
            self.image_visual_style_label.set(self.image_style_choices[0][0])
            self.aspect_label.set("沿用原 JSON 画幅")
        else:
            det_vmode = info.get("detected_video_mode") or "t2v"
            if det_vmode in self.video_mode_reverse_map:
                self.video_mode_label.set(self.video_mode_reverse_map[det_vmode])
            det_vtype = info.get("detected_video_type") or "mixed_commercial"
            if det_vtype in self.video_type_reverse_map:
                self.video_type_label.set(self.video_type_reverse_map[det_vtype])
            det_model = info.get("detected_video_model") or DEFAULT_VIDEO_MODEL
            if det_model in self.video_model_reverse_map:
                self.video_model_label.set(self.video_model_reverse_map[det_model])
            if info.get("detected_video_scale") in VIDEO_SCALE_CHOICES:
                self.video_scale_var.set(info["detected_video_scale"])
            if info.get("detected_video_duration"):
                self.video_duration_var.set(str(info["detected_video_duration"]))
            self.video_camera_motion_label.set(self.camera_motion_choices[0][0])
            self.video_subject_motion_label.set(self.subject_motion_choices[0][0])
            self.video_visual_style_label.set(self.video_style_choices[0][0])
            self.video_aspect_label.set("沿用原 JSON 画幅")
        self._sync_aspect_controls()

    def _pick_image_file(self, title: str) -> str:
        from tkinter import filedialog

        init_dir = self.root / "output"
        if not init_dir.is_dir():
            init_dir = self.root
        selected = filedialog.askopenfilename(
            title=title,
            initialdir=str(init_dir),
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        if not selected:
            return ""
        p = Path(selected)
        try:
            return p.resolve().relative_to(self.root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()

    def _pick_multiple_image_files(self, title: str) -> list[str]:
        from tkinter import filedialog

        init_dir = self.root / "output"
        if not init_dir.is_dir():
            init_dir = self.root
        selected = filedialog.askopenfilenames(
            title=title,
            initialdir=str(init_dir),
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")],
        )
        out: list[str] = []
        for item in selected or ():
            p = Path(item)
            try:
                out.append(p.resolve().relative_to(self.root.resolve()).as_posix())
            except ValueError:
                out.append(p.as_posix())
        return out

    def _browse_default_initial_frame(self):
        chosen = self._pick_image_file("选择默认首帧图片 (I2V initial_frame)")
        if chosen:
            self.video_initial_frame_var.set(chosen)

    def _browse_default_end_frame(self):
        chosen = self._pick_image_file("选择默认尾帧图片 (I2V end_frame，可选)")
        if chosen:
            self.video_end_frame_var.set(chosen)
            self._sync_aspect_controls()

    def _clear_default_i2v_media(self):
        self.video_initial_frame_var.set("")
        self.video_end_frame_var.set("")
        self._sync_aspect_controls()

    def _browse_default_ref_images(self):
        chosen = self._pick_multiple_image_files("选择参考图/元素图片 (R2V Ingredients，可多选)")
        if chosen:
            self.video_ref_images_list = chosen
            self.video_ref_images_var.set("; ".join(chosen))

    def _clear_default_r2v_media(self):
        self.video_ref_images_list = []
        self.video_ref_images_var.set("")

    def _browse_item_initial_frame(self):
        chosen = self._pick_image_file("为当前视频条目选择首帧图片")
        if chosen:
            self.edit_video_init_frame_var.set(chosen)

    def _browse_item_end_frame(self):
        chosen = self._pick_image_file("为当前视频条目选择尾帧图片（可选）")
        if chosen:
            self.edit_video_end_frame_var.set(chosen)

    def _browse_item_ref_images(self):
        chosen = self._pick_multiple_image_files("为当前视频条目选择参考图（可多选）")
        if chosen:
            self.edit_video_refs_var.set("; ".join(chosen))

    def get_user_idea(self) -> str:
        if self._placeholder_active:
            return ""
        return self.idea_text.get("1.0", "end").strip()

    def _open_style_refs(self):
        sub = "video" if self._is_video_kind() else "image"
        folder = self.root / "work_io" / "style_refs" / sub
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as exc:
            self.status_var.set(f"无法打开风格参考目录：{exc}")

    def _open_creative_catalogs(self):
        folder = self.root / "config"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as exc:
            self.status_var.set(f"无法打开配置目录：{exc}")

    def _reload_creative_catalogs(self):
        try:
            img_choices = get_visual_style_choices(self.root, kind="image")
            vid_choices = get_visual_style_choices(self.root, kind="video")
            cam_choices = get_camera_motion_choices(self.root)
            subj_choices = get_subject_motion_choices(self.root)
        except Exception as exc:
            self.status_var.set(f"重载风格/运镜库失败：{exc}")
            return

        cur_img_style = self.image_style_map.get(self.image_visual_style_label.get(), AUTO_PRESET_ID)
        cur_vid_style = self.video_style_map.get(self.video_visual_style_label.get(), AUTO_PRESET_ID)
        cur_cam = self.camera_motion_map.get(self.video_camera_motion_label.get(), AUTO_PRESET_ID)
        cur_subj = self.subject_motion_map.get(self.video_subject_motion_label.get(), AUTO_PRESET_ID)

        self.image_style_choices = img_choices
        self.image_style_map = dict(img_choices)
        self.image_style_reverse_map = {code: label for label, code in img_choices}
        self.video_style_choices = vid_choices
        self.video_style_map = dict(vid_choices)
        self.video_style_reverse_map = {code: label for label, code in vid_choices}
        self.camera_motion_choices = cam_choices
        self.camera_motion_map = dict(cam_choices)
        self.camera_motion_reverse_map = {code: label for label, code in cam_choices}
        self.subject_motion_choices = subj_choices
        self.subject_motion_map = dict(subj_choices)
        self.subject_motion_reverse_map = {code: label for label, code in subj_choices}

        self.image_style_picker.configure(values=tuple(k for k, _ in img_choices))
        self.video_style_picker.configure(values=tuple(k for k, _ in vid_choices))
        self.video_camera_picker.configure(values=tuple(k for k, _ in cam_choices))
        self.video_subject_picker.configure(values=tuple(k for k, _ in subj_choices))

        self.image_visual_style_label.set(self.image_style_reverse_map.get(cur_img_style, img_choices[0][0]))
        self.video_visual_style_label.set(self.video_style_reverse_map.get(cur_vid_style, vid_choices[0][0]))
        self.video_camera_motion_label.set(self.camera_motion_reverse_map.get(cur_cam, cam_choices[0][0]))
        self.video_subject_motion_label.set(self.subject_motion_reverse_map.get(cur_subj, subj_choices[0][0]))
        self.status_var.set(
            f"已重新加载配置库：{len(cam_choices) - 2} 种运镜 · {len(subj_choices) - 1} 种主体动作 · {len(img_choices) - 2} 种视觉风格。"
        )

    def _open_usage_dir(self):
        folder = self.root / "output" / "usage"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as exc:
            self.status_var.set(f"无法打开用量台账目录：{exc}")

    def _current_planner_model_id(self) -> str:
        return resolve_cli_model_value(self.planner_model_var.get(), self._planner_model_map)

    def _persist_planner_cli_prefs(self):
        eng = self._active_planner_engine or (self.planner_var.get() or "agy")
        self.planner_cli_prefs[f"{eng}_model"] = self._current_planner_model_id()
        self.planner_cli_prefs[f"{eng}_effort"] = (self.planner_effort_var.get() or "default").strip().lower()
        try:
            self.planner_cli_prefs = save_planner_cli_prefs(self.root, self.planner_cli_prefs)
        except OSError:
            pass

    def _sync_planner_model_controls(self, *, save_previous: bool = False):
        if save_previous and self._active_planner_engine:
            self.planner_cli_prefs[f"{self._active_planner_engine}_model"] = self._current_planner_model_id()
            self.planner_cli_prefs[f"{self._active_planner_engine}_effort"] = (
                self.planner_effort_var.get() or "default"
            ).strip().lower()
        eng = (self.planner_var.get() or "agy").strip().lower()
        self._active_planner_engine = eng
        target_model = self.planner_cli_prefs.get(
            f"{eng}_model", DEFAULT_AGY_MODEL if eng == "agy" else ""
        )
        target_effort = self.planner_cli_prefs.get(
            f"{eng}_effort", DEFAULT_AGY_EFFORT if eng == "agy" else "default"
        )
        choices = get_cli_model_choices(self.cli_models_state, eng, include_default=True, extra_model=target_model)
        self._planner_model_map = dict(choices)
        self.planner_model_picker.configure(values=tuple(label for label, _ in choices))
        self.planner_model_var.set(label_for_cli_model_id(choices, target_model))

        efforts = get_cli_effort_choices(self.cli_models_state, eng, target_model)
        self.planner_effort_picker.configure(values=efforts)
        if target_effort in efforts:
            self.planner_effort_var.set(target_effort)
        else:
            self.planner_effort_var.set(DEFAULT_AGY_EFFORT if (eng == "agy" and DEFAULT_AGY_EFFORT in efforts) else "default")

        tools = self.cli_models_state.get("tools") or {}
        a_info = tools.get("agy") or {}
        c_info = tools.get("codex") or {}
        a_cnt = len(a_info.get("models") or ())
        c_cnt = len(c_info.get("models") or ())
        new_total = len(a_info.get("new_ids") or ()) + len(c_info.get("new_ids") or ())
        if new_total > 0:
            self.cli_model_scan_var.set(f"AGY {a_cnt} · Codex {c_cnt} · 🆕 {new_total} 新模型")
        elif self.cli_models_state.get("scanned_at"):
            self.cli_model_scan_var.set(f"AGY {a_cnt} · Codex {c_cnt}（已扫描）")
        else:
            self.cli_model_scan_var.set(f"AGY {a_cnt} · Codex {c_cnt}")

    def _on_planner_engine_changed(self, _event=None):
        self._sync_planner_model_controls(save_previous=True)
        self._persist_planner_cli_prefs()

    def _on_planner_model_changed(self, _event=None):
        eng = (self.planner_var.get() or "agy").strip().lower()
        model_id = self._current_planner_model_id()
        efforts = get_cli_effort_choices(self.cli_models_state, eng, model_id)
        self.planner_effort_picker.configure(values=efforts)
        if self.planner_effort_var.get() not in efforts:
            self.planner_effort_var.set(DEFAULT_AGY_EFFORT if (eng == "agy" and DEFAULT_AGY_EFFORT in efforts) else "default")
        self._persist_planner_cli_prefs()

    def _on_planner_effort_changed(self, _event=None):
        self._persist_planner_cli_prefs()

    def apply_cli_models_state(self, state: dict[str, Any], *, summary_text: str = ""):
        self.cli_models_state = state
        if isinstance(state.get("planner_prefs"), dict):
            self.planner_cli_prefs.update(state["planner_prefs"])
        self._sync_planner_model_controls(save_previous=False)
        if summary_text:
            self.cli_model_scan_var.set(summary_text if len(summary_text) <= 52 else summary_text[:49] + "…")

    def start_cli_model_scan(self):
        if self.running or self.scanning_models:
            return
        self.scanning_models = True
        self.scan_models_btn.state(["disabled"])
        self.cli_model_scan_var.set("正在扫描 codex / agy 模型…")
        self.status_var.set("正在扫描本机 codex CLI 与 agy CLI 的可用模型…")

        def _worker():
            try:
                res = scan_all_cli_models(self.root)
            except Exception as exc:
                self.events.put({"cli_models_scan_error": self.redact(exc)})
            else:
                self.events.put({"cli_models_scanned": res})

        threading.Thread(target=_worker, daemon=True).start()

    def open_cli_usage_dialog(self):
        tk, ttk = self.tk, self.ttk
        if self.usage_window is not None and self.usage_window.winfo_exists():
            self.usage_window.lift()
            if callable(self._usage_refresh_cb):
                self._usage_refresh_cb()
            return

        dialog = self.usage_window = tk.Toplevel(self.frame.winfo_toplevel())
        dialog.title("CLI 用量监控 · agy & codex")
        dialog.geometry("1060x620")
        dialog.minsize(840, 480)
        dialog.transient(self.frame.winfo_toplevel())
        dialog.bind("<Escape>", lambda _e: dialog.destroy())

        panel = ttk.Frame(dialog, padding=12)
        panel.pack(fill="both", expand=True)

        include_machine_var = tk.BooleanVar(value=True)
        tool_filter_var = tk.StringVar(value="全部 CLI")
        meta_var = tk.StringVar(value="正在加载用量数据…")
        alert_var = tk.StringVar(value="")

        top_bar = ttk.Frame(panel)
        top_bar.pack(fill="x", pady=(0, 8))
        ttk.Checkbutton(
            top_bar,
            text="合并扫描本机全部 agy / codex 会话日志（自动按 session_id 去重）",
            variable=include_machine_var,
        ).pack(side="left", padx=(0, 12))
        ttk.Label(top_bar, text="筛选").pack(side="left", padx=(0, 4))
        filter_box = ttk.Combobox(
            top_bar,
            textvariable=tool_filter_var,
            values=("全部 CLI", "仅 agy", "仅 codex"),
            width=10,
            state="readonly",
        )
        filter_box.pack(side="left", padx=(0, 10))
        ttk.Button(top_bar, text="打开台账目录", command=self._open_usage_dir).pack(side="right")
        refresh_btn = ttk.Button(top_bar, text="刷新")
        refresh_btn.pack(side="right", padx=(0, 6))

        ttk.Label(panel, textvariable=meta_var, wraplength=1000).pack(anchor="w", pady=(0, 4))
        alert_label = ttk.Label(panel, textvariable=alert_var, foreground="#a33232", wraplength=1000)
        alert_label.pack(anchor="w", pady=(0, 6))

        ttk.Label(panel, text="分周期汇总（今日 / 近 7 天 / 近 30 天 / 全部累计）", style="AssetTitle.TLabel").pack(anchor="w", pady=(0, 4))
        sum_cols = (
            ("period", "周期", 92, "w"),
            ("tool", "CLI", 72, "center"),
            ("calls", "调用(成/败)", 90, "e"),
            ("turns", "轮次", 55, "e"),
            ("input", "Input", 96, "e"),
            ("cached", "Cached", 96, "e"),
            ("output", "Output", 86, "e"),
            ("think", "Thinking", 86, "e"),
            ("total", "Total Tokens", 110, "e"),
            ("dur", "耗时", 74, "e"),
        )
        sum_box = ttk.Frame(panel)
        sum_box.pack(fill="x", pady=(0, 10))
        sum_tree = ttk.Treeview(
            sum_box, show="headings", columns=[c[0] for c in sum_cols], height=9, selectmode="none"
        )
        sum_scroll = ttk.Scrollbar(sum_box, orient="vertical", command=sum_tree.yview)
        sum_tree.configure(yscrollcommand=sum_scroll.set)
        sum_scroll.pack(side="right", fill="y")
        sum_tree.pack(side="left", fill="x", expand=True)
        for col_id, heading, width, anchor in sum_cols:
            sum_tree.heading(col_id, text=heading)
            sum_tree.column(col_id, width=width, minwidth=48, stretch=(col_id == "total"), anchor=anchor)

        ttk.Label(panel, text="最近任务明细（最新 50 条）", style="AssetTitle.TLabel").pack(anchor="w", pady=(0, 4))
        task_cols = (
            ("time", "时间", 136, "w"),
            ("tool", "CLI", 56, "center"),
            ("source", "来源", 84, "center"),
            ("task", "任务 / 类型", 220, "w"),
            ("model", "模型", 115, "w"),
            ("calls", "调用", 48, "e"),
            ("total", "Total Tokens", 104, "e"),
            ("dur", "耗时", 68, "e"),
            ("status", "状态", 84, "center"),
        )
        task_box = ttk.Frame(panel)
        task_box.pack(fill="both", expand=True)
        task_tree = ttk.Treeview(
            task_box, show="headings", columns=[c[0] for c in task_cols], selectmode="browse"
        )
        task_scroll = ttk.Scrollbar(task_box, orient="vertical", command=task_tree.yview)
        task_tree.configure(yscrollcommand=task_scroll.set)
        task_scroll.pack(side="right", fill="y")
        task_tree.pack(side="left", fill="both", expand=True)
        for col_id, heading, width, anchor in task_cols:
            task_tree.heading(col_id, text=heading)
            task_tree.column(col_id, width=width, minwidth=44, stretch=(col_id == "task"), anchor=anchor)

        source_zh = {
            "project_ledger": "本项目",
            "machine_codex_sessions": "本机 Codex",
            "machine_agy_cli_transcript": "本机 agy",
            "machine_agy_app_transcript": "AGY App",
        }

        def _refresh():
            if not dialog.winfo_exists():
                return
            scope = "all" if include_machine_var.get() else "project"
            filt = {"仅 agy": "agy", "仅 codex": "codex"}.get(tool_filter_var.get())
            summary = build_usage_summary(self.root, scope=scope, tool_filter=filt, recent_limit=50)

            meta_parts = [
                f"更新时间：{summary['generated_at']}",
                f"本项目记录：{summary['project_record_count']} 条",
            ]
            if scope == "all":
                meta_parts.append(
                    f"本机补充会话：{summary['machine_record_count']} 条"
                    f"（已去重 {summary['machine_scan'].get('deduped_sessions', 0)} 条）"
                )
            rl_str = _format_rate_limits_inline(summary.get("codex_rate_limits"))
            if rl_str:
                meta_parts.append(f"Codex 本地限额：{rl_str}")
            meta_var.set("  |  ".join(meta_parts))

            warns = summary.get("warnings") or []
            if warns:
                alert_label.configure(foreground="#a33232")
                alert_var.set("  ·  ".join(warns))
            elif (summary.get("limits") or {}).get("configured"):
                lim = summary["limits"]
                alert_label.configure(foreground="#21634d")
                alert_var.set(
                    f"阈值监控正常：agy 日/周上限 {_format_int(lim['agy']['daily_tokens'])}/{_format_int(lim['agy']['weekly_tokens'])} · "
                    f"codex 日/周上限 {_format_int(lim['codex']['daily_tokens'])}/{_format_int(lim['codex']['weekly_tokens'])}"
                )
            else:
                alert_label.configure(foreground="#536879")
                alert_var.set(
                    "提示：可在 .env 设置 AGY_DAILY_TOKEN_LIMIT / CODEX_DAILY_TOKEN_LIMIT，或写入 work_io/cli_usage_limits.json 开启超额提醒。"
                )

            for iid in sum_tree.get_children():
                sum_tree.delete(iid)
            for p_label, p_key in (("今日", "today"), ("近 7 天", "last_7d"), ("近 30 天", "last_30d"), ("全部累计", "all_time")):
                group = summary[p_key]
                for tool_key, t_label in (("agy", "agy"), ("codex", "codex"), ("combined", "合计")):
                    if filt and tool_key != filt:
                        continue
                    b = group[tool_key]
                    sum_tree.insert(
                        "",
                        "end",
                        values=(
                            p_label,
                            t_label,
                            f"{b['calls']} ({b['succeeded_calls']}/{b['failed_calls']})",
                            b["num_turns"],
                            _format_int(b["input_tokens"]),
                            _format_int(b["cached_tokens"]),
                            _format_int(b["output_tokens"]),
                            _format_int(b["thinking_tokens"]),
                            _format_int(b["total_tokens"]),
                            _format_duration(b["duration_seconds"]),
                        ),
                    )

            for iid in task_tree.get_children():
                task_tree.delete(iid)
            for row in summary.get("recent_tasks") or []:
                ts_short = str(row.get("timestamp") or "")[:19].replace("T", " ")
                label = row.get("task_label") or row.get("task_type") or row.get("task_id")
                task_tree.insert(
                    "",
                    "end",
                    values=(
                        ts_short,
                        row["tool"],
                        source_zh.get(row.get("source", ""), row.get("source", "")),
                        label,
                        row.get("model", "default"),
                        row["calls"],
                        _format_int(row["total_tokens"]),
                        _format_duration(row["duration_seconds"]),
                        row.get("status", ""),
                    ),
                )

        self._usage_refresh_cb = _refresh
        refresh_btn.configure(command=_refresh)
        include_machine_var.trace_add("write", lambda *_args: _refresh())
        filter_box.bind("<<ComboboxSelected>>", lambda _e: _refresh())
        _refresh()

    def _sync_aspect_controls(self):
        is_remix = self.planning_mode_var.get() == "remix"
        is_video = self._is_video_kind()
        remix_mode = self.remix_mode_map.get(self.remix_mode_label.get(), "batch_swap")
        lock_batch_count = is_remix and remix_mode == "batch_swap"

        if is_video:
            first_aspect = "沿用原 JSON 画幅" if is_remix else VIDEO_ASPECT_CHOICES[0][0]
            v_choices = (first_aspect, *(k for k, _ in VIDEO_ASPECT_CHOICES[1:]))
            self.video_aspect_picker.configure(values=v_choices)
            if self.video_aspect_label.get() not in v_choices:
                self.video_aspect_label.set(v_choices[0])

            vmode = self.video_mode_map.get(self.video_mode_label.get(), "t2v")
            vtype = self.video_type_map.get(self.video_type_label.get(), "mixed_commercial")
            vmodel = self.video_model_map.get(self.video_model_label.get(), DEFAULT_VIDEO_MODEL)
            if vmodel in NO_1080P_VIDEO_MODELS and self.video_scale_var.get() == "1080p":
                self.video_scale_var.set("4k")

            max_dur = MODEL_MAX_DURATION.get(vmodel, 15)
            if vmode == "i2v_loop" or (vmode == "i2v" and self.video_end_frame_var.get().strip()):
                max_dur = min(max_dur, END_FRAME_MAX_DURATION)
            dur_choices = tuple(str(s) for s in (5, 6, 8, 10, 12, 15) if s <= max_dur)
            self.video_duration_picker.configure(values=dur_choices)
            try:
                cur_dur = int(self.video_duration_var.get().strip())
                if cur_dur > max_dur:
                    self.video_duration_var.set(str(max_dur))
            except ValueError:
                pass

            if vmode in ("i2v", "i2v_loop"):
                if self.video_r2v_media_row.winfo_ismapped():
                    self.video_r2v_media_row.pack_forget()
                if not self.video_i2v_media_row.winfo_ismapped():
                    self.video_i2v_media_row.pack(fill="x", pady=(0, 4))
                if vmode == "i2v_loop":
                    self.video_init_label.configure(text="循环首尾帧图(可选)")
                    if self.video_end_frame_box.winfo_ismapped():
                        self.video_end_frame_box.pack_forget()
                else:
                    self.video_init_label.configure(text="默认首帧图(可选)")
                    if not self.video_end_frame_box.winfo_ismapped():
                        self.video_end_frame_box.pack(side="left", before=self.video_i2v_clear_btn)
            elif vmode == "r2v":
                if self.video_i2v_media_row.winfo_ismapped():
                    self.video_i2v_media_row.pack_forget()
                if not self.video_r2v_media_row.winfo_ismapped():
                    self.video_r2v_media_row.pack(fill="x", pady=(0, 4))
            else:
                if self.video_i2v_media_row.winfo_ismapped():
                    self.video_i2v_media_row.pack_forget()
                if self.video_r2v_media_row.winfo_ismapped():
                    self.video_r2v_media_row.pack_forget()

            if lock_batch_count:
                self.video_count_label.configure(text="条数(1:1)")
                if self.remix_source_info is not None:
                    try:
                        selected_idxs = parse_remix_item_indices(
                            self.remix_items_var.get(), self.remix_source_info["item_count"]
                        )
                        self.video_count_var.set(str(len(selected_idxs)))
                    except ValueError:
                        pass
            else:
                self.video_count_label.configure(text="条数")

            if not self.running:
                self.video_aspect_picker.state(["!disabled"])
                self.video_count_picker.state(["disabled"] if lock_batch_count else ["!disabled"])
                if not self.draft_queue:
                    rec = "/".join(VIDEO_TYPE_SPECS.get(vtype, {}).get("default_aspects", ("16:9", "9:16")))
                    extra = ""
                    if vmode == "i2v":
                        extra = " · I2V 需首帧图（可先出词再在预览区或视频 Tab 绑定）"
                    elif vmode == "i2v_loop":
                        extra = " · 无缝循环 (Start=End，最长 10s)"
                    elif vmode == "r2v":
                        cap = MODEL_REF_CAP.get(vmodel, 3)
                        extra = f" · R2V 支持最多 {cap} 张参考图（可先出词再绑定）"
                    cam_id = self.camera_motion_map.get(self.video_camera_motion_label.get(), AUTO_PRESET_ID)
                    cam_spec = resolve_camera_motion_spec(self.root, cam_id)
                    if vmode == "i2v_loop" and cam_spec and cam_spec.get("loop_safe") is False:
                        extra += " · ⚠ 当前运镜偏单向位移，无缝循环推荐选固定/360°环绕/旋转台/俯拍旋转"
                    self.status_var.set(f"视频规划 (gflow {vmodel} · {self.video_scale_var.get()} · 推荐比例 {rec}){extra}")
            return

        first_aspect = "沿用原 JSON 画幅" if is_remix else ASPECT_CHOICES[0][0]
        choices = (first_aspect, *(k for k, _ in ASPECT_CHOICES[1:]))
        self.aspect_picker.configure(values=choices)
        if self.aspect_label.get() not in choices:
            self.aspect_label.set(choices[0])

        image_type = self.image_type_map.get(self.image_type_label.get(), "commercial_background")
        if image_type == "icon_set":
            if not self.icon_count_frame.winfo_ismapped():
                self.icon_count_frame.pack(side="left", before=self.count_label)
            try:
                n_icons = max(2, int(self.icons_per_image_var.get().strip()))
            except ValueError:
                n_icons = 4
            rec = "/".join(default_icon_set_aspects(n_icons))
            hint_extra = f"（当前每张 {n_icons} 个图标，自动匹配网格排布）"
        else:
            if self.icon_count_frame.winfo_ismapped():
                self.icon_count_frame.pack_forget()
            rec = "/".join(IMAGE_TYPE_SPECS.get(image_type, {}).get("default_aspects", ("16:9", "9:16")))
            hint_extra = ""

        if lock_batch_count:
            self.count_label.configure(text="张数(1:1)")
            if self.remix_source_info is not None:
                try:
                    selected_idxs = parse_remix_item_indices(
                        self.remix_items_var.get(), self.remix_source_info["item_count"]
                    )
                    self.count_var.set(str(len(selected_idxs)))
                except ValueError:
                    pass
        else:
            self.count_label.configure(text="张数(可手填)")

        img_style_id = self.image_style_map.get(self.image_visual_style_label.get(), AUTO_PRESET_ID)
        if img_style_id == AUTO_PRESET_ID:
            self.image_style_hint_var.set("自动按主题选画风（可在 config/visual_styles.json 自由扩展）")
        elif img_style_id == "mix_variety":
            self.image_style_hint_var.set("同批每条自动混搭不同热销视觉风格（避免单一审美）")
        else:
            st_spec = resolve_visual_style_spec(self.root, img_style_id)
            hint_en = str((st_spec or {}).get("lighting_and_palette_hint") or (st_spec or {}).get("label_en") or "")
            if len(hint_en) > 74:
                hint_en = hint_en[:71].rstrip() + "…"
            self.image_style_hint_var.set(hint_en)

        if not self.running:
            self.aspect_picker.state(["!disabled"])
            self.icon_count_picker.state(["!disabled"])
            self.count_picker.state(["disabled"] if lock_batch_count else ["!disabled"])
            if not self.draft_queue:
                if is_remix:
                    pal_hint = "严格锁死原配色" if self.lock_palette_var.get() else "按新主题微调色相、保留原质感"
                    mode_hint = "整批 1:1 对应改写" if lock_batch_count else "风格母版裂变（张数不设上限）"
                    self.status_var.set(f"风格改写模式：{mode_hint} · 配色：{pal_hint}")
                else:
                    self.status_var.set(f"当前类型默认推荐比例：{rec}{hint_extra}，画幅与张数均可自由调整")

    def _set_controls_running(self, running: bool):
        self.running = running
        state = ["disabled"] if running else ["!disabled"]
        self.generate_button.state(state)
        self.stop_button.state(["!disabled"] if running else ["disabled"])
        for widget in (
            self.kind_image_radio, self.kind_video_radio,
            self.fresh_radio, self.remix_radio,
            self.remix_file_picker, self.remix_browse_btn, self.remix_refresh_btn,
            self.remix_mode_picker, self.remix_items_picker, self.lock_palette_check,
            self.trends_kw_entry, self.geo_picker, self.type_picker, self.icon_count_picker,
            self.count_picker, self.planner_picker, self.planner_model_picker,
            self.planner_effort_picker, self.scan_models_btn, self.trends_mode_picker, self.web_research_check,
            self.image_style_picker, self.open_catalog_btn, self.reload_catalog_btn,
            self.video_mode_picker, self.video_type_picker, self.video_count_picker,
            self.video_aspect_picker, self.video_model_picker,
            self.video_scale_picker, self.video_duration_picker,
            self.video_camera_picker, self.video_subject_picker, self.video_style_picker,
            self.video_reload_catalog_btn,
            self.video_init_entry, self.video_init_browse_btn,
            self.video_end_entry, self.video_end_browse_btn, self.video_i2v_clear_btn,
            self.video_refs_entry, self.video_refs_browse_btn, self.video_refs_clear_btn,
        ):
            widget.state(state)
        self.idea_text.configure(state="disabled" if running else "normal")
        if running:
            self.aspect_picker.state(["disabled"])
            self.busy_bar.pack(side="left", before=self.status_label, padx=(0, 8))
            self.busy_bar.start(12)
        else:
            self.busy_bar.stop()
            self.busy_bar.pack_forget()
            self._sync_aspect_controls()

    def _set_readonly_text(self, widget, content: str):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def _draft_items(self) -> list[dict[str, Any]]:
        if not self.draft_queue:
            return []
        key = "videos" if self.draft_kind == "video" else "assets"
        items = self.draft_queue.get(key)
        return items if isinstance(items, list) else []

    def _sync_video_item_media_rows(self):
        vmode = self.video_item_mode_map.get(self.edit_video_mode_label.get(), "t2v")
        if vmode in ("i2v", "i2v_loop"):
            if self.video_item_r2v_row.winfo_ismapped():
                self.video_item_r2v_row.pack_forget()
            if not self.video_item_i2v_row.winfo_ismapped():
                self.video_item_i2v_row.pack(fill="x", pady=(0, 4))
            if vmode == "i2v_loop":
                if self.video_item_end_box.winfo_ismapped():
                    self.video_item_end_box.pack_forget()
            elif not self.video_item_end_box.winfo_ismapped():
                self.video_item_end_box.pack(side="left")
        elif vmode == "r2v":
            if self.video_item_i2v_row.winfo_ismapped():
                self.video_item_i2v_row.pack_forget()
            if not self.video_item_r2v_row.winfo_ismapped():
                self.video_item_r2v_row.pack(fill="x", pady=(0, 4))
        else:
            if self.video_item_i2v_row.winfo_ismapped():
                self.video_item_i2v_row.pack_forget()
            if self.video_item_r2v_row.winfo_ismapped():
                self.video_item_r2v_row.pack_forget()
        self._mark_dirty()

    def _set_editor_state(self, *, enabled: bool):
        state = ["!disabled"] if enabled else ["disabled"]
        for widget in (
            self.theme_entry, self.domain_entry, self.palette_entry, *self.icon_entries,
            self.video_id_entry, self.video_theme_entry, self.video_item_aspect_picker,
            self.video_item_mode_picker, self.video_item_hint_picker, self.video_item_model_picker,
            self.video_item_scale_picker, self.video_item_dur_picker,
            self.video_item_init_entry, self.video_item_init_btn,
            self.video_item_end_entry, self.video_item_end_btn,
            self.video_item_refs_entry, self.video_item_refs_btn,
        ):
            widget.state(state)
        self.item_aspect_picker.state(state)
        text_state = "normal" if enabled else "disabled"
        self.prompt_text.configure(state=text_state)
        self.neg_prompt_text.configure(state=text_state)
        self.video_prompt_text.configure(state=text_state)
        has_items = bool(self._draft_items())
        self.delete_item_button.state(["!disabled"] if enabled and has_items else ["disabled"])
        self.reset_item_button.state(["!disabled"] if enabled and has_items else ["disabled"])
        self.save_only_button.state(["!disabled"] if has_items else ["disabled"])
        self.save_and_run_button.state(["!disabled"] if has_items else ["disabled"])

    def _video_row_summary(self, clip: dict[str, Any]) -> tuple[str, str]:
        mode = str(clip.get("mode") or "t2v").strip().lower()
        loop = bool(clip.get("loop", False))
        mode_tag = "i2v↻" if (mode == "i2v" and loop) else mode
        spec = f"{mode_tag} {clip.get('aspect_ratio') or '16:9'} {clip.get('duration') or 8}s"
        if mode == "i2v" and not str(clip.get("initial_frame") or "").strip():
            state = "缺首帧"
        elif mode == "r2v" and not (clip.get("reference_images") or []):
            state = "缺参考"
        else:
            state = "OK"
        return spec, state

    def _mark_dirty(self):
        if self._loading_editor or self.draft_queue is None:
            return
        self.dirty_since_save = True
        if self.saved_path is not None:
            self.saved_status_var.set("提示词已修改（尚未重新保存）")
        if self.selected_index is not None and self.tree.exists(str(self.selected_index)):
            self.tree.set(str(self.selected_index), "theme", self.edit_theme_var.get().strip())
            if self.draft_kind == "video":
                vmode = self.video_item_mode_map.get(self.edit_video_mode_label.get(), "t2v")
                mode_tag = "i2v↻" if vmode == "i2v_loop" else vmode
                dur = self.edit_video_duration_var.get().strip() or "8"
                self.tree.set(
                    str(self.selected_index),
                    "aspect",
                    f"{mode_tag} {self.edit_aspect_var.get().strip() or '16:9'} {dur}s",
                )
                if vmode in ("i2v", "i2v_loop") and not self.edit_video_init_frame_var.get().strip():
                    badge = "缺首帧"
                elif vmode == "r2v" and not self.edit_video_refs_var.get().strip():
                    badge = "缺参考"
                else:
                    badge = "OK"
                self.tree.set(str(self.selected_index), "score", badge)
            else:
                self.tree.set(str(self.selected_index), "aspect", self.edit_aspect_var.get().strip())

    def _commit_current_edits(self):
        if self.draft_queue is None or self.selected_index is None:
            return
        items = self._draft_items()
        if not 0 <= self.selected_index < len(items):
            return
        item = items[self.selected_index]
        if self.draft_kind == "video":
            item["asset_id"] = self.edit_video_id_var.get().strip() or item.get("asset_id") or ""
            item["theme"] = self.edit_theme_var.get().strip()
            item["aspect_ratio"] = self.edit_aspect_var.get().strip() or "16:9"
            vmode = self.video_item_mode_map.get(self.edit_video_mode_label.get(), "t2v")
            if vmode == "i2v_loop":
                item["mode"] = "i2v"
                item["loop"] = True
            else:
                item["mode"] = vmode
                item["loop"] = False
            item["category_hint"] = self.edit_video_hint_var.get().strip() or "motion_background"
            item["model"] = self.edit_video_model_var.get().strip() or DEFAULT_VIDEO_MODEL
            item["scale"] = self.edit_video_scale_var.get().strip().lower() or DEFAULT_VIDEO_SCALE
            try:
                item["duration"] = int(self.edit_video_duration_var.get().strip())
            except ValueError:
                pass
            item["prompt"] = self.video_prompt_text.get("1.0", "end").strip()
            if item["mode"] == "i2v":
                init_p = self.edit_video_init_frame_var.get().strip()
                end_p = "" if item["loop"] else self.edit_video_end_frame_var.get().strip()
                if init_p:
                    item["initial_frame"] = init_p
                else:
                    item.pop("initial_frame", None)
                if end_p:
                    item["end_frame"] = end_p
                else:
                    item.pop("end_frame", None)
                item.pop("reference_images", None)
            elif item["mode"] == "r2v":
                raw_refs = [p.strip() for p in self.edit_video_refs_var.get().replace("\n", ";").split(";") if p.strip()]
                if raw_refs:
                    item["reference_images"] = raw_refs
                else:
                    item.pop("reference_images", None)
                item.pop("initial_frame", None)
                item.pop("end_frame", None)
            else:
                item.pop("initial_frame", None)
                item.pop("end_frame", None)
                item.pop("reference_images", None)
            return

        item["theme"] = self.edit_theme_var.get().strip()
        item["domain"] = self.edit_domain_var.get().strip()
        item["palette"] = self.edit_palette_var.get().strip()
        if self._is_bg_asset(item):
            item["aspect_ratio"] = self.edit_aspect_var.get().strip() or "16:9"
            item["prompt"] = self.prompt_text.get("1.0", "end").strip()
            item["negative_prompt"] = self.neg_prompt_text.get("1.0", "end").strip()
        else:
            for idx, var in enumerate(self.edit_icon_vars, start=1):
                item[f"icon_{idx}"] = var.get().strip()
            ratio = self.edit_aspect_var.get().strip() or "1:1"
            if ratio == "1:1":
                item.pop("aspect_ratio", None)
            else:
                item["aspect_ratio"] = ratio

    @staticmethod
    def _is_bg_asset(asset: dict[str, Any]) -> bool:
        return str(asset.get("asset_type") or "").strip().lower() == "commercial_background" or "prompt" in asset

    def _load_draft(self, queue_data: dict[str, Any], *, kind: str | None = None):
        detected_kind = kind or ("video" if isinstance(queue_data.get("videos"), list) else "image")
        self.draft_kind = detected_kind
        self.draft_queue = deepcopy(queue_data)
        self.original_assets = deepcopy(self._draft_items())
        self.selected_index = None
        self.saved_path = None
        self.dirty_since_save = True
        if detected_kind == "video":
            self.save_only_button.configure(text="仅保存视频队列 JSON")
            self.save_and_run_button.configure(text="保存并去视频生成 →")
            self.saved_status_var.set("未保存（可先预览/微调视频提示词及首帧/参考图，满意后写入 queues/video/）")
        else:
            self.save_only_button.configure(text="仅保存队列 JSON")
            self.save_and_run_button.configure(text="保存并去生图 →")
            self.saved_status_var.set("未保存（可先预览/修改每条提示词，满意后保存并去生图）")
        self._refresh_tree(select_idx=0 if self.original_assets else None)

    def _refresh_tree(self, *, select_idx: int | None = None):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        items = self._draft_items()
        for idx, item in enumerate(items):
            if self.draft_kind == "video":
                spec, badge = self._video_row_summary(item)
                self.tree.insert("", "end", iid=str(idx), values=(idx + 1, item.get("theme", ""), spec, badge))
            else:
                aspect = item.get("aspect_ratio") or "1:1"
                score = item.get("topic_score", "")
                self.tree.insert("", "end", iid=str(idx), values=(idx + 1, item.get("theme", ""), aspect, score))
        if select_idx is not None and 0 <= select_idx < len(items):
            self.tree.selection_set(str(select_idx))
            self.tree.focus(str(select_idx))
            self._populate_editor(select_idx)
        else:
            self.selected_index = None
            self._clear_editor()

    def _clear_editor(self):
        self._loading_editor = True
        try:
            self.edit_theme_var.set("")
            self.edit_domain_var.set("")
            self.edit_palette_var.set("")
            self.edit_aspect_var.set("16:9")
            for var in self.edit_icon_vars:
                var.set("")
            self.edit_video_id_var.set("")
            self.edit_video_mode_label.set(VIDEO_ITEM_MODE_CHOICES[0][0])
            self.edit_video_hint_var.set("motion_background")
            self.edit_video_model_var.set(DEFAULT_VIDEO_MODEL)
            self.edit_video_scale_var.set(DEFAULT_VIDEO_SCALE)
            self.edit_video_duration_var.set("8")
            self.edit_video_init_frame_var.set("")
            self.edit_video_end_frame_var.set("")
            self.edit_video_refs_var.set("")
            self._set_readonly_text(self.item_research_text, "")
            for widget in (self.prompt_text, self.neg_prompt_text, self.video_prompt_text):
                widget.configure(state="normal")
                widget.delete("1.0", "end")
        finally:
            self._loading_editor = False
        self._set_editor_state(enabled=False)

    def _populate_editor(self, idx: int):
        items = self._draft_items()
        if not 0 <= idx < len(items):
            self._clear_editor()
            return
        self.selected_index = idx
        item = items[idx]
        self._loading_editor = True
        try:
            self._set_readonly_text(self.item_research_text, format_asset_research(item))
            if self.draft_kind == "video":
                if self.meta_image_frame.winfo_ismapped():
                    self.meta_image_frame.pack_forget()
                if not self.meta_video_frame.winfo_ismapped():
                    self.meta_video_frame.pack(fill="x", before=self.item_research_label)
                self.bg_editor_frame.pack_forget()
                self.icon_editor_frame.pack_forget()
                self.video_editor_frame.pack(fill="both", expand=True)

                self.edit_video_id_var.set(str(item.get("asset_id") or ""))
                self.edit_theme_var.set(str(item.get("theme") or ""))
                self.edit_aspect_var.set(str(item.get("aspect_ratio") or "16:9"))
                raw_mode = str(item.get("mode") or "t2v").strip().lower()
                mode_key = "i2v_loop" if (raw_mode == "i2v" and item.get("loop")) else raw_mode
                self.edit_video_mode_label.set(
                    self.video_item_mode_reverse_map.get(mode_key, VIDEO_ITEM_MODE_CHOICES[0][0])
                )
                hint = str(item.get("category_hint") or "motion_background").strip()
                self.edit_video_hint_var.set(hint if hint in VIDEO_CATEGORY_HINTS else "motion_background")
                self.edit_video_model_var.set(str(item.get("model") or DEFAULT_VIDEO_MODEL))
                self.edit_video_scale_var.set(str(item.get("scale") or DEFAULT_VIDEO_SCALE).lower())
                self.edit_video_duration_var.set(str(item.get("duration") or 8))
                self.edit_video_init_frame_var.set(str(item.get("initial_frame") or ""))
                self.edit_video_end_frame_var.set(str(item.get("end_frame") or ""))
                refs = item.get("reference_images") or []
                self.edit_video_refs_var.set("; ".join(str(r) for r in refs) if isinstance(refs, list) else str(refs))
                self.video_prompt_text.configure(state="normal")
                self.video_prompt_text.delete("1.0", "end")
                self.video_prompt_text.insert("1.0", str(item.get("prompt") or ""))
            else:
                if self.meta_video_frame.winfo_ismapped():
                    self.meta_video_frame.pack_forget()
                if not self.meta_image_frame.winfo_ismapped():
                    self.meta_image_frame.pack(fill="x", before=self.item_research_label)
                self.video_editor_frame.pack_forget()

                is_bg = self._is_bg_asset(item)
                self.edit_theme_var.set(str(item.get("theme") or ""))
                self.edit_domain_var.set(str(item.get("domain") or ""))
                self.edit_palette_var.set(str(item.get("palette") or ""))

                if is_bg:
                    self.icon_editor_frame.pack_forget()
                    self.bg_editor_frame.pack(fill="both", expand=True)
                    self.item_aspect_picker.configure(values=VALID_STOCK_ASPECT_RATIOS)
                    self.edit_aspect_var.set(str(item.get("aspect_ratio") or "16:9"))
                    self.prompt_text.configure(state="normal")
                    self.prompt_text.delete("1.0", "end")
                    self.prompt_text.insert("1.0", str(item.get("prompt") or ""))
                    self.neg_prompt_text.configure(state="normal")
                    self.neg_prompt_text.delete("1.0", "end")
                    self.neg_prompt_text.insert("1.0", str(item.get("negative_prompt") or ""))
                else:
                    self.bg_editor_frame.pack_forget()
                    self.icon_editor_frame.pack(fill="both", expand=True)
                    self.item_aspect_picker.configure(values=VALID_STOCK_ASPECT_RATIOS)
                    self.edit_aspect_var.set(str(item.get("aspect_ratio") or "1:1"))
                    for n, var in enumerate(self.edit_icon_vars, start=1):
                        var.set(str(item.get(f"icon_{n}") or ""))
        finally:
            self._loading_editor = False
        if self.draft_kind == "video":
            self._loading_editor = True
            try:
                self._sync_video_item_media_rows()
            finally:
                self._loading_editor = False
        self._set_editor_state(enabled=True)

    def _on_select_item(self, _event=None):
        selection = self.tree.selection()
        if not selection:
            return
        new_idx = int(selection[0])
        if new_idx == self.selected_index:
            return
        self._commit_current_edits()
        self._populate_editor(new_idx)

    def _delete_selected_item(self):
        if self.draft_queue is None or self.selected_index is None:
            return
        items = self._draft_items()
        if not 0 <= self.selected_index < len(items):
            return
        removed_idx = self.selected_index
        items.pop(removed_idx)
        if removed_idx < len(self.original_assets):
            self.original_assets.pop(removed_idx)
        self.dirty_since_save = True
        self.saved_status_var.set("已删除条目（尚未保存）" if items else "草稿已清空")
        next_idx = min(removed_idx, len(items) - 1) if items else None
        self.selected_index = None
        self._refresh_tree(select_idx=next_idx)

    def _reset_selected_item(self):
        if self.draft_queue is None or self.selected_index is None:
            return
        items = self._draft_items()
        if not 0 <= self.selected_index < len(self.original_assets):
            return
        items[self.selected_index] = deepcopy(self.original_assets[self.selected_index])
        self.dirty_since_save = True
        self._populate_editor(self.selected_index)
        cur = items[self.selected_index]
        self.tree.set(str(self.selected_index), "theme", cur.get("theme", ""))
        if self.draft_kind == "video":
            spec, badge = self._video_row_summary(cur)
            self.tree.set(str(self.selected_index), "aspect", spec)
            self.tree.set(str(self.selected_index), "score", badge)
        else:
            self.tree.set(str(self.selected_index), "aspect", cur.get("aspect_ratio") or "1:1")

    def start_planning(self):
        if self.running:
            return
        is_video = self._is_video_kind()
        is_remix = self.planning_mode_var.get() == "remix"
        user_idea = self.get_user_idea()
        trends_mode = self.trends_mode_map.get(self.trends_mode_label.get(), "auto")

        remix_from: Path | None = None
        remix_mode = "batch_swap"
        remix_indices: list[int] | None = None
        remix_palette_mode = "adapt_tone"

        if is_remix:
            if self.remix_source_path is None or self.remix_source_info is None:
                self.status_var.set("请先选择一份有效的旧队列 JSON 作为美术风格来源。")
                return
            if not user_idea:
                self.status_var.set("请输入主题或主体替换要求（例如：猫变成狗、圣诞节变成情人节）。")
                return
            remix_from = self.remix_source_path
            remix_mode = self.remix_mode_map.get(self.remix_mode_label.get(), "batch_swap")
            try:
                remix_indices = parse_remix_item_indices(
                    self.remix_items_var.get(), self.remix_source_info["item_count"]
                )
            except ValueError as exc:
                self.status_var.set(f"参考条目填写有误：{exc}")
                return
            remix_palette_mode = "lock_exact" if self.lock_palette_var.get() else "adapt_tone"
        elif not user_idea and trends_mode == "skip":
            self.status_var.set("请先输入主题想法，或将趋势调研切换为「自动」/「复用最新本地 Trends」。")
            return

        image_type = self.image_type_map.get(self.image_type_label.get(), "commercial_background")
        icons_per_image = 4
        video_mode = self.video_mode_map.get(self.video_mode_label.get(), "t2v")
        video_type = self.video_type_map.get(self.video_type_label.get(), "mixed_commercial")
        video_model = self.video_model_map.get(self.video_model_label.get(), DEFAULT_VIDEO_MODEL)
        video_scale = self.video_scale_var.get().strip().lower() or DEFAULT_VIDEO_SCALE
        video_duration = 8
        video_initial_frame: str | None = None
        video_end_frame: str | None = None
        video_ref_images: list[str] = []
        visual_style = (
            self.video_style_map.get(self.video_visual_style_label.get(), AUTO_PRESET_ID)
            if is_video
            else self.image_style_map.get(self.image_visual_style_label.get(), AUTO_PRESET_ID)
        )
        camera_motion = (
            self.camera_motion_map.get(self.video_camera_motion_label.get(), AUTO_PRESET_ID)
            if is_video
            else AUTO_PRESET_ID
        )
        subject_motion = (
            self.subject_motion_map.get(self.video_subject_motion_label.get(), AUTO_PRESET_ID)
            if is_video
            else AUTO_PRESET_ID
        )

        if is_video:
            aspect_ratios = self.video_aspect_map.get(self.video_aspect_label.get(), "")
            if video_model in NO_1080P_VIDEO_MODELS and video_scale == "1080p":
                self.status_var.set(f"{video_model} 在 Flow 上仅提供 4K 导出，请将分辨率切换为 4k 或改用 omni-1.2-flash。")
                return
            try:
                video_duration = int(self.video_duration_var.get().strip())
            except ValueError:
                video_duration = 0
            max_dur = MODEL_MAX_DURATION.get(video_model, 15)
            if video_mode == "i2v_loop" or (video_mode == "i2v" and self.video_end_frame_var.get().strip()):
                max_dur = min(max_dur, END_FRAME_MAX_DURATION)
            if not 5 <= video_duration <= max_dur:
                self.status_var.set(f"视频时长必须为 5–{max_dur} 秒之间的整数（Adobe Stock 要求 ≥5s）。")
                return
            if video_mode in ("i2v", "i2v_loop"):
                video_initial_frame = self.video_initial_frame_var.get().strip() or None
                if video_mode == "i2v":
                    video_end_frame = self.video_end_frame_var.get().strip() or None
            elif video_mode == "r2v":
                raw_refs = self.video_ref_images_var.get().strip()
                video_ref_images = [p.strip() for p in raw_refs.replace("\n", ";").split(";") if p.strip()]
                ref_cap = MODEL_REF_CAP.get(video_model, 3)
                if len(video_ref_images) > ref_cap:
                    self.status_var.set(f"模型 {video_model} 最多支持 {ref_cap} 张参考图，当前选择了 {len(video_ref_images)} 张。")
                    return
            if is_remix and remix_mode == "batch_swap" and remix_indices is not None:
                count = len(remix_indices)
            else:
                try:
                    count = int(self.video_count_var.get().strip())
                except ValueError:
                    count = 0
                if count < 1:
                    self.status_var.set("视频条数必须为正整数（如 2、3、6）。")
                    return
        else:
            aspect_ratios = self.aspect_map.get(self.aspect_label.get(), "")
            if image_type == "icon_set":
                try:
                    icons_per_image = int(self.icons_per_image_var.get().strip())
                except ValueError:
                    icons_per_image = 0
                if icons_per_image < 2:
                    self.status_var.set("每张图标数必须为 ≥ 2 的整数（如 4、6、8、9、12、16）。")
                    return
            if is_remix and remix_mode == "batch_swap" and remix_indices is not None:
                count = len(remix_indices)
            else:
                raw_count = self.count_var.get().strip()
                try:
                    count = int(raw_count)
                except ValueError:
                    count = 0
                if count < 1:
                    self.status_var.set("张数必须为正整数（如 4、15、30，不设上限；超过 12 条会自动分批去重生成）。")
                    return

        planner = self.planner_var.get() or "agy"
        planner_model = self._current_planner_model_id() or None
        planner_effort = (self.planner_effort_var.get() or "default").strip().lower()
        self._persist_planner_cli_prefs()
        trends_keywords = self.trends_keywords_var.get().strip()
        trends_geo = self.trends_geo_var.get().strip() or "US"
        enable_web = bool(self.web_research_var.get())
        target_kind = "video" if is_video else "image"

        self.cancel_event = threading.Event()
        self._set_controls_running(True)
        self.status_var.set("准备启动旧风格换主题改写…" if is_remix else "准备启动主题调研与提示词规划…")
        self._set_readonly_text(
            self.research_text,
            "正在提取旧 JSON 风格并改写新提示词，请稍候…" if is_remix else "正在调研与生成提示词，请稍候…",
        )
        if self.on_log:
            remix_tag = (
                f", remix={remix_from.name}[{remix_mode}/{remix_palette_mode}]"
                if remix_from is not None
                else ""
            )
            spec_tag = (
                f"video:{video_mode}/{video_type}({video_model},{video_scale},{video_duration}s)"
                if is_video
                else f"{image_type}" + (f"[{icons_per_image} icons]" if image_type == "icon_set" else "")
            )
            creative_tag = ""
            if visual_style and visual_style != AUTO_PRESET_ID:
                creative_tag += f", style={visual_style}"
            if is_video and camera_motion and camera_motion != AUTO_PRESET_ID:
                creative_tag += f", cam={camera_motion}"
            if is_video and subject_motion and subject_motion != AUTO_PRESET_ID:
                creative_tag += f", subj={subject_motion}"
            cli_tag = ""
            if planner_model:
                cli_tag += f", model={planner_model}"
            if planner_effort and planner_effort != "default":
                cli_tag += f", effort={planner_effort}"
            self.on_log(
                f"Planner started ({planner}{cli_tag}, {spec_tag}, count={count}{creative_tag}{remix_tag}"
                + (", web-research" if enable_web else "")
                + ")"
            )

        def _worker():
            def emit_progress(message: str):
                self.events.put({"status": self.redact(message)})

            try:
                outcome = execute_manual_plan(
                    project_root=self.root,
                    kind=target_kind,
                    user_idea=user_idea,
                    trends_keywords=trends_keywords,
                    trends_mode=trends_mode,
                    trends_geo=trends_geo,
                    image_type=image_type,
                    count=count,
                    aspect_ratios=aspect_ratios,
                    planner=planner,
                    planner_model=planner_model,
                    planner_effort=planner_effort,
                    enable_web_research=enable_web,
                    icons_per_image=icons_per_image,
                    video_mode=video_mode,
                    video_type=video_type,
                    video_model=video_model,
                    video_scale=video_scale,
                    video_duration=video_duration,
                    video_initial_frame=video_initial_frame,
                    video_end_frame=video_end_frame,
                    video_reference_images=video_ref_images,
                    visual_style=visual_style,
                    camera_motion=camera_motion,
                    subject_motion=subject_motion,
                    remix_from=remix_from,
                    remix_mode=remix_mode,
                    remix_item_indices=remix_indices,
                    remix_palette_mode=remix_palette_mode,
                    should_stop=self.cancel_event.is_set,
                    progress=emit_progress,
                )
            except PlannerCancelledError as exc:
                self.events.put({"cancelled": True, "usage_report": getattr(exc, "usage_report", None)})
            except Exception as exc:
                self.events.put({"error": self.redact(exc), "usage_report": getattr(exc, "usage_report", None)})
            else:
                self.events.put({"done": outcome})

        threading.Thread(target=_worker, daemon=True).start()

    def cancel(self):
        if self.running:
            self.cancel_event.set()
            self.status_var.set("正在停止调研与规划任务…")
            self.stop_button.state(["disabled"])

    def _poll(self):
        for _ in range(50):
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            if "status" in event:
                self.status_var.set(event["status"])
            if "cli_models_scanned" in event:
                self.scanning_models = False
                if not self.running:
                    self.scan_models_btn.state(["!disabled"])
                res = event["cli_models_scanned"]
                self.apply_cli_models_state(res["state"])
                msg = res["summary_text"]
                if res.get("warnings"):
                    msg += "  |  " + "；".join(res["warnings"][:1])
                self.status_var.set(msg)
                if self.on_log:
                    self.on_log(msg)
                if self.on_cli_models_updated is not None:
                    self.on_cli_models_updated(res)
            elif "cli_models_scan_error" in event:
                self.scanning_models = False
                if not self.running:
                    self.scan_models_btn.state(["!disabled"])
                err = str(event["cli_models_scan_error"])
                self.cli_model_scan_var.set("扫描失败")
                self.status_var.set(f"扫描 CLI 模型失败：{err}")
                if self.on_log:
                    self.on_log(f"CLI model scan failed: {err}")
            if event.get("cancelled"):
                self._set_controls_running(False)
                self.status_var.set("已停止本次提示词生成。")
                partial_usage = event.get("usage_report")
                if partial_usage:
                    self._set_readonly_text(
                        self.research_text,
                        "已停止本次提示词生成。\n" + format_gui_usage_line(partial_usage),
                    )
                if self.on_log:
                    self.on_log("Prompt planning cancelled by user.")
                    if partial_usage:
                        self.on_log(format_task_usage_report(partial_usage, compact=True))
                if callable(self._usage_refresh_cb) and self.usage_window is not None and self.usage_window.winfo_exists():
                    self._usage_refresh_cb()
            elif "error" in event:
                self._set_controls_running(False)
                msg = str(event["error"])
                self.status_var.set(f"规划失败：{msg}")
                partial_usage = event.get("usage_report")
                err_body = f"规划失败：\n{msg}"
                if partial_usage:
                    err_body += "\n\n" + format_gui_usage_line(partial_usage)
                self._set_readonly_text(self.research_text, err_body)
                if self.on_log:
                    self.on_log(f"Prompt planning failed: {msg}")
                    if partial_usage:
                        self.on_log(format_task_usage_report(partial_usage, compact=True))
                if callable(self._usage_refresh_cb) and self.usage_window is not None and self.usage_window.winfo_exists():
                    self._usage_refresh_cb()
            elif "done" in event:
                self._set_controls_running(False)
                outcome = event["done"]
                result: PlannerRunResult = outcome["result"]
                summary = format_research_summary(
                    result,
                    trends_note=outcome.get("trends_note", ""),
                    trends_warnings=outcome.get("trends_warnings"),
                )
                self._set_readonly_text(self.research_text, summary)
                if result.queue:
                    self._load_draft(result.queue, kind=result.kind)
                    if result.kind == "video":
                        n_items = len(result.queue.get("videos") or [])
                        self.status_var.set(f"已生成 {n_items} 条视频提示词，可检查/绑定首帧或参考图后保存并去视频生成。")
                        if self.on_log:
                            self.on_log(
                                f"Planner generated {n_items} draft video prompt(s) ({result.video_mode}/{result.video_type}) via {result.planner}."
                            )
                    else:
                        n_items = len(result.queue.get("assets") or [])
                        self.status_var.set(f"已生成 {n_items} 条候选提示词，可逐条检查/修改后保存并进入生图。")
                        if self.on_log:
                            self.on_log(f"Planner generated {n_items} draft image prompt(s) via {result.planner}.")
                    if self.on_log and result.usage_report:
                        self.on_log(format_task_usage_report(result.usage_report, compact=True))
                if callable(self._usage_refresh_cb) and self.usage_window is not None and self.usage_window.winfo_exists():
                    self._usage_refresh_cb()
        if self.frame.winfo_exists():
            self.frame.after(100, self._poll)

    def _save_draft(self) -> Path | None:
        if self.draft_queue is None:
            return None
        self._commit_current_edits()
        if self.saved_path is not None and not self.dirty_since_save and self.saved_path.is_file():
            return self.saved_path
        try:
            if self.draft_kind == "video":
                saved = validate_and_save_video_queue(self.root, self.draft_queue, filename_prefix="manual_video")
            else:
                saved = validate_and_save_image_queue(self.root, self.draft_queue, filename_prefix="manual_image")
        except (PlannerValidationError, ValueError, OSError) as exc:
            self.status_var.set(f"保存校验失败：{exc}")
            return None
        self.saved_path = saved
        self.dirty_since_save = False
        try:
            rel = saved.relative_to(self.root).as_posix()
        except ValueError:
            rel = str(saved)
        self.saved_status_var.set(f"已保存：{rel}")
        self.status_var.set(f"队列已保存到 {rel}（不会弄脏 Git 工作区）。")
        return saved

    def _save_only(self):
        saved = self._save_draft()
        if saved is not None and self.on_log:
            try:
                rel = saved.relative_to(self.root).as_posix()
            except ValueError:
                rel = str(saved)
            self.on_log(f"Saved manual {self.draft_kind} prompt queue: {rel}")

    def _save_and_handoff(self):
        saved = self._save_draft()
        if saved is not None:
            if self.draft_kind == "video" and self.on_video_queue_ready is not None:
                self.on_video_queue_ready(saved)
            else:
                self.on_queue_ready(saved)
