"""按需读取当前会话的私有工作集。仅传回固定标签和匿名汇总。"""

import json
import os
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path

# 命令行仅在采样进程内匹配角色，不写入 stdout。进程 ID 复用时按创建时间剔除。
_PROBE = r"""
$ErrorActionPreference = 'Stop'
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
$rows = Get-CimInstance Win32_Process -Filter "SessionId=$session" -Property ProcessId,ParentProcessId,Name,CommandLine,CreationDate
$mem = @{}
Get-CimInstance Win32_PerfRawData_PerfProc_Process -Property IDProcess,WorkingSetPrivate,PrivateBytes,ElapsedTime |
    ForEach-Object { $mem[[int]$_.IDProcess] = $_ }
$rows | ForEach-Object {
    $id = [int]$_.ProcessId
    $p = $mem[$id]
    if ($id -ne $PID -and $p -and $_.CreationDate -and
        [math]::Abs([long]$p.ElapsedTime - $_.CreationDate.ToFileTimeUtc()) -lt 10000) {
        $n = $_.Name.ToLowerInvariant()
        if ($n -eq 'electron.exe' -and $_.CommandLine -match '[/\\]DSH[/\\]apps[/\\]desktop') { $n = 'dsh.exe' }
        $tag = switch -Regex ($_.CommandLine) {
            '--type=renderer\b' {'render';break}
            '--type=gpu-process\b' {'gpu';break}
            '--type=utility\b' {'utility';break}
            'duo-mcp\.exe' {'proxy';break}
            '\bapp-server\b' {'server';break}
            'npx-cli\.js' {'launcher';break}
            '(?:^|[/\\\s])duoagent[/\\](?:desk|auto|team|watch|trials)\.py' {'desk';break}
            'Cangye-Migration|cabinet\.(?:mcp|connector)|[/\\]collection_mcp\.py' {'cangye';break}
            '[/\\]node_modules[/\\].*(?:server-memory|server-sequential-thinking|mcp|playwright)' {'mcp';break}
            default {'other'}
        }
        if ($n -eq 'chatgpt.exe' -and $tag -eq 'other' -and $_.CommandLine -notmatch '--type=') { $tag='shell' }
        if ($n -notmatch '^(?:chatgpt|codex|duo-mcp|doubao|qwenworkcn|opencode(?:-desktop|-cli)?|electron|dsh|msedge|qq|magpie(?:-bun)?|pythonw?|node|cmd|conhost|node_repl|docker desktop)\.exe$') { $n = 'host' }
        [pscustomobject]@{id=$id; parent=[int]$_.ParentProcessId; born=$_.CreationDate.Ticks
          app=$n; tag=$tag; ws=[long]$p.WorkingSetPrivate; commit=[long]$p.PrivateBytes}
    }
} | ConvertTo-Json -Compress
"""

_NAMES = {
    "chatgpt.exe": "ChatGPT / Codex",
    "codex.exe": "ChatGPT / Codex",
    "doubao.exe": "豆包",
    "qwenworkcn.exe": "千问办公",
    "opencode.exe": "OpenCode",
    "opencode-desktop.exe": "OpenCode",
    "opencode-cli.exe": "OpenCode",
    "msedge.exe": "Edge",
    "qq.exe": "QQ",
    "docker desktop.exe": "Docker Desktop",
    "dsh.exe": "DSH",
    "electron.exe": "其他 Electron",
}
_ROLES = {
    "render": "渲染",
    "shell": "主程序",
    "gpu": "GPU",
    "utility": "辅助",
    "server": "调度",
    "launcher": "npx",
    "mcp": "MCP",
    "proxy": "按需入口",
}
_MIB = 1024 * 1024


def _owner(row, table):
    """沿真实父链回溯。应用到达根节点后停止，避免把启动者计入两次。"""
    seen = set()
    mcp = False
    gateway = False
    while row and row["id"] not in seen:
        seen.add(row["id"])
        app = row["app"]
        if app == "host":
            break
        if app in _NAMES:
            return _NAMES[app]
        if app in ("python.exe", "pythonw.exe"):
            if row["tag"] == "desk":
                return "DuoAgent"
            if row["tag"] == "cangye":
                return "藏页"
        gateway |= app in ("magpie.exe", "magpie-bun.exe")
        mcp |= app == "duo-mcp.exe"
        mcp |= app == "node.exe" and row["tag"] in ("mcp", "launcher")
        parent = table.get(row["parent"])
        if not parent or parent["born"] > row["born"]:
            break
        row = parent
    if mcp:
        return "MCP · 未定位宿主"
    if gateway:
        return "喜鹊网关"
    return None


def summarize(processes):
    table = {r["id"]: r for r in processes}
    groups = defaultdict(list)
    for r in table.values():
        if name := _owner(r, table):
            groups[name].append(r)
    rows = []
    for name, items in groups.items():
        numbers = []
        for role, label in _ROLES.items():
            matches = [r for r in items if r["tag"] == role]
            if matches:
                mb = sum(r["ws"] for r in matches) / _MIB
                committed = sum(r["commit"] for r in matches) / _MIB
                numbers.append(f"{label} {len(matches)} 个 · {mb:.1f} MiB（提交 {committed:.1f}）")
        rows.append(
            {
                "name": name,
                "count": len(items),
                "mb": round(sum(r["ws"] for r in items) / _MIB, 1),
                "commit": round(sum(r["commit"] for r in items) / _MIB, 1),
                "detail": " / ".join(numbers) or "应用及辅助进程",
            }
        )
    return sorted(rows, key=lambda row: row["mb"], reverse=True)


def sample():
    """手动采样一次。查询异常明确报错，禁止用空结果冒充零占用。"""
    if os.name != "nt":
        raise ValueError("私有工作集采样仅支持 Windows")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _PROBE],
            timeout=20,
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={**os.environ, "PSModulePath": str(shell.parent / "Modules")},
        )
        rows = summarize(json.loads(result.stdout))
    except OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError:
        raise ValueError("未能取得 Windows 内存计数器，请稍后重试") from None
    if not rows:
        raise ValueError("本次未取得相关进程的私有工作集")
    return {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "rows": rows}


if __name__ == "__main__":
    print(json.dumps(sample(), ensure_ascii=False, indent=2))
