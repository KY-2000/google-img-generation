"""Durable first-writer ownership of production queues, without editing main."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from .manager_runtime import _expected_github_remote

REF = "refs/heads/stock-queue-claims-v1"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def queue_key(queue):
    # Ignore machine-assigned numbers, queue order, paths and planning timestamps.
    items = [{k: v for k, v in asset.items() if k not in {"asset_id", "research"}}
             for asset in queue["assets"]]
    if not items:
        raise ValueError("Cannot claim an empty queue")
    return digest(sorted(map(digest, items)))


class QueueClaims:
    def __init__(self, root: Path, registry):
        self.root = root
        # Persist the random installation ID independently of the Git worktree.
        with registry.connection as db:
            db.execute("CREATE TABLE IF NOT EXISTS queue_device (id INTEGER PRIMARY KEY CHECK(id=1), token TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO queue_device VALUES(1, lower(hex(randomblob(16))))")
            token = db.execute("SELECT token FROM queue_device WHERE id=1").fetchone()[0]
        self.db = registry.connection
        self.device = digest([sys.platform, token])
        self.head = None
        self.owners = {}

    def git(self, *args, data: bytes | None = None, optional=False):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never",
                   GIT_AUTHOR_NAME="Stock Queue", GIT_COMMITTER_NAME="Stock Queue",
                   GIT_AUTHOR_EMAIL="stock@localhost", GIT_COMMITTER_EMAIL="stock@localhost")
        try:
            result = subprocess.run(["git", "-c", "remote.origin.mirror=false", *args], cwd=self.root, env=env, input=data,
                                    capture_output=True,
                                    timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("Queue claim unavailable: check Git and network. Generation stopped.") from exc
        if result.returncode:
            if optional:
                return None
            raise RuntimeError(f"Queue claim git {args[0]} failed. Check origin and GitHub permissions.")
        return result.stdout.decode("utf-8", errors="replace").strip()

    def refresh(self):
        if self.head is None:
            for opts in ([], ["--push"]):
                url = self.git("remote", "get-url", *opts, "--all", "origin")
                if not _expected_github_remote(url):
                    raise RuntimeError("Queue claims require the same KY-2000/google-img-generation origin on all devices")
        line = self.git("ls-remote", "--refs", "origin", REF)
        head = line.split()[0] if line else ""
        if head == self.head:
            return
        if not head:
            if self.head or self.db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='queue_claim_keys'"
            ).fetchone():
                raise RuntimeError("Queue claims branch disappeared; refusing to recreate")
            self.head = ""
            return
        self.git("fetch", "--no-tags", "--no-write-fetch-head", "origin", head)
        ledger = self.git("show", head + ":claims.json", optional=True)
        if ledger is None:
            # Older Windows writers left a carriage return in the tree entry name.
            ledger = self.git("show", head + ":claims.json\r")
        owners = json.loads(ledger)
        if not isinstance(owners, dict) or not all(
            isinstance(x, str) and re.fullmatch("[0-9a-f]{64}", x)
            for row in owners.items() for x in row
        ):
            raise RuntimeError("Invalid queue claims ledger")
        if any(owners.get(k) != v for k, v in self.owners.items()):
            raise RuntimeError("Queue ownership changed unexpectedly")
        self.head, self.owners = head, owners

    def acquire(self, queue, source_key=None):
        key = source_key or queue_key(queue)
        run_id = queue["run_id"]
        if not self._claim(run_id, key):
            return False
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS queue_claim_keys (run_id TEXT PRIMARY KEY, key TEXT NOT NULL)")
            self.db.execute("INSERT OR REPLACE INTO queue_claim_keys VALUES (?,?)", (run_id, key))
        return True

    def recover(self, run_id):
        if not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='queue_claim_keys'").fetchone():
            return False
        row = self.db.execute("SELECT key FROM queue_claim_keys WHERE run_id=?", (run_id,)).fetchone()
        return bool(row and self._claim(run_id, row[0]))

    def _claim(self, run_id, key):
        owner = digest([self.device, run_id])
        if self.head is None:
            self.refresh()
        for attempt in range(6):
            keys = (key, digest(["run", run_id]))
            if any(k in self.owners and self.owners[k] != owner for k in keys):
                return False
            if all(k in self.owners for k in keys):
                return True
            updated = {**self.owners, **dict.fromkeys(keys, owner)}
            ledger = (json.dumps(updated, sort_keys=True, indent=2) + "\n").encode("utf-8")
            blob = self.git("hash-object", "-w", "--stdin", data=ledger)
            tree = self.git("mktree", "-z", data=f"100644 blob {blob}\tclaims.json\0".encode("ascii"))
            parent = ["-p", self.head] if self.head else []
            tip = self.git("commit-tree", tree, *parent, "-m", "Claim queue " + key[:12])
            # Plain fast-forward push is the atomic lock, including first branch creation.
            if self.git("push", "--no-follow-tags", "origin", tip + ":" + REF, optional=True) is not None:
                self.head, self.owners = tip, updated
                return True
            previous = self.head
            self.refresh()
            if self.head == previous:
                raise RuntimeError("Cannot publish queue claim. Check GitHub write access; no image submitted.")
            time.sleep(0.1 * (attempt + 1))
        raise RuntimeError("Queue claim contention. Resume later.")
