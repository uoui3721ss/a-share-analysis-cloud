"""每日推荐回归分析：收盘后(16:00)看当日推荐，次日开盘后(10:30)看昨日推荐。

数据落盘:
  logs/analysis/recommendations.jsonl   所有推荐记录（去重）
  logs/analysis/close_<date>.json       当日收盘分析
  logs/analysis/open_<date>.json        次日开盘后分析
  logs/analysis/stats.json              汇总统计（胜率 / 平均收益 / IC / 回归）
"""
import glob
import json
import logging
import math
import os
from datetime import date

import pandas as pd

from core.astock_data import AStockData, normalize_code

log = logging.getLogger(__name__)


def _dir(cfg):
    d = ((cfg.get("logging", {}) or {}).get("analysis_dir")) or "logs/analysis"
    os.makedirs(d, exist_ok=True)
    return d


def _pure(code):
    return normalize_code(code).zfill(6)


def _num(v, default=0.0):
    try:
        n = float(v)
        return n if pd.notna(n) else default
    except (TypeError, ValueError):
        return default


# ---------- 收集当日推荐 ----------
def collect_day(cfg, day):
    """把当天的 preselect(5只) 和 overnight(2只) 推荐汇总进 recommendations.jsonl"""
    d = _dir(cfg)
    recs_path = os.path.join(d, "recommendations.jsonl")
    existing = set()
    if os.path.exists(recs_path):
        with open(recs_path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    existing.add((r.get("date"), r.get("source"), r.get("code")))
                except Exception:
                    pass
    new = []

    # 1) 盘后精选 preselect
    picks_file = ((cfg.get("logging", {}) or {}).get("picks_file")) or "logs/picks.json"
    if os.path.exists(picks_file):
        try:
            with open(picks_file, encoding="utf-8") as f:
                pj = json.load(f)
            import time as _t
            ts_date = _t.strftime("%Y-%m-%d", _t.localtime(pj.get("ts", 0)))
            if ts_date == day:
                top = {_pure(x.get("代码", "")): x for x in (pj.get("top") or [])}
                for p in (pj.get("picks") or []):
                    code = _pure(p.get("code", ""))
                    t = top.get(code, {})
                    key = (day, "preselect", code)
                    if key in existing:
                        continue
                    new.append({
                        "date": day, "source": "preselect", "code": code,
                        "name": p.get("name", ""),
                        "price_ref": _num(t.get("price")),
                        "tech_score": _num(t.get("score")),
                        "confidence": _num(p.get("confidence")),
                        "chg_pct_at_pick": _num(t.get("涨跌幅")),
                        "reason": str(p.get("reason", ""))[:200],
                    })
        except Exception as e:
            log.warning("读取 preselect 失败: %s", e)

    # 2) 尾盘隔夜
    on_dir = ((cfg.get("overnight", {}) or {}).get("result_dir")) or "logs/overnight_picks"
    on_path = os.path.join(on_dir, day + ".json")
    if os.path.exists(on_path):
        try:
            with open(on_path, encoding="utf-8") as f:
                oj = json.load(f)
            for p in (oj.get("picks") or []):
                code = _pure(p.get("code", ""))
                key = (day, "overnight", code)
                if key in existing:
                    continue
                new.append({
                    "date": day, "source": "overnight", "code": code,
                    "name": p.get("name", ""),
                    "price_ref": _num(p.get("price_1450")),
                    "tech_score": _num(p.get("technical_score")),
                    "confidence": None,
                    "chg_pct_at_pick": _num(p.get("intraday_change_pct")),
                    "reason": str(p.get("reason", ""))[:200],
                })
        except Exception as e:
            log.warning("读取 overnight 失败: %s", e)

    if new:
        with open(recs_path, "a", encoding="utf-8") as f:
            for r in new:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    log.info("collect_day %s: 新增 %d 条推荐记录", day, len(new))
    return new


def _load_recs(cfg, day=None):
    path = os.path.join(_dir(cfg), "recommendations.jsonl")
    rows = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if day is None or r.get("date") == day:
                rows.append(r)
    return rows


# ---------- 行情工具 ----------
def _spot_map(data):
    """代码6位 -> (最新价, 涨跌幅%)"""
    try:
        sp = data.spot(refresh=True)
    except Exception as e:
        log.warning("spot 拉取失败: %s", e)
        return {}
    out = {}
    for _, r in sp.iterrows():
        code = _pure(r.get("代码", ""))
        out[code] = (_num(r.get("最新价")), _num(r.get("涨跌幅")))
    return out


def _price_at_1030(bars):
    """返回 (开盘价, 10:30 价)"""
    if bars is None or len(bars) == 0:
        return None, None
    df = bars.copy()
    tcol = "时间" if "时间" in df.columns else ("day" if "day" in df.columns else df.columns[0])
    dt = pd.to_datetime(df[tcol], errors="coerce")
    today = pd.Timestamp.now().date()
    df = df.assign(_dt=dt)
    df = df[df["_dt"].dt.date == today].sort_values("_dt")
    if df.empty:
        return None, None
    open_p = _num(df.iloc[0].get("开盘", df.iloc[0].get("open")))
    before = df[df["_dt"].dt.time <= pd.Timestamp("10:30").time()]
    if before.empty:
        return open_p, None
    last = before.iloc[-1]
    return open_p, _num(last.get("收盘", last.get("close")))


# ---------- 回归统计 ----------
def _pearson(x, y):
    n = len(x)
    if n < 2:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def _rank(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def _ols(x, y):
    """最小二乘：y = a + b*x，返回 slope/intercept/r2"""
    n = len(x)
    if n < 3:
        return {"slope": None, "intercept": None, "r2": None}
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx == 0:
        return {"slope": None, "intercept": None, "r2": None}
    b = sum((a - mx) * (c - my) for a, c in zip(x, y)) / sxx
    a = my - b * mx
    ss_tot = sum((c - my) ** 2 for c in y)
    ss_res = sum((c - (a + b * d)) ** 2 for d, c in zip(x, y))
    r2 = 1 - ss_res / ss_tot if ss_tot else None
    return {"slope": round(b, 4), "intercept": round(a, 4),
            "r2": None if r2 is None else round(r2, 4)}


def summarize(samples):
    """samples: [{'score': float, 'ret': float}] -> 胜率/均值/IC/回归"""
    xs = [s["score"] for s in samples if s.get("score") is not None and s.get("ret") is not None]
    ys = [s["ret"] for s in samples if s.get("score") is not None and s.get("ret") is not None]
    if not ys:
        return {"n": 0}
    rets = sorted(ys)
    mid = rets[len(rets) // 2] if len(rets) % 2 else (rets[len(rets) // 2 - 1] + rets[len(rets) // 2]) / 2
    n = len(ys)
    res = {
        "n": n,
        "win_rate_pct": round(sum(1 for v in ys if v > 0) / n * 100, 2),
        "avg_return_pct": round(sum(ys) / n, 3),
        "median_return_pct": round(mid, 3),
        "max_return_pct": round(max(ys), 3),
        "min_return_pct": round(min(ys), 3),
    }
    if len(xs) == n and n >= 3:
        res["pearson_r"] = None if _pearson(xs, ys) is None else round(_pearson(xs, ys), 4)
        res["spearman_ic"] = None if _pearson(_rank(xs), _rank(ys)) is None else round(_pearson(_rank(xs), _rank(ys)), 4)
        res["ols"] = _ols(xs, ys)
    return res


# ---------- 两个分析入口 ----------
def analyze_close(cfg, notifier, today=None, data=None):
    """16:00: 分析当日推荐（收盘表现）"""
    day = today or date.today().isoformat()
    new = collect_day(cfg, day)
    rows = _load_recs(cfg, day)
    if not rows:
        log.info("analyze_close %s: 当日无推荐记录", day)
        return None
    data = data or AStockData()
    spots = _spot_map(data)
    results = []
    for r in rows:
        code = r["code"]
        price, chg = spots.get(code, (None, None))
        ref = r.get("price_ref") or 0
        ret = ((price / ref - 1) * 100) if (price and ref) else None
        # preselect 的参考价=当日收盘价，故 ret_vs_ref 恒为0；当日口径用「当日涨跌幅」
        metric = chg if r.get("source") == "preselect" else ret
        results.append({**r, "close_price": price, "close_chg_pct": chg,
                        "ret_vs_ref_pct": None if ret is None else round(ret, 3),
                        "metric_pct": None if metric is None else round(metric, 3)})
    valid = [x for x in results if x.get("metric_pct") is not None]
    summary = summarize([{"score": x.get("tech_score"), "ret": x["metric_pct"]} for x in valid])
    report = {"date": day, "kind": "close", "count": len(results), "valid": len(valid),
              "summary": summary, "results": results}
    path = os.path.join(_dir(cfg), "close_" + day + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = ["【A股收盘分析 %s】当日推荐 %d 只，可评估 %d 只" % (day, len(results), len(valid))]
    for x in results:
        if x.get("metric_pct") is None:
            lines.append("%s %s: 缺行情" % (x["code"], x["name"]))
        elif x.get("source") == "preselect":
            lines.append("%s %s: 当日 %+.2f%%（收盘 %.2f，技术分 %.0f）" %
                         (x["code"], x["name"], x["metric_pct"], x["close_price"] or 0, x.get("tech_score") or 0))
        else:
            lines.append("%s %s: 14:50 %.2f → 收盘 %.2f（%+.2f%%，技术分 %.0f）" %
                         (x["code"], x["name"], x["price_ref"], x["close_price"] or 0,
                          x["metric_pct"], x.get("tech_score") or 0))
    if summary.get("n"):
        lines.append("当日表现：胜率 %.0f%%（%d只）｜平均 %+.2f%%｜中位 %+.2f%%" %
                     (summary["win_rate_pct"], summary["n"], summary["avg_return_pct"], summary["median_return_pct"]))
    lines.append("注：preselect 取「当日涨跌幅」，overnight 取「14:50→收盘」；这是事后归因，不是预测。")
    notifier.send("A股收盘分析 " + day, "\n".join(lines))
    log.info("analyze_close 完成 %s，写入 %s", day, path)
    return report


def analyze_open(cfg, notifier, today=None, data=None):
    """10:30: 分析昨日推荐（次日开盘一小时表现）"""
    day = today or date.today().isoformat()
    path = os.path.join(_dir(cfg), "recommendations.jsonl")
    if not os.path.exists(path):
        log.info("analyze_open: 还没有推荐记录")
        return None
    all_recs = _load_recs(cfg)
    prev_dates = sorted({r["date"] for r in all_recs if r["date"] < day})
    if not prev_dates:
        log.info("analyze_open %s: 没有更早的推荐", day)
        return None
    prev = prev_dates[-1]
    rows = [r for r in all_recs if r["date"] == prev]
    data = data or AStockData()
    results = []
    for r in rows:
        code, ref = r["code"], (r.get("price_ref") or 0)
        bars = None
        try:
            bars = data.minute(code, period="5")
        except Exception as e:
            log.warning("minute %s 失败: %s", code, e)
        open_p, p1030 = _price_at_1030(bars)
        ret_open = ((open_p / ref - 1) * 100) if (open_p and ref) else None
        ret_1030 = ((p1030 / ref - 1) * 100) if (p1030 and ref) else None
        intraday = ((p1030 / open_p - 1) * 100) if (p1030 and open_p) else None
        results.append({**r, "next_open": open_p, "price_1030": p1030,
                        "ret_open_pct": None if ret_open is None else round(ret_open, 3),
                        "ret_1030_pct": None if ret_1030 is None else round(ret_1030, 3),
                        "open_to_1030_pct": None if intraday is None else round(intraday, 3)})
    valid = [x for x in results if x["ret_1030_pct"] is not None]
    summary = summarize([{"score": x.get("tech_score"), "ret": x["ret_1030_pct"]} for x in valid])
    report = {"date": day, "pick_date": prev, "kind": "open_1030",
              "count": len(results), "valid": len(valid), "summary": summary, "results": results}
    out = os.path.join(_dir(cfg), "open_" + day + ".json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = ["【A股开盘一小时复盘】推荐日 %s，评估 %s 10:30" % (prev, day)]
    for x in results:
        if x["ret_1030_pct"] is None:
            lines.append("%s %s: 分钟行情不足" % (x["code"], x["name"]))
        else:
            lines.append("%s %s: 参考 %.2f → 开盘 %.2f (%+.2f%%) → 10:30 %.2f (%+.2f%%)" %
                         (x["code"], x["name"], x["price_ref"], x["next_open"], x["ret_open_pct"],
                          x["price_1030"], x["ret_1030_pct"]))
    if summary.get("n"):
        lines.append("10:30 胜率 %.0f%%（%d只）｜平均 %+.2f%%｜中位 %+.2f%%" %
                     (summary["win_rate_pct"], summary["n"], summary["avg_return_pct"], summary["median_return_pct"]))
    notifier.send("A股开盘一小时复盘 " + day, "\n".join(lines))
    log.info("analyze_open 完成 prev=%s day=%s", prev, day)
    return report


# ---------- 汇总统计（回归） ----------
def upsert_records(cfg, rows):
    """按 (date, source, code) 幂等写入 recommendations.jsonl（已存在则覆盖）。"""
    d = _dir(cfg)
    path = os.path.join(d, "recommendations.jsonl")
    existing = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                existing[(r.get("date"), r.get("source"), r.get("code"))] = r
    for r in rows or []:
        key = (r.get("date"), r.get("source"), r.get("code"))
        if key[0] and key[1] and key[2]:
            existing[key] = r
    with open(path, "w", encoding="utf-8") as f:
        for r in existing.values():
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    log.info("recommendations 更新 %d 条（累计 %d）", len(rows or []), len(existing))
    return len(existing)


def rebuild_stats(cfg):
    """从 recommendations.jsonl 汇总：胜率 / 平均 / 中位 / IC / 回归（由 3、5 复盘写入后调用）"""
    d = _dir(cfg)
    rows = [r for r in _load_recs(cfg) if r.get("return_pct") is not None]
    by_source = {}
    for src in ("preselect", "overnight"):
        sub = [r for r in rows if r.get("source") == src]
        s = summarize([{"score": r.get("tech_score"), "ret": r.get("return_pct")} for r in sub])
        s["n"] = len(sub)
        by_source[src] = s
    out = {"generated_at": pd.Timestamp.now().isoformat(), "by_source": by_source,
           "all": summarize([{"score": r.get("tech_score"), "ret": r.get("return_pct")} for r in rows])}
    with open(os.path.join(d, "stats.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    log.info("stats 已更新: %s", out.get("all"))
    return out


def record_reviews(cfg, rows):
    """写推荐记录并刷新 stats.json（复盘中调用）。"""
    upsert_records(cfg, rows)
    return rebuild_stats(cfg)
