"""全市场逐只K线打分 + 技术分计算。"""
import logging
import os
import time
import pandas as pd

log = logging.getLogger(__name__)


def tech_score(hist_df: pd.DataFrame):
    """根据历史K线(中文列)算技术分 0~100，返回 (score, metrics)。"""
    if hist_df is None or len(hist_df) < 25:
        return 0.0, {}
    df = hist_df.copy()
    try:
        close = pd.to_numeric(df["收盘"], errors="coerce")
        vol = pd.to_numeric(df["成交量"], errors="coerce")
        high = pd.to_numeric(df["最高"], errors="coerce")
    except Exception:
        return 0.0, {}
    if close.isna().all() or len(close) < 25:
        return 0.0, {}

    price = float(close.iloc[-1])
    ma5 = float(close.rolling(5).mean().iloc[-1])
    ma10 = float(close.rolling(10).mean().iloc[-1])
    ma20 = float(close.rolling(20).mean().iloc[-1])
    mom5 = float(price / close.iloc[-6] - 1) if len(close) > 6 else 0.0
    mom20 = float(price / close.iloc[-21] - 1) if len(close) > 21 else 0.0
    vol_ma5 = float(vol.rolling(5).mean().iloc[-1]) if not vol.isna().all() else 0.0
    vol_ratio = float(vol.iloc[-1] / vol_ma5) if vol_ma5 else 1.0
    high20 = float(high.rolling(20).max().iloc[-1]) if not high.isna().all() else price
    near_high = float(price / high20) if high20 else 1.0

    score = 0.0
    if price > ma5 > ma10 > ma20:
        score += 30
    elif price > ma20:
        score += 15
    if mom5 > 0.03:
        score += 15
    if mom20 > 0.08:
        score += 15
    if vol_ratio > 1.5:
        score += 15
    if near_high > 0.97:
        score += 25
    return round(min(score, 100.0), 1), {
        "price": price, "ma5": round(ma5, 3), "ma20": round(ma20, 3),
        "mom5": round(mom5, 4), "mom20": round(mom20, 4),
        "vol_ratio": round(vol_ratio, 2), "near_high": round(near_high, 3),
    }


def universe(spot: pd.DataFrame) -> list:
    """全市场可选股票（排除 ST/退市/北交所/停牌）。"""
    df = spot.copy()
    df = df[~df["名称"].astype(str).str.contains("ST|退", na=False)]
    df = df[~df["代码"].astype(str).str.startswith("bj")]
    amt = pd.to_numeric(df.get("成交额"), errors="coerce")
    df = df[amt.fillna(0) > 0]
    return df[["代码", "名称", "涨跌幅"]].to_dict("records")


def full_market_scan(data, delay: float = 0.3, limit: int = None,
                     save_path: str = None, progress_every: int = 100):
    """全市场逐只K线打分，返回 (DataFrame 排序结果, 失败列表)。"""
    rows = universe(data.spot())
    if limit:
        rows = rows[:limit]
    total = len(rows)
    log.info("全市场打分开始，共 %d 只", total)
    results, failed = [], []
    t0 = time.time()
    for i, r in enumerate(rows):
        try:
            hist = data.history_multi(r["代码"])
        except Exception:
            hist = None
        if hist is None:
            failed.append(r["代码"])
        else:
            score, m = tech_score(hist)
            results.append({
                "代码": r["代码"], "名称": r["名称"], "涨跌幅": r["涨跌幅"],
                "score": score,
                "price": m.get("price"), "mom5": m.get("mom5"),
                "mom20": m.get("mom20"), "vol_ratio": m.get("vol_ratio"),
                "near_high": m.get("near_high"),
            })
        if (i + 1) % progress_every == 0:
            log.info("进度 %d/%d 已用 %.0fs", i + 1, total, time.time() - t0)
        time.sleep(delay)
    res = pd.DataFrame(results)
    if len(res):
        res = res.sort_values("score", ascending=False).reset_index(drop=True)
    if save_path:
        os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
        res.to_json(save_path, orient="records", force_ascii=False, indent=2)
    log.info("全市场打分完成: 成功 %d / 失败 %d / 共 %d, 耗时 %.0fs",
             len(res), len(failed), total, time.time() - t0)
    return res, failed
