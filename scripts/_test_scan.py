import sys, os, time, logging
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.astock_data import AStockData
from core.screener import full_market_scan
logging.basicConfig(level=logging.WARNING)

d = AStockData()
t0 = time.time()
res, failed = full_market_scan(d, delay=0.3, limit=60, save_path="logs/_scan_test.json")
dt = time.time() - t0
print("SCAN_OK=%d FAIL=%d SEC=%.1f PER=%.2f" % (len(res), len(failed), dt, dt/60))
if len(res):
    print(res.head(8).to_string())
    print("全量2500只估算分钟: %.1f" % (2500 * (dt/60) / 60))
