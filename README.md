# A股 AI 选股系统 (astock-ai)

> 收盘后全市场扫描 -> 技术打分 Top30 -> 大模型结合宏观/个股新闻精选 -> 开盘后15分钟择时 -> 给出 2 只入场价与买入量。
> 输出为**AI 分析意见**，人工决策下单，盈亏自负。

## 流程
```
收盘后 (python main.py preselect)
  全市场(~2500只, 排除ST/停牌/北交所)
    -> 逐只拉日线(250交易日, 多源容错)
    -> 技术打分 -> Top30
    -> 宏观新闻 + 个股新闻
    -> DeepSeek 精选 5 只
    -> 存 logs/picks.json + 微信

开盘后15分钟 (python main.py entry)
  读 5 只 -> 拉5分钟K线 -> 择时 -> 2只入场价+买入量 -> 微信
```

## 数据源
- 全市场快照：新浪 stock_zh_a_spot_sina
- 历史K线：腾讯 stock_zh_a_hist_tx（主）+ 新浪 + 东财（多源兜底）
- 个股新闻：东财 stock_news_em
- 宏观新闻：美联储/CNBC/WSJ/MarketWatch RSS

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
```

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
