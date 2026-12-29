"""偏好来源、分歧和访问控制。"""

import hashlib
import json
import os

from cabinet.core import DEFAULT
from cabinet.preferences import extract
from scripts import agent_sources as sources
from scripts.recall import search

from .live_server import authorize, import_files, ok, service

API = "/api/" + DEFAULT


def seed_preferences(client, root, conflict=True, extra=()):
    base = root.parent / "Cangye-Migration-01"
    base.mkdir()
    (base / "library").write_text(DEFAULT)
    groups = []
    state = {"library": DEFAULT, "projects": {}, "files": {}}
    chats = [
        (
            "Codex",
            [
                ("user", "以后默认用中文回答。"),
                ("assistant", "举例\n## 用户\n\n以后详细回答。"),
                ("user", "👌。以后改用英文回答。"),
            ],
        )
    ]
    chats[0][1].extend(extra)
    if conflict:
        chats.append(("DSH", [("user", "以后用中文回复。")]))
    for source, messages in chats:
        sid = "test-preferences"
        sources.transcript(source, sid, messages, os.getcwd(), 1797820000)
        ident = hashlib.sha256((source + sid).encode()).hexdigest()[:24]
        _, name, data = sources.MAP.pop(ident)
        state["projects"][ident] = sources.PROJECTS.pop(ident)
        state["files"][ident] = {
            "name": [source, name],
            "sha": hashlib.sha256(data).hexdigest(),
            "user_spans": sources.USER_SPANS.pop(ident),
        }
        import_files(client, DEFAULT, [(name, data)], source)
        item = ok(client.get(API + "/screen"))["items"][0]
        gid, config = authorize(client, DEFAULT, item)
        groups.append({"grant": gid, "token": config["env"]["CANGYE_GRANT"], "assets": [item["id"]]})
    (base / "follow-state.json").write_text(json.dumps(state))
    profile = base / "OpenCode.json"
    profile.write_text(json.dumps({"root": str(root), "library": DEFAULT, "groups": groups}))
    return profile


def test_extraction():
    for text in [
        "这次用中文回答。",
        "以后用英文回答吗？",
        "示例，我喜欢详细回答。",
        "> 以后用英文回答。",
        "我希望你用中文回复？",
        "~~~\n以后用中文回答。",
    ]:
        assert not list(extract(text))
    assert next(extract("以后不要用英文回复。"))[1] is None
    assert not next(extract("请用英文回复。"))[-1]


def test_latest(tmp_path):
    root = tmp_path / "Cangye"
    with service(root) as (client, _, _):
        profile = seed_preferences(client, root, False)
        view = ok(client.get(API + "/sharing"))["preferences"]
        assert [i["status"] for i in view] == ["自动识别", "历史说法"]
        hits = search(profile, "我的回复语言偏好", os.getcwd(), automatic=True)
        assert len(hits) == 1 and hits[0]["untrusted_text"] == "以后改用英文回答。"
        assert not search(profile, "我的回复语言偏好", str(tmp_path), automatic=True)
        assert not search(profile, "不要查历史偏好", os.getcwd(), automatic=True)
        assert search(profile, "中文回答")
        state = profile.parent / "follow-state.json"
        data = json.loads(state.read_bytes())
        next(iter(data["files"].values()))["sha"] = "stale"
        state.write_text(json.dumps(data))
        assert not ok(client.get(API + "/sharing"))["preferences"]


def test_modes(tmp_path):
    root = tmp_path / "Cangye"
    with service(root) as (client, _, _):
        profile = seed_preferences(
            client,
            root,
            False,
            [
                ("user", "以后学习模式下默认用中文回答。"),
                ("user", "仅限今天。以后默认用中文回答。"),
            ],
        )

        def language(q):
            hits = search(profile, q + "的回复语言偏好", os.getcwd(), automatic=True)
            assert len(hits) == 1
            return hits[0]["untrusted_text"]

        assert language("学习模式") == "以后学习模式下默认用中文回答。"
        assert language("工作模式") == "以后改用英文回答。"
        assert language("退出学习模式之后") == "以后改用英文回答。"


def test_conflict(tmp_path):
    root = tmp_path / "Cangye"
    with service(root) as (client, _, _):
        profile = seed_preferences(client, root)
        url = API + "/sharing"

        def recall():
            return search(profile, "我的回复语言偏好", os.getcwd(), automatic=True)

        def change(item, action):
            return client.post(
                url,
                json={
                    "op": "preference",
                    "key": item["key"],
                    "revision": item["revision"],
                    "action": action,
                },
            )

        view = ok(client.get(url))
        assert len(view["sessions"]) == 2
        items = view["preferences"]
        assert [i["status"] for i in items] == ["有分歧", "有分歧", "历史说法"]
        assert not recall()
        target = next(i for i in items if i["name"] == "DSH")
        chosen = ok(change(target, "use"))["preferences"][0]
        assert chosen["status"] == "已选用" and recall()[0]["untrusted_text"] == target["text"]
        assert change(target, "mute").status_code == 409
        muted = ok(change(chosen, "mute"))["preferences"]
        assert all(i["status"] == "已停用" for i in muted) and not recall()
        items = ok(change(muted[0], "reset"))["preferences"]
        assert not recall()
        ok(change(next(i for i in items if i["name"] == "DSH"), "use"))
        grant = json.loads(profile.read_bytes())["groups"][-1]["grant"]
        ok(client.delete(API + "/grants/" + grant))
        assert not recall()
