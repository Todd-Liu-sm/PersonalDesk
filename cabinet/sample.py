"""可选的虚构示例库。与个人资料库使用完全相同的入库路径，互不混用。"""

from io import BytesIO
from zipfile import ZipFile

from prototype.readers import encode

from . import assets, intake, notes
from .core import lookup, now


def deepseek(with_branch=True):
    rows = [
        (1, None, "USER", "做项目时，我能直接问你答案吗？我有点担心这样会错过学习的机会。"),
        (2, 1, "ASSISTANT", "可以把工作和练习分开。遇到不熟悉的知识点，我先记下来，等你有空时再回顾。"),
        (3, 2, "USER", "那就这样。工作时直接解决问题，只有我主动进入学习模式时，才让我先试一次。"),
        (
            4,
            3,
            "ASSISTANT",
            "明白了。工作中遇到的疑问先收进待学清单，不打断手头的项目。下次学习时，我们从递归的边界条件开始。",
        ),
        (5, 2, "USER", "如果每次都从提示开始，会不会太慢？"),
        (6, 5, "ASSISTANT", "可以先尝试五分钟，然后再给出答案。"),
    ]
    data = {
        "id": "modes",
        "title": "工作模式与学习模式的切换",
        "messages": [
            {
                "id": i,
                "parent_id": parent,
                "role": role,
                "fragments": [{"type": "REQUEST" if role == "USER" else "RESPONSE", "content": body}],
            }
            for i, parent, role, body in rows
        ],
    }
    if with_branch:
        data["current_message_id"] = 4
    return data


def gpt(key, title, question, answer, valid=True):
    data = {
        "id": key,
        "title": title,
        "mapping": {
            "root": {"message": None, "parent": None},
            "q": {
                "message": {"author": {"role": "user"}, "content": {"parts": [question]}},
                "parent": "root",
            },
            "a": {
                "message": {"author": {"role": "assistant"}, "content": {"parts": [answer]}},
                "parent": "q",
            },
        },
    }
    if valid:
        data["current_node"] = "a"
    return data


def dsh():
    lines = [
        {"id": "prototype", "type": "session", "version": 4},
        {"type": "session/title", "seq": 0, "data": {"title": "离线归档与恢复演练"}},
        {
            "type": "user/message",
            "seq": 1,
            "surfaceOp": "append",
            "data": {
                "role": "user",
                "source": {"kind": "user"},
                "content": [{"type": "text", "text": "下次换电脑，怎么确认旧资料都带过来了？"}],
            },
        },
        {
            "type": "assistant/message",
            "seq": 2,
            "surfaceOp": "append",
            "data": {
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "先恢复到空库，再按原件、对话分支和更正记录逐项核对。"}
                    ],
                }
            },
        },
    ]
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("session.v4.jsonl", b"\n".join(encode(line) for line in lines))
        z.writestr("attachments/checklist.txt", "原件、版本、引用、授权".encode())
    return buf.getvalue()


def create(libraries):
    with libraries.staging("示例资料库", demo=True) as (key, db):
        base = now()

        def add(name, data, source, project, hours):
            plan = intake.preview(db, key, [(name, data)], source, project)
            return intake.commit(db, plan, base - int(hours * 3600000))["selected"]

        add(
            "SOUL.md",
            "# 智能伙伴的相处原则\n\n给出不同意见时，说清依据。资料不足就暂时保留判断。\n\n把我的观察、用户的原话与我们共同确认过的决定分开。".encode(),
            "智能伙伴",
            "个人系统",
            168,
        )
        add(
            "春日路线.md",
            "# 城市漫步 · 周日路线\n\n从东岸的码头出发，沿着老街往北，路过书店、花市和美术馆。\n\n想记录的声音\n\n• 清晨第一班渡轮\n• 木门打开时的风铃\n• 树叶落在石阶上".encode(),
            "手记",
            "生活随记",
            140,
        )
        add(
            "MEMORY.md",
            "# 共同记忆与待学清单\n\n以后有空时，我们再一起梳理递归的边界条件。工作中的提问不直接当作能力评估结果。".encode(),
            "智能伙伴",
            "学习计划",
            78,
        )
        add(
            "conversations.json",
            encode(
                [
                    gpt(
                        "tree",
                        "笔记的目录结构",
                        "笔记按主题还是按项目整理？",
                        "先按项目归档，一份资料可用多个标签。",
                        False,
                    )
                ]
            ),
            "日常",
            "个人系统",
            56,
        )
        add("session.zip", dsh(), "工作", "个人系统", 49)
        add(
            "拍摄计划.md",
            "# 码头短片 · 镜头清单\n\n01　渡口全景，清晨逆光。\n02　船舷水纹，切到手里的船票。\n03　从船尾回望，城市声渐远。".encode(),
            "手记",
            "生活随记",
            36,
        )
        events = [
            {"type": "session_meta", "payload": {"id": "test-code"}},
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "给导入流程加上重复文件检测"}],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "内容一致的原件只保留一份，不同来源的导入记录各自保留。",
                        }
                    ],
                },
            },
        ]
        add("rollout.jsonl", b"\n".join(encode(line) for line in events), "工作", "个人系统", 23)
        add(
            "复盘.md",
            "# 周末复盘 · 学习计划\n\n完成了第一轮递归练习。下周试试用文字解释终止条件。\n\n下一步\n\n- 整理两道练习题\n- 把边界情况补进测试".encode(),
            "手记",
            "学习计划",
            6,
        )
        first = add(
            "conversations.json",
            encode(
                [
                    gpt(
                        "learn",
                        "递归的边界条件与练习",
                        "怎么判断一个递归函数什么时候停止？",
                        "先看最小的输入。把空列表作为例子，这时还有没有更小的子问题？",
                    )
                ]
            ),
            "日常",
            "学习计划",
            2,
        )
        db.execute("UPDATE assets SET favorite=1 WHERE id=?", (first,))
        add("模式约定.json", encode(deepseek(False)), "日常", "个人系统", 24)
        aid = add("模式约定.json", encode(deepseek()), "日常", "个人系统", 0.2)
        for op, kw in [
            ("favorite", {"value": True}),
            ("organize", {"tags": ["协作偏好", "学习"], "project": "个人系统"}),
        ]:
            assets.edit(db, aid, dict(op=op, stamp=lookup(db, aid)["stamp"], **kw))
        notes.write(
            db,
            aid,
            {
                "stamp": lookup(db, aid)["stamp"],
                "node": "3",
                "kind": "decision",
                "body": "工作时直接解决问题。只有主动进入学习模式时，才先自己尝试。",
            },
        )
        notes.write(
            db,
            aid,
            {
                "stamp": lookup(db, aid)["stamp"],
                "node": "4",
                "kind": "promise",
                "body": "下次学习时，先回顾递归的边界条件。",
            },
        )
    return key
