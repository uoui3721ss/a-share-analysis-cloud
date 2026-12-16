import json
import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from core.news_macro import NewsFetcher
from core.overnight import pick_overnight, review_overnight


class DummyNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, content):
        self.sent.append((title, content))


class DummyData:
    def minute(self, code, period="5"):
        return pd.DataFrame([{"时间": "2026-12-09 09:30:00", "开盘": 10.1, "收盘": 10.2}])


class OvernightTests(unittest.TestCase):
    def test_us_market_snapshot_includes_major_indices(self):
        def fake_daily(symbol):
            last_close = {".DJI": 101.0, ".INX": 100.5, ".IXIC": 99.8}[symbol]
            return pd.DataFrame([
                {"date": "2026-12-07", "close": 100.0},
                {"date": "2026-12-08", "close": last_close},
            ])
        with patch("core.news_macro.ak.index_us_daily_sina", side_effect=fake_daily):
            result = NewsFetcher({"news": {"enabled": False}}).us_market()
        self.assertTrue(result["available"])
        self.assertEqual(set(result["indices"]), {"道琼斯", "标普500", "纳斯达克"})
        self.assertIn("标普500", result["summary"])

    def test_review_uses_next_day_first_bar_open_and_writes_report(self):
        with tempfile.TemporaryDirectory() as folder:
            pick_path = os.path.join(folder, "2026-12-08.json")
            with open(pick_path, "w", encoding="utf-8") as f:
                json.dump({"date": "2026-12-08", "picks": [
                    {"code": "600000", "name": "浦发银行", "price_1450": 10.0}
                ]}, f)
            notifier = DummyNotifier()
            result = review_overnight({"overnight": {"result_dir": folder},
                                       "logging": {"analysis_dir": os.path.join(folder, "analysis")}},
                                      notifier, data=DummyData(), today="2026-12-09")
            self.assertAlmostEqual(result["gross_average_return_pct"], 1.0, places=4)
            self.assertEqual(result["win_rate_pct"], 100.0)
            self.assertTrue(os.path.exists(os.path.join(folder, "2026-12-08_review.json")))
            self.assertEqual(len(notifier.sent), 1)

class SpotData:
    def spot(self, refresh=False):
        return pd.DataFrame([
            {"代码": "sh600285", "名称": "羚锐制药", "最新价": 25.96, "涨跌幅": 1.8, "成交额": 5e8},
            {"代码": "sh600600", "名称": "青岛啤酒", "最新价": 58.8, "涨跌幅": 0.17, "成交额": 6e8},
        ])

    def stock_news(self, code, limit=5):
        return pd.DataFrame()


class FakeNewsFetcher:
    def __init__(self, cfg):
        pass

    def fetch(self):
        return []

    def us_market(self):
        return {"available": True, "indices": {}, "summary": "美股测试数据"}


class OvernightFallbackTests(unittest.TestCase):
    def test_pick_falls_back_to_technical_score_without_llm(self):
        scan = [
            {"代码": "sh600285", "名称": "羚锐制药", "score": 100.0},
            {"代码": "sh600600", "名称": "青岛啤酒", "score": 95.0},
        ]
        with tempfile.TemporaryDirectory() as folder:
            scan_path = os.path.join(folder, "scan.json")
            with open(scan_path, "w", encoding="utf-8") as f:
                json.dump(scan, f)
            cfg = {"capital": 300000, "max_position_pct": 0.2,
                   "llm": {}, "news": {"enabled": False},
                   "overnight": {"scan_result": scan_path, "result_dir": folder, "picks": 2}}
            notifier = DummyNotifier()
            with patch("core.overnight.NewsFetcher", FakeNewsFetcher), \
                 patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
                record = pick_overnight(cfg, notifier, data=SpotData(), today="2026-12-08")
            self.assertIsNotNone(record)
            self.assertTrue(record["llm_fallback"])
            self.assertEqual(len(record["picks"]), 2)
            self.assertEqual(record["picks"][0]["code"], "600285")
            for p in record["picks"]:
                self.assertEqual(p["shares"] % 100, 0)
                self.assertGreater(p["shares"], 0)
            self.assertIn("股", notifier.sent[0][1])


if __name__ == "__main__":
    unittest.main()
