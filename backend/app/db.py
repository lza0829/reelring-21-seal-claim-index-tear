from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS cameras (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          mount TEXT NOT NULL,
          rec_state TEXT NOT NULL DEFAULT '停录'
        );
        CREATE TABLE IF NOT EXISTS media_cards (
          id INTEGER PRIMARY KEY,
          camera_id INTEGER NOT NULL UNIQUE,
          label TEXT NOT NULL,
          slot_count INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS segments (
          id INTEGER PRIMARY KEY,
          camera_id INTEGER NOT NULL,
          slot_no INTEGER NOT NULL,
          seq INTEGER NOT NULL,
          state TEXT NOT NULL,
          frames INTEGER NOT NULL DEFAULT 0,
          index_state TEXT NOT NULL,
          opened_at TEXT,
          sealed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS index_lines (
          id INTEGER PRIMARY KEY,
          segment_id INTEGER NOT NULL,
          state TEXT NOT NULL,
          at TEXT
        );
        CREATE TABLE IF NOT EXISTS power_cuts (
          id INTEGER PRIMARY KEY,
          camera_id INTEGER NOT NULL,
          segment_id INTEGER,
          result TEXT NOT NULL,
          source TEXT,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ring_rules (
          id INTEGER PRIMARY KEY,
          frames_per_seg INTEGER NOT NULL,
          full_policy TEXT NOT NULL
        );
        -- RR-21 对拍账：送满事件序。每一笔送满/送满作废/送满半截都在这里，
        -- 并指回同一笔索引行（index_line_id）与片段（segment_id）。
        CREATE TABLE IF NOT EXISTS seal_events (
          id INTEGER PRIMARY KEY,
          camera_id INTEGER NOT NULL,
          segment_id INTEGER,
          index_line_id INTEGER,
          seq INTEGER NOT NULL,
          kind TEXT NOT NULL,
          claimed_result TEXT,
          committed INTEGER NOT NULL DEFAULT 0,
          torn INTEGER NOT NULL DEFAULT 0,
          frames_before INTEGER NOT NULL DEFAULT 0,
          sample TEXT NOT NULL DEFAULT '',
          at TEXT NOT NULL
        );
        -- 送满缺口票：一次送满还没落成（半截、或对不上）时挂起。
        -- 未结期间环面不得自称已封齐。
        CREATE TABLE IF NOT EXISTS seal_gaps (
          id INTEGER PRIMARY KEY,
          camera_id INTEGER NOT NULL,
          segment_id INTEGER,
          index_line_id INTEGER,
          reason TEXT,
          state TEXT NOT NULL DEFAULT '开',
          outcome TEXT,
          sample TEXT,
          opened_at TEXT NOT NULL,
          closed_at TEXT
        );
        -- 送满水位：每台机位每个槽一格，禁止两个样本共用同一格。
        CREATE TABLE IF NOT EXISTS seal_watermarks (
          camera_id INTEGER NOT NULL,
          slot_no INTEGER NOT NULL,
          frames INTEGER NOT NULL DEFAULT 0,
          segment_id INTEGER,
          sealed INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT,
          PRIMARY KEY(camera_id, slot_no)
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS ix_seal_events_cam ON seal_events(camera_id, id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_seal_events_line ON seal_events(index_line_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_seal_gaps_cam ON seal_gaps(camera_id, state)")
    # 老库补列：power_cuts.source 记录这一拍听的是哪一侧。
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(power_cuts)").fetchall()}
    if "source" not in cols:
        conn.execute("ALTER TABLE power_cuts ADD COLUMN source TEXT")
