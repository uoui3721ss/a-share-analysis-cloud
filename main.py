"""A股 AI 选股系统 —— 入口。

每日时间线（周一至周五，北京时间）:
  python main.py preselect            # 08:10: 全市场扫描 -> Top30 -> LLM精选5只（只存盘，不推送）
  python main.py push-picks           # 09:30: 推送「盘前精选股5」
  python main.py entry                # 09:45: 分析5只的量/价/形态 -> 选出2只 -> 「入场推荐股2」
  python main.py overnight-review     # 10:00: 复盘前日尾盘推荐2只 -> 「前日尾盘推荐股2复盘」
  python main.py overnight-pick       # 14:50: 尾盘推荐2只 -> 「尾盘推荐股2」
  python main.py review-picks         # 15:05: 总推荐股复盘（当日推荐股 + 往日继续持有）-> 「总推荐股复盘」
  python main.py preselect --limit 20 # 测试用: 只扫 20 只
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
from core.picks_review import review_picks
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


def _preselect_status_path(cfg):
    return (cfg.get("logging", {}) or {}).get("preselect_status_file", "logs/preselect_status.json")


def _write_preselect_status(cfg, status, *, reason=None, picked=None, scan_failed=None):
    path = _preselect_status_path(cfg)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    payload = {
        "date": time.strftime("%Y-%m-%d"),
        "ts": time.time(),
        "status": status,
        "reason": reason,
        "picked": picked,
        "scan_failed": scan_failed,
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _today_preselect_error(cfg):
    path = _preselect_status_path(cfg)
    try:
        with open(path, encoding="utf-8") as f:
            status = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if status.get("date") == time.strftime("%Y-%m-%d") and status.get("status") == "error":
        return str(status.get("reason") or "盘前扫描失败")
    return None


def do_preselect(cfg, notifier, limit=None):
    _write_preselect_status(cfg, "running")
    data = AStockData()
    scan_path = (cfg.get("logging", {}) or {}).get("scan_result", "logs/scan_result.json")
    top_n = int(cfg.get("top_candidates", 30))
    try:
        res, failed = full_market_scan(data, delay=float(cfg.get("scan_delay", 0.3)),
                                       limit=limit, save_path=scan_path)
    except Exception as exc:
        reason = "全市场扫描异常: %s" % str(exc).strip()[:240]
        _write_preselect_status(cfg, "error", reason=reason)
        log.exception("盘前全市场扫描失败")
        return
    if len(res) == 0:
        log.error("全市场扫描无结果，未生成精选")
        _write_preselect_status(cfg, "error", reason="全市场扫描无结果", picked=0, scan_failed=failed)
        return
    top = res.head(top_n).to_dict("records")
    log.info("Top%d 选出，进入 LLM 精选", len(top))

    try:
        news_fetcher = NewsFetcher(cfg)
        macro_news = news_fetcher.fetch()
        us_market = news_fetcher.us_market()
    except Exception as exc:
        reason = "新闻/宏观数据异常: %s" % str(exc).strip()[:240]
        _write_preselect_status(cfg, "error", reason=reason, picked=0, scan_failed=failed)
        log.exception("盘前新闻数据获取失败")
        return
    news_map = {}
    for r in top:
        try:
            news_map[r["代码"]] = _news_titles(data.stock_news(r["代码"], 3))
        except Exception:
            news_map[r["代码"]] = []
        time.sleep(0.2)

    dec = StockDecision(cfg)
    try:
        result = dec.pick(top, macro_news, news_map)
    except Exception as exc:
        detail = str(exc).strip() or exc.__class__.__name__
        if "402" in detail or "Insufficient Balance" in detail.lower():
            reason = "LLM 额度/余额不足（HTTP 402）"
        else:
            reason = "LLM 精选失败: %s" % detail[:240]
        _write_preselect_status(cfg, "error", reason=reason, picked=0, scan_failed=failed)
        log.exception("盘前 LLM 精选失败: %s", reason)
        try:
            notifier.send("盘前扫描失败", "【盘前扫描失败】%s\n全市场打分已完成，但今日未生成新的 picks.json。09:30/09:45 将不会发送旧日推荐。" % (
                time.strftime("%Y-%m-%d"),))
        except Exception:
            log.exception("发送盘前扫描失败通知失败")
        return

    picks_path = (cfg.get("logging", {}) or {}).get("picks_file", "logs/picks.json")
    os.makedirs(os.path.dirname(picks_path) or ".", exist_ok=True)
    with open(picks_path, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "top": top, "picks": result["picks"],
                   "market_view": result["market_view"], "us_market": us_market},
                  f, ensure_ascii=False, indent=2)

    _write_preselect_status(cfg, "ok", picked=len(result["picks"]), scan_failed=failed)

    log.info("盘前完成: Top%d -> 精选 %d 只（不推送，09:30 由 push-picks 推送）", len(top), len(result["picks"]))


def _pure6(code):
    s = str(code)
    return s[-6:] if s and s[-1].isdigit() else s


def do_push_picks(cfg, notifier):
    """09:30 推送「盘前精选股5」（读 08:10 preselect 存下的 picks.json）。"""
    picks_path = (cfg.get("logging", {}) or {}).get("picks_file", "logs/picks.json")
    today = time.strftime("%Y-%m-%d")
    title = "盘前精选股5"
    saved = None
    if os.path.exists(picks_path):
        try:
            with open(picks_path, encoding="utf-8") as f:
                saved = json.load(f)
        except Exception as e:
            log.warning("读取 picks.json 失败: %s", e)
    failure = _today_preselect_error(cfg)
    if not saved:
        notifier.send(title, "【盘前精选股5】%s\n今日没有盘前精选结果（%s）" % (today, failure or "08:10 扫描未完成或失败"))
        return
    ts_date = time.strftime("%Y-%m-%d", time.localtime(saved.get("ts", 0)))
    lines = ["【盘前精选股5】%s" % today, "大盘看法：%s" % (saved.get("market_view") or "-")]
    us = saved.get("us_market") or {}
    if us.get("summary"):
        lines.append(us["summary"])
    picks = saved.get("picks") or []
    if ts_date != today or not picks:
        lines.append("今日没有盘前精选结果（%s）" % (failure or "08:10 扫描未完成或失败"))
        notifier.send(title, "\n".join(lines))
        return
    top_by = {_pure6(x.get("代码", "")): x for x in (saved.get("top") or [])}
    for p in picks:
        code = _pure6(p.get("code", ""))
        price = (top_by.get(code) or {}).get("price")
        price_txt = ("%.2f" % price) if price else "-"
        lines.append("%s %s: 入选价 %s｜信心 %.0f%%｜%s" % (
            code, p.get("name", ""), price_txt, float(p.get("confidence") or 0) * 100, p.get("reason", "")))
    lines.append("09:45 将分析量价形态，从这 5 只中选出表现最好的 2 只（入场推荐股2）")
    notifier.send(title, "\n".join(lines))
    log.info("盘前精选推送完成: %d 只", len(picks))


def do_entry(cfg, notifier):
    data = AStockData()
    picks_path = (cfg.get("logging", {}) or {}).get("picks_file", "logs/picks.json")
    today = time.strftime("%Y-%m-%d")
    if not os.path.exists(picks_path):
        failure = _today_preselect_error(cfg) or "08:10 扫描未完成或失败"
        notifier.send("入场推荐股2", "【入场推荐股2】%s\n今日没有盘前精选结果（%s），本次无入场推荐" % (today, failure))
        return
    with open(picks_path, encoding="utf-8") as f:
        saved = json.load(f)
    picks = saved.get("picks", [])
    ts_date = time.strftime("%Y-%m-%d", time.localtime(saved.get("ts", 0)))
    if not picks or ts_date != today:
        failure = _today_preselect_error(cfg) or "08:10 扫描未完成或失败"
        notifier.send("入场推荐股2", "【入场推荐股2】%s\n今日没有盘前精选结果（%s），本次无入场推荐" % (today, failure))
        return
    entries = plan_entries(picks, data, cfg)
    entry_path = (cfg.get("logging", {}) or {}).get("entry_file", "logs/entry.json")
    os.makedirs(os.path.dirname(entry_path) or ".", exist_ok=True)
    with open(entry_path, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "picks": picks, "entries": entries}, f, ensure_ascii=False, indent=2)
    if not entries:
        notifier.send("入场推荐股2", "【入场推荐股2】%s\n9:30-9:45 行情不足或没有可评估的股票，本次无入场推荐" % time.strftime("%Y-%m-%d"))
        return
    lines = ["【入场推荐股2】%s（09:45 量价形态择优）" % time.strftime("%Y-%m-%d")]
    us_market = saved.get("us_market") or {}
    if us_market.get("summary"):
        lines.append(us_market["summary"])
    for e in entries:
        lines.append("%s %s: 入场价 %.2f 元｜%d 股（约 %.0f 元）｜15分钟 %+.2f%%"
                     % (_pure6(e["code"]), e["name"], e["entry"], e["shares"], e["amount"], e["pct15"]))
        if e.get("reason"):
            lines.append("  理由：%s" % e["reason"])
    notifier.send("入场推荐股2", "\n".join(lines))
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
    elif mode == "push-picks":
        do_push_picks(cfg, notifier)
    elif mode == "review-picks":
        review_picks(cfg, notifier)
    elif mode == "overnight-pick":
        pick_overnight(cfg, notifier)
    elif mode == "overnight-review":
        review_overnight(cfg, notifier)
    else:
        print("用法: python main.py [preselect|push-picks|entry|watch|overnight-pick|overnight-review|review-picks] [--limit N]")


if __name__ == "__main__":
    main()
