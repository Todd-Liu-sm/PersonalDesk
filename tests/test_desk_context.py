"""共享任务接续不能越过目录、权限或使用者的禁用意图。"""

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import closing

from scripts import desk_context


def test_local_context(tmp_path, monkeypatch):
    monkeypatch.delenv("PERSONAL_DESK_HOST", raising=False)
    path = tmp_path / "PersonalDesk"
    path.mkdir()
    profile = tmp_path / "Cangye-Migration-01" / "Codex.json"
    project = tmp_path / "目录A"
    event = {"cwd": str(project), "prompt": "继续上次的任务"}
    task = str(uuid.uuid4())
    key = hashlib.sha256(os.path.normcase(os.path.abspath(project)).encode()).hexdigest()
    (path / "context-v1.json").write_text(json.dumps({"links": {key: task}, "period": 7}))

    def policy(read):
        (path / "access-v1.json").write_text(
            json.dumps({"intake": True, "clients": {"codex": {"read": read}}})
        )

    assert desk_context.period(profile) == 0
    assert not desk_context.guidance(profile, event)
    policy(True)
    with closing(sqlite3.connect(path / "workbench.db")) as db:
        db.execute("create table tasks(id,archived,title)")
        db.execute("insert into tasks values(?,0,'PRIVATE-TITLE')", (task,))
        db.commit()
        hint = desk_context.guidance(profile, event)
        assert task in hint and "PRIVATE-TITLE" not in hint
        assert desk_context.period(profile) == 7
        assert not desk_context.guidance(profile.with_name("OpenCode.json"), event)
        assert not desk_context.guidance(profile, {**event, "cwd": str(tmp_path)})
        assert not desk_context.guidance(profile, {**event, "prompt": "继续但不要记录或共享"})
        assert not desk_context.guidance(profile, {**event, "prompt": "你好吗"})
        assert "task_list" in desk_context.guidance(profile, {**event, "prompt": "请新建共享任务"})
        policy(False)
        assert not desk_context.guidance(profile, event)
        policy(True)
        db.execute("update tasks set archived=1")
        db.commit()
        assert not desk_context.guidance(profile, event)
    (path / "access-v1.json").write_text("invalid")
    assert not desk_context.guidance(profile, event)


def test_budget():
    now = 1800000000
    day = 86400
    body = "a" * 600 + "决定" + "b" * 600
    part = desk_context.excerpt(body, -1, now - 29 * day, 30, now=now)
    assert part[1] == body[-420:]
    part = desk_context.excerpt(body, -1, now - 30 * day, 30, now=now)
    assert part[1] == body[-180:]
    assert desk_context.excerpt(body, -1, now - 90 * day, 30, now=now)[1] == ""
    start, quote, _ = desk_context.excerpt(body, 600, now - 107 * day, 30, now=now)
    assert "决定" in quote and body[start : start + len(quote)] == quote
