from __future__ import annotations

import io
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps


NANO_BANANA_3_MODEL = "gemini-nano-banana-3"
IMAGE_MODELS_WITHOUT_SAMPLING = frozenset({"gemini-nano-banana-2.1", NANO_BANANA_3_MODEL})

IMAGE_THINKING_LEVELS = {
    "gemini-3-pro-image": ("HIGH",),
    "gemini-nano-banana-2.1": ("MINIMAL", "MEDIUM", "HIGH"),
    NANO_BANANA_3_MODEL: ("MINIMAL", "MEDIUM", "HIGH"),
}


def generate_original_image(
    *,
    generate_bytes: Callable[..., bytes],
    client: Any,
    prompt: str,
    model: str,
    output_path: Path,
    temperature: float = 1.0,
    top_p: float = 0.95,
    aspect_ratio: str = "1:1",
    resolution: str = "2K",
    usage_callback: Callable[[dict[str, int | float]], None] | None = None,
    thinking_level: str | None = None,
) -> Path:
    generate_kwargs = dict(
        client=client,
        prompt=prompt,
        model=model,
        temperature=temperature,
        top_p=top_p,
        aspect_ratio=aspect_ratio,
        resolution=resolution,
    )
    if usage_callback is not None:
        generate_kwargs["usage_callback"] = usage_callback
    if thinking_level is not None:
        generate_kwargs["thinking_level"] = thinking_level
    return save_original_image(generate_bytes(**generate_kwargs), output_path)


def save_original_image(image_bytes: bytes, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(image_bytes)) as image:
        if image.format == "PNG":
            image.verify()
        elif image.format == "JPEG":
            # Downstream metadata and staging expect actual PNG data at original.png.
            png = io.BytesIO()
            rgb_profile = image.info.get("icc_profile") if image.mode == "RGB" else None
            ImageOps.exif_transpose(image).convert("RGB").save(png, format="PNG", icc_profile=rgb_profile)
            image_bytes = png.getvalue()
        else:
            raise ValueError(f"generated original must be PNG or JPEG, got {image.format}")
    fd, temporary = tempfile.mkstemp(prefix=f".{output_path.name}.", suffix=".tmp", dir=output_path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(image_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output_path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return output_path
