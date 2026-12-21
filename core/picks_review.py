"""总推荐股复盘（15:05）—— 当日推荐股 + 往日继续持有推荐股。

- 当日推荐股：当日 09:30 推送的 5 只，按「昨收 → 收盘」算涨跌幅；
- 往日推荐股：此前复盘给出「继续持有」的推荐（标明最初推荐日期、累计涨跌），
  直到某次复盘给出「平仓」建议才移出；状态存 logs/analysis/holdings.json；
- 每只附建议：继续持有 / 平仓（优先用 LLM 判断，不可用时按规则兜底：
  相对参考价跌幅 ≥ 5% → 平仓，否则继续持有）；
- 当日 5 只的复盘结果仍写入 recommendations.jsonl + stats.json，并推送邮件「总推荐股复盘」。
"""
import json
import logging
import os
import time
from datetime import date, datetime

from core import analysis
from core.astock_data import AStockData, normalize_code

log = logging.getLogger(__name__)

TITLE = "总推荐股复盘"

ADVICE_PROMPT = """你是A股短线交易顾问。现在是当日收盘后（15:05），请对以下股票逐只给出下一步建议：
- "hold"：继续持有（下一个交易日继续跟踪，纳入下次复盘）
- "close"：平仓（了结离场，不再纳入下次复盘）
判断要点：
- 结合当日涨跌、相对推荐参考价的累计涨跌、技术分、推荐时的理由；
- 短线纪律：亏损扩大（当日 ≤ -3% 或累计 ≤ -5%）、冲高回落/走弱 → 平仓；趋势保持、量价健康 → 继续持有；
- A股只能做多、T+1。
只输出 JSON：{"decisions":[{"code":"600519","advice":"hold","reason":"一句话理由"}]}
必须对输入中的每一只股票都给出结论，code 必须来自输入。"""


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


def _holdings_path(cfg):
    return os.path.join(analysis._dir(cfg), "holdings.json")


def _load_holdings(cfg):
    """读取「继续持有」持仓台账，返回 positions 列表。"""
    path = _holdings_path(cfg)
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
        if isinstance(obj, dict):
            return list(obj.get("positions") or [])
        return list(obj or [])
    except Exception as e:
        log.warning("读取 holdings.json 失败: %s", str(e)[:80])
        return []


def _save_holdings(cfg, positions):
    path = _holdings_path(cfg)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"updated": datetime.now().astimezone().isoformat(), "positions": positions},
                  f, ensure_ascii=False, indent=2)


def _norm_advice(v):
    s = str(v or "").strip().lower()
    if s in ("close", "平仓", "卖出", "sell", "exit"):
        return "close"
    if s in ("hold", "继续持有", "持有", "keep"):
        return "hold"
    return None


def _rule_advice(item):
    """LLM 不可用时的兜底建议：相对参考价跌幅 ≥ 5% → 平仓，否则继续持有。"""
    r = item.get("return_pct")
    if r is None:
        return {"advice": "hold", "reason": "行情缺失，暂按继续持有观察"}
    if r <= -5.0:
        return {"advice": "close", "reason": "跌幅超过 5%，按纪律止损平仓"}
    return {"advice": "hold", "reason": "未触发止损，继续持有观察"}


def _llm_advice(cfg, items, day):
    """调用 LLM 给出 继续持有/平仓 建议；不可用或失败时返回 {}（由规则兜底）。"""
    if not items:
        return {}
    llm = cfg.get("llm") or {}
    key = llm.get("api_key") or os.getenv(llm.get("api_key_env", "DEEPSEEK_API_KEY"), "")
    if not key:
        return {}
    try:
        from openai import OpenAI
        client = OpenAI(api_key=key, base_url=llm.get("base_url", "https://api.deepseek.com"),
                        timeout=int(llm.get("timeout_sec", 90)))
        payload = {"as_of": day + " 收盘", "items": [
            {k: it.get(k) for k in ("code", "name", "date", "rec_date", "hold_days", "price_ref", "close",
                                     "return_pct", "tech_score", "confidence", "reason")}
            for it in items]}
        resp = client.chat.completions.create(
            model=llm.get("model", "deepseek-v4-pro"),
            temperature=float(llm.get("temperature", 0.2)),
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": ADVICE_PROMPT},
                      {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        )
        parsed = json.loads(resp.choices[0].message.content or "{}")
        out = {}
        for d in parsed.get("decisions") or []:
            code = _pure(d.get("code", ""))
            adv = _norm_advice(d.get("advice"))
            if code and adv:
                out[code] = {"advice": adv, "reason": str(d.get("reason", ""))[:120]}
        return out
    except Exception as e:
        log.warning("LLM 建议失败，改用规则兜底: %s", str(e)[:120])
        return {}


def _advice_text(advice):
    return "继续持有" if advice == "hold" else "平仓"


def _hold_days(first_date, day):
    """已持仓天数 = 复盘日 - 最初推荐日（自然日）；日期无法解析时返回 None。"""
    try:
        d0 = datetime.strptime(str(first_date or "")[:10], "%Y-%m-%d").date()
        d1 = datetime.strptime(str(day or "")[:10], "%Y-%m-%d").date()
        return max(0, (d1 - d0).days)
    except Exception:
        return None


def _days_text(hd):
    return ("已持仓 %d 天" % hd) if hd is not None else "已持仓天数未知"


def review_picks(cfg, notifier, today=None, data=None):
    day = today or date.today().isoformat()
    pj = _load_picks(cfg)
    spots = analysis._spot_map(data or AStockData())

    # ---------- 当日推荐股 ----------
    today_items = []
    if pj and pj.get("picks"):
        ts_date = time.strftime("%Y-%m-%d", time.localtime(pj.get("ts", 0)))
        if ts_date != day:
            log.warning("review_picks: picks.json 日期 %s != %s（使用最新一份 picks）", ts_date, day)
        top_by = {_pure(x.get("代码", "")): x for x in (pj.get("top") or [])}
        for p in pj.get("picks", []):
            code = _pure(p.get("code", ""))
            name = p.get("name", "") or (top_by.get(code, {}) or {}).get("名称", "")
            t = top_by.get(code, {}) or {}
            ref = analysis._num(t.get("price"))
            price, chg = spots.get(code, (None, None))
            ret = ((price / ref - 1.0) * 100.0) if (price and ref) else None
            today_items.append({
                "kind": "today", "date": day,
                "rec_date": day, "hold_days": 0,
                "code": code, "name": name, "price_ref": ref,
                "close": price, "close_chg_pct": chg,
                "return_pct": None if ret is None else round(ret, 4),
                "tech_score": analysis._num(t.get("score")),
                "confidence": p.get("confidence"),
                "reason": str(p.get("reason", ""))[:200],
            })
    today_codes = {x["code"] for x in today_items}

    # ---------- 往日推荐股（此前建议「继续持有」的） ----------
    prev_positions = _load_holdings(cfg)
    hold_items = []
    for h in prev_positions:
        code = _pure(h.get("code", ""))
        if not code or code in today_codes:
            continue
        first_ref = analysis._num(h.get("first_ref"))
        price, chg = spots.get(code, (None, None))
        ret = ((price / first_ref - 1.0) * 100.0) if (price and first_ref) else None
        hd = _hold_days(h.get("first_date"), day)
        hold_items.append({
            "kind": "holding", "date": str(h.get("first_date", "")),
            "rec_date": str(h.get("first_date", "")), "hold_days": hd,
            "code": code, "name": h.get("name", ""), "price_ref": first_ref,
            "close": price, "close_chg_pct": chg,
            "return_pct": None if ret is None else round(ret, 4),
            "tech_score": h.get("tech_score"),
            "confidence": h.get("confidence"),
            "reason": h.get("reason", ""),
        })

    # ---------- 建议：继续持有 / 平仓 ----------
    all_items = today_items + hold_items
    llm_map = _llm_advice(cfg, all_items, day) if all_items else {}
    for it in all_items:
        d = llm_map.get(it["code"]) or _rule_advice(it)
        it["advice"] = d["advice"]
        it["advice_reason"] = d.get("reason", "")

    # ---------- 邮件正文 ----------
    lines = ["【%s】%s" % (TITLE, day)]

    lines.append("")
    lines.append("■ 当日推荐股（%s）" % day)
    if today_items:
        for i, x in enumerate(today_items, 1):
            if x["return_pct"] is None:
                lines.append("%d. %s %s（推荐日期 %s，%s）: 行情缺失｜建议：%s" % (
                    i, x["code"], x["name"], x.get("rec_date") or x.get("date") or day,
                    _days_text(x.get("hold_days")), _advice_text(x["advice"])))
            else:
                lines.append("%d. %s %s（推荐日期 %s，%s）: 昨收 %.2f → 收盘 %.2f（%+.2f%%），技术分 %.0f｜建议：%s" % (
                    i, x["code"], x["name"], x.get("rec_date") or x.get("date") or day,
                    _days_text(x.get("hold_days")), x["price_ref"], x["close"],
                    x["return_pct"], x["tech_score"], _advice_text(x["advice"])))
            if x.get("advice_reason"):
                lines.append("   理由：%s" % x["advice_reason"])
        valid = [x for x in today_items if x["return_pct"] is not None]
        if valid:
            s = analysis.summarize([{"score": x["tech_score"], "ret": x["return_pct"]} for x in valid])
            wins = sum(1 for x in valid if x["return_pct"] > 0)
            lines.append("当日表现：胜率 %.0f%%（%d只）｜平均 %+.2f%%｜中位 %+.2f%%" % (
                wins / len(valid) * 100, len(valid), s["avg_return_pct"], s["median_return_pct"]))
    else:
        lines.append("当日没有盘前精选记录（08:10 扫描可能未完成或失败）")

    lines.append("")
    lines.append("■ 往日推荐股（此前建议继续持有）")
    if hold_items:
        for i, x in enumerate(hold_items, 1):
            if x["return_pct"] is None:
                lines.append("%d. %s %s（推荐日期 %s，%s）: 行情缺失｜建议：%s" % (
                    i, x["code"], x["name"], x.get("rec_date") or x.get("date") or "",
                    _days_text(x.get("hold_days")), _advice_text(x["advice"])))
            else:
                lines.append("%d. %s %s（推荐日期 %s，%s）: 参考 %.2f → 收盘 %.2f（累计 %+.2f%%）｜建议：%s" % (
                    i, x["code"], x["name"], x.get("rec_date") or x.get("date") or "",
                    _days_text(x.get("hold_days")), x["price_ref"], x["close"],
                    x["return_pct"], _advice_text(x["advice"])))
            if x.get("advice_reason"):
                lines.append("   理由：%s" % x["advice_reason"])
    else:
        lines.append("无（暂无继续持有的往日推荐）")

    if all_items:
        n_hold = sum(1 for x in all_items if x["advice"] == "hold")
        n_close = len(all_items) - n_hold
        lines.append("建议汇总：继续持有 %d 只，平仓 %d 只" % (n_hold, n_close))

    # ---------- 写回台账 / 持仓状态 ----------
    valid = [x for x in today_items if x["return_pct"] is not None]
    try:
        rows = [{
            "date": day, "source": "preselect", "kind": "close",
            "code": x["code"], "name": x["name"],
            "price_ref": x["price_ref"], "return_pct": x["return_pct"],
            "tech_score": x["tech_score"], "confidence": x["confidence"],
            "advice": x.get("advice"), "advice_reason": x.get("advice_reason"),
            "reviewed_at": datetime.now().astimezone().isoformat(),
        } for x in valid]
        if rows:
            analysis.record_reviews(cfg, rows)
    except Exception as exc:
        log.warning("写推荐台账失败: %s", str(exc)[:200])

    prev_by_code = {_pure(h.get("code", "")): h for h in prev_positions}
    new_positions = []
    for it in all_items:
        if it.get("advice") != "hold":
            continue
        code = it["code"]
        prev = prev_by_code.get(code) or {}
        first_date = prev.get("first_date") or it.get("date") or day
        first_ref = analysis._num(prev.get("first_ref")) or analysis._num(it.get("price_ref"))
        new_positions.append({
            "code": code,
            "name": it.get("name") or prev.get("name", ""),
            "first_date": first_date,
            "first_ref": first_ref,
            "last_date": day,
            "last_close": it.get("close"),
            "last_return_pct": it.get("return_pct"),
            "tech_score": it.get("tech_score"),
            "confidence": it.get("confidence"),
            "reason": it.get("reason", ""),
            "last_advice_reason": it.get("advice_reason", ""),
        })
    try:
        _save_holdings(cfg, new_positions)
    except Exception as exc:
        log.warning("写 holdings.json 失败: %s", str(exc)[:200])

    notifier.send(TITLE, "\n".join(lines))
    log.info("%s完成: 当日 %d 只（有效 %d），往日 %d 只，继续持有 %d 只",
             TITLE, len(today_items), len(valid), len(hold_items),
             sum(1 for x in all_items if x.get("advice") == "hold"))
    return {"date": day, "valid": len(valid), "results": today_items,
            "holdings": hold_items}
