import json
import os
import tempfile
import time
import unittest
from unittest import mock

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


def _write_picks(path, codes, price=10.0):
    json.dump({
        "ts": time.time(), "market_view": "震荡",
        "top": [{"代码": "sh" + c, "名称": "股票" + c[-1], "price": price, "score": 80} for c in codes],
        "picks": [{"code": c, "name": "股票" + c[-1], "confidence": 0.7, "reason": "r"} for c in codes],
    }, open(path, "w", encoding="utf-8"))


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
            day = time.strftime("%Y-%m-%d")
            res = review_picks(cfg, n, today=day, data=FakeSpot())
            self.assertEqual(res["valid"], 3)
            self.assertEqual(n.sent[0][0], "总推荐股复盘")
            body = n.sent[0][1]
            self.assertIn("【总推荐股复盘】" + day, body)
            self.assertIn("■ 当日推荐股（%s）" % day, body)
            self.assertIn("■ 往日推荐股", body)
            self.assertIn("建议：", body)
            recs = [json.loads(x) for x in open(os.path.join(an, "recommendations.jsonl"), encoding="utf-8")]
            self.assertEqual(len(recs), 3)
            self.assertTrue(all(r["source"] == "preselect" and r["return_pct"] is not None for r in recs))
            self.assertTrue(all(r.get("advice") in ("hold", "close") for r in recs))
            stats = json.load(open(os.path.join(an, "stats.json"), encoding="utf-8"))
            self.assertEqual(stats["by_source"]["preselect"]["n"], 3)
            # 幂等：再跑一次不重复
            review_picks(cfg, n, today=day, data=FakeSpot())
            recs2 = [json.loads(x) for x in open(os.path.join(an, "recommendations.jsonl"), encoding="utf-8")]
            self.assertEqual(len(recs2), 3)

    def test_hold_carries_to_next_review_and_close_removes(self):
        with tempfile.TemporaryDirectory() as tmp:
            picks_file = os.path.join(tmp, "picks.json")
            an = os.path.join(tmp, "analysis")
            cfg = {"logging": {"picks_file": picks_file, "analysis_dir": an}}

            # Day1: 2 只都 +2% → 均继续持有
            class Spot1:
                def spot(self, refresh=False):
                    return pd.DataFrame([
                        {"代码": "sh600001", "名称": "股票一", "最新价": 10.20, "涨跌幅": 2.0},
                        {"代码": "sh600002", "名称": "股票二", "最新价": 10.20, "涨跌幅": 2.0},
                    ])
            _write_picks(picks_file, ["600001", "600002"])
            n = DummyNotifier()
            r1 = review_picks(cfg, n, today="2026-12-16", data=Spot1())
            self.assertEqual(len(r1["holdings"]), 0)
            self.assertIn("建议：继续持有", n.sent[0][1])
            hold = json.load(open(os.path.join(an, "holdings.json"), encoding="utf-8"))["positions"]
            self.assertEqual({h["code"] for h in hold}, {"600001", "600002"})

            # Day2: 新推荐 600003；往日 600001 +2%（继续持有）、600002 -6%（平仓）
            class Spot2:
                def spot(self, refresh=False):
                    return pd.DataFrame([
                        {"代码": "sh600001", "名称": "股票一", "最新价": 10.20, "涨跌幅": 2.0},
                        {"代码": "sh600002", "名称": "股票二", "最新价": 9.40, "涨跌幅": -6.0},
                        {"代码": "sh600003", "名称": "股票三", "最新价": 10.05, "涨跌幅": 0.5},
                    ])
            _write_picks(picks_file, ["600003"])
            r2 = review_picks(cfg, n, today="2026-12-17", data=Spot2())
            body2 = n.sent[-1][1]
            self.assertIn("■ 当日推荐股（2026-12-17）", body2)
            self.assertIn("600003 股票3（推荐日期 2026-12-17，已持仓 0 天）", body2)
            self.assertIn("■ 往日推荐股", body2)
            self.assertIn("600001 股票1（推荐日期 2026-12-16，已持仓 1 天）", body2)
            self.assertIn("600002 股票2（推荐日期 2026-12-16，已持仓 1 天）", body2)
            self.assertIn("累计 -6.00%", body2)
            # 600002 在往日推荐股段给出平仓
            sec = body2.split("■ 往日推荐股")[1]
            self.assertIn("600002", sec)
            self.assertIn("平仓", sec.split("600002")[1].split("\n")[0])
            hold2 = json.load(open(os.path.join(an, "holdings.json"), encoding="utf-8"))["positions"]
            codes2 = {h["code"] for h in hold2}
            self.assertEqual(codes2, {"600001", "600003"})
            h1 = next(h for h in hold2 if h["code"] == "600001")
            self.assertEqual(h1["first_date"], "2026-12-16")   # 保留最初推荐日
            self.assertEqual(h1["last_date"], "2026-12-17")

            # Day3: 600001 已平仓后不再出现
            class Spot3:
                def spot(self, refresh=False):
                    return pd.DataFrame([
                        {"代码": "sh600001", "名称": "股票一", "最新价": 10.30, "涨跌幅": 1.0},
                        {"代码": "sh600003", "名称": "股票三", "最新价": 10.00, "涨跌幅": -0.5},
                    ])
            _write_picks(picks_file, ["600004"])
            review_picks(cfg, n, today="2026-12-18", data=Spot3())
            body3 = n.sent[-1][1]
            sec3 = body3.split("■ 往日推荐股")[1]
            self.assertNotIn("600002", sec3)
            self.assertIn("600003", sec3)

    def test_llm_advice_overrides_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            picks_file = os.path.join(tmp, "picks.json")
            an = os.path.join(tmp, "analysis")
            cfg = {"logging": {"picks_file": picks_file, "analysis_dir": an}}
            _write_picks(picks_file, ["600001", "600002", "600003"])
            n = DummyNotifier()
            with mock.patch("core.picks_review._llm_advice", return_value={
                "600001": {"advice": "close", "reason": "冲高回落"},
                "600002": {"advice": "close", "reason": "走弱"},
                "600003": {"advice": "hold", "reason": "量价健康"},
            }):
                r = review_picks(cfg, n, today="2026-12-17", data=FakeSpot())
            self.assertEqual(r["valid"], 3)
            hold = json.load(open(os.path.join(an, "holdings.json"), encoding="utf-8"))["positions"]
            self.assertEqual([h["code"] for h in hold], ["600003"])
            self.assertIn("冲高回落", n.sent[0][1])


if __name__ == "__main__":
    unittest.main()
