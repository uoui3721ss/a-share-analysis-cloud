"""开盘后15分钟择时（v2）：不追高、低吸企稳优先，避开高开冲高回落。

规则:
- 跳过 开盘15分钟涨幅 > max_high_open(默认2%) —— 追高陷阱
- 跳过 开盘15分钟跌幅 < min_drop(默认-4%) —— 破位
- 剩余里: 优先「略跌低吸 / 企稳」，越接近 0 越好，正值排后
"""
import logging

log = logging.getLogger(__name__)


def plan_entries(picks: list, data, config: dict) -> list:
    capital = float(config.get("capital", 300000))
    max_pct = float(config.get("max_position_pct", 0.2))
    entry_n = int(config.get("entry_picks", 2))
    mon = config.get("monitor", {}) or {}
    max_high_open = float(mon.get("max_high_open", 0.02))  # 高开上限 2%
    min_drop = float(mon.get("min_drop", -0.04))           # 破位下限 -4%

    candidates = []
    for p in picks:
        code = p.get("code")
        if not code:
            continue
        try:
            mdf = data.minute(code, period="5")
        except Exception as e:
            log.warning("minute %s failed: %s", code, str(e)[:50])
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
        pct15 = close15 / open_px - 1
        # 过滤：追高 + 破位
        if pct15 > max_high_open:
            log.info("%s %s 高开 %.2f%% > %.1f%%，避开追高", code, p.get("name"), pct15 * 100, max_high_open * 100)
            continue
        if pct15 < min_drop:
            log.info("%s %s 跌 %.2f%% < %.1f%%，破位跳过", code, p.get("name"), pct15 * 100, min_drop * 100)
            continue
        conf = float(p.get("confidence") or 0)
        hold_days = "5-10" if conf >= 0.8 else ("3-7" if conf >= 0.6 else "2-5")
        pos_pct = min(float(p.get("position_pct", max_pct) or max_pct), max_pct)
        amount = capital * pos_pct
        shares = int(amount / close15 // 100 * 100)
        if shares < 100:
            continue
        candidates.append({
            "code": code, "name": p.get("name", ""),
            "entry": round(close15, 2), "shares": shares,
            "amount": round(shares * close15, 2),
            "pct15": round(pct15 * 100, 2),
            "hold_days": hold_days,
            "confidence": p.get("confidence"),
            "reason": p.get("reason", ""),
        })

    # 排序：负的(低吸)优先 -> 接近0(企稳) -> 正的(但未超追高线)靠后
    candidates.sort(key=lambda c: (c["pct15"] > 0, abs(c["pct15"])))
    return candidates[:entry_n]
