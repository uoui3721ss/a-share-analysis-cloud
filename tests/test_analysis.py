"""analysis 模块单测：统计函数 + 推荐收集（不联网）"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import analysis


class TestStats(unittest.TestCase):
    def test_summarize(self):
        s = analysis.summarize([
            {"score": 10, "ret": 1.0}, {"score": 20, "ret": 2.0},
            {"score": 30, "ret": 3.5}, {"score": 40, "ret": 2.5},
            {"score": 50, "ret": 5.0}])
        self.assertEqual(s["n"], 5)
        self.assertAlmostEqual(s["win_rate_pct"], 100.0)
        self.assertAlmostEqual(s["avg_return_pct"], 2.8)
        self.assertIn("spearman_ic", s)
        self.assertIn("ols", s)
        self.assertGreater(s["ols"]["slope"], 0)

    def test_summarize_empty(self):
        self.assertEqual(analysis.summarize([])["n"], 0)

    def test_rank_ties(self):
        self.assertEqual(analysis._rank([10, 30, 20, 20]), [1.0, 4.0, 2.5, 2.5])


class TestCollect(unittest.TestCase):
    def test_collect_day(self):
        tmp = tempfile.mkdtemp()
        od = os.path.join(tmp, "overnight")
        os.makedirs(od)
        picks_file = os.path.join(tmp, "picks.json")
        import time
        with open(picks_file, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "top": [
                {"代码": "sh600000", "名称": "浦发银行", "price": 10.0, "score": 55, "涨跌幅": 1.2}],
                "picks": [{"code": "600000", "name": "浦发银行", "confidence": 0.7, "reason": "test"}]},
                f, ensure_ascii=False)
        today = time.strftime("%Y-%m-%d")
        with open(os.path.join(od, today + ".json"), "w", encoding="utf-8") as f:
            json.dump({"date": today, "picks": [
                {"code": "600001", "name": "邯郸钢铁", "price_1450": 3.1, "technical_score": 60,
                 "intraday_change_pct": -1.0, "reason": "x"}]}, f, ensure_ascii=False)
        cfg = {"logging": {"analysis_dir": tmp, "picks_file": picks_file},
               "overnight": {"result_dir": od}}
        today = time.strftime("%Y-%m-%d")
        rows = analysis.collect_day(cfg, today)
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(r["source"] for r in rows), ["overnight", "preselect"])
        # 幂等：再收一次不重复
        self.assertEqual(analysis.collect_day(cfg, today), [])


if __name__ == "__main__":
    unittest.main()
