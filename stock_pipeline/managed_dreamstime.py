"""Stage Dreamstime JPEGs and metadata using FTP and the signed-in upload history."""
from __future__ import annotations

import csv
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from tools.prepare_dreamstime_csv import MIN_SR_PRICE_USD, dreamstime_ftp, export_jpeg, read_saved_rows

from .manager_runtime import ensure_edge_cdp
from .registry import now_iso


VERIFICATION_TIMEOUT_SECONDS = 15 * 60


class DreamstimeVerificationRequired(RuntimeError):
    """The Dreamstime history table needs user attention in Edge."""


class DreamstimeTitleRejected(RuntimeError):
    """Upload History definitively rejected a CSV for its title length."""


class DreamstimeJpegRejected(RuntimeError):
    """The original JPEG encoding was rejected and can be retried once."""

    def __init__(self, filenames, history):
        super().__init__("Dreamstime rejected the JPEG format for " + ", ".join(filenames))
        self.history = history


def _invalid_image_format(status: str) -> bool:
    return status.strip().casefold().rstrip(".") == "image format is invalid"


def _state_path(root: Path) -> Path:
    return root / "output" / "stock_manager" / "dreamstime_uploads.json"


def _read_state(root: Path) -> dict:
    path = _state_path(root)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"images": {}, "batches": {}}


def uploaded_assets(root: Path) -> set[str]:
    return {asset for batch in _read_state(root)["batches"].values() if batch["verified"] for asset in batch["assets"]}


def uploaded_assets_with_timestamps(root: Path) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for batch in _read_state(root)["batches"].values():
        if not batch.get("verified"):
            continue
        verified_at = batch.get("verified_at")
        for asset in batch.get("assets", []):
            if asset not in result or (verified_at and not result[asset]):
                result[asset] = verified_at
    return result


def assets_with_sent_csv(root: Path) -> set[str]:
    return {asset for batch in _read_state(root)["batches"].values() if not batch.get("rejection")
            for asset in batch["assets"]}


def _save_state(root: Path, state: dict) -> None:
    path = _state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as stream:
        temporary = Path(stream.name)
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_history(root: Path, cdp: str, refresh: bool = False, *, verification_wait: bool = False,
                 table_only: bool = False) -> dict[str, str]:
    command = ["node", str(root / "tools" / "dreamstime_upload_history.mjs"), cdp]
    if refresh:
        command.append("--refresh")
    if verification_wait:
        command.append("--verification-wait")
    if table_only:
        command.append("--table-only")
    for attempt in range(2):
        result = subprocess.run(
            command,
            cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if not result.returncode:
            return json.loads(result.stdout)
        error = result.stderr.strip()
        if result.returncode == 3:
            raise DreamstimeVerificationRequired(error)
        if attempt or "Execution context was destroyed" not in error:
            raise RuntimeError(error or "Could not read Dreamstime Upload History.")


def _read_history_with_verification(root, cdp, refresh, should_stop, progress, *, table_only=False, reader=None):
    reader = read_history if reader is None else reader
    options = {"table_only": True} if table_only else {}
    if should_stop():
        raise InterruptedError("Dreamstime upload stopped")
    try:
        return reader(root, cdp, refresh, **options), 0
    except DreamstimeVerificationRequired as exc:
        start = time.monotonic()
        deadline = start + VERIFICATION_TIMEOUT_SECONDS
        progress("dreamstime_verification", f"{exc} Waiting up to 15 minutes for Uploads history.")
        while not should_stop() and time.monotonic() < deadline:
            try:
                history = reader(root, cdp, verification_wait=True, **options)
            except DreamstimeVerificationRequired:
                for _ in range(3):
                    if should_stop() or time.monotonic() >= deadline:
                        break
                    time.sleep(1)
            else:
                if should_stop():
                    break
                progress("dreamstime_verification_complete", "Upload History is visible. Continuing automatically.")
                return history, time.monotonic() - start
        if should_stop():
            raise InterruptedError("Dreamstime upload stopped") from None
        raise TimeoutError("Dreamstime Upload History was unavailable after 15 minutes. Open it in Edge, then click Retry Failed.") from None


def _check_history(root, cdp, filenames, expected, should_stop, progress, stage):
    deadline = time.monotonic() + 300
    refresh = False
    while not should_stop():
        history, paused = _read_history_with_verification(root, cdp, refresh, should_stop, progress)
        deadline += paused
        unresolved = [name for name in sorted(filenames) if expected not in history.get(name, "").casefold()]
        progress(stage, f"{len(filenames) - len(unresolved)} / {len(filenames)} confirmed in Dreamstime Upload History")
        if not unresolved:
            return
        recoverable = []
        for name in unresolved:
            status = history.get(name, "")
            normalized = status.strip().casefold()
            if expected == "processed as csv" and "maximum number of characters in the title" in normalized:
                raise DreamstimeTitleRejected(f"Dreamstime reports {name}: {status}")
            if normalized.rstrip(".") == "file not processed yet":
                continue
            if expected == "processed with image id" and _invalid_image_format(status) and not name.endswith("_retry.jpg"):
                recoverable.append(name)
                continue
            if normalized and not any(word in normalized for word in ("pending", "processing", "queued")):
                raise RuntimeError(f"Dreamstime reports {name}: {status}")
        if recoverable:
            raise DreamstimeJpegRejected(recoverable, history)
        if time.monotonic() >= deadline:
            raise TimeoutError("Dreamstime is still processing: " + ", ".join(unresolved) + ". Retry to check again.")
        refresh = True
        for _ in range(10):
            if should_stop():
                break
            time.sleep(1)
    raise InterruptedError("Dreamstime upload stopped")


def _send_jpegs(root, run_dir, assets, pending, state, history, should_stop, progress, log, require_history_table):
    retry_names = state.setdefault("jpeg_retry_names", {})
    jpeg_names = {}
    unsent = []
    for aid in pending:
        original = f"{aid}.jpg"
        rejected = _invalid_image_format(history.get(original, ""))
        filename = retry_names.get(aid) or (f"{aid}_retry.jpg" if rejected else original)
        jpeg_names[aid] = filename
        if aid in retry_names:
            continue
        if rejected and filename in history:
            retry_names[aid] = filename
            _save_state(root, state)
            continue
        if not rejected and (aid in state["images"] or filename in history):
            continue
        jpeg = run_dir / filename
        if rejected:
            export_jpeg(Path(assets[aid]["image_path"]), jpeg, compatibility=True)
            log(f"Dreamstime rejected {original}; prepared compatibility JPEG {filename}")
        else:
            export_jpeg(Path(assets[aid]["image_path"]), jpeg)
        unsent.append((aid, jpeg))
    if unsent:
        require_history_table()
        with dreamstime_ftp(root) as ftp:
            queued = {entry.rsplit("/", 1)[-1].casefold() for entry in ftp.nlst()}
            for index, (aid, jpeg) in enumerate(unsent, 1):
                if should_stop():
                    raise InterruptedError("Dreamstime upload stopped")
                state["images"][aid] = True
                if jpeg.name != f"{aid}.jpg":
                    retry_names[aid] = jpeg.name
                _save_state(root, state)
                if jpeg.name.casefold() in queued:
                    continue
                progress("dreamstime_jpeg", f"JPEG {index} / {len(unsent)} · {jpeg.name}")
                with jpeg.open("rb") as image:
                    ftp.storbinary(f"STOR {jpeg.name}", image, blocksize=64 * 1024)
                log(f"Dreamstime FTP received {jpeg.name}")
    return jpeg_names


def upload_dreamstime(root, run_dir, assets, *, cdp, profile, should_stop, progress, log):
    """Verify both FTP phases without consuming or changing Adobe upload receipts."""
    state = _read_state(root)
    cdp = cdp or "http://127.0.0.1:9222"
    progress("dreamstime_history", "Checking Dreamstime Upload History")
    if not ensure_edge_cdp(root, cdp, profile, log=log, should_stop=should_stop, platform="Dreamstime"):
        raise InterruptedError("Dreamstime upload stopped")
    history, _ = _read_history_with_verification(root, cdp, False, should_stop, progress)

    def require_history_table():
        _read_history_with_verification(root, cdp, False, should_stop, progress, table_only=True)
        if should_stop():
            raise InterruptedError("Dreamstime upload stopped")

    # Reconcile prior CSVs first. Sending them again on an uncertain response
    # could overwrite a draft that Dreamstime already populated.
    for filename, batch in state["batches"].items():
        if batch["verified"] or batch.get("rejection") or not assets.keys() & set(batch["assets"]):
            continue
        try:
            _check_history(root, cdp, {filename}, "processed as csv", should_stop, progress, "dreamstime_csv")
        except DreamstimeTitleRejected as exc:
            batch["rejection"] = str(exc)
            log(f"{exc} Rebuilding the CSV from saved metadata.")
        else:
            batch["verified"] = True
            batch["verified_at"] = now_iso()
        _save_state(root, state)

    pending = sorted(assets.keys() - uploaded_assets(root))
    if not pending:
        return
    run_dir.mkdir(parents=True, exist_ok=True)
    while not should_stop():
        jpeg_names = _send_jpegs(root, run_dir, assets, pending, state, history, should_stop, progress, log,
                                 require_history_table)
        try:
            _check_history(root, cdp, set(jpeg_names.values()), "processed with image id",
                           should_stop, progress, "dreamstime_history")
        except DreamstimeJpegRejected as exc:
            history = exc.history
        else:
            break
    else:
        raise InterruptedError("Dreamstime upload stopped")

    progress("dreamstime_metadata", f"Building CSV from saved Dreamstime metadata for {len(pending)} images")
    rows = read_saved_rows(pending, MIN_SR_PRICE_USD, root=root)
    for row in rows:
        row["Filename"] = jpeg_names[Path(row["Filename"]).stem]
    file = run_dir / f"Dreamstime_{uuid4().hex[:12]}.csv"
    with file.open("x", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    require_history_table()
    progress("dreamstime_csv", file.name)
    with dreamstime_ftp(root) as ftp, file.open("rb") as data:
        state["batches"][file.name] = {"assets": pending, "verified": False}
        _save_state(root, state)
        ftp.storbinary(f"STOR {file.name}", data)
    _check_history(root, cdp, {file.name}, "processed as csv", should_stop, progress, "dreamstime_csv")
    state["batches"][file.name]["verified"] = True
    state["batches"][file.name]["verified_at"] = now_iso()
    _save_state(root, state)
