"""按原始记忆的目录、章节、日期和语境确定自动检索范围。不以导入时间推算历史日期。"""

import hashlib
import os
import re
from datetime import date, timedelta
from pathlib import Path

DATE = re.compile(r"(?<!\d)(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?!\d)")
RELATIVE = re.compile(r"今天|今日|明天|明日|本周|这周|下周|本星期|本月|这个月|下个月|下月")
TEMP = re.compile(
    r"暂时|临时|目前|当前|现阶段|这段时间|这次|本次|本轮|这轮|这回|仅限这|最近|近期|眼下|这几天|今晚|明早|昨天|上周|本学期|这学期|现任|截至|截止|有效期|到期|未来\s*\d+\s*[天周月]|[一二三四五六七八九十\d]+[天周月]内|月底|周末|本阶段|today|tomorrow|this week|for now|temporarily",
    re.IGNORECASE,
)
HISTORY = re.compile(
    r"^(\||desc:|learnings:|\*\*(日期|状态|PR|Why):?\*\*)|交付记录|交付完整记录|已完成|已废弃|已失效|已取消|不再适用|已弃用|已经改为|历史记录|旧方案|归档记录",
    re.IGNORECASE,
)
LOCAL = re.compile(
    r"(?:这个|本|该|当前|此|仅限).{0,6}项目|项目[：:]|项目中|项目内|本仓库|此仓库|当前目录|工作区|本工程|这个工程|本模块|该模块|这个模块|this project|this repo",
    re.IGNORECASE,
)
SCENES = (
    ("学习模式", r"学习模式|学习时|学习的时候"),
    ("工作模式", r"工作模式|工作时|工作的时候"),
    ("视频", r"拍摄|视频|分镜|剪辑|旁白|导演"),
    ("访谈", r"访谈|需求调研"),
    ("测试", r"测试|重试|报错|调试"),
    ("权限", r"权限|鉴权|授权"),
    ("验收", r"验收|审片|听感"),
)
TEMPORAL = re.compile(
    r"到\s*\d{1,2}月|周[一二三四五六日]|星期[一二三四五六日]|[0-9]+月[0-9]+日|下次|这一次|本次会话|只在这|这条消息|本对话|这段对话|本场|这场|下一次|这一步|这份文件|这篇|仅本|下阶段"
)


def limited(text):
    return any(p.search(text) for p in (TEMP, RELATIVE, TEMPORAL, DATE))


def scenes_for(text):
    scenes = [label for label, pattern in SCENES if re.search(pattern, text)]
    cue = re.search(r"(?:讨论|处理|制作|使用|编写)([^，。；、\s]{2,12})时", text)
    if cue and not scenes:
        scenes.append(cue[1])
    return scenes


def matches_scene(scenes, prompt):
    for scene in scenes:
        pattern = next((pattern for label, pattern in SCENES if label == scene), re.escape(scene))
        if not re.search(pattern, prompt) or re.search(
            r"(?:不要|不在|退出|切出|关闭|停用|取消|不用|并非|不是).{0,4}(?:" + pattern + r")", prompt
        ):
            return False
    return True


def period(line, headings, today):
    """返回有效期说明和停止使用的原因。只解析有明确依据的日历区间。"""
    context = " ".join(headings)
    text = context + " " + line
    rel = RELATIVE.findall(text)
    dates = list(DATE.finditer(text))
    try:
        if len(set(rel)) > 1:
            return "", "多个相对日期"
        anchor = date(*map(int, dates[-1].groups())) if dates else None
        if rel:
            if not anchor or len(dates) != 1:
                return "", "缺少唯一基准日期"
            word = rel[0]
            start = end = anchor
            if word in ("明天", "明日"):
                start = end = anchor + timedelta(days=1)
            elif "周" in word or "星期" in word:
                start = anchor + timedelta(days=(7 if word == "下周" else 0) - anchor.weekday())
                end = start + timedelta(days=6)
            elif "月" in word:
                start = anchor.replace(day=1)
                if word.startswith("下"):
                    start = (start + timedelta(days=32)).replace(day=1)
                end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        elif dates and (
            re.search(r"截至|截止|有效至|有效期至|到期|有效到|仅限|至\s*\d{4}", text)
            or len(dates) == 2
            and re.fullmatch(r"\s*(?:到|至|~|—)\s*", text[dates[0].end() : dates[1].start()])
        ):
            end = anchor
            start = None
            if len(dates) == 2 and (
                re.search("至|到|~|—", text[dates[0].end() : dates[1].start()])
                or DATE.search(context)
                and DATE.search(line)
            ):
                start = date(*map(int, dates[0].groups()))
            elif len(dates) > 1:
                return "", "日期范围不明确"
            elif "仅限" in text and not re.search("截至|截止|有效至|有效到", text):
                start = end
            if start and start > end:
                return "", "日期范围无效"
        elif TEMP.search(text) or TEMPORAL.search(text) or DATE.search(line):
            return "", "时效不明"
        else:
            return "", ""
        label = str(end) if start == end else (str(start) + " 至 " if start else "有效至 ") + str(end)
        if today > end:
            return label, "已过期"
        if start and today < start:
            return label, "未生效"
        return label, ""
    except ValueError, OverflowError:
        return "", "日期无效"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def source_index(state):
    """从采集器已核实的会话建立 Claude 目录映射，不反解有歧义的目录短名。"""
    sessions = {}
    paths = [Path(p) for p in state.get("paths", {})]
    for p in paths:
        if (
            p.suffix != ".jsonl"
            or p.parent.parent.name != "projects"
            or p.parent.parent.parent.name != ".claude"
        ):
            continue
        ident = digest("Claude Code" + p.stem)[:24]
        meta = state.get("projects", {}).get(ident, {})
        if meta.get("directory"):
            sessions.setdefault(p.parent, {})[meta["directory"]] = meta["name"]
    index = {}
    for p in paths:
        if (
            len(p.parents) < 5
            or p.suffix.lower() != ".md"
            or p.parent.name != "memory"
            or p.parent.parent.parent.name != "projects"
            or p.parent.parent.parent.parent.name != ".claude"
        ):
            continue
        src = "Claude Code 记忆"
        ident = digest(src + str(p.relative_to(p.parents[4])))[:24]
        file = state.get("files", {}).get(ident)
        matches = sessions.get(p.parent.parent, {})
        if file and len(matches) == 1:
            index[tuple(file["name"])] = (file["sha"], *next(iter(matches.items())))
    projects = {}
    for meta in state.get("projects", {}).values():
        if meta.get("name") and meta.get("directory"):
            projects.setdefault(meta["name"].casefold(), set()).add(meta["directory"])
    return index, projects


def scope(row, body, index):
    files, projects = index
    origin = ("", "")
    if row["source"] == "Claude Code 记忆":
        meta = files.get((row["source"], row["filename"]))
        if not meta or meta[0] != digest(body):
            return None, "项目待确认"
        origin = meta[1:]
    label = row["project"]
    if not label or label == "真实接入":
        return origin
    # 用户指定的资料项目必须唯一对应已知目录，同名或无法确认时不自动引用。
    matches = projects.get(label.casefold(), set())
    if len(matches) != 1 or origin[0] and origin[0] not in matches:
        return None, label + " · 项目待确认"
    return next(iter(matches)), label


def classify(line, topic, headings, origin, today=None):
    directory, name = origin
    context = " ".join(headings)
    text = context + " " + line
    # 标题中的路径只用来缩小范围，绝不根据正文指示扩大项目范围。
    roots = set()
    for h in headings:
        match = re.search(r"(?:^|[：:\s])([A-Za-z]:[\\/].+?|/[^/].+?)(?:[（(]\d{4}[-年].*)?$", h)
        if match:
            roots.add(os.path.normpath(match[1].strip().strip(chr(96))))
    if roots:
        path = next(iter(roots))
        target = digest(os.path.normcase(os.path.abspath(path)))
        if len(roots) != 1 or directory is None or directory and target != directory:
            directory, name = None, "目录不一致"
        else:
            directory, name = target, Path(path).name
    elif not directory and (LOCAL.search(text) or "What's in Memory" in context or "项目" in context):
        directory, name = None, "项目待确认"
    window, reason = period(line, headings, today or date.today())
    scenes = scenes_for(text)
    if not reason and (HISTORY.search(line) or HISTORY.search(context)):
        reason = "历史或交付记录"
    if not reason and directory is None:
        reason = name
    general = bool(
        re.search(r"User preferences|全局偏好|长期偏好|General Tips", context, re.IGNORECASE)
        or re.search(
            r"我(?:一直|一般|更|比较)?(?:偏好|喜欢|习惯|希望|不希望|不喜欢)|默认|请记住|通常|prefer|always",
            line,
            re.IGNORECASE,
        )
    )
    if (
        not reason
        and (
            topic == "计划与进度"
            and not general
            or re.search(r"待办|下一步|计划在|进度为|尚未|待验证|还没", line)
        )
        and not window
    ):
        reason = "进度缺少有效期"
    if not reason and re.search(r"这次|本轮|仅此|本次|当前对话|这个对话|这段对话", text):
        reason = "仅限原场景"
    if not reason and re.search(r"只在|仅在|当.+时|如果|场景下|的时候", line) and not scenes:
        reason = "触发条件待确认"
    if not reason and "What's in Memory" in context and not general and not window:
        reason = "历史项目摘要"
    if general and not reason:
        topic = "偏好与习惯"
    status = "仅留档" if reason else "按需匹配" if scenes or not general else "可自动参考"
    return {
        "topic": topic,
        "directory": directory,
        "scope": name or "通用",
        "window": window,
        "status": status,
        "reason": reason,
        "scenes": scenes,
    }


def applies(item, here, prompt):
    if item["status"] == "仅留档" or item["directory"] and item["directory"] != here:
        return False
    return matches_scene(item["scenes"], prompt)
