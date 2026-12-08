import akshare as ak
# 新浪历史日线
for sym in ["sh600519","sz000001"]:
    try:
        df = ak.stock_zh_a_daily(symbol=sym, adjust="qfq")
        print("SINA daily", sym, "rows:", len(df), "cols:", df.columns.tolist()[:8])
        break
    except Exception as e:
        print("SINA daily", sym, "ERR:", str(e)[:120])
# 腾讯历史
try:
    df2 = ak.stock_zh_a_hist_tx(symbol="sz000001", start_date="20251001", end_date="20251207", adjust="qfq")
    print("TX hist rows:", len(df2), "cols:", df2.columns.tolist()[:8])
except Exception as e:
    print("TX hist ERR:", str(e)[:120])
