"""当日推荐股5复盘（15:05）：当日 09:30 推送的 5 只，按「昨收 → 收盘」算涨跌幅。

复盘结果写入 recommendations.jsonl + stats.json（供累计统计），并推送邮件「当日推荐股5复盘」。
"""
import json
import logging
import os
import time
from datetime import date, datetime

from core import analysis
from core.astock_data import AStockData, normalize_code

log = logging.getLogger(__name__)


def _pure(code):
    return normalize_code(str(code)).zfill(6)


def _load_picks(cfg):
    path = ((cfg.get("logging", {}) or {}).get("picks_file")) or "logs/picks.json"
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log.warning("读取 picks.json 失败: %s", str(e)[:80])
        return None


def review_picks(cfg, notifier, today=None, data=None):
    day = today or date.today().isoformat()
    pj = _load_picks(cfg)
    if not pj or not pj.get("picks"):
        log.info("review_picks %s: 当日无精选记录", day)
        notifier.send("当日推荐股5复盘", "当日没有盘前精选记录（08:10 扫描可能未完成或失败）")
        return None
    ts_date = time.strftime("%Y-%m-%d", time.localtime(pj.get("ts", 0)))
    if ts_date != day:
        log.warning("review_picks: picks.json 日期 %s != %s（使用最新一份 picks）", ts_date, day)
    top_by = {_pure(x.get("代码", "")): x for x in (pj.get("top") or [])}
    spots = analysis._spot_map(data or AStockData())

    results = []
    for p in pj.get("picks", []):
        code = _pure(p.get("code", ""))
        name = p.get("name", "") or (top_by.get(code, {}) or {}).get("名称", "")
        t = top_by.get(code, {}) or {}
        ref = analysis._num(t.get("price"))
        price, chg = spots.get(code, (None, None))
        ret = ((price / ref - 1.0) * 100.0) if (price and ref) else None
        results.append({
            "code": code, "name": name, "price_ref": ref,
            "close": price, "close_chg_pct": chg,
            "return_pct": None if ret is None else round(ret, 4),
            "tech_score": analysis._num(t.get("score")),
            "confidence": p.get("confidence"),
            "reason": str(p.get("reason", ""))[:200],
        })

    valid = [x for x in results if x["return_pct"] is not None]
    lines = ["【当日推荐股5复盘】%s（基准：昨收 → 收盘）" % day]
    for x in results:
        if x["return_pct"] is None:
            lines.append("%s %s: 行情缺失" % (x["code"], x["name"]))
        else:
            lines.append("%s %s: 昨收 %.2f → 收盘 %.2f（%+.2f%%），技术分 %.0f" % (
                x["code"], x["name"], x["price_ref"], x["close"], x["return_pct"], x["tech_score"]))
    if valid:
        s = analysis.summarize([{"score": x["tech_score"], "ret": x["return_pct"]} for x in valid])
        wins = sum(1 for x in valid if x["return_pct"] > 0)
        lines.append("当日表现：胜率 %.0f%%（%d只）｜平均 %+.2f%%｜中位 %+.2f%%" % (
            wins / len(valid) * 100, len(valid), s["avg_return_pct"], s["median_return_pct"]))

    try:
        rows = [{
            "date": day, "source": "preselect", "kind": "close",
            "code": x["code"], "name": x["name"],
            "price_ref": x["price_ref"], "return_pct": x["return_pct"],
            "tech_score": x["tech_score"], "confidence": x["confidence"],
            "reviewed_at": datetime.now().astimezone().isoformat(),
        } for x in valid]
        if rows:
            analysis.record_reviews(cfg, rows)
    except Exception as exc:
        log.warning("写推荐台账失败: %s", str(exc)[:200])

    notifier.send("当日推荐股5复盘", "\n".join(lines))
    log.info("当日推荐股5复盘完成: %d 只有效", len(valid))
    return {"date": day, "valid": len(valid), "results": results}
