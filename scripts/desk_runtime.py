"""在同一便携目录中复用藏页附带的 Python 和桌面端的 Node 运行时。"""

import base64
import ipaddress
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def ephemeral_tls(address):
    """为本次配对生成独立的 HTTPS 证书，仅经父子进程间的管道返回。"""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    ip = ipaddress.IPv4Address(address)
    if not any(ip in ipaddress.ip_network(n) for n in ("192.168.0.0/16", "172.16.0.0/12", "10.0.0.0/8")):
        raise ValueError("仅支持私有 IPv4 地址")
    now = datetime.now(timezone.utc)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PersonalDesk")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=8, minutes=5))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    return {
        "der": base64.urlsafe_b64encode(cert.public_bytes(serialization.Encoding.DER)).decode().rstrip("="),
        "cert": cert.public_bytes(serialization.Encoding.PEM).decode(),
        "key": key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode(),
    }


def run():
    root = Path(__file__).resolve().parents[1]
    if not getattr(sys, "frozen", False):
        for folder in (root / "duoagent", root / "scripts"):
            sys.path.insert(0, str(folder))
    option = sys.argv.pop(1)
    if option == "--desk-tls" and len(sys.argv) == 2:
        print(json.dumps(ephemeral_tls(sys.argv[1])))
    elif option == "--desk-mcp" and len(sys.argv) == 2 and getattr(sys, "frozen", False):
        from desk_connect import HOSTS
        if sys.argv[1] not in HOSTS:
            raise SystemExit(2)
        resources = Path(sys.executable).parents[1]
        env = dict(os.environ, ELECTRON_RUN_AS_NODE="1", NODE_NO_WARNINGS="1")
        for var in ("NODE_OPTIONS", "NODE_PATH", "PERSONAL_DESK_TEST_DATA"):
            env.pop(var, None)
        # Windows 无控制台进程不会自动继承 MCP 的三条管道。让 Popen 显式复制句柄。
        raise SystemExit(subprocess.call(
            [resources.parent / "PersonalDesk.exe", resources / "app/desk-mcp.cjs", sys.argv[1]],
            env=env, creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr,
        ))
    elif option == "--desk-connect":
        import desk_connect
        sys.stdout.reconfigure(encoding="utf8")
        desk_connect.main()
    elif option == "--desk-agents":
        import desk
        desk.main()
    else:
        raise SystemExit(2)
