"""Read-only source snapshots with durable schedules and pre-publication checks."""
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date, datetime, time as midnight, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import polars as pl
from pydantic import BaseModel, Field

from .errors import IngestError, NotFoundError, PrismError, ResourceLimitError
from .ingest import ingest_bytes, validate_dataset_id

log = logging.getLogger(__name__)


class RefreshConflict(PrismError):
    status_code = 409


class RefreshPolicy(BaseModel):
    source: str = Field(min_length=1, max_length=120)
    interval_minutes: int = Field(default=0, ge=0, le=43200)
    unique_key: str | None = None
    required: list[str] = Field(default_factory=list, max_length=200)
    date_column: str | None = None
    max_age_hours: int = Field(default=24, ge=1, le=87600)


def sources(settings, owner):
    examples = Path(__file__).resolve().parents[1] / "data"
    entries = {f"Example · {p.stem}": {"file": str(p)} for p in examples.glob("*.csv")}
    config = settings.root / "sources.json"
    if config.exists():
        try:
            for item in json.loads(config.read_text(encoding="utf-8")):
                if item.get("owner", "local") == owner:
                    entries[item["name"]] = item
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise IngestError("The operator source catalog is invalid.") from exc
    return entries


def read_source(spec, settings):
    if "file" in spec:
        path = settings.root / spec["file"]
        with path.open("rb") as stream:
            data = stream.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            raise ResourceLimitError("Source exceeds the upload byte limit.")
        return path.name, data

    import psycopg
    from psycopg import sql
    dsn = os.environ.get(spec.get("dsn_env", ""))
    if not dsn or not all(spec.get(k) for k in ("schema", "table", "order_by")):
        raise IngestError("PostgreSQL source configuration is incomplete.")
    statement = sql.SQL("COPY (SELECT * FROM {}.{} ORDER BY {} LIMIT {}) TO STDOUT WITH (FORMAT CSV, HEADER, ENCODING 'UTF8')").format(
        sql.Identifier(spec["schema"]), sql.Identifier(spec["table"]),
        sql.Identifier(spec["order_by"]), sql.Literal(settings.max_rows + 1))
    buf = bytearray()
    with psycopg.connect(dsn, connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '30s'")
        cur.execute("SET LOCAL TIME ZONE 'UTC'")
        with cur.copy(statement) as rows:
            for chunk in rows:
                if len(buf) + len(chunk) > settings.max_upload_bytes:
                    raise ResourceLimitError("Source exceeds the upload byte limit.")
                buf.extend(chunk)
    return "snapshot.csv", bytes(buf)


def quality(before, candidate, policy):
    old = {c.name: c.dtype for c in before.columns}
    new = {c.name: c.dtype for c in candidate.columns}
    issues = [f"Schema changed for {name} ({old.get(name, 'absent')} → {new.get(name, 'absent')})."
              for name in sorted(old.keys() | new.keys()) if old.get(name) != new.get(name)]
    configured = set(policy.required) | {policy.unique_key, policy.date_column}
    issues.extend(f"Rule column {name} is missing." for name in sorted(n for n in configured if n and n not in new))
    frame = pl.read_parquet(candidate.parquet_path)
    for name in sorted(set(policy.required + ([policy.unique_key] if policy.unique_key else []))):
        if name in new:
            series = frame[name]
            missing = series.null_count() + (int(series.is_nan().sum()) if series.dtype.is_float() else 0)
            if missing:
                issues.append(f"{name} has {missing} missing value(s).")
    if policy.unique_key in new:
        series = frame[policy.unique_key].drop_nulls()
        duplicate = len(series) - series.n_unique()
        if duplicate:
            issues.append(f"{policy.unique_key} has {duplicate} repeated key(s).")
    if policy.date_column in new:
        latest = frame[policy.date_column].max()
        if isinstance(latest, date) and not isinstance(latest, datetime):
            latest = datetime.combine(latest, midnight.min)
        if not isinstance(latest, datetime):
            issues.append(f"{policy.date_column} has no usable latest timestamp.")
        else:
            if latest.tzinfo is None:
                latest = latest.replace(tzinfo=timezone.utc)
            age = (datetime.now(timezone.utc) - latest).total_seconds() / 3600
            if age > policy.max_age_hours or age < 0:
                issues.append(f"Newest {policy.date_column} is {latest.isoformat()} (allowed age 0–{policy.max_age_hours} hours).")
    return issues


@contextmanager
def connection(service):
    with closing(sqlite3.connect(service.settings.db_path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def current(service, dataset, owner):
    if service.store.get_dataset_owner(dataset) != owner:
        raise NotFoundError("Dataset not found.")
    version = service.store.latest_version(dataset)
    if not version:
        raise NotFoundError("Dataset version not found.")
    return version


def configure(service, dataset, owner, policy):
    dv = current(service, dataset, owner)
    validate_dataset_id(dataset)
    if policy.source not in sources(service.settings, owner):
        raise IngestError("Choose a configured source.")
    columns = {c.name: c for c in dv.columns}
    if any(name and name not in columns for name in [*policy.required, policy.unique_key, policy.date_column]):
        raise IngestError("A quality rule references an unknown column.")
    if policy.date_column and not columns[policy.date_column].is_temporal:
        raise IngestError("Freshness requires a date or datetime column.")
    due = time.time() + policy.interval_minutes * 60 if policy.interval_minutes else None
    with connection(service) as db:
        changed = db.execute("""INSERT INTO refresh_policies(dataset,policy,due) VALUES(?,?,?)
            ON CONFLICT(dataset) DO UPDATE SET policy=excluded.policy,due=excluded.due
            WHERE token IS NULL OR lease < ?""", (dataset, policy.model_dump_json(), due, time.time()))
        if not changed.rowcount:
            raise RefreshConflict("A refresh is in progress.")


def status(service, dataset, owner):
    dv = current(service, dataset, owner)
    with connection(service) as db:
        row = db.execute("SELECT * FROM refresh_policies WHERE dataset=?", (dataset,)).fetchone()
        runs = db.execute("SELECT payload FROM refresh_runs WHERE dataset=? ORDER BY id DESC LIMIT 20", (dataset,))
        return dict(sources=sorted(sources(service.settings, owner)), latest=dv.id,
                    policy=json.loads(row["policy"]) if row else None, due=row["due"] if row else None,
                    busy=bool(row and row["token"] and row["lease"] > time.time()),
                    runs=[json.loads(r[0]) for r in runs])


def run_refresh(service, dataset, owner, scheduled=False):
    before = current(service, dataset, owner)
    token = uuid4().hex
    started = time.time()
    with connection(service) as db:
        row = db.execute("""UPDATE refresh_policies SET token=?, lease=? WHERE dataset=?
            AND (token IS NULL OR lease < ?) AND (?=0 OR due<=?) RETURNING policy""",
            (token, started + 900, dataset, started, scheduled, started)).fetchone()
        if not row:
            raise RefreshConflict("Configure the source first, or wait for the current refresh.")
    policy = RefreshPolicy.model_validate_json(row[0])
    settings = service.settings
    outcome = dict(source=policy.source, started=started, trigger="scheduled" if scheduled else "manual",
                   status="rejected", version=before.id, issues=[])
    candidate = None
    files = []
    try:
        with TemporaryDirectory(dir=settings.root) as temp:
            spec = sources(settings, owner).get(policy.source)
            if spec is None:
                raise IngestError("The configured source was removed.")
            filename, data = read_source(spec, settings)
            stage = replace(settings, root=Path(temp))
            candidate = ingest_bytes(filename, data, dataset, 1, stage, owner=owner)
            outcome["rows"] = candidate.rows
            outcome["issues"] = quality(before, candidate, policy)
            if not outcome["issues"]:
                if before.content_hash == candidate.content_hash:
                    outcome["status"] = "unchanged"
                else:
                    number = service.store.next_version_number(dataset)
                    stem = f"{dataset}_v{number}_{candidate.content_hash[:12]}"
                    artifact = settings.datasets_dir / (stem + ".parquet")
                    for src, dest in [(next(stage.uploads_dir.iterdir()), settings.uploads_dir / (stem + Path(filename).suffix.lower())),
                                      (Path(candidate.parquet_path), artifact)]:
                        src.replace(dest)
                        files.append(dest)
                    candidate = candidate.model_copy(update=dict(id=f"{dataset}:v{number}", version=number, parquet_path=str(artifact.resolve())))
                    outcome.update(status="accepted", version=candidate.id)
    except (ResourceLimitError, IngestError) as exc:
        outcome["issues"] = [str(exc) if not str(exc).startswith("Could not parse") else "Source data could not be parsed."]
    except Exception:
        outcome["issues"] = ["Source could not be read. Check its configured location, credentials and availability."]
    published = False
    try:
        with connection(service) as db:
            db.execute("BEGIN IMMEDIATE")
            due = time.time() + policy.interval_minutes * 60 if policy.interval_minutes else None
            if not db.execute("UPDATE refresh_policies SET token=NULL,lease=NULL,due=? WHERE dataset=? AND token=?",
                              (due, dataset, token)).rowcount:
                raise RefreshConflict("The refresh lease expired or the dataset was deleted.")
            latest = db.execute("SELECT version_id FROM dataset_versions WHERE dataset_id=? ORDER BY version DESC LIMIT 1", (dataset,)).fetchone()
            if not latest or latest[0] != before.id:
                outcome.update(status="rejected", version=latest[0] if latest else None, issues=["Dataset changed during refresh. Run again."])
            if outcome["status"] == "accepted":
                db.execute("INSERT INTO dataset_versions(version_id,dataset_id,version,payload,created_at) VALUES(?,?,?,?,?)",
                           (candidate.id, dataset, candidate.version, candidate.model_dump_json(), candidate.created_at.isoformat()))
            db.execute("INSERT INTO refresh_runs(dataset,payload) VALUES(?,?)", (dataset, json.dumps(outcome)))
        published = outcome["status"] == "accepted"
    finally:
        if not published:
            for path in files:
                path.unlink(missing_ok=True)
    return outcome


def run_due(service):
    with connection(service) as db:
        due = db.execute("""SELECT p.dataset,d.owner FROM refresh_policies p JOIN datasets d ON d.dataset_id=p.dataset
            WHERE due<=? AND (token IS NULL OR lease<?) ORDER BY due LIMIT 20""", (time.time(), time.time())).fetchall()
    for row in due:
        try:
            run_refresh(service, *row, scheduled=True)
        except (RefreshConflict, NotFoundError):
            continue


@contextmanager
def scheduler(service):
    stop = threading.Event()

    def tick():
        while not stop.is_set():
            try:
                run_due(service)
            except Exception:
                log.exception("Unable to process scheduled refreshes")
            stop.wait(10)
    thread = threading.Thread(target=tick, name="prism-refresh", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)
