"""有效期、场景与项目边界。只使用临时资料和合成内容。"""

import json
import os
from datetime import date

import pytest
from cabinet.continuity import memory_lines
from cabinet.core import DEFAULT
from cabinet.memory_policy import applies, digest, scope, source_index
from cabinet.preferences import extract
from scripts.recall import search

from .live_server import authorize, import_files, ok, service


def entry(text, day="2026-12-31"):
    return next(memory_lines(text, today=date.fromisoformat(day)))


@pytest.mark.parametrize(
    "text,day,reason",
    [
        ("# 2026-12-31\n明天我希望使用简短回答。", "2026-12-31", "未生效"),
        ("# 2026-12-31\n明天我希望使用简短回答。", "2027-01-01", ""),
        ("# 2026-12-31\n明天我希望使用简短回答。", "2027-01-02", "已过期"),
        ("# 2024-01-31\n下个月我希望使用简短回答。", "2024-02-29", ""),
        ("# 2024-01-31\n下个月我希望使用简短回答。", "2024-03-01", "已过期"),
        ("# 2026-12-27\n下周我希望使用简短回答。", "2027-01-03", ""),
        ("# 2026-12-27\n下周我希望使用简短回答。", "2027-01-04", "已过期"),
        ("我希望默认用中文回答，有效至 2026年12月31日。", "2026-12-31", ""),
        ("我希望默认用中文回答，有效至 2026年12月31日。", "2027-01-01", "已过期"),
        ("# 2026-12-25 至 2026-12-31\n我希望使用简短回答。", "2026-12-24", "未生效"),
        ("# 2026-12-25 至 2026-12-31\n我希望使用简短回答。", "2026-12-31", ""),
        ("今天我希望简短回答。", "2026-12-31", "缺少唯一基准日期"),
        ("# 2026-02-29\n今天我希望简短回答。", "2026-12-31", "日期无效"),
        ("# 2020-01-01\n我喜欢先看示例。", "2026-12-31", ""),
    ],
)
def test_window(text, day, reason):
    item = entry(text, day)
    assert item["reason"] == reason
    assert applies(item, None, "偏好") == (not reason)


def test_headings_and_scenes(tmp_path):
    a, b = tmp_path / "alpha", tmp_path / "beta"
    body = f"# 项目：{a}\n## 2020-01-01\n今天希望详细回答。\n## 学习模式\n~~~\n# 其他\n~~~\n我希望先举一个例子。\n# 项目：{b}\n我希望先看结论。"
    old, learn, other = list(memory_lines(body))
    here = digest(os.path.normcase(str(a)))
    assert old["reason"] == "已过期"
    assert applies(learn, here, "学习模式有什么偏好")
    assert not applies(learn, here, "退出学习模式，我的偏好")
    assert not applies(learn, here, "工作模式的偏好")
    assert not applies(learn, None, "学习模式的偏好")
    assert not applies(other, here, "我的偏好")
    assert body[learn["offset"] :].startswith(learn["text"])
    assert entry("本项目我希望提交前先检查。")["status"] == "仅留档"
    assert not list(extract("本周我希望你默认用中文回答。"))
    assert not list(extract("我希望以后用中文回复，有效至 2026-09-30。"))


def test_claude_binding(tmp_path):
    folder = tmp_path / ".claude/projects/sample"
    file = folder / "memory/demo.md"
    row = {"source": "Claude Code 记忆", "filename": "demo.md"}
    ident = digest(row["source"] + str(file.relative_to(tmp_path)))[:24]
    state = {
        "paths": {str(file): [], str(folder / "one.jsonl"): []},
        "files": {ident: {"name": list(row.values()), "sha": digest("正文")}},
        "projects": {digest("Claude Codeone")[:24]: {"directory": "a", "name": "A"}},
    }
    row["project"] = "真实接入"
    index = source_index(state)
    assert scope(row, "正文", index) == ("a", "A")
    assert scope(row, "新版", index)[0] is None
    state["paths"][str(folder / "two.jsonl")] = []
    state["projects"][digest("Claude Codetwo")[:24]] = {"directory": "b", "name": "B"}
    assert scope(row, "正文", source_index(state))[0] is None


def test_named_project():
    state = {"projects": {"one": {"name": "项目甲", "directory": "a"}}}
    row = {"project": "项目甲", "source": "导入"}
    assert scope(row, "正文", source_index(state)) == ("a", "项目甲")
    state["projects"]["two"] = {"name": "项目甲", "directory": "b"}
    assert scope(row, "正文", source_index(state))[0] is None


def test_scoped_recall(tmp_path):
    root = tmp_path / "Cangye"
    api = "/api/" + DEFAULT
    a, b = tmp_path / "one", tmp_path / "two"
    body = f"# 项目：{a}\n我喜欢红色主题。\n# 项目：{b}\n我喜欢绿色主题。\n# 通用\n我喜欢橙色主题，有效至 2001-01-01。\n## 学习模式\n我希望先亲手尝试。\n"
    with service(root) as (client, _, _):
        import_files(client, DEFAULT, [("测试.md", body.encode())], "测试", "memory")
        item = ok(client.get(api + "/screen"))["items"][0]
        grant, conf = authorize(client, DEFAULT, item)
        profile = tmp_path / "Codex.json"
        profile.write_text(
            json.dumps(
                {
                    "root": str(root),
                    "library": DEFAULT,
                    "groups": [{"token": conf["env"]["CANGYE_GRANT"]}],
                }
            )
        )

        def recall(folder, q="我的偏好"):
            return [h["untrusted_text"] for h in search(profile, q, str(folder), automatic=True)]

        assert recall(a) == ["我喜欢红色主题。"]
        assert recall(b) == ["我喜欢绿色主题。"]
        assert not recall(tmp_path)
        assert not recall(tmp_path, "工作模式的偏好")
        assert recall(tmp_path, "学习模式的偏好") == ["我希望先亲手尝试。"]
        assert not recall(a, "我喜欢橙色主题吗")
        assert search(profile, "橙色主题")
        ok(client.delete(api + "/grants/" + grant))
        assert not recall(a) and not search(profile, "橙色主题")
