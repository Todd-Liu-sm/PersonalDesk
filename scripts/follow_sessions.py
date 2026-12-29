"""本机真实接入库的增量采集器。只在藏页服务在线且未暂停时采集。"""

import argparse
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

import agent_sources as sources
import httpx
from filelock import FileLock, Timeout

HOSTS = ("Codex", "OpenCode", "Claude-Code", "Claude-Desktop", "DSH-local", "DSH-Desktop", "TRAE-CN")
STATE = sources.S / "follow-state.json"
STATUS = sources.S / "follow-status.json"
PAUSE = sources.S / "follow-paused"
INDEX_FORMAT = 4


def save(path, obj):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(json.dumps(obj, ensure_ascii=False).encode("utf8"))
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def signature(path):
    def stat(p):
        try:
            s = p.stat()
            return [s.st_size, s.st_mtime_ns, s.st_ino]
        except FileNotFoundError:
            return None

    return [stat(path), stat(Path(str(path) + "-wal")) if path.suffix == ".db" else None]


def share(client, api, rows, names):
    active = {g["id"] for g in client.get(api + "/grants").raise_for_status().json()["items"]}
    for host in HOSTS:
        path = sources.S / (host + ".json")
        if not path.is_file():
            continue
        profile = json.loads(path.read_bytes())
        if profile["library"] != api.rsplit("/", 1)[1] or Path(profile["root"]) != sources.R:
            raise ValueError("宿主绑定的资料库已改变")
        groups = profile["groups"]
        # 用户撤销任意一组后，暂停为该宿主新增授权，保留撤销的效果。
        if not groups or any(g["grant"] not in active for g in groups):
            continue
        known = {aid for group in groups for aid in group["assets"]}
        candidates = [r for r in rows if [r["source"], r["filename"]] in names and r["ready"]]
        aliases = {
            r["id"]: r["filename"]
            for r in candidates
            if r["source"] == "已提供文档" or r["source"].endswith(" 记忆")
        }
        if aliases != profile.get("filenames", {}):
            profile["filenames"] = aliases
            save(path, profile)
        missing = [r for r in candidates if r["id"] not in known]
        for start in range(0, len(missing), 100):
            batch = missing[start : start + 100]
            grant = (
                client.post(
                    api + "/grants",
                    json={
                        "label": host + " · 自动共享",
                        "follow": True,
                        "annotate": False,
                        "items": [{"id": r["id"], "stamp": r["stamp"]} for r in batch],
                    },
                )
                .raise_for_status()
                .json()
            )
            try:
                token = json.loads(grant["config"]["stdio"])["mcpServers"]["cangye"]["env"][
                    "CANGYE_GRANT"
                ]
                groups.append(
                    {"grant": grant["id"], "token": token, "assets": [r["id"] for r in batch]}
                )
                save(path, profile)
            except Exception:
                client.delete(api + "/grants/" + grant["id"]).raise_for_status()
                raise


def sync():
    key = (sources.S / "library").read_text().strip()
    api = "/api/" + key
    state = (
        json.loads(STATE.read_bytes()) if STATE.exists() else {"library": key, "paths": {}, "files": {}}
    )
    if state["library"] != key:
        raise ValueError("资料库已更换")
    paths = {}

    def changed(path):
        sig = signature(path)
        paths[str(path)] = sig
        if state.get("index_format") == INDEX_FORMAT and state["paths"].get(str(path)) == sig:
            return False
        # 只在即将读取时检查链接，避免每轮为几百份未改动的记录逐级解析父目录。
        if path.absolute() != path.resolve() or path.stat().st_nlink != 1:
            paths.pop(str(path))
            return False
        return True

    port = int(json.loads((sources.R / "endpoint.json").read_bytes())["port"])
    owner = (sources.R / "owner.key").read_text().strip()
    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        trust_env=False,
        timeout=120,
        headers={"Authorization": "Bearer " + owner},
    ) as client:
        client.get(api + "/screen", params={"limit": 1}).raise_for_status()
        sources.collect(changed)
        verified = set()
        for k, (_, _, data) in list(sources.MAP.items()):
            if state["files"].get(k, {}).get("sha") == hashlib.sha256(data).hexdigest():
                verified.add(k)
                del sources.MAP[k]
        sources.scrub()
        for source in sorted({v[0] for v in sources.MAP.values()}):
            items = [(name, data) for src, name, data in sources.MAP.values() if src == source]
            for start in range(0, len(items), 15):
                batch = items[start : start + 15]
                plan = (
                    client.post(
                        api + "/preview",
                        files=[("files", (n, d)) for n, d in batch],
                        data={
                            "source": source,
                            "project": "真实接入",
                            "mode": "memory" if source.endswith(" 记忆") else "auto",
                        },
                    )
                    .raise_for_status()
                    .json()
                )
                if plan["summary"]["errors"]:
                    raise ValueError("增量资料未通过导入预检")
                if plan["valid"]:
                    client.post(api + "/import", json={"ticket": plan["ticket"]}).raise_for_status()
        for k, (src, name, data) in sources.MAP.items():
            state["files"][k] = {"name": [src, name], "sha": hashlib.sha256(data).hexdigest()}
        if sources.MAP or not STATE.exists():
            rows = []
            while True:
                page = (
                    client.get(api + "/screen", params={"limit": 200, "offset": len(rows)})
                    .raise_for_status()
                    .json()
                )
                rows.extend(page["items"])
                if len(rows) >= page["total"]:
                    break
            share(client, api, rows, [v["name"] for v in state["files"].values()])
        if paths != state["paths"] or sources.MAP or state.get("index_format") != INDEX_FORMAT:
            state["index_format"] = INDEX_FORMAT
            for k in verified | sources.MAP.keys():
                if k in sources.USER_SPANS:
                    state["files"][k]["user_spans"] = sources.USER_SPANS[k]
            state.setdefault("projects", {}).update(sources.PROJECTS)
            state["paths"] = paths
            save(STATE, state)
        return len(sources.MAP)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["watch", "once", "pause", "resume"])
    action = parser.parse_args().action
    if action == "pause":
        PAUSE.touch()
        return
    if action == "resume":
        PAUSE.unlink(missing_ok=True)
        return
    try:
        with FileLock(str(sources.S / "follow.lock"), timeout=0):
            while True:
                try:
                    if PAUSE.exists() or not (sources.R / "endpoint.json").exists():
                        status = "暂停或藏页未运行"
                    else:
                        count = sync()
                        status = "已核对"
                        save(STATUS, {"status": status, "checked": time.time(), "processed": count})
                    if action == "once":
                        print(status)
                        return
                except Exception as exc:
                    save(
                        STATUS,
                        {"status": "待重试", "checked": time.time(), "error": type(exc).__name__},
                    )
                    if action == "once":
                        raise
                finally:
                    sources.MAP.clear()
                time.sleep(15)
    except Timeout:
        if action == "once":
            raise


if __name__ == "__main__":
    main()
