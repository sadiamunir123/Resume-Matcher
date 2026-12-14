"""Database connection, session handling and small additive migrations.

DATA_DIR (env) holds the SQLite file and uploaded resumes, so a host can mount a persistent disk there
(e.g. /data on Hugging Face Spaces or a Render disk). DATABASE_URL can point to Postgres instead.
"""
import os
import secrets

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.getenv("DATA_DIR", BASE_DIR))
os.makedirs(DATA_DIR, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL") or f"sqlite:///{os.path.join(DATA_DIR, 'data.db')}"
if DATABASE_URL.startswith("postgres://"):          # some hosts still give the old scheme
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# Columns added after the first version: (table, column, SQL type). Added if missing; nothing is dropped.
NEW_COLUMNS = [
    ("candidates", "public_token", "VARCHAR(64)"),
    ("candidates", "ai_score", "INTEGER"),
    ("candidates", "skill_coverage", "INTEGER"),
    ("candidates", "provider", "VARCHAR(80)"),
    ("candidates", "processing_ms", "INTEGER"),
]


def init_db() -> None:
    """Create tables, add new columns to an older database and give old candidates a result token."""
    import models  # registers the tables

    assert models.Candidate is not None

    Base.metadata.create_all(bind=engine)
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, column, sql_type in NEW_COLUMNS:
            if column not in {c["name"] for c in insp.get_columns(table)}:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
        rows = conn.execute(text("SELECT id FROM candidates WHERE public_token IS NULL")).fetchall()
        for (cid,) in rows:
            conn.execute(text("UPDATE candidates SET public_token = :t WHERE id = :i"),
                         {"t": secrets.token_urlsafe(16), "i": cid})
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_candidates_public_token ON candidates (public_token)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
