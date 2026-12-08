import json
import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from core.news_macro import NewsFetcher
from core.overnight import review_overnight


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
            result = review_overnight({"overnight": {"result_dir": folder}}, notifier,
                                     data=DummyData(), today="2026-12-09")
            self.assertAlmostEqual(result["gross_average_return_pct"], 1.0, places=4)
            self.assertEqual(result["win_rate_pct"], 100.0)
            self.assertTrue(os.path.exists(os.path.join(folder, "2026-12-08_review.json")))
            self.assertEqual(len(notifier.sent), 1)


if __name__ == "__main__":
    unittest.main()
