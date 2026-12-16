"""Local runtime boundaries: safe Git sync, single instance lock and log redaction."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener


def open_desktop_target(target: str) -> None:
    if os.name == "nt":
        os.startfile(target)
    else:
        command = "/usr/bin/open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([command, target], stdin=subprocess.DEVNULL)


def redactor(root: Path):
    secrets = {v for k, v in os.environ.items() if re.search(r"KEY|TOKEN|SECRET|PASS|COOKIE|AUTHORIZATION", k, re.I)}
    dotenv = root / ".env"
    if dotenv.is_file():
        for line in dotenv.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.partition("=")
            if sep and re.search(r"KEY|TOKEN|SECRET|PASS|COOKIE|AUTHORIZATION", key, re.I):
                secrets.add(value.strip().strip("\"'"))

    sensitive_field = re.compile(
        r"""(?i)\b(?:[a-z0-9_-]*(?:api[_-]?key|token|password|secret|cookies?)|authorization)['"]?\s*[:=][^\S\r\n]*"""
    )
    quoted = re.compile(r""" "(?:\\[^\r\n]|[^"\\\r\n])*" | '(?:\\[^\r\n]|[^'\\\r\n])*' """, re.VERBOSE)
    scalar = re.compile(r"[^\s,;}&]+")
    decoder = json.JSONDecoder()

    def redact(message):
        value = str(message)
        for secret in sorted(secrets, key=len, reverse=True):
            if len(secret) >= 4:
                value = value.replace(secret, "[REDACTED]")
        value = re.sub(r"(?i)(https?://)[^\s/@]+@", r"\1[REDACTED]@", value)
        value = re.sub(
            r"(?i)(\bauthorization[ \t]*:[ \t]*)(?:bearer|basic)[ \t]+[^\s,;\"']+", r"\1[REDACTED]", value,
        )
        value = re.sub(r"(?i)(bearer\s+)[^\s,;\"']+", r"\1[REDACTED]", value)
        value = re.sub(
            r"""(?i)(\b(?:set-cookie|cookie)[ \t]*[:=][ \t]*)(?=[^\s=;,{}\[\]"']+[ \t]*=)[^\r\n]*"""
            r"""(?:\r?\n[ \t]+(?=[^\s=;,{}\[\]"']+[ \t]*=)[^\r\n]*)*""",
            r"\1[REDACTED]", value,
        )
        parts, cursor = [], 0
        for field in sensitive_field.finditer(value):
            start = field.end()
            if start < cursor or start == len(value) or value.startswith("[REDACTED]", start):
                continue
            if value[start] in "[{":
                try:
                    _, end = decoder.raw_decode(value, start)
                except ValueError:
                    # A subprocess can time out mid-write. Its unfinished object may still contain cookies.
                    end = len(value)
            elif value[start] in "\"'":
                match = quoted.match(value, start)
                end = match.end() if match else start + len(value[start:].splitlines()[0])
            else:
                match = scalar.match(value, start)
                if match is None:
                    continue
                end = match.end()
            quoted_key = field.start() > 0 and value[field.start() - 1] == '"'
            parts.extend((value[cursor:start], '"[REDACTED]"' if quoted_key else "[REDACTED]"))
            cursor = end
        return "".join((*parts, value[cursor:]))
    return redact


def recent_error_log(root: Path, current_run: Path | None) -> str:
    runs = root / "output" / "stock_manager" / "runs"
    evidence = sorted([*runs.glob("*/report.json"), *runs.glob("*/activity.log")],
                      key=lambda path: path.stat().st_mtime_ns, reverse=True)
    candidates = [path.parent for path in evidence]
    if current_run:
        candidates.insert(0, current_run)
    for directory in dict.fromkeys(candidates):
        try:
            report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = {}
        if not isinstance(report, dict):
            report = {}
        status = report.get("status", "NO FINAL REPORT")
        tail = deque(maxlen=30)
        latest_failure = ""
        try:
            with (directory / "activity.log").open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    tail.append(line)
                    if re.search(r"\battempt \d+ failed:|\bError:|\bmetadata validation failed:", line):
                        latest_failure = line.strip()
        except OSError:
            pass
        failed = status in {"FAILED", "BLOCKED", "UPLOAD_INCOMPLETE", "RATE_LIMITED"}
        if not (failed or latest_failure or report.get("failed_assets") or (directory == current_run and tail)):
            continue
        lines = [
            "Please troubleshoot this run from Adobe Stock Batch Manager.",
            f"Run {directory.name} | {status} | Commit {report.get('git_commit') or 'unavailable'}",
        ]
        if failed and report.get("last_error"):
            lines.append(f"Error: {report['last_error']}")
        if latest_failure:
            lines.append(f"Latest error in the log: {latest_failure}")
        if tail:
            lines.extend(("", "Recent activity", "".join(tail)[-6000:].strip()))
        return redactor(root)("\n".join(lines))
    return ""


def _manager_git(root: Path, run, *args):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"}
    env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return run(["git", *args], cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
               text=True, encoding="utf-8", errors="replace", timeout=90,
               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _expected_github_remote(url: str) -> bool:
    return bool(re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)KY-2000/google-img-generation(?:\.git)?/?",
        url, re.I,
    ))


def _name_status(output: str) -> list[tuple[str, str]]:
    fields = output.rstrip("\0").split("\0") if output else []
    return list(zip(fields[::2], fields[1::2], strict=True))


class GitWorktreeDirty(RuntimeError):
    """Local edits prevent queue synchronization."""


class ManagerBusyError(RuntimeError):
    """Another process holds the Batch Manager lock."""


def git_sync(root: Path, run=subprocess.run, *, incoming_changes: dict | None = None,
             commit_state: dict | None = None) -> tuple[str, str]:
    def git(*args):
        result = _manager_git(root, run, *args)
        if result.returncode:
            # Remote command errors can include credential-bearing URLs.
            raise RuntimeError(f"Git {args[0]} failed (exit {result.returncode}); check GitHub access or diverging branches")
        return result.stdout.strip()

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise RuntimeError("Open the google-img-generation repository root")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise GitWorktreeDirty("Git worktree is dirty. Commit or move local changes/untracked files before Start; nothing was reset")
    if git("branch", "--show-current") != "main":
        raise RuntimeError("Switch to the local main branch before Start")
    remote = git("remote", "get-url", "origin")
    if not _expected_github_remote(remote):
        raise RuntimeError("origin is not github.com/KY-2000/google-img-generation")
    previous = git("rev-parse", "HEAD") if incoming_changes is not None else None
    git("fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
    upstream = git("rev-parse", "origin/main")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise GitWorktreeDirty("Git worktree is dirty. Local changes appeared during fetch.")
    if git("branch", "--show-current") != "main":
        raise RuntimeError("Git branch changed during fetch; start again")
    fast_forward = _manager_git(root, run, "merge", "--ff-only", "--no-overwrite-ignore", upstream)
    if fast_forward.returncode:
        local = git("rev-parse", "HEAD")
        if previous and local != previous:
            raise RuntimeError("Local main changed during sync; check queues again")
        bases = git("merge-base", "--all", local, upstream).splitlines()
        if len(bases) != 1 or bases[0] in {local, upstream}:
            explanation = redactor(root)(fast_forward.stderr.strip())
            raise RuntimeError(f"Git could not fast-forward origin/main: {explanation}" if explanation else
                               "Git could not fast-forward origin/main; check the local checkout")
        incoming = _name_status(git("diff", "--name-status", "-z", "--no-renames", bases[0], upstream))
        if not incoming or any(
            kind != "A" or not name.startswith("queues/incoming/") or not name.lower().endswith(".json")
            for kind, name in incoming
        ):
            raise RuntimeError("Local main and origin/main diverged. The remote has changes other than new incoming "
                               "JSON queues; merge origin/main locally before checking queues again.")
        for _, name in incoming:
            target = root / name
            if target.exists() or target.is_symlink() or target.resolve() != root.resolve() / name:
                raise RuntimeError(f"A local path already exists or redirects the incoming queue {name}. "
                                   "Resolve that path locally before checking queues again.")
        git("merge", "--no-ff", "--no-edit", "--no-overwrite-ignore", "-Xno-renames", upstream)
    head = git("rev-parse", "HEAD")
    git("merge-base", "--is-ancestor", upstream, head)
    if git("status", "--porcelain", "--untracked-files=normal") or git("branch", "--show-current") != "main":
        raise RuntimeError("Git worktree or branch changed during sync; start again")
    if incoming_changes is not None and previous != head:
        changes = git("diff", "--name-status", "-z", "--no-renames", previous, head, "--", "queues/incoming")
        for kind, name in _name_status(changes):
            if kind in {"A", "M", "T"} and name.casefold().endswith(".json"):
                incoming_changes[name] = "New" if kind == "A" else "Updated"
    if commit_state is not None:
        commit_state["on_github"] = head == upstream
    return head, git("show", "-s", "--format=%cI", head)


def push_to_main(root: Path, run=subprocess.run) -> str:
    remote = _manager_git(root, run, "remote", "get-url", "--push", "--all", "origin")
    urls = remote.stdout.splitlines()
    if remote.returncode or len(urls) != 1 or not _expected_github_remote(urls[0].strip()):
        raise RuntimeError("origin push URL must point to github.com/KY-2000/google-img-generation")

    local = _manager_git(root, run, "rev-parse", "--verify", "refs/heads/main")
    sha = local.stdout.strip()
    if local.returncode or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise RuntimeError("Could not read the committed tip of local main")

    pushed = _manager_git(root, run, "-c", "remote.origin.mirror=false", "push", "--porcelain",
                          "--no-follow-tags", "origin", f"{sha}:refs/heads/main")
    if pushed.returncode:
        output = pushed.stdout + "\n" + pushed.stderr
        if re.search(r"non-fast-forward|\(fetch first\)", output, re.I):
            raise RuntimeError("origin/main advanced before the push. Sync and retry.")
        detail = redactor(root)(next((line.strip() for line in reversed(output.splitlines())
                                     if line.startswith(("remote:", "fatal:"))), "Check GitHub access and branch rules."))
        raise RuntimeError(f"Git push to origin/main failed (exit {pushed.returncode}). {detail}")
    return sha


def verify_reviewed_checkout(root: Path, commit: str) -> None:
    result = subprocess.run(["git", "status", "--porcelain=v2", "--branch", "--untracked-files=normal"],
                            cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=30)
    lines = result.stdout.splitlines()
    if (result.returncode or f"# branch.oid {commit}" not in lines or "# branch.head main" not in lines
            or any(not line.startswith("# ") for line in lines)):
        raise RuntimeError("Git checkout changed since preview. Close it and check queues again.")


def validate_cdp(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"} or (
        parts.port is None or parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/")
    ):
        raise ValueError("CDP must be a local HTTP endpoint such as http://127.0.0.1:9222")
    return url.rstrip("/")


def cdp_connected(url: str) -> bool:
    try:
        with build_opener(ProxyHandler({})).open(validate_cdp(url) + "/json/version", timeout=2) as response:
            version = json.load(response)
            return (response.status == 200 and isinstance(version, dict)
                    and bool(version.get("webSocketDebuggerUrl")))
    except (OSError, ValueError):
        return False


def open_adobe_sign_in(root: Path, url: str, profile: str | None, *, log) -> None:
    url = validate_cdp(url)
    ensure_edge_cdp(root, url, profile, log=log, should_stop=lambda: False)
    contributor = quote("https://contributor.stock.adobe.com/en/uploads", safe="")
    request = Request(f"{url}/json/new?{contributor}", method="PUT")
    with build_opener(ProxyHandler({})).open(request, timeout=5):
        pass


def ensure_edge_cdp(root: Path, url: str, profile: str | None, *, log, should_stop, platform="Adobe") -> bool:
    url = validate_cdp(url)
    if should_stop():
        return False
    if cdp_connected(url):
        log("Connected to the existing Edge session.", browser="Connected")
        return True
    if os.name == "nt":
        executable = shutil.which("msedge.exe")
        if not executable:
            for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
                folder = os.environ.get(key)
                if not folder:
                    continue
                candidate = Path(folder) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                if candidate.is_file():
                    executable = str(candidate)
                    break
        default_profile = Path.home() / ".edge-xhs-adobe-automation"
        launch_options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    elif sys.platform == "darwin":
        bundle_binary = Path("Microsoft Edge.app/Contents/MacOS/Microsoft Edge")
        candidates = (folder / bundle_binary for folder in (Path("/Applications"), Path.home() / "Applications"))
        executable = next((str(candidate) for candidate in candidates if candidate.is_file()), None)
        default_profile = root / "output" / "adobe-edge-cdp"
        launch_options = {"start_new_session": True}
    else:
        raise RuntimeError(f"Edge CDP is unavailable at {url}. Start the browser with remote debugging and retry.")
    if not executable:
        raise RuntimeError("Microsoft Edge executable was not found. Launch the automation profile manually.")

    directory = Path(profile).expanduser() if profile else default_profile
    directory = (root / directory).resolve()
    port = urlsplit(url).port
    log(f"Starting Edge for {platform} upload on port {port} with profile {directory}", browser="Starting Edge")
    subprocess.Popen(
        [executable, f"--remote-debugging-port={port}", f"--user-data-dir={directory}",
         "--no-first-run", "--new-window", "about:blank"],
        cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        **launch_options,
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if should_stop():
            return False
        if cdp_connected(url):
            log(f"Edge started and is ready for {platform} upload.", browser="Connected")
            return True
        time.sleep(0.4)
    log(f"Edge did not open its CDP endpoint at {url}.", browser="Disconnected")
    raise RuntimeError(f"Edge CDP did not become ready at {url}. If the automation profile is already open "
                       "without remote debugging, close that window and retry.")


@contextmanager
def manager_lock(path: Path):
    """OS file lock releases on crash; the lock file is never deleted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ManagerBusyError("Another Batch Manager is running") from exc
        yield
