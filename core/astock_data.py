"""A股数据层（akshare）：全市场快照、历史K线(多源容错)、个股新闻。"""
import logging
import pandas as pd
import akshare as ak

log = logging.getLogger(__name__)

_COLMAP = {
    "date": "日期", "open": "开盘", "close": "收盘", "high": "最高", "low": "最低",
    "volume": "成交量", "amount": "成交额", "turnover": "换手率",
    "日期": "日期", "开盘": "开盘", "收盘": "收盘", "最高": "最高",
    "最低": "最低", "成交量": "成交量", "成交额": "成交额", "换手率": "换手率",
}


def normalize_code(code) -> str:
    c = str(code)
    for p in ("sh", "sz", "bj"):
        if c.startswith(p):
            return c[2:]
    return c


def to_full(code) -> str:
    c = str(code)
    if c[:2] in ("sh", "sz", "bj"):
        return c
    if c.startswith("6"):
        return "sh" + c
    if c.startswith(("0", "3")):
        return "sz" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return c


class AStockData:
    def __init__(self):
        self._spot = None

    def spot(self, refresh=False) -> pd.DataFrame:
        if self._spot is None or refresh:
            log.info("拉取全市场快照(新浪)...")
            self._spot = ak.stock_zh_a_spot_sina()
            log.info("全市场 %d 只", len(self._spot))
        return self._spot

    def _norm(self, df):
        if df is None or len(df) == 0:
            return None
        df = df.rename(columns=_COLMAP)
        need = ["日期", "开盘", "收盘", "最高", "最低", "成交量"]
        if not all(c in df.columns for c in need):
            return None
        return df

    def history(self, code, days: int = 150):
        return self.history_multi(code, days)

    def history_multi(self, code, days: int = 150, sources=("tx", "sina", "em")):
        """多源拉历史日K（前复权），任一成功即返回统一中文列。"""
        full = to_full(code)
        pure = normalize_code(code)
        end = pd.Timestamp.now().strftime("%Y%m%d")
        start = (pd.Timestamp.now() - pd.Timedelta(days=int(days * 1.7))).strftime("%Y%m%d")
        for src in sources:
            try:
                if src == "tx":
                    df = ak.stock_zh_a_hist_tx(symbol=full, start_date=start, end_date=end, adjust="qfq")
                elif src == "sina":
                    df = ak.stock_zh_a_hist_sina(symbol=full)
                elif src == "em":
                    df = ak.stock_zh_a_hist_em(symbol=pure, period="daily",
                                               start_date=start, end_date=end, adjust="qfq")
                else:
                    continue
                nd = self._norm(df)
                if nd is not None and len(nd) >= 25:
                    return nd
            except Exception as e:
                log.debug("hist %s src=%s failed: %s", code, src, str(e)[:60])
                continue
        return None

    def minute(self, code, period: str = "5"):
        """分钟K线，多源容错（东财 -> 新浪），统一中文列。"""
        full = to_full(code)
        pure = normalize_code(code)
        for src in ("em", "sina"):
            try:
                if src == "em":
                    df = ak.stock_zh_a_hist_min_em(symbol=pure, period=period, adjust="qfq")
                else:
                    df = ak.stock_zh_a_hist_min_sina(symbol=full, period=period)
                if df is None or len(df) == 0:
                    continue
                ren = {"open": "开盘", "close": "收盘", "high": "最高",
                       "low": "最低", "volume": "成交量", "date": "时间", "day": "时间"}
                return df.rename(columns=ren)
            except Exception as e:
                log.warning("minute %s src=%s failed: %s", code, src, str(e)[:50])
                continue
        return None

    def stock_news(self, code, limit: int = 5) -> pd.DataFrame:
        try:
            df = ak.stock_news_em(symbol=normalize_code(code))
            return df.head(limit)
        except Exception as e:
            log.warning("stock_news failed %s: %s", code, e)
            return pd.DataFrame()
