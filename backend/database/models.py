from pathlib import Path
from datetime import datetime, timezone

from sqlalchemy import BigInteger, ForeignKey, String, Text, UniqueConstraint, create_engine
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


def make_session(url: str = config.DATABASE_URL):
    engine = create_engine(url)
    db_file = engine.url.database
    if engine.dialect.name == "sqlite" and db_file and Path(db_file).is_file():   # made before the link column
        with engine.begin() as con:
            cols = [r[1] for r in con.exec_driver_sql("PRAGMA table_info(archives)")]
            if cols and "link" not in cols:
                con.exec_driver_sql("ALTER TABLE archives ADD COLUMN link TEXT")
    return sessionmaker(engine, expire_on_commit=False)
