"""在无网络、无主机挂载的临时容器内运行指定的 Python 测试。"""

import json
import subprocess
import uuid

IMAGE = "python:3.14-slim"
RUNNER = """
import json, pathlib, sys, unittest
files, tests = json.load(sys.stdin)
for name, source in files.items():
    p = pathlib.Path(name)
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_bytes(source.encode())
sys.path.insert(0, '/job')
suite = unittest.TestSuite()
for test in tests:
    suite.addTests(unittest.defaultTestLoader.loadTestsFromName(test[:-3].replace('/', '.')))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.testsRun == 0 or result.testsRun == len(result.skipped):
    sys.exit('未执行有效测试')
sys.exit(0 if result.wasSuccessful() else 1)
"""


def local_image(image=IMAGE):
    result = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image],
        capture_output=True,
        timeout=15,
        check=True,
    )
    return result.stdout.decode().strip()


def sandbox(name, image, script, agent=False):
    return [
        "docker",
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=96" if agent else "--pids-limit=48",
        "--memory=1g" if agent else "--memory=256m",
        "--cpus=1",
        "--user=65534:65534",
        "--log-driver=none",
        "--tmpfs=/job:rw,noexec,nosuid,size=16m,mode=1777",
        *(["--tmpfs=/tmp:rw,noexec,nosuid,size=128m,mode=1777"] if agent else []),
        "--workdir=/job",
        image,
        "python",
        "-I",
        "-B",
        "-c",
        script,
    ]


def verify(files, tests, image):
    name = "duo-" + uuid.uuid4().hex
    args = sandbox(name, image, RUNNER)
    try:
        proc = subprocess.run(
            args,
            input=json.dumps([files, tests]).encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=45,
            check=False,
        )
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10, check=False)
        raise
    output = proc.stdout[-3500:].decode("utf-8", "replace")
    if proc.returncode not in (0, 1):
        raise RuntimeError("测试环境失败 " + output[-300:])
    return proc.returncode == 0, output
