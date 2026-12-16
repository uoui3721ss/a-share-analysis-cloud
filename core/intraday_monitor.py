"""盘中异动监控：读关注池(热加载)，对比上一轮，判断异动，推送邮件。

去重规则：
- 涨停/跌停：只在"进入"涨跌停那一轮提醒一次（同一方向不重复）；
- 涨跌幅突变 / 成交额突增：同一只股票同一类型默认 30 分钟内最多提醒一次（monitor.cooldown_min）；
- 上一轮快照属于更早的交易日时不做比较（只记录本轮快照），避免隔夜数据造成假异动。
"""
import json
import logging
import os
import time

log = logging.getLogger(__name__)
STATE_PATH = "logs/watch_state.json"
DEFAULT_COOLDOWN_MIN = 30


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


def _day(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else ""


def monitor_once(data, notifier, watchlist_path: str, rules: dict):
    """一轮监控。rules: pct_jump(默认2.0) vol_jump(默认2.0) limit_pct(默认9.8) cooldown_min(默认30)"""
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
    cooldown = float(rules.get("cooldown_min", DEFAULT_COOLDOWN_MIN)) * 60
    now = time.time()
    today = _day(now)
    for _, row in df.iterrows():
        code = str(row["代码"])
        try:
            pct = float(row["涨跌幅"])
            amt = float(row.get("成交额", 0) or 0)
        except Exception:
            continue
        prev = state.get(code) or {}
        # 跨交易日的旧快照不参与比较（避免把昨天/前天的数据当上一轮）
        fresh = bool(prev.get("ts")) and _day(prev.get("ts")) == today
        prev_pct = prev.get("pct") if fresh else None
        prev_amt = prev.get("amt") if fresh else None
        marks = dict(prev.get("alerts") or {}) if fresh else {}

        if prev_pct is not None and abs(pct - prev_pct) >= pct_jump:
            if now - float(marks.get("jump", 0)) >= cooldown:
                alerts.append("%s %s 涨跌幅突变 %+.2f%%（现 %.1f%%）" % (code, row["名称"], pct - prev_pct, pct))
                marks["jump"] = now
        if prev_amt and amt > prev_amt * vol_jump:
            if now - float(marks.get("vol", 0)) >= cooldown:
                alerts.append("%s %s 成交额突增 x%.1f" % (code, row["名称"], amt / prev_amt))
                marks["vol"] = now
        at_limit = abs(pct) >= limit_pct
        was_limit = (prev_pct is not None and abs(prev_pct) >= limit_pct
                     and (pct > 0) == (prev_pct > 0))
        if at_limit and not was_limit:
            alerts.append("%s %s %s" % (code, row["名称"], "涨停" if pct > 0 else "跌停"))
        state[code] = {"pct": pct, "amt": amt, "ts": now, "alerts": marks}
    _save_state(state)
    if alerts:
        body = "\n".join(alerts[:12])
        log.info("异动推送 %d 条: %s", len(alerts), " | ".join(alerts[:12]))
        notifier.send("盘中异动", body)
    else:
        log.info("本轮无异常（关注 %d 只）", len(df))
    return alerts
