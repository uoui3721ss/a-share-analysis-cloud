"""开盘后15分钟择时：从候选里选出最终 N 只，给出入场价 + 买入量。"""
import logging

log = logging.getLogger(__name__)


def plan_entries(picks: list, data, config: dict) -> list:
    capital = float(config.get("capital", 300000))
    max_pct = float(config.get("max_position_pct", 0.2))
    entry_n = int(config.get("entry_picks", 2))
    results = []
    for p in picks:
        code = p.get("code")
        if not code:
            continue
        try:
            mdf = data.minute(code, period="5")
        except Exception as e:
            log.warning("minute %s failed: %s", code, str(e)[:60])
            mdf = None
        if mdf is None or len(mdf) < 1:
            continue
        try:
            import pandas as pd
            tcol = "时间" if "时间" in mdf.columns else mdf.columns[0]
            m2 = mdf.copy()
            m2[tcol] = pd.to_datetime(m2[tcol], errors="coerce")
            latest_date = m2[tcol].dt.date.max()
            today_df = m2[m2[tcol].dt.date == latest_date].reset_index(drop=True)
            if len(today_df) < 1:
                continue
            first3 = today_df.head(3)
            open_px = float(first3.iloc[0]["开盘"])
            close15 = float(first3.iloc[-1]["收盘"])
        except Exception:
            continue
        if open_px <= 0:
            continue
        price = close15
        pct15 = close15 / open_px - 1
        # 简单择时：开盘15分钟跌幅不超 4%（没大幅低开破位）才考虑
        if pct15 < -0.04:
            log.info("%s %s 开盘15分钟跌 %.1f%%，放弃", code, p.get("name"), pct15 * 100)
            continue
        pos_pct = min(float(p.get("position_pct", max_pct) or max_pct), max_pct)
        amount = capital * pos_pct
        shares = int(amount / price // 100 * 100)  # 整百股
        if shares < 100:
            continue
        conf = float(p.get("confidence") or 0)
        hold_days = "5-10" if conf >= 0.8 else ("3-7" if conf >= 0.6 else "2-5")
        results.append({
            "code": code, "name": p.get("name", ""),
            "entry": round(price, 2), "shares": shares,
            "amount": round(shares * price, 2),
            "pct15": round(pct15 * 100, 2),
            "hold_days": hold_days,
            "confidence": p.get("confidence"),
            "reason": p.get("reason", ""),
        })
        if len(results) >= entry_n * 3:  # 候选富余，够筛
            break
    # 按15分钟相对强度 + 信心排序，取前 N
    results.sort(key=lambda x: (x["pct15"], x.get("confidence") or 0), reverse=True)
    return results[:entry_n]
