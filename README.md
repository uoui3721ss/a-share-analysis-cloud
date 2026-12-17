# A股 AI 选股系统 (astock-ai)

> 收盘后全市场扫描 -> 技术打分 Top30 -> 大模型结合宏观/个股新闻精选 -> 开盘后15分钟择时 -> 给出 2 只入场价与买入量。
> 输出为**AI 分析意见**，人工决策下单，盈亏自负。

## 流程
```
收盘后 (python main.py preselect)
  全市场(~2500只, 排除ST/停牌/北交所)
    -> 逐只拉日线(250交易日, 多源容错)
    -> 技术打分 -> Top30
    -> 宏观新闻 + 美股指数表现 + 个股新闻
    -> DeepSeek 精选 5 只
    -> 存 logs/picks.json + 微信

开盘后15分钟 (python main.py entry)
  读 5 只 -> 拉5分钟K线 -> 择时 -> 2只入场价+买入量 -> 微信
```

## 数据源
- 全市场快照：新浪 stock_zh_a_spot_sina
- 历史K线：腾讯 stock_zh_a_hist_tx（主）+ 新浪 + 东财（多源兜底）
- 个股新闻：东财 stock_news_em
- 宏观新闻：美联储/CNBC/WSJ/MarketWatch RSS + 美股道指/标普500/纳斯达克指数表现

## 用法
```bash
pip install -r requirements.txt
cp configs/config.example.yaml configs/config.yaml   # 改资金/比例
python main.py preselect        # 收盘后跑(约34分钟)
python main.py entry            # 次日开盘后15分钟跑
```

## 配置要点 (config.yaml)
- capital: 总资金
- max_position_pct: 单只最大占比
- top_candidates: 初筛数量(默认30)
- llm_picks / entry_picks: 精选/最终数量
- kline_days: 分析日线数(默认250)

## 定时任务 (VPS/Linux crontab)
```bash
# 交易日 15:30 收盘后扫描
30 15 * * 1-5 cd /opt/astock-ai && ./.venv/bin/python main.py preselect >> logs/cron.log 2>&1
# 交易日 09:45 开盘后15分钟
45 9 * * 1-5 cd /opt/astock-ai && ./.venv/bin/python main.py entry >> logs/cron.log 2>&1
# 交易日 10:00 复盘前一交易日尾盘隔夜推荐
10 10 * * 1-5 cd /opt/astock-ai && ./.venv/bin/python main.py overnight-review >> logs/cron.log 2>&1
# 交易日 14:50 生成两只尾盘隔夜模拟推荐（约1分15秒出结果，推微信）
50 14 * * 1-5 cd /opt/astock-ai && ./.venv/bin/python main.py overnight-pick >> logs/cron.log 2>&1
```

## 尾盘隔夜模拟策略
- 14:50 从最近一次全市场技术扫描结果中取候选（LLM 不可用时按技术分兜底出票，不空手），结合当日行情、宏观/个股新闻及美股指数表现，按技术分与新闻/隔夜风险分加权推荐2只。
- 下一交易日10:00以当天首根5分钟K线开盘价作为开盘退出估算价，写入收益、胜率与复盘结论。
- 结果保存在 `logs/overnight_picks/YYYY-MM-DD.json` 和对应的 `_review.json`。
- 只做纸面评估，不会自动下单；收益未扣佣金、印花税和滑点。美股数据不可用时会明确标记，不会伪造为中性信号。

## 总推荐股复盘（15:05，review-picks）
- 邮件标题「总推荐股复盘」，正文分两块：
  - **当日推荐股（当日日期）**：当日 09:30 推送的 5 只，按「昨收 → 收盘」算涨跌；
  - **往日推荐股**：此前复盘建议「继续持有」的股票，每条标明**最初推荐日期**与累计涨跌。
- 每只给出建议：**继续持有 / 平仓**（优先 LLM 判断；不可用时规则兜底：相对参考价跌幅 ≥ 5% → 平仓，否则继续持有）。
- 建议「继续持有」的股票会写入 `logs/analysis/holdings.json`，下一次复盘自动出现在「往日推荐股」；给出「平仓」后移出。
- 当日 5 只的收益与建议仍写入 `logs/analysis/recommendations.jsonl` + `stats.json`。

## 容器化部署 (Docker)
```bash
docker compose build
docker compose run --rm astock python main.py preselect   # 收盘扫描
docker compose run --rm astock python main.py entry       # 开盘择时
docker compose run --rm astock python main.py monitor     # 盘中监控
```
- **数据持久化**：`./logs`、`./data`、`./configs` 通过 volume 挂载，重建容器不丢数据
- **配置**：宿主提供 `configs/config.yaml`（含密钥），挂载进容器
- **定时任务**：见 `scripts/crontab-docker.example`（宿主 cron 触发 `docker compose run`）

## 风险提示
- 本系统输出为分析参考，非投资建议，不荐股、不承诺收益
- A股 T+1、涨跌停、政策影响大，实盘风险自负
- 程序化/量化交易需遵守监管要求


## 回归分析（每日复盘）

- `python main.py analyze-close` —— 每个交易日 **16:00**（收盘后 1 小时）：汇总当日推荐（15:30 preselect 的 5 只 + 14:50 overnight 的 2 只），用当日收盘/涨跌幅打分，输出 `logs/analysis/close_<date>.json`
- `python main.py analyze-open` —— 次日 **10:30**：取前一交易日推荐，用次日开盘价与 10:30 价格算收益，输出 `logs/analysis/open_<date>.json`
- 每次运行后重建 `logs/analysis/stats.json`：胜率、平均/中位收益、Pearson r、Spearman IC、OLS(slope/intercept/R²)

cron（工作日）：
```
0 16 * * 1-5  cd /opt/astock-ai && docker compose run --rm astock python main.py analyze-close
30 10 * * 1-5 cd /opt/astock-ai && docker compose run --rm astock python main.py analyze-open
```
