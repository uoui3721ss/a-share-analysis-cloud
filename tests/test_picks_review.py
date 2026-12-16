import json
import os
import tempfile
import time
import unittest

import pandas as pd

from core.picks_review import review_picks


class DummyNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, content=""):
        self.sent.append((title, content))


class FakeSpot:
    def spot(self, refresh=False):
        return pd.DataFrame([
            {"代码": "sh600001", "名称": "股票一", "最新价": 10.20, "涨跌幅": 2.0},
            {"代码": "sh600002", "名称": "股票二", "最新价": 9.80, "涨跌幅": -2.0},
            {"代码": "sh600003", "名称": "股票三", "最新价": 10.00, "涨跌幅": 0.0},
        ])


class PicksReviewTests(unittest.TestCase):
    def test_review_writes_ledger_and_stats_and_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            picks_file = os.path.join(tmp, "picks.json")
            json.dump({
                "ts": time.time(), "market_view": "震荡",
                "top": [{"代码": "sh600001", "名称": "股票一", "price": 10.0, "score": 80},
                        {"代码": "sh600002", "名称": "股票二", "price": 10.0, "score": 60},
                        {"代码": "sh600003", "名称": "股票三", "price": 10.0, "score": 70}],
                "picks": [{"code": "600001", "name": "股票一", "confidence": 0.7, "reason": "a"},
                          {"code": "600002", "name": "股票二", "confidence": 0.6, "reason": "b"},
                          {"code": "600003", "name": "股票三", "confidence": 0.5, "reason": "c"}],
            }, open(picks_file, "w", encoding="utf-8"))
            an = os.path.join(tmp, "analysis")
            cfg = {"logging": {"picks_file": picks_file, "analysis_dir": an}}
            n = DummyNotifier()
            res = review_picks(cfg, n, today=time.strftime("%Y-%m-%d"), data=FakeSpot())
            self.assertEqual(res["valid"], 3)
            self.assertEqual(n.sent[0][0], "当日推荐股5复盘")
            recs = [json.loads(x) for x in open(os.path.join(an, "recommendations.jsonl"), encoding="utf-8")]
            self.assertEqual(len(recs), 3)
            self.assertTrue(all(r["source"] == "preselect" and r["return_pct"] is not None for r in recs))
            stats = json.load(open(os.path.join(an, "stats.json"), encoding="utf-8"))
            self.assertEqual(stats["by_source"]["preselect"]["n"], 3)
            # 幂等：再跑一次不重复
            review_picks(cfg, n, today=time.strftime("%Y-%m-%d"), data=FakeSpot())
            recs2 = [json.loads(x) for x in open(os.path.join(an, "recommendations.jsonl"), encoding="utf-8")]
            self.assertEqual(len(recs2), 3)


if __name__ == "__main__":
    unittest.main()
