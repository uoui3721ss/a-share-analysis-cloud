"""LLM 精选：Top30(指标) + 宏观新闻 + 个股新闻 -> N 只。"""
import json
import logging
import os
from openai import OpenAI

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是专业的 A 股选股分析助手。根据候选股票的技术指标、宏观新闻、个股新闻，精选最值得关注的股票（A股只能做多）。
宏观判断必须明确考虑输入中的美国股市指数表现（道指、标普500、纳斯达克等）及美国财经新闻，结合其风险偏好/隔夜影响评估A股情绪；不得把美股单日涨跌机械等同于A股方向，也不得在行情缺失时臆测。

只输出 JSON：
{
  "picks": [
    {"code": "600519", "name": "贵州茅台", "confidence": 0.7, "reason": "技术突破+个股催化"}
  ],
  "market_view": "一句话大盘看法"
}

原则：
- 技术面强（多头排列/量能放大/接近新高）优先
- 有新闻催化（利好）的加分
- 避开已涨停（买不进）、ST、高风险的票
- 宁缺毋滥，最多不超过要求数量
"""


class StockDecision:
    def __init__(self, config: dict):
        llm = config.get("llm", {})
        self.model = llm.get("model", "deepseek-v4-pro")
        self.temperature = float(llm.get("temperature", 0.2))
        self.timeout = int(llm.get("timeout_sec", 90))
        api_key = llm.get("api_key") or os.getenv(llm.get("api_key_env", "DEEPSEEK_API_KEY"), "")
        self.client = OpenAI(api_key=api_key,
                             base_url=llm.get("base_url", "https://api.deepseek.com"),
                             timeout=self.timeout)
        self.max_picks = int(config.get("llm_picks", 5))

    def pick(self, candidates: list, macro_news: list, stock_news_map: dict) -> dict:
        us_market = next((n for n in (macro_news or []) if n.get("type") == "us_market"), None)
        payload = {
            "candidates": candidates,
            "macro_news": [n.get("title") for n in (macro_news or []) if n.get("type") != "us_market"],
            "us_market": us_market or {"available": False, "summary": "美股行情缺失，不得推测"},
            "stock_news": stock_news_map or {},
            "max_picks": self.max_picks,
        }
        resp = self.client.chat.completions.create(
            model=self.model, temperature=self.temperature,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        )
        raw = resp.choices[0].message.content or "{}"
        try:
            d = json.loads(raw)
        except Exception as e:
            log.warning("LLM 返回非JSON: %s", e)
            d = {"picks": [], "market_view": ""}
        picks = []
        for p in (d.get("picks") or [])[: self.max_picks]:
            picks.append({
                "code": str(p.get("code", "")),
                "name": p.get("name", ""),
                "confidence": float(p.get("confidence", 0) or 0),
                "reason": p.get("reason", ""),
            })
        return {"picks": picks, "market_view": d.get("market_view", "")}
