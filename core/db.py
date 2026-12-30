"""SQLite 存储层：公告、岗位、拟聘用、报名统计、采集任务。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
RAW_DIR = os.path.join(DATA_DIR, "raw")
DB_PATH = os.path.join(DATA_DIR, "app.db")

_local = threading.local()
_init_lock = threading.Lock()
_initialized = False


SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS announcements (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    province      TEXT NOT NULL,
    city          TEXT NOT NULL,
    year          INTEGER NOT NULL,
    title         TEXT NOT NULL,
    url           TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL,          -- recruit | hire_notice | apply_stats | other
    published_at  TEXT,
    fetched_at    TEXT NOT NULL,
    data_origin   TEXT NOT NULL,          -- live | demo
    source_name   TEXT,
    raw_path      TEXT,
    claimed_total INTEGER                 -- 公告正文宣称的招聘总人数（岗位表未给人数时兜底）
);
CREATE INDEX IF NOT EXISTS idx_ann_scope ON announcements(city, year, kind);

CREATE TABLE IF NOT EXISTS positions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    announcement_id INTEGER,
    province      TEXT NOT NULL,
    city          TEXT NOT NULL,
    year          INTEGER NOT NULL,
    dept          TEXT,                   -- 主管部门
    unit          TEXT NOT NULL,          -- 招聘单位
    code          TEXT,                   -- 岗位代码
    name          TEXT NOT NULL,          -- 岗位名称
    category      TEXT,                   -- 岗位类别（管理岗/专技岗/工勤岗）
    description   TEXT,
    plan_count    INTEGER DEFAULT 1,      -- 招聘人数
    education     TEXT,                   -- 学历要求（原文）
    edu_level     TEXT,                   -- 归一化学历层次
    degree        TEXT,                   -- 学位要求
    major_req     TEXT,                   -- 专业要求（原文）
    major_cat     TEXT,                   -- 专业大类（归一化，可多值/）
    fresh_policy  TEXT,                   -- 应届限定 / 不限应届 / 仅社会人员
    hukou_limit   TEXT,
    age_limit     TEXT,
    other_req     TEXT,
    exam_type     TEXT,
    funding       TEXT,                   -- 经费来源
    hire_mode     TEXT,                   -- 用人方式（编内/编外）
    web_url       TEXT,
    phone         TEXT,
    source_url    TEXT,
    data_origin   TEXT NOT NULL,          -- live | demo
    fetched_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pos_scope ON positions(city, year);
CREATE INDEX IF NOT EXISTS idx_pos_unit ON positions(city, year, unit);

CREATE TABLE IF NOT EXISTS hires (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    announcement_id INTEGER,
    province        TEXT NOT NULL,
    city            TEXT NOT NULL,
    year            INTEGER NOT NULL,
    unit            TEXT NOT NULL,
    position_code   TEXT,
    position_name   TEXT,
    person          TEXT,                 -- 脱敏姓名
    batch           TEXT,                 -- 公示批次
    published_at    TEXT,
    data_origin     TEXT NOT NULL,
    fetched_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hire_scope ON hires(city, year);

CREATE TABLE IF NOT EXISTS applications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    position_id     INTEGER,
    province        TEXT NOT NULL,
    city            TEXT NOT NULL,
    year            INTEGER NOT NULL,
    unit            TEXT,
    position_code   TEXT,
    position_name   TEXT,
    applied_count   INTEGER,              -- 报名人数
    paid_count      INTEGER,              -- 缴费/确认人数
    snapshot_date   TEXT,
    data_origin     TEXT NOT NULL,
    fetched_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collect_jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    province      TEXT,
    city          TEXT NOT NULL,
    year          INTEGER NOT NULL,
    status        TEXT NOT NULL,          -- running | success | partial | failed
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    stats_json    TEXT,
    log_json      TEXT
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def get_conn() -> sqlite3.Connection:
    """每线程复用一个连接。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        init_db()
        conn = connect()
        _local.conn = conn
    return conn


def init_db() -> None:
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        os.makedirs(RAW_DIR, exist_ok=True)
        conn = connect()
        try:
            conn.executescript(SCHEMA)
            # 老库补列：announcements.claimed_total 是后加的字段
            cols = {r[1] for r in conn.execute("PRAGMA table_info(announcements)")}
            if "claimed_total" not in cols:
                conn.execute("ALTER TABLE announcements ADD COLUMN claimed_total INTEGER")
            conn.commit()
        finally:
            conn.close()
        _initialized = True


def now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def insert_announcement(conn, prov, city, year, title, url, kind, published_at,
                        data_origin, source_name=None, raw_path=None,
                        claimed_total=None) -> int:
    cur = conn.execute(
        """INSERT INTO announcements
           (province, city, year, title, url, kind, published_at, fetched_at,
            data_origin, source_name, raw_path, claimed_total)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(url) DO UPDATE SET
             title=excluded.title, kind=excluded.kind,
             published_at=COALESCE(excluded.published_at, announcements.published_at),
             fetched_at=excluded.fetched_at, data_origin=excluded.data_origin,
             raw_path=COALESCE(excluded.raw_path, announcements.raw_path),
             claimed_total=COALESCE(excluded.claimed_total, announcements.claimed_total)""",
        (prov, city, year, title, url, kind, published_at, now_iso(),
         data_origin, source_name, raw_path, claimed_total),
    )
    conn.commit()
    if cur.lastrowid:
        row = conn.execute("SELECT id FROM announcements WHERE url=?", (url,)).fetchone()
        return row["id"]
    row = conn.execute("SELECT id FROM announcements WHERE url=?", (url,)).fetchone()
    return row["id"]


def upsert_job(conn, province, city, year) -> int:
    cur = conn.execute(
        "INSERT INTO collect_jobs (province, city, year, status, started_at) VALUES (?,?,?, 'running', ?)",
        (province, city, year, now_iso()),
    )
    conn.commit()
    return cur.lastrowid


def finish_job(conn, job_id, status, stats, log) -> None:
    conn.execute(
        "UPDATE collect_jobs SET status=?, finished_at=?, stats_json=?, log_json=? WHERE id=?",
        (status, now_iso(), dumps(stats), dumps(log), job_id),
    )
    conn.commit()


def scope_stats(conn, city: str, year: int) -> dict:
    row = conn.execute(
        """SELECT COUNT(*) AS positions,
                  COALESCE(SUM(plan_count),0) AS plan,
                  MAX(fetched_at) AS fetched_at,
                  GROUP_CONCAT(DISTINCT data_origin) AS origins
           FROM positions WHERE city=? AND year=?""",
        (city, year),
    ).fetchone()
    hires = conn.execute(
        "SELECT COUNT(*) AS n FROM hires WHERE city=? AND year=?", (city, year)
    ).fetchone()["n"]
    anns = conn.execute(
        "SELECT COUNT(*) AS n FROM announcements WHERE city=? AND year=?", (city, year)
    ).fetchone()["n"]
    # 只认「岗位表已入库」的招聘公告：否则公告说 331 人、岗位表 0 条时会误导成缺口
    claimed = conn.execute(
        """SELECT COALESCE(MAX(a.claimed_total),0) AS n FROM announcements a
           WHERE a.city=? AND a.year=? AND a.kind='recruit' AND a.claimed_total IS NOT NULL
             AND EXISTS (SELECT 1 FROM positions p WHERE p.announcement_id=a.id)""",
        (city, year),
    ).fetchone()["n"]
    return {
        "positions": row["positions"] or 0,
        "plan": row["plan"] or 0,
        "claimed_total": int(claimed or 0),
        "hires": hires,
        "announcements": anns,
        "fetched_at": row["fetched_at"],
        "origins": (row["origins"] or "").split(",") if row["origins"] else [],
    }
