from __future__ import annotations

import re
from pathlib import Path


DEFAULT_STYLE = "clean 2D flat minimalist commercial illustration"
PLACEHOLDER = re.compile(r"{{([A-Z0-9_]+)}}")


def render_image_prompt(template: str, asset: dict[str, object], style: str = DEFAULT_STYLE) -> str:
    if asset.get("asset_type") == "commercial_background":
        prompt = str(asset["prompt"])
        negative = str(asset.get("negative_prompt", ""))
        return prompt + ("\n\nNegative prompt:\n" + negative if negative else "")
    values = {
        "THEME": asset.get("theme"),
        "ICON_1": asset.get("icon_1"),
        "ICON_2": asset.get("icon_2"),
        "ICON_3": asset.get("icon_3"),
        "ICON_4": asset.get("icon_4"),
        "PALETTE": asset.get("palette"),
        "STYLE": style,
    }
    rendered = template
    for key, value in values.items():
        if value in (None, ""):
            raise ValueError(f"missing prompt value: {key}")
        rendered = rendered.replace("{{" + key + "}}", str(value))
    unresolved = PLACEHOLDER.findall(rendered)
    if unresolved:
        raise ValueError(f"unresolved prompt placeholders: {', '.join(unresolved)}")
    ratio = str(asset.get("aspect_ratio") or "").strip()
    if ratio and ratio != "1:1":
        if ratio in ("16:9", "3:2"):
            layout = f"ONE {ratio} wide horizontal commercial stock icon-set image containing EXACTLY FOUR separate icon groups evenly arranged in a clean 1x4 horizontal row (or balanced 2x2 grid)"
        elif ratio in ("9:16", "2:3"):
            layout = f"ONE {ratio} vertical commercial stock icon-set image containing EXACTLY FOUR separate icon groups evenly arranged in a balanced 2x2 grid or 4x1 vertical column"
        else:
            layout = f"ONE {ratio} commercial stock icon-set image containing EXACTLY FOUR separate icon groups in a balanced 2x2 grid"
        square_phrase = (
            "ONE square commercial stock icon-set image containing EXACTLY FOUR separate icon groups in a precise 2x2 grid"
        )
        if square_phrase in rendered:
            rendered = rendered.replace(square_phrase, layout, 1)
        else:
            rendered = f"{rendered.strip()}\n\nCANVAS ASPECT RATIO:\n- {layout}"
    return rendered.strip()


def render_image_prompt_file(path: Path, asset: dict[str, object], style: str = DEFAULT_STYLE) -> str:
    return render_image_prompt(path.read_text(encoding="utf-8"), asset, style)

