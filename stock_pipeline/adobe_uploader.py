from __future__ import annotations

import os
import json
import subprocess
from pathlib import Path

from .manager_runtime import ensure_edge_cdp
from .registry import Registry, now_iso


def build_upload_command(
    csv_path: Path, images_dir: Path, *, cdp: str | None = None,
    user_data_dir: str | None = None, resume_after: int = 0,
    dry_run: bool = False, file_type: str | None = "illustrations",
    timeout_ms: int | None = None, local_cdp_files: bool = False,
) -> list[str]:
    node = "node.exe" if os.name == "nt" else "node"
    command = [
        node, "tools/adobe_upload_playwright.mjs",
        "--csv", str(csv_path), "--images", str(images_dir),
    ]
    if file_type:
        command.extend(["--file-type", file_type])
    command.extend(["--mark-ai", "--save-work"])
    if cdp:
        command.extend(["--cdp", cdp])
        if local_cdp_files:
            command.append("--local-cdp-files")
    if user_data_dir:
        command.extend(["--user-data-dir", user_data_dir])
    if resume_after:
        command.extend(["--resume-after", str(resume_after)])
    if timeout_ms is not None:
        command.extend(["--timeout", str(int(timeout_ms))])
    if dry_run:
        command.append("--dry-run")
    return command


def upload_draft(
    project_root: Path, batch_dir: Path, *, cdp: str | None = None,
    user_data_dir: str | None = None, resume_after: int = 0,
    dry_run: bool = False,
) -> None:
    if cdp and not dry_run:
        ensure_edge_cdp(
            project_root,
            cdp,
            user_data_dir,
            log=lambda message, **_kw: print(f"[adobe-upload] {message}", flush=True),
            should_stop=lambda: False,
        )
    command = build_upload_command(
        batch_dir / "adobe_stock_metadata.csv", batch_dir,
        cdp=cdp, user_data_dir=user_data_dir, resume_after=resume_after,
        dry_run=dry_run,
    )
    subprocess.run(command, cwd=project_root, check=True)


def upload_video_draft(
    project_root: Path,
    staging_dir: Path,
    *,
    csv_path: Path | None = None,
    cdp: str | None = None,
    user_data_dir: str | None = None,
    resume_after: int = 0,
    timeout_ms: int = 300000,
    dry_run: bool = False,
    should_stop=None,
    progress=None,
) -> None:
    """Reuse Adobe Playwright uploader for MP4 videos (omits Photos/Illustrations --file-type)."""
    log_fn = progress or (lambda message: print(message, flush=True))
    stop_fn = should_stop or (lambda: False)
    if cdp and not dry_run:
        ensure_edge_cdp(
            project_root,
            cdp,
            user_data_dir,
            log=lambda message, **_kw: log_fn(f"[adobe-video-upload] {message}"),
            should_stop=stop_fn,
        )
    resolved_csv = csv_path or (staging_dir / "adobe_stock_video_metadata.csv")
    command = build_upload_command(
        resolved_csv,
        staging_dir,
        cdp=cdp,
        user_data_dir=user_data_dir,
        resume_after=max(0, int(resume_after or 0)),
        dry_run=dry_run,
        file_type=None,
        timeout_ms=timeout_ms,
        local_cdp_files=bool(cdp),
    )
    if progress is None and should_stop is None:
        subprocess.run(command, cwd=project_root, check=True)
        return
    with subprocess.Popen(
        command,
        cwd=project_root,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as child:
        assert child.stdout is not None
        for line in child.stdout:
            text = line.rstrip()
            if text:
                log_fn(f"[adobe-video-upload] {text}")
            if stop_fn():
                child.terminate()
                break
        rc = child.wait()
    if stop_fn():
        raise InterruptedError("Adobe video draft upload stopped by user.")
    if rc != 0:
        raise subprocess.CalledProcessError(rc, command)


def mark_batch_uploaded_draft(registry: Registry, batch_dir: Path) -> list[str]:
    asset_ids = validate_batch_ready_for_upload(registry, batch_dir)
    for asset_id in asset_ids:
        registry.transition(asset_id, "UPLOADED_DRAFT")
        registry.update_asset(asset_id, uploaded_at=now_iso())
    return asset_ids


def validate_batch_ready_for_upload(registry: Registry, batch_dir: Path) -> list[str]:
    manifest_path = batch_dir / "batch_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        asset_ids = manifest["asset_ids"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"invalid batch manifest: {manifest_path}") from exc
    for asset_id in asset_ids:
        asset = registry.get_asset(asset_id)
        if not asset:
            raise ValueError(f"batch manifest references unknown asset: {asset_id}")
        if asset["status"] != "READY_TO_UPLOAD":
            raise ValueError(f"asset is not READY_TO_UPLOAD: {asset_id}")
    return list(asset_ids)
