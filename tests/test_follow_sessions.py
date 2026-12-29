"""两个已打开的 MCP 连接同时发现新会话，跟随追加内容，并尊重单独撤权。"""

import asyncio
import json
import sqlite3
import sys
from contextlib import AsyncExitStack

from cabinet.core import DEFAULT
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .live_server import ROOT, authorize, import_files, ok, service


def test_follow(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    import follow_sessions as follow

    source = tmp_path / "opencode.db"
    src = follow.sources
    monkeypatch.setattr(src, "R", tmp_path / "vault")
    monkeypatch.setattr(src, "S", tmp_path)
    monkeypatch.setattr(follow, "STATE", tmp_path / "follow-state.json")
    monkeypatch.setattr(follow, "HOSTS", ("Codex", "OpenCode"))
    (tmp_path / "library").write_text(DEFAULT)

    def collect(changed):
        src.MAP.clear()
        if changed(source):
            src.opencode(source)

    monkeypatch.setattr(src, "collect", collect)
    # 此测试的输入完全由下方固定文本构成，实际部署另外执行凭据扫描器。
    monkeypatch.setattr(src, "scrub", lambda: None)
    with sqlite3.connect(source) as db:
        db.executescript("""
            CREATE TABLE session_v2(id,directory,time_updated);
            CREATE TABLE session_message(id,session_id,type,seq,data);
            CREATE TABLE session_part(message_id,session_id,ordinal,type,data);
            INSERT INTO session_v2 VALUES('one','project-alpha',1000);
            INSERT INTO session_message VALUES ('m1','one','user',1,'{"text":"共享样本"}');
            INSERT INTO session_message VALUES ('m2','one','assistant',2,'{}');
            INSERT INTO session_part VALUES ('m2','one',1,'reasoning','{"type":"reasoning","text":"excluded"}');
            INSERT INTO session_part VALUES ('m2','one',2,'text','{"type":"text","text":"第一版"}');
        """)
    with service(src.R) as (http, _, _):
        anchor = import_files(http, DEFAULT, [("起点.md", b"seed")])["selected"]
        row = ok(http.get(f"/api/{DEFAULT}/screen"))["items"][0]
        grants = []
        for host in follow.HOSTS:
            grant, config = authorize(http, DEFAULT, row)
            grants.append(grant)
            follow.save(
                tmp_path / (host + ".json"),
                {
                    "root": str(src.R),
                    "library": DEFAULT,
                    "groups": [
                        {"grant": grant, "token": config["env"]["CANGYE_GRANT"], "assets": [anchor]}
                    ],
                },
            )

        async def verify():
            async with AsyncExitStack() as stack:
                clients = []
                for host in follow.HOSTS:
                    params = StdioServerParameters(
                        command=sys.executable,
                        args=[
                            "-B",
                            str(ROOT / "scripts/collection_mcp.py"),
                            str(tmp_path / (host + ".json")),
                        ],
                    )
                    rd, wr = await stack.enter_async_context(stdio_client(params))
                    session = await stack.enter_async_context(ClientSession(rd, wr))
                    await session.initialize()
                    clients.append(session)

                async def read(session, tool, **kwargs):
                    result = await session.call_tool(tool, arguments=kwargs)
                    assert not result.is_error
                    return result.structured_content

                assert all([(await read(c, "list_assets"))["total"] == 1 for c in clients])
                assert follow.sync() == 1
                from recall import hook

                profile = tmp_path / "Codex.json"
                request = {"prompt": "继续昨天的项目", "cwd": "project-alpha"}
                assert "第一版" in hook(profile, request)
                assert not hook(profile, dict(request, cwd="project-beta"))
                assert not hook(profile, dict(request, prompt="计算一加一"))
                assert not hook(profile, dict(request, prompt="继续，但不要查历史"))
                assert not hook(tmp_path / "OpenCode.json", dict(request, session_id="one"))
                lists = [await read(c, "list_assets", query="共享样本") for c in clients]
                first = lists[0]["items"][0]
                assert lists[1]["items"] == [first]
                docs = [await read(c, "get_asset", asset=first["asset"]) for c in clients]
                assert (
                    docs[0] == docs[1] and "第一版" in str(docs[0]) and "excluded" not in str(docs[0])
                )
                with sqlite3.connect(source) as db:
                    db.execute(
                        "insert into session_message values('m3','one','user',3,?)",
                        (json.dumps({"text": "补充一句"}),),
                    )
                assert follow.sync() == 1
                for c in clients:
                    view = await read(c, "get_asset", asset=first["asset"])
                    assert view["version"] != first["version"] and "补充一句" in str(view)
                    found = (await read(c, "recall", query="补充一句"))["items"]
                    assert len(found) == 1 and found[0]["version"] == view["version"]
                    assert not (await read(c, "recall", query="excluded"))["items"]
                assert follow.sync() == 0
                ok(http.delete(f"/api/{DEFAULT}/grants/{grants[0]}"))
                with sqlite3.connect(source) as db:
                    db.executescript("""INSERT INTO session_v2 VALUES('two','project-beta',2000);
                        INSERT INTO session_message VALUES('m4','two','user',1,'{"text":"新增样本"}');""")
                assert follow.sync() == 1
                assert (await read(clients[0], "list_assets", query="新增样本"))["total"] == 0
                assert (await read(clients[1], "list_assets", query="新增样本"))["total"] == 1
                assert not (await read(clients[0], "recall", query="新增样本"))["items"]
                assert not (await read(clients[0], "recall", query="seed"))["items"]

        asyncio.run(verify())
