"""独立 MCP 会话在不重启的情况下重读更正与撤权。"""

import asyncio
import sys
from pathlib import Path

from cabinet.core import DEFAULT
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .live_server import authorize, import_files, ok, service


async def roundtrip(root, exe=None):
    with service(root, exe) as (http, _, _):
        api = "/api/" + DEFAULT
        aid = import_files(http, DEFAULT, [("约定.md", "# 工作偏好\n先练习。".encode())])["selected"]
        item = ok(http.get(api + "/screen"))["items"][0]
        client, conf = authorize(http, DEFAULT, item, True)
        params = StdioServerParameters(**conf)
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
            await session.initialize()
            names = [tool.name for tool in (await session.list_tools()).tools]
            assert len(names) == 6

            async def call(op, **params):
                result = await session.call_tool(op, arguments=params)
                assert not result.is_error, str(result.content)[:150]
                return result.structured_content

            first = await call("list_assets")
            before = await call("get_asset", asset=aid, stamp=item["stamp"])
            assert "先练习" in before["items"][0]["untrusted_text"]
            import_files(http, DEFAULT, [("约定.md", "# 工作偏好\n工作时直接解决问题。".encode())])
            updated = await call("changes", cursor=first["cursor"])
            assert updated["changed"]
            current = await call("get_asset", asset=aid)
            assert "直接解决" in current["items"][0]["untrusted_text"]
            assert (await call("get_asset", asset=aid, stamp=item["stamp"]))["code"] == 409
            ref = current["items"][0]["ref"]
            assert (await call("get_evidence", asset=aid, stamp=current["stamp"], ref=ref))[
                "ref"
            ] == ref
            proposal = await call(
                "propose_note",
                asset=aid,
                stamp=current["stamp"],
                node="text",
                body="需复核",
                request_id="a",
            )
            assert proposal["status"] == "submitted_for_review"
            assert ok(http.get(api + "/screen"))["counts"]["review"] == 1
            ok(http.delete(api + "/grants/" + client))
            assert (await call("list_assets"))["code"] == 403


def test_mcp(tmp_path):
    asyncio.run(roundtrip(tmp_path))


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(
            roundtrip(Path(directory), Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
        )
    print("MCP · 连接、更新、依据、提议和撤权通过。")
