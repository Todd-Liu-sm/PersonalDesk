"""DuoAgent 本机工作台。预览不调用模型，确认仅消费一次快照。"""

import argparse
import json
import os
import re
import secrets
import sqlite3
import sys
import subprocess
import threading
import time
import urllib.request
import webbrowser
from contextlib import closing
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import billing
import bridge
import catalog as dynamic
import control
import duo
import gateway
import quota
import skills_local
import strategy
import timeline
from workers import encode, request_body

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('DESK_TEST_DUO_PORT', '17863')) if os.getenv('PERSONAL_DESK_TEST_DATA') else 17863
ROUTES = duo.CONFIG["routes"]
# 仅使用经过检查的短文本指引，不加载机器上的任意技能、脚本或目录。
GUIDES = {
    "code": ("代码实现", "最小改动", "给出完整可用的实现和最小验证示例，说明输入边界和失败处理。"),
    "write": ("中文写作", "结构化写作", "先明确读者和目的，再直接给成稿。不得虚构日期、数字或引述。"),
    "extract": ("资料提取", "事实核对", "按结论、原文证据、待核事项整理。缺失的信息标为未知。"),
    "test": (
        "测试设计",
        "边界测试",
        "列出正常、边界、失败场景的具体输入和预期结果，优先覆盖高风险遗漏。",
    ),
    "review": ("独立审查", "风险审查", "按影响排序，每个问题给出依据、触发条件和可操作的修复建议。"),
    "reason": ("分析推理", "方案比较", "比较各方案的条件、代价和反例，给出推荐、依据和不确定项。"),
}
RULES = [
    ("review", r"审查|审阅|复核|review|找出.*问题"),
    ("test", r"测试用例|设计测试|单元测试|边界测试|test cases?|pytest"),
    ("extract", r"总结|提取|摘要|梳理|归纳|整理|概括"),
    # “编程社团”可以是文章主题。优先识别明确的写作要求。
    ("write", r"(?:写|起草|润色|改写|拟)[^。！？\n]{0,40}(?:文案|邮件|文章|稿件|宣传语|演讲稿)"),
    ("code", r"代码|函数|编程|实现|脚本|编写程序|python|javascript|sql|bug|修复|typescript|c\+\+"),
    ("reason", r"比较|推理|分析|对比|决策|权衡|评估"),
]
DEMO = "实现 Python 函数 double(n)，返回整数 n 的两倍。只交付函数。"


def check(ok, message="参数无效，请重新预览"):
    if not ok:
        raise ValueError(message)


def catalog():
    routes = {}
    for name, route in ROUTES.items():
        kind = quota.kind(route)
        try:
            if kind == "cash":
                billing.check_price(route)
            priced = True
        except ValueError:
            priced = False
        routes[name] = {
            "model": route["model"],
            "harness": route["harness"],
            "base": route["base"],
            "kind": kind,
            "night": kind != "free" or quota.night(),
            "installed": kind != "credits" or quota.binary(route["harness"]).is_file(),
            "priced": priced,
        }
    return {"routes": routes, "guides": GUIDES, "defaults": duo.CONFIG["roles"], "demo": DEMO}


def propose(form):
    """按输入的意图生成单轮任务，可选第二步独立审查。"""
    check(isinstance(form, dict) and set(form) == {"text", "role", "via", "review", "limit", "guide"})
    text, role, via = form["text"], form["role"], form["via"]
    check(isinstance(text, str) and len(text) <= 19000, "任务正文不能超过 19,000 字")
    check(type(form["limit"]) is int and 1 <= form["limit"] <= 8192, "单步上限为 1 至 8,192")
    check(type(form["review"]) is bool and type(form["guide"]) is bool)
    if role == "auto":
        role = next(
            (k for k, p in RULES if re.search(p, text[:500], re.IGNORECASE)),
            "write" if text.strip() else "code",
        )
    check(isinstance(role, str) and role in GUIDES)
    choice = None
    if via == "auto":
        # 默认只推荐已核价的 Flash。提取和写作保留 Pi，Pro 由用户自行选择。
        via = "flash" if role in ("code", "test") else "critic"
    elif via == "pool":
        choice = strategy.select(role, guided=form["guide"])
        choice["instruction"] = skills_local.guide(role, choice["variant"])
        via = choice["via"]
    elif via == "quota":
        # 只在用户另行配置服务后才推荐夜间通道。
        if ROUTES["qwen"]["base"] != "https://example.invalid/v1" and quota.night() and role in ("write", "extract"):
            via = "qwen"
        else:
            via = "doubao-cli"
    check(isinstance(via, str) and via in ROUTES)
    # 套餐和免费任务用同一来源另开上下文，不能因开启审查而增加现金请求。
    reviewer = "critic" if quota.kind(ROUTES[via]) == "cash" else via
    return dict(
        form,
        choice=choice,
        text=text.strip(),
        role=role,
        via=via,
        reviewer=reviewer,
        review=form["review"] and role != "review",
    )


def preview(form, demo=False):
    if demo:
        form = {
            "text": DEMO,
            "role": "code",
            "via": "flash",
            "limit": 512,
            "guide": False,
            "review": True,
        }
    chosen = propose(form)
    text, role, via = chosen["text"], chosen["role"], chosen["via"]
    check(text, "请先描述要完成的任务")
    choice = chosen["choice"]
    if choice:
        instruction = skills_local.guide(role, choice["variant"]) if chosen["guide"] else ""
        task = instruction + "\n" + text if instruction else text
    else:
        task = text + ("\n\n交付要求\n" + GUIDES[role][2] if chosen["guide"] else "")
    steps = [{"id": "work", "role": role, "task": task, "via": via, "limit": chosen["limit"]}]
    if chosen["review"]:
        steps.append(
            {
                "id": "check",
                "role": "review",
                "via": chosen["reviewer"],
                "needs": ["work"],
                "limit": min(1024, chosen["limit"]),
                "task": "检查上一步产出是否准确、完整、符合以下要求。未满足时列出需要修改的地方。\n"
                + task,
            }
        )
    tasks = duo.plan({"tasks": steps})
    plan = duo.describe(tasks)
    amount = 0
    for item in tasks.values():
        route = ROUTES[item["via"]]
        if quota.kind(route) != "cash":
            continue
        billing.check_price(route)
        if not demo:
            # 首步请求体已确定，审查输入含尚未生成的上游输出，按请求体积上限估算。
            size = 96000
            if not item["needs"]:
                messages = [{"role": "user", "content": duo.prompt_for(item, {})}]
                size = len(request_body(route, messages, item["limit"]))
            amount += billing.estimate_reservation(route, size, item["limit"])
    return dict(
        **plan,
        tasks=tasks,
        form=form,
        choice=choice,
        kind=quota.kind(ROUTES[via]),
        available=via != "qwen" or (quota.night() and ROUTES[via]["base"] != "https://example.invalid/v1"),
        demo=demo,
        micro=amount,
        instructions=[duo.ROLES[t["role"]] + "\n" + t["task"] for t in tasks.values()],
    )


def demo_answer(messages):
    text = str(messages)
    if "独立审查" in text:
        return (
            "PASS\n演练收到上一步的函数。示例值 3、0、-2 对应 6、0、-4。"
            if "return n * 2" in text
            else "FAIL"
        )
    return "def double(n):\n    return n * 2"


def ledger():
    with billing.transaction() as db:
        used = billing.totals(db, billing.now().date().isoformat())
        rows = db.execute("""SELECT id, started, finished, service, model, actual, harness, hit, miss,
                             output, held, expected_nano FROM calls ORDER BY id DESC LIMIT 100""")
        return dict(
            **used,
            day=billing.DAY,
            month=billing.MONTH,
            rows=[dict(r) for r in rows],
            quota=quota.recent(db),
        )


class Desk:
    def __init__(self, db):
        self.lock = threading.Lock()
        self.pending = {}
        self.active = None
        self.db = db
        db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            # 工作台进程异常退出后只能查单，不能猜测上游是否扣费。
            for key, raw in conn.execute(
                "SELECT id,data FROM runs WHERE json_extract(data,'$.state')='running'"
            ).fetchall():
                job = json.loads(raw)
                job.update(state="interrupted", error="上次服务中断，请先核对用量。未自动重发。")
                for row in job["results"].values():
                    if row["status"] in ("running", "waiting"):
                        row["status"] = "interrupted"
                conn.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(job), key))

    def save(self, job):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO runs VALUES (?,?)",
                (job["id"], json.dumps(job, ensure_ascii=False)),
            )

    def get(self, key):
        check(isinstance(key, str))
        with closing(sqlite3.connect(self.db)) as conn:
            row = conn.execute("SELECT data FROM runs WHERE id=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def history(self):
        with closing(sqlite3.connect(self.db)) as conn:
            rows = conn.execute("""SELECT id,json_extract(data,'$.started'),json_extract(data,'$.state'),
                        json_extract(data,'$.demo'),substr(json_extract(data,'$.form.text'),1,80),
                        json_extract(data,'$.plan[0].role') FROM runs ORDER BY json_extract(data,'$.started') DESC LIMIT 100""")
            return [
                {"id": k, "started": t, "state": s, "demo": bool(d), "text": v, "role": r}
                for k, t, s, d, v, r in rows
            ]

    def prepare(self, form, demo=False):
        data = preview(form, demo)
        key, now = secrets.token_hex(16), time.monotonic()
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
            check(len(self.pending) < 100, "预览过多，请稍后重试")
            self.pending[key] = (now + 300, data)
        return dict(id=key, **{k: v for k, v in data.items() if k != "tasks"})

    def start(self, key, form, demo=False):
        check(isinstance(key, str))
        with self.lock:
            old = self.get(key)
            if old:
                check(old["demo"] == demo and old["form"] == form)
                return {"id": key}
            check(not self.active, "有任务正在执行，请在任务记录中查看")
            expiry, data = self.pending.get(key, (0, None))
            check(expiry > time.monotonic(), "预览已过期，请重新预览")
            check(data["demo"] == demo and data["form"] == form, "内容已变更，请重新预览")
            if not demo:
                for task in data["tasks"].values():
                    quota.preflight(ROUTES[task["via"]])
            self.pending.pop(key)
            tasks = data.pop("tasks")
            job = dict(
                **data,
                id=key,
                state="running",
                started=billing.now().isoformat(),
                results={name: {"status": "waiting"} for name in tasks},
            )
            self.save(job)
            self.active = key
            threading.Thread(target=self.run, args=(job, tasks), daemon=False).start()
            return {"id": key}

    def run(self, job, tasks):
        timeline.emit(
            "desk",
            job["id"],
            "演练" if job["demo"] else "派单",
            " · ".join(t["via"] for t in tasks.values()),
        )

        def progress(name, result):
            timeline.emit("desk", job["id"], name + " · " + result["status"], tasks[name]["via"])
            job["results"][name] = result
            self.save(job)

        try:
            report = duo.execute(
                tasks,
                {t["via"] for t in tasks.values()},
                job["max_requests"],
                job["max_output"],
                1,
                demo_answer if job["demo"] else None,
                progress=progress,
            )
            state = (
                "ok"
                if report["accepted"]
                else (
                    "rejected"
                    if any(r["status"] == "rejected" for r in report["results"].values())
                    else "error"
                )
            )
            job.update(state=state, results=report["results"], requests=report["requests"])
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
            IndexError,
            sqlite3.Error,
        ) as exc:
            reason = (
                str(exc) if type(exc) is ValueError else "运行异常，请检查本机配置和用量，未自动重试"
            )
            job.update(state="error", error=reason)
            for row in job["results"].values():
                if row["status"] in ("running", "waiting"):
                    row["status"] = "blocked"
        finally:
            with self.lock:
                try:
                    job["finished"] = billing.now().isoformat()
                    timeline.emit("desk", job["id"], "结束", job["state"])
                    self.save(job)
                finally:
                    self.active = None

    def handle(self, path, body):
        check(isinstance(body, dict))
        if path == "/api/control":
            return control.info()
        if path == "/api/preferences":
            return control.change(body)
        if path == "/api/memory":
            return control.memory()
        if path == "/api/services":
            return control.services()
        if path == "/api/idle":
            return control.idle(body)
        if path == "/api/library":
            link = Path(sys.executable) if getattr(sys, "frozen", False) else control.BASE / "Cangye.lnk"
            check(os.name == "nt" and link.is_file(), "未找到本机藏页入口")
            os.startfile(link)
            return {"ok": True}
        if path == "/api/home":
            if self.active is None:
                dynamic.sync(duo.CONFIG, gateway, quota)
            return dict(
                **catalog(),
                history=self.history(),
                budget=ledger(),
                gateway=gateway.status(),
                pack=strategy.pack_status(),
            )
        if path == "/api/gateway":
            return gateway.status(body.get("refresh") is True)
        if path == "/api/key":
            model = body.get("model")
            check(
                model in gateway.status()["models"] and body.get("confirmed") is True,
                "请核对模型与网关状态",
            )
            try:
                return gateway.issue([model], "1h")
            except subprocess.SubprocessError:
                raise ValueError("生成临时密钥失败") from None
        if path == "/api/suggest":
            return propose(body)
        if path == "/api/preview":
            return self.prepare(body)
        if path == "/api/demo":
            item = self.prepare(None, True)
            return self.start(item["id"], item["form"], True)
        if path == "/api/start":
            check(
                set(body) == {"id", "form", "confirmed"} and body["confirmed"] is True,
                "请确认费用和外发内容",
            )
            return self.start(body["id"], body["form"])
        if path == "/api/job":
            result = self.get(body.get("id"))
            check(result, "未找到这张任务单")
            return result
        raise ValueError("未知操作")


ASSETS = {
    "/": ("index.html", "text/html"),
    "/desk.css": ("desk.css", "text/css"),
    "/desk.js": ("desk.js", "text/javascript"),
    "/control.js": ("control.js", "text/javascript"),
    "/control.css": ("control.css", "text/css"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; "
            "object-src 'none'; base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send_error(403)
        if self.path == "/health":
            return self.send(b"duoagent-desk-v1", "text/plain")
        if self.path == "/v1/models" and self.internal():
            rows = [{"id": k, "object": "model", "owned_by": "duoagent"} for k in gateway.LOCAL]
            return self.send(encode({"object": "list", "data": rows}))
        if self.path not in ASSETS:
            return self.send_error(404)
        name, mime = ASSETS[self.path]
        data = (ROOT / "ui" / name).read_bytes()
        if self.path == "/":
            data = data.replace(b"__SESSION__", self.server.token.encode())
        self.send(data, mime)

    def internal(self):
        return (
            bool(self.server.bridge_secret)
            and self.headers.get("Host") == self.server.host
            and not self.headers.get("Origin")
            and not self.headers.get("Transfer-Encoding")
            and secrets.compare_digest(
                self.headers.get("Authorization", "").encode(),
                ("Bearer " + self.server.bridge_secret).encode(),
            )
        )

    def upstream(self, raw):
        if not self.internal() or self.headers.get_content_type() != "application/json":
            return self.send(encode({"error": {"message": "Unauthorized"}}), status=401)
        if not self.server.bridge_lock.acquire(blocking=False):
            return self.send(encode({"error": {"message": "本机模型正在执行"}}), status=409)
        try:
            body = json.loads(raw)
            data, mime = bridge.response(body, bridge.answer(body))
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            OSError,
            RuntimeError,
            sqlite3.Error,
            subprocess.SubprocessError,
            IndexError,
        ):
            return self.send(
                encode({"error": {"message": "本机模型未完成，请检查输入、时段与用量"}}), status=400
            )
        finally:
            self.server.bridge_lock.release()
        self.send(data, mime)

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,6}", length) or not 0 < int(length) <= 150000:
            return self.send(encode({"error": "正文长度无效"}), status=413)
        # 在 Windows 关闭套接字前读完有限长度的请求，确保拒绝原因送达。
        raw = self.rfile.read(int(length))
        if self.path == "/v1/chat/completions":
            return self.upstream(raw)
        if (
            self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("X-Duo") != self.server.token
            or self.headers.get_content_type() != "application/json"
            or self.headers.get("Transfer-Encoding")
        ):
            return self.send(encode({"error": "请刷新工作台后再试"}), status=403)
        try:
            body = json.loads(raw.decode("utf-8"))
            # 排除不能写入 UTF-8 历史记录的孤立代理码点。
            encode(body)
            if self.path == "/api/wake":
                self.server.wake()
                return self.send(encode({"ok": True}))
            if self.path in ("/api/key", "/api/suggest", "/api/start", "/api/preview", "/api/gateway"):
                self.server.keep_until = max(
                    self.server.keep_until,
                    time.monotonic() + (3700 if self.path == "/api/key" else 600),
                )
                if self.path == "/api/start" and self.server.managed:
                    self.server.wake()
            data = encode(self.server.desk.handle(self.path, body))
        except TypeError, KeyError, UnicodeError, json.JSONDecodeError, RecursionError:
            return self.send(encode({"error": "请求格式无效"}), status=400)
        except ValueError as exc:
            return self.send(encode({"error": str(exc)}), status=400)
        except sqlite3.Error, OSError:
            return self.send(encode({"error": "本地存储不可用，请检查任务记录和账本"}), status=503)
        self.send(data)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, port, db):
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.token = secrets.token_hex(24)
        self.bridge_secret = ""
        self.bridge_lock = threading.Lock()
        self.desk = Desk(db)
        self.managed = False
        self.keep_until = 0
        self.lifecycle = threading.Lock()

    def wake(self):
        if not self.managed:
            return
        with self.lifecycle:
            self.keep_until = max(self.keep_until, time.monotonic() + 600)
            if gateway._process is None or gateway._process.poll() is not None:
                try:
                    self.bridge_secret = gateway.start()
                    gateway.status(True)
                except OSError, ValueError, subprocess.SubprocessError:
                    return

    def service_actions(self):
        if not self.managed or not self.keep_until or time.monotonic() < self.keep_until:
            return
        with self.lifecycle:
            if time.monotonic() < self.keep_until or self.desk.active or self.bridge_lock.locked():
                return
            self.keep_until = time.monotonic() + 120
            try:
                with billing.transaction() as db:
                    quota.create_log(db)
                    if db.execute(
                        "SELECT 1 FROM quota_runs WHERE harness='magpie' AND state='started' AND started>=?",
                        ((billing.now() - timedelta(minutes=10)).isoformat(),),
                    ).fetchone():
                        return
                gateway.stop()
                self.bridge_secret = ""
                self.keep_until = 0
            except OSError, sqlite3.Error, subprocess.SubprocessError:
                return

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10)
        return sock, addr


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = Server(PORT, billing.DB.with_name("workbench.sqlite3"))
    except OSError:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), billing.NoRedirect)
        with opener.open(url + "health", timeout=3) as resp:
            if resp.read(32) != b"duoagent-desk-v1":
                raise RuntimeError("端口已被其他应用占用") from None
        server = None
    if server:
        # 便携版不自动唤起用户另装的本地网关。
        server.managed = not getattr(sys, "frozen", False) and not os.getenv("PERSONAL_DESK_TEST_DATA")
    if not args.no_browser:
        if os.name == "nt":
            os.startfile(url + "#control")
        else:
            webbrowser.open(url + "#control")
    if server:
        with server:
            server.serve_forever()


if __name__ == "__main__":
    main()
