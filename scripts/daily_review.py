"""每日复盘（14:55 跑）：复盘当日5只精选+2只入场，写报告文件 + 微信 + 自动判断是否需改进。"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from core.config import load_config
from core.astock_data import AStockData
from monitor.notifier import Notifier


def main():
    cfg = load_config()
    data = AStockData()
    spot = data.spot()
    spot["纯码"] = spot["代码"].astype(str).str.replace(r"^(sh|sz|bj)", "", regex=True)
    spot["最新价"] = pd.to_numeric(spot["最新价"], errors="coerce")
    spot["涨跌幅"] = pd.to_numeric(spot["涨跌幅"], errors="coerce")

    def get(code):
        r = spot[spot["纯码"] == code]
        return r.iloc[0] if len(r) else None

    today = time.strftime("%Y-%m-%d")
    pj = json.load(open("logs/picks.json", encoding="utf-8"))
    top_by = {str(x["代码"]).replace("sh", "").replace("sz", "").replace("bj", ""): x for x in pj.get("top", [])}
    picks = pj.get("picks", [])
    entry = json.load(open("logs/entry.json", encoding="utf-8")).get("entries", []) if os.path.exists("logs/entry.json") else []

    lines = ["# A股复盘 %s" % today, ""]
    rows = []
    for p in picks:
        code = p["code"]; t = top_by.get(code); r = get(code)
        if r is None or t is None:
            continue
        cost = float(t["price"]); now = float(r["最新价"]); ret = (now / cost - 1) * 100
        rows.append({"code": code, "name": p["name"], "cost": cost, "now": now,
                     "ret": ret, "today": float(r["涨跌幅"]), "conf": p["confidence"]})
    rows.sort(key=lambda x: -x["ret"])

    lines.append("## 5只精选（成本=前收，收益到今天）")
    for x in rows:
        lines.append("- %s %s: 成本%s 现价%s 收益%+.2f%% 信心%s" %
                     (x["code"], x["name"], x["cost"], x["now"], x["ret"], x["conf"]))

    lines.append("")
    lines.append("## 2只入场（浮盈）")
    entry_rows = []
    for e in entry:
        r = get(e["code"])
        if r is None:
            continue
        now = float(r["最新价"]); cost = e["entry"]; ret = (now / cost - 1) * 100; pnl = (now - cost) * e["shares"]
        entry_rows.append({"code": e["code"], "name": e["name"], "cost": cost, "now": now,
                           "ret": ret, "pnl": pnl, "hold": e["hold_days"]})
        lines.append("- %s %s: 入场%s 现价%s 收益%+.2f%% 浮盈%+.0f元 持%s" %
                     (e["code"], e["name"], cost, now, ret, pnl, e["hold_days"]))

    entry_codes = {e["code"] for e in entry}
    lines.append("")
    lines.append("## 未入场对比")
    for x in rows:
        if x["code"] not in entry_codes:
            lines.append("- %s %s: 收益%+.2f%%" % (x["code"], x["name"], x["ret"]))

    lines.append("")
    lines.append("## 改进判断")
    need, reasons = False, []
    if entry_rows:
        entry_avg = sum(x["ret"] for x in entry_rows) / len(entry_rows)
        other = [x["ret"] for x in rows if x["code"] not in entry_codes]
        other_avg = sum(other) / len(other) if other else 0.0
        lines.append("- 入场2只平均收益 %+.2f%% / 未入场平均 %+.2f%%" % (entry_avg, other_avg))
        if entry_avg < other_avg - 0.5:
            need = True
            reasons.append("入场明显跑输未入场（择时追高）")
        total_pnl = sum(x["pnl"] for x in entry_rows)
        lines.append("- 入场总浮盈 %+.0f元" % total_pnl)
        if total_pnl < 0:
            reasons.append("入场整体浮亏")
    if need or reasons:
        lines.append("- **结论：建议改进** — " + "；".join(reasons))
    else:
        lines.append("- 结论：暂无需改进（表现正常）")

    report = "\n".join(lines)
    os.makedirs("logs", exist_ok=True)
    rp = "logs/review_%s.md" % today
    open(rp, "w", encoding="utf-8").write(report)
    print(report)
    try:
        Notifier(cfg).send("A股复盘 %s" % today, report[:800])
    except Exception as ex:
        print("notify failed:", ex)
    print("REPORT_SAVED:", rp)


if __name__ == "__main__":
    main()
