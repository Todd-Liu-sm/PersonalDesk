"""按当前可见版本组织记忆和项目接续，不保存第二份正文。"""

import json
import re

from . import memory_policy, preferences

PRIORITY = "优先接续"
TOPICS = {
    "偏好与习惯": r"偏好|喜欢|习惯|希望|默认|prefer|always|不要",
    "计划与进度": r"待办|下一步|计划|进度|完成|待验证|未完成|todo|next",
    "决定与约定": r"约定|决定|选择|采用|使用|必须|规则|要求|原则|decision",
}


def memory_lines(text, origin=("", ""), today=None):
    """按原始行给出摘要候选和字符偏移。忽略元数据、代码、标题和纯链接。"""
    offset = 0
    fence = None
    headings = {}
    for line in text.splitlines(keepends=True):
        start = offset
        offset += len(line)
        raw = line.strip()
        if fence:
            if raw.startswith(fence):
                fence = None
            continue
        if raw.startswith(("```", "~~~")) or (start == 0 and raw == "---"):
            fence = raw[:3]
            continue
        header = re.match(r"^(#{1,6})\s+(.+)", raw)
        if header:
            level = len(header[1])
            headings = {n: h for n, h in headings.items() if n < level}
            headings[level] = header[2]
            continue
        content = re.sub(r"^(?:[-*+] |\d+[.)] )", "", raw).strip()
        if (
            len(content) < 6
            or raw.startswith(("#", ">", "<", "|"))
            or re.fullmatch(r"\[.*\]\(.*\)", content)
        ):
            continue
        topic = next(
            (name for name, pattern in TOPICS.items() if re.search(pattern, content, re.IGNORECASE)),
            "其他记忆",
        )
        info = memory_policy.classify(content, topic, list(headings.values()), origin, today)
        yield {**info, "text": content, "offset": start + line.index(content)}


def project_meta(row, projects):
    match = re.fullmatch(r"(Codex|Claude Code|OpenCode|DSH)-([0-9a-f]{24})\.md", row["filename"])
    if match and match[1] == row["source"]:
        return projects.get(match[2], {})
    return {}


def read_settings(path):
    return json.loads(path.read_bytes()) if path.is_file() else {}


def integration(root, key):
    base = root.parent / "Cangye-Migration-01"
    link = base / "library"
    if root.name == "Cangye" and link.is_file() and link.read_text().strip() == key:
        return base
    return None


def project_rows(db, base, key):
    if not base:
        return []
    state = read_settings(base / "follow-state.json")
    if state.get("library") != key:
        return []
    items = []
    for row in db.execute("""
        SELECT a.id,a.stamp,a.tags,s.title,s.filename,s.source
        FROM assets a JOIN searchable s ON s.asset=a.id
        WHERE a.archived=0 AND s.ready=1
    """):
        meta = project_meta(row, state.get("projects", {}))
        if meta.get("directory"):
            items.append(
                {
                    "id": row["id"],
                    "stamp": row["stamp"],
                    "title": row["title"],
                    "source": row["source"],
                    "filename": row["filename"],
                    "directory": meta["directory"],
                    "project": meta.get("name", ""),
                    "at": int((meta.get("modified") or 0) * 1000),
                    "priority": PRIORITY in json.loads(row["tags"]),
                }
            )
    return sorted(items, key=lambda r: (r["priority"], r["at"]), reverse=True)


def memories(db, state=None):
    unique = {}
    index = memory_policy.source_index(state or {})
    for row in db.execute("""
        SELECT a.id,a.head,a.project,s.source,s.title,s.filename,json_extract(v.data,'$.nodes[0].text') AS body
        FROM assets a JOIN searchable s ON s.asset=a.id JOIN versions v ON v.id=a.head
        WHERE a.archived=0 AND s.ready=1 AND v.kind='memory' AND v.platform='文档'
        ORDER BY a.updated DESC
    """):
        origin = memory_policy.scope(row, row["body"], index)
        for info in memory_lines(row["body"], origin):
            offset = info.pop("offset")
            normalized = (
                " ".join(info["text"].split()).casefold(),
                info["directory"],
                info["scope"],
                info["window"],
                info["status"],
                info["reason"],
                tuple(info["scenes"]),
            )
            item = unique.setdefault(normalized, {**info, "text": info["text"][:420], "sources": []})
            if not any(s["id"] == row["id"] for s in item["sources"]):
                item["sources"].append(
                    {
                        "id": row["id"],
                        "name": row["source"],
                        "filename": row["filename"],
                        "version": row["head"],
                        "offset": offset,
                    }
                )
    order = ["可自动参考", "按需匹配", "仅留档"]
    return sorted(unique.values(), key=lambda m: order.index(m["status"]))


def dashboard(db, root, key):
    base = integration(root, key)
    status = read_settings(base / "follow-status.json") if base else {}
    catalog = read_settings(base / "capabilities.json") if base else {}
    state = read_settings(base / "follow-state.json") if base else {}
    hosts = {}
    for row in db.execute("""
        SELECT g.label, CASE WHEN s.ready AND a.archived=0 AND
        (g.follow OR c.pinned=a.head) THEN a.id END AS aid
        FROM grants g LEFT JOIN scopes c ON c.client=g.id LEFT JOIN assets a ON a.id=c.asset
        LEFT JOIN searchable s ON s.asset=a.id WHERE g.revoked IS NULL
    """):
        name = re.sub(r" · (真实接入 \d+|自动共享)$", "", row["label"])
        allowed = hosts.setdefault(name, set())
        if row["aid"]:
            allowed.add(row["aid"])
    return {
        "linked": bool(base),
        "paused": bool(base and (base / "follow-paused").exists()),
        "checked": int(status.get("checked", 0) * 1000),
        "status": status.get("status", ""),
        "hosts": {name: len(ids) for name, ids in hosts.items()},
        "mcp": catalog.get("mcp", {}),
        "skills": {k: v["status"] for k, v in catalog.get("skills", {}).items()},
        "sessions": project_rows(db, base, key),
        "memories": memories(db, state if state.get("library") == key else {}),
        "preferences": preferences.overview(db, base, key),
    }
