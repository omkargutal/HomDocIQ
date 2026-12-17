from pathlib import Path
from datetime import datetime, timezone

from sqlalchemy import BigInteger, ForeignKey, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from backend import config


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Archive(Base):
    __tablename__ = "archives"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    location: Mapped[str] = mapped_column(Text, unique=True)   # a local path or onedrive:/…
    link: Mapped[str | None] = mapped_column(Text)              # web page of the folder holding the ZIP
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("archive_id", "path"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    archive_id: Mapped[int] = mapped_column(ForeignKey("archives.id"), index=True)
    identifier: Mapped[str] = mapped_column(String(32), unique=True)
    path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    pages: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(20), index=True)
    doc_type: Mapped[str | None] = mapped_column(String(80), index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    duplicate_of: Mapped[str | None] = mapped_column(String(32))
    topic: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    extension: Mapped[str | None] = mapped_column(String(20))
    detected_type: Mapped[str | None] = mapped_column(String(20))
    method: Mapped[str | None] = mapped_column(String(40))
    confidence: Mapped[str | None] = mapped_column(String(10))
    evidence: Mapped[str | None] = mapped_column(Text)
    fields: Mapped[str | None] = mapped_column(Text)
    page_refs: Mapped[str | None] = mapped_column(String(100))
    extract_seconds: Mapped[float | None]
    ai_seconds: Mapped[float | None]


class Flow(Base):
    """A flow built in the dashboard: its steps as JSON (see backend/flows.py)."""
    __tablename__ = "flows"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    definition: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now)


class Run(Base):
    """One run of a flow. The worker takes queued runs one at a time; the dashboard reads the progress."""
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    flow_id: Mapped[int] = mapped_column(ForeignKey("flows.id"), index=True)
    definition: Mapped[str] = mapped_column(Text)          # the flow as it was when the run started
    fresh: Mapped[bool] = mapped_column(default=False)      # read again files a past run already did
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # queued | running | stopping | stopped | completed | failed
    stage: Mapped[str | None] = mapped_column(String(20))   # read | ai | report
    read_done: Mapped[int] = mapped_column(default=0)
    ai_done: Mapped[int] = mapped_column(default=0)
    ai_total: Mapped[int] = mapped_column(default=0)
    archive_id: Mapped[int | None] = mapped_column(ForeignKey("archives.id"))
    report_path: Mapped[str | None] = mapped_column(Text)
    counts: Mapped[str | None] = mapped_column(Text)        # JSON: files per status at the end
    error: Mapped[str | None] = mapped_column(Text)
    log: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(default=now)
    finished_at: Mapped[datetime | None]


def make_session(url: str = config.DATABASE_URL):
    engine = create_engine(url)
    db_file = engine.url.database
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _sqlite_settings(con, _record):
            """Reading and the AI write from different threads at the same time: WAL lets readers
            and one writer work together, and a writer waits up to 60 s instead of failing."""
            cur = con.cursor()
            if db_file and db_file != ":memory:":
                cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=60000")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()
    if engine.dialect.name == "sqlite" and db_file and Path(db_file).is_file():   # made before the link column
        with engine.begin() as con:
            cols = [r[1] for r in con.exec_driver_sql("PRAGMA table_info(archives)")]
            if cols and "link" not in cols:
                con.exec_driver_sql("ALTER TABLE archives ADD COLUMN link TEXT")
    return sessionmaker(engine, expire_on_commit=False)
