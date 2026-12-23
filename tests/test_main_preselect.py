import json
import os
import tempfile
import time
import unittest
from unittest import mock

import pandas as pd

import main


class DummyNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, content=""):
        self.sent.append((title, content))
        return True


class PreselectStatusTests(unittest.TestCase):
    def test_llm_402_writes_status_without_overwriting_picks(self):
        with tempfile.TemporaryDirectory() as tmp:
            picks = os.path.join(tmp, "picks.json")
            scan = os.path.join(tmp, "scan_result.json")
            status = os.path.join(tmp, "preselect_status.json")
            old = {"ts": 1, "picks": [{"code": "600001"}]}
            json.dump(old, open(picks, "w", encoding="utf-8"))
            cfg = {"top_candidates": 1, "logging": {"picks_file": picks,
                    "scan_result": scan, "preselect_status_file": status}}
            df = pd.DataFrame([{"代码": "sh600001", "名称": "股票一", "score": 90}])

            class BadDecision:
                def __init__(self, _cfg):
                    pass
                def pick(self, *args, **kwargs):
                    raise RuntimeError("Error code: 402 - Insufficient Balance")

            class News:
                def __init__(self, _cfg):
                    pass
                def fetch(self):
                    return []
                def us_market(self):
                    return {}

            class Data:
                def stock_news(self, *args, **kwargs):
                    return pd.DataFrame()

            n = DummyNotifier()
            with mock.patch.object(main, "AStockData", return_value=Data()), \
                 mock.patch.object(main, "full_market_scan", return_value=(df, [])), \
                 mock.patch.object(main, "NewsFetcher", News), \
                 mock.patch.object(main, "StockDecision", BadDecision):
                main.do_preselect(cfg, n)

            self.assertEqual(json.load(open(picks, encoding="utf-8")), old)
            s = json.load(open(status, encoding="utf-8"))
            self.assertEqual(s["status"], "error")
            self.assertIn("402", s["reason"])
            self.assertTrue(any(t == "盘前扫描失败" for t, _ in n.sent))

    def test_push_picks_reports_today_failure_instead_of_old_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            picks = os.path.join(tmp, "picks.json")
            status = os.path.join(tmp, "preselect_status.json")
            json.dump({"ts": time.time() - 86400, "picks": [{"code": "600001", "name": "旧票"}]},
                      open(picks, "w", encoding="utf-8"))
            today = time.strftime("%Y-%m-%d")
            json.dump({"date": today, "status": "error", "reason": "LLM 额度/余额不足（HTTP 402）"},
                      open(status, "w", encoding="utf-8"))
            cfg = {"logging": {"picks_file": picks, "preselect_status_file": status}}
            n = DummyNotifier()
            main.do_push_picks(cfg, n)
            body = n.sent[-1][1]
            self.assertIn("HTTP 402", body)
            self.assertNotIn("旧票", body)


if __name__ == "__main__":
    unittest.main()
