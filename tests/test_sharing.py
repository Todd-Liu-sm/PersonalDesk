"""同目录接续、授权隔离与记忆归并的回归验证。"""

import hashlib
import json
import os

from cabinet.core import DEFAULT
from scripts.recall import search

from .live_server import authorize, import_files, ok, service


def seed(client, root):
    base = root.parent / "Cangye-Migration-01"
    base.mkdir()
    (base / "library").write_text(DEFAULT)
    api = "/api/" + DEFAULT
    projects = {}
    groups = []
    for i, (source, title) in enumerate(
        [("Codex", "学习模式的切换"), ("OpenCode", "资料导入预览"), ("Codex", "备份与恢复")]
    ):
        ident = str(i) * 24
        projects[ident] = {
            "name": "演示项目",
            "directory": hashlib.sha256(os.path.normcase(os.getcwd()).encode()).hexdigest(),
            "modified": 1797820000 + i,
        }
        import_files(
            client,
            DEFAULT,
            [(source + "-" + ident + ".md", ("# " + title + "\n\n## 用户\n\n" + title).encode())],
            source,
        )
        item = ok(client.get(api + "/screen"))["items"][0]
        gid, config = authorize(client, DEFAULT, item)
        groups.append({"grant": gid, "token": config["env"]["CANGYE_GRANT"], "assets": [item["id"]]})
    # 同范围的摘录才合并。项目绑定的 Claude 记忆另行测试。
    for name in ["Codex 记忆", "通用笔记"]:
        import_files(
            client,
            DEFAULT,
            [("notes.md", "# 学习与工作\n- 我喜欢先动手尝试。\n- 下周计划复习递归。\n".encode())],
            name,
            "memory",
        )
    for name, data in {
        "follow-state": {"library": DEFAULT, "projects": projects},
        "capabilities": {
            "skills": {"cangye-recall": {"status": "共用目录"}},
            "mcp": {"cangye": ["Codex", "OpenCode"]},
        },
        "OpenCode": {"library": DEFAULT, "root": str(root), "groups": groups},
    }.items():
        (base / (name + ".json")).write_text(json.dumps(data))
    return base


def test_sharing(tmp_path):
    root = tmp_path / "Cangye"
    with service(root) as (client, _, _):
        base = seed(client, root)
        api = "/api/" + DEFAULT + "/sharing"
        view = ok(client.get(api))
        assert view["linked"] and len(view["memories"]) == 2
        assert all(len(m["sources"]) == 2 for m in view["memories"])
        profile = base / "OpenCode.json"

        def best(prompt="继续昨天的项目"):
            return search(profile, prompt, os.getcwd(), automatic=True)[0]["title"]

        assert best() == "备份与恢复"
        assert not search(profile, "喜欢")
        assert not search(profile, "继续", str(tmp_path), automatic=True)
        target = view["sessions"][-1]
        change = {"id": target["id"], "stamp": target["stamp"], "op": "priority", "previous": []}
        assert ok(client.post(api, json=change))["sessions"][0]["priority"]
        assert best() == "学习模式的切换"
        assert best("继续资料导入预览") == "资料导入预览"
        assert client.post(api, json=change).status_code == 409
        ok(
            client.delete(
                "/api/" + DEFAULT + "/grants/" + json.loads(profile.read_bytes())["groups"][0]["grant"]
            )
        )
        assert best() == "备份与恢复"
        assert ok(client.post(api, json={"op": "pause", "value": True}))["paused"]
        assert (base / "follow-paused").exists()
        assert not ok(client.post(api, json={"op": "pause", "value": False}))["paused"]
        other = ok(client.post("/api/library", json={"name": "独立库"}))["id"]
        assert not ok(client.get("/api/" + other + "/sharing"))["linked"]
        assert (
            client.post("/api/" + other + "/sharing", json={"op": "pause", "value": True}).status_code
            == 400
        )
