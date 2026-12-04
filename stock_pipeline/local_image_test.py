"""Run a local MiniMax H3 Image smoke test without touching production assets."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from .image_qc import inspect_image
from .manager_queues import discover
from .prompt_builder import render_image_prompt_file


STEPS = 6
STEP_LINE = re.compile(r"\|\s*(\d+)\s*/\s*(\d+)\s*-\s*[\d.]+\s*(?:s/it|it/s)")
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
LOCAL_GPU_LOCK = Lock()

DEFAULT_MAX_VRAM = "5"
HIGH_PIXEL_THRESHOLD = 4096 * 2304  # 9,437,184 px (4K 16:9 / 9:16 baseline)
HIGH_PIXEL_MAX_VRAM = "6"
HIGH_PIXEL_ATTN_CHUNK_BUDGET = "1"
HIGH_PIXEL_ATTN_CHUNK_RETRY_BUDGET = "0.5"
ATTN_CHUNK_ARG_KEY = "minimax_h3_attn_chunk_budget"

OOM_PATTERNS = (
    "out of memory",
    "cannot make enough memory available",
    "failed during weight preparation",
    "failed during workspace capacity check",
)

LOCAL_4K_SIZES = {
    "16:9": (4096, 2304),
    "9:16": (2304, 4096),
    "1:1": (4096, 4096),
    "4:3": (4096, 3072),
    "3:4": (3072, 4096),
    "3:2": (4096, 2752),
    "2:3": (2752, 4096),
    "4:5": (3264, 4096),
    "5:4": (4096, 3264),
}


def is_local_oom_line(line: str) -> bool:
    lowered = line.lower()
    return any(pattern in lowered for pattern in OOM_PATTERNS)


def _env_value(settings: dict[str, str], key: str) -> str | None:
    raw = settings.get(key)
    if raw is None:
        return None
    cleaned = str(raw).strip()
    return cleaned or None


def local_memory_budgets(
    width: int,
    height: int,
    *,
    settings: dict[str, str] | None = None,
) -> tuple[str, str | None]:
    """Return (--max-vram, minimax_h3_attn_chunk_budget) for the target resolution.

    4K 16:9 / 9:16 (<= 9.44 MP) and 2K previews keep the validated 5 GiB VRAM budget
    and sd-cli's default 2 GiB MiniMax-H3 attention chunk budget.
    Higher-pixel canvases such as 1:1 4K (4096x4096 = 16.78 MP) raise --max-vram to
    6 GiB and lower minimax_h3_attn_chunk_budget to 1 GiB so 8 GB GPUs stay within
    both physical VRAM and graph-cut budget limits.
    """
    env = settings or {}
    high_pixel = (width * height) > HIGH_PIXEL_THRESHOLD
    if high_pixel:
        max_vram = (
            _env_value(env, "LOCAL_HIGH_RES_MAX_VRAM")
            or _env_value(env, "LOCAL_MAX_VRAM")
            or HIGH_PIXEL_MAX_VRAM
        )
        attn_chunk_budget = (
            _env_value(env, "LOCAL_H3_HIGH_RES_ATTN_CHUNK_BUDGET")
            or _env_value(env, "LOCAL_H3_ATTN_CHUNK_BUDGET")
            or HIGH_PIXEL_ATTN_CHUNK_BUDGET
        )
    else:
        max_vram = _env_value(env, "LOCAL_MAX_VRAM") or DEFAULT_MAX_VRAM
        attn_chunk_budget = _env_value(env, "LOCAL_H3_ATTN_CHUNK_BUDGET")
    return max_vram, attn_chunk_budget


def _retry_attn_chunk_budget(current_budget: str | None) -> str | None:
    """Choose a tighter attention chunk budget for a one-shot CUDA-memory retry."""
    if current_budget is None:
        return HIGH_PIXEL_ATTN_CHUNK_BUDGET
    try:
        current_val = float(current_budget)
    except ValueError:
        return None
    retry_val = float(HIGH_PIXEL_ATTN_CHUNK_RETRY_BUDGET)
    if current_val <= 0 or current_val <= retry_val:
        return None
    return HIGH_PIXEL_ATTN_CHUNK_RETRY_BUDGET


def apply_local_memory_budgets(
    command: list[str] | tuple[str, ...],
    *,
    max_vram: str | None = None,
    attn_chunk_budget: str | None = None,
) -> list[str]:
    """Return a copy of an sd-cli command with updated VRAM and MiniMax-H3 chunk budgets."""
    adjusted = list(command)
    if max_vram:
        if "--max-vram" in adjusted:
            idx = adjusted.index("--max-vram")
            if idx + 1 < len(adjusted):
                adjusted[idx + 1] = str(max_vram)
            else:
                adjusted.append(str(max_vram))
        else:
            adjusted.extend(["--max-vram", str(max_vram)])
    if attn_chunk_budget is not None and str(attn_chunk_budget).strip() != "":
        entry = f"{ATTN_CHUNK_ARG_KEY}={str(attn_chunk_budget).strip()}"
        if "--model-args" in adjusted:
            idx = adjusted.index("--model-args")
            if idx + 1 < len(adjusted):
                parts = [part.strip() for part in adjusted[idx + 1].split(",") if part.strip()]
                replaced = False
                for pos, part in enumerate(parts):
                    if part.split("=", 1)[0].strip() == ATTN_CHUNK_ARG_KEY:
                        parts[pos] = entry
                        replaced = True
                        break
                if not replaced:
                    parts.append(entry)
                adjusted[idx + 1] = ",".join(parts)
            else:
                adjusted.append(entry)
        else:
            adjusted.extend(["--model-args", entry])
    return adjusted


class LocalGenerationStopped(RuntimeError):
    """Local sd-cli generation was stopped before completing."""

    def __init__(self, message: str = "Local image generation stopped", *, started: bool = False):
        super().__init__(message)
        self.started = started


def local_dimensions(aspect_ratio: str, resolution: str = "4K") -> tuple[int, int]:
    width, height = LOCAL_4K_SIZES[aspect_ratio]
    if resolution != "4K":
        scale = {"512": 0.125, "1K": 0.25, "2K": 0.5}[resolution]
        width, height = int(width * scale), int(height * scale)
    return width, height


def preview_size(aspect_ratio: str) -> tuple[int, int]:
    return {
        "16:9": (2048, 1152),
        "9:16": (1152, 2048),
        "1:1": (2048, 2048),
        "4:3": (2048, 1536),
        "3:4": (1536, 2048),
        "3:2": (2048, 1376),
        "2:3": (1376, 2048),
        "4:5": (1632, 2048),
        "5:4": (2048, 1632),
    }[aspect_ratio]


def run_sd_cli(command, cwd, should_stop, on_line):
    """Stream CR-delimited sampling updates and terminate promptly on Stop."""
    with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        lines = Queue()

        def read_output():
            pending = b""
            try:
                while chunk := child.stdout.read1(4096):
                    *complete, pending = re.split(br"[\r\n]+", pending + chunk)
                    for line in complete:
                        if line.strip():
                            lines.put(line.decode("utf-8", errors="replace"))
                if pending.strip():
                    lines.put(pending.decode("utf-8", errors="replace"))
            finally:
                lines.put(None)

        reader = Thread(target=read_output, daemon=True)
        reader.start()
        try:
            while not should_stop():
                try:
                    line = lines.get(timeout=0.2)
                except Empty:
                    continue
                if line is None:
                    while not should_stop():
                        try:
                            return child.wait(timeout=0.2)
                        except subprocess.TimeoutExpired:
                            continue
                    break
                on_line(line)
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
            reader.join()
    return None


LOCAL_IMAGE_MODELS = {
    "Q4": "minimax-h3-image-UD-Q4_K_XL",
    "Q5": "minimax-h3-image-Q5",
    "Q8": "minimax-h3-image-Q8",
}


def configured_local_image_models(root):
    from main import load_env_file

    settings = {**load_env_file(root / ".env"), **os.environ}
    options = ["Q4"]
    for quant in LOCAL_IMAGE_MODELS:
        model = settings.get(f"LOCAL_H3_DIT_{quant}")
        if quant != "Q4" and model and (root / model).is_file():
            options.append(quant)
    return tuple(options)


def local_command(root, text_encoder=None, image_quant="Q4"):
    from main import load_env_file

    settings = {**load_env_file(root / ".env"), **os.environ}
    model_key = f"LOCAL_H3_DIT_{image_quant}"
    model_path = settings.get(model_key, "")
    if image_quant == "Q4" and not model_path:
        model_path = settings.get("LOCAL_H3_DIT", "")
    encoder_key = "LOCAL_H3_TEXT_ENCODER"
    if text_encoder is not None:
        encoder_key += f"_{text_encoder}"
    encoder = settings.get(encoder_key, "")
    if not encoder and text_encoder is not None:
        legacy_encoder = settings.get("LOCAL_H3_TEXT_ENCODER", "")
        if f"-{text_encoder}_" in Path(legacy_encoder).name.upper():
            encoder = legacy_encoder
    paths = {
        "LOCAL_SD_CLI": settings.get("LOCAL_SD_CLI") or shutil.which("sd-cli") or "",
        model_key: model_path,
        encoder_key: encoder,
        "LOCAL_H3_VAE": settings.get("LOCAL_H3_VAE", ""),
    }
    resolved = {key: (root / value).resolve() for key, value in paths.items()}
    missing = [key for key, path in resolved.items() if not path.is_file()]
    if missing:
        raise ValueError("Local MiniMax H3 setup needs valid file paths in .env: " + ", ".join(missing))
    cli = resolved["LOCAL_SD_CLI"]
    command = [str(cli), "--diffusion-model", str(resolved[model_key]),
               "--llm", str(resolved[encoder_key]), "--vae", str(resolved["LOCAL_H3_VAE"]),
               "--steps", str(STEPS), "--cfg-scale", "1.0", "--sampling-method", "euler",
               "--sigmas", "minimax-h3-image", "--rng", "cpu", "--offload-to-cpu", "--vae-tiling",
               "--backend", "diffusion=cuda0,te=cpu,vae=cuda0", "--max-vram", DEFAULT_MAX_VRAM, "--mmap", "--sage-attn",
               "--vae-tile-size", "1024x1024"]

    return cli, command


def generate_local_image_bytes(
    *,
    project_root: Path,
    work_dir: Path,
    prompt: str,
    aspect_ratio: str,
    resolution: str = "4K",
    text_encoder: str | None = None,
    image_quant: str = "Q4",
    should_stop=lambda: False,
    on_stage=None,
    on_line=None,
    command_builder=None,
    runner=None,
    gpu_lock: Lock | None = None,
) -> bytes:
    """Run sd-cli serially under a GPU lock to render one PNG image in memory."""
    from main import load_env_file

    lock = gpu_lock if gpu_lock is not None else LOCAL_GPU_LOCK
    with lock:
        if should_stop():
            raise LocalGenerationStopped("Local image generation stopped", started=False)
        cli, command = (command_builder or local_command)(project_root, text_encoder, image_quant)
        width, height = local_dimensions(aspect_ratio, resolution)
        settings = {**load_env_file(project_root / ".env"), **os.environ}
        max_vram, attn_chunk_budget = local_memory_budgets(width, height, settings=settings)
        started = time.monotonic()
        local_step = 0
        oom = False

        def emit_update(message: str, *, stage: str | None = None) -> None:
            if stage is not None and on_stage is not None:
                on_stage(stage, step=local_step, steps=STEPS, elapsed_seconds=time.monotonic() - started)
            if on_line is not None:
                on_line(message)

        def handle_line(line: str) -> None:
            nonlocal local_step, oom
            line = ANSI_ESCAPE.sub("", line)
            oom |= is_local_oom_line(line)
            match = STEP_LINE.search(line)
            stage = None
            if match and int(match[2]) == STEPS and local_step < int(match[1]) <= STEPS:
                local_step = int(match[1])
                stage = "local_decoding" if local_step == STEPS else "local_sampling"
            emit_update(line, stage=stage)

        if max_vram != DEFAULT_MAX_VRAM or attn_chunk_budget is not None:
            chunk_label = f"{attn_chunk_budget} GiB" if attn_chunk_budget is not None else "default (2 GiB)"
            emit_update(
                f"Auto-adjusted local memory budgets for {width}×{height} ({aspect_ratio}): "
                f"--max-vram {max_vram}, {ATTN_CHUNK_ARG_KEY}={chunk_label}"
            )

        work_dir.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="local-", dir=work_dir) as temporary:
            directory = Path(temporary)
            prompt_file, output = directory / "prompt.txt", directory / "image.png"
            prompt_file.write_text(prompt, encoding="utf-8")
            active_chunk = attn_chunk_budget
            retried = False
            while True:
                local_step = 0
                oom = False
                output.unlink(missing_ok=True)
                attempt_command = apply_local_memory_budgets(
                    command, max_vram=max_vram, attn_chunk_budget=active_chunk,
                )
                emit_update("Loading local model", stage="local_loading")
                status = (runner or run_sd_cli)(
                    [*attempt_command, "--prompt-file", str(prompt_file),
                     "-W", str(width), "-H", str(height), "-o", str(output)],
                    cli.parent,
                    should_stop,
                    handle_line,
                )
                if status is None:
                    raise LocalGenerationStopped("Local image generation stopped", started=True)
                if status == 0:
                    return output.read_bytes()
                if oom and not retried and not should_stop():
                    next_chunk = _retry_attn_chunk_budget(active_chunk)
                    if next_chunk is not None:
                        retried = True
                        prev_label = f"{active_chunk} GiB" if active_chunk is not None else "default (2 GiB)"
                        emit_update(
                            f"CUDA memory tight at {ATTN_CHUNK_ARG_KEY}={prev_label}; "
                            f"retrying once with {ATTN_CHUNK_ARG_KEY}={next_chunk} GiB"
                        )
                        active_chunk = next_chunk
                        continue
                if oom:
                    chunk_label = f"{active_chunk} GiB" if active_chunk is not None else "default"
                    raise RuntimeError(
                        f"CUDA memory exhausted ({width}×{height}, max_vram={max_vram} GiB, "
                        f"{ATTN_CHUNK_ARG_KEY}={chunk_label}). See Activity Log."
                    )
                raise RuntimeError(f"sd-cli exited with code {status}. See Activity Log.")


def run_local_image_test(root, queue_path, run_dir, limit, should_stop, log, *, text_encoder=None, image_quant="Q4"):
    from main import load_env_file

    incoming = (root / "queues" / "incoming").resolve()
    path = queue_path.resolve()
    if not path.is_relative_to(incoming):
        raise ValueError("Choose an existing JSON from queues/incoming for the local test.")
    sources = discover(root, datetime.now(timezone.utc).isoformat(), only=path.relative_to(root.resolve()).as_posix())
    if not sources or sources[0].example:
        raise ValueError("Choose a real image queue from queues/incoming.")
    source = sources[0]
    if source.error:
        raise ValueError(source.error)
    assets = (source.data if source.queue_type == "FINDER" else source.data["assets"])[:limit]

    cli, command = local_command(root, text_encoder, image_quant)
    settings = {**load_env_file(root / ".env"), **os.environ}

    results = run_dir / "local_images"
    results.mkdir()
    gallery = {"queue": source.source_file, "images": []}
    report = {"status": "LOCAL_TEST_COMPLETE", "total_assets": len(assets), "generated": 0, "failed_assets": 0}
    call_counts = {"succeeded": 0, "failed": 0, "cancelled": 0}
    for index, asset in enumerate(assets, 1):
        if should_stop():
            report["status"] = "STOPPED"
            break
        aid = asset.get("asset_id") or f"LOCAL-{index:02d}"
        aspect_ratio = asset.get("aspect_ratio", "1:1")
        width, height = preview_size(aspect_ratio)
        max_vram, attn_chunk_budget = local_memory_budgets(width, height, settings=settings)
        asset_command = apply_local_memory_budgets(
            command, max_vram=max_vram, attn_chunk_budget=attn_chunk_budget,
        )
        started = time.monotonic()
        step = 0
        out_of_memory = False

        def progress(stage, message):
            event = {"asset_id": aid, "stage": stage, "step": step, "steps": STEPS, "local": True,
                     "elapsed_seconds": time.monotonic() - started}
            if stage == "preparing":
                event.update(index=index, total=len(assets), theme=f"{asset['theme']} · {width}×{height}")
            log(f"[{aid}] {message}", asset_progress=event, total=len(assets), completed=report["generated"])

        def on_line(line):
            nonlocal step, out_of_memory
            line = ANSI_ESCAPE.sub("", line)
            if is_local_oom_line(line):
                out_of_memory = True
            match = STEP_LINE.search(line)
            if match and int(match[2]) == STEPS and step < int(match[1]) <= STEPS:
                step = int(match[1])
                stage = "local_decoding" if step == STEPS else "local_sampling"
                progress(stage, f"Sampling step {step}/{STEPS}")
            else:
                log(f"[{aid}] {line.strip()}")

        progress("preparing", f"Preparing {width}×{height} preview ({aspect_ratio})")
        prompt = results / f"{index:03d}_prompt.txt"
        png = results / f"{index:03d}.png"
        outcome = None
        try:
            prompt.write_text(render_image_prompt_file(root / "config/prompts/image_prompt_v1.txt", asset), encoding="utf-8")
            progress("local_loading", f"Loading MiniMax H3 Image with a {max_vram} GiB CUDA budget; text encoder on CPU, tiled VAE on CUDA")
            outcome = "failed"
            status = run_sd_cli([*asset_command, "--prompt-file", str(prompt), "-W", str(width), "-H", str(height),
                                 "-o", str(png)], cli.parent, should_stop, on_line)
            if status is None:
                outcome = "cancelled"
                png.unlink(missing_ok=True)
                progress("local_stopped", "Local generation stopped")
                report["status"] = "STOPPED"
                break
            if status:
                if out_of_memory:
                    raise RuntimeError("Local GPU memory exhausted. Close GPU-heavy applications and retry. "
                                       f"The local runner uses a {max_vram} GiB GPU budget with the text encoder on CPU and tiled VAE on CUDA.")
                raise RuntimeError(f"sd-cli exited with code {status}. See Activity Log.")
            step = STEPS
            progress("qc", "Checking preview PNG")
            qc = inspect_image(aid, png, 1, aspect_ratio=aspect_ratio)
            if not qc["image_valid"] or qc.get("format") != "PNG" or (qc.get("width"), qc.get("height")) != (width, height):
                raise ValueError(f"Expected a valid {width}×{height} PNG")
            outcome = "succeeded"
            gallery["images"].append({"file": png.name, "theme": asset["theme"], "asset_id": aid})
            gallery_tmp = results / "gallery.json.tmp"
            gallery_tmp.write_text(json.dumps(gallery, ensure_ascii=False), encoding="utf-8")
            gallery_tmp.replace(results / "gallery.json")
            report["generated"] += 1
            progress("local_complete", f"Saved {png}")
        except (OSError, RuntimeError, ValueError) as exc:
            png.unlink(missing_ok=True)
            report["failed_assets"] += 1
            report["status"] = "LOCAL_TEST_FAILED"
            report["last_error"] = str(exc)
            progress("failed", str(exc))
            break
        finally:
            if outcome is not None:
                call_counts[outcome] += 1
    report["output_dir"] = str(results)
    model_calls = sum(call_counts.values())
    report["model_calls"] = ([{"operation": "image_generation", "provider": "local",
                              "model": LOCAL_IMAGE_MODELS[image_quant], "calls": model_calls, **call_counts}]
                             if model_calls else [])
    return report
