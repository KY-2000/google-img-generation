"""Loader & prompt-guidance builder for JSON-configured camera motions and shared visual styles.

Reads editable catalogs from:
- `config/camera_motions.json` (camera movements + subject/entity motion presets)
- `config/visual_styles.json`  (shared visual styles usable across BOTH image and video)

Falls back cleanly to the repository's built-in `config/` directory when invoked against a
temporary project root (for example during isolated unit tests).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .skill_rules import (
    SKILL_NAME,
    SKILL_STYLIZED_MIX_PRESET_ID,
    load_skill_visual_style_entries,
    resolve_skill_style_catalog_path,
)


BUILTIN_CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
CAMERA_MOTIONS_FILENAME = "camera_motions.json"
VISUAL_STYLES_FILENAME = "visual_styles.json"

AUTO_PRESET_ID = "auto"
MIX_VARIETY_PRESET_ID = "mix_variety"

_ENTITY_ALLOW_VIDEO_TYPES: frozenset[str] = frozenset(
    {"character_mascot", "hero_object_showcase", "diorama_architecture"}
)
_STYLIZED_VISUAL_STYLES: frozenset[str] = frozenset(
    {
        "claymation_3d",
        "wool_felt_plush",
        "vinyl_blindbox_3d",
        "papercut_diorama",
        "knitted_crochet_3d",
        "storybook_cel_2d",
        SKILL_STYLIZED_MIX_PRESET_ID,
        "claymation_soft_3d",
        "kawaii_pastel_sticker_2d",
        "outlined_cartoon_2d",
        "needle_felt_plush_3d",
        "amigurumi_crochet_3d",
        "isometric_kawaii_diorama_3d",
        "morandi_doodle_journal_2d",
        "storybook_watercolor_2d",
    }
)
_ENTITY_REQUEST_HINTS: tuple[str, ...] = (
    # English entity/animal/character hints
    "animal",
    "animals",
    "cartoon",
    "mascot",
    "character",
    "creature",
    "pet",
    "pets",
    "cat",
    "kitten",
    "dog",
    "puppy",
    "corgi",
    "shiba",
    "panda",
    "fox",
    "bunny",
    "rabbit",
    "bear",
    "owl",
    "bird",
    "duck",
    "penguin",
    "whale",
    "deer",
    "capybara",
    "hamster",
    "plush",
    "figurine",
    "blind box",
    "blindbox",
    "chibi",
    "toy",
    # Chinese entity/animal/character hints
    "动物",
    "卡通",
    "角色",
    "吉祥物",
    "萌宠",
    "宠物",
    "小猫",
    "猫咪",
    "猫",
    "小狗",
    "狗狗",
    "狗",
    "柴犬",
    "柯基",
    "熊猫",
    "狐狸",
    "兔子",
    "小熊",
    "企鹅",
    "水豚",
    "仓鼠",
    "玩偶",
    "手办",
    "盲盒",
    "潮玩",
    "公仔",
)


def _resolve_config_path(project_root: Path | None, filename: str) -> Path:
    if project_root is not None:
        candidate = Path(project_root) / "config" / filename
        if candidate.is_file():
            return candidate
    builtin = BUILTIN_CONFIG_DIR / filename
    if builtin.is_file():
        return builtin
    raise FileNotFoundError(f"Creative catalog JSON not found: config/{filename}")


def load_camera_motions_catalog(project_root: Path | None = None) -> dict[str, Any]:
    """Load and index `config/camera_motions.json`."""
    path = _resolve_config_path(project_root, CAMERA_MOTIONS_FILENAME)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid {CAMERA_MOTIONS_FILENAME}: expected JSON object")

    special_modes = [entry for entry in (raw.get("special_modes") or []) if isinstance(entry, dict) and entry.get("id")]
    camera_motions = [entry for entry in (raw.get("camera_motions") or []) if isinstance(entry, dict) and entry.get("id")]
    subject_motions = [entry for entry in (raw.get("subject_motions") or []) if isinstance(entry, dict) and entry.get("id")]

    camera_by_id: dict[str, dict[str, Any]] = {str(e["id"]).strip().lower(): e for e in camera_motions}
    special_by_id: dict[str, dict[str, Any]] = {str(e["id"]).strip().lower(): e for e in special_modes}
    subject_by_id: dict[str, dict[str, Any]] = {str(e["id"]).strip().lower(): e for e in subject_motions}

    return {
        "path": str(path),
        "version": str(raw.get("version") or "1.0"),
        "special_modes": special_modes,
        "camera_motions": camera_motions,
        "subject_motions": subject_motions,
        "camera_by_id": camera_by_id,
        "special_by_id": special_by_id,
        "subject_by_id": subject_by_id,
        "valid_camera_ids": tuple([*special_by_id.keys(), *camera_by_id.keys()]),
        "valid_subject_ids": tuple(subject_by_id.keys()),
    }


def load_visual_styles_catalog(project_root: Path | None = None) -> dict[str, Any]:
    """Load and index `config/visual_styles.json` merged with `stock-2d-json-rules` 21 styles."""
    path = _resolve_config_path(project_root, VISUAL_STYLES_FILENAME)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid {VISUAL_STYLES_FILENAME}: expected JSON object")

    special_modes = [entry for entry in (raw.get("special_modes") or []) if isinstance(entry, dict) and entry.get("id")]
    visual_styles = [entry for entry in (raw.get("visual_styles") or []) if isinstance(entry, dict) and entry.get("id")]

    skill_entries = load_skill_visual_style_entries(project_root)
    skill_catalog_path = resolve_skill_style_catalog_path(project_root)
    if skill_entries:
        existing_special_ids = {str(e["id"]).strip().lower() for e in special_modes}
        if SKILL_STYLIZED_MIX_PRESET_ID not in existing_special_ids:
            special_modes.append(
                {
                    "id": SKILL_STYLIZED_MIX_PRESET_ID,
                    "label_zh": "Skill 21 风格化轮换混搭（零写实 · stock-2d-json-rules）",
                    "label_en": "Rotate across 21 audited non-photorealistic Skill styles",
                    "supports": ["image"],
                    "source": SKILL_NAME,
                }
            )
        existing_style_ids = {str(e["id"]).strip().lower() for e in visual_styles}
        for entry in skill_entries:
            sid = str(entry["id"]).strip().lower()
            if sid not in existing_style_ids:
                visual_styles.append(entry)
                existing_style_ids.add(sid)

    style_by_id: dict[str, dict[str, Any]] = {str(e["id"]).strip().lower(): e for e in visual_styles}
    special_by_id: dict[str, dict[str, Any]] = {str(e["id"]).strip().lower(): e for e in special_modes}

    return {
        "path": str(path),
        "skill_catalog_path": str(skill_catalog_path) if skill_catalog_path else "",
        "skill_style_ids": tuple(str(e["id"]).strip().lower() for e in skill_entries),
        "version": str(raw.get("version") or "1.0"),
        "special_modes": special_modes,
        "visual_styles": visual_styles,
        "style_by_id": style_by_id,
        "special_by_id": special_by_id,
        "valid_style_ids": tuple([*special_by_id.keys(), *style_by_id.keys()]),
    }


def get_camera_motion_choices(project_root: Path | None = None) -> tuple[tuple[str, str], ...]:
    """Return `(display_label_zh, id)` tuples for Tab 1 video camera-motion dropdown."""
    cat = load_camera_motions_catalog(project_root)
    choices: list[tuple[str, str]] = []
    for entry in cat["special_modes"]:
        choices.append((str(entry["label_zh"]), str(entry["id"]).strip().lower()))
    for entry in cat["camera_motions"]:
        cat_zh = str(entry.get("category_zh") or "").strip()
        label_zh = str(entry["label_zh"]).strip()
        display = f"[{cat_zh}] {label_zh}" if cat_zh else label_zh
        choices.append((display, str(entry["id"]).strip().lower()))
    return tuple(choices)


def get_subject_motion_choices(project_root: Path | None = None) -> tuple[tuple[str, str], ...]:
    """Return `(display_label_zh, id)` tuples for Tab 1 video subject-motion dropdown."""
    cat = load_camera_motions_catalog(project_root)
    return tuple((str(entry["label_zh"]).strip(), str(entry["id"]).strip().lower()) for entry in cat["subject_motions"])


def get_visual_style_choices(
    project_root: Path | None = None,
    *,
    kind: str = "image",
) -> tuple[tuple[str, str], ...]:
    """Return `(display_label_zh, id)` tuples for Tab 1 visual-style dropdown (image or video)."""
    norm_kind = str(kind or "image").strip().lower()
    cat = load_visual_styles_catalog(project_root)
    choices: list[tuple[str, str]] = []
    for entry in cat["special_modes"]:
        supports = [str(s).strip().lower() for s in (entry.get("supports") or ("image", "video"))]
        if norm_kind not in supports:
            continue
        choices.append((str(entry["label_zh"]), str(entry["id"]).strip().lower()))
    for entry in cat["visual_styles"]:
        supports = [str(s).strip().lower() for s in (entry.get("supports") or ("image", "video"))]
        if norm_kind not in supports:
            continue
        cat_zh = str(entry.get("category_zh") or "").strip()
        label_zh = str(entry["label_zh"]).strip()
        display = f"[{cat_zh}] {label_zh}" if cat_zh else label_zh
        choices.append((display, str(entry["id"]).strip().lower()))
    return tuple(choices)


def normalize_camera_motion_id(project_root: Path | None, value: str | None) -> str:
    cleaned = str(value or AUTO_PRESET_ID).strip().lower() or AUTO_PRESET_ID
    cat = load_camera_motions_catalog(project_root)
    if cleaned not in cat["valid_camera_ids"]:
        raise ValueError(
            f"Unsupported camera_motion {value!r}. Valid IDs: {', '.join(cat['valid_camera_ids'])}"
        )
    return cleaned


def normalize_subject_motion_id(project_root: Path | None, value: str | None) -> str:
    cleaned = str(value or AUTO_PRESET_ID).strip().lower() or AUTO_PRESET_ID
    cat = load_camera_motions_catalog(project_root)
    if cleaned not in cat["valid_subject_ids"]:
        raise ValueError(
            f"Unsupported subject_motion {value!r}. Valid IDs: {', '.join(cat['valid_subject_ids'])}"
        )
    return cleaned


def normalize_visual_style_id(
    project_root: Path | None,
    value: str | None,
    *,
    kind: str = "image",
) -> str:
    cleaned = str(value or AUTO_PRESET_ID).strip().lower() or AUTO_PRESET_ID
    cat = load_visual_styles_catalog(project_root)
    if cleaned not in cat["valid_style_ids"]:
        raise ValueError(
            f"Unsupported visual_style {value!r}. Valid IDs: {', '.join(cat['valid_style_ids'])}"
        )
    spec = cat["style_by_id"].get(cleaned) or cat["special_by_id"].get(cleaned)
    if spec is not None:
        supports = [str(s).strip().lower() for s in (spec.get("supports") or ("image", "video"))]
        norm_kind = str(kind or "image").strip().lower()
        if norm_kind not in supports:
            raise ValueError(
                f"visual_style {cleaned!r} does not support kind={norm_kind!r} (supports: {', '.join(supports)})"
            )
    return cleaned


def resolve_camera_motion_spec(project_root: Path | None, motion_id: str | None) -> dict[str, Any] | None:
    cleaned = str(motion_id or "").strip().lower()
    if not cleaned:
        return None
    cat = load_camera_motions_catalog(project_root)
    return cat["camera_by_id"].get(cleaned) or cat["special_by_id"].get(cleaned)


def resolve_subject_motion_spec(project_root: Path | None, subject_id: str | None) -> dict[str, Any] | None:
    cleaned = str(subject_id or "").strip().lower()
    if not cleaned:
        return None
    cat = load_camera_motions_catalog(project_root)
    return cat["subject_by_id"].get(cleaned)


def resolve_visual_style_spec(project_root: Path | None, style_id: str | None) -> dict[str, Any] | None:
    cleaned = str(style_id or "").strip().lower()
    if not cleaned:
        return None
    cat = load_visual_styles_catalog(project_root)
    return cat["style_by_id"].get(cleaned) or cat["special_by_id"].get(cleaned)


def format_preset_label(project_root: Path | None, *, preset_type: str, preset_id: str | None) -> str:
    """Return a concise readable Chinese+ID label for summaries and tooltips."""
    cleaned = str(preset_id or "").strip().lower()
    if not cleaned or cleaned == AUTO_PRESET_ID:
        return ""
    if preset_type == "camera_motion":
        spec = resolve_camera_motion_spec(project_root, cleaned)
    elif preset_type == "subject_motion":
        spec = resolve_subject_motion_spec(project_root, cleaned)
    else:
        spec = resolve_visual_style_spec(project_root, cleaned)
    if spec is None:
        return cleaned
    return f"{spec.get('label_zh') or cleaned} ({cleaned})"


def should_relax_cartoon_animal_avoid(
    *,
    kind: str,
    video_type: str | None = None,
    visual_style: str | None = None,
    subject_motion: str | None = None,
    user_topic_idea: str = "",
    remix_instruction: str = "",
) -> bool:
    """Detect when the user intentionally asks for stylized animals, mascots, or entities.

    Legal/copyright exclusions (no copyrighted characters, no logos/trademarks) ALWAYS stay active.
    Only the default anti-cliché rule `"cute anthropomorphic cartoon animals on solid backgrounds"`
    is relaxed when the user explicitly selects entity/mascot modes or animal/character concepts.
    """
    if str(video_type or "").strip().lower() in _ENTITY_ALLOW_VIDEO_TYPES:
        return True
    if str(visual_style or "").strip().lower() in _STYLIZED_VISUAL_STYLES:
        return True
    if str(subject_motion or "").strip().lower() in {"idle_cute_alive", "walking_striding", "working_crafting"}:
        return True
    combined_text = f"{user_topic_idea or ''} {remix_instruction or ''}".lower()
    if not combined_text.strip():
        return False
    return any(hint in combined_text for hint in _ENTITY_REQUEST_HINTS)


def build_creative_guidance(
    project_root: Path | None,
    *,
    kind: str,
    visual_style: str | None = None,
    camera_motion: str | None = None,
    subject_motion: str | None = None,
    video_mode: str = "t2v",
    video_type: str | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Build prompt guidance blocks + compact structured metadata for planner briefs."""
    norm_kind = str(kind or "image").strip().lower()
    blocks: list[str] = []
    meta: dict[str, Any] = {}

    v_style = normalize_visual_style_id(project_root, visual_style, kind=norm_kind)
    styles_cat = load_visual_styles_catalog(project_root)

    if v_style == SKILL_STYLIZED_MIX_PRESET_ID:
        skill_ids = set(styles_cat.get("skill_style_ids") or ())
        pool = [
            entry
            for entry in styles_cat["visual_styles"]
            if str(entry["id"]).strip().lower() in skill_ids
        ] or [
            entry
            for entry in styles_cat["visual_styles"]
            if str(entry.get("category") or "") in {"illustration_2d", "skill_2d_stylized", "skill_3d_cartoon"}
        ]
        palette_list = ", ".join(f"{e['id']} ({e['label_en']})" for e in pool)
        blocks.append(
            f"SKILL STYLIZED ROTATION MANDATE (`{SKILL_STYLIZED_MIX_PRESET_ID}` from `{SKILL_NAME}`): "
            f"Assign a DISTINCT non-photorealistic 2D/2.5D/3D-cartoon visual style to each item in this batch "
            f"(NEVER use photorealism, photography, camera/lens jargon, or photo_cinema styles), rotating across "
            f"the 21 pre-audited Skill styles: {palette_list}. Record the exact chosen style ID in "
            f"`research.visual_style` on each image item and explicitly declare the stylized medium in every prompt."
        )
        meta["visual_style"] = SKILL_STYLIZED_MIX_PRESET_ID
        meta["visual_style_pool"] = [e["id"] for e in pool]
        meta["skill_source"] = SKILL_NAME
    elif v_style == MIX_VARIETY_PRESET_ID:
        pool = [
            entry
            for entry in styles_cat["visual_styles"]
            if norm_kind in [str(s).strip().lower() for s in (entry.get("supports") or ("image", "video"))]
        ]
        palette_list = ", ".join(f"{e['id']} ({e['label_en']})" for e in pool[:14])
        blocks.append(
            f"VISUAL STYLE MIX MANDATE (`mix_variety`): Assign a DISTINCT visual style to each item in this batch "
            f"(do not repeat the same style on consecutive items) drawing from the curated commercial style catalog: "
            f"{palette_list}. Record the chosen style ID in "
            + ("`visual_style` on each video item" if norm_kind == "video" else "`research.visual_style` on each image item")
            + " and apply its tactile surface, lighting, and material grammar authentically."
        )
        meta["visual_style"] = MIX_VARIETY_PRESET_ID
        meta["visual_style_pool"] = [e["id"] for e in pool]
    elif v_style != AUTO_PRESET_ID:
        spec = styles_cat["style_by_id"][v_style]
        directive = (
            spec.get("video_prompt_directive")
            if norm_kind == "video"
            else spec.get("image_prompt_directive")
        ) or spec.get("image_prompt_directive") or ""
        lighting = str(spec.get("lighting_and_palette_hint") or "").strip()
        neg = str(spec.get("negative_hint") or "").strip()
        parts = [
            f"VISUAL STYLE MANDATE (`{v_style}` — {spec['label_en']}): {directive}",
        ]
        if lighting:
            parts.append(f"Recommended lighting & palette craft: {lighting}")
        if neg:
            parts.append(f"Style-specific pitfalls to avoid: {neg}.")
        parts.append(
            "Record `visual_style` as `"
            + v_style
            + "` in "
            + ("each video item." if norm_kind == "video" else "`research.visual_style` on each image item.")
        )
        blocks.append(" ".join(parts))
        meta["visual_style"] = v_style
        meta["visual_style_label"] = spec["label_en"]
        meta["visual_style_directive"] = directive

    if norm_kind == "video":
        c_motion = normalize_camera_motion_id(project_root, camera_motion)
        s_motion = normalize_subject_motion_id(project_root, subject_motion)
        cam_cat = load_camera_motions_catalog(project_root)
        is_loop = str(video_mode or "").strip().lower() == "i2v_loop"

        if c_motion == MIX_VARIETY_PRESET_ID:
            candidates = [
                entry
                for entry in cam_cat["camera_motions"]
                if (not is_loop or bool(entry.get("loop_safe")))
            ]
            if video_type:
                preferred = [e for e in candidates if video_type in (e.get("best_for") or ())]
                others = [e for e in candidates if e not in preferred]
                ordered = [*preferred, *others]
            else:
                ordered = candidates
            sample_list = ", ".join(f"{e['id']} ({e['label_en']})" for e in ordered[:14])
            loop_clause = (
                " Because `i2v_loop` is active, choose ONLY seamless-loop-compatible camera moves."
                if is_loop
                else ""
            )
            blocks.append(
                f"CAMERA MOTION MIX MANDATE (`mix_variety`): Override any static-only default and give each clip in "
                f"this batch a DISTINCT, intentional cinema camera movement (no repeating the same camera move back-to-back), "
                f"choosing from: {sample_list}.{loop_clause} Open each video prompt by clearly naming the camera motion "
                f"and stability, and record the exact preset ID in each item's `camera_motion` field."
            )
            meta["camera_motion"] = MIX_VARIETY_PRESET_ID
            meta["camera_motion_pool"] = [e["id"] for e in ordered[:14]]
        elif c_motion != AUTO_PRESET_ID:
            spec = cam_cat["camera_by_id"][c_motion]
            parts = [
                f"CAMERA MOTION OVERRIDE (`{c_motion}` — {spec['label_en']}): {spec['prompt_directive']}",
            ]
            if spec.get("avoid_note"):
                parts.append(f"Cinematography guardrail: {spec['avoid_note']}")
            if is_loop and not spec.get("loop_safe"):
                parts.append(
                    "Loop adaptation note: Because `i2v_loop` requires returning to the opening frame, keep the camera "
                    "motion gentle and reversible/cyclical so the end seamlessly rejoins the start frame."
                )
            parts.append(
                f"Do NOT revert to a locked static tripod unless `{c_motion}` itself is static. "
                f"Record `camera_motion` as `{c_motion}` on each item."
            )
            blocks.append(" ".join(parts))
            meta["camera_motion"] = c_motion
            meta["camera_motion_label"] = spec["label_en"]
            meta["camera_motion_directive"] = spec["prompt_directive"]
            meta["camera_motion_loop_safe"] = bool(spec.get("loop_safe"))

        if s_motion != AUTO_PRESET_ID:
            s_spec = cam_cat["subject_by_id"][s_motion]
            s_dir = str(s_spec.get("prompt_directive") or "").strip()
            if s_dir:
                blocks.append(
                    f"SUBJECT / ENTITY MOTION MANDATE (`{s_motion}` — {s_spec['label_en']}): {s_dir} "
                    f"Record `subject_motion` as `{s_motion}` on each item."
                )
            meta["subject_motion"] = s_motion
            meta["subject_motion_label"] = s_spec["label_en"]
            meta["subject_motion_directive"] = s_dir

    return blocks, meta


def format_catalog_listing(project_root: Path | None, *, catalog: str) -> str:
    """Format a human-readable CLI listing of visual styles or camera/subject motions."""
    lines: list[str] = []
    if catalog == "styles":
        data = load_visual_styles_catalog(project_root)
        lines.append(f"Visual Styles Catalog ({data['path']}):")
        lines.append("  Special modes:")
        for sp in data["special_modes"]:
            lines.append(f"    - {sp['id']:<26} {sp['label_zh']} / {sp['label_en']}")
        lines.append("  Styles:")
        for st in data["visual_styles"]:
            supp = "/".join(st.get("supports") or ("image", "video"))
            lines.append(f"    - {st['id']:<26} [{st.get('category_zh', '')}] {st['label_zh']} ({supp})")
        return "\n".join(lines)

    data = load_camera_motions_catalog(project_root)
    lines.append(f"Camera & Subject Motions Catalog ({data['path']}):")
    lines.append("  Special camera modes:")
    for sp in data["special_modes"]:
        lines.append(f"    - {sp['id']:<26} {sp['label_zh']} / {sp['label_en']}")
    lines.append("  Camera motions:")
    for cm in data["camera_motions"]:
        loop_flag = "loop-ok" if cm.get("loop_safe") else "one-way"
        lines.append(
            f"    - {cm['id']:<26} [{cm.get('category_zh', '')}] {cm['label_zh']} "
            f"({cm.get('flow_stability', 'high')}, {loop_flag})"
        )
    lines.append("  Subject motions:")
    for sm in data["subject_motions"]:
        lines.append(f"    - {sm['id']:<26} {sm['label_zh']} / {sm['label_en']}")
    return "\n".join(lines)
