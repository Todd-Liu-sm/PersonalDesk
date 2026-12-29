"""连接桌面任务库。仅修改独立 personal_desk 项，原配置 DPAPI 加密备份。"""

import argparse
import copy
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "duoagent/mcp_idle"))
import yaml
from configure import FILES, NODE, apply_changes, check, replace

USER = Path.home()
HOME = Path(os.environ["LOCALAPPDATA"]) / "PersonalDesk"
HOSTS = dict(FILES)
HOSTS.update(
    {
        "dsh-local": Path(os.getenv("DESK_DSH_HOME") or USER / ".dsh-local") / "profiles/desktop/cordis.patch.yml",
        "claude-code": USER / ".claude.json",
        "claude-desktop": Path(os.environ["APPDATA"]) / "Claude/claude_desktop_config.json",
        "trae": Path(os.environ["APPDATA"]) / "Trae CN/User/mcp.json",
    }
)
NAME = "personal_desk"
PLUGIN = "personal-desk-tasks"
DEFAULT = ["codex", "opencode", "dsh", "dsh-local"]


def spec(host, entry, home):
    if getattr(sys, "frozen", False):
        return {"command": Path(sys.executable).as_posix(), "args": ["--desk-mcp", host]}
    return {
        "command": NODE.as_posix(),
        "args": ["--no-warnings", entry.as_posix(), host, home.as_posix()],
    }


def yaml_item(config):
    return {
        "insert": [
            {
                "id": PLUGIN,
                "name": "@deepseek-ai/dsh-mcp-client",
                "config": dict(serverName=NAME, transport="stdio", **config),
            }
        ]
    }


def parse(host, data):
    text = data.decode("utf-8-sig")
    if host == "codex":
        obj = tomllib.loads(text)
        return obj, obj.get("mcp_servers", {}).get(NAME)
    if host.startswith("dsh"):
        obj = yaml.safe_load(text)
        check(isinstance(obj, list))
        matches = [
            e
            for patch in obj
            for e in patch.get("insert", [])
            if e.get("id") == PLUGIN or (e.get("config") or {}).get("serverName") == NAME
        ]
        check(len(matches) <= 1)
        if not matches:
            return obj, None
        row = matches[0]
        check(row.get("id") == PLUGIN and row["name"] == "@deepseek-ai/dsh-mcp-client")
        return obj, row["config"]
    obj = json.loads(text)
    return obj, obj.get("mcp" if host == "opencode" else "mcpServers", {}).get(NAME)


def merged(host, raw, entry, home):
    obj, found = parse(host, raw)
    cfg = spec(host, entry, home)
    wanted = copy.deepcopy(obj)
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    text = raw.decode("utf-8-sig")
    if host == "codex":
        row = dict(startup_timeout_sec=30, **cfg)
        wanted.setdefault("mcp_servers", {})[NAME] = row
        text += f"\n[mcp_servers.{NAME}]\nstartup_timeout_sec = 30\ncommand = {dump(cfg['command'])}\nargs = {dump(cfg['args'])}\n"
    elif host.startswith("dsh"):
        change = yaml_item(cfg)
        row = change["insert"][0]["config"]
        wanted.append(change)
        text += "\n- " + dump(change) + "\n"
    else:
        row = (
            {"type": "local", "command": [cfg["command"], *cfg["args"]], "enabled": True}
            if host == "opencode"
            else cfg
        )
        wanted.setdefault("mcp" if host == "opencode" else "mcpServers", {})[NAME] = row
        text = json.dumps(wanted, ensure_ascii=False, indent=2) + "\n"
    if found is not None:
        check(found == row)
        return raw
    out = text.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
    actual, added = parse(host, out)
    check(actual == wanted and added == row)
    return out


def install(hosts, entry, apply):
    check(entry.is_file() and (getattr(sys, "frozen", False) or NODE.is_file()))
    queue = []
    for host in hosts:
        path = HOSTS[host]
        before = path.read_bytes()
        after = merged(host, before, entry, HOME)
        if before != after:
            queue.append((host, path, before, after))
    report = {"hosts": hosts, "changed": [h for h, *_ in queue], "applied": False}
    if apply:
        HOME.mkdir(exist_ok=True)
        if queue:
            report["backup"] = str(apply_changes(queue, HOME))
        dest = HOME / "connections.json"
        current = json.loads(dest.read_bytes()) if dest.exists() else {}
        report["hosts"] = sorted(set(current.get("hosts", [])) | set(hosts))
        for host in hosts:
            check(merged(host, HOSTS[host].read_bytes(), entry, HOME) == HOSTS[host].read_bytes())
        replace(
            dest,
            json.dumps({"hosts": report["hosts"], "entry": str(entry)}, ensure_ascii=False).encode(),
        )
        report["applied"] = True
    return report


def inventory(entry):
    """按宿主核对现有连接。只向界面返回服务名、来源和状态。"""
    from connect_companions import services

    names, checked, drift, unreadable = {}, [], [], []
    try:
        names = services()
    except OSError, ValueError, AttributeError:
        pass
    for host, path in HOSTS.items():
        if not path.is_file():
            continue
        try:
            raw = path.read_bytes()
            _, found = parse(host, raw)
            if found is not None:
                try:
                    check(merged(host, raw, entry, HOME) == raw and entry.is_file())
                    checked.append(host)
                except ValueError, KeyError, TypeError:
                    drift.append(host)
        except OSError, ValueError, KeyError, AttributeError, TypeError, yaml.YAMLError:
            unreadable.append(host)
    clean = {k: v for k, v in names.items() if re.fullmatch(r"[\w.-]{1,100}", k)}
    return {"mcp": clean, "registered": checked, "drift": drift, "unreadable": unreadable}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--hosts", nargs="+", choices=HOSTS, default=DEFAULT)
    parser.add_argument("--check-build", action="store_true")
    parser.add_argument("--inventory", action="store_true")
    args = parser.parse_args()
    check(not args.apply or not (args.check_build or args.inventory))
    entry = (Path(sys.executable).parents[1] / "app/desk-mcp.cjs" if getattr(sys, "frozen", False)
             else ROOT / "client/desk/dist/desk-mcp.cjs")
    try:
        result = (
            inventory(entry)
            if args.inventory
            else install(list(dict.fromkeys(args.hosts)), entry, args.apply)
        )
        print(json.dumps(result, ensure_ascii=False))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
        yaml.YAMLError,
    ) as e:
        print("未能核对配置或同名服务，请检查依赖和现有连接", type(e).__name__, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
