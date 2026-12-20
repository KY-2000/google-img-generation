"""Runtime bridge for the custom `stock-2d-json-rules` skill assets.

Resolves the skill bundle cross-platform (Windows & macOS) in priority order:
1. `<project_root>/.agents/skills/stock-2d-json-rules` (repo-bundled, Git-synced)
2. `<repo_root>/.agents/skills/stock-2d-json-rules` (fallback for isolated temp roots)
3. `~/.gemini/config/skills/stock-2d-json-rules` (global Antigravity skill dir)
4. `~/.agents/skills/stock-2d-json-rules` (generic agent skill dir)
5. `<project_root>/../stock-2d-json-rules` (local sibling clone fallback)

Exposes three zero-token capabilities to the planner and cron runner:
- 21 audited non-photorealistic visual style presets (`references/style_catalog.json`)
- Skill-managed stylized buyer-intent Trends seeds (`references/trends_keywords_stylized.txt`)
- Deterministic prompt-hygiene & dedup audit gate (`scripts/audit_2d_queue.py`)
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

SKILL_NAME = "stock-2d-json-rules"
SKILL_STYLIZED_MIX_PRESET_ID = "skill_stylized_mix"
SKILL_TRENDS_PRESET_ID = "skill_stylized_seeds"

_REPO_ROOT = Path(__file__).resolve().parents[1]
_AUDIT_MODULE_CACHE: dict[Path, ModuleType] = {}

_FALLBACK_SKILL_TRENDS_KEYWORDS: tuple[str, ...] = (
    "flat vector icons",
    "duotone icon set",
    "monoline icons",
    "minimalist vector icons",
    "line art icon pack",
    "3d clay icons",
    "isometric icon set",
    "cute 3d cartoon icons",
    "claymorphism illustration",
    "kawaii sticker icons",
    "botanical watercolor clipart",
    "editorial gouache illustration",
    "seamless floral pattern",
    "risograph print illustration",
    "linocut botanical art",
)


def resolve_stock_rules_skill_dir(project_root: Path | None = None) -> Path | None:
    """Locate the installed `stock-2d-json-rules` skill folder if present."""
    candidates: list[Path] = []
    if project_root is not None:
        pr = Path(project_root)
        candidates.append(pr / ".agents" / "skills" / SKILL_NAME)
    candidates.append(_REPO_ROOT / ".agents" / "skills" / SKILL_NAME)
    try:
        home = Path.home()
        candidates.append(home / ".gemini" / "config" / "skills" / SKILL_NAME)
        candidates.append(home / ".agents" / "skills" / SKILL_NAME)
    except OSError:
        pass
    if project_root is not None:
        candidates.append(Path(project_root).resolve().parent / SKILL_NAME)
    candidates.append(_REPO_ROOT.parent / SKILL_NAME)

    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / "SKILL.md").is_file():
            return resolved
    return None


def resolve_skill_style_catalog_path(project_root: Path | None = None) -> Path | None:
    skill_dir = resolve_stock_rules_skill_dir(project_root)
    if skill_dir is None:
        return None
    path = skill_dir / "references" / "style_catalog.json"
    return path if path.is_file() else None


def load_skill_style_catalog(project_root: Path | None = None) -> dict[str, Any] | None:
    path = resolve_skill_style_catalog_path(project_root)
    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("styles"), list):
        return None
    return raw


def load_skill_visual_style_entries(project_root: Path | None = None) -> list[dict[str, Any]]:
    """Convert the 21 Skill style recipes into `config/visual_styles.json`-compatible entries."""
    raw = load_skill_style_catalog(project_root)
    if not raw:
        return []

    entries: list[dict[str, Any]] = []
    for item in raw.get("styles") or []:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "").strip().lower()
        if not sid:
            continue
        dim = str(item.get("dimension") or "2D").strip()
        is_3d_cartoon = dim.upper().startswith(("2.5D", "3D"))
        palettes = [str(p).strip() for p in (item.get("palette_examples") or []) if str(p).strip()]
        entries.append(
            {
                "id": sid,
                "category": "skill_3d_cartoon" if is_3d_cartoon else "skill_2d_stylized",
                "category_zh": "Skill 21风格·2.5D/3D卡通" if is_3d_cartoon else "Skill 21风格·2D插画/矢量",
                "label_zh": str(item.get("name_zh") or sid).strip(),
                "label_en": str(item.get("name_en") or sid).strip(),
                "supports": ["image"],
                "image_prompt_directive": str(item.get("prompt_snippet") or "").strip(),
                "lighting_and_palette_hint": "Example palettes: " + " | ".join(palettes) if palettes else "",
                "negative_hint": str(item.get("recommended_negative_prompt") or "").strip(),
                "dimension": dim,
                "best_for": list(item.get("best_for") or []),
                "source": SKILL_NAME,
            }
        )
    return entries


def resolve_skill_trends_keywords_file(project_root: Path | None = None) -> Path | None:
    skill_dir = resolve_stock_rules_skill_dir(project_root)
    if skill_dir is None:
        return None
    path = skill_dir / "references" / "trends_keywords_stylized.txt"
    return path if path.is_file() else None


def load_skill_trends_keywords(project_root: Path | None = None) -> tuple[str, ...]:
    """Load non-comment buyer-intent keywords from the Skill-managed Trends seed file."""
    path = resolve_skill_trends_keywords_file(project_root)
    if path is None:
        return _FALLBACK_SKILL_TRENDS_KEYWORDS
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return _FALLBACK_SKILL_TRENDS_KEYWORDS
    keywords: list[str] = []
    seen: set[str] = set()
    for raw in lines:
        cleaned = raw.strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            keywords.append(cleaned)
    return tuple(keywords) if keywords else _FALLBACK_SKILL_TRENDS_KEYWORDS


def load_skill_audit_module(project_root: Path | None = None) -> ModuleType | None:
    """Dynamically load `scripts/audit_2d_queue.py` from the installed Skill bundle."""
    skill_dir = resolve_stock_rules_skill_dir(project_root)
    if skill_dir is None:
        return None
    script_path = (skill_dir / "scripts" / "audit_2d_queue.py").resolve()
    if not script_path.is_file():
        return None
    cached = _AUDIT_MODULE_CACHE.get(script_path)
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location("stock_2d_json_rules_audit", str(script_path))
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _AUDIT_MODULE_CACHE[script_path] = module
    return module


def audit_prompt_with_skill(
    label: str,
    prompt: str,
    negative_prompt: str,
    *,
    project_root: Path | None = None,
) -> list[str]:
    """Run 0-token Skill prompt hygiene & non-photorealistic audit on a single prompt pair."""
    mod = load_skill_audit_module(project_root)
    if mod is None or not hasattr(mod, "audit_prompt_pair"):
        return []
    return list(mod.audit_prompt_pair(label, prompt, negative_prompt))


def audit_queue_file_with_skill(
    queue_path: Path,
    *,
    project_root: Path | None = None,
    dedup: bool = True,
    theme_threshold: float = 0.40,
    icon_threshold: float = 0.65,
) -> dict[str, Any]:
    """Run 0-token Skill audit (+ optional full-repo dedup) against a saved queue JSON file."""
    mod = load_skill_audit_module(project_root)
    if mod is None:
        return {
            "available": False,
            "skill": SKILL_NAME,
            "passed": True,
            "violation_count": 0,
            "violations": [],
            "notes": ["stock-2d-json-rules skill not found; audit skipped"],
        }
    target = Path(queue_path)
    violations = list(mod.audit_queue_file(target))
    notes: list[str] = []
    if dedup and project_root is not None and hasattr(mod, "audit_dedup_against_repo"):
        dedup_errs, dedup_notes = mod.audit_dedup_against_repo(
            [target],
            Path(project_root),
            theme_threshold=theme_threshold,
            icon_threshold=icon_threshold,
        )
        violations.extend(dedup_errs)
        notes.extend(dedup_notes)
    return {
        "available": True,
        "skill": SKILL_NAME,
        "passed": len(violations) == 0,
        "violation_count": len(violations),
        "violations": violations,
        "notes": notes,
    }
