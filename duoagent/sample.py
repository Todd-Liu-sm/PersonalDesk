"""合成数据验收。默认走本地回放，显式指定才使用 DeepSeek。"""

import sys

from providers import CONFIG, authorize
from workers import run


def sample(live=False):
    answer = ""
    for name in ("flash", "critic"):
        route = CONFIG["routes"][name]
        if live:
            route = authorize(route)
            if route["base"] != "https://api.deepseek.com/v1" or route["model"] != "deepseek-v4-flash":
                raise ValueError("样例仅允许 DeepSeek Flash")
        if name == "flash":
            prompt = "请只输出一个 Python 函数 double(n)，返回整数 n 的两倍，禁止 Markdown。"
            mock = lambda m: "def double(n):\n    return n * 2" if "double(n)" in str(m) else "失败"
        else:
            prompt = "审查此函数对负整数、零和正整数能否返回两倍。只回答 PASS 或 FAIL。\n" + answer
            mock = lambda m: "PASS" if "return n * 2" in str(m) else "FAIL"
        stats = {}
        try:
            answer = run(route, prompt, 512, stats, None if live else mock)
            print(name, answer[:200])
        finally:
            print("上游请求", stats.get("requests", 0), stats.get("usage", {}))
    if answer.strip() != "PASS":
        raise RuntimeError("复核未通过")


if __name__ == "__main__":
    sample(sys.argv[1:] == ["--live-synthetic"])
