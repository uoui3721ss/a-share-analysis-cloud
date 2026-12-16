import json
import os
import tempfile
import time
import unittest

import pandas as pd

from core.intraday_monitor import monitor_once


class DummyNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, content=""):
        self.sent.append((title, content))


class FakeData:
    def __init__(self, pct, amt=1e8):
        self.pct = pct
        self.amt = amt

    def spot(self, refresh=False):
        return pd.DataFrame([{"代码": "sh603191", "名称": "望变电气", "涨跌幅": self.pct, "成交额": self.amt}])


def run_once(pct, amt=1e8, rules=None):
    n = DummyNotifier()
    alerts = monitor_once(FakeData(pct, amt), n, "data/watchlist.json", rules or {})
    return alerts, n


class TestIntradayMonitor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.getcwd()
        os.chdir(self.tmp.name)
        os.makedirs("logs", exist_ok=True)
        os.makedirs("data", exist_ok=True)
        with open("data/watchlist.json", "w", encoding="utf-8") as f:
            json.dump({"watch": ["603191"], "holdings": []}, f)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def test_limit_alert_only_on_entering(self):
        alerts, _ = run_once(-9.96)
        self.assertEqual(len(alerts), 1)
        self.assertIn("跌停", alerts[0])
        alerts, n = run_once(-9.97)
        self.assertEqual(alerts, [])
        self.assertEqual(n.sent, [])

    def test_jump_alert_has_cooldown(self):
        run_once(0.0)
        alerts, _ = run_once(2.5)
        self.assertEqual(len(alerts), 1)
        self.assertIn("涨跌幅突变", alerts[0])
        alerts, _ = run_once(5.0)
        self.assertEqual(alerts, [])

    def test_jump_alert_without_cooldown(self):
        run_once(0.0)
        alerts, _ = run_once(2.5, rules={"cooldown_min": 0})
        self.assertEqual(len(alerts), 1)
        alerts, _ = run_once(5.0, rules={"cooldown_min": 0})
        self.assertEqual(len(alerts), 1)

    def test_volume_alert_cooldown(self):
        run_once(0.0, amt=1e8)
        alerts, _ = run_once(0.0, amt=3e8)
        self.assertEqual(len(alerts), 1)
        self.assertIn("成交额突增", alerts[0])
        alerts, _ = run_once(0.0, amt=9e8)
        self.assertEqual(alerts, [])

    def test_stale_previous_day_state_ignored(self):
        with open("logs/watch_state.json", "w", encoding="utf-8") as f:
            json.dump({"sh603191": {"pct": -5.0, "amt": 1e8, "ts": time.time() - 86400 * 2}}, f)
        alerts, _ = run_once(2.0, amt=5e8)
        self.assertEqual(alerts, [])

    def test_state_is_written_and_keeps_alert_marks(self):
        run_once(0.0)
        run_once(2.5)
        with open("logs/watch_state.json", encoding="utf-8") as f:
            st = json.load(f)
        self.assertIn("sh603191", st)
        self.assertIn("jump", st["sh603191"]["alerts"])


if __name__ == "__main__":
    unittest.main()
