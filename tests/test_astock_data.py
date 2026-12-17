import unittest
from unittest.mock import patch

import pandas as pd

from core import astock_data
from core.astock_data import AStockData


class SpotRetryTests(unittest.TestCase):
    def test_sina_retry_then_success(self):
        calls = {"sina": 0}

        def flaky_sina():
            calls["sina"] += 1
            if calls["sina"] < 3:
                raise RuntimeError("booby HTML page")
            return pd.DataFrame([{"代码": "sh600000", "名称": "浦发银行", "最新价": 10.0}])

        with patch.object(astock_data.ak, "stock_zh_a_spot_sina", side_effect=flaky_sina), \
             patch.object(astock_data.ak, "stock_zh_a_spot_em", side_effect=AssertionError("should not fallback")), \
             patch.object(astock_data.time, "sleep", lambda s: None):
            d = AStockData()
            df = d.spot(refresh=True)
        self.assertEqual(len(df), 1)
        self.assertEqual(calls["sina"], 3)

    def test_fallback_to_eastmoney_when_sina_keeps_failing(self):
        def bad_sina():
            raise RuntimeError("HTML instead of JSON")

        em_df = pd.DataFrame([{"代码": "600000", "名称": "浦发银行", "最新价": 10.0}])
        with patch.object(astock_data.ak, "stock_zh_a_spot_sina", side_effect=bad_sina), \
             patch.object(astock_data.ak, "stock_zh_a_spot_em", return_value=em_df) as em, \
             patch.object(astock_data.time, "sleep", lambda s: None):
            d = AStockData()
            df = d.spot(refresh=True)
        self.assertEqual(len(df), 1)
        self.assertEqual(em.call_count, 1)
        # 结果有缓存：再次调用不重复请求
        d.spot()
        self.assertEqual(em.call_count, 1)

    def test_raises_when_all_sources_fail(self):
        with patch.object(astock_data.ak, "stock_zh_a_spot_sina", side_effect=RuntimeError("sina down")), \
             patch.object(astock_data.ak, "stock_zh_a_spot_em", side_effect=RuntimeError("em down")), \
             patch.object(astock_data.time, "sleep", lambda s: None):
            d = AStockData()
            with self.assertRaises(RuntimeError):
                d.spot(refresh=True)


if __name__ == "__main__":
    unittest.main()
