# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("CONCCURE_DATA") or "/data")
DB_PATH = DATA / "conccure.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cast_batch(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cast_no TEXT NOT NULL,
  mix TEXT NOT NULL,
  cubes REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS demold_mark(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  demold_no TEXT NOT NULL,
  cast_no TEXT NOT NULL,
  mark_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS std_pool(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_no TEXT NOT NULL,
  demold_no TEXT NOT NULL,
  pool_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS field_cure(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  field_no TEXT NOT NULL,
  pool_no TEXT NOT NULL,
  site_c REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS break_test(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  break_no TEXT NOT NULL,
  field_no TEXT NOT NULL,
  kn REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS strength_grade(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  grade_no TEXT NOT NULL,
  break_no TEXT NOT NULL,
  mpa REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS age_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  age_no TEXT NOT NULL,
  grade_no TEXT NOT NULL,
  days REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS report_issue(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  report_no TEXT NOT NULL,
  age_no TEXT NOT NULL,
  doc_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- 占用主行：池位被哪个拆模试块正式占住（指派写口的“主账”）
CREATE TABLE IF NOT EXISTS pool_slot(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_slot TEXT NOT NULL UNIQUE,
  pool_no TEXT NOT NULL,
  demold_no TEXT NOT NULL,
  pool_c REAL NOT NULL,
  status TEXT NOT NULL,
  lane TEXT NOT NULL DEFAULT '正式',
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
-- 占用图边：池位→试块的图关系；图边空则占用不正式
CREATE TABLE IF NOT EXISTS slot_edge(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_slot TEXT NOT NULL,
  pool_no TEXT NOT NULL,
  demold_no TEXT NOT NULL,
  edge_status TEXT NOT NULL,
  ticket_id INTEGER,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
-- 旁路账册：乙路径影子占用票（两轨双写，不碰正式主行/正式图边）
CREATE TABLE IF NOT EXISTS shadow_slot_ticket(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_slot TEXT NOT NULL,
  pool_no TEXT NOT NULL,
  demold_no TEXT NOT NULL,
  pool_c REAL NOT NULL,
  lane TEXT NOT NULL DEFAULT '影子',
  ticket_status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
-- 拒因账：入池详情可查的指派拒绝原因
CREATE TABLE IF NOT EXISTS slot_reject(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_slot TEXT,
  demold_no TEXT,
  lane TEXT,
  reason TEXT NOT NULL,
  actor TEXT,
  created_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_slot_edge_active
  ON slot_edge(pool_slot) WHERE edge_status='正式';
CREATE INDEX IF NOT EXISTS idx_slot_edge_shadow
  ON slot_edge(pool_slot) WHERE edge_status='影子';
"""


class SlotConflict(ValueError):
    """同池位争用：唯一约束挡住的双指派。"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _db_path() -> Path:
    # 动态读取：测试用 monkeypatch 改 CONCCURE_DATA 后，新连接必须落到新临时库
    return Path(os.environ.get("CONCCURE_DATA") or "/data") / "conccure.sqlite3"


def connect() -> sqlite3.Connection:
    db_path = _db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    return conn


@contextmanager
def immediate_tx():
    """BEGIN IMMEDIATE 事务：进入即拿写锁，同池位并发双指派在库层串行化。

    图边写入失败时整笔回滚——占用主行不得残留。
    """
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def is_integrity_error(exc: Exception) -> bool:
    return isinstance(exc, sqlite3.IntegrityError)


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
