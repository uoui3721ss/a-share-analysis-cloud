"""A股 AI 选股系统 —— 入口。

两个模式:
  python main.py preselect            # 收盘后: 全市场扫描 -> Top30 -> LLM精选5只 -> 存结果+微信
  python main.py preselect --limit 20 # 测试用: 只扫 20 只
  python main.py entry                # 开盘后15分钟: 读5只 -> 择时 -> 2只入场参数 -> 微信
  python main.py overnight-pick       # 14:50: 尾盘隔夜模拟推荐2只
  python main.py overnight-review    # 10:00: 复盘前一交易日推荐
"""
import os
import sys
import json
import time
import logging
from core.config import load_config
from core.astock_data import AStockData
from core.screener import full_market_scan
from core.news_macro import NewsFetcher
from core.stock_decision import StockDecision
from core.entry_planner import plan_entries
from core.overnight import pick_overnight, review_overnight
from core.analysis import analyze_close, analyze_open, rebuild_stats
from monitor.notifier import Notifier

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")


def _news_titles(df):
    if df is None or len(df) == 0:
        return []
    for col in ("新闻标题", "title", "标题"):
        if col in df.columns:
            return df[col].astype(str).tolist()
    return df.iloc[:, -1].astype(str).tolist()


def do_preselect(cfg, notifier, limit=None):
    data = AStockData()
    scan_path = (cfg.get("logging", {}) or {}).get("scan_result", "logs/scan_result.json")
    top_n = int(cfg.get("top_candidates", 30))
    res, failed = full_market_scan(data, delay=float(cfg.get("scan_delay", 0.3)),
                                   limit=limit, save_path=scan_path)
    if len(res) == 0:
        notifier.send("A股盘前", "全市场扫描无结果")
        return
    top = res.head(top_n).to_dict("records")
    log.info("Top%d 选出，进入 LLM 精选", len(top))

    news_fetcher = NewsFetcher(cfg)
    macro_news = news_fetcher.fetch()
    us_market = news_fetcher.us_market()
    news_map = {}
    for r in top:
        try:
            news_map[r["代码"]] = _news_titles(data.stock_news(r["代码"], 3))
        except Exception:
            news_map[r["代码"]] = []
        time.sleep(0.2)

    dec = StockDecision(cfg)
    result = dec.pick(top, macro_news, news_map)

    picks_path = (cfg.get("logging", {}) or {}).get("picks_file", "logs/picks.json")
    os.makedirs(os.path.dirname(picks_path) or ".", exist_ok=True)
    with open(picks_path, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "top": top, "picks": result["picks"],
                   "market_view": result["market_view"], "us_market": us_market},
                  f, ensure_ascii=False, indent=2)

    lines = ["【A股盘前 · LLM精选】", "大盘看法: " + (result["market_view"] or "-")]
    lines.append(us_market.get("summary", "美股行情缺失，未纳入情绪判断"))
    for p in result["picks"]:
        lines.append("%s %s 信心%.0f%% — %s" % (p["code"], p["name"], p["confidence"] * 100, p["reason"]))
    lines.append("开盘后15分钟再给入场价和量")
    notifier.send("A股盘前精选", "\n".join(lines))
    log.info("盘前完成: Top%d -> 精选 %d 只", len(top), len(result["picks"]))


def do_entry(cfg, notifier):
    data = AStockData()
    picks_path = (cfg.get("logging", {}) or {}).get("picks_file", "logs/picks.json")
    if not os.path.exists(picks_path):
        notifier.send("A股开盘", "没有盘前精选结果，请先跑 preselect")
        return
    with open(picks_path, encoding="utf-8") as f:
        saved = json.load(f)
    picks = saved.get("picks", [])
    if not picks:
        notifier.send("A股开盘", "盘前无精选")
        return
    entries = plan_entries(picks, data, cfg)
    entry_path = (cfg.get("logging", {}) or {}).get("entry_file", "logs/entry.json")
    os.makedirs(os.path.dirname(entry_path) or ".", exist_ok=True)
    with open(entry_path, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "picks": picks, "entries": entries}, f, ensure_ascii=False, indent=2)
    if not entries:
        notifier.send("A股开盘", "开盘15分钟内无符合入场条件的票")
        return
    lines = ["【A股开盘 · 入场参数】"]
    us_market = saved.get("us_market") or {}
    if us_market.get("summary"):
        lines.append(us_market["summary"])
    for e in entries:
        lines.append("%s %s\n  入场价 %.2f | 买入 %d 股 (约 %.0f 元) | 15分钟 %+.2f%%"
                     % (e["code"], e["name"], e["entry"], e["shares"], e["amount"], e["pct15"]))
    notifier.send("A股开盘入场", "\n".join(lines))
    log.info("开盘择时完成: %d 只入场", len(entries))


def do_watch(cfg, args):
    from core import watchlist
    path = cfg.get("watchlist_file", "data/watchlist.json")
    sub = args[1] if len(args) > 1 else "list"
    if sub == "add" and len(args) > 2:
        watchlist.add_watch(args[2], path)
        print("已加自选:", args[2])
    elif sub == "buy" and len(args) > 4:
        watchlist.add_holding(args[2], "", int(args[3]), float(args[4]), path)
        print("已记持仓:", args[2], args[3], "股 @", args[4])
    elif sub == "remove" and len(args) > 2:
        watchlist.remove_watch(args[2], path)
        print("已移除自选:", args[2])
    elif sub == "sell" and len(args) > 2:
        watchlist.remove_holding(args[2], path)
        print("已清持仓:", args[2])
    else:
        d = watchlist.load(path)
        print("自选:", d["watch"])
        print("持仓:", d["holdings"])


def do_monitor(cfg, notifier):
    from core.intraday_monitor import monitor_once
    data = AStockData()
    rules = cfg.get("monitor", {})
    monitor_once(data, notifier, cfg.get("watchlist_file", "data/watchlist.json"), rules)


def main():
    cfg = load_config()
    notifier = Notifier(cfg)
    args = sys.argv[1:]
    mode = args[0] if args else "preselect"
    limit = None
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])
    if mode == "preselect":
        do_preselect(cfg, notifier, limit=limit)
    elif mode == "entry":
        do_entry(cfg, notifier)
    elif mode == "watch":
        do_watch(cfg, args)
    elif mode == "monitor":
        do_monitor(cfg, notifier)
    elif mode == "overnight-pick":
        pick_overnight(cfg, notifier)
    elif mode == "overnight-review":
        review_overnight(cfg, notifier)
    elif mode == "analyze-close":
        analyze_close(cfg, notifier)
        rebuild_stats(cfg)
    elif mode == "analyze-open":
        analyze_open(cfg, notifier)
        rebuild_stats(cfg)
    else:
        print("用法: python main.py [preselect|entry|watch|monitor|overnight-pick|overnight-review|analyze-close|analyze-open] [--limit N]")


if __name__ == "__main__":
    main()
