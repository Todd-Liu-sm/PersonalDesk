"""保留最近的执行阶段与用量，不记录提示、回复或凭据。"""

import sqlite3

import billing


def emit(source, job, stage, detail=""):
    try:
        with billing.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS timeline(
            id INTEGER PRIMARY KEY, at TEXT,source TEXT,job TEXT,stage TEXT,detail TEXT)""")
            db.execute(
                "INSERT INTO timeline(at,source,job,stage,detail) VALUES(?,?,?,?,?)",
                (billing.now().isoformat(), source, str(job)[:64], stage[:48], str(detail)[:210]),
            )
            db.execute("DELETE FROM timeline WHERE id <= (SELECT max(id)-1200 FROM timeline)")
    except OSError, sqlite3.Error:
        # 观测中断不能使已发送的任务重发。
        return


def recent(limit=100):
    with billing.transaction() as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        events = (
            [dict(r) for r in db.execute("SELECT * FROM timeline ORDER BY id DESC LIMIT ?", (limit,))]
            if "timeline" in tables
            else []
        )
        outcomes = (
            [dict(r) for r in db.execute("SELECT * FROM outcomes ORDER BY id DESC LIMIT 24")]
            if "outcomes" in tables
            else []
        )
    return {"events": events, "outcomes": outcomes}
