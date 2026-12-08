import sys, os, time, logging
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.astock_data import AStockData
logging.basicConfig(level=logging.ERROR)

d = AStockData()
t0 = time.time()
try:
    spot = d.spot()
    t1 = time.time()
    print("SNAPSHOT_SEC=%.1f ROWS=%d" % (t1 - t0, len(spot)))
except Exception as e:
    print("SNAPSHOT_ERR=" + str(e)[:60]); spot = None

if spot is not None:
    codes = spot["代码"].head(12).tolist()
    t2 = time.time(); ok = 0
    for c in codes:
        try:
            d.history(c); ok += 1
        except Exception:
            pass
        time.sleep(0.2)
    t3 = time.time()
    per = (t3 - t2) / max(ok, 1)
    print("KLINE10_SEC=%.1f OK=%d PER_ONE=%.2f" % (t3 - t2, ok, per))
