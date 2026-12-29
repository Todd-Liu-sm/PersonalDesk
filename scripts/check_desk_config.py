"""在隔离目录中验证配置追加、同名保护、加密备份和实际恢复。"""

import os
import subprocess
import tempfile
from pathlib import Path

import desk_connect
from configure import SHELL
from desk_connect import DEFAULT, install, merged, parse


def restore(backup, expect):
    result = subprocess.run(
        [SHELL, "-NoProfile", "-NonInteractive", "-File", backup / "restore.ps1", "-Apply"],
        capture_output=True,
        check=False,
        timeout=20,
        env=dict(os.environ, PSModulePath=str(SHELL.parent / "Modules")),
    )
    assert (result.returncode == 0) == expect


def verify(base):
    desk_connect.HOME = base / "桌面目录"
    hosts = DEFAULT + ["trae", "claude-code", "claude-desktop"]
    entry = base / "桌面插件.cjs"
    entry.write_text("// fixture")
    originals = {}
    for h in hosts:
        path = base / (h + ".test")
        desk_connect.HOSTS[h] = path
        data = b'{"mcpServers":{"other":{"command":"fixture"}}}\r\n'
        if h.startswith("dsh"):
            data = b"# YAML\r\n- insert: []\r\n"
        if h == "codex":
            data = b'# TOML\r\n[mcp_servers.other]\r\ncommand="fixture"\r\n'
        if h == "opencode":
            data = b'\xef\xbb\xbf{"mcp":{"other":{"command":["fixture"]}}}'
        originals[h] = data
        path.write_bytes(data)
    preview = install(hosts, entry, False)
    assert preview["changed"] == hosts
    assert all((base / (h + ".test")).read_bytes() == originals[h] for h in hosts)
    result = install(hosts, entry, True)
    backup = Path(result["backup"])
    assert backup.resolve().is_relative_to(base.resolve())
    assert len(list(backup.glob("*.dpapi"))) == len(hosts)
    assert not install(hosts, entry, False)["changed"]
    for h in hosts:
        path = desk_connect.HOSTS[h]
        current = path.read_bytes()
        assert parse(h, current)[1]
        try:
            merged(h, current, entry.with_suffix(".other"), desk_connect.HOME)
        except ValueError:
            pass
        else:
            raise AssertionError("不得覆盖同名服务")
    conflict = desk_connect.HOSTS["codex"]
    saved = conflict.read_bytes()
    conflict.write_bytes(saved + b"# external\r\n")
    restore(backup, False)
    assert conflict.read_bytes() != originals["codex"]
    for host in hosts[1:]:
        assert desk_connect.HOSTS[host].read_bytes() != originals[host]
    conflict.write_bytes(saved)
    restore(backup, True)
    assert all(desk_connect.HOSTS[h].read_bytes() == originals[h] for h in hosts)
    restore(backup, True)
    print("7 份合成配置，追加、重复安装、同名保护、DPAPI 备份、并发变更阻断、逐字节恢复和再次恢复通过")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp))
