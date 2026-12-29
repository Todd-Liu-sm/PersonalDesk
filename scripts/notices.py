"""为便携版收集 Python 运行依赖的许可和版权声明。"""

from importlib.metadata import distribution
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def notices():
    yield (ROOT / "NOTICE.md").read_text("utf8")
    yield "Python " + sys.version.split()[0] + "\n" + (Path(sys.base_prefix) / "LICENSE.txt").read_text("utf8")
    names = re.findall(r"^([a-zA-Z0-9_.-]+)==", (ROOT / "requirements.txt").read_text("utf8"), re.M)
    for name in [*names, "pyinstaller"]:
        package = distribution(name)
        yield f"\n{'=' * 60}\n{name} {package.version}  https://pypi.org/project/{name}/{package.version}/"
        texts = []
        for path in package.files or []:
            if path.name.lower().startswith(("license", "licence", "copyright", "notice", "copying", "authors")):
                texts.append(Path(path.locate()).read_text("utf8", errors="replace"))
        if name == "bagit":
            texts.append("Library of Congress · Public domain / CC0 1.0\n"
                         "https://github.com/LibraryOfCongress/bagit-python\n"
                         "https://creativecommons.org/publicdomain/zero/1.0/")
        if not texts:
            raise RuntimeError("请核实许可 " + name)
        yield "\n".join(dict.fromkeys(texts))
    yield "Electron、Chromium 及 JavaScript 代码的声明另见根目录与 resources/app/NOTICES.txt。"


if __name__ == "__main__":
    (ROOT / "THIRD_PARTY.txt").write_text("\n\n".join(notices())+"\n", "utf8", newline="\n")
