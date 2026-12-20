#!/usr/bin/env python3
"""Programmatic audit gate for KY-2000/google-img-generation stylized non-photorealistic zero-text queues.

Checks:
1. Explicit stylized art medium (2D vector/illustration OR stylized 2.5D/3D cartoon/clay/vinyl/plush/isometric/painterly).
2. Zero photorealism, camera/lens, documentary/macro photography, or hyperrealistic 3D terms.
3. Strict zero-text / anti-pink-elephant hygiene (no layout-bait nouns, acronyms, years, currency glyphs, section headers, or fake text samples in negative_prompt).
4. Optional ZERO-TOKEN single-icon & set-theme deduplication (`--dedup-repo <repo_root>`) across the entire historical repo and within the target queue itself.

Usage:
    python3 scripts/audit_2d_queue.py path/to/queue.json [more_queues.json ...]
    python3 scripts/audit_2d_queue.py --dedup-repo /path/to/google-img-generation path/to/queue.json
    python3 scripts/audit_2d_queue.py --audit-style-catalog references/style_catalog.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Strip explicit negation clauses in positive prompts before checking forbidden photo words
NEGATION_CLAUSE_RE = re.compile(
    r"\b(?:no|not|never|zero|without|avoid|avoiding|free of|excluding)\s+[^.,;\n]+",
    re.I,
)

EXPLICIT_STYLIZED_ART_RE = re.compile(
    r"\b(2d\b|2\.5d\b|flat vector|duotone|monoline|vector icon|vector illustration|"
    r"editorial illustration|botanical illustration|food illustration|commercial illustration|"
    r"watercolor|gouache|linocut|woodblock|block print|risograph|silkscreen|screen print|"
    r"paper-cut|papercut|cut-paper|origami|ditsy|toile de jouy|clipart|sticker sheet|"
    r"line art|storybook|folk art|pop-art|pop art|halftone|ink sketch|doodle|kawaii|"
    r"flat geometric|four-icon|four icon|icon set|seamless.*pattern|hand-painted|hand-drawn|"
    r"cartoon|cel-shaded|cel shaded|painterly|pixel art|isometric|"
    r"claymation|claymorphism|polymer clay|soft 3d|stylized 3d|cute 3d|3d cartoon|"
    r"3d icon|3d illustration|matte vinyl|blind-box|blind box|chibi|"
    r"wool felt|needle-felted|plush craft|knitted crochet|knitted yarn|amigurumi|shadowbox diorama)\b",
    re.I,
)

FORBIDDEN_PHOTO_RE = re.compile(
    r"\b(photograph\b|photorealistic|photographic|photographed|photoreal|hyperrealistic|"
    r"(?:studio|macro|product|editorial|commercial|documentary|still life|flat lay|overhead|"
    r"real-world|stock|architectural|realistic)\s+photography|"
    r"(?:photorealistic|hyperrealistic|realistic)\s+3d|"
    r"dslr|35mm|50mm|85mm|(?:prime|macro|telephoto|cinema|wide-angle|tilt-shift)\s+lens|bokeh|depth of field|macro photo|studio shot|"
    r"documentary photo|overhead photo|real-life|real world|"
    r"(?:product|stone|limestone|sandstone|travertine|marble|terracotta)\s+(?:podium|pedestal|plinth)|"
    r"anodized\s+(?:aluminum|metal|brass|alloy|titanium)|"
    r"brushed\s+(?:brass|satin\s+metal|metal)|"
    r"frosted\s+glass\s+(?:prism|refraction|panel)|"
    r"blind\s+deboss|blind-embossed)\b",
    re.I,
)

FORBIDDEN_LAYOUT_BAIT_RE = re.compile(
    r"\b(poster|flyer|menu|brochure|checklist|price list|newsletter|headline|"
    r"title field|copy field|copy space|caption|infographic|signage|"
    r"newspaper|ui screen|website mockup|text box)\b",
    re.I,
)

FORBIDDEN_ACRONYM_RE = re.compile(
    r"\b(AI|UI|UX|QR|EV|ESG|VPN|ATM|API|PDF|USB|HVAC|35MM|2025|2026|2027|2028)\b"
)

FORBIDDEN_CURRENCY_RE = re.compile(r"[$€£¥%]")

FORBIDDEN_SECTION_HEADER_RE = re.compile(
    r"\b(TOP LEFT|TOP RIGHT|BOTTOM LEFT|BOTTOM RIGHT|SCENE|HEADLINE|CAPTION)\s*:"
)

FORBIDDEN_NEG_EXAMPLE_RE = re.compile(
    r'["\'](?:SALE|OPEN|NEW|HELLO|LOREM|IPSUM|PRICE|MENU|WELCOME|SHOP)["\']',
    re.I,
)

# Stopwords ignored during 0-token theme & single-icon fingerprinting
THEME_STOPWORDS = {
    "four", "icon", "icons", "set", "pack", "2d", "2.5d", "3d", "vector", "flat", "duotone",
    "monoline", "minimalist", "modern", "clean", "simple", "stylized", "cute", "cartoon",
    "illustration", "graphic", "symbols", "symbol", "and", "of", "the", "for", "with", "in",
    "on", "to", "a", "an", "collection", "design", "commercial", "background",
}

ICON_STOPWORDS = THEME_STOPWORDS | {
    "emblem", "badge", "outline", "outlined", "solid", "geometric", "silhouette", "shape",
    "curved", "rounded", "circular", "smooth", "crisp", "classic", "neat", "neatly", "cleanly",
    "symmetrical", "small", "tiny", "mini", "compact", "twin", "two", "three", "single", "pair",
    "from", "beside", "above", "below", "inside", "around", "angled", "tilted", "front", "facing",
    "upright", "open", "closed", "layered", "matte", "soft", "pastel", "clay", "plush", "vinyl",
    "isometric", "hand", "drawn", "painted", "styled", "minimal",
    "by", "at", "as", "or", "up", "down", "out", "over", "under", "into", "onto", "across",
    "through", "top", "bottom", "side", "left", "right", "center", "centered", "upper", "lower",
    "outer", "inner", "back", "resting", "standing", "holding", "round", "wide", "tall", "short",
    "long", "large", "vertical", "horizontal", "diagonal", "prominent", "delicate", "gentle",
    "bold", "thick", "thin", "fine", "warm", "bright", "dark", "light", "golden", "silver",
    "white", "wooden", "glass", "metal", "paper", "classic", "neat",
}


def _stem_token(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith("es") and token[-3] in {"s", "x", "z", "h"}:
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def normalize_fingerprint(text: str, stopwords: set[str]) -> frozenset[str]:
    tokens = re.findall(r"[a-z]+", str(text or "").lower())
    out = {_stem_token(t) for t in tokens if len(t) > 1}
    return frozenset(t for t in out if t not in stopwords and len(t) > 1)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def extract_asset_icons(asset: dict) -> list[str]:
    research = asset.get("research") or {}
    if isinstance(research.get("icons"), list) and research["icons"]:
        return [str(x).strip() for x in research["icons"] if str(x).strip()]
    out: list[str] = []
    for k in ("icon_1", "icon_2", "icon_3", "icon_4"):
        val = str(asset.get(k) or "").strip()
        if val:
            out.append(val)
    return out


def audit_prompt_pair(label: str, prompt: str, neg: str) -> list[str]:
    errors: list[str] = []
    positive_only = NEGATION_CLAUSE_RE.sub("", prompt)

    if not EXPLICIT_STYLIZED_ART_RE.search(positive_only):
        errors.append(
            f"{label}: missing explicit stylized art medium declaration (2D vector/illustration or stylized 2.5D/3D cartoon)"
        )

    photo_hits = sorted({m.group(0).lower() for m in FORBIDDEN_PHOTO_RE.finditer(positive_only)})
    if photo_hits:
        errors.append(f"{label}: forbidden photorealism/camera/photo terms in positive prompt -> {photo_hits}")

    bait_hits = sorted({m.group(0).lower() for m in FORBIDDEN_LAYOUT_BAIT_RE.finditer(positive_only)})
    if bait_hits:
        errors.append(f"{label}: forbidden layout-bait words in positive prompt -> {bait_hits}")

    acro_hits = sorted({m.group(0) for m in FORBIDDEN_ACRONYM_RE.finditer(prompt)})
    if acro_hits:
        errors.append(f"{label}: forbidden acronyms/years in prompt -> {acro_hits}")

    curr_hits = sorted({m.group(0) for m in FORBIDDEN_CURRENCY_RE.finditer(prompt)})
    if curr_hits:
        errors.append(f"{label}: forbidden currency/percent symbol in prompt -> {curr_hits}")

    hdr_hits = sorted({m.group(0) for m in FORBIDDEN_SECTION_HEADER_RE.finditer(prompt)})
    if hdr_hits:
        errors.append(f"{label}: forbidden uppercase section headers in prompt -> {hdr_hits}")

    neg_ex_hits = sorted({m.group(0) for m in FORBIDDEN_NEG_EXAMPLE_RE.finditer(neg)})
    if neg_ex_hits:
        errors.append(f"{label}: concrete fake text sample inside negative_prompt -> {neg_ex_hits}")

    return errors


def audit_queue_file(path: Path) -> list[str]:
    errors: list[str] = []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("assets"), list):
        return [f"{path.name}: not a queue object with an 'assets' array"]

    for idx, asset in enumerate(data["assets"], 1):
        label = f"{path.name}#{idx} ({asset.get('theme', '<no-theme>')})"
        prompt = str(asset.get("prompt") or "")
        neg = str(asset.get("negative_prompt") or "")
        if not prompt.strip():
            # Legacy template-only icon_set queues have no direct prompt field
            if asset.get("asset_type", "icon_set") == "icon_set":
                continue
            errors.append(f"{label}: empty prompt")
            continue
        errors.extend(audit_prompt_pair(label, prompt, neg))

    return errors


def audit_dedup_against_repo(
    target_paths: list[Path],
    repo_root: Path,
    *,
    theme_threshold: float = 0.40,
    icon_threshold: float = 0.65,
) -> tuple[list[str], list[str]]:
    """Zero-token deterministic set-theme + single-icon dedup across target queues and repo history."""
    errors: list[str] = []
    notes: list[str] = []
    resolved_targets = {p.resolve() for p in target_paths}

    hist_themes: list[tuple[str, str, frozenset[str]]] = []
    hist_icons: list[tuple[str, str, frozenset[str]]] = []
    noun_freq: Counter[str] = Counter()

    for folder_name in ("incoming", "production"):
        folder = repo_root / "queues" / folder_name
        if not folder.is_dir():
            continue
        for qpath in sorted(folder.glob("*.json")):
            if qpath.resolve() in resolved_targets:
                continue
            try:
                qdata = json.loads(qpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(qdata, dict) or not isinstance(qdata.get("assets"), list):
                continue
            for idx, asset in enumerate(qdata["assets"], 1):
                theme = str(asset.get("theme") or "").strip()
                if theme:
                    hist_themes.append((f"{qpath.name}#{idx}", theme, normalize_fingerprint(theme, THEME_STOPWORDS)))
                for j, icon_text in enumerate(extract_asset_icons(asset), 1):
                    fp = normalize_fingerprint(icon_text, ICON_STOPWORDS)
                    if fp:
                        hist_icons.append((f"{qpath.name}#{idx}.{j}", icon_text, fp))
                        noun_freq.update(fp)

    batch_themes: list[tuple[str, str, frozenset[str]]] = []
    batch_icons: list[tuple[str, str, frozenset[str]]] = []

    for tpath in target_paths:
        data = json.loads(tpath.read_text(encoding="utf-8"))
        assets = data.get("assets") or []
        for idx, asset in enumerate(assets, 1):
            tlabel = f"{tpath.name}#{idx}"
            theme = str(asset.get("theme") or "").strip()
            tfp = normalize_fingerprint(theme, THEME_STOPWORDS)

            # 1) Theme dedup vs history and within batch
            for ref_label, ref_theme, ref_fp in hist_themes + batch_themes:
                sim = jaccard(tfp, ref_fp)
                if theme.lower() == ref_theme.lower() or sim >= theme_threshold:
                    errors.append(
                        f"{tlabel} theme collision (Jaccard={sim:.2f}): {theme!r} <-> {ref_label} {ref_theme!r}"
                    )
                    break
            batch_themes.append((tlabel, theme, tfp))

            # 2) Single-icon dedup within same image, within batch, and vs history
            icons = extract_asset_icons(asset)
            local_fps: list[tuple[int, str, frozenset[str]]] = []
            for j, icon_text in enumerate(icons, 1):
                ilabel = f"{tlabel}.icon{j}"
                ifp = normalize_fingerprint(icon_text, ICON_STOPWORDS)
                if not ifp:
                    continue

                # Check within same 4-icon image first
                for prev_j, prev_text, prev_fp in local_fps:
                    sim = jaccard(ifp, prev_fp)
                    if sim >= icon_threshold:
                        errors.append(
                            f"{ilabel} duplicates sibling icon{prev_j} inside SAME image (Jaccard={sim:.2f}): {icon_text!r} <-> {prev_text!r}"
                        )
                local_fps.append((j, icon_text, ifp))

                # Check across rest of batch (other assets) + historical inventory
                for ref_label, ref_text, ref_fp in hist_icons + batch_icons:
                    if ref_label.startswith(f"{tlabel}.icon"):
                        continue
                    sim = jaccard(ifp, ref_fp)
                    if sim >= icon_threshold:
                        errors.append(
                            f"{ilabel} single-icon collision (Jaccard={sim:.2f}): {icon_text!r} <-> {ref_label} {ref_text!r}"
                        )
                        break

                batch_icons.append((ilabel, icon_text, ifp))
                noun_freq.update(ifp)

    notes.append(
        f"0-Token Dedup Index: checked {len(batch_themes)} theme(s) & {len(batch_icons)} individual icon(s) "
        f"against {len(hist_themes)} historical themes & {len(hist_icons)} historical icons."
    )
    hot_nouns = [(w, c) for w, c in noun_freq.most_common(8) if c >= 4]
    if hot_nouns:
        notes.append("Most frequent icon core tokens across portfolio: " + ", ".join(f"{w}({c})" for w, c in hot_nouns))
    return errors, notes


def audit_style_catalog(path: Path) -> list[str]:
    errors: list[str] = []
    data = json.loads(path.read_text(encoding="utf-8"))
    styles = data.get("styles") or []
    if not styles:
        return [f"{path.name}: no 'styles' entries found"]
    seen_ids: set[str] = set()
    for idx, st in enumerate(styles, 1):
        sid = str(st.get("id") or f"style_{idx}")
        if sid in seen_ids:
            errors.append(f"{path.name}#{idx}: duplicate style id {sid!r}")
        seen_ids.add(sid)
        prompt = str(st.get("prompt_snippet") or "")
        neg = str(st.get("recommended_negative_prompt") or "")
        errors.extend(audit_prompt_pair(f"{path.name}:{sid}", prompt, neg))
    return errors


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Audit stock image JSON queues (0 AI tokens).")
    parser.add_argument("queues", nargs="*", help="Queue JSON file path(s) to audit.")
    parser.add_argument(
        "--dedup-repo",
        type=Path,
        default=None,
        help="Optional path to google-img-generation repo root for 0-token theme + single-icon dedup.",
    )
    parser.add_argument("--theme-threshold", type=float, default=0.40, help="Theme Jaccard collision threshold (default: 0.40).")
    parser.add_argument("--icon-threshold", type=float, default=0.65, help="Single-icon Jaccard collision threshold (default: 0.65).")
    parser.add_argument(
        "--audit-style-catalog",
        type=Path,
        default=None,
        help="Audit a style_catalog.json file against stylized art & zero-text hygiene rules.",
    )
    args = parser.parse_args(argv)

    if not args.queues and not args.audit_style_catalog:
        parser.print_usage(sys.stderr)
        return 2

    all_errors: list[str] = []
    valid_paths: list[Path] = []

    if args.audit_style_catalog:
        errs = audit_style_catalog(args.audit_style_catalog)
        if errs:
            all_errors.extend(errs)
            print(f"FAIL  {args.audit_style_catalog} ({len(errs)} issue(s))")
        else:
            print(f"PASS  {args.audit_style_catalog}")

    for arg in args.queues:
        p = Path(arg)
        if not p.is_file():
            all_errors.append(f"File not found: {arg}")
            continue
        valid_paths.append(p)
        errs = audit_queue_file(p)
        if errs:
            all_errors.extend(errs)
            print(f"FAIL  {p} ({len(errs)} issue(s))")
        else:
            print(f"PASS  {p}")

    if args.dedup_repo and valid_paths:
        dedup_errs, notes = audit_dedup_against_repo(
            valid_paths,
            args.dedup_repo,
            theme_threshold=args.theme_threshold,
            icon_threshold=args.icon_threshold,
        )
        for note in notes:
            print(f"INFO  {note}")
        if dedup_errs:
            all_errors.extend(dedup_errs)
            print(f"FAIL  0-Token Dedup ({len(dedup_errs)} collision(s))")
        else:
            print("PASS  0-Token Theme + Single-Icon Dedup")

    if all_errors:
        print("\nViolations:")
        for e in all_errors:
            print(f"  - {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
