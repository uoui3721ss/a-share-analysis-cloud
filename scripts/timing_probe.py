"""临时计时探针：测 30 只候选的尾盘分析各阶段耗时。"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from core.config import load_config
from core.astock_data import AStockData
from core.news_macro import NewsFetcher
from core.screener import tech_score
from core import overnight

cfg = load_config()
data = AStockData()
T = {}

t = time.time(); snap = data.spot(refresh=True); T["快照"] = time.time() - t
print("spot rows", len(snap), "%.1fs" % T["快照"], flush=True)

scan = json.load(open("logs/scan_result.json", encoding="utf-8"))
codes = [str(x["代码"]) for x in scan[:30]]

t = time.time(); ok = 0; scored = []
for c in codes:
    h = data.history_multi(c)
    if h is not None:
        s, m = tech_score(h); ok += 1; scored.append((c, s))
T["日K+技术分(30只)"] = time.time() - t
print("kline ok", ok, "%.1fs" % T["日K+技术分(30只)"], flush=True)

t = time.time()
nm = {}
for c in codes:
    try:
        df = data.stock_news(c, 3)
        nm[c] = overnight._headline_list(df)
    except Exception:
        nm[c] = []
T["个股新闻(30只)"] = time.time() - t
print("news %.1fs" % T["个股新闻(30只)"], flush=True)

nf = NewsFetcher(cfg)
t = time.time(); macro = nf.fetch(); T["宏观新闻"] = time.time() - t
t = time.time(); us = nf.us_market(); T["美股指数"] = time.time() - t
print("macro %.1fs us %.1fs" % (T["宏观新闻"], T["美股指数"]), flush=True)

cands = [{"code": c, "name": "", "price_1450": 1, "intraday_change_pct": 0, "technical_score": s}
         for c, s in scored]
client, llm = overnight._client(cfg)
payload = {"as_of": "probe", "candidates": cands, "stock_news": nm,
           "macro_news": [x.get("title") for x in macro if x.get("type") != "us_market"],
           "us_market": us}
t = time.time()
resp = client.chat.completions.create(model=llm.get("model"), temperature=0.2,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": overnight.OVERNIGHT_PROMPT},
                  {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
T["LLM评分"] = time.time() - t
n = len(json.loads(resp.choices[0].message.content or "{}").get("analyses", []))
print("llm analyses", n, "%.1fs" % T["LLM评分"], flush=True)

for k, v in T.items():
    print("%-16s %6.1fs" % (k, v))
print("TOTAL %.1fs" % sum(v for k, v in T.items() if k != "快照"))
print("TOTAL_WITH_SNAPSHOT %.1fs" % sum(T.values()))
