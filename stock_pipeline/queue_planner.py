"""Unified Adobe Stock topic & prompt planner powered by local `agy` (default) or `codex` CLI.

Deterministic Python owns:
- Loading and compacting Google Trends reports (filtering out RSS noise/celebrity news)
- Loading optional manual style-grammar notes (`work_io/style_refs/{image,video}/`)
- Exhaustive historical theme & ID scanning (SQLite + queues + output folders)
- Theme deduplication, strict contract validation, and atomic queue writing

The local `agy` (or `codex`) CLI only runs in read-only planning mode using the user's
existing subscription login to propose fresh commercial concepts and prompts.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from jsonschema import Draft202012Validator, FormatChecker

from .contracts import VALID_STOCK_ASPECT_RATIOS, validate_topic_queue
from .gflow_video import (
    DEFAULT_VIDEO_MODEL,
    DEFAULT_VIDEO_SCALE,
    MODEL_MAX_DURATION,
    VALID_ADOBE_VIDEO_SCALES,
    VALID_VIDEO_ASPECTS,
)
from .google_trends import (
    DEFAULT_CACHE_DIR,
    GoogleTrendsCollector,
    normalize_keywords,
    now_kl_iso,
    now_kl_stamp,
    write_json_atomic,
)


PLANNER_VERSION = "agy_planner_v1"
PLANNER_MAX_ITEMS_PER_CALL = 12
VALID_KINDS = ("image", "video")
IMAGE_TYPE_SPECS: dict[str, dict[str, Any]] = {
    "commercial_background": {
        "tag": "bg",
        "default_aspects": ("16:9", "9:16"),
        "default_domain": "Commercial Background",
        "guidance": "",
    },
    "seamless_pattern": {
        "tag": "pattern",
        "default_aspects": ("1:1",),
        "default_domain": "Patterns & Surface Design",
        "guidance": (
            "IMAGE TYPE OVERRIDE — SEAMLESS REPEATING PATTERN (`seamless_pattern`): "
            "Design full-bleed, edge-to-edge repeating surface patterns (botanical, floral, geometric, "
            "craft, textile, gift wrap, wallpaper, stationery). Do NOT leave a large empty copy-space zone; "
            "instead maintain balanced all-over motif distribution, consistent scale, seamless repeat-friendly "
            "edges, crisp tactile print/watercolor/gouache finish, and zero text or watermarks."
        ),
    },
    "isolated_clipart": {
        "tag": "clipart",
        "default_aspects": ("1:1",),
        "default_domain": "Clipart & Graphic Elements",
        "guidance": (
            "IMAGE TYPE OVERRIDE — ISOLATED CLIPART / STICKER ELEMENTS (`isolated_clipart`): "
            "Design clean, high-utility commercial graphic elements or cohesive small sticker/clipart "
            "collections cleanly isolated on a pure uniform white background (#FFFFFF) with generous clean "
            "margins around every object so buyers can cut out and composite effortlessly in Canva, Photoshop, "
            "or packaging. Zero cast-shadow clutter, zero background scene, zero text or trademarks."
        ),
    },
    "editorial_illustration": {
        "tag": "editorial",
        "default_aspects": ("16:9", "4:3", "3:4"),
        "default_domain": "Editorial & Conceptual Illustration",
        "guidance": (
            "IMAGE TYPE OVERRIDE — EDITORIAL / CONCEPTUAL COMMERCIAL ILLUSTRATION (`editorial_illustration`): "
            "Design rich, complete, full-bleed commercial illustrations suitable for magazine features, "
            "landing pages, book covers, brand campaigns, and packaging storytelling. Compose the full frame "
            "expressively (do not force an artificial empty half-canvas unless helpful for balance), with "
            "distinctive tactile art direction and zero readable text, logos, or recognizable people."
        ),
    },
    "texture_material": {
        "tag": "texture",
        "default_aspects": ("16:9", "1:1"),
        "default_domain": "Textures & Surfaces",
        "guidance": (
            "IMAGE TYPE OVERRIDE — TACTILE TEXTURE / MATERIAL SURFACE (`texture_material`): "
            "Design full-frame, high-resolution commercial surface textures (handmade watercolor paper, "
            "woven linen, limewash plaster, travertine stone, terrazzo, brushed brass, soft abstract gradient "
            "wash, wood grain, frosted fluted glass) with even, usable studio lighting and zero distracting "
            "foreground props, text, or branding."
        ),
    },
    "mockup_stage": {
        "tag": "mockup",
        "default_aspects": ("4:3", "16:9", "1:1"),
        "default_domain": "Product Stage & Mockup",
        "guidance": (
            "IMAGE TYPE OVERRIDE — EMPTY PRODUCT STAGE / MOCKUP SCENE (`mockup_stage`): "
            "Design sunlit minimalist podiums, stone pedestals, linen tabletops, ceramic plinths, or blank "
            "unbranded packaging/card/frame mockup stages with natural directional shadows and a clear focal "
            "landing zone where commercial buyers can composite their own product or artwork. Strictly zero "
            "brand names, labels, placeholder text, or recognizable commercial bottles."
        ),
    },
    "card_frame_border": {
        "tag": "frame",
        "default_aspects": ("3:4", "4:3", "9:16"),
        "default_domain": "Cards, Invitations & Borders",
        "guidance": (
            "IMAGE TYPE OVERRIDE — DECORATIVE CARD / INVITATION FRAME & BORDER (`card_frame_border`): "
            "Design ornamental botanical, floral, geometric, or seasonal borders framing a generous, quiet, "
            "completely blank central area (55-65% clean center) ready for wedding invitations, greeting cards, "
            "menus, certificates, or event announcements. Zero text, dummy typography, dates, or monograms."
        ),
    },
    "icon_set": {
        "tag": "icon",
        "default_aspects": ("1:1",),
        "default_domain": "General Business",
        "guidance": "",
    },
    "custom_freeform": {
        "tag": "custom",
        "default_aspects": ("16:9", "9:16", "1:1"),
        "default_domain": "Commercial Visuals",
        "guidance": (
            "IMAGE TYPE OVERRIDE — CUSTOM FREEFORM COMMERCIAL ASSET (`custom_freeform`): "
            "Follow the user's creative brief, art style, medium, and composition freely without forcing a "
            "fixed copy-space split or grid layout. Keep every concept commercially licensable for Adobe Stock "
            "(zero readable text, logos, trademarks, copyrighted characters, or identifiable real people)."
        ),
    },
}
VALID_IMAGE_TYPES = tuple(IMAGE_TYPE_SPECS.keys())
VALID_PLANNERS = ("agy", "codex")
VALID_BRIEF_MODES = ("auto", "inline", "file")

DEFAULT_AVOID_TOPICS: tuple[str, ...] = (
    "celebrities and public figures",
    "breaking news and sports teams",
    "brand logos, trademarks, and recognizable consumer packaging",
    "copyrighted fictional characters",
    "cute anthropomorphic cartoon animals on solid backgrounds",
)

_VID_ID_RE = re.compile(r"^VID(\d{6})$")
_WORD_RE = re.compile(r"[a-z0-9]+")
_THEME_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "at",
        "for",
        "with",
        "and",
        "or",
        "to",
        "by",
        "from",
        "into",
        "over",
        "background",
        "backdrop",
        "video",
        "footage",
        "clip",
        "stock",
        "commercial",
        "illustration",
        "banner",
        "poster",
        "shot",
        "motion",
        "slow",
        "b",
        "roll",
        "broll",
        "hd",
        "4k",
        "vertical",
        "horizontal",
        "wide",
        "set",
        "icon",
        "icons",
    }
)

_CLI_HELP_CACHE: dict[tuple[str, tuple[str, ...]], str] = {}


class PlannerError(RuntimeError):
    """Raised when the local planner CLI fails or returns invalid output."""


class PlannerCancelledError(PlannerError):
    """Raised when a planning run is cancelled by the user."""


class PlannerValidationError(ValueError):
    """Raised when candidate topics fail deduplication or repository contracts."""


@dataclass(frozen=True)
class PlannerRunResult:
    kind: str
    image_type: str | None
    planner: str
    output_path: Path | None
    brief_path: Path
    queue: dict[str, Any] | None
    trends_files: list[str]
    style_ref_files: list[str]
    existing_theme_count: int
    attempts: int
    dry_run_prompt: bool = False
    prompt_preview: str = ""
    trends_summary: dict[str, Any] | None = None
    user_topic_idea: str = ""
    web_research_enabled: bool = False


def _seasonal_window_note() -> str:
    now = datetime.now().astimezone()
    lead_start = now + timedelta(days=45)
    lead_end = now + timedelta(days=105)
    return (
        f"Today is {now.strftime('%Y-%m-%d')}. Commercial stock buyers license seasonal assets "
        f"roughly 6 to 14 weeks ahead, so prioritize evergreen commercial utility plus upcoming "
        f"seasonal opportunities around {lead_start.strftime('%Y-%m')} through {lead_end.strftime('%Y-%m')}."
    )


def normalize_theme_key(theme: str) -> str:
    return " ".join(_WORD_RE.findall(theme.lower()))


def normalize_theme_tokens(theme: str) -> set[str]:
    tokens = [tok for tok in _WORD_RE.findall(theme.lower()) if len(tok) > 1 and tok not in _THEME_STOPWORDS]
    return set(tokens) if tokens else set(_WORD_RE.findall(theme.lower()))


def find_theme_conflict(
    candidate: str,
    existing_themes: Iterable[str],
    *,
    jaccard_threshold: float = 0.72,
) -> str | None:
    cand_key = normalize_theme_key(candidate)
    if not cand_key:
        return "<empty theme>"
    cand_tokens = normalize_theme_tokens(candidate)
    for existing in existing_themes:
        ex_key = normalize_theme_key(existing)
        if not ex_key:
            continue
        if cand_key == ex_key:
            return existing
        ex_tokens = normalize_theme_tokens(existing)
        if not cand_tokens or not ex_tokens:
            continue
        union = cand_tokens | ex_tokens
        if not union:
            continue
        score = len(cand_tokens & ex_tokens) / len(union)
        if score >= jaccard_threshold and len(cand_tokens & ex_tokens) >= 2:
            return existing
    return None


def find_latest_trends_report(project_root: Path, *, kind: str) -> Path | None:
    folder = project_root / "work_io" / "topic_finder"
    if not folder.is_dir():
        return None
    if kind == "video":
        candidates = list(folder.glob("google_trends_video_*.json"))
    else:
        candidates = [
            p for p in folder.glob("google_trends_*.json") if not p.name.startswith("google_trends_video_")
        ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return candidates[0]


def compact_trends_reports(report_paths: Sequence[Path]) -> dict[str, Any]:
    """Extract high-signal, low-noise Google Trends context for the planner."""
    sources: list[dict[str, Any]] = []
    radar_by_kw: dict[str, dict[str, Any]] = {}
    rising_seen: set[tuple[str, str]] = set()
    related_rising: list[dict[str, Any]] = []
    cat_seen: set[tuple[str, str]] = set()
    category_rising: list[dict[str, Any]] = []
    top_seen: set[tuple[str, str]] = set()
    related_top: list[dict[str, Any]] = []
    rss_seen: set[str] = set()
    rss_candidates: list[dict[str, Any]] = []

    def _add_radar(entry: dict[str, Any], geo: str) -> None:
        kw = str(entry.get("keyword") or "").strip()
        if not kw:
            return
        momentum = entry.get("momentum_pct")
        latest = entry.get("latest")
        score_key = (
            float(momentum) if isinstance(momentum, (int, float)) else -9999.0,
            float(latest) if isinstance(latest, (int, float)) else -1.0,
        )
        prev = radar_by_kw.get(kw.lower())
        if prev is None or score_key > prev["_sort"]:
            radar_by_kw[kw.lower()] = {
                "keyword": kw,
                "geo": geo,
                "latest": latest,
                "mean": entry.get("mean"),
                "momentum_pct": momentum,
                "_sort": score_key,
            }

    def _add_rising(seed: str, query: str, growth: Any, geo: str) -> None:
        q = str(query or "").strip()
        if not q:
            return
        key = (seed.lower(), q.lower())
        if key in rising_seen:
            return
        rising_seen.add(key)
        related_rising.append(
            {
                "seed": seed,
                "query": q,
                "growth": str(growth or ""),
                "geo": geo,
            }
        )

    def _add_top(related_block: dict[str, Any], geo: str) -> None:
        for seed_kw, payload in (related_block or {}).items():
            if not isinstance(payload, dict) or payload.get("status") != "ok":
                continue
            for row in (payload.get("top") or [])[:5]:
                q = str(row.get("query") or "").strip()
                if not q or q.lower() == str(seed_kw).lower():
                    continue
                key = (str(seed_kw).lower(), q.lower())
                if key in top_seen:
                    continue
                top_seen.add(key)
                related_top.append(
                    {
                        "seed": str(seed_kw),
                        "query": q,
                        "value": row.get("value"),
                        "geo": geo,
                    }
                )

    for path in report_paths:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        settings = data.get("settings") or {}
        stats = data.get("stats") or {}
        primary_geo = str(settings.get("geo") or "US")
        sources.append(
            {
                "file": path.name,
                "generated_at": data.get("generated_at"),
                "gprop": settings.get("gprop") or "web",
                "geo": primary_geo,
                "explore_geos": settings.get("explore_geos") or [primary_geo],
                "timeframe": settings.get("timeframe"),
                "rate_limited": bool(stats.get("rate_limited")),
            }
        )
        highlights = data.get("discover_highlights") or {}
        for entry in highlights.get("radar_ranked") or []:
            if isinstance(entry, dict):
                _add_radar(entry, primary_geo)
        for row in highlights.get("related_rising") or []:
            if isinstance(row, dict):
                _add_rising(
                    str(row.get("seed_keyword") or ""),
                    str(row.get("query") or ""),
                    row.get("formatted_value") or row.get("value"),
                    primary_geo,
                )
        for row in highlights.get("category_rising") or []:
            if not isinstance(row, dict):
                continue
            cat_name = str(row.get("category_name") or row.get("category_id") or "")
            q = str(row.get("query") or "").strip()
            key = (cat_name.lower(), q.lower())
            if q and key not in cat_seen:
                cat_seen.add(key)
                category_rising.append(
                    {
                        "category": cat_name,
                        "query": q,
                        "growth": str(row.get("formatted_value") or row.get("value") or ""),
                        "geo": primary_geo,
                    }
                )
        _add_top(data.get("related_queries") or {}, primary_geo)

        for reg_geo, reg_data in (data.get("regional_explore") or {}).items():
            if not isinstance(reg_data, dict):
                continue
            for entry in reg_data.get("radar_ranked") or []:
                if isinstance(entry, dict):
                    _add_radar(entry, str(reg_geo))
            for row in reg_data.get("related_rising") or []:
                if isinstance(row, dict):
                    _add_rising(
                        str(row.get("seed_keyword") or ""),
                        str(row.get("query") or ""),
                        row.get("formatted_value") or row.get("value"),
                        str(reg_geo),
                    )
            _add_top(reg_data.get("related_queries") or {}, str(reg_geo))

        # Keep ONLY explicitly classified CANDIDATE RSS entries (ignore NOISE & news/celebrity REVIEW)
        for item in highlights.get("rss_candidates") or []:
            if not isinstance(item, dict) or item.get("commercial_fit") != "CANDIDATE":
                continue
            title = str(item.get("title") or "").strip()
            if not title or title.lower() in rss_seen:
                continue
            rss_seen.add(title.lower())
            rss_candidates.append(
                {
                    "geo": item.get("geo"),
                    "title": title,
                    "traffic": item.get("approx_traffic"),
                    "reason": item.get("commercial_reason"),
                }
            )

    radar_sorted = sorted(radar_by_kw.values(), key=lambda item: item["_sort"], reverse=True)
    for item in radar_sorted:
        item.pop("_sort", None)

    return {
        "sources": sources,
        "radar_ranked": radar_sorted[:20],
        "related_rising": related_rising[:25],
        "category_rising": category_rising[:20],
        "related_top": related_top[:25],
        "rss_candidates": rss_candidates[:10],
    }


def load_style_refs(style_refs_dir: Path | None, *, max_chars: int = 2400) -> list[dict[str, str]]:
    if style_refs_dir is None or not style_refs_dir.is_dir():
        return []
    refs: list[dict[str, str]] = []
    remaining = max_chars
    allowed_exts = {".md", ".txt", ".json"}
    files = sorted(
        (
            p
            for p in style_refs_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in allowed_exts and p.name.casefold() != "readme.md"
        ),
        key=lambda p: p.as_posix().casefold(),
    )
    for path in files:
        if remaining <= 0:
            break
        try:
            text = path.read_text(encoding="utf-8-sig").strip()
        except OSError:
            continue
        if not text:
            continue
        snippet = text[:remaining]
        refs.append({"file": path.name, "notes": snippet})
        remaining -= len(snippet)
    return refs


def collect_image_history(project_root: Path, database_path: Path | None = None) -> dict[str, Any]:
    themes: list[str] = []
    seen_keys: set[str] = set()
    domain_counts: Counter[str] = Counter()

    def _add(theme: Any, domain: Any = None) -> None:
        text = str(theme or "").strip()
        if not text:
            return
        key = normalize_theme_key(text)
        if key and key not in seen_keys:
            seen_keys.add(key)
            themes.append(text)
        dom = str(domain or "").strip()
        if dom:
            domain_counts[dom] += 1

    db = database_path or (project_root / "data" / "stock_pipeline.sqlite")
    if db.is_file():
        try:
            conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "assets" in tables:
                    for theme, domain in conn.execute(
                        "SELECT theme, domain FROM assets ORDER BY created_at DESC, asset_id DESC"
                    ):
                        _add(theme, domain)
                if "candidate_topics" in tables:
                    for theme, domain in conn.execute(
                        "SELECT theme, domain FROM candidate_topics ORDER BY imported_at DESC"
                    ):
                        _add(theme, domain)
            finally:
                conn.close()
        except sqlite3.Error:
            pass

    for rel in ("queues/incoming", "queues/production"):
        folder = project_root / rel
        if not folder.is_dir():
            continue
        files = sorted(folder.rglob("*.json"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        for path in files:
            if path.name.casefold().endswith(".example.json"):
                continue
            try:
                doc = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if isinstance(doc, list):
                for item in doc:
                    if isinstance(item, dict):
                        _add(item.get("theme"), item.get("domain"))
            elif isinstance(doc, dict) and isinstance(doc.get("assets"), list):
                for item in doc["assets"]:
                    if isinstance(item, dict):
                        _add(item.get("theme"), item.get("domain"))

    return {
        "themes": themes,
        "top_domains": domain_counts.most_common(12),
        "total_unique_themes": len(themes),
    }


def collect_video_history(project_root: Path) -> dict[str, Any]:
    themes: list[str] = []
    seen_keys: set[str] = set()
    max_vid_number = 0

    def _note_vid(value: Any) -> None:
        nonlocal max_vid_number
        if isinstance(value, str):
            m = _VID_ID_RE.fullmatch(value.strip())
            if m:
                max_vid_number = max(max_vid_number, int(m.group(1)))

    def _add_theme(theme: Any) -> None:
        text = str(theme or "").strip()
        if not text:
            return
        key = normalize_theme_key(text)
        if key and key not in seen_keys:
            seen_keys.add(key)
            themes.append(text)

    video_queues_dir = project_root / "queues" / "video"
    if video_queues_dir.is_dir():
        files = sorted(video_queues_dir.rglob("*.json"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        for path in files:
            try:
                doc = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            videos = doc.get("videos") if isinstance(doc, dict) else None
            if not isinstance(videos, list):
                continue
            for item in videos:
                if not isinstance(item, dict):
                    continue
                _note_vid(item.get("asset_id"))
                _add_theme(item.get("theme"))

    videos_out_dir = project_root / "output" / "stock_videos"
    if videos_out_dir.is_dir():
        for run_dir in sorted(videos_out_dir.iterdir(), key=lambda p: p.name, reverse=True):
            if not run_dir.is_dir():
                continue
            assets_dir = run_dir / "assets"
            if assets_dir.is_dir():
                for child in assets_dir.iterdir():
                    if child.is_dir():
                        _note_vid(child.name)
                        meta_path = child / "metadata.json"
                        if meta_path.is_file():
                            try:
                                meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                                if isinstance(meta, dict):
                                    _add_theme(meta.get("title"))
                            except (OSError, UnicodeError, json.JSONDecodeError):
                                pass

    return {
        "themes": themes,
        "next_video_number": max_vid_number + 1,
        "total_unique_themes": len(themes),
    }


def recommend_icon_grid(icon_count: int, aspect_ratio: str = "1:1") -> tuple[int, int]:
    """Choose a balanced (cols, rows) icon grid matching icon_count and canvas orientation."""
    n = max(2, int(icon_count))
    portrait = aspect_ratio in ("9:16", "2:3", "3:4", "4:5")
    landscape = aspect_ratio in ("16:9", "3:2", "4:3", "5:4")
    exact_pairs: dict[int, tuple[int, int]] = {
        2: (2, 1),
        3: (3, 1),
        4: (4, 1) if aspect_ratio in ("16:9", "3:2") else (2, 2),
        6: (3, 2),
        8: (4, 2),
        9: (3, 3),
        10: (5, 2),
        12: (4, 3),
        15: (5, 3),
        16: (4, 4),
        18: (6, 3),
        20: (5, 4),
    }
    if n in exact_pairs:
        cols, rows = exact_pairs[n]
    else:
        cols = math.ceil(math.sqrt(n))
        rows = math.ceil(n / cols)
    if portrait and cols > rows:
        cols, rows = rows, cols
    elif landscape and rows > cols:
        cols, rows = rows, cols
    return cols, rows


def default_icon_set_aspects(icons_per_image: int) -> tuple[str, ...]:
    n = max(2, int(icons_per_image))
    if n in (4, 9, 16):
        return ("1:1",)
    if n == 6:
        return ("4:3", "3:4", "16:9")
    if n == 8:
        return ("16:9", "4:3", "9:16")
    if n == 12:
        return ("4:3", "3:4")
    return ("16:9", "4:3", "1:1")


def build_icon_set_prompt(
    *,
    theme: str,
    icons: Sequence[str],
    palette: str,
    aspect_ratio: str = "1:1",
    style: str = "clean 2D flat minimalist commercial illustration",
) -> tuple[str, str]:
    clean_icons = [str(item).strip() for item in icons if str(item).strip()]
    n = len(clean_icons)
    cols, rows = recommend_icon_grid(n, aspect_ratio)
    numbered = "\n".join(f"{idx}. {label}" for idx, label in enumerate(clean_icons, start=1))
    prompt = (
        f"Create ONE {aspect_ratio} commercial stock icon-set image containing EXACTLY {n} separate, "
        f"distinct icon groups neatly aligned in a precise {cols}x{rows} grid ({cols} columns by {rows} rows) "
        f"on a pure uniform white background (#FFFFFF).\n\n"
        f"THEME:\n{theme}\n\n"
        f"EXACTLY {n} ICONS (left-to-right, top-to-bottom):\n{numbered}\n\n"
        f"DESIGN SYSTEM:\n{style}\n"
        f"Use front-facing construction, identical outline width, shared rounded geometry, equal visual density, "
        f"equal cell occupancy, generous uniform margins and whitespace between icons, and a cohesive {palette} palette.\n\n"
        f"STRICT CONSTRAINTS:\n"
        f"- exactly {n} distinct icons matching the numbered list; no missing icons, no extra icons, no duplicates\n"
        f"- pure solid white background, zero cast shadows, zero decorative frames, zero grid lines or divider rules\n"
        f"- zero text, letters, numbers, labels, titles, logos, brands, trademarks, or watermarks\n"
        f"- no 3D rendering, no photorealism, no noisy gradients, no human faces"
    )
    negative = (
        "text, letters, numbers, labels, captions, logos, trademarks, watermarks, grid lines, borders, "
        "frames, drop shadows, colored background, 3D render, gradients, duplicate icons, extra icons, missing icons"
    )
    return prompt, negative


def build_planner_output_schema(
    *,
    kind: str,
    image_type: str | None,
    count: int,
    allowed_aspects: Sequence[str] | None = None,
    icons_per_image: int = 4,
) -> dict[str, Any]:
    aspect_enum = list(allowed_aspects) if allowed_aspects else (
        list(VALID_VIDEO_ASPECTS) if kind == "video" else list(VALID_STOCK_ASPECT_RATIOS)
    )
    if kind == "video":
        item_schema: dict[str, Any] = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "theme",
                "category_hint",
                "aspect_ratio",
                "duration",
                "prompt",
                "trend_signal",
                "buyer_use_case",
            ],
            "properties": {
                "theme": {"type": "string", "minLength": 5},
                "category_hint": {
                    "type": "string",
                    "enum": [
                        "motion_background",
                        "reels_backdrop",
                        "broll_lifestyle",
                        "nature_ambient",
                        "seasonal_motion",
                    ],
                },
                "aspect_ratio": {"type": "string", "enum": aspect_enum},
                "duration": {"type": "integer", "minimum": 5, "maximum": 15},
                "prompt": {"type": "string", "minLength": 40},
                "trend_signal": {"type": "string", "minLength": 2},
                "buyer_use_case": {"type": "string", "minLength": 3},
            },
        }
    elif image_type == "icon_set" and int(icons_per_image) == 4:
        include_aspect = any(ratio != "1:1" for ratio in aspect_enum)
        icon_required = [
            "domain",
            "theme",
            "source_type",
            "topic_score",
            "icon_1",
            "icon_2",
            "icon_3",
            "icon_4",
            "palette",
            "research",
        ]
        icon_props: dict[str, Any] = {
            "domain": {"type": "string", "minLength": 2},
            "theme": {"type": "string", "minLength": 4},
            "source_type": {"type": "string", "enum": ["TREND", "SEASONAL", "EVERGREEN"]},
            "topic_score": {"type": "integer", "minimum": 70, "maximum": 98},
            "icon_1": {"type": "string", "minLength": 2},
            "icon_2": {"type": "string", "minLength": 2},
            "icon_3": {"type": "string", "minLength": 2},
            "icon_4": {"type": "string", "minLength": 2},
            "palette": {"type": "string", "minLength": 3},
            "research": {
                "type": "object",
                "properties": {
                    "buyer_use_case": {"type": "string"},
                    "trend_signal": {"type": "string"},
                    "differentiation_reason": {"type": "string"},
                },
            },
        }
        if include_aspect:
            icon_required.append("aspect_ratio")
            icon_props["aspect_ratio"] = {"type": "string", "enum": aspect_enum}
        item_schema = {
            "type": "object",
            "additionalProperties": False,
            "required": icon_required,
            "properties": icon_props,
        }
    elif image_type == "icon_set":
        n_icons = max(2, int(icons_per_image))
        item_schema = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "domain",
                "theme",
                "source_type",
                "topic_score",
                "icons",
                "palette",
                "aspect_ratio",
                "research",
            ],
            "properties": {
                "domain": {"type": "string", "minLength": 2},
                "theme": {"type": "string", "minLength": 4},
                "source_type": {"type": "string", "enum": ["TREND", "SEASONAL", "EVERGREEN"]},
                "topic_score": {"type": "integer", "minimum": 70, "maximum": 98},
                "icons": {
                    "type": "array",
                    "minItems": n_icons,
                    "maxItems": n_icons,
                    "items": {"type": "string", "minLength": 2},
                },
                "palette": {"type": "string", "minLength": 3},
                "aspect_ratio": {"type": "string", "enum": aspect_enum},
                "research": {
                    "type": "object",
                    "properties": {
                        "buyer_use_case": {"type": "string"},
                        "trend_signal": {"type": "string"},
                        "differentiation_reason": {"type": "string"},
                    },
                },
            },
        }
    else:
        item_schema = {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "domain",
                "theme",
                "source_type",
                "topic_score",
                "palette",
                "aspect_ratio",
                "prompt",
                "negative_prompt",
                "research",
            ],
            "properties": {
                "domain": {"type": "string", "minLength": 2},
                "theme": {"type": "string", "minLength": 5},
                "source_type": {
                    "type": "string",
                    "enum": ["TREND_COMMERCIAL", "SEASONAL_COMMERCIAL", "EVERGREEN_COMMERCIAL"],
                },
                "topic_score": {"type": "integer", "minimum": 70, "maximum": 98},
                "palette": {"type": "string", "minLength": 5},
                "aspect_ratio": {"type": "string", "enum": aspect_enum},
                "prompt": {"type": "string", "minLength": 60},
                "negative_prompt": {"type": "string", "minLength": 10},
                "research": {
                    "type": "object",
                    "properties": {
                        "buyer_persona": {"type": "string"},
                        "buyer_use_case": {"type": "string"},
                        "trend_signal": {"type": "string"},
                        "differentiation_reason": {"type": "string"},
                        "art_direction": {"type": "string"},
                        "copy_space": {"type": "string"},
                        "metadata_seed_keywords": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                },
            },
        }

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["batch_notes", "items"],
        "properties": {
            "batch_notes": {"type": "string", "minLength": 5},
            "items": {
                "type": "array",
                "minItems": count,
                "maxItems": count,
                "items": item_schema,
            },
        },
    }


def _load_prompt_template(
    project_root: Path,
    *,
    kind: str,
    image_type: str | None,
    allowed_aspects: Sequence[str] | None = None,
    icons_per_image: int = 4,
) -> str:
    if kind == "video":
        name = "planner_video_v1.txt"
    elif image_type == "icon_set":
        name = "planner_image_icon_set_v1.txt"
    else:
        name = "planner_image_commercial_bg_v1.txt"
    path = project_root / "config" / "prompts" / name
    base = path.read_text(encoding="utf-8").strip()
    if kind == "image" and image_type in IMAGE_TYPE_SPECS:
        extra_blocks: list[str] = []
        guidance = str(IMAGE_TYPE_SPECS[image_type].get("guidance") or "").strip()
        if guidance:
            extra_blocks.append(guidance)
        if image_type == "icon_set" and int(icons_per_image) != 4:
            n_icons = max(2, int(icons_per_image))
            extra_blocks.append(
                f"ICON COUNT OVERRIDE: Each icon-set item MUST contain EXACTLY {n_icons} distinct, "
                f"visually concrete, non-overlapping flat 2D icon concepts inside the `icons` array "
                f"(length {n_icons}, instead of `icon_1..icon_4`). Every icon label should be 2-5 concise English words "
                "with zero text-dependent symbols and zero duplicate metaphors across the set."
            )
        if allowed_aspects:
            ratios_str = ", ".join(allowed_aspects)
            extra_blocks.append(
                f"ASPECT RATIO REQUIREMENT: Use ONLY aspect ratios from [{ratios_str}] "
                "(do not restrict yourself to 16:9/9:16 or 1:1 if other ratios are listed here) "
                "and make sure each prompt's composition explicitly matches its chosen `aspect_ratio`."
            )
        if extra_blocks:
            base = base + "\n\n" + "\n\n".join(extra_blocks)
    return base


def discover_cli_executable(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        candidates: list[Path] = []
        for env_var in ("APPDATA", "LOCALAPPDATA"):
            base = os.environ.get(env_var)
            if not base:
                continue
            base_path = Path(base)
            candidates.extend(
                [
                    base_path / name / "bin" / f"{name}.exe",
                    base_path / name / "bin" / f"{name}.cmd",
                    base_path / "npm" / f"{name}.cmd",
                    base_path / "npm" / f"{name}.exe",
                    base_path / "Programs" / "Antigravity" / "bin" / f"{name}.cmd",
                    base_path / "Programs" / "Antigravity" / "bin" / f"{name}.exe",
                ]
            )
        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / f"{name}.exe",
                home / ".local" / "bin" / f"{name}.cmd",
                home / ".cargo" / "bin" / f"{name}.exe",
            ]
        )
        for path in candidates:
            if path.is_file():
                return str(path)
    return None


def inspect_cli_help(
    executable: str,
    subargs: tuple[str, ...] = ("--help",),
    *,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    key = (executable, subargs)
    if key in _CLI_HELP_CACHE:
        return _CLI_HELP_CACHE[key]
    try:
        proc = run_fn(
            [executable, *subargs],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = f"{proc.stdout or ''}\n{proc.stderr or ''}"
    except Exception:
        text = ""
    _CLI_HELP_CACHE[key] = text
    return text


def _strip_code_fences(text: str) -> str:
    stripped = text.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", stripped, flags=re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else stripped


def _extract_balanced_json_objects(text: str) -> list[dict[str, Any]]:
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    idx = 0
    length = len(text)
    while idx < length:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            obj, end = decoder.raw_decode(text, brace)
            if isinstance(obj, dict):
                found.append(obj)
            idx = max(end, brace + 1)
        except json.JSONDecodeError:
            idx = brace + 1
    return found


def _unwrap_planner_dict(obj: dict[str, Any], *, depth: int = 0) -> dict[str, Any]:
    if depth > 4:
        return obj
    if isinstance(obj.get("items"), list):
        return obj
    for key in ("structured_output", "structuredOutput", "data"):
        val = obj.get(key)
        if isinstance(val, dict) and val:
            return _unwrap_planner_dict(val, depth=depth + 1)
    for key in ("response", "result", "output", "text", "content", "message"):
        val = obj.get(key)
        if isinstance(val, dict) and val:
            unwrapped = _unwrap_planner_dict(val, depth=depth + 1)
            if isinstance(unwrapped.get("items"), list):
                return unwrapped
        elif isinstance(val, str) and val.strip():
            parsed = extract_json_payload(val, _depth=depth + 1)
            if isinstance(parsed.get("items"), list):
                return parsed
    return obj


def extract_json_payload(raw_output: str, *, _depth: int = 0) -> dict[str, Any]:
    """Parse JSON from `agy --output-format json`, `codex exec`, or raw fenced JSON."""
    if _depth > 4:
        raise PlannerError("exceeded JSON unwrap depth while parsing planner response")
    cleaned = _strip_code_fences(raw_output)
    if not cleaned:
        raise PlannerError("planner CLI returned empty output")
    try:
        direct = json.loads(cleaned)
    except json.JSONDecodeError:
        direct = None

    if isinstance(direct, dict):
        if (direct.get("is_error") is True or str(direct.get("status") or "").lower() == "error") and not isinstance(
            direct.get("items"), list
        ):
            err_msg = direct.get("error") or direct.get("message") or direct.get("response") or str(direct)
            raise PlannerError(f"planner CLI returned error envelope: {str(err_msg)[:400]}")
        unwrapped = _unwrap_planner_dict(direct, depth=_depth)
        if isinstance(unwrapped.get("items"), list):
            return unwrapped
        return unwrapped

    objects = _extract_balanced_json_objects(cleaned)
    for candidate in reversed(objects):
        unwrapped = _unwrap_planner_dict(candidate, depth=_depth)
        if isinstance(unwrapped.get("items"), list):
            return unwrapped
    if objects:
        return _unwrap_planner_dict(objects[-1], depth=_depth)
    raise PlannerError(f"planner CLI output did not contain a valid JSON object (preview: {cleaned[:240]!r})")


def parse_trends_keywords(raw: str | Sequence[str], *, max_keywords: int = 10) -> list[str]:
    items = [raw] if isinstance(raw, str) else list(raw)
    split_items: list[str] = []
    for entry in items:
        for part in re.split(r"[,，;；\r\n]+", str(entry or "")):
            cleaned = " ".join(part.split()).strip()
            if cleaned:
                split_items.append(cleaned)
    return normalize_keywords(split_items)[: max(1, int(max_keywords))]


def run_manual_trends_research(
    project_root: Path,
    *,
    keywords: str | Sequence[str],
    geo: str = "US",
    timeframe: str = "today 3-m",
    backend: str = "trendspyg",
    collector: GoogleTrendsCollector | None = None,
    progress=print,
) -> tuple[Path, dict[str, Any], list[str]]:
    """Run an on-demand local Google Trends lookup for user-supplied keywords."""
    clean_keywords = parse_trends_keywords(keywords, max_keywords=10)
    if not clean_keywords:
        raise ValueError("Provide at least one Trends keyword to research.")
    norm_geo = "" if str(geo or "").strip().upper() in {"", "GLOBAL", "WORLDWIDE"} else str(geo).strip().upper()
    progress(
        f"[trends] researching {len(clean_keywords)} keyword(s) ({', '.join(clean_keywords)}) "
        f"in {norm_geo or 'Worldwide'} via {backend}..."
    )
    active_collector = collector or GoogleTrendsCollector(
        cache_dir=project_root / DEFAULT_CACHE_DIR,
        backend=backend,
    )
    report = active_collector.collect(
        keywords=clean_keywords,
        geo=norm_geo,
        timeframe=timeframe,
        include_rss=False,
        include_related=True,
        discovery_categories=[],
    )
    stamp = now_kl_stamp()
    out_path = project_root / "work_io" / "topic_finder" / f"google_trends_manual_{stamp}.json"
    write_json_atomic(report, out_path)
    summary = compact_trends_reports([out_path])
    warnings = [str(w) for w in (report.get("warnings") or []) if str(w).strip()]
    return out_path, summary, warnings


def _build_inline_prompt(
    instructions: str,
    brief: dict[str, Any],
    *,
    enable_web_research: bool = False,
) -> str:
    brief_json = json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
    extra_rules: list[str] = []
    if str(brief.get("user_topic_idea") or "").strip():
        extra_rules.append(
            "USER MANUAL TOPIC MANDATE: The brief includes `user_topic_idea` (may be in Chinese or English). "
            "Treat `user_topic_idea` as the PRIMARY creative direction for every item in this batch. "
            "Conduct deep commercial buyer & positioning analysis around this idea, and create distinct, "
            "non-overlapping sub-concepts, visual compositions, palettes, and buyer use cases centered on it "
            "(while strictly avoiding `existing_themes`, obeying `avoid_topics`, and keeping all Adobe Stock "
            "copy-space, no-text, and no-trademark rules). Write all asset fields (`theme`, `domain`, `palette`, "
            "`prompt`, `negative_prompt`, `icon_1..icon_4`, `research`) in polished commercial English."
        )
    if enable_web_research:
        extra_rules.append(
            "OPTIONAL WEB RESEARCH ENABLED: Before composing the final JSON, you may perform brief read-only "
            "web research on current visual design trends, color palettes, seasonal aesthetics, and commercial "
            "buyer demand for the target topic. NEVER scrape or access stock.adobe.com, NEVER bypass CAPTCHAs, "
            "NEVER run shell commands, and NEVER create or modify any files."
        )
        closing = (
            "Respond with ONLY one valid JSON object matching `output_schema`. "
            "Do NOT wrap it in markdown fences, do NOT run shell commands, and do NOT create or modify any files."
        )
    else:
        closing = (
            "Respond with ONLY one valid JSON object matching `output_schema`. "
            "Do NOT wrap it in markdown fences, do NOT run shell commands, and do NOT create or modify any files."
        )
    parts = [instructions]
    if extra_rules:
        parts.append("\n\n".join(extra_rules))
    parts.append(f"PLANNING BRIEF (JSON):\n{brief_json}")
    parts.append(closing)
    return "\n\n".join(parts)


def _should_use_brief_file(executable: str, inline_prompt: str, brief_mode: str) -> bool:
    if brief_mode == "file":
        return True
    if brief_mode == "inline":
        return False
    # On Windows, .cmd/.bat shims pass through cmd.exe (8191-char limit & newline sensitivity).
    if executable.lower().endswith((".cmd", ".bat")):
        return True
    return len(inline_prompt) > 20000


def _run_cancellable_command(
    cmd: list[str],
    *,
    cwd: str,
    input_text: str | None = None,
    timeout_seconds: int = 300,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    should_stop: Callable[[], bool] | None = None,
) -> subprocess.CompletedProcess[str]:
    if should_stop is not None and should_stop():
        raise PlannerCancelledError("Planning cancelled by user.")
    run_kwargs: dict[str, Any] = {
        "cwd": cwd,
        "capture_output": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout_seconds,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }
    if input_text is not None:
        run_kwargs["input"] = input_text
    else:
        run_kwargs["stdin"] = subprocess.DEVNULL

    if should_stop is None or run_fn is not subprocess.run:
        proc = run_fn(cmd, **run_kwargs)
        if should_stop is not None and should_stop():
            raise PlannerCancelledError("Planning cancelled by user.")
        return proc

    popen_kwargs: dict[str, Any] = {
        "cwd": cwd,
        "stdin": subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "encoding": "utf-8",
        "errors": "replace",
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }
    deadline = time.monotonic() + max(1, int(timeout_seconds))
    pending_input = input_text
    with subprocess.Popen(cmd, **popen_kwargs) as child:
        while True:
            if should_stop():
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=3)
                raise PlannerCancelledError("Planning cancelled by user.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                child.kill()
                stdout, stderr = child.communicate()
                raise subprocess.TimeoutExpired(cmd, timeout_seconds, output=stdout, stderr=stderr)
            try:
                stdout, stderr = child.communicate(input=pending_input, timeout=min(0.25, remaining))
                pending_input = None
                return subprocess.CompletedProcess(cmd, child.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                pending_input = None
                continue


def invoke_agy_planner(
    *,
    project_root: Path,
    inline_prompt: str,
    brief_path: Path,
    schema_path: Path,
    model: str | None = None,
    brief_mode: str = "auto",
    enable_web_research: bool = False,
    executable: str | None = None,
    timeout_seconds: int = 300,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    should_stop: Callable[[], bool] | None = None,
    progress=print,
) -> str:
    exe = executable or discover_cli_executable("agy")
    if not exe:
        raise PlannerError(
            "Antigravity CLI (`agy`) was not found on PATH. Install/configure `agy` or pass `--planner codex`."
        )
    help_text = inspect_cli_help(exe, ("--help",), run_fn=run_fn)
    supports_output_format = ("--output-format" in help_text) or (not help_text)
    supports_json_schema = "--json-schema" in help_text
    supports_model = ("--model" in help_text) or (not help_text)
    supports_disable_slash = "--disable-slash-commands" in help_text

    use_file = _should_use_brief_file(exe, inline_prompt, brief_mode)
    if use_file:
        try:
            rel_brief = brief_path.relative_to(project_root).as_posix()
        except ValueError:
            rel_brief = str(brief_path)
        web_clause = (
            " You may do brief read-only web research on visual trends and commercial demand first, "
            "but never access stock.adobe.com, never bypass CAPTCHAs, never edit/create files, and never run shell commands."
            if enable_web_research
            else " Do not edit or create any files and do not run shell commands."
        )
        prompt_arg = (
            f"Read the planning brief JSON file at {rel_brief} and return ONLY one valid JSON object "
            f"matching its output_schema.{web_clause}"
        )
    else:
        prompt_arg = inline_prompt

    def _build_cmd(include_schema: bool) -> list[str]:
        cmd = [exe]
        if supports_output_format:
            cmd.extend(["--output-format", "json"])
        if supports_disable_slash:
            cmd.append("--disable-slash-commands")
        if model and supports_model:
            cmd.extend(["--model", model])
        if include_schema and supports_json_schema:
            cmd.extend(["--json-schema", str(schema_path)])
        cmd.extend(["-p", prompt_arg])
        return cmd

    cmd = _build_cmd(include_schema=supports_json_schema)
    progress(
        f"[planner] running agy ({'brief-file' if use_file else 'inline'}"
        + (", web-research" if enable_web_research else "")
        + (f", model={model}" if model else "")
        + ")..."
    )
    proc = _run_cancellable_command(
        cmd,
        cwd=str(project_root),
        timeout_seconds=timeout_seconds,
        run_fn=run_fn,
        should_stop=should_stop,
    )

    if proc.returncode != 0 and supports_json_schema:
        combined_err = f"{proc.stderr or ''} {proc.stdout or ''}".lower()
        if any(token in combined_err for token in ("json-schema", "schema", "unknown option", "unexpected argument")):
            progress("[planner] agy rejected --json-schema flag; retrying without --json-schema")
            proc = _run_cancellable_command(
                _build_cmd(include_schema=False),
                cwd=str(project_root),
                timeout_seconds=timeout_seconds,
                run_fn=run_fn,
                should_stop=should_stop,
            )

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise PlannerError(f"agy planner failed (exit {proc.returncode}): {detail[:600]}")
    return proc.stdout or ""


def invoke_codex_planner(
    *,
    project_root: Path,
    inline_prompt: str,
    schema_path: Path,
    model: str | None = None,
    executable: str | None = None,
    timeout_seconds: int = 300,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    should_stop: Callable[[], bool] | None = None,
    progress=print,
) -> str:
    exe = executable or discover_cli_executable("codex")
    if not exe:
        raise PlannerError(
            "OpenAI Codex CLI (`codex`) was not found on PATH. Install/sign in to `codex` or pass `--planner agy`."
        )
    help_text = inspect_cli_help(exe, ("exec", "--help"), run_fn=run_fn)
    supports_ephemeral = "--ephemeral" in help_text
    supports_output_schema = "--output-schema" in help_text
    supports_output_last = "--output-last-message" in help_text

    with tempfile.TemporaryDirectory(prefix="stock-codex-planner-") as tmpdir:
        out_msg_path = Path(tmpdir) / "last_message.json"
        cmd = [exe, "exec", "--sandbox", "read-only"]
        if supports_ephemeral:
            cmd.append("--ephemeral")
        if model:
            cmd.extend(["--model", model])
        if supports_output_schema:
            cmd.extend(["--output-schema", str(schema_path)])
        if supports_output_last:
            cmd.extend(["--output-last-message", str(out_msg_path)])
        cmd.append("-")

        progress(f"[planner] running codex exec (read-only{f', model={model}' if model else ''})...")
        proc = _run_cancellable_command(
            cmd,
            cwd=str(project_root),
            input_text=inline_prompt,
            timeout_seconds=timeout_seconds,
            run_fn=run_fn,
            should_stop=should_stop,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise PlannerError(f"codex planner failed (exit {proc.returncode}): {detail[:600]}")
        if supports_output_last and out_msg_path.is_file():
            content = out_msg_path.read_text(encoding="utf-8").strip()
            if content:
                return content
        return proc.stdout or ""


def _parse_aspect_ratios(raw: str | Sequence[str] | None, *, default: tuple[str, ...]) -> list[str]:
    if not raw:
        return list(default)
    parts: list[str] = []
    items = [raw] if isinstance(raw, str) else list(raw)
    for entry in items:
        for token in str(entry).split(","):
            cleaned = token.strip()
            if cleaned and cleaned not in parts:
                parts.append(cleaned)
    return parts or list(default)


def _assemble_and_validate_image_queue(
    *,
    project_root: Path,
    payload: dict[str, Any],
    image_type: str,
    count: int,
    allowed_aspects: list[str],
    existing_themes: list[str],
    trends_files: list[str],
    planner: str,
    stamp: str,
    user_topic_idea: str = "",
    web_research_enabled: bool = False,
    icons_per_image: int = 4,
) -> dict[str, Any]:
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or len(raw_items) != count:
        got = len(raw_items) if isinstance(raw_items, list) else type(raw_items).__name__
        raise PlannerValidationError(f"expected exactly {count} planned image items, got {got}")

    spec = IMAGE_TYPE_SPECS.get(image_type, IMAGE_TYPE_SPECS["commercial_background"])
    prefix = "TF_MANUAL" if user_topic_idea.strip() else "TF_AGY"
    tag = str(spec["tag"]).upper()
    run_id = f"{prefix}_{tag}_{stamp}"
    generated_at = now_kl_iso()
    assets: list[dict[str, Any]] = []
    batch_themes: list[str] = []

    for idx, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            raise PlannerValidationError(f"items[{idx - 1}] must be an object")
        theme = str(raw.get("theme") or "").strip()
        conflict = find_theme_conflict(theme, [*existing_themes, *batch_themes])
        if conflict is not None:
            raise PlannerValidationError(
                f"items[{idx - 1}] theme {theme!r} overlaps existing/batch theme {conflict!r}"
            )
        batch_themes.append(theme)

        domain = str(raw.get("domain") or spec["default_domain"]).strip()
        palette = str(raw.get("palette") or "").strip()
        if not palette:
            raise PlannerValidationError(f"items[{idx - 1}] is missing a non-empty palette")
        raw_score = raw.get("topic_score", 88)
        try:
            score = int(round(float(raw_score)))
        except (TypeError, ValueError):
            score = 88
        score = max(0, min(100, score))

        research = dict(raw.get("research")) if isinstance(raw.get("research"), dict) else {}
        if image_type != "icon_set":
            research.setdefault("content_style", image_type)
            source_type = str(raw.get("source_type") or "TREND_COMMERCIAL").strip()
            aspect = str(raw.get("aspect_ratio") or allowed_aspects[(idx - 1) % len(allowed_aspects)]).strip()
            if aspect not in VALID_STOCK_ASPECT_RATIOS or aspect not in allowed_aspects:
                raise PlannerValidationError(
                    f"items[{idx - 1}] aspect_ratio {aspect!r} must be one of {allowed_aspects} for {image_type}"
                )
            prompt = str(raw.get("prompt") or "").strip()
            negative_prompt = str(raw.get("negative_prompt") or "").strip()
            if len(prompt) < 40:
                raise PlannerValidationError(f"items[{idx - 1}] prompt is too short ({len(prompt)} chars)")
            if not negative_prompt:
                negative_prompt = "text, letters, numbers, logos, watermarks, brands, human faces"
            asset: dict[str, Any] = {
                "asset_type": "commercial_background",
                "domain": domain,
                "theme": theme,
                "source_type": source_type,
                "topic_score": score,
                "topic_bucket": "APPROVED",
                "palette": palette,
                "status": "APPROVED",
                "topic_finder_version": PLANNER_VERSION,
                "prompt": prompt,
                "negative_prompt": negative_prompt,
                "aspect_ratio": aspect,
                "resolution": "4K",
                "remove_background": False,
                "research": research,
            }
        else:
            source_type = str(raw.get("source_type") or "TREND").strip()
            n_icons = max(2, int(icons_per_image))
            aspect = str(raw.get("aspect_ratio") or allowed_aspects[(idx - 1) % len(allowed_aspects)]).strip()
            if aspect not in VALID_STOCK_ASPECT_RATIOS or aspect not in allowed_aspects:
                raise PlannerValidationError(
                    f"items[{idx - 1}] aspect_ratio {aspect!r} must be one of {allowed_aspects} for icon_set"
                )
            if n_icons == 4 and not isinstance(raw.get("icons"), list):
                icons = [str(raw.get(f"icon_{n}") or "").strip() for n in (1, 2, 3, 4)]
                if any(not icon for icon in icons):
                    raise PlannerValidationError(f"items[{idx - 1}] icon_set requires non-empty icon_1..icon_4")
                if len({icon.lower() for icon in icons}) < 4:
                    raise PlannerValidationError(f"items[{idx - 1}] icon_1..icon_4 must be 4 distinct concepts")
                asset = {
                    "domain": domain,
                    "theme": theme,
                    "source_type": source_type,
                    "topic_score": score,
                    "topic_bucket": "APPROVED",
                    "icon_1": icons[0],
                    "icon_2": icons[1],
                    "icon_3": icons[2],
                    "icon_4": icons[3],
                    "palette": palette,
                    "status": "APPROVED",
                    "topic_finder_version": PLANNER_VERSION,
                    "research": research,
                }
                if aspect != "1:1":
                    asset["aspect_ratio"] = aspect
            else:
                raw_icons = raw.get("icons")
                if isinstance(raw_icons, list):
                    icons = [str(v or "").strip() for v in raw_icons if str(v or "").strip()]
                else:
                    icons = [str(raw.get(f"icon_{n}") or "").strip() for n in range(1, n_icons + 1)]
                    icons = [v for v in icons if v]
                if len(icons) != n_icons:
                    raise PlannerValidationError(
                        f"items[{idx - 1}] icon_set requires exactly {n_icons} non-empty icons, got {len(icons)}"
                    )
                if len({icon.lower() for icon in icons}) < n_icons:
                    raise PlannerValidationError(
                        f"items[{idx - 1}] icon_set requires {n_icons} distinct icon concepts"
                    )
                cols, rows = recommend_icon_grid(n_icons, aspect)
                prompt, negative_prompt = build_icon_set_prompt(
                    theme=theme,
                    icons=icons,
                    palette=palette,
                    aspect_ratio=aspect,
                )
                research["content_style"] = "icon_set"
                research["icons_per_image"] = n_icons
                research["icon_grid"] = f"{cols}x{rows}"
                research["icons"] = icons
                asset = {
                    "asset_type": "commercial_background",
                    "domain": domain,
                    "theme": theme,
                    "source_type": source_type,
                    "topic_score": score,
                    "topic_bucket": "APPROVED",
                    "palette": palette,
                    "status": "APPROVED",
                    "topic_finder_version": PLANNER_VERSION,
                    "prompt": prompt,
                    "negative_prompt": negative_prompt,
                    "aspect_ratio": aspect,
                    "resolution": "4K",
                    "remove_background": False,
                    "research": research,
                }
        assets.append(asset)

    # Emit unnumbered queue so both `run_stock_pipeline.py` and `Adobe Stock Batch Manager`
    # allocate guaranteed unique AST###### IDs atomically from SQLite.
    research_meta: dict[str, Any] = {
        "planner": planner,
        "image_type": image_type,
        "batch_notes": str(payload.get("batch_notes") or "").strip(),
        "trends_files": trends_files,
        "human_review_required": True,
    }
    if user_topic_idea.strip():
        research_meta["user_topic_idea"] = user_topic_idea.strip()
        research_meta["web_research_enabled"] = bool(web_research_enabled)

    queue: dict[str, Any] = {
        "run_id": run_id,
        "topic_finder_version": PLANNER_VERSION,
        "generated_at": generated_at,
        "research": research_meta,
        "assets": assets,
    }

    _validate_unnumbered_image_queue(project_root, queue)
    return queue


def _validate_unnumbered_image_queue(project_root: Path, queue: dict[str, Any]) -> None:
    assets = queue.get("assets")
    if not isinstance(assets, list) or not assets:
        raise PlannerValidationError("Queue must contain at least one asset.")
    provisional = deepcopy(queue)
    for idx, asset in enumerate(provisional["assets"], start=1):
        if not isinstance(asset, dict):
            raise PlannerValidationError(f"assets[{idx - 1}] must be an object.")
        asset["asset_id"] = f"AST{idx:06d}"
    schema_file = project_root / "schemas" / "topic_queue.schema.json"
    if schema_file.is_file():
        schema = json.loads(schema_file.read_text(encoding="utf-8"))
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(provisional)
    validate_topic_queue(provisional)


def validate_and_save_image_queue(
    project_root: Path,
    queue_data: dict[str, Any],
    *,
    output_path: Path | None = None,
    filename_prefix: str = "manual_image",
) -> Path:
    """Validate an edited draft image queue and atomically write it to queues/incoming/."""
    cleaned = deepcopy(queue_data)
    assets = cleaned.get("assets")
    if not isinstance(assets, list) or not assets:
        raise PlannerValidationError("At least one prompt item is required before saving.")

    image_type = str((cleaned.get("research") or {}).get("image_type") or "").strip().lower()
    if image_type not in VALID_IMAGE_TYPES:
        first_type = str(assets[0].get("asset_type") or "").strip().lower()
        image_type = "commercial_background" if first_type == "commercial_background" else "icon_set"

    seen_themes: list[str] = []
    for idx, asset in enumerate(assets, start=1):
        if not isinstance(asset, dict):
            raise PlannerValidationError(f"Item #{idx} must be an object.")
        asset.pop("asset_id", None)
        theme = str(asset.get("theme") or "").strip()
        if not theme:
            raise PlannerValidationError(f"Item #{idx}: Theme cannot be empty.")
        if theme.lower() in {t.lower() for t in seen_themes}:
            raise PlannerValidationError(f"Item #{idx}: Duplicate theme {theme!r} within the same queue.")
        seen_themes.append(theme)
        asset["theme"] = theme
        asset["domain"] = str(asset.get("domain") or "Commercial Background").strip() or "Commercial Background"
        palette = str(asset.get("palette") or "").strip()
        if not palette:
            raise PlannerValidationError(f"Item #{idx} ({theme}): Palette cannot be empty.")
        asset["palette"] = palette

        is_direct = str(asset.get("asset_type") or "").strip().lower() == "commercial_background" or image_type != "icon_set"
        if is_direct:
            aspect = str(asset.get("aspect_ratio") or "16:9").strip()
            if aspect not in VALID_STOCK_ASPECT_RATIOS:
                raise PlannerValidationError(
                    f"Item #{idx} ({theme}): Aspect ratio must be one of {', '.join(VALID_STOCK_ASPECT_RATIOS)}."
                )
            prompt = str(asset.get("prompt") or "").strip()
            if len(prompt) < 20:
                raise PlannerValidationError(f"Item #{idx} ({theme}): Prompt is too short ({len(prompt)} chars).")
            neg = str(asset.get("negative_prompt") or "").strip()
            asset.update(
                asset_type="commercial_background",
                aspect_ratio=aspect,
                resolution="4K",
                remove_background=False,
                prompt=prompt,
                negative_prompt=neg or "text, letters, numbers, logos, watermarks, brands, human faces",
            )
        else:
            icons = [str(asset.get(f"icon_{n}") or "").strip() for n in (1, 2, 3, 4)]
            if any(not icon for icon in icons):
                raise PlannerValidationError(f"Item #{idx} ({theme}): All 4 icon labels (icon_1..icon_4) are required.")
            if len({icon.lower() for icon in icons}) < 4:
                raise PlannerValidationError(f"Item #{idx} ({theme}): icon_1..icon_4 must be 4 distinct concepts.")
            for n, icon in enumerate(icons, start=1):
                asset[f"icon_{n}"] = icon
            aspect = str(asset.get("aspect_ratio") or "1:1").strip()
            if aspect not in VALID_STOCK_ASPECT_RATIOS:
                raise PlannerValidationError(
                    f"Item #{idx} ({theme}): Aspect ratio must be one of {', '.join(VALID_STOCK_ASPECT_RATIOS)}."
                )
            if aspect == "1:1":
                asset.pop("aspect_ratio", None)
            else:
                asset["aspect_ratio"] = aspect

    stamp = now_kl_stamp()
    tag = str(IMAGE_TYPE_SPECS.get(image_type, IMAGE_TYPE_SPECS["commercial_background"])["tag"])
    cleaned["run_id"] = f"TF_MANUAL_{tag.upper()}_{stamp}"
    cleaned["generated_at"] = now_kl_iso()
    cleaned.setdefault("topic_finder_version", PLANNER_VERSION)

    _validate_unnumbered_image_queue(project_root, cleaned)

    if output_path is not None:
        final_out = output_path if output_path.is_absolute() else project_root / output_path
    else:
        final_out = project_root / "queues" / "incoming" / f"{filename_prefix}_{tag}_{stamp}.json"
    write_json_atomic(cleaned, final_out)
    return final_out


def _assemble_and_validate_video_queue(
    *,
    payload: dict[str, Any],
    count: int,
    allowed_aspects: list[str],
    video_model: str,
    video_scale: str,
    default_duration: int,
    next_video_number: int,
    existing_themes: list[str],
    trends_files: list[str],
    planner: str,
    stamp: str,
) -> dict[str, Any]:
    from tools.generate_stock_videos import normalize_and_validate_queue

    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or len(raw_items) != count:
        got = len(raw_items) if isinstance(raw_items, list) else type(raw_items).__name__
        raise PlannerValidationError(f"expected exactly {count} planned video items, got {got}")

    max_dur = MODEL_MAX_DURATION.get(video_model.strip().lower(), 15)
    videos: list[dict[str, Any]] = []
    batch_themes: list[str] = []

    for idx, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            raise PlannerValidationError(f"items[{idx - 1}] must be an object")
        theme = str(raw.get("theme") or "").strip()
        conflict = find_theme_conflict(theme, [*existing_themes, *batch_themes])
        if conflict is not None:
            raise PlannerValidationError(
                f"items[{idx - 1}] theme {theme!r} overlaps existing/batch theme {conflict!r}"
            )
        batch_themes.append(theme)

        aspect = str(raw.get("aspect_ratio") or allowed_aspects[(idx - 1) % len(allowed_aspects)]).strip()
        if aspect not in VALID_VIDEO_ASPECTS or aspect not in allowed_aspects:
            raise PlannerValidationError(
                f"items[{idx - 1}] invalid aspect_ratio {aspect!r}; expected one of {allowed_aspects}"
            )

        raw_dur = raw.get("duration", default_duration)
        try:
            duration = int(raw_dur)
        except (TypeError, ValueError):
            duration = default_duration
        duration = max(5, min(max_dur, duration))

        prompt = str(raw.get("prompt") or "").strip()
        if len(prompt) < 40:
            raise PlannerValidationError(f"items[{idx - 1}] video prompt is too short ({len(prompt)} chars)")

        asset_id = f"VID{next_video_number + idx - 1:06d}"
        videos.append(
            {
                "asset_id": asset_id,
                "theme": theme,
                "category_hint": str(raw.get("category_hint") or "motion_background").strip(),
                "mode": "t2v",
                "model": video_model,
                "aspect_ratio": aspect,
                "duration": duration,
                "scale": video_scale,
                "loop": False,
                "prompt": prompt,
                "trend_signal": str(raw.get("trend_signal") or "").strip(),
                "buyer_use_case": str(raw.get("buyer_use_case") or "").strip(),
            }
        )

    queue: dict[str, Any] = {
        "run_id": f"VID_AGY_{stamp}",
        "planner": planner,
        "planner_version": PLANNER_VERSION,
        "generated_at": now_kl_iso(),
        "notes": str(payload.get("batch_notes") or "").strip(),
        "trends_files": trends_files,
        "videos": videos,
    }
    normalize_and_validate_queue(
        queue,
        queue_dir=Path("."),
        default_model=video_model,
        default_scale=video_scale,
        default_max_credits=None,
        check_files_exist=False,
    )
    return queue


def plan_stock_queue(
    *,
    project_root: Path,
    kind: str,
    image_type: str = "commercial_background",
    count: int | None = None,
    trends_paths: Sequence[Path] = (),
    use_latest_trends: bool = True,
    allow_no_trends: bool = False,
    style_refs_dir: Path | None = None,
    aspect_ratios: str | Sequence[str] | None = None,
    icons_per_image: int = 4,
    video_model: str = DEFAULT_VIDEO_MODEL,
    video_scale: str = DEFAULT_VIDEO_SCALE,
    video_duration: int = 8,
    planner: str = "agy",
    planner_model: str | None = None,
    brief_mode: str = "auto",
    avoid_topics: Sequence[str] = (),
    include_default_avoid: bool = True,
    user_topic_idea: str = "",
    enable_web_research: bool = False,
    extra_instructions: str = "",
    output_path: Path | None = None,
    write_output: bool = True,
    database_path: Path | None = None,
    max_attempts: int = 2,
    max_items_per_call: int = PLANNER_MAX_ITEMS_PER_CALL,
    timeout_seconds: int = 300,
    dry_run_prompt: bool = False,
    executable: str | None = None,
    run_fn: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    should_stop: Callable[[], bool] | None = None,
    progress=print,
) -> PlannerRunResult:
    norm_kind = kind.strip().lower()
    if norm_kind not in VALID_KINDS:
        raise ValueError(f"kind must be one of {VALID_KINDS}, got {kind!r}")
    norm_planner = planner.strip().lower()
    if norm_planner not in VALID_PLANNERS:
        raise ValueError(f"planner must be one of {VALID_PLANNERS}, got {planner!r}")
    if brief_mode not in VALID_BRIEF_MODES:
        raise ValueError(f"brief_mode must be one of {VALID_BRIEF_MODES}, got {brief_mode!r}")

    eff_image_type: str | None = None
    if norm_kind == "image":
        eff_image_type = image_type.strip().lower()
        if eff_image_type not in VALID_IMAGE_TYPES:
            raise ValueError(f"image_type must be one of {VALID_IMAGE_TYPES}, got {image_type!r}")
    else:
        if video_scale.strip().lower() not in VALID_ADOBE_VIDEO_SCALES:
            raise ValueError(f"video_scale must be one of {VALID_ADOBE_VIDEO_SCALES}, got {video_scale!r}")

    eff_count = int(count if count is not None else (4 if norm_kind == "image" else 3))
    if eff_count < 1:
        raise ValueError(f"count must be a positive integer, got {eff_count}")
    eff_icons_per_image = int(icons_per_image)
    if norm_kind == "image" and eff_image_type == "icon_set" and eff_icons_per_image < 2:
        raise ValueError(f"icons_per_image must be >= 2, got {eff_icons_per_image}")
    chunk_limit = max(1, int(max_items_per_call))

    clean_idea = str(user_topic_idea or "").strip()
    if should_stop is not None and should_stop():
        raise PlannerCancelledError("Planning cancelled by user.")

    resolved_trends: list[Path] = []
    for path in trends_paths:
        resolved = path if path.is_absolute() else project_root / path
        if not resolved.is_file():
            raise FileNotFoundError(f"Trends report not found: {resolved}")
        resolved_trends.append(resolved)
    if not resolved_trends and use_latest_trends:
        latest = find_latest_trends_report(project_root, kind=norm_kind)
        if latest is not None:
            resolved_trends.append(latest)
    if not resolved_trends and not allow_no_trends and not clean_idea:
        hint_cmd = (
            "python tools/fetch_google_trends.py --video --backend trendspyg --gprop youtube --geo US"
            if norm_kind == "video"
            else "python tools/fetch_google_trends.py --backend trendspyg --geo US"
        )
        raise FileNotFoundError(
            f"No Google Trends report found for kind={norm_kind} under work_io/topic_finder/. "
            f"Run `{hint_cmd}` first or pass `--allow-no-trends`."
        )

    trends_summary = compact_trends_reports(resolved_trends) if resolved_trends else {
        "sources": [],
        "radar_ranked": [],
        "related_rising": [],
        "category_rising": [],
        "related_top": [],
        "rss_candidates": [],
    }

    eff_style_dir = (
        (style_refs_dir if style_refs_dir.is_absolute() else project_root / style_refs_dir)
        if style_refs_dir is not None
        else project_root / "work_io" / "style_refs" / norm_kind
    )
    style_refs = load_style_refs(eff_style_dir)

    if norm_kind == "image":
        history = collect_image_history(project_root, database_path=database_path)
        existing_themes: list[str] = history["themes"]
        next_video_number = 1
    else:
        history = collect_video_history(project_root)
        existing_themes = history["themes"]
        next_video_number = int(history["next_video_number"])

    if eff_image_type == "icon_set":
        default_aspects: tuple[str, ...] = default_icon_set_aspects(eff_icons_per_image)
    elif eff_image_type is not None:
        default_aspects = tuple(IMAGE_TYPE_SPECS[eff_image_type]["default_aspects"])
    else:
        default_aspects = ("16:9", "9:16")
    allowed_aspects = _parse_aspect_ratios(aspect_ratios, default=default_aspects)
    valid_pool = VALID_VIDEO_ASPECTS if norm_kind == "video" else VALID_STOCK_ASPECT_RATIOS
    bad_aspects = [ratio for ratio in allowed_aspects if ratio not in valid_pool]
    if bad_aspects:
        raise ValueError(f"unsupported aspect_ratio(s) {bad_aspects}; allowed: {', '.join(valid_pool)}")

    combined_avoid: list[str] = []
    if include_default_avoid:
        combined_avoid.extend(DEFAULT_AVOID_TOPICS)
    combined_avoid.extend(str(t).strip() for t in avoid_topics if str(t).strip())

    instructions = _load_prompt_template(
        project_root,
        kind=norm_kind,
        image_type=eff_image_type,
        allowed_aspects=allowed_aspects,
        icons_per_image=eff_icons_per_image,
    )
    stamp = now_kl_stamp()

    briefs_dir = project_root / "work_io" / "topic_finder" / "planner_briefs"
    briefs_dir.mkdir(parents=True, exist_ok=True)
    brief_path = briefs_dir / f"brief_{norm_kind}_{stamp}.json"
    schema_path = briefs_dir / f"schema_{norm_kind}_{stamp}.json"

    chunk_counts: list[int] = []
    remaining_items = eff_count
    while remaining_items > 0:
        batch_n = min(chunk_limit, remaining_items)
        chunk_counts.append(batch_n)
        remaining_items -= batch_n

    def _make_brief_and_schema(sub_count: int, cur_existing: list[str], chunk_idx: int) -> tuple[dict[str, Any], dict[str, Any]]:
        chunk_schema = build_planner_output_schema(
            kind=norm_kind,
            image_type=eff_image_type,
            count=sub_count,
            allowed_aspects=allowed_aspects,
            icons_per_image=eff_icons_per_image,
        )
        chunk_brief: dict[str, Any] = {
            "kind": norm_kind,
            "image_type": eff_image_type,
            "planning_mode": "manual_user_idea" if clean_idea else "autonomous_trends",
            "user_topic_idea": clean_idea,
            "web_research_enabled": bool(enable_web_research),
            "requested_count": sub_count,
            "total_requested_count": eff_count,
            "chunk_index": chunk_idx,
            "total_chunks": len(chunk_counts),
            "allowed_aspect_ratios": allowed_aspects,
            "seasonal_window": _seasonal_window_note(),
            "trends_signals": trends_summary,
            "style_refs": style_refs,
            "avoid_topics": combined_avoid,
            "extra_instructions": extra_instructions.strip(),
            "existing_themes": cur_existing[:120],
            "instructions": instructions,
            "output_schema": chunk_schema,
        }
        if eff_image_type == "icon_set":
            chunk_brief["icons_per_image"] = eff_icons_per_image
        if norm_kind == "video":
            chunk_brief["video_defaults"] = {
                "model": video_model,
                "scale": video_scale,
                "preferred_duration_seconds": video_duration,
            }
        return chunk_brief, chunk_schema

    first_brief, first_schema = _make_brief_and_schema(chunk_counts[0], existing_themes, 1)
    write_json_atomic(first_brief, brief_path)
    write_json_atomic(first_schema, schema_path)
    first_prompt = _build_inline_prompt(
        instructions,
        first_brief,
        enable_web_research=bool(enable_web_research),
    )

    if dry_run_prompt:
        return PlannerRunResult(
            kind=norm_kind,
            image_type=eff_image_type,
            planner=norm_planner,
            output_path=None,
            brief_path=brief_path,
            queue=None,
            trends_files=[p.name for p in resolved_trends],
            style_ref_files=[r["file"] for r in style_refs],
            existing_theme_count=len(existing_themes),
            attempts=0,
            dry_run_prompt=True,
            prompt_preview=first_prompt,
            trends_summary=trends_summary,
            user_topic_idea=clean_idea,
            web_research_enabled=bool(enable_web_research),
        )

    working_existing = list(existing_themes)
    merged_queue: dict[str, Any] | None = None
    accumulated_notes: list[str] = []
    total_attempts = 0
    current_video_num = next_video_number

    for chunk_idx, sub_count in enumerate(chunk_counts, start=1):
        if len(chunk_counts) > 1:
            done_so_far = len((merged_queue or {}).get("assets" if norm_kind == "image" else "videos") or [])
            progress(
                f"[planner] batch {chunk_idx}/{len(chunk_counts)}: planning {sub_count} item(s) "
                f"({done_so_far}/{eff_count} prepared)..."
            )
        chunk_brief, chunk_schema = (
            (first_brief, first_schema)
            if chunk_idx == 1
            else _make_brief_and_schema(sub_count, working_existing, chunk_idx)
        )
        write_json_atomic(chunk_brief, brief_path)
        write_json_atomic(chunk_schema, schema_path)
        chunk_inline_prompt = (
            first_prompt
            if chunk_idx == 1
            else _build_inline_prompt(
                instructions,
                chunk_brief,
                enable_web_research=bool(enable_web_research),
            )
        )

        last_error: Exception | None = None
        repair_feedback: str | None = None
        chunk_queue: dict[str, Any] | None = None

        for attempt in range(1, max(1, max_attempts) + 1):
            if should_stop is not None and should_stop():
                raise PlannerCancelledError("Planning cancelled by user.")
            total_attempts += 1
            attempt_brief = deepcopy(chunk_brief)
            if repair_feedback:
                attempt_brief["repair_feedback"] = (
                    f"Previous attempt failed strict validation: {repair_feedback}. "
                    "Generate completely fresh themes and fix every validation issue."
                )
                write_json_atomic(attempt_brief, brief_path)
                attempt_prompt = _build_inline_prompt(
                    instructions,
                    attempt_brief,
                    enable_web_research=bool(enable_web_research),
                )
            else:
                attempt_prompt = chunk_inline_prompt

            try:
                if norm_planner == "agy":
                    raw_out = invoke_agy_planner(
                        project_root=project_root,
                        inline_prompt=attempt_prompt,
                        brief_path=brief_path,
                        schema_path=schema_path,
                        model=planner_model,
                        brief_mode=brief_mode,
                        enable_web_research=bool(enable_web_research),
                        executable=executable,
                        timeout_seconds=timeout_seconds,
                        run_fn=run_fn,
                        should_stop=should_stop,
                        progress=progress,
                    )
                else:
                    raw_out = invoke_codex_planner(
                        project_root=project_root,
                        inline_prompt=attempt_prompt,
                        schema_path=schema_path,
                        model=planner_model,
                        executable=executable,
                        timeout_seconds=timeout_seconds,
                        run_fn=run_fn,
                        should_stop=should_stop,
                        progress=progress,
                    )

                payload = extract_json_payload(raw_out)
                if norm_kind == "image":
                    chunk_queue = _assemble_and_validate_image_queue(
                        project_root=project_root,
                        payload=payload,
                        image_type=eff_image_type or "commercial_background",
                        count=sub_count,
                        allowed_aspects=allowed_aspects,
                        existing_themes=working_existing,
                        trends_files=[p.name for p in resolved_trends],
                        planner=norm_planner,
                        stamp=stamp,
                        user_topic_idea=clean_idea,
                        web_research_enabled=bool(enable_web_research),
                        icons_per_image=eff_icons_per_image,
                    )
                else:
                    chunk_queue = _assemble_and_validate_video_queue(
                        payload=payload,
                        count=sub_count,
                        allowed_aspects=allowed_aspects,
                        video_model=video_model,
                        video_scale=video_scale.lower(),
                        default_duration=video_duration,
                        next_video_number=current_video_num,
                        existing_themes=working_existing,
                        trends_files=[p.name for p in resolved_trends],
                        planner=norm_planner,
                        stamp=stamp,
                    )
                break
            except PlannerCancelledError:
                raise
            except (PlannerError, PlannerValidationError, ValueError) as exc:
                last_error = exc
                repair_feedback = str(exc)
                progress(f"[planner] attempt {attempt}/{max_attempts} failed: {repair_feedback}")

        if chunk_queue is None:
            raise PlannerError(
                f"Queue planning failed on batch {chunk_idx}/{len(chunk_counts)} "
                f"after {max_attempts} attempt(s): {last_error}"
            )

        if norm_kind == "image":
            chunk_note = str((chunk_queue.get("research") or {}).get("batch_notes") or "").strip()
            if chunk_note:
                accumulated_notes.append(chunk_note)
            new_themes = [str(a.get("theme") or "").strip() for a in chunk_queue["assets"] if a.get("theme")]
            working_existing = [*new_themes, *working_existing]
            if merged_queue is None:
                merged_queue = chunk_queue
            else:
                merged_queue["assets"].extend(chunk_queue["assets"])
        else:
            chunk_note = str(chunk_queue.get("notes") or "").strip()
            if chunk_note:
                accumulated_notes.append(chunk_note)
            new_themes = [str(v.get("theme") or "").strip() for v in chunk_queue["videos"] if v.get("theme")]
            working_existing = [*new_themes, *working_existing]
            current_video_num += sub_count
            if merged_queue is None:
                merged_queue = chunk_queue
            else:
                merged_queue["videos"].extend(chunk_queue["videos"])

    assert merged_queue is not None
    if len(chunk_counts) > 1:
        combined_note = " | ".join(dict.fromkeys(accumulated_notes))
        if norm_kind == "image":
            merged_queue["research"]["batch_notes"] = combined_note
            _validate_unnumbered_image_queue(project_root, merged_queue)
        else:
            merged_queue["notes"] = combined_note

    final_out: Path | None = None
    if write_output:
        if output_path is not None:
            final_out = output_path if output_path.is_absolute() else project_root / output_path
        elif norm_kind == "image":
            tag = str(IMAGE_TYPE_SPECS[eff_image_type or "commercial_background"]["tag"])
            prefix = "manual_image" if clean_idea else "agy_image"
            final_out = project_root / "queues" / "incoming" / f"{prefix}_{tag}_{stamp}.json"
        else:
            final_out = project_root / "queues" / "video" / f"agy_video_{stamp}.json"
        write_json_atomic(merged_queue, final_out)

    return PlannerRunResult(
        kind=norm_kind,
        image_type=eff_image_type,
        planner=norm_planner,
        output_path=final_out,
        brief_path=brief_path,
        queue=merged_queue,
        trends_files=[p.name for p in resolved_trends],
        style_ref_files=[r["file"] for r in style_refs],
        existing_theme_count=len(existing_themes),
        attempts=total_attempts,
        trends_summary=trends_summary,
        user_topic_idea=clean_idea,
        web_research_enabled=bool(enable_web_research),
    )
