"""Database layer for BeRAM reports, media, scan sessions, and processing jobs.

Default storage is a local SQLite file inside ``BERAM_DATA_DIR`` (or ``backend/``)
so local development works without configuration. In production, set
``DATABASE_URL`` to a PostgreSQL connection string (Neon, Supabase, Render,
Railway, etc.) and the same schema is created there automatically.

The media table stores binary photos/videos/frames in the database only when
Supabase Storage is not configured. When Supabase env vars are present, binary
media lives in the private bucket and ``media_assets`` stores metadata plus the
object path. Report images are cached locally only in fallback mode.
"""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    create_engine,
    delete,
    event,
    inspect,
    func,
    select,
    text,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

logger = logging.getLogger("beram.database")

BASE_DIR = Path(__file__).resolve().parent
_DATA_DIR_ENV = os.environ.get("BERAM_DATA_DIR", "").strip()
DATA_DIR = Path(_DATA_DIR_ENV).expanduser() if _DATA_DIR_ENV else BASE_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)

SQLITE_DB_PATH = DATA_DIR / "beram.db"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _strip_url_quotes(raw_url: str) -> str:
    url = raw_url.strip()
    if len(url) >= 2 and url[0] == url[-1] and url[0] in ("'", '"'):
        return url[1:-1].strip()
    return url


def normalize_database_url(raw_url: Optional[str]) -> Optional[str]:
    """Normalize common PostgreSQL URLs to the installed psycopg (v3) driver.

    Also tolerates values pasted from dashboards with surrounding quotes and
    passwords that contain an unescaped ``@`` (SQLAlchemy otherwise treats the
    text after the first ``@`` as part of the hostname, causing DNS failures).
    """
    if not raw_url or not raw_url.strip():
        return None
    url = _strip_url_quotes(raw_url)
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]

    if url.startswith("postgresql"):
        try:
            parsed = make_url(url)
        except Exception:
            parsed = None
        host = parsed.host if parsed is not None else None
        if host and "@" in host and "://" in url:
            scheme, rest = url.split("://", 1)
            userinfo, host_part = rest.rsplit("@", 1)
            if ":" in userinfo:
                username, password = userinfo.split(":", 1)
                password = password.replace("@", "%40")
                url = f"{scheme}://{username}:{password}@{host_part}"
    return url


def _validate_database_url(url: str) -> None:
    if not url.startswith("postgres"):
        return
    try:
        parsed = make_url(url)
    except Exception as exc:
        raise ValueError(
            "DATABASE_URL is not a valid PostgreSQL connection string"
        ) from exc

    raw_lower = url.lower()
    host = (parsed.host or "").strip()
    if "[your-password]" in raw_lower or "<password>" in raw_lower:
        raise ValueError(
            "DATABASE_URL still contains a password placeholder; replace it "
            "with your database password (URL-encoded if it has special characters)."
        )
    if (
        not host
        or any(marker in host for marker in ("<", ">", "{", "}", " "))
        or "session-pooler-host" in host.lower()
        or "region" in host.lower()
        or host.lower().startswith("your-")
    ):
        raise ValueError(
            "DATABASE_URL host looks like a placeholder "
            f"({host or 'missing'}). Copy the exact Session pooler URI from "
            "Supabase Dashboard -> Connect."
        )
    if host.endswith(".supabase.co") and host.startswith("db."):
        logger.warning(
            "DATABASE_URL uses Supabase direct host %s; Render may not reach "
            "IPv6-only direct database hosts. Prefer the Session pooler URI.",
            host,
        )


DATABASE_URL = (
    normalize_database_url(os.environ.get("DATABASE_URL"))
    or f"sqlite:///{SQLITE_DB_PATH.resolve().as_posix()}"
)
_validate_database_url(DATABASE_URL)


def database_backend() -> str:
    """Return the active SQLAlchemy backend without exposing credentials."""
    try:
        return make_url(DATABASE_URL).get_backend_name()
    except Exception:
        return "unknown"


def _ensure_sqlite_parent(url: str) -> None:
    try:
        parsed = make_url(url)
    except Exception:
        return
    if parsed.get_backend_name() != "sqlite":
        return
    database = parsed.database
    if not database or database == ":memory:":
        return
    path = Path(database).expanduser()
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)


_ensure_sqlite_parent(DATABASE_URL)

_engine_kwargs: dict[str, Any] = {"pool_pre_ping": True, "pool_recycle": 300}
if DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}

ENGINE = create_engine(DATABASE_URL, **_engine_kwargs)


if DATABASE_URL.startswith("sqlite"):

    @event.listens_for(ENGINE, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()


SessionLocal = sessionmaker(bind=ENGINE, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class AppMeta(Base):
    """Small key/value table for one-time migration flags."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class ScanSession(Base):
    """A camera/video scanning session that groups uploaded frames."""

    __tablename__ = "scan_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="camera")
    device_label: Mapped[Optional[str]] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class MediaAsset(Base):
    """Photos, videos, and camera frames stored in the database."""

    __tablename__ = "media_assets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="image")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="upload")
    storage_key: Mapped[Optional[str]] = mapped_column(String(255), unique=True)
    filename: Mapped[Optional[str]] = mapped_column(String(255))
    mime_type: Mapped[str] = mapped_column(
        String(100), nullable=False, default="application/octet-stream"
    )
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    width: Mapped[Optional[int]] = mapped_column(Integer)
    height: Mapped[Optional[int]] = mapped_column(Integer)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    sha256: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    data: Mapped[Optional[bytes]] = mapped_column(LargeBinary)
    external_url: Mapped[Optional[str]] = mapped_column(Text)
    storage_provider: Mapped[Optional[str]] = mapped_column(String(32))
    storage_bucket: Mapped[Optional[str]] = mapped_column(String(128))
    storage_path: Mapped[Optional[str]] = mapped_column(String(512))
    scan_session_id: Mapped[Optional[str]] = mapped_column(
        String(32), ForeignKey("scan_sessions.id", ondelete="SET NULL"), index=True
    )
    sequence_number: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        Index("ix_media_session_sequence", "scan_session_id", "sequence_number"),
        Index("ix_media_created_at", "created_at"),
    )


class ProcessingJob(Base):
    """Queue row for future asynchronous model inference (keeps API responsive)."""

    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    media_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("media_assets.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    confidence: Mapped[Optional[float]] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[Optional[str]] = mapped_column(Text)
    result_json: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_jobs_status_created", "status", "created_at"),
        Index("ix_jobs_media", "media_id"),
    )


class Report(Base):
    """Road-damage report generated from an image with GPS coordinates."""

    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="minor")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    detections_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pothole_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    crack_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    frame_severity: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp: Mapped[str] = mapped_column(String(40), nullable=False)
    epoch: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    image_url: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    media_id: Mapped[Optional[str]] = mapped_column(
        String(32), ForeignKey("media_assets.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (
        Index("ix_reports_epoch", "epoch"),
        Index("ix_reports_created_at", "created_at"),
    )


@contextmanager
def session_scope():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    Base.metadata.create_all(bind=ENGINE)
    # Lightweight additive migration for existing local SQLite/Postgres databases
    # created before Supabase Storage columns were introduced.
    inspector = inspect(ENGINE)
    if "media_assets" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("media_assets")}
    additions = (
        ("storage_provider", "VARCHAR(32)"),
        ("storage_bucket", "VARCHAR(128)"),
        ("storage_path", "VARCHAR(512)"),
    )
    with ENGINE.begin() as connection:
        for name, sql_type in additions:
            if name not in existing:
                connection.execute(
                    text(f"ALTER TABLE media_assets ADD COLUMN {name} {sql_type}")
                )

    # Lightweight additive migration for reports table (per-class counts + frame severity)
    report_additions = (
        ("pothole_count", "INTEGER DEFAULT 0"),
        ("crack_count", "INTEGER DEFAULT 0"),
        ("frame_severity", "VARCHAR(16) DEFAULT 'none'"),
    )
    existing_reports = {column["name"] for column in inspector.get_columns("reports")}
    with ENGINE.begin() as connection:
        for name, sql_type in report_additions:
            if name not in existing_reports:
                connection.execute(text(f"ALTER TABLE reports ADD COLUMN {name} {sql_type}"))


def check_database() -> bool:
    try:
        with ENGINE.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def report_to_dict(row: Report) -> dict:
    return {
        "id": row.id,
        "type": row.type,
        "severity": row.severity,
        "confidence": row.confidence,
        "detections_count": row.detections_count,
        "pothole_count": row.pothole_count,
        "crack_count": row.crack_count,
        "frame_severity": row.frame_severity,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "timestamp": row.timestamp,
        "epoch": row.epoch,
        "image_url": row.image_url,
    }


def media_to_dict(row: MediaAsset, include_url: bool = True) -> dict:
    result = {
        "id": row.id,
        "kind": row.kind,
        "source": row.source,
        "filename": row.filename,
        "mime_type": row.mime_type,
        "size_bytes": row.size_bytes,
        "width": row.width,
        "height": row.height,
        "duration_ms": row.duration_ms,
        "scan_session_id": row.scan_session_id,
        "sequence_number": row.sequence_number,
        "created_at": _to_iso(row.created_at),
    }
    if include_url:
        result["url"] = f"/media/{row.id}"
    return result


def scan_session_to_dict(row: ScanSession) -> dict:
    return {
        "id": row.id,
        "source": row.source,
        "device_label": row.device_label,
        "status": row.status,
        "started_at": _to_iso(row.started_at),
        "ended_at": _to_iso(row.ended_at),
    }


def processing_job_to_dict(row: ProcessingJob) -> dict:
    return {
        "id": row.id,
        "media_id": row.media_id,
        "status": row.status,
        "confidence": row.confidence,
        "attempts": row.attempts,
        "error": row.error,
        "created_at": _to_iso(row.created_at),
        "started_at": _to_iso(row.started_at),
        "completed_at": _to_iso(row.completed_at),
    }


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def list_reports(limit: Optional[int] = None) -> list:
    with SessionLocal() as session:
        if limit is not None:
            stmt = (
                select(Report)
                .order_by(Report.created_at.desc(), Report.id.desc())
                .limit(max(0, int(limit)))
            )
            rows = list(session.scalars(stmt).all())
            rows.reverse()
        else:
            stmt = select(Report).order_by(Report.created_at.asc(), Report.id.asc())
            rows = list(session.scalars(stmt).all())
        return [report_to_dict(row) for row in rows]


def report_id_exists(report_id: str) -> bool:
    with SessionLocal() as session:
        return session.get(Report, report_id) is not None


def count_reports() -> int:
    with SessionLocal() as session:
        return int(session.scalar(select(func.count()).select_from(Report)) or 0)


def _report_row(entry: dict, *, media_id: Optional[str] = None, created_at=None) -> Report:
    epoch = float(entry.get("epoch") or 0.0)
    if created_at is None:
        if epoch > 0:
            try:
                created_at = datetime.fromtimestamp(epoch, tz=timezone.utc)
            except (OverflowError, OSError, ValueError):
                created_at = utcnow()
        else:
            created_at = utcnow()
    return Report(
        id=str(entry["id"]),
        type=str(entry.get("type") or "unknown"),
        severity=str(entry.get("severity") or "minor"),
        confidence=float(entry.get("confidence") or 0.0),
        detections_count=int(entry.get("detections_count") or 0),
        pothole_count=int(entry.get("pothole_count", 0)),
        crack_count=int(entry.get("crack_count", 0)),
        frame_severity=str(entry.get("frame_severity", "none")),
        latitude=float(entry["latitude"]),
        longitude=float(entry["longitude"]),
        timestamp=str(entry.get("timestamp") or utcnow().isoformat()),
        epoch=epoch,
        image_url=str(entry.get("image_url") or ""),
        media_id=media_id,
        created_at=created_at,
    )


def create_report_with_image(
    report: dict,
    jpeg_bytes: bytes,
    *,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> dict:
    """Create a report and its annotated JPEG blob atomically in the database."""
    media_id = uuid.uuid4().hex
    filename = f"{report['id']}.jpg"
    storage_key = f"reports/{filename}"
    with session_scope() as session:
        media = MediaAsset(
            id=media_id,
            kind="image",
            source="report",
            storage_key=storage_key,
            filename=filename,
            mime_type="image/jpeg",
            size_bytes=len(jpeg_bytes),
            width=width,
            height=height,
            sha256=hashlib.sha256(jpeg_bytes).hexdigest(),
            data=jpeg_bytes,
            storage_provider="database",
            created_at=utcnow(),
        )
        session.add(media)
        session.flush()
        row = _report_row(report, media_id=media_id)
        session.add(row)
        session.flush()
        return report_to_dict(row)


def create_report_with_storage(
    report: dict,
    *,
    storage_provider: str,
    storage_bucket: str,
    storage_path: str,
    size_bytes: int,
    sha256: Optional[str] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> dict:
    """Create a report whose JPEG is stored in Supabase Storage/object storage."""
    media_id = uuid.uuid4().hex
    filename = f"{report['id']}.jpg"
    storage_key = f"reports/{filename}"
    with session_scope() as session:
        media = MediaAsset(
            id=media_id,
            kind="image",
            source="report",
            storage_key=storage_key,
            filename=filename,
            mime_type="image/jpeg",
            size_bytes=max(0, int(size_bytes)),
            width=width,
            height=height,
            sha256=sha256,
            data=None,
            storage_provider=storage_provider,
            storage_bucket=storage_bucket,
            storage_path=storage_path,
            created_at=utcnow(),
        )
        session.add(media)
        session.flush()
        row = _report_row(report, media_id=media_id)
        session.add(row)
        session.flush()
        return report_to_dict(row)


def clear_reports() -> list:
    """Delete all reports and linked report media; return removed media rows."""
    with session_scope() as session:
        media_ids = [
            media_id
            for (media_id,) in session.execute(
                select(Report.media_id).where(Report.media_id.is_not(None))
            ).all()
            if media_id
        ]
        media_rows = []
        if media_ids:
            media_rows = session.execute(
                select(
                    MediaAsset.id,
                    MediaAsset.storage_provider,
                    MediaAsset.storage_bucket,
                    MediaAsset.storage_path,
                ).where(MediaAsset.id.in_(media_ids))
            ).all()
        session.execute(delete(Report))
        if media_ids:
            session.execute(delete(MediaAsset).where(MediaAsset.id.in_(media_ids)))
        return [
            {
                "id": row.id,
                "storage_provider": row.storage_provider,
                "storage_bucket": row.storage_bucket,
                "storage_path": row.storage_path,
            }
            for row in media_rows
        ]


def migrate_legacy_reports(entries: list, reports_dir: Path) -> int:
    """Import existing reports.json entries/images once when the DB is empty."""
    with session_scope() as session:
        if session.get(AppMeta, "legacy_reports_migrated") is not None:
            return 0
        if int(session.scalar(select(func.count()).select_from(Report)) or 0) > 0:
            session.add(
                AppMeta(key="legacy_reports_migrated", value=utcnow().isoformat())
            )
            return 0
        migrated = 0
        seen_ids: set[str] = set()
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            report_id = str(entry.get("id") or "").strip()
            if not report_id or report_id in seen_ids:
                report_id = uuid.uuid4().hex[:8]
            seen_ids.add(report_id)
            entry = dict(entry)
            entry["id"] = report_id

            media_id = None
            image_url = str(entry.get("image_url") or "")
            filename = Path(image_url).name if image_url else ""
            if filename:
                image_path = reports_dir / filename
                if image_path.is_file():
                    try:
                        data = image_path.read_bytes()
                    except OSError as exc:
                        logger.warning(
                            "Could not read legacy report image %s: %s", image_path, exc
                        )
                        data = None
                    if data:
                        media_id = uuid.uuid4().hex
                        session.add(
                            MediaAsset(
                                id=media_id,
                                kind="image",
                                source="legacy_report",
                                storage_key=f"reports/{filename}",
                                filename=filename,
                                mime_type="image/jpeg",
                                size_bytes=len(data),
                                sha256=hashlib.sha256(data).hexdigest(),
                                data=data,
                                created_at=utcnow(),
                            )
                        )
                        session.flush()

            session.add(_report_row(entry, media_id=media_id))
            migrated += 1
        session.add(AppMeta(key="legacy_reports_migrated", value=utcnow().isoformat()))
        return migrated


# ---------------------------------------------------------------------------
# Media assets
# ---------------------------------------------------------------------------


def create_media_asset(
    *,
    data: Optional[bytes] = None,
    kind: str = "image",
    source: str = "upload",
    mime_type: str = "application/octet-stream",
    filename: Optional[str] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
    duration_ms: Optional[int] = None,
    scan_session_id: Optional[str] = None,
    sequence_number: Optional[int] = None,
    storage_key: Optional[str] = None,
    external_url: Optional[str] = None,
    storage_provider: Optional[str] = None,
    storage_bucket: Optional[str] = None,
    storage_path: Optional[str] = None,
    size_bytes: Optional[int] = None,
    sha256: Optional[str] = None,
) -> dict:
    media_id = uuid.uuid4().hex
    if data is None and not external_url and not storage_path:
        raise ValueError("Media data, storage_path, or external_url is required")
    if scan_session_id:
        with SessionLocal() as check_session:
            if check_session.get(ScanSession, scan_session_id) is None:
                raise LookupError(f"Scan session not found: {scan_session_id}")
    effective_size = (
        len(data) if data is not None else max(0, int(size_bytes or 0))
    )
    effective_sha = sha256
    if effective_sha is None and data is not None:
        effective_sha = hashlib.sha256(data).hexdigest()
    with session_scope() as session:
        row = MediaAsset(
            id=media_id,
            kind=kind,
            source=source,
            storage_key=storage_key,
            filename=filename,
            mime_type=mime_type,
            size_bytes=effective_size,
            width=width,
            height=height,
            duration_ms=duration_ms,
            sha256=effective_sha,
            data=data,
            external_url=external_url,
            storage_provider=storage_provider
            or ("external" if external_url else "database"),
            storage_bucket=storage_bucket,
            storage_path=storage_path,
            scan_session_id=scan_session_id,
            sequence_number=sequence_number,
            created_at=utcnow(),
        )
        session.add(row)
        session.flush()
        return media_to_dict(row)


def _media_payload_fields(row: MediaAsset) -> dict:
    return {
        "id": row.id,
        "data": row.data,
        "mime_type": row.mime_type,
        "filename": row.filename,
        "external_url": row.external_url,
        "storage_provider": row.storage_provider,
        "storage_bucket": row.storage_bucket,
        "storage_path": row.storage_path,
    }


def get_media_payload(media_id: str) -> Optional[dict]:
    with SessionLocal() as session:
        row = session.get(MediaAsset, media_id)
        return _media_payload_fields(row) if row is not None else None


def get_media_by_storage_key(storage_key: str) -> Optional[dict]:
    with SessionLocal() as session:
        row = session.scalar(
            select(MediaAsset).where(MediaAsset.storage_key == storage_key)
        )
        return _media_payload_fields(row) if row is not None else None


def get_media_metadata(media_id: str) -> Optional[dict]:
    with SessionLocal() as session:
        row = session.get(MediaAsset, media_id)
        return media_to_dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Scan sessions and processing jobs (ready for the streaming/queue phase)
# ---------------------------------------------------------------------------


def create_scan_session(
    *, source: str = "camera", device_label: Optional[str] = None
) -> dict:
    with session_scope() as session:
        row = ScanSession(
            id=uuid.uuid4().hex,
            source=source,
            device_label=device_label,
            status="active",
            started_at=utcnow(),
        )
        session.add(row)
        session.flush()
        return scan_session_to_dict(row)


def finish_scan_session(session_id: str, status: str = "completed") -> Optional[dict]:
    if status not in ("completed", "cancelled", "failed"):
        raise ValueError("Invalid scan session status")
    with session_scope() as session:
        row = session.get(ScanSession, session_id)
        if row is None:
            return None
        row.status = status
        row.ended_at = utcnow()
        session.flush()
        return scan_session_to_dict(row)


def get_scan_session(session_id: str) -> Optional[dict]:
    with SessionLocal() as session:
        row = session.get(ScanSession, session_id)
        return scan_session_to_dict(row) if row is not None else None


def create_processing_job(media_id: str, *, confidence: Optional[float] = None) -> dict:
    with SessionLocal() as check_session:
        if check_session.get(MediaAsset, media_id) is None:
            raise LookupError(f"Media not found: {media_id}")
    with session_scope() as session:
        row = ProcessingJob(
            id=uuid.uuid4().hex,
            media_id=media_id,
            status="queued",
            confidence=confidence,
            attempts=0,
            created_at=utcnow(),
        )
        session.add(row)
        session.flush()
        return processing_job_to_dict(row)


def get_processing_job(job_id: str) -> Optional[dict]:
    with SessionLocal() as session:
        row = session.get(ProcessingJob, job_id)
        return processing_job_to_dict(row) if row is not None else None
