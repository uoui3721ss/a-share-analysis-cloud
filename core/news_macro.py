"""宏观/财经新闻抓取（RSS），供 LLM 做市场情绪判断。"""
import logging
import time
import xml.etree.ElementTree as ET
import requests
import akshare as ak

log = logging.getLogger(__name__)


class NewsFetcher:
    def __init__(self, config: dict):
        n = config.get("news", {}) or {}
        self.enabled = bool(n.get("enabled", False))
        self.max_items = int(n.get("max_items", 10))
        self.sources = n.get("rss", []) or []
        self.cache_sec = int(n.get("cache_sec", 600))
        self._cache = None
        self._cache_ts = 0.0
        self._us_cache = None

    def fetch(self) -> list:
        now = time.time()
        if self._cache is not None and now - self._cache_ts < self.cache_sec:
            return self._cache
        items = []
        if self.enabled:
            per = max(1, self.max_items // max(1, len(self.sources)))
            for url in self.sources:
                try:
                    items.extend(self._fetch_one(url)[:per])
                except Exception as e:
                    log.warning("news fetch failed %s: %s", url, str(e)[:60])
        items = items[: self.max_items]
        # 美股指数表现是A股推荐的独立宏观情绪输入，不用新闻标题替代行情。
        us = self.us_market()
        if us.get("available"):
            items.append({"type": "us_market", "title": us["summary"], "indices": us["indices"]})
        self._cache = items
        self._cache_ts = now
        log.info("宏观新闻 %d 条", len(items))
        return items

    def us_market(self) -> dict:
        """读取最近可用的道指、标普500、纳指指数涨跌；失败时明确标注不可用。"""
        if self._us_cache is not None:
            return self._us_cache
        aliases = {
            "道琼斯": ("DJIA", "道琼斯", "Dow Jones"),
            "标普500": ("SPX", "标普500", "S&P 500", "S&P500"),
            "纳斯达克": ("NDX", "纳斯达克", "NASDAQ", "纳指"),
        }
        values = {}
        # 14:50（北京时间）判断隔夜环境，优先使用上一美股交易日收盘日线，稳定且不依赖实时推送。
        sina_symbols = {"道琼斯": ".DJI", "标普500": ".INX", "纳斯达克": ".IXIC"}
        for label, symbol in sina_symbols.items():
            try:
                hist = ak.index_us_daily_sina(symbol=symbol)
                hist = hist.dropna(subset=["close"]).sort_values("date")
                if len(hist) >= 2:
                    prev, last = float(hist.iloc[-2]["close"]), float(hist.iloc[-1]["close"])
                    values[label] = {"change_pct": (last / prev - 1) * 100, "price": last,
                                     "as_of": str(hist.iloc[-1]["date"])}
            except Exception as e:
                log.warning("美股指数日线不可用 %s: %s", label, str(e)[:80])

        # 新浪数据某指数缺失时，尝试东财全球指数快照补齐；容许部分指数缺失并明确报告。
        if len(values) < len(sina_symbols):
            try:
                df = ak.index_global_spot_em()
                code_col = "代码" if "代码" in df.columns else None
                name_col = next((c for c in ("名称", "指数名称", "name") if c in df.columns), None)
                pct_col = next((c for c in ("涨跌幅", "涨跌幅(%)", "涨跌幅%") if c in df.columns), None)
                price_col = next((c for c in ("最新价", "最新", "现价") if c in df.columns), None)
                if name_col and pct_col:
                    for label, tokens in aliases.items():
                        if label in values:
                            continue
                        for _, row in df.iterrows():
                            code = str(row.get(code_col, "")).upper() if code_col else ""
                            name = str(row.get(name_col, ""))
                            if any(t.upper() in code or t.upper() in name.upper() for t in tokens):
                                pct = str(row.get(pct_col, "")).replace("%", "").replace(",", "").strip()
                                try:
                                    change = float(pct)
                                except (TypeError, ValueError):
                                    continue
                                try:
                                    price = float(str(row.get(price_col)).replace(",", "")) if price_col else None
                                except (TypeError, ValueError):
                                    price = None
                                values[label] = {"change_pct": change, "price": price,
                                                 "as_of": str(row.get("最新行情时间", ""))}
                                break
            except Exception as e:
                log.warning("美股全球指数快照补充源不可用: %s", str(e)[:80])

        expected = ("道琼斯", "标普500", "纳斯达克")
        if values:
            parts = ["%s %+.2f%%（截至%s）" % (k, values[k]["change_pct"], values[k].get("as_of") or "时间未知")
                     for k in expected if k in values]
            missing = [k for k in expected if k not in values]
            summary = "美股最近可用指数表现（A股宏观情绪参考）：" + "；".join(parts)
            if missing:
                summary += "；缺失：" + ", ".join(missing)
            self._us_cache = {"available": True, "indices": values, "summary": summary}
        else:
            self._us_cache = {"available": False, "indices": {},
                              "summary": "美股指数行情暂不可用；不得将其视为中性信号。"}
        log.info("美股市场情绪: %s", self._us_cache["summary"])
        return self._us_cache

    def _fetch_one(self, url):
        resp = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
        out = []
        for it in root.iter("item"):
            t = (it.findtext("title") or "").strip()
            if t:
                out.append(t)
        return [{"title": t} for t in out]
