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

from .cli_usage import (
    CliUsageTracker,
    compact_queue_usage_meta,
    parse_agy_output_usage,
    parse_codex_output_usage,
)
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
VALID_REMIX_MODES = ("batch_swap", "style_expand")
VALID_PALETTE_MODES = ("adapt_tone", "lock_exact")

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
    remix_source_file: str = ""
    remix_mode: str = ""
    remix_palette_mode: str = ""
    usage_report: dict[str, Any] | None = None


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


def list_remixable_queue_files(project_root: Path, *, kind: str = "image") -> list[Path]:
    """List existing image or video queue JSONs suitable as style-locked remix sources."""
    norm_kind = kind.strip().lower()
    rel_dirs = ("queues/video",) if norm_kind == "video" else ("queues/incoming", "queues/production")
    found: list[Path] = []
    seen: set[Path] = set()
    for rel in rel_dirs:
        folder = project_root / rel
        if not folder.is_dir():
            continue
        for path in folder.rglob("*.json"):
            if not path.is_file() or path.name.casefold().endswith(".example.json"):
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(path)
    found.sort(key=lambda p: (p.stat().st_mtime, p.name.casefold()), reverse=True)
    return found


def parse_remix_item_indices(spec: str | Sequence[int] | None, total: int) -> list[int]:
    """Parse 1-based item selector ('all', '1', '1,3,5-7', '#2 · ...', or [1, 3])."""
    if total < 1:
        raise ValueError("Source queue contains no items.")
    if spec is None:
        return list(range(1, total + 1))
    if isinstance(spec, str):
        cleaned = spec.strip()
        if not cleaned or cleaned.lower() in {"all", "*", "全部", "全部条目"}:
            return list(range(1, total + 1))
        m_dropdown = re.match(r"^#\s*(\d+)\s*·", cleaned)
        if m_dropdown:
            idx = int(m_dropdown.group(1))
            if not 1 <= idx <= total:
                raise ValueError(f"Selected item #{idx} is out of range (1..{total}).")
            return [idx]
        result: list[int] = []
        for token in re.split(r"[,，;；\s]+", cleaned):
            part = token.strip().lstrip("#")
            if not part:
                continue
            if "-" in part:
                bounds = part.split("-", 1)
                if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                    raise ValueError(f"Invalid item range {token!r}; use numbers like '1', '1,3', or '1-4'.")
                start, end = int(bounds[0]), int(bounds[1])
                if start > end or start < 1 or end > total:
                    raise ValueError(f"Item range {token!r} is out of range (1..{total}).")
                for n in range(start, end + 1):
                    if n not in result:
                        result.append(n)
            elif part.isdigit():
                n = int(part)
                if not 1 <= n <= total:
                    raise ValueError(f"Item #{n} is out of range (1..{total}).")
                if n not in result:
                    result.append(n)
            else:
                raise ValueError(f"Invalid item selector {token!r}; use 'all', '1', '1,3', or '1-4'.")
        if not result:
            raise ValueError("No valid item indices specified.")
        return result

    result = []
    for raw in spec:
        n = int(raw)
        if not 1 <= n <= total:
            raise ValueError(f"Item #{n} is out of range (1..{total}).")
        if n not in result:
            result.append(n)
    if not result:
        raise ValueError("No valid item indices specified.")
    return result


def _extract_art_direction_from_item(item: dict[str, Any], queue_research: dict[str, Any]) -> str:
    research = item.get("research") if isinstance(item.get("research"), dict) else {}
    for key in ("art_direction", "art_style", "style"):
        val = str(research.get(key) or "").strip()
        if val:
            return val
    prompt = str(item.get("prompt") or "")
    m = re.search(r"Art Direction\s*:\s*([^\r\n]+)", prompt, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    top_dir = str(queue_research.get("creative_direction") or "").strip()
    if top_dir:
        return top_dir
    return ""


def _extract_icons_from_item(item: dict[str, Any]) -> list[str]:
    research = item.get("research") if isinstance(item.get("research"), dict) else {}
    if isinstance(research.get("icons"), list):
        icons = [str(v or "").strip() for v in research["icons"] if str(v or "").strip()]
        if icons:
            return icons
    legacy = [str(item.get(f"icon_{n}") or "").strip() for n in (1, 2, 3, 4)]
    return [v for v in legacy if v]


def load_remix_source_queue(path: Path) -> dict[str, Any]:
    """Load any existing image queue, Finder candidate list, or video queue for style-locked remix."""
    resolved = path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Remix source JSON not found: {resolved}")
    try:
        doc = json.loads(resolved.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Failed to parse remix source JSON {resolved.name}: {exc}") from exc

    queue_research: dict[str, Any] = {}
    run_id = ""
    if isinstance(doc, list):
        kind = "image"
        raw_items = [entry for entry in doc if isinstance(entry, dict)]
        run_id = f"FINDER_{resolved.stem}"
    elif isinstance(doc, dict) and isinstance(doc.get("assets"), list):
        kind = "image"
        raw_items = [entry for entry in doc["assets"] if isinstance(entry, dict)]
        queue_research = doc.get("research") if isinstance(doc.get("research"), dict) else {}
        run_id = str(doc.get("run_id") or resolved.stem)
    elif isinstance(doc, dict) and isinstance(doc.get("videos"), list):
        kind = "video"
        raw_items = [entry for entry in doc["videos"] if isinstance(entry, dict)]
        run_id = str(doc.get("run_id") or resolved.stem)
    else:
        raise ValueError(
            f"Unsupported queue JSON format in {resolved.name}: expected an object with 'assets' or 'videos', "
            "or a Finder candidate array."
        )

    if not raw_items:
        raise ValueError(f"Remix source JSON {resolved.name} contains no items.")

    normalized_items: list[dict[str, Any]] = []
    aspect_list: list[str] = []
    icon_counts: list[int] = []
    content_styles: list[str] = []

    for idx, raw in enumerate(raw_items, start=1):
        research = raw.get("research") if isinstance(raw.get("research"), dict) else {}
        icons = _extract_icons_from_item(raw) if kind == "image" else []
        if icons:
            icon_counts.append(len(icons))
        default_aspect = "1:1" if (kind == "image" and icons and not raw.get("aspect_ratio")) else "16:9"
        aspect = str(raw.get("aspect_ratio") or default_aspect).strip() or default_aspect
        if aspect not in aspect_list:
            aspect_list.append(aspect)
        content_style = str(research.get("content_style") or "").strip().lower()
        if content_style in VALID_IMAGE_TYPES and content_style not in content_styles:
            content_styles.append(content_style)
        art_dir = _extract_art_direction_from_item(raw, queue_research) if kind == "image" else ""
        copy_space = str(research.get("copy_space") or "").strip() if kind == "image" else ""
        buyer_use = str(
            research.get("buyer_use_case") or raw.get("buyer_use_case") or ""
        ).strip()
        normalized_items.append(
            {
                "index": idx,
                "asset_id": str(raw.get("asset_id") or raw.get("candidate_id") or "").strip(),
                "theme": str(raw.get("theme") or f"Item #{idx}").strip(),
                "domain": str(raw.get("domain") or raw.get("category_hint") or "").strip(),
                "asset_type": str(
                    raw.get("asset_type") or ("icon_set" if icons else ("video" if kind == "video" else "commercial_background"))
                ).strip(),
                "aspect_ratio": aspect,
                "palette": str(raw.get("palette") or "").strip(),
                "art_direction": art_dir,
                "copy_space": copy_space,
                "prompt": str(raw.get("prompt") or "").strip(),
                "negative_prompt": str(raw.get("negative_prompt") or "").strip(),
                "icons": icons,
                "source_type": str(raw.get("source_type") or "").strip(),
                "buyer_use_case": buyer_use,
                "duration": raw.get("duration"),
                "category_hint": str(raw.get("category_hint") or "").strip(),
            }
        )

    detected_image_type: str | None = None
    detected_icons_per_image = 4
    if kind == "image":
        top_type = str(queue_research.get("image_type") or "").strip().lower()
        if top_type in VALID_IMAGE_TYPES:
            detected_image_type = top_type
        elif content_styles:
            detected_image_type = content_styles[0]
        elif all(bool(item["icons"]) for item in normalized_items):
            detected_image_type = "icon_set"
        else:
            detected_image_type = "commercial_background"
        if icon_counts:
            detected_icons_per_image = max(2, icon_counts[0])

    sample_style = next((item["art_direction"] for item in normalized_items if item["art_direction"]), "")
    if not sample_style and detected_image_type == "icon_set":
        sample_style = f"2D 扁平极简商业图标集（每张 {detected_icons_per_image} 格）"
    ratios_str = "/".join(aspect_list) if aspect_list else "16:9"
    style_summary = f"{len(normalized_items)} 条 · 画幅 {ratios_str}"
    if sample_style:
        short_style = sample_style if len(sample_style) <= 90 else sample_style[:87].rstrip() + "…"
        style_summary += f" · 画风：{short_style}"

    return {
        "path": str(resolved),
        "file_name": resolved.name,
        "kind": kind,
        "run_id": run_id,
        "detected_image_type": detected_image_type,
        "detected_icons_per_image": detected_icons_per_image,
        "aspect_ratios": aspect_list,
        "item_count": len(normalized_items),
        "items": normalized_items,
        "style_summary": style_summary,
    }


def select_remix_source_items(
    loaded_source: dict[str, Any],
    item_indices: str | Sequence[int] | None = None,
) -> list[dict[str, Any]]:
    items = loaded_source.get("items") or []
    indices = parse_remix_item_indices(item_indices, len(items))
    return [items[idx - 1] for idx in indices]


def _compact_remix_source_item(item: dict[str, Any], *, kind: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "source_index": item["index"],
        "theme": item["theme"],
        "aspect_ratio": item["aspect_ratio"],
    }
    if item.get("asset_id"):
        out["source_asset_id"] = item["asset_id"]
    if item.get("domain"):
        out["domain"] = item["domain"]
    if item.get("palette"):
        out["palette"] = item["palette"]
    if item.get("art_direction"):
        out["art_direction"] = item["art_direction"]
    if item.get("copy_space"):
        out["copy_space"] = item["copy_space"]
    if item.get("prompt"):
        out["prompt"] = item["prompt"]
    if item.get("negative_prompt"):
        out["negative_prompt"] = item["negative_prompt"]
    if item.get("icons"):
        out["icons"] = list(item["icons"])
    if item.get("buyer_use_case"):
        out["buyer_use_case"] = item["buyer_use_case"]
    if kind == "video":
        if item.get("category_hint"):
            out["category_hint"] = item["category_hint"]
        if item.get("duration"):
            out["duration"] = item["duration"]
    return out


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
    style_remix = brief.get("style_remix")
    if isinstance(style_remix, dict) and style_remix:
        mode = str(style_remix.get("mode") or "batch_swap")
        palette_mode = str(style_remix.get("palette_mode") or "adapt_tone")
        keep_aspect = bool(style_remix.get("keep_source_aspect_ratio"))
        if mode == "batch_swap":
            mode_rule = (
                "REMIX MODE — 1:1 BATCH SWAP (`batch_swap`): Produce EXACTLY one remixed output item for each "
                "entry in `style_remix.source_items`, in the EXACT SAME ORDER (`items[i]` remixes "
                "`style_remix.source_items[i]`). "
                + (
                    "Strictly preserve each source item's exact `aspect_ratio` on the corresponding output item."
                    if keep_aspect
                    else "Adapt each remixed composition smoothly to the requested `allowed_aspect_ratios` while keeping the same visual style grammar."
                )
            )
        else:
            mode_rule = (
                "REMIX MODE — STYLE TEMPLATE EXPANSION (`style_expand`): Treat `style_remix.source_items` as the "
                "locked art-direction master template. Create `requested_count` completely distinct, non-overlapping "
                "commercial concepts centered on `style_remix.swap_instruction` that look like an authentic visual "
                "series produced by the exact same illustrator/art director."
            )
        if palette_mode == "lock_exact":
            palette_rule = (
                "PALETTE LOCK (`lock_exact`): Strictly preserve the EXACT source `palette` colors, hue family, "
                "and tonal balance from `style_remix.source_items`, changing only the theme, subject/objects, and "
                "contextual props."
            )
        else:
            palette_rule = (
                "PALETTE TONE ADAPTATION (`adapt_tone`): Harmoniously adapt hue accents to fit the new theme, "
                "object, or holiday requested in `swap_instruction` (for example, shifting Christmas deep spruce/red "
                "to Valentine's dusty rose/muted burgundy), while strictly preserving the source's saturation level, "
                "muted/matte value range, paper warmth, and understated commercial restraint."
            )
        extra_rules.append(
            "STYLE-LOCKED JSON REMIX MANDATE: The brief includes `style_remix` with reference item(s) from an "
            "existing approved queue JSON and a `swap_instruction` (may be in Chinese or English).\n"
            "1. LOCKED ART STYLE (DO NOT DRIFT): Strictly preserve the source item(s)' visual medium, surface/paper/"
            "material texture, brushwork or paper-cut edge grammar, lighting direction and softness, perspective, "
            "and overall copy-space / composition discipline.\n"
            "2. COHERENT SUBJECT & THEME SWAP (ADOBE STOCK DISTINCTNESS): Genuinely replace the subject/object(s), "
            "holiday/season, setting cues, and supporting props to fulfill `style_remix.swap_instruction` (e.g., "
            "when changing cat to dog, also swap cat accessories for believable dog accessories; when changing "
            "Christmas to Valentine's Day, replace spruce/pinecones/winter berries with romantic botanical/craft "
            "elements). Never do a lazy single-word find-and-replace that leaves mismatched props or risks Adobe "
            "Stock 'similar content' rejection.\n"
            "3. FULL-FIELD CLEAN REWRITE: Rewrite EVERY field (`theme`, `domain`, `palette`, `prompt`, "
            "`negative_prompt`, `icon_1..icon_4` or `icons`, and `research` including `buyer_persona`, "
            "`buyer_use_case`, `differentiation_reason`, `art_direction`, `copy_space`, `metadata_seed_keywords`) "
            "in polished commercial English so ZERO stale nouns or negative-prompt words from the old topic leak "
            "through.\n"
            "4. " + mode_rule + "\n"
            "5. " + palette_rule + "\n"
            "6. DEDUPLICATION & SAFETY: Never repeat any source item's original `theme` or any entry in "
            "`existing_themes`. If `swap_instruction` explicitly requests a legal commercial subject (such as "
            "pets/dogs/flowers/holidays), follow the user's subject while strictly keeping zero readable text, "
            "letters, numbers, brand logos, trademarks, watermarks, copyrighted characters, or identifiable real people."
        )
    elif str(brief.get("user_topic_idea") or "").strip():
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
    usage_sink: list[dict[str, Any]] | None = None,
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
    started = time.monotonic()
    proc = _run_cancellable_command(
        cmd,
        cwd=str(project_root),
        timeout_seconds=timeout_seconds,
        run_fn=run_fn,
        should_stop=should_stop,
    )
    wall_s = time.monotonic() - started

    if proc.returncode != 0 and supports_json_schema:
        combined_err = f"{proc.stderr or ''} {proc.stdout or ''}".lower()
        if any(token in combined_err for token in ("json-schema", "schema", "unknown option", "unexpected argument")):
            progress("[planner] agy rejected --json-schema flag; retrying without --json-schema")
            started = time.monotonic()
            proc = _run_cancellable_command(
                _build_cmd(include_schema=False),
                cwd=str(project_root),
                timeout_seconds=timeout_seconds,
                run_fn=run_fn,
                should_stop=should_stop,
            )
            wall_s = time.monotonic() - started

    parsed_usage = parse_agy_output_usage(
        proc.stdout or "",
        requested_model=model or "",
        wall_seconds=wall_s,
        prompt_chars=len(prompt_arg),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if usage_sink is not None:
            parsed_usage["status"] = "failed"
            parsed_usage["error"] = detail[:400]
            usage_sink.append(parsed_usage)
        raise PlannerError(f"agy planner failed (exit {proc.returncode}): {detail[:600]}")
    if usage_sink is not None:
        parsed_usage["status"] = "succeeded"
        usage_sink.append(parsed_usage)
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
    usage_sink: list[dict[str, Any]] | None = None,
) -> str:
    exe = executable or discover_cli_executable("codex")
    if not exe:
        raise PlannerError(
            "OpenAI Codex CLI (`codex`) was not found on PATH. Install/sign in to `codex` or pass `--planner agy`."
        )
    help_text = inspect_cli_help(exe, ("exec", "--help"), run_fn=run_fn)
    supports_ephemeral = "--ephemeral" in help_text
    supports_json = "--json" in help_text
    supports_output_schema = "--output-schema" in help_text
    supports_output_last = "--output-last-message" in help_text

    with tempfile.TemporaryDirectory(prefix="stock-codex-planner-") as tmpdir:
        out_msg_path = Path(tmpdir) / "last_message.json"

        def _build_cmd(include_json: bool) -> list[str]:
            cmd = [exe, "exec", "--sandbox", "read-only"]
            if supports_ephemeral:
                cmd.append("--ephemeral")
            if include_json:
                cmd.append("--json")
            if model:
                cmd.extend(["--model", model])
            if supports_output_schema:
                cmd.extend(["--output-schema", str(schema_path)])
            if supports_output_last:
                cmd.extend(["--output-last-message", str(out_msg_path)])
            cmd.append("-")
            return cmd

        progress(f"[planner] running codex exec (read-only{f', model={model}' if model else ''})...")
        started = time.monotonic()
        proc = _run_cancellable_command(
            _build_cmd(include_json=supports_json),
            cwd=str(project_root),
            input_text=inline_prompt,
            timeout_seconds=timeout_seconds,
            run_fn=run_fn,
            should_stop=should_stop,
        )
        wall_s = time.monotonic() - started

        if proc.returncode != 0 and supports_json:
            combined_err = f"{proc.stderr or ''} {proc.stdout or ''}".lower()
            if any(token in combined_err for token in ("unknown option", "unexpected argument", "unrecognized", "--json")):
                progress("[planner] codex rejected --json flag; retrying without --json")
                started = time.monotonic()
                proc = _run_cancellable_command(
                    _build_cmd(include_json=False),
                    cwd=str(project_root),
                    input_text=inline_prompt,
                    timeout_seconds=timeout_seconds,
                    run_fn=run_fn,
                    should_stop=should_stop,
                )
                wall_s = time.monotonic() - started

        last_msg = ""
        if supports_output_last and out_msg_path.is_file():
            last_msg = out_msg_path.read_text(encoding="utf-8").strip()

        parsed_usage, extracted_text = parse_codex_output_usage(
            proc.stdout or "",
            proc.stderr or "",
            final_text=last_msg,
            requested_model=model or "",
            wall_seconds=wall_s,
            prompt_chars=len(inline_prompt),
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            if usage_sink is not None:
                parsed_usage["status"] = "failed"
                parsed_usage["error"] = detail[:400]
                usage_sink.append(parsed_usage)
            raise PlannerError(f"codex planner failed (exit {proc.returncode}): {detail[:600]}")
        if usage_sink is not None:
            parsed_usage["status"] = "succeeded"
            usage_sink.append(parsed_usage)
        if extracted_text:
            return extracted_text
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
    remix_context: dict[str, Any] | None = None,
    source_items_for_chunk: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or len(raw_items) != count:
        got = len(raw_items) if isinstance(raw_items, list) else type(raw_items).__name__
        raise PlannerValidationError(f"expected exactly {count} planned image items, got {got}")

    spec = IMAGE_TYPE_SPECS.get(image_type, IMAGE_TYPE_SPECS["commercial_background"])
    prefix = "TF_REMIX" if remix_context else ("TF_MANUAL" if user_topic_idea.strip() else "TF_AGY")
    tag = str(spec["tag"]).upper()
    run_id = f"{prefix}_{tag}_{stamp}"
    generated_at = now_kl_iso()
    assets: list[dict[str, Any]] = []
    batch_themes: list[str] = []
    enforce_per_item_aspect = bool(
        remix_context
        and remix_context.get("mode") == "batch_swap"
        and remix_context.get("keep_source_aspect_ratio")
        and source_items_for_chunk
        and len(source_items_for_chunk) == count
    )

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
        for stale_key in ("asset_id", "original_asset_id", "previous_asset_id"):
            research.pop(stale_key, None)
        expected_aspect: str | None = None
        if remix_context:
            if remix_context.get("mode") == "batch_swap" and source_items_for_chunk and idx - 1 < len(source_items_for_chunk):
                src_item = source_items_for_chunk[idx - 1]
                research["remixed_from"] = {
                    "source_file": remix_context["source_file"],
                    "source_index": src_item.get("index"),
                    "source_asset_id": src_item.get("asset_id") or "",
                    "source_theme": src_item.get("theme") or "",
                    "mode": "batch_swap",
                }
                if enforce_per_item_aspect and src_item.get("aspect_ratio") in VALID_STOCK_ASPECT_RATIOS:
                    expected_aspect = str(src_item["aspect_ratio"])
            else:
                research["remixed_from"] = {
                    "source_file": remix_context["source_file"],
                    "source_indices": list(remix_context.get("source_item_indices") or []),
                    "mode": str(remix_context.get("mode") or "style_expand"),
                }

        if image_type != "icon_set":
            research.setdefault("content_style", image_type)
            source_type = str(raw.get("source_type") or "TREND_COMMERCIAL").strip()
            aspect = str(raw.get("aspect_ratio") or expected_aspect or allowed_aspects[(idx - 1) % len(allowed_aspects)]).strip()
            if aspect not in VALID_STOCK_ASPECT_RATIOS or aspect not in allowed_aspects:
                raise PlannerValidationError(
                    f"items[{idx - 1}] aspect_ratio {aspect!r} must be one of {allowed_aspects} for {image_type}"
                )
            if expected_aspect and aspect != expected_aspect:
                raise PlannerValidationError(
                    f"items[{idx - 1}] aspect_ratio {aspect!r} must match source item aspect_ratio {expected_aspect!r}"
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
            aspect = str(raw.get("aspect_ratio") or expected_aspect or allowed_aspects[(idx - 1) % len(allowed_aspects)]).strip()
            if aspect not in VALID_STOCK_ASPECT_RATIOS or aspect not in allowed_aspects:
                raise PlannerValidationError(
                    f"items[{idx - 1}] aspect_ratio {aspect!r} must be one of {allowed_aspects} for icon_set"
                )
            if expected_aspect and aspect != expected_aspect:
                raise PlannerValidationError(
                    f"items[{idx - 1}] aspect_ratio {aspect!r} must match source item aspect_ratio {expected_aspect!r}"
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
    if remix_context:
        research_meta["remix"] = {
            "source_file": remix_context["source_file"],
            "source_run_id": remix_context.get("source_run_id", ""),
            "mode": remix_context["mode"],
            "palette_mode": remix_context["palette_mode"],
            "swap_instruction": remix_context["swap_instruction"],
            "source_item_indices": list(remix_context.get("source_item_indices") or []),
        }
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
        if isinstance(asset.get("research"), dict):
            for stale_key in ("asset_id", "original_asset_id", "previous_asset_id"):
                asset["research"].pop(stale_key, None)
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
    is_remix = bool((cleaned.get("research") or {}).get("remix"))
    run_prefix = "TF_REMIX" if is_remix else "TF_MANUAL"
    eff_prefix = "remix_image" if (is_remix and filename_prefix == "manual_image") else filename_prefix
    cleaned["run_id"] = f"{run_prefix}_{tag.upper()}_{stamp}"
    cleaned["generated_at"] = now_kl_iso()
    cleaned.setdefault("topic_finder_version", PLANNER_VERSION)

    _validate_unnumbered_image_queue(project_root, cleaned)

    if output_path is not None:
        final_out = output_path if output_path.is_absolute() else project_root / output_path
    else:
        final_out = project_root / "queues" / "incoming" / f"{eff_prefix}_{tag}_{stamp}.json"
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
    remix_context: dict[str, Any] | None = None,
    source_items_for_chunk: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from tools.generate_stock_videos import normalize_and_validate_queue

    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or len(raw_items) != count:
        got = len(raw_items) if isinstance(raw_items, list) else type(raw_items).__name__
        raise PlannerValidationError(f"expected exactly {count} planned video items, got {got}")

    max_dur = MODEL_MAX_DURATION.get(video_model.strip().lower(), 15)
    videos: list[dict[str, Any]] = []
    batch_themes: list[str] = []
    enforce_per_item_aspect = bool(
        remix_context
        and remix_context.get("mode") == "batch_swap"
        and remix_context.get("keep_source_aspect_ratio")
        and source_items_for_chunk
        and len(source_items_for_chunk) == count
    )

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

        expected_aspect: str | None = None
        if enforce_per_item_aspect and source_items_for_chunk:
            src_ratio = str(source_items_for_chunk[idx - 1].get("aspect_ratio") or "").strip()
            if src_ratio in VALID_VIDEO_ASPECTS:
                expected_aspect = src_ratio

        aspect = str(raw.get("aspect_ratio") or expected_aspect or allowed_aspects[(idx - 1) % len(allowed_aspects)]).strip()
        if aspect not in VALID_VIDEO_ASPECTS or aspect not in allowed_aspects:
            raise PlannerValidationError(
                f"items[{idx - 1}] invalid aspect_ratio {aspect!r}; expected one of {allowed_aspects}"
            )
        if expected_aspect and aspect != expected_aspect:
            raise PlannerValidationError(
                f"items[{idx - 1}] aspect_ratio {aspect!r} must match source item aspect_ratio {expected_aspect!r}"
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
        video_entry: dict[str, Any] = {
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
        if remix_context and remix_context.get("mode") == "batch_swap" and source_items_for_chunk and idx - 1 < len(source_items_for_chunk):
            src_item = source_items_for_chunk[idx - 1]
            video_entry["remixed_from"] = {
                "source_file": remix_context["source_file"],
                "source_index": src_item.get("index"),
                "source_asset_id": src_item.get("asset_id") or "",
                "source_theme": src_item.get("theme") or "",
            }
        videos.append(video_entry)

    queue: dict[str, Any] = {
        "run_id": f"{'VID_REMIX' if remix_context else 'VID_AGY'}_{stamp}",
        "planner": planner,
        "planner_version": PLANNER_VERSION,
        "generated_at": now_kl_iso(),
        "notes": str(payload.get("batch_notes") or "").strip(),
        "trends_files": trends_files,
        "videos": videos,
    }
    if remix_context:
        queue["remix"] = {
            "source_file": remix_context["source_file"],
            "source_run_id": remix_context.get("source_run_id", ""),
            "mode": remix_context["mode"],
            "palette_mode": remix_context["palette_mode"],
            "swap_instruction": remix_context["swap_instruction"],
            "source_item_indices": list(remix_context.get("source_item_indices") or []),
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
    image_type: str | None = None,
    count: int | None = None,
    trends_paths: Sequence[Path] = (),
    use_latest_trends: bool = True,
    allow_no_trends: bool = False,
    style_refs_dir: Path | None = None,
    aspect_ratios: str | Sequence[str] | None = None,
    icons_per_image: int | None = None,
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
    remix_from: Path | None = None,
    remix_mode: str = "batch_swap",
    remix_item_indices: str | Sequence[int] | None = None,
    remix_instruction: str = "",
    remix_palette_mode: str = "adapt_tone",
    remix_keep_aspect: bool = True,
    output_path: Path | None = None,
    write_output: bool = True,
    record_usage: bool = True,
    usage_summary_out: Path | None = None,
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

    clean_idea = str(user_topic_idea or "").strip()
    remix_source: dict[str, Any] | None = None
    selected_remix_items: list[dict[str, Any]] = []
    remix_context: dict[str, Any] | None = None
    norm_remix_mode = ""
    norm_palette_mode = ""

    if remix_from is not None:
        norm_remix_mode = str(remix_mode or "batch_swap").strip().lower()
        if norm_remix_mode not in VALID_REMIX_MODES:
            raise ValueError(f"remix_mode must be one of {VALID_REMIX_MODES}, got {remix_mode!r}")
        norm_palette_mode = str(remix_palette_mode or "adapt_tone").strip().lower()
        if norm_palette_mode not in VALID_PALETTE_MODES:
            raise ValueError(f"remix_palette_mode must be one of {VALID_PALETTE_MODES}, got {remix_palette_mode!r}")
        resolved_remix = remix_from if remix_from.is_absolute() else project_root / remix_from
        remix_source = load_remix_source_queue(resolved_remix)
        if remix_source["kind"] != norm_kind:
            raise ValueError(
                f"Remix source {remix_source['file_name']} is a {remix_source['kind']} queue, "
                f"cannot remix with kind={norm_kind!r}."
            )
        eff_swap_instruction = str(remix_instruction or "").strip() or clean_idea
        if not eff_swap_instruction:
            raise ValueError(
                "Style-locked remix requires a theme/object swap instruction "
                "(e.g. '猫变成狗' or 'Christmas -> Valentine\\'s Day')."
            )
        selected_remix_items = select_remix_source_items(remix_source, remix_item_indices)
        if norm_remix_mode == "batch_swap" and count is not None:
            req_n = int(count)
            if req_n < 1:
                raise ValueError(f"count must be a positive integer, got {req_n}")
            if req_n > len(selected_remix_items):
                raise ValueError(
                    f"batch_swap mode is 1:1 with the {len(selected_remix_items)} selected source item(s); "
                    f"use remix_mode='style_expand' to generate {req_n} new items in the same style."
                )
            selected_remix_items = selected_remix_items[:req_n]
        remix_context = {
            "source_file": remix_source["file_name"],
            "source_run_id": remix_source["run_id"],
            "mode": norm_remix_mode,
            "palette_mode": norm_palette_mode,
            "swap_instruction": eff_swap_instruction,
            "source_item_indices": [int(item["index"]) for item in selected_remix_items],
            "keep_source_aspect_ratio": bool(remix_keep_aspect and not aspect_ratios),
        }

    eff_image_type: str | None = None
    if norm_kind == "image":
        chosen_type = image_type if image_type is not None else (
            (remix_source or {}).get("detected_image_type") or "commercial_background"
        )
        eff_image_type = chosen_type.strip().lower()
        if eff_image_type not in VALID_IMAGE_TYPES:
            raise ValueError(f"image_type must be one of {VALID_IMAGE_TYPES}, got {chosen_type!r}")
    else:
        if video_scale.strip().lower() not in VALID_ADOBE_VIDEO_SCALES:
            raise ValueError(f"video_scale must be one of {VALID_ADOBE_VIDEO_SCALES}, got {video_scale!r}")

    if remix_context is not None and norm_remix_mode == "batch_swap":
        eff_count = len(selected_remix_items)
    else:
        eff_count = int(count if count is not None else (4 if norm_kind == "image" else 3))
    if eff_count < 1:
        raise ValueError(f"count must be a positive integer, got {eff_count}")

    if icons_per_image is not None:
        eff_icons_per_image = int(icons_per_image)
    elif remix_source is not None and eff_image_type == "icon_set":
        eff_icons_per_image = int(remix_source.get("detected_icons_per_image") or 4)
    else:
        eff_icons_per_image = 4
    if norm_kind == "image" and eff_image_type == "icon_set" and eff_icons_per_image < 2:
        raise ValueError(f"icons_per_image must be >= 2, got {eff_icons_per_image}")
    chunk_limit = max(1, int(max_items_per_call))

    if should_stop is not None and should_stop():
        raise PlannerCancelledError("Planning cancelled by user.")

    resolved_trends: list[Path] = []
    for path in trends_paths:
        resolved = path if path.is_absolute() else project_root / path
        if not resolved.is_file():
            raise FileNotFoundError(f"Trends report not found: {resolved}")
        resolved_trends.append(resolved)
    if not resolved_trends and use_latest_trends and remix_context is None:
        latest = find_latest_trends_report(project_root, kind=norm_kind)
        if latest is not None:
            resolved_trends.append(latest)
    if not resolved_trends and not allow_no_trends and not clean_idea and remix_context is None:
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
        existing_themes: list[str] = list(history["themes"])
        next_video_number = 1
    else:
        history = collect_video_history(project_root)
        existing_themes = list(history["themes"])
        next_video_number = int(history["next_video_number"])

    if remix_source is not None:
        existing_keys = {normalize_theme_key(t) for t in existing_themes}
        for src_item in remix_source["items"]:
            src_theme = str(src_item.get("theme") or "").strip()
            src_key = normalize_theme_key(src_theme)
            if src_theme and src_key and src_key not in existing_keys:
                existing_keys.add(src_key)
                existing_themes.insert(0, src_theme)

    valid_pool = VALID_VIDEO_ASPECTS if norm_kind == "video" else VALID_STOCK_ASPECT_RATIOS
    if remix_source is not None and not aspect_ratios and remix_keep_aspect:
        src_aspects = [
            item["aspect_ratio"] for item in selected_remix_items if item["aspect_ratio"] in valid_pool
        ]
        if src_aspects:
            default_aspects: tuple[str, ...] = tuple(dict.fromkeys(src_aspects))
        elif eff_image_type == "icon_set":
            default_aspects = default_icon_set_aspects(eff_icons_per_image)
        elif eff_image_type is not None:
            default_aspects = tuple(IMAGE_TYPE_SPECS[eff_image_type]["default_aspects"])
        else:
            default_aspects = ("16:9", "9:16")
    elif eff_image_type == "icon_set":
        default_aspects = default_icon_set_aspects(eff_icons_per_image)
    elif eff_image_type is not None:
        default_aspects = tuple(IMAGE_TYPE_SPECS[eff_image_type]["default_aspects"])
    else:
        default_aspects = ("16:9", "9:16")
    allowed_aspects = _parse_aspect_ratios(aspect_ratios, default=default_aspects)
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

    chunk_specs: list[tuple[int, int]] = []
    offset = 0
    remaining_items = eff_count
    while remaining_items > 0:
        batch_n = min(chunk_limit, remaining_items)
        chunk_specs.append((offset, batch_n))
        offset += batch_n
        remaining_items -= batch_n

    def _chunk_source_items(chunk_offset: int, sub_count: int) -> list[dict[str, Any]]:
        if remix_context is None:
            return []
        if norm_remix_mode == "batch_swap":
            return selected_remix_items[chunk_offset : chunk_offset + sub_count]
        return selected_remix_items[:6]

    def _chunk_allowed_aspects(chunk_sources: list[dict[str, Any]]) -> list[str]:
        if remix_context is not None and norm_remix_mode == "batch_swap" and remix_context["keep_source_aspect_ratio"]:
            chunk_ratios = list(
                dict.fromkeys(item["aspect_ratio"] for item in chunk_sources if item["aspect_ratio"] in valid_pool)
            )
            if chunk_ratios:
                return chunk_ratios
        return allowed_aspects

    def _make_brief_and_schema(
        chunk_offset: int,
        sub_count: int,
        cur_existing: list[str],
        chunk_idx: int,
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[str]]:
        chunk_sources = _chunk_source_items(chunk_offset, sub_count)
        chunk_aspects = _chunk_allowed_aspects(chunk_sources)
        chunk_schema = build_planner_output_schema(
            kind=norm_kind,
            image_type=eff_image_type,
            count=sub_count,
            allowed_aspects=chunk_aspects,
            icons_per_image=eff_icons_per_image,
        )
        planning_mode = (
            f"style_remix_{norm_remix_mode}"
            if remix_context is not None
            else ("manual_user_idea" if clean_idea else "autonomous_trends")
        )
        chunk_brief: dict[str, Any] = {
            "kind": norm_kind,
            "image_type": eff_image_type,
            "planning_mode": planning_mode,
            "user_topic_idea": clean_idea,
            "web_research_enabled": bool(enable_web_research),
            "requested_count": sub_count,
            "total_requested_count": eff_count,
            "chunk_index": chunk_idx,
            "total_chunks": len(chunk_specs),
            "allowed_aspect_ratios": chunk_aspects,
            "seasonal_window": _seasonal_window_note(),
            "trends_signals": trends_summary,
            "style_refs": style_refs,
            "avoid_topics": combined_avoid,
            "extra_instructions": extra_instructions.strip(),
            "existing_themes": cur_existing[:120],
            "instructions": instructions,
            "output_schema": chunk_schema,
        }
        if remix_context is not None:
            chunk_brief["style_remix"] = {
                "mode": norm_remix_mode,
                "source_file": remix_context["source_file"],
                "source_run_id": remix_context["source_run_id"],
                "swap_instruction": remix_context["swap_instruction"],
                "palette_mode": norm_palette_mode,
                "keep_source_aspect_ratio": remix_context["keep_source_aspect_ratio"],
                "source_items": [_compact_remix_source_item(item, kind=norm_kind) for item in chunk_sources],
            }
        if eff_image_type == "icon_set":
            chunk_brief["icons_per_image"] = eff_icons_per_image
        if norm_kind == "video":
            chunk_brief["video_defaults"] = {
                "model": video_model,
                "scale": video_scale,
                "preferred_duration_seconds": video_duration,
            }
        return chunk_brief, chunk_schema, chunk_sources, chunk_aspects

    first_brief, first_schema, first_sources, first_aspects = _make_brief_and_schema(
        chunk_specs[0][0], chunk_specs[0][1], existing_themes, 1
    )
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
            user_topic_idea=remix_context["swap_instruction"] if remix_context else clean_idea,
            web_research_enabled=bool(enable_web_research),
            remix_source_file=remix_context["source_file"] if remix_context else "",
            remix_mode=norm_remix_mode,
            remix_palette_mode=norm_palette_mode,
        )

    working_existing = list(existing_themes)
    merged_queue: dict[str, Any] | None = None
    accumulated_notes: list[str] = []
    total_attempts = 0
    current_video_num = next_video_number

    task_type = f"remix_{norm_kind}" if remix_context else f"plan_{norm_kind}"
    task_label_base = f"{eff_image_type or 'video'} x{eff_count}"
    if remix_context:
        task_label_base += f" ({remix_context['source_file']})"
    elif clean_idea:
        idea_short = clean_idea if len(clean_idea) <= 36 else clean_idea[:33].rstrip() + "..."
        task_label_base += f" · {idea_short}"
    usage_tracker = CliUsageTracker(
        project_root=project_root,
        tool=norm_planner,
        task_type=task_type,
        task_label=task_label_base,
        task_id=f"{task_type.upper()}_{norm_planner.upper()}_{stamp}",
        persist=bool(record_usage),
    )

    try:
        for chunk_idx, (chunk_offset, sub_count) in enumerate(chunk_specs, start=1):
            if len(chunk_specs) > 1:
                done_so_far = len((merged_queue or {}).get("assets" if norm_kind == "image" else "videos") or [])
                progress(
                    f"[planner] batch {chunk_idx}/{len(chunk_specs)}: planning {sub_count} item(s) "
                    f"({done_so_far}/{eff_count} prepared)..."
                )
            chunk_brief, chunk_schema, chunk_sources, chunk_aspects = (
                (first_brief, first_schema, first_sources, first_aspects)
                if chunk_idx == 1
                else _make_brief_and_schema(chunk_offset, sub_count, working_existing, chunk_idx)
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

                usage_sink: list[dict[str, Any]] = []
                attempt_status = "succeeded"
                attempt_error = ""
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
                            usage_sink=usage_sink,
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
                            usage_sink=usage_sink,
                        )

                    payload = extract_json_payload(raw_out)
                    if norm_kind == "image":
                        chunk_queue = _assemble_and_validate_image_queue(
                            project_root=project_root,
                            payload=payload,
                            image_type=eff_image_type or "commercial_background",
                            count=sub_count,
                            allowed_aspects=chunk_aspects,
                            existing_themes=working_existing,
                            trends_files=[p.name for p in resolved_trends],
                            planner=norm_planner,
                            stamp=stamp,
                            user_topic_idea=clean_idea,
                            web_research_enabled=bool(enable_web_research),
                            icons_per_image=eff_icons_per_image,
                            remix_context=remix_context,
                            source_items_for_chunk=chunk_sources if remix_context else None,
                        )
                    else:
                        chunk_queue = _assemble_and_validate_video_queue(
                            payload=payload,
                            count=sub_count,
                            allowed_aspects=chunk_aspects,
                            video_model=video_model,
                            video_scale=video_scale.lower(),
                            default_duration=video_duration,
                            next_video_number=current_video_num,
                            existing_themes=working_existing,
                            trends_files=[p.name for p in resolved_trends],
                            planner=norm_planner,
                            stamp=stamp,
                            remix_context=remix_context,
                            source_items_for_chunk=chunk_sources if remix_context else None,
                        )
                except PlannerCancelledError:
                    attempt_status = "cancelled"
                    attempt_error = "Planning cancelled by user."
                    raise
                except (PlannerError, PlannerValidationError, ValueError) as exc:
                    last_error = exc
                    repair_feedback = str(exc)
                    attempt_status = "validation_failed" if isinstance(exc, (PlannerValidationError, ValueError)) else "failed"
                    attempt_error = repair_feedback
                    progress(f"[planner] attempt {attempt}/{max_attempts} failed: {repair_feedback}")
                finally:
                    for u_entry in usage_sink:
                        eff_status = u_entry.get("status") if u_entry.get("status") == "failed" else attempt_status
                        usage_tracker.record_call(
                            u_entry,
                            status=str(eff_status or attempt_status),
                            chunk_index=chunk_idx,
                            attempt=attempt,
                            error=attempt_error or str(u_entry.get("error") or ""),
                        )

                if chunk_queue is not None:
                    break

            if chunk_queue is None:
                raise PlannerError(
                    f"Queue planning failed on batch {chunk_idx}/{len(chunk_specs)} "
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
    except BaseException as exc:
        if usage_tracker.records:
            fail_status = "cancelled" if isinstance(exc, PlannerCancelledError) else "failed"
            partial_report = usage_tracker.finalize(
                status=fail_status,
                error=str(exc),
                summary_out_path=usage_summary_out,
            )
            try:
                setattr(exc, "usage_report", partial_report)
            except Exception:
                pass
        raise

    assert merged_queue is not None
    if len(chunk_specs) > 1:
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
            prefix = "remix_image" if remix_context else ("manual_image" if clean_idea else "agy_image")
            final_out = project_root / "queues" / "incoming" / f"{prefix}_{tag}_{stamp}.json"
        else:
            v_prefix = "remix_video" if remix_context else "agy_video"
            final_out = project_root / "queues" / "video" / f"{v_prefix}_{stamp}.json"

    usage_report = usage_tracker.finalize(
        status="succeeded",
        output_file=str(final_out or ""),
        summary_out_path=usage_summary_out,
    )
    compact_usage = compact_queue_usage_meta(usage_report)
    if norm_kind == "image":
        merged_queue.setdefault("research", {})["cli_usage"] = compact_usage
    else:
        merged_queue["cli_usage"] = compact_usage

    if write_output and final_out is not None:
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
        user_topic_idea=remix_context["swap_instruction"] if remix_context else clean_idea,
        web_research_enabled=bool(enable_web_research),
        remix_source_file=remix_context["source_file"] if remix_context else "",
        remix_mode=norm_remix_mode,
        remix_palette_mode=norm_palette_mode,
        usage_report=usage_report,
    )
