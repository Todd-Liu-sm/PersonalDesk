"""同一组固定入口，同样初始化并列出工具。重服务与轻量入口交错比较。"""

import json
import statistics
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import psutil
import verify as v

NAMES = ("context7", "fetch", "memory", "playwright", "sequential-thinking", "mysql")


def one(lazy):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, ExitStack() as stack:
        start = time.monotonic()
        session = []
        tools = 0
        for n in NAMES:
            m = json.loads((v.ROOT / (n + ".json")).read_bytes())
            command = [v.ROOT / v.EXE, "test", n] if lazy else [v.NODE, m["Entry"]]
            p = stack.enter_context(v.service(command, Path(tmp)))
            h = v.hello(p, v.PROTOCOLS[0])
            listing = v.rpc(p, 2, "tools/list")
            assert h == m["Hello"] and listing == m["Tools"], n
            if lazy:
                assert v.status(v.ROOT, p)["worker"] == 0
            tools += len(listing["tools"])
            session.append(psutil.Process(p.pid))
        elapsed = time.monotonic() - start
        time.sleep(1.0)
        uss = sum(p.memory_full_info().uss for p in session)
        commit = sum(p.memory_info().private for p in session)
        return {
            "lazy": lazy,
            "services": len(session),
            "tools": tools,
            "seconds": round(elapsed, 3),
            "uss": round(uss / 1048576, 1),
            "private": round(commit / 1048576, 1),
        }


if __name__ == "__main__":
    rows = []
    for lazy in (False, True, True, False, False, True):
        row = one(lazy)
        print(row, flush=True)
        rows.append(row)
    for k in ("uss", "private", "seconds"):
        print(k, [statistics.median(r[k] for r in rows if r["lazy"] == on) for on in (False, True)])
    (v.ROOT / "benchmark.json").write_text(json.dumps(rows), encoding="utf8")
