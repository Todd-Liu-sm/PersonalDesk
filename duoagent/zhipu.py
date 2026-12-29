"""智谱标准 API。密码通过管道交给 Windows DPAPI，限制为当前系统用户。"""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

HOME = Path.home() / ".duoagent"
FILE = HOME / "bigmodel.local.json"
BASE = "https://open.bigmodel.cn/api/paas/v4"
FREE = "glm-4.7-flash"
PACK = "glm-5.3-flash"
MAX_RISK = 200_000


def available(db, profile, now):
    """按用户录入的下界扣除本机使用及未决预占。到期日当天即停。"""
    db.execute("""CREATE TABLE IF NOT EXISTS pack_holds(
        ticket INTEGER PRIMARY KEY, tokens INTEGER NOT NULL, started TEXT NOT NULL)""")
    if not (
        re.search(r"(?i)\bGLM-5\.3-Flash(?![a-z0-9_-])", profile.get("model", "").replace("万", " "))
        and type(profile.get("tokens")) is int
        and (now.date().isoformat() < profile.get("expiry", ""))
    ):
        return 0
    used = db.execute("SELECT coalesce(sum(tokens),0) FROM pack_holds").fetchone()[0]
    return max(0, profile["tokens"] - used)


def reserve(route, size, limit):
    import billing

    if not (
        route.get("base") == BASE
        and route.get("model") == PACK
        and type(limit) is int
        and 1 <= limit <= 8192
        and 0 < size <= 96000
    ):
        raise ValueError("智谱体验包模型或上限不匹配")
    # 输入字节数加余量，单价按未命中价格算，不假设平台一定抵扣。
    tokens = size + 1024 + limit
    amount = ((size + 1024) * 8 + limit * 28 + 9) // 10
    with billing.transaction() as db:
        now = billing.now()
        day = now.date().isoformat()
        if db.execute("SELECT 1 FROM audit_lock").fetchone():
            raise ValueError("正在核账，暂不发起体验包请求")
        if available(db, read(), now) < tokens:
            raise ValueError("体验包不匹配、已到期或可用 token 不足")
        held = db.execute(
            "SELECT coalesce(sum(held),0) FROM calls WHERE service=? AND (finished IS NULL OR finished>=?)",
            (BASE, day),
        ).fetchone()[0]
        totals = billing.totals(db, day)
        if (
            held + amount > MAX_RISK
            or totals["day_micro"] + amount > billing.DAY
            or totals["month_micro"] + amount > billing.MONTH
        ):
            raise ValueError("超出智谱或总预算上界，未发送")
        ticket = db.execute(
            """INSERT INTO calls(started,service,model,harness,reserved,held)
             VALUES(?,?,?,?,?,?)""",
            (now.isoformat(), BASE, PACK, route["harness"], amount, amount),
        ).lastrowid
        db.execute("INSERT INTO pack_holds VALUES(?,?,?)", (ticket, tokens, now.isoformat()))
        return ticket


def settle(ticket, result, limit):
    import billing

    usage = result.get("usage") or {}
    inp, out, total = (usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
    if not (
        all(type(n) is int and n >= 0 for n in (inp, out, total))
        and inp > 0
        and total == inp + out
        and out <= limit
    ):
        raise ValueError("智谱用量未确认，保留预占")
    nano = inp * 800 + out * 2800
    amount = (nano + 999) // 1000
    with billing.transaction() as db:
        row = db.execute(
            "SELECT reserved FROM calls WHERE id=? AND service=? AND finished IS NULL", (ticket, BASE)
        ).fetchone()
        if not row:
            raise ValueError("无智谱预占或重复核销")
        db.execute("UPDATE pack_holds SET tokens=? WHERE ticket=?", (total, ticket))
        db.execute(
            """UPDATE calls SET finished=?,actual=?,request_id=?,hit=0,miss=?,output=?,held=?,expected_nano=? WHERE id=?""",
            (
                billing.now().isoformat(),
                result.get("model"),
                result.get("id"),
                inp,
                out,
                amount,
                nano,
                ticket,
            ),
        )
    if amount > row["reserved"]:
        raise ValueError("智谱用量超出预估，已记录")


def protect(value, decrypt=False):
    shell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    action = (
        "$s=ConvertTo-SecureString $v; [Console]::Write([Net.NetworkCredential]::new('',$s).Password)"
        if decrypt
        else "$s=ConvertTo-SecureString -String $v -AsPlainText -Force; [Console]::Write((ConvertFrom-SecureString $s))"
    )
    proc = subprocess.run(
        [
            str(shell),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "$ErrorActionPreference='Stop';$v=[Console]::In.ReadToEnd();" + action,
        ],
        input=value.encode("ascii"),
        capture_output=True,
        check=False,
        timeout=15,
        env={**os.environ, "PSModulePath": str(shell.parent / "Modules")},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode or not proc.stdout:
        raise ValueError("Windows 凭据保护不可用")
    return proc.stdout.decode("ascii")


def read():
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.is_file() else {}


def key():
    value = read().get("protected")
    return protect(value, True) if value else os.getenv("ZHIPU_API_KEY")


def save(secret, model, tokens, expiry):
    from datetime import date

    if not re.fullmatch(r"[A-Za-z0-9._~-]{16,512}", secret):
        raise ValueError("请只粘贴完整的模型标准 API Key，不含空格或 Bearer。")
    if expiry:
        try:
            date.fromisoformat(expiry)
        except ValueError:
            raise ValueError("到期日请填 YYYY-MM-DD，也可以留空。") from None
    if tokens and not re.fullmatch(r"[0-9]{1,13}", tokens):
        raise ValueError("剩余 token 请填整数，也可以留空。")
    if len(model) > 100 or secret in model:
        raise ValueError("请检查资源包名称。")
    sealed = protect(secret)
    if protect(sealed, True) != secret:
        raise ValueError("加密自检未通过，未保存。")
    config = {
        "protected": sealed,
        "model": model,
        "tokens": int(tokens) if tokens else None,
        "expiry": expiry,
    }
    HOME.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=HOME, delete=False, mode="w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False)
    Path(f.name).replace(FILE)


def popup():
    import tkinter as tk
    import webbrowser
    from tkinter import ttk

    win = tk.Tk()
    win.title("DuoAgent  ·  智谱开放平台")
    win.attributes("-topmost", True)
    pane = ttk.Frame(win, padding=22)
    pane.pack(fill="both", expand=True)
    ttk.Label(pane, text="连接智谱标准 API", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
    ttk.Label(
        pane,
        text="密钥仅用于 open.bigmodel.cn，由当前 Windows 用户加密保存。\n填入有效的 GLM-5.3-Flash 体验包后可自动派单。抵扣失败可能扣现金。\n本机按原价每日最多预占 ¥0.20。仅用免费模型时请留空资源包信息。",
    ).pack(anchor="w", pady=10)
    fields = []
    previous = read()
    for i, label in enumerate(
        (
            "模型标准 API Key  ·  非 Coding Plan",
            "资源包名称或适用模型",
            "初次登记时剩余 token  ·  本机将再减去历史用量",
            "到期日期  ·  YYYY-MM-DD",
        )
    ):
        ttk.Label(pane, text=label).pack(anchor="w")
        field = ttk.Entry(pane, width=62, show="*" if not i else "", exportselection=False)
        field.pack(fill="x", pady=(3, 9))
        fields.append(field)
        if i and previous.get(("", "model", "tokens", "expiry")[i]):
            field.insert(0, str(previous[("", "model", "tokens", "expiry")[i]]))
    note = ttk.Label(
        pane, text="已有配置时保存会替换本机密钥。" if FILE.exists() else "密钥无需发送到聊天。"
    )
    note.pack(anchor="w", pady=6)

    def submit():
        try:
            save(*(f.get().strip() for f in fields))
        except ValueError as exc:
            note.configure(text=str(exc) if type(exc) is ValueError else "输入格式有误。")
            return
        except OSError, subprocess.SubprocessError:
            note.configure(text="保存失败，请检查本机配置。")
            return
        win.destroy()

    buttons = ttk.Frame(pane)
    buttons.pack(fill="x")

    def browser():
        win.attributes("-topmost", False)
        webbrowser.open("https://bigmodel.cn/usercenter/proj-mgmt/apikeys")

    ttk.Button(buttons, text="打开官方密钥页", command=browser).pack(side="left")
    ttk.Button(buttons, text="加密保存", command=submit).pack(side="right")
    ttk.Button(buttons, text="暂不设置", command=win.destroy).pack(side="right", padx=8)
    win.update_idletasks()
    win.geometry(
        f"+{max(0, (win.winfo_screenwidth() - win.winfo_width()) // 2)}+{max(0, (win.winfo_screenheight() - win.winfo_height()) // 2)}"
    )
    fields[0].focus_set()
    win.after(1800, lambda: win.attributes("-topmost", False))
    win.mainloop()


if __name__ == "__main__":
    popup()
