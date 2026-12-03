from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any, Callable

from .dreamstime_rejections import MAX_DREAMSTIME_TITLE_LENGTH


NEMOTRON_VL_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
MISTRAL_LARGE_4_MODEL = "mistralai/mistral-large-4-1t-a52b"
STEP_5_PREVIEW_MODEL = "stepfun-ai/step-5-preview"
NIM_METADATA_PRESET = "nim"
AUTO_METADATA_CHAIN_PRESET = "auto_chain"
CODEX_CLI_METADATA_MODEL = "codex-cli"
AGY_CLI_METADATA_MODEL = "agy-cli"
NIM_METADATA_MODELS = (
    MISTRAL_LARGE_4_MODEL,
    STEP_5_PREVIEW_MODEL,
    NEMOTRON_VL_MODEL,
)


@cache
def metadata_response_schema(platform: str) -> dict[str, Any]:
    if platform == "Dreamstime":
        properties = {
            "title": {"type": "string", "minLength": 1, "maxLength": MAX_DREAMSTIME_TITLE_LENGTH},
            "description": {"type": "string", "minLength": 1},
            "keywords": {"type": "array", "minItems": 1, "items": {"type": "string", "minLength": 1}},
            "subject_category_codes": {"type": "array", "maxItems": 2, "items": {"type": "integer"}},
        }
    else:
        path = Path(__file__).resolve().parents[1] / "schemas" / "metadata.schema.json"
        stored_properties = json.loads(path.read_text(encoding="utf-8"))["properties"]
        # The pipeline supplies the remaining fields after generation.
        properties = {key: stored_properties[key] for key in ("title", "keywords", "category_code", "category_name", "qc")}
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def build_metadata_user_prompt(theme: str, generation_prompt: str, category_list: str,
                               platform: str = "Adobe Stock") -> str:
    return (
        f"Analyze this final image for {platform} metadata.\n\n"
        "The final image is the primary source of truth.\n\n"
        f"Theme:\n{theme}\n\n"
        f"Generation prompt:\n{generation_prompt}\n\n"
        f"Category list:\n{category_list}\n\n"
        "Return structured JSON only."
    )


def parse_metadata_json(response_text: str) -> dict[str, object]:
    text = response_text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"metadata response is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("metadata response must be a JSON object")
    return value


def generate_metadata_for_asset(
    *, client: Any, provider: str, image_path: Path, theme: str,
    generation_prompt: str, category_list: str, system_prompt: str,
    model: str, temperature: float = 0.2, top_p: float = 0.9,
    asset_id: str | None = None, project_root: Path | None = None,
    usage_callback: Callable[[dict[str, int | float]], None] | None = None,
    platform: str = "Adobe Stock",
    response_progress: Callable[[str], None] | None = None,
    effort: str | None = None,
) -> str:
    user_prompt = build_metadata_user_prompt(theme, generation_prompt, category_list, platform)
    if provider == "codex_cli":
        from .cli_metadata import generate_codex_cli_metadata_text

        return generate_codex_cli_metadata_text(
            image_path=image_path,
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            model=model,
            effort=effort or "low",
            platform=platform,
            asset_id=asset_id,
            project_root=project_root,
            usage_callback=usage_callback,
        )
    if provider == "agy_cli":
        from .cli_metadata import generate_agy_cli_metadata_text

        return generate_agy_cli_metadata_text(
            image_path=image_path,
            user_prompt=user_prompt,
            system_prompt=system_prompt,
            model=model,
            effort=effort or "low",
            platform=platform,
            asset_id=asset_id,
            project_root=project_root,
            usage_callback=usage_callback,
        )

    import main as legacy

    providers = {
        "google": legacy.generate_google_metadata_text,
        "vertex": legacy.generate_google_metadata_text,
        "gemini-developer": legacy.generate_google_metadata_text,
        "openrouter": legacy.generate_openrouter_metadata_text,
        "nim": legacy.generate_nim_metadata_text,
    }
    try:
        generator = providers[provider]
    except KeyError as exc:
        raise ValueError(f"unsupported metadata provider: {provider}") from exc
    generator_kwargs = dict(
        client=client, image_path=image_path, user_prompt=user_prompt,
        system_prompt=system_prompt, model=model,
        temperature=temperature, top_p=top_p,
    )
    if usage_callback is not None:
        generator_kwargs["usage_callback"] = usage_callback
    if provider == "nim" and model in NIM_METADATA_MODELS:
        generator_kwargs["response_schema"] = metadata_response_schema(platform)
        generator_kwargs["response_progress"] = response_progress
        if model == STEP_5_PREVIEW_MODEL or (platform == "Adobe Stock" and model != NEMOTRON_VL_MODEL):
            generator_kwargs["max_tokens"] = 8192
        if platform == "Adobe Stock" and model == MISTRAL_LARGE_4_MODEL:
            generator_kwargs["timeout_seconds"] = 480
    return generator(**generator_kwargs)
