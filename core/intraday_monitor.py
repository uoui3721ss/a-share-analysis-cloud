"""盘中异动监控：读关注池(热加载)，对比上一轮，判断异动，推送微信。"""
import json
import logging
import os
import time

log = logging.getLogger(__name__)
STATE_PATH = "logs/watch_state.json"


def _load_state():
    if not os.path.exists(STATE_PATH):
        return {}
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(s):
    os.makedirs(os.path.dirname(STATE_PATH) or ".", exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False)


def monitor_once(data, notifier, watchlist_path: str, rules: dict):
    """一轮监控。rules: pct_jump(默认2.0) vol_jump(默认2.0) limit_pct(默认9.8)"""
    from core.watchlist import all_codes
    from core.astock_data import to_full
    codes = set(to_full(c) for c in all_codes(watchlist_path))
    if os.path.exists("logs/picks.json"):
        try:
            with open("logs/picks.json", encoding="utf-8") as f:
                pj = json.load(f)
            for p in pj.get("picks", []):
                if p.get("code"):
                    codes.add(to_full(str(p["code"])))
        except Exception:
            pass
    if not codes:
        log.info("关注池为空，跳过本轮")
        return []
    spot = data.spot(refresh=True)
    if "代码" not in spot.columns:
        return []
    df = spot[spot["代码"].astype(str).isin(codes)]
    state = _load_state()
    alerts = []
    pct_jump = float(rules.get("pct_jump", 2.0))
    vol_jump = float(rules.get("vol_jump", 2.0))
    limit_pct = float(rules.get("limit_pct", 9.8))
    for _, row in df.iterrows():
        code = str(row["代码"])
        try:
            pct = float(row["涨跌幅"])
            amt = float(row.get("成交额", 0) or 0)
        except Exception:
            continue
        prev = state.get(code, {})
        prev_pct = prev.get("pct")
        prev_amt = prev.get("amt")
        if prev_pct is not None and abs(pct - prev_pct) >= pct_jump:
            alerts.append("%s %s 涨跌幅突变 %+.2f%%（现 %.1f%%）" % (code, row["名称"], pct - prev_pct, pct))
        if prev_amt and amt > prev_amt * vol_jump:
            alerts.append("%s %s 成交额突增 x%.1f" % (code, row["名称"], amt / prev_amt))
        if abs(pct) >= limit_pct:
            alerts.append("%s %s %s" % (code, row["名称"], "涨停" if pct > 0 else "跌停"))
        state[code] = {"pct": pct, "amt": amt, "ts": time.time()}
    _save_state(state)
    if alerts:
        notifier.send("盘中异动", "\n".join(alerts[:12]))
        log.info("异动推送 %d 条", len(alerts))
    else:
        log.info("本轮无异常（关注 %d 只）", len(df))
    return alerts
