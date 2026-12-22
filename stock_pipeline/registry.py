from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STATUSES = (
    "QUEUED", "PROMPT_READY", "IMAGE_GENERATING", "IMAGE_READY", "IMAGE_QC_FAILED",
    "METADATA_PENDING", "METADATA_READY", "METADATA_QC_FAILED", "READY_TO_STAGE",
    "STAGED", "READY_TO_UPLOAD", "UPLOADED_DRAFT", "FAILED",
)
TRANSITIONS = {
    "QUEUED": {"PROMPT_READY", "FAILED"},
    "PROMPT_READY": {"IMAGE_GENERATING", "IMAGE_READY", "FAILED"},
    "IMAGE_GENERATING": {"IMAGE_READY", "IMAGE_QC_FAILED", "FAILED"},
    "IMAGE_READY": {"METADATA_PENDING", "IMAGE_QC_FAILED", "FAILED"},
    "IMAGE_QC_FAILED": {"IMAGE_READY", "IMAGE_GENERATING", "FAILED"},
    "METADATA_PENDING": {"METADATA_READY", "METADATA_QC_FAILED", "FAILED"},
    "METADATA_READY": {"READY_TO_STAGE", "METADATA_PENDING", "FAILED"},
    "METADATA_QC_FAILED": {"METADATA_PENDING", "FAILED"},
    "READY_TO_STAGE": {"STAGED", "FAILED"},
    "STAGED": {"READY_TO_UPLOAD", "FAILED"},
    "READY_TO_UPLOAD": {"UPLOADED_DRAFT", "FAILED"},
    "UPLOADED_DRAFT": set(),
    "FAILED": {"PROMPT_READY", "IMAGE_GENERATING", "IMAGE_READY", "METADATA_PENDING"},
}


class InvalidTransition(ValueError):
    pass


def asset_config(item: dict[str, Any]) -> dict[str, Any]:
    fields = ("asset_type", "prompt", "negative_prompt", "aspect_ratio", "resolution", "remove_background", "research")
    config = {key: item[key] for key in fields if key in item}
    if config.get("asset_type") == "icon_set":
        config.pop("asset_type")
    return config


def verify_asset_identity(existing: dict[str, Any], incoming: dict[str, Any], run_id: str) -> None:
    fields = ("domain", "theme", "source_type", "topic_score", "topic_bucket", "topic_finder_version",
              "icon_1", "icon_2", "icon_3", "icon_4", "palette")
    if (existing["run_id"] != run_id or any(existing[field] != incoming.get(field, "") for field in fields)
            or json.loads(existing.get("asset_config_json", "{}")) != asset_config(incoming)):
        raise ValueError(f"asset_id {existing['asset_id']} conflicts with existing identity")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Registry:
    def __init__(self, path: Path, *, read_only: bool = False, initialize: bool = True):
        self.path = path
        if read_only:
            self.connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30.0)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.connection = sqlite3.connect(path, timeout=30.0)
        self.connection.row_factory = sqlite3.Row
        if initialize and not read_only:
            self._create_schema()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS assets (
                asset_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, domain TEXT NOT NULL,
                theme TEXT NOT NULL, source_type TEXT NOT NULL, topic_score REAL NOT NULL,
                topic_bucket TEXT NOT NULL, status TEXT NOT NULL, topic_finder_version TEXT NOT NULL,
                icon_1 TEXT NOT NULL, icon_2 TEXT NOT NULL, icon_3 TEXT NOT NULL, icon_4 TEXT NOT NULL,
                palette TEXT NOT NULL, image_prompt_version TEXT, image_model TEXT,
                metadata_prompt_version TEXT, metadata_model TEXT, generation_prompt TEXT,
                image_path TEXT, upload_filename TEXT UNIQUE, title TEXT, keywords_json TEXT,
                category_code INTEGER, category_name TEXT, created_at TEXT NOT NULL,
                generated_at TEXT, metadata_generated_at TEXT, staged_at TEXT, uploaded_at TEXT,
                error TEXT, retry_count INTEGER NOT NULL DEFAULT 0, accepted_at TEXT,
                rejected_at TEXT, rejection_reason TEXT, downloads INTEGER,
                revenue REAL, snapshot_date TEXT
            );
            CREATE TABLE IF NOT EXISTS id_allocator (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1), next_number INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO id_allocator(singleton, next_number) VALUES(1, 1);
            CREATE TABLE IF NOT EXISTS candidate_topics (
                strategy TEXT NOT NULL, candidate_id TEXT NOT NULL, domain TEXT NOT NULL,
                theme TEXT NOT NULL, source_type TEXT NOT NULL, topic_score REAL NOT NULL,
                buyer_use_case TEXT NOT NULL, differentiation_reason TEXT NOT NULL,
                similarity_risk TEXT NOT NULL, region TEXT, industry TEXT, target_role TEXT,
                problem_type TEXT, icon_1 TEXT NOT NULL, icon_2 TEXT NOT NULL,
                icon_3 TEXT NOT NULL, icon_4 TEXT NOT NULL, palette TEXT NOT NULL,
                finder_run_id TEXT NOT NULL, source_filename TEXT NOT NULL, imported_at TEXT NOT NULL,
                production_asset_id TEXT UNIQUE, production_status TEXT NOT NULL DEFAULT 'IMPORTED',
                PRIMARY KEY (strategy, candidate_id)
            );
            CREATE TABLE IF NOT EXISTS model_call_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                run_id TEXT,
                asset_id TEXT,
                operation TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                outcome TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_model_call_events_recorded_at
                ON model_call_events(recorded_at);
            CREATE TABLE IF NOT EXISTS asset_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                asset_id TEXT NOT NULL,
                run_id TEXT,
                event_type TEXT NOT NULL,
                platform TEXT,
                detail TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_asset_events_recorded_at
                ON asset_events(recorded_at);
            CREATE INDEX IF NOT EXISTS idx_asset_events_type_time
                ON asset_events(event_type, recorded_at);
            """
        )
        self.connection.commit()

        # Additive migration: old icon rows keep their original behavior.
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(assets)")}
        if "asset_config_json" not in columns:
            self.connection.execute("ALTER TABLE assets ADD COLUMN asset_config_json TEXT NOT NULL DEFAULT '{}'")
            self.connection.commit()
        if "image_provider" not in columns:
            self.connection.execute("ALTER TABLE assets ADD COLUMN image_provider TEXT")
            self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def allocate_asset_id(self) -> str:
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            return self._allocate_asset_id_locked()

    def _allocate_asset_id_locked(self) -> str:
        maximum = self.connection.execute(
            "SELECT MAX(CAST(SUBSTR(asset_id, 4) AS INTEGER)) FROM assets"
        ).fetchone()[0] or 0
        row = self.connection.execute("SELECT next_number FROM id_allocator WHERE singleton=1").fetchone()
        number = max(maximum + 1, row[0])
        if number > 9_999_999:
            raise ValueError("AST seven-digit ID range exhausted")
        self.connection.execute("UPDATE id_allocator SET next_number=? WHERE singleton=1", (number + 1,))
        return f"AST{number:06d}"

    def import_candidate(self, candidate: dict[str, Any], *, finder_run_id: str, source_filename: str) -> None:
        from .candidate_import import validate_finder_candidates
        item = validate_finder_candidates([candidate])[0]
        columns = (
            "strategy", "candidate_id", "domain", "theme", "source_type", "topic_score",
            "buyer_use_case", "differentiation_reason", "similarity_risk", "region", "industry",
            "target_role", "problem_type", "icon_1", "icon_2", "icon_3", "icon_4", "palette",
        )
        values = [item.get(column) for column in columns]
        updates = ", ".join(f"{column}=excluded.{column}" for column in columns[2:])
        with self.connection:
            self.connection.execute(
                f"""INSERT INTO candidate_topics ({', '.join(columns)}, finder_run_id, source_filename, imported_at)
                VALUES ({', '.join('?' for _ in columns)}, ?, ?, ?)
                ON CONFLICT(strategy, candidate_id) DO UPDATE SET {updates},
                finder_run_id=excluded.finder_run_id, source_filename=excluded.source_filename,
                imported_at=excluded.imported_at""",
                (*values, finder_run_id, source_filename, now_iso()),
            )

    def get_candidate(self, strategy: str, candidate_id: str) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT * FROM candidate_topics WHERE strategy=? AND candidate_id=?",
            (strategy, candidate_id),
        ).fetchone()
        return dict(row) if row else None

    def allocate_candidate_asset_id(self, strategy: str, candidate_id: str) -> str:
        with self.connection:
            self.connection.execute("BEGIN IMMEDIATE")
            row = self.connection.execute(
                "SELECT production_asset_id FROM candidate_topics WHERE strategy=? AND candidate_id=?",
                (strategy, candidate_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown candidate: {strategy}/{candidate_id}")
            if row[0]:
                return str(row[0])
            asset_id = self._allocate_asset_id_locked()
            self.connection.execute(
                """UPDATE candidate_topics SET production_asset_id=?, production_status='CONVERTED'
                WHERE strategy=? AND candidate_id=?""",
                (asset_id, strategy, candidate_id),
            )
            return asset_id

    def register_queue(self, queue: dict[str, Any]) -> None:
        from .contracts import validate_topic_queue
        queue = validate_topic_queue(queue)
        pending: list[dict[str, Any]] = []
        for item in queue["assets"]:
            existing = self.get_asset(item["asset_id"])
            incoming = {**item, "run_id": queue["run_id"]}
            for field in ("icon_1", "icon_2", "icon_3", "icon_4"):
                incoming.setdefault(field, "")
            if existing:
                verify_asset_identity(existing, item, queue["run_id"])
                continue
            pending.append({**incoming, "asset_config_json": json.dumps(asset_config(item), sort_keys=True)})
        with self.connection:
            for item in pending:
                self.connection.execute(
                    """INSERT INTO assets (
                        asset_id, run_id, domain, theme, source_type, topic_score, topic_bucket,
                        status, topic_finder_version, icon_1, icon_2, icon_3, icon_4, palette, created_at, asset_config_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'QUEUED', ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (item["asset_id"], queue["run_id"], item["domain"], item["theme"],
                     item["source_type"], item["topic_score"], item["topic_bucket"],
                     item["topic_finder_version"], item["icon_1"], item["icon_2"],
                     item["icon_3"], item["icon_4"], item["palette"], now_iso(), item["asset_config_json"]),
                )

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM assets WHERE asset_id=?", (asset_id,)).fetchone()
        return {**dict(row), **json.loads(row["asset_config_json"])} if row else None

    def list_assets(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.connection.execute("SELECT * FROM assets WHERE status=? ORDER BY asset_id", (status,))
        else:
            rows = self.connection.execute("SELECT * FROM assets ORDER BY asset_id")
        return [{**dict(row), **json.loads(row["asset_config_json"])} for row in rows]

    def transition(self, asset_id: str, new_status: str, *, error: str | None = None) -> None:
        asset = self.get_asset(asset_id)
        if not asset:
            raise KeyError(asset_id)
        if new_status not in STATUSES or new_status not in TRANSITIONS[asset["status"]]:
            raise InvalidTransition(f"invalid status transition {asset['status']} -> {new_status}")
        self.connection.execute(
            "UPDATE assets SET status=?, error=?, retry_count=retry_count + ? WHERE asset_id=?",
            (new_status, error, 1 if new_status == "FAILED" else 0, asset_id),
        )
        self.connection.commit()

    def set_status_for_test(self, asset_id: str, status: str) -> None:
        if status not in STATUSES:
            raise ValueError(status)
        self.connection.execute("UPDATE assets SET status=? WHERE asset_id=?", (status, asset_id))
        self.connection.commit()

    def update_asset(self, asset_id: str, **fields: Any) -> None:
        allowed = {
            "image_prompt_version", "image_model", "image_provider", "metadata_prompt_version", "metadata_model",
            "generation_prompt", "image_path", "upload_filename", "title", "keywords_json",
            "category_code", "category_name", "generated_at", "metadata_generated_at", "staged_at",
            "uploaded_at", "error", "retry_count",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unsupported asset fields: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{key}=?" for key in fields)
        self.connection.execute(
            f"UPDATE assets SET {assignments} WHERE asset_id=?",
            (*fields.values(), asset_id),
        )
        self.connection.commit()

    def update_performance(self, asset_id: str, **fields: Any) -> None:
        allowed = {"accepted_at", "rejected_at", "rejection_reason", "downloads", "revenue", "snapshot_date"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"unsupported performance fields: {sorted(unknown)}")
        assignments = ", ".join(f"{key}=?" for key in fields)
        self.connection.execute(f"UPDATE assets SET {assignments} WHERE asset_id=?", (*fields.values(), asset_id))
        self.connection.commit()

    def mark_failed(self, asset_id: str, error: str) -> None:
        self.connection.execute(
            "UPDATE assets SET status='FAILED', error=?, retry_count=retry_count+1 WHERE asset_id=?",
            (error, asset_id),
        )
        self.connection.commit()

    def reset_for_image(self, asset_id: str) -> None:
        self.connection.execute(
            """UPDATE assets SET status='PROMPT_READY', image_path=NULL, image_provider=NULL, generated_at=NULL,
            metadata_generated_at=NULL, title=NULL, keywords_json=NULL, category_code=NULL,
            category_name=NULL, staged_at=NULL, uploaded_at=NULL, error=NULL WHERE asset_id=?""",
            (asset_id,),
        )
        self.connection.commit()

    def reset_for_metadata(self, asset_id: str) -> None:
        asset = self.get_asset(asset_id)
        if not asset or not asset["image_path"]:
            raise ValueError(f"cannot reset metadata without an image: {asset_id}")
        self.connection.execute(
            """UPDATE assets SET status='METADATA_PENDING', metadata_generated_at=NULL,
            title=NULL, keywords_json=NULL, category_code=NULL, category_name=NULL,
            staged_at=NULL, uploaded_at=NULL, error=NULL WHERE asset_id=?""",
            (asset_id,),
        )
        self.connection.commit()

    def record_model_call(
        self,
        *,
        operation: str,
        provider: str,
        model: str,
        outcome: str,
        asset_id: str | None = None,
        run_id: str | None = None,
        recorded_at: str | None = None,
    ) -> None:
        with self.connection:
            self.connection.execute(
                """INSERT INTO model_call_events (
                    recorded_at, run_id, asset_id, operation, provider, model, outcome
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (recorded_at or now_iso(), run_id, asset_id, operation, provider, model, outcome),
            )

    def record_asset_event(
        self,
        asset_id: str,
        event_type: str,
        *,
        run_id: str | None = None,
        platform: str | None = None,
        detail: str | None = None,
        recorded_at: str | None = None,
    ) -> None:
        with self.connection:
            self.connection.execute(
                """INSERT INTO asset_events (
                    recorded_at, asset_id, run_id, event_type, platform, detail
                ) VALUES (?, ?, ?, ?, ?, ?)""",
                (recorded_at or now_iso(), asset_id, run_id, event_type, platform, detail),
            )

