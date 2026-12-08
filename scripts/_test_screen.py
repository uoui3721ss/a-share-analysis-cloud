import sys, os, time, logging
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.astock_data import AStockData
from core.screener import prefilter, tech_score
logging.basicConfig(level=logging.WARNING)

d = AStockData()
spot = d.spot()
print("全市场:", len(spot))
cand = prefilter(spot, min_amount_yuan=1e8)
print("流动性过滤(成交额>1亿)后:", len(cand))
cand = cand.sort_values("pct", ascending=False).head(15)
print("取涨幅Top15做K线分析...")
results = []
t0 = time.time()
for _, row in cand.iterrows():
    code = row["代码"]; name = row["名称"]; pct = row["pct"]
    try:
        h = d.history(code, days=120)
        s, m = tech_score(h)
        results.append((code, name, float(pct), s, m))
        print("  %s %s pct=%.2f%% score=%.1f" % (code, name, pct, s))
        time.sleep(0.25)
    except Exception as e:
        print("  %s ERR %s" % (code, str(e)[:50]))
        time.sleep(0.5)
print("耗时 %.1fs" % (time.time()-t0))
results.sort(key=lambda x: -x[3])
print("\n=== 技术分 Top ===")
for r in results[:8]:
    print(r[0], r[1], "pct=%.2f%%"%r[2], "score=%.1f"%r[3], r[4])
