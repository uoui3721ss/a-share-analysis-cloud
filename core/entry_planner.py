"""开盘后15分钟择优（09:45）：对 5 只入选股分析「量、价、形态」，选出表现最好的 2 只。

规则：
1. 取每只 9:30-9:45 的 5 分钟 K 线（前 3 根）算：15 分钟涨幅、振幅、收盘位置、均价位置、量比（相对昨日 5 分钟均量）；
2. 结合日线技术指标（picks.json 的 top 记录）；
3. 用 LLM 按量价形态选出最多 2 只并给理由；LLM 不可用时用规则分兜底；
4. 计算入场价（9:45 价）、股数、金额（30 万总资金、单只上限 20%、100 股取整）。
"""
import logging
import os

from core.astock_data import normalize_code

log = logging.getLogger(__name__)

ENTRY_PROMPT = """你是A股短线交易员。现在是开盘后 15 分钟（09:45），请在给定的 5 只股票里，根据 9:30-9:45 的量、价、形态，选出短线表现最好的 2 只（最多 2 只，A股只能做多）。
判断要点：
- 价：15分钟涨幅温和为正、站稳开盘价、接近15分钟最高价（强势）；高开冲高回落、跌破开盘价的不选
- 量：相对昨日同时段明显放量（量比 > 1.5 更好），放量上涨优于缩量上涨
- 形态：分时重心逐步抬高、低点不深、回踩不破开盘价
payload 里的 technical 是昨日收盘的日线技术指标（均线/动量/量比/接近新高），供参考。
只输出 JSON：{"picks":[{"code":"600519","confidence":0.7,"reason":"放量上涨，站稳开盘价"}]}
必须只返回输入里的股票代码，最多 2 只；没有把握可以少选。"""


def _num(v, default=0.0):
    try:
        n = float(v)
        return n if n == n else default
    except (TypeError, ValueError):
        return default


def _pure(code):
    return normalize_code(str(code)).zfill(6)


def _client(config):
    from openai import OpenAI
    llm = config.get("llm", {}) or {}
    key = llm.get("api_key") or os.getenv(llm.get("api_key_env", "DEEPSEEK_API_KEY"), "")
    if not key:
        raise RuntimeError("缺少 LLM API key")
    return OpenAI(api_key=key, base_url=llm.get("base_url", "https://api.deepseek.com"),
                  timeout=int(llm.get("timeout_sec", 90))), llm


def _today_bars(mdf):
    """拆出最新交易日与前一交易日的 5 分钟 K 线。"""
    if mdf is None or len(mdf) < 1:
        return None, None
    import pandas as pd
    df = mdf.copy()
    tcol = "时间" if "时间" in df.columns else df.columns[0]
    df["_dt"] = pd.to_datetime(df[tcol], errors="coerce")
    df = df.dropna(subset=["_dt"]).sort_values("_dt")
    if df.empty:
        return None, None
    dates = df["_dt"].dt.date
    latest = dates.max()
    return df[dates == latest].reset_index(drop=True), df[dates < latest]


def _metrics(p, data, top_by):
    code = _pure(p.get("code", ""))
    name = p.get("name", "") or (top_by.get(code, {}) or {}).get("名称", "")
    try:
        mdf = data.minute(code, period="5")
    except Exception as e:
        log.warning("minute %s failed: %s", code, str(e)[:60])
        return None
    today, prev = _today_bars(mdf)
    if today is None or len(today) < 3:
        log.info("%s %s 9:30-9:45 分钟行情不足，跳过", code, name)
        return None
    first3 = today.head(3)
    open_px = _num(first3.iloc[0].get("开盘"))
    close15 = _num(first3.iloc[-1].get("收盘"))
    if open_px <= 0 or close15 <= 0:
        return None
    highs = [_num(r.get("最高", r.get("收盘"))) for _, r in first3.iterrows()]
    lows = [_num(r.get("最低", r.get("收盘"))) for _, r in first3.iterrows()]
    vols = [_num(r.get("成交量")) for _, r in first3.iterrows()]
    high15, low15 = max(highs), min(lows)
    vol15 = sum(vols)
    pct15 = close15 / open_px - 1.0
    vwap = (sum(_num(r.get("收盘")) * _num(r.get("成交量")) for _, r in first3.iterrows()) / vol15) if vol15 else close15
    close_pos = (close15 - low15) / (high15 - low15) if high15 > low15 else 0.5

    vol_ratio = None
    if prev is not None and len(prev) >= 3:
        pvols = [_num(v) for v in prev["成交量"]]
        avg = sum(pvols) / len(pvols) if pvols else 0.0
        if avg > 0:
            vol_ratio = (vol15 / len(first3)) / avg

    # 规则分（LLM 不可用时兜底）
    score = 0.0
    if pct15 > 0:
        score += 20
    if pct15 >= 0.01:
        score += 10
    if vol_ratio is not None:
        if vol_ratio >= 1.5:
            score += 25
        elif vol_ratio >= 1.0:
            score += 15
        elif vol_ratio < 0.6:
            score -= 10
    if close15 >= vwap:
        score += 15
    if close_pos >= 0.8:
        score += 10
    if low15 >= open_px * 0.995:
        score += 10

    t = top_by.get(code, {}) or {}
    return {
        "code": code, "name": name,
        "open": round(open_px, 3), "price_945": round(close15, 3),
        "pct15": round(pct15 * 100, 2),
        "high_pct": round((high15 / open_px - 1) * 100, 2),
        "low_pct": round((low15 / open_px - 1) * 100, 2),
        "close_pos": round(close_pos, 2),
        "above_vwap": close15 >= vwap,
        "vwap": round(vwap, 3),
        "vol_ratio": None if vol_ratio is None else round(vol_ratio, 2),
        "rule_score": round(score, 1),
        "technical": {
            "score": _num(t.get("score")),
            "mom5": t.get("mom5"), "mom20": t.get("mom20"),
            "vol_ratio": t.get("vol_ratio"), "near_high": t.get("near_high"),
            "prev_chg_pct": t.get("涨跌幅"),
        },
        "confidence": None, "reason": "",
    }


def plan_entries(picks: list, data, config: dict) -> list:
    """返回最多 entry_picks(默认2) 条入场建议。"""
    capital = float(config.get("capital", 300000))
    max_pct = float(config.get("max_position_pct", 0.2))
    entry_n = int(config.get("entry_picks", 2))
    top_path = ((config.get("logging", {}) or {}).get("picks_file")) or "logs/picks.json"
    top_by = {}
    try:
        import json
        if os.path.exists(top_path):
            pj = json.load(open(top_path, encoding="utf-8"))
            top_by = {_pure(x.get("代码", "")): x for x in (pj.get("top") or [])}
    except Exception as e:
        log.warning("读取 picks top 失败: %s", str(e)[:80])

    rows = []
    for p in picks:
        m = _metrics(p, data, top_by)
        if m:
            rows.append(m)
    if not rows:
        return []

    chosen = []
    try:
        client, llm = _client(config)
        payload = {
            "as_of": "09:45 Asia/Shanghai",
            "candidates": [{k: v for k, v in r.items() if k not in ("confidence", "reason")} for r in rows],
            "max_picks": entry_n,
        }
        resp = client.chat.completions.create(
            model=llm.get("model", "deepseek-v4-pro"),
            temperature=float(llm.get("temperature", 0.2)),
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": ENTRY_PROMPT},
                      {"role": "user", "content": __import__("json").dumps(payload, ensure_ascii=False)}],
        )
        parsed = __import__("json").loads(resp.choices[0].message.content or "{}")
        by_code = {r["code"]: r for r in rows}
        for item in parsed.get("picks", [])[:entry_n]:
            code = _pure(item.get("code", ""))
            if code in by_code:
                row = dict(by_code[code])
                row["confidence"] = _num(item.get("confidence"), 0.0)
                row["reason"] = str(item.get("reason", ""))[:200]
                chosen.append(row)
        if not chosen:
            log.warning("LLM 未返回有效入场选择，改用规则分兜底")
    except Exception as e:
        log.warning("入场 LLM 评分失败，改用规则分兜底: %s", str(e)[:120])

    if not chosen:
        ranked = sorted(rows, key=lambda r: r["rule_score"], reverse=True)[:entry_n]
        for r in ranked:
            row = dict(r)
            parts = ["15分钟 %+.2f%%" % row["pct15"]]
            if row.get("vol_ratio") is not None:
                parts.append("量比 %.2f" % row["vol_ratio"])
            parts.append("收盘位于日内 %.0f%% 位置" % (row["close_pos"] * 100))
            parts.append("站上分时均价" if row["above_vwap"] else "在分时均价下方")
            row["reason"] = "规则打分 %s：%s" % (row["rule_score"], "，".join(parts))
            chosen.append(row)

    entries = []
    for r in chosen[:entry_n]:
        price = float(r["price_945"])
        shares = int(capital * max_pct / price // 100 * 100) if price > 0 else 0
        if shares < 100:
            continue
        conf = r.get("confidence")
        hold_days = "5-10" if (conf or 0) >= 0.8 else ("3-7" if (conf or 0) >= 0.6 else "2-5")
        entries.append({
            "code": r["code"], "name": r["name"], "entry": round(price, 2),
            "shares": shares, "amount": round(shares * price, 2),
            "pct15": r["pct15"], "hold_days": hold_days,
            "confidence": conf, "reason": r.get("reason", ""),
            "vol_ratio": r.get("vol_ratio"),
        })
    return entries
