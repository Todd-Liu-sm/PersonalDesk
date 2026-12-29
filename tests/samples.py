"""只包含虚构消息，不依赖用户账号或真实导出。"""
from datetime import datetime, timezone

BASE = 1_700_000_000


def active(source):
    """实验树的有效路径。断链、循环、无当前标记时不推测。"""
    path = []
    seen = set()
    node = source.get("current_node")
    while node:
        if node in seen or node not in source["mapping"]:
            return []
        path.append(node)
        seen.add(node)
        node = source["mapping"][node].get("parent")
    return path[::-1] if path and path[-1] == "root" else []


def chatgpt():
    # 旧分支比当前分支长，且时间更新。不能靠长度或时间认定用户最终选择。
    rows = [
        ("q", "root", "user", "采用什么界面？", 1),
        ("old", "q", "assistant", "建议只保留画布入口。", 2),
        ("old2", "old", "user", "如果选画布呢？", 6),
        ("old3", "old2", "assistant", "那就只做画布。", 7),
        ("new", "q", "assistant", "可以保留多个入口。", 3),
        ("ok", "new", "user", "确认多入口，先做数据迁移。", 4),
    ]
    mapping = {"root": {"id": "root", "message": None, "parent": None, "children": []}}
    for key, parent, role, text, offset in rows:
        mapping[key] = {
            "id": key, "parent": parent, "children": [],
            "message": {"id": key, "create_time": BASE + offset, "author": {"role": role},
                        "content": {"content_type": "text", "parts": [text]}, "metadata": {}},
        }
        mapping[parent]["children"].append(key)
    return {"id": "c1", "conversation_id": "c1", "title": "虚构的界面设计",
            "create_time": BASE, "update_time": BASE + 8, "current_node": "ok", "mapping": mapping}


def iso(i):
    return datetime.fromtimestamp(BASE+i, timezone.utc).isoformat()


def claude():
    rows = [("q", None, "human"), ("a", "q", "assistant"), ("b", "q", "assistant")]
    return {"uuid": "c1", "name": "虚构的双回复", "created_at": iso(0), "updated_at": iso(6),
            "chat_messages": [{"uuid": k, "sender": role, "text": f"测试消息 {k}",
                               "parent_message_uuid": p, "created_at": iso(i+1)}
                              for i, (k, p, role) in enumerate(rows)]}


def codex():
    # 同一句助手回复在两个不同的 turn 各出现过一次。只有第一轮有双重表示。
    answer = "已经完成。"
    events = [
        ("session_meta", {"id": "c1", "timestamp": iso(0), "cwd": "/demo"}),
        ("event_msg", {"type": "task_started", "turn_id": "t1"}),
        ("response_item", {"type": "message", "role": "user",
                           "content": [{"type": "input_text", "text": "整理第一份材料"}]}),
        ("event_msg", {"type": "agent_message", "message": answer}),
        ("response_item", {"type": "message", "role": "assistant",
                           "content": [{"type": "output_text", "text": answer}]}),
        ("event_msg", {"type": "task_complete", "turn_id": "t1", "last_agent_message": answer}),
        ("event_msg", {"type": "task_started", "turn_id": "t2"}),
        ("response_item", {"type": "message", "role": "user",
                           "content": [{"type": "input_text", "text": "整理第二份材料"}]}),
        ("event_msg", {"type": "agent_message", "message": answer}),
        ("event_msg", {"type": "task_complete", "turn_id": "t2", "last_agent_message": answer}),
    ]
    return [{"type": t, "payload": p, "timestamp": iso(i)} for i, (t, p) in enumerate(events)]
