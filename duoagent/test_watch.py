"""验证订阅分流、价格梯度与搜索结果。"""

import json
import unittest

import watch


class Monitor(unittest.TestCase):
    def test_offers_ignore_scripts(self):
        html = "<script>random()</script><main>标准模式" + "会员积分与使用条件" * 25 + "</main>"
        rows = watch.parse("offer_qwen_standard", html)
        self.assertNotIn("random", rows["terms"])
        self.assertEqual(rows, watch.parse("offer_qwen_standard", html.replace("random", "other")))
        with self.assertRaises(ValueError):
            watch.parse("offer_qwen_standard", "请登录")

    def test_endpoint_identity(self):
        item = {"tag": "a/fp8", "pricing": {"prompt": "1", "completion": "2"}, "quantization": "fp8"}
        data = {"id": "deepseek/deepseek-v4.1-flash-1214", "endpoints": [item]}
        rows = watch.parse("flash_endpoints", json.dumps({"data": data}))
        self.assertEqual(rows["a/fp8/None"]["quantization"], "fp8")
        data["id"] = "another-version"
        with self.assertRaises(ValueError):
            watch.parse("flash_endpoints", json.dumps({"data": data}))

    def test_release_feeds(self):
        urls = ["https://github.com/anomalyco/opencode/releases/tag/" + s
                for s in ("cli-rs-v0.1.0-preview.9", "v2.6.7")]
        feed = "<feed>" + "".join(f'<entry><link href="{u}"/></entry>' for u in urls) + "</feed>"
        result = watch.parse("opencode", feed)
        self.assertEqual(result["plain_tag_in_feed"], "v2.6.7")
        with self.assertRaises(ValueError):
            watch.parse("pi", feed)

    def test_price_tiers(self):
        raw = "### 在线推理（常规）\n|模型名称 |元/M token |\n|Doubao\\-X|1|\n||2|\n#### 补充说明\n|Y|5|"
        rows = watch.parse("ark", raw)
        self.assertEqual(rows["Doubao-X"], [["1"], ["2"]])
        self.assertNotIn("Y", rows)
        with self.assertRaises(ValueError):
            watch.diff(dict.fromkeys(range(30)), rows)

    def test_discovery(self):
        record = {"full_name": "Team/Repo", "fork": False, "archived": False}
        results = {"items": [record, dict(record, full_name="a/b", archived=True)], "incomplete_results": False}
        self.assertEqual(watch.parse("routing", json.dumps(results)), {"team/repo": "Team/Repo"})
        with self.assertRaises(ValueError):
            watch.parse("routing", json.dumps(dict(results, incomplete_results=True)))
