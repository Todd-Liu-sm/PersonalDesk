"""为三个既有客户端切换启动入口。保留原格式，验证语义差异，并加密备份。"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
import uuid
from pathlib import Path

import yaml
from verify import EXE, NODE, PINNED, ROOT

FILES = {
    "codex": Path.home() / ".codex/config.toml",
    "opencode": Path.home() / ".config/opencode/opencode.json",
    "dsh": Path.home() / ".dsh/profiles/desktop/cordis.patch.yml",
}
SHELL = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"


def check(test):
    if not test:
        raise ValueError("配置或校验信息变化，停止切换")


def parse(host, s):
    try:
        if host == "codex":
            data = tomllib.loads(s)
            return data, data["mcp_servers"]
        if host == "opencode":
            data = json.loads(s)
            return data, data["mcp"]
        data = yaml.load(s, Loader=yaml.BaseLoader)
        entries = [
            x["config"]
            for patch in data
            for x in patch.get("insert", [])
            if "serverName" in x.get("config", {})
        ]
        return data, {x["serverName"]: x for x in entries}
    except ValueError, yaml.YAMLError, TypeError, KeyError, AttributeError:
        raise ValueError("无法解析配置，未显示含私有数据的原文") from None


def update(host, raw, names):
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    s = raw.removeprefix(bom).decode("utf8")
    before, items = parse(host, s)
    total = 0
    for name in names:
        manifest = json.loads((ROOT / (name + ".json")).read_bytes())
        check(manifest["Tools"]["tools"] and Path(manifest["Entry"]).is_file())
        target = (ROOT / EXE).as_posix()
        check(Path(target).is_file() and "'" not in target)
        row = items[name]
        old = row["command"] if host == "opencode" else [row["command"], *row["args"]]
        new = [target, host, name]
        if old == new:
            continue
        if name in ("mysql", "memory"):
            package = (
                "@benborla29/mcp-server-mysql@latest"
                if name == "mysql"
                else "@modelcontextprotocol/server-memory"
            )
            check(old == ["npx", "-y", package])
        else:
            check(old == [NODE.as_posix(), manifest["Entry"]])

        def render(cmd):
            if host == "opencode":
                return '"command": ' + json.dumps(cmd, ensure_ascii=False, indent=2).replace(
                    "\n", "\n      "
                )
            if host == "codex":
                return (
                    "command = "
                    + json.dumps(cmd[0], ensure_ascii=False)
                    + "\nargs = "
                    + json.dumps(cmd[1:], ensure_ascii=False)
                )
            command = "npx" if cmd[0] == "npx" else "'" + cmd[0] + "'"
            args = ["-y" if a == "-y" else "'" + a + "'" for a in cmd[1:]]
            return "command: " + command + "\n      args:\n      - " + "\n      - ".join(args)

        found = list(re.finditer(re.escape(render(old)).replace("\\\n", r"\r?\n"), s))
        check(len(found) == 1)
        m = found[0]
        sep = "\r\n" if "\r\n" in m.group() else "\n"
        s = s[: m.start()] + render(new).replace("\n", sep) + s[m.end() :]
        total += 1
        if host == "opencode":
            row["command"] = new
        else:
            row.update(command=target, args=new[1:])
    after, _ = parse(host, s)
    check(before == after)
    return bom + s.encode("utf8"), total


def digest(raw):
    return hashlib.sha256(raw).hexdigest().upper()


def replace(path, data):
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    entries = json.loads((PINNED / "verified.json").read_bytes())
    names = [*entries, "memory", "mysql"]
    queue = []
    for host, path in FILES.items():
        raw = path.read_bytes()
        data, n = update(host, raw, names)
        print(host, n, "changes")
        if data != raw:
            queue.append((host, path, raw, data))
    if not queue or not args.apply:
        return
    print("verified", apply_changes(queue))


def apply_changes(queue, root=ROOT):
    """先校验加密备份，再替换已核对的配置。失败时只还原本次写入。"""
    backup = root / ("restore-" + uuid.uuid4().hex[:10])
    backup.mkdir()
    script = Path(__file__).with_name("restore.ps1").read_text("utf8")
    (backup / "restore.ps1").write_text(script, "utf8")
    records = []
    for host, path, raw, data in queue:
        dest = backup / (host + ".dpapi")
        body = """
        $ErrorActionPreference='Stop'
        Add-Type -AssemblyName System.Security
        $a=[IO.File]::ReadAllBytes($env:DUO_FROM)
        $b=[Security.Cryptography.ProtectedData]::Protect($a,$null,'CurrentUser')
        [IO.File]::WriteAllBytes($env:DUO_TO,$b)
        """
        subprocess.run(
            [str(SHELL), "-NoProfile", "-NonInteractive", "-Command", body],
            env=dict(os.environ, DUO_FROM=str(path), DUO_TO=str(dest)),
            check=True,
            capture_output=True,
            timeout=12,
        )
        records.append({"file": str(path), "key": host, "before": digest(raw), "after": digest(data)})
    (backup / "manifest.json").write_text(json.dumps(records), "utf8")

    def validate():
        subprocess.run(
            [str(SHELL), "-NoProfile", "-NonInteractive", "-File", str(backup / "restore.ps1")],
            check=True,
            timeout=15,
            capture_output=True,
            env=dict(os.environ, PSModulePath=str(SHELL.parent / "Modules")),
        )

    validate()
    done = []
    try:
        for host, path, raw, data in queue:
            check(path.read_bytes() == raw)
            replace(path, data)
            done.append((path, raw, data))
            check(data == path.read_bytes())
        validate()
    except BaseException:
        for path, raw, data in reversed(done):
            if path.read_bytes() == data:
                replace(path, raw)
        raise
    return backup


if __name__ == "__main__":
    main()
