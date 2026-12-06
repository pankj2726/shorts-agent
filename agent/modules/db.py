"""
db.py — SQLite state store (idempotent schema migrations).

Tables:
  ideas        — idea backlog
  videos       — produced videos and their YouTube IDs
  assets       — per-asset license log
  comments     — comment tracking
  quota_log    — (also managed by quota.py, referenced here for completeness)
  learnings    — weekly learning bullets
  runs         — pipeline run history
  approvals    — the only authority on whether a video may be published
"""
import os
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "state" / "db.sqlite"


def backend() -> str:
    """Which state store to use: 'sqlite' (default) or 'postgres'."""
    return (os.environ.get("DB_BACKEND", "sqlite") or "sqlite").strip().lower()


def postgres_url() -> str:
    """Connection string for the postgres backend, if configured."""
    return (os.environ.get("DATABASE_URL", "") or "").strip()


def get_conn():
    """
    Return a state-store connection.

    SQLite is the default and is unchanged. Set DB_BACKEND=postgres plus
    DATABASE_URL to use the Supabase/PostgreSQL schema in agent/modules/db_pg.py;
    the returned object exposes the same execute/commit/close/fetch surface, so
    call sites do not branch on backend.
    """
    if backend() == "postgres":
        url = postgres_url()
        if not url:
            raise RuntimeError(
                "DB_BACKEND=postgres but DATABASE_URL is not set. Add it as a "
                "repository secret, or unset DB_BACKEND to use SQLite."
            )
        from agent.modules import db_pg

        return db_pg.connect(url)

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS ideas (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        idea        TEXT    NOT NULL,
        angle       TEXT,
        hook        TEXT,
        format      TEXT,
        score       REAL,
        status      TEXT    DEFAULT 'pending',   -- pending | scripting | done | discarded
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS videos (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        idea_id         INTEGER REFERENCES ideas(id),
        title           TEXT,
        description     TEXT,
        tags            TEXT,       -- JSON array
        script          TEXT,
        script_qa_ok    INTEGER DEFAULT 0,
        render_path     TEXT,
        render_qa_ok    INTEGER DEFAULT 0,
        render_qa_json  TEXT,
        render_output_sha256 TEXT,
        render_contract_version TEXT,
        yt_video_id     TEXT,
        yt_status       TEXT,       -- private | public | scheduled | failed
        publish_at      TEXT,       -- ISO8601
        contains_synthetic INTEGER DEFAULT 0,
        quota_used      INTEGER DEFAULT 0,
        created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
        published_at    DATETIME
    );

    CREATE TABLE IF NOT EXISTS assets (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id    INTEGER REFERENCES videos(id),
        asset_type  TEXT,   -- clip | image | music | font
        source_url  TEXT,
        license     TEXT,
        local_path  TEXT,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS comments (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        yt_video_id     TEXT,
        comment_id      TEXT UNIQUE,
        author          TEXT,
        text            TEXT,
        category        TEXT,   -- question|praise|critique|spam|sensitive|other
        replied         INTEGER DEFAULT 0,
        reply_text      TEXT,
        flagged         INTEGER DEFAULT 0,
        created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS quota_log (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        day     TEXT    NOT NULL,
        call    TEXT    NOT NULL,
        units   INTEGER NOT NULL,
        ts      DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS learnings (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        week        TEXT,   -- ISO week, e.g. 2026-W46
        bullet      TEXT,
        created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS runs (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        run_type    TEXT,   -- pipeline | engage | analytics | commands
        status      TEXT,   -- running | done | failed | blocked
        details     TEXT,
        started_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
        finished_at DATETIME
    );

    -- Publishing consults this table and nothing else. There is no env var
    -- that can substitute for a row here; see agent/modules/approvals.py.
    CREATE TABLE IF NOT EXISTS approvals (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id     INTEGER REFERENCES videos(id),
        decision     TEXT,   -- approved | rejected
        approved_by  TEXT,   -- identity from SHORTS_APPROVER_ALLOWLIST
        channel      TEXT,   -- how the decision arrived (cli now, web/android in P4)
        content_hash TEXT,   -- sha256 of the approved render; binds the grant to bytes
        rights_snapshot_sha256 TEXT, -- exact rights manifest reviewed with this render
        granted_at   DATETIME,
        expires_at   DATETIME,
        revoked_at   DATETIME,
        created_at   DATETIME DEFAULT CURRENT_TIMESTAMP
    );

    CREATE INDEX IF NOT EXISTS approvals_video_idx ON approvals (video_id);
    """)

    # Additive M3 migration for pre-existing personal SQLite state stores.
    # These fields bind a passing technical-QA report to the exact MP4 bytes.
    video_columns = {row[1] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
    for column, sql_type in (
        ("render_qa_json", "TEXT"),
        ("render_output_sha256", "TEXT"),
        ("render_contract_version", "TEXT"),
    ):
        if column not in video_columns:
            conn.execute(f"ALTER TABLE videos ADD COLUMN {column} {sql_type}")

    # An approval binds both the rendered bytes and the exact rights manifest
    # that was reviewed alongside those bytes. Legacy rows remain NULL and are
    # intentionally refused by approvals.verify().
    approval_columns = {row[1] for row in conn.execute("PRAGMA table_info(approvals)").fetchall()}
    if "rights_snapshot_sha256" not in approval_columns:
        conn.execute("ALTER TABLE approvals ADD COLUMN rights_snapshot_sha256 TEXT")
    conn.commit()
