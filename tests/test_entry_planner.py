import json
import os
import tempfile
import unittest

import pandas as pd

from core.entry_planner import plan_entries


class DummyNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, content=""):
        self.sent.append((title, content))


def bars(day, open_px, closes, vols):
    rows = []
    times = ["09:30:00", "09:35:00", "09:40:00"]
    for i, (c, v) in enumerate(zip(closes, vols)):
        rows.append({"时间": "%s %s" % (day, times[i]), "开盘": open_px if i == 0 else closes[i - 1],
                     "收盘": c, "最高": max(c, open_px), "最低": min(c, open_px) if i == 0 else c,
                     "成交量": v})
    return rows


class FakeData:
    def __init__(self, table):
        self.table = table

    def minute(self, code, period="5"):
        key = str(code)[-6:]
        rows = bars("2026-12-15", 10.0, [10.0, 10.0, 10.0], [1000, 1000, 1000])
        rows += bars("2026-12-16", *self.table[key])
        return pd.DataFrame(rows)


class EntryPlannerTests(unittest.TestCase):
    def test_rule_fallback_selects_top2_by_volume_price_pattern(self):
        table = {
            "600001": (10.0, [10.1, 10.2, 10.3], [3000, 3000, 3000]),   # +3%, 放量
            "600002": (10.0, [10.05, 10.1, 10.15], [1000, 1000, 1000]), # +1.5%
            "600003": (10.0, [10.0, 10.0, 10.0], [1000, 1000, 1000]),   # 0%
            "600004": (10.0, [9.95, 9.9, 9.9], [1000, 1000, 1000]),     # -1%
            "600005": (10.0, [9.9, 9.8, 9.7], [1000, 1000, 1000]),      # -3%
        }
        picks = [{"code": c, "name": "股票" + c[-1], "confidence": 0.5, "reason": ""} for c in table]
        with tempfile.TemporaryDirectory() as tmp:
            picks_file = os.path.join(tmp, "picks.json")
            json.dump({"ts": 0, "top": [{"代码": "sh" + c, "price": 10.0, "score": 70} for c in table]},
                      open(picks_file, "w", encoding="utf-8"))
            cfg = {"capital": 300000, "max_position_pct": 0.2, "entry_picks": 2,
                   "llm": {}, "logging": {"picks_file": picks_file}}
            old = os.environ.pop("DEEPSEEK_API_KEY", None)
            try:
                entries = plan_entries(picks, FakeData(table), cfg)
            finally:
                if old is not None:
                    os.environ["DEEPSEEK_API_KEY"] = old
        self.assertEqual([e["code"] for e in entries], ["600001", "600002"])
        self.assertAlmostEqual(entries[0]["pct15"], 3.0, places=2)
        for e in entries:
            self.assertEqual(e["shares"] % 100, 0)
            self.assertGreater(e["shares"], 0)
            self.assertIn("规则打分", e["reason"])


if __name__ == "__main__":
    unittest.main()
