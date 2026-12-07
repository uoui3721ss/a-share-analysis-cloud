"""宏观/财经新闻抓取（RSS），供 LLM 做市场情绪判断。"""
import logging
import time
import xml.etree.ElementTree as ET
import requests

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

    def fetch(self) -> list:
        if not self.enabled:
            return []
        now = time.time()
        if self._cache is not None and now - self._cache_ts < self.cache_sec:
            return self._cache
        per = max(1, self.max_items // max(1, len(self.sources)))
        items = []
        for url in self.sources:
            try:
                items.extend(self._fetch_one(url)[:per])
            except Exception as e:
                log.warning("news fetch failed %s: %s", url, str(e)[:60])
        items = items[: self.max_items]
        self._cache = items
        self._cache_ts = now
        log.info("宏观新闻 %d 条", len(items))
        return items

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
