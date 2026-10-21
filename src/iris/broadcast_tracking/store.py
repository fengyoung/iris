"""SQLite state with short transactions, revision checks and fenced leases."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Iterator
from uuid import uuid4

from iris.core.exceptions import IrisRuntimeError, IrisValueError

SCHEMA_VERSION = 1


class StoreError(IrisRuntimeError):
    """Persistence failure."""


class ConflictError(StoreError):
    """Revision, uniqueness, budget or lease conflict."""


class StoreValueError(IrisValueError):
    """Invalid store input."""


_GENERIC = frozenset({"artifacts", "facts", "findings", "issues", "coverage"})
_TABLES = _GENERIC | {"projects", "streams", "drafts", "plans", "raw_messages",
                       "jobs", "job_steps", "model_attempts", "outbox"}


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise StoreValueError(f"Invalid finite JSON: {exc}") from exc


def _now(value: float | None = None) -> float:
    stamp = time.time() if value is None else value
    if not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
        raise StoreValueError("Time must be finite epoch seconds")
    return float(stamp)


def _decode(row: sqlite3.Row | None) -> Any:
    if row is None:
        return None
    result = dict(row)
    for key in ("payload", "result", "receipt"):
        if key in result and result[key] is not None:
            result[key] = json.loads(result[key])
    return result


class BroadcastStore:
    """File-backed store; every operation closes its connection.

    transaction() groups operations on this thread. Do not perform external I/O
    in that scope. Pending model reservations survive crashes and consume budget.
    """

    def __init__(self, path: str | Path):
        if str(path) == ":memory:":
            raise StoreValueError("Per-operation connections require a file database")
        self.path = Path(path)
        self._local = threading.local()
        self._closed = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._initialize()
        except OSError as exc:
            raise StoreError(f"Cannot initialize database: {exc}") from exc

    def __enter__(self) -> BroadcastStore:
        if self._closed:
            raise StoreError("Store is closed")
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def close(self) -> None:
        if getattr(self._local, "connection", None) is not None:
            raise StoreError("Cannot close in a transaction")
        self._closed = True

    def _connect(self) -> sqlite3.Connection:
        if self._closed:
            raise StoreError("Store is closed")
        conn = sqlite3.connect(str(self.path), timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[BroadcastStore]:
        """Atomic public operations; nested scopes use rollback savepoints."""
        current = getattr(self._local, "connection", None)
        conn = current
        savepoint = "s" + uuid4().hex
        try:
            if conn is None:
                conn = self._connect()
                conn.execute("BEGIN IMMEDIATE")
                self._local.connection = conn
            else:
                conn.execute(f"SAVEPOINT {savepoint}")
            try:
                yield self
            except BaseException:
                if current is None:
                    conn.rollback()
                else:
                    conn.execute(f"ROLLBACK TO {savepoint}")
                    conn.execute(f"RELEASE {savepoint}")
                raise
            else:
                if current is None:
                    conn.commit()
                else:
                    conn.execute(f"RELEASE {savepoint}")
        except sqlite3.IntegrityError as exc:
            raise ConflictError(f"Constraint conflict: {exc}") from exc
        except sqlite3.Error as exc:
            raise StoreError(f"SQLite failure: {exc}") from exc
        finally:
            if current is None and conn is not None:
                self._local.connection = None
                conn.close()

    @contextmanager
    def _operation(self) -> Iterator[sqlite3.Connection]:
        with self.transaction():
            yield self._local.connection

    def _initialize(self) -> None:
        with self._operation() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise StoreError(f"Unsupported schema version {version}; expected {SCHEMA_VERSION}")
            if version == SCHEMA_VERSION:
                return
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                raise StoreError("Unversioned nonempty database")
            statements = [
                "CREATE TABLE projects (id TEXT PRIMARY KEY, payload TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, current_plan_id TEXT REFERENCES plans(id), created_at REAL NOT NULL, updated_at REAL NOT NULL)",
                "CREATE TABLE streams (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), payload TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL)",
                "CREATE TABLE drafts (id TEXT PRIMARY KEY REFERENCES projects(id), project_id TEXT NOT NULL UNIQUE REFERENCES projects(id), payload TEXT NOT NULL, revision INTEGER NOT NULL, content_hash TEXT NOT NULL, updated_at REAL NOT NULL)",
                "CREATE TABLE plans (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), parent_id TEXT REFERENCES plans(id), payload TEXT NOT NULL, revision INTEGER NOT NULL, content_hash TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(project_id,revision))",
                "CREATE TRIGGER plans_no_update BEFORE UPDATE ON plans BEGIN SELECT RAISE(ABORT,'published plans are immutable'); END",
                "CREATE TRIGGER plans_no_delete BEFORE DELETE ON plans BEGIN SELECT RAISE(ABORT,'published plans are immutable'); END",
                "CREATE TABLE raw_messages (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), stream_id TEXT NOT NULL REFERENCES streams(id), chat_id TEXT NOT NULL, message_id TEXT NOT NULL, revision_hash TEXT NOT NULL, payload TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(chat_id,message_id,revision_hash))",
                "CREATE TABLE raw_associations (stream_id TEXT NOT NULL REFERENCES streams(id), raw_id TEXT NOT NULL REFERENCES raw_messages(id), project_id TEXT NOT NULL REFERENCES projects(id), PRIMARY KEY(stream_id,raw_id))",
                "CREATE TABLE jobs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), plan_id TEXT REFERENCES plans(id), kind TEXT NOT NULL, request_id TEXT, payload TEXT NOT NULL, result TEXT, status TEXT NOT NULL DEFAULT 'queued', lease_owner TEXT, lease_token TEXT, lease_until REAL, available_at REAL NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(project_id,request_id))",
                "CREATE INDEX jobs_ready ON jobs(status,available_at,created_at)",
                "CREATE TABLE job_steps (id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), name TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL, updated_at REAL NOT NULL, UNIQUE(job_id,name))",
                "CREATE TABLE model_attempts (id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), image_id TEXT NOT NULL, attempt INTEGER NOT NULL CHECK(attempt BETWEEN 1 AND 3), status TEXT NOT NULL DEFAULT 'pending', payload TEXT NOT NULL, result TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(job_id,image_id,attempt))",
                "CREATE TABLE outbox (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), issue_id TEXT REFERENCES issues(id), dedup_key TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, receipt TEXT, status TEXT NOT NULL DEFAULT 'pending', lease_owner TEXT, lease_token TEXT, lease_until REAL, created_at REAL NOT NULL, updated_at REAL NOT NULL)",
                "CREATE TABLE outbox_attempts (id TEXT PRIMARY KEY, outbox_id TEXT NOT NULL REFERENCES outbox(id), status TEXT NOT NULL, lease_owner TEXT, lease_token TEXT, receipt TEXT, created_at REAL NOT NULL)",
                "CREATE INDEX outbox_ready ON outbox(status,created_at)",
            ]
            for table in sorted(_GENERIC):
                statements.append(f"CREATE TABLE {table} (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), unique_key TEXT, payload TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL, UNIQUE(project_id,unique_key))")
            for statement in statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    @staticmethod
    def _table(table: str) -> str:
        if table not in _TABLES:
            raise StoreValueError(f"Unknown table: {table}")
        return table

    def get(self, table: str, record_id: str) -> dict[str, Any] | None:
        table = self._table(table)
        with self._operation() as conn:
            return _decode(conn.execute(f"SELECT * FROM {table} WHERE id=?", (record_id,)).fetchone())

    def list_records(self, table: str, project_id: str | None = None) -> list[dict[str, Any]]:
        table = self._table(table)
        if project_id is not None and table in {"job_steps", "model_attempts"}:
            raise StoreValueError("Use job-specific lookup for this table")
        with self._operation() as conn:
            sql = f"SELECT * FROM {table}"
            args: tuple[Any, ...] = ()
            if project_id is not None:
                if table == "raw_messages":
                    return [_decode(row) for row in conn.execute("SELECT r.* FROM raw_messages r WHERE EXISTS (SELECT 1 FROM raw_associations a WHERE a.raw_id=r.id AND a.project_id=?) ORDER BY r.rowid", (project_id,))]
                sql += " WHERE " + ("id" if table == "projects" else "project_id") + "=?"
                args = (project_id,)
            return [_decode(row) for row in conn.execute(sql + " ORDER BY rowid", args)]

    def create_project(self, payload: dict[str, Any], project_id: str | None = None) -> dict[str, Any]:
        ident, stamp = project_id or uuid4().hex, _now()
        with self._operation() as conn:
            conn.execute("INSERT INTO projects(id,payload,created_at,updated_at) VALUES(?,?,?,?)", (ident, _json(payload), stamp, stamp))
            return self.get("projects", ident)  # type: ignore[return-value]

    def create_stream(self, project_id: str, payload: dict[str, Any], stream_id: str | None = None) -> dict[str, Any]:
        ident, stamp = stream_id or uuid4().hex, _now()
        with self._operation() as conn:
            conn.execute("INSERT INTO streams(id,project_id,payload,created_at,updated_at) VALUES(?,?,?,?,?)", (ident, project_id, _json(payload), stamp, stamp))
            return self.get("streams", ident)  # type: ignore[return-value]

    def _update(self, table: str, ident: str, payload: dict[str, Any], expected_revision: int) -> dict[str, Any]:
        with self._operation() as conn:
            cursor = conn.execute(f"UPDATE {table} SET payload=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?", (_json(payload), _now(), ident, expected_revision))
            if cursor.rowcount != 1:
                raise ConflictError("Missing record or stale revision")
            return self.get(table, ident)  # type: ignore[return-value]

    def update_project(self, project_id: str, payload: dict[str, Any], expected_revision: int) -> dict[str, Any]:
        return self._update("projects", project_id, payload, expected_revision)

    def update_stream(self, stream_id: str, payload: dict[str, Any], expected_revision: int) -> dict[str, Any]:
        return self._update("streams", stream_id, payload, expected_revision)

    def save_draft(self, project_id: str, payload: dict[str, Any], expected_revision: int = 0) -> dict[str, Any]:
        encoded = _json(payload)
        digest = hashlib.sha256(encoded.encode()).hexdigest()
        with self._operation() as conn:
            old = self.get("drafts", project_id)
            if (old["revision"] if old else 0) != expected_revision:
                raise ConflictError("Stale draft revision")
            conn.execute("INSERT INTO drafts(id,project_id,payload,revision,content_hash,updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,revision=excluded.revision,content_hash=excluded.content_hash,updated_at=excluded.updated_at", (project_id, project_id, encoded, expected_revision + 1, digest, _now()))
            return self.get("drafts", project_id)  # type: ignore[return-value]

    def publish_plan(self, project_id: str, expected_revision: int, expected_hash: str | None = None) -> dict[str, Any]:
        with self._operation() as conn:
            draft, project = self.get("drafts", project_id), self.get("projects", project_id)
            if not project or not draft or draft["revision"] != expected_revision or (expected_hash is not None and draft["content_hash"] != expected_hash):
                raise ConflictError("Draft revision/hash changed")
            previous = conn.execute("SELECT * FROM plans WHERE project_id=? AND revision=?", (project_id, expected_revision)).fetchone()
            if previous:
                return _decode(previous)
            ident = uuid4().hex
            conn.execute("INSERT INTO plans VALUES(?,?,?,?,?,?,?)", (ident, project_id, project["current_plan_id"], _json(draft["payload"]), expected_revision, draft["content_hash"], _now()))
            conn.execute("UPDATE projects SET current_plan_id=?,revision=revision+1,updated_at=? WHERE id=?", (ident, _now(), project_id))
            return self.get("plans", ident)  # type: ignore[return-value]

    def get_published_plan(self, project_id: str) -> dict[str, Any] | None:
        with self._operation():
            project = self.get("projects", project_id)
            return self.get("plans", project["current_plan_id"]) if project and project["current_plan_id"] else None

    def put_record(self, table: str, payload: dict[str, Any], record_id: str | None = None,
                   project_id: str | None = None, unique_key: str | None = None,
                   expected_revision: int | None = None) -> dict[str, Any]:
        if table not in _GENERIC:
            raise StoreValueError("Only generic domain tables can be written here")
        with self._operation() as conn:
            old = self.get(table, record_id) if record_id else None
            if old:
                if table in {"findings", "artifacts"}:
                    raise ConflictError("Snapshots are immutable; create a new record")
                if expected_revision is None:
                    raise StoreValueError("Updating requires expected_revision")
                if project_id is not None and old["project_id"] != project_id:
                    raise ConflictError("Cannot move records across projects")
                return self._update(table, old["id"], payload, expected_revision)
            if project_id is None:
                raise StoreValueError("project_id is required")
            if expected_revision not in (None, 0):
                raise ConflictError("Missing record")
            ident, stamp = record_id or uuid4().hex, _now()
            conn.execute(f"INSERT INTO {table}(id,project_id,unique_key,payload,created_at,updated_at) VALUES(?,?,?,?,?,?)", (ident, project_id, unique_key, _json(payload), stamp, stamp))
            return self.get(table, ident)  # type: ignore[return-value]

    def add_raw_revision(self, stream_id: str, chat_id: str, message_id: str,
                         revision_hash: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._operation() as conn:
            stream = self.get("streams", stream_id)
            if not stream:
                raise StoreValueError("Unknown stream")
            conn.execute("INSERT INTO raw_messages VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(chat_id,message_id,revision_hash) DO NOTHING", (uuid4().hex, stream["project_id"], stream_id, chat_id, message_id, revision_hash, _json(payload), _now()))
            raw = _decode(conn.execute("SELECT * FROM raw_messages WHERE chat_id=? AND message_id=? AND revision_hash=?", (chat_id, message_id, revision_hash)).fetchone())
            conn.execute("INSERT INTO raw_associations(stream_id,raw_id,project_id) VALUES(?,?,?) ON CONFLICT DO NOTHING", (stream_id, raw["id"], stream["project_id"]))
            return raw

    def list_raw_for_stream(self, stream_id: str) -> list[dict[str, Any]]:
        """Read immutable revisions via the stream association, not first owner."""
        with self._operation() as conn:
            return [_decode(row) for row in conn.execute("SELECT r.* FROM raw_messages r JOIN raw_associations a ON a.raw_id=r.id WHERE a.stream_id=? ORDER BY r.created_at,r.rowid", (stream_id,))]

    def find_by_key(self, table: str, project_id: str, unique_key: str) -> dict[str, Any] | None:
        if table not in _GENERIC:
            raise StoreValueError("Only domain tables have generic unique keys")
        with self._operation() as conn:
            return _decode(conn.execute(f"SELECT * FROM {table} WHERE project_id=? AND unique_key=?", (project_id, unique_key)).fetchone())

    def enqueue_job(self, project_id: str, kind: str, payload: dict[str, Any] | None = None,
                    request_id: str | None = None, plan_id: str | None = None,
                    available_at: float | None = None) -> dict[str, Any]:
        with self._operation() as conn:
            if plan_id is None:
                plan = self.get_published_plan(project_id)
                plan_id = plan["id"] if plan else None
            if plan_id:
                plan = self.get("plans", plan_id)
                if not plan or plan["project_id"] != project_id:
                    raise StoreValueError("Job plan belongs to another project")
            ident, stamp = uuid4().hex, _now()
            conn.execute("INSERT INTO jobs(id,project_id,plan_id,kind,request_id,payload,available_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,request_id) DO NOTHING", (ident, project_id, plan_id, kind, request_id, _json(payload or {}), _now(available_at), stamp, stamp))
            if request_id is not None:
                return _decode(conn.execute("SELECT * FROM jobs WHERE project_id=? AND request_id=?", (project_id, request_id)).fetchone())
            return self.get("jobs", ident)  # type: ignore[return-value]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self.get("jobs", job_id)

    def list_jobs(self, project_id: str | None = None) -> list[dict[str, Any]]:
        return self.list_records("jobs", project_id)

    def _claim(self, table: str, owner: str, lease_seconds: float, now: float | None,
               project_id: str | None) -> dict[str, Any] | None:
        stamp = _now(now)
        if not owner or not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise StoreValueError("Owner and positive finite lease required")
        pending, running = ("queued", "running") if table == "jobs" else ("pending", "sending")
        with self._operation() as conn:
            self.recover_expired(stamp)
            sql = f"SELECT id FROM {table} WHERE status=?"
            args: list[Any] = [pending]
            if table == "jobs":
                sql += " AND available_at<=? AND NOT EXISTS (SELECT 1 FROM jobs active WHERE active.project_id=jobs.project_id AND active.status='running')"
                args.append(stamp)
            if project_id is not None:
                sql += " AND project_id=?"
                args.append(project_id)
            row = conn.execute(sql + " ORDER BY created_at,rowid LIMIT 1", args).fetchone()
            if not row:
                return None
            conn.execute(f"UPDATE {table} SET status=?,lease_owner=?,lease_token=?,lease_until=?,updated_at=? WHERE id=?", (running, owner, uuid4().hex, stamp + lease_seconds, stamp, row["id"]))
            return self.get(table, row["id"])

    def claim_job(self, owner: str, lease_seconds: float = 60, now: float | None = None,
                  project_id: str | None = None) -> dict[str, Any] | None:
        return self._claim("jobs", owner, lease_seconds, now, project_id)

    def _lease(self, table: str, ident: str, token: str,
               now: float | None = None) -> dict[str, Any]:
        row = self.get(table, ident)
        running = "running" if table == "jobs" else "sending"
        if not row or row["status"] != running or not token or row["lease_token"] != token or row["lease_until"] <= _now(now):
            raise ConflictError("Lease expired, cancelled or replaced")
        return row

    def heartbeat_job(self, job_id: str, lease_token: str, lease_seconds: float = 60,
                      now: float | None = None) -> dict[str, Any]:
        stamp = _now(now)
        if not math.isfinite(lease_seconds) or lease_seconds <= 0:
            raise StoreValueError("Positive finite lease required")
        with self._operation() as conn:
            self._lease("jobs", job_id, lease_token, stamp)
            conn.execute("UPDATE jobs SET lease_until=?,updated_at=? WHERE id=?", (stamp + lease_seconds, stamp, job_id))
            return self.get_job(job_id)  # type: ignore[return-value]

    def finish_job(self, job_id: str, lease_token: str, status: str = "succeeded",
                   payload: dict[str, Any] | None = None, *, result: dict[str, Any] | None = None,
                   now: float | None = None) -> dict[str, Any]:
        if status not in {"succeeded", "failed", "cancelled", "budget_exhausted", "timed_out"}:
            raise StoreValueError("Invalid terminal job status")
        with self._operation() as conn:
            self._lease("jobs", job_id, lease_token, now)
            conn.execute("UPDATE jobs SET status=?,result=?,lease_owner=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE id=?", (status, _json(result if result is not None else payload or {}), _now(now), job_id))
            return self.get_job(job_id)  # type: ignore[return-value]

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        with self._operation() as conn:
            conn.execute("UPDATE jobs SET status='cancelled',lease_owner=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE id=? AND status IN ('queued','running')", (_now(), job_id))
            return self.get_job(job_id)

    def recover_expired(self, now: float | None = None) -> dict[str, int]:
        stamp = _now(now)
        with self._operation() as conn:
            jobs = conn.execute("UPDATE jobs SET status='queued',lease_owner=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE status='running' AND lease_until<=?", (stamp, stamp)).rowcount
            conn.execute("INSERT INTO outbox_attempts(id,outbox_id,status,lease_owner,lease_token,receipt,created_at) SELECT lower(hex(randomblob(16))),id,'uncertain',lease_owner,lease_token,receipt,? FROM outbox WHERE status='sending' AND lease_until<=?", (stamp, stamp))
            outbox = conn.execute("UPDATE outbox SET status='uncertain',lease_owner=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE status='sending' AND lease_until<=?", (stamp, stamp)).rowcount
            return {"jobs": jobs, "outbox": outbox}

    def save_job_step(self, job_id: str, name: str, payload: dict[str, Any],
                      status: str = "succeeded", lease_token: str = "",
                      now: float | None = None) -> dict[str, Any]:
        with self._operation() as conn:
            self._lease("jobs", job_id, lease_token, now)
            conn.execute("INSERT INTO job_steps VALUES(?,?,?,?,?,?) ON CONFLICT(job_id,name) DO UPDATE SET payload=excluded.payload,status=excluded.status,updated_at=excluded.updated_at", (uuid4().hex, job_id, name, status, _json(payload), _now(now)))
            return _decode(conn.execute("SELECT * FROM job_steps WHERE job_id=? AND name=?", (job_id, name)).fetchone())

    def reserve_attempt(self, job_id: str, image_id: str,
                        payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._operation() as conn:
            count = conn.execute("SELECT count(*) FROM model_attempts WHERE job_id=? AND image_id=?", (job_id, image_id)).fetchone()[0]
            if count >= 3:
                raise ConflictError("Image/job model attempt limit (3) exhausted")
            job = self.get_job(job_id)
            if not job or job["status"] != "running" or job["lease_until"] <= _now():
                raise ConflictError("Job missing, not running or lease expired")
            ident, stamp = uuid4().hex, _now()
            conn.execute("INSERT INTO model_attempts(id,job_id,image_id,attempt,payload,created_at,updated_at) VALUES(?,?,?,?,?,?,?)", (ident, job_id, image_id, count + 1, _json(payload or {}), stamp, stamp))
            return self.get_attempt(ident)  # type: ignore[return-value]

    def get_attempt(self, attempt_id: str) -> dict[str, Any] | None:
        return self.get("model_attempts", attempt_id)

    def list_attempts(self, job_id: str, image_id: str | None = None) -> list[dict[str, Any]]:
        with self._operation() as conn:
            sql, args = "SELECT * FROM model_attempts WHERE job_id=?", [job_id]
            if image_id is not None:
                sql += " AND image_id=?"
                args.append(image_id)
            return [_decode(row) for row in conn.execute(sql + " ORDER BY created_at,attempt", args)]

    def finish_attempt(self, attempt_id: str, status: str = "succeeded",
                       result: dict[str, Any] | None = None) -> dict[str, Any]:
        if status not in {"succeeded", "failed", "uncertain"}:
            raise StoreValueError("Invalid attempt status")
        with self._operation() as conn:
            changed = conn.execute("UPDATE model_attempts SET status=?,result=?,updated_at=? WHERE id=? AND status='pending'", (status, _json(result or {}), _now(), attempt_id)).rowcount
            if changed != 1:
                raise ConflictError("Attempt missing or already completed")
            return self.get_attempt(attempt_id)  # type: ignore[return-value]

    def enqueue_outbox(self, project_id: str, dedup_key: str, payload: dict[str, Any],
                       issue_id: str | None = None) -> dict[str, Any]:
        with self._operation() as conn:
            if issue_id:
                issue = self.get("issues", issue_id)
                if not issue or issue["project_id"] != project_id:
                    raise StoreValueError("Issue belongs to another project")
            old = conn.execute("SELECT * FROM outbox WHERE dedup_key=?", (dedup_key,)).fetchone()
            if old:
                if old["project_id"] != project_id or old["payload"] != _json(payload):
                    raise ConflictError("Dedup key reused for different delivery")
                return _decode(old)
            ident, stamp = uuid4().hex, _now()
            conn.execute("INSERT INTO outbox(id,project_id,issue_id,dedup_key,payload,created_at,updated_at) VALUES(?,?,?,?,?,?,?)", (ident, project_id, issue_id, dedup_key, _json(payload), stamp, stamp))
            return self.get("outbox", ident)  # type: ignore[return-value]

    def get_job_steps(self, job_id: str) -> list[dict[str, Any]]:
        with self._operation() as conn:
            return [_decode(row) for row in conn.execute("SELECT * FROM job_steps WHERE job_id=? ORDER BY rowid", (job_id,))]

    def list_outbox_attempts(self, outbox_id: str) -> list[dict[str, Any]]:
        with self._operation() as conn:
            return [_decode(row) for row in conn.execute("SELECT * FROM outbox_attempts WHERE outbox_id=? ORDER BY rowid", (outbox_id,))]

    def retry_outbox(self, outbox_id: str) -> dict[str, Any]:
        """Only explicit not-sent failure is retryable; uncertain is never resent."""
        with self._operation() as conn:
            row = self.get("outbox", outbox_id)
            if not row or row["status"] != "failed":
                raise ConflictError("Only failed deliveries can be retried")
            conn.execute("UPDATE outbox SET status='pending',receipt=NULL,updated_at=? WHERE id=?", (_now(), outbox_id))
            return self.get("outbox", outbox_id)  # type: ignore[return-value]

    def claim_outbox(self, owner: str, lease_seconds: float = 60, now: float | None = None,
                     project_id: str | None = None) -> dict[str, Any] | None:
        return self._claim("outbox", owner, lease_seconds, now, project_id)

    def finish_outbox(self, outbox_id: str, lease_token: str, status: str,
                      receipt: dict[str, Any] | None = None,
                      now: float | None = None) -> dict[str, Any]:
        if status not in {"sent", "failed", "uncertain", "suppressed"}:
            raise StoreValueError("Invalid delivery status")
        with self._operation() as conn:
            row = self._lease("outbox", outbox_id, lease_token, now)
            conn.execute("INSERT INTO outbox_attempts VALUES(?,?,?,?,?,?,?)", (uuid4().hex, outbox_id, status, row["lease_owner"], lease_token, _json(receipt or {}), _now(now)))
            conn.execute("UPDATE outbox SET status=?,receipt=?,lease_owner=NULL,lease_token=NULL,lease_until=NULL,updated_at=? WHERE id=?", (status, _json(receipt or {}), _now(now), outbox_id))
            return self.get("outbox", outbox_id)  # type: ignore[return-value]
