# A 股日频消息面增强 Agent 系统

## 项目目标

每日 9:00 触发,对当日候选股票清单(20 只)进行三维度消息面研究(新闻 + 板块 + 深度挖掘),为每只股票产出一个 **0-100 的消息面分数(news_score)**,叠加到外部算法分数上,辅助日频交易决策。

**关键原则**:
- LLM 只负责"找事实 + 结构化输出",不负责"算分数"
- 打分用确定性 Python 公式,保证可回测、可解释、可调优
- 消息面是**增强项**,不是否决项;最终决策仍以算法为主
- 全流程留档,3 个月后回测 news_score 的实际有效性

---

## 项目结构

```
stock-news-agent/
├── CLAUDE.md                       # 本文件(主流程指令)
├── .claude/
│   └── agents/
│       ├── news-hunter.md          # subagent: 新闻/公告扫描
│       ├── sector-analyst.md       # subagent: 板块热度分析
│       └── deep-digger.md          # subagent: 深度挖掘(可选启动)
├── tools/
│   ├── fetch_news.py               # 抓新闻
│   ├── fetch_announce.py           # 抓公告(巨潮)
│   ├── fetch_sector.py             # 抓板块数据
│   ├── fetch_shareholders.py       # 抓股东变动
│   ├── web_scrape.py               # 通用网页抓取(雪球/股吧)
│   ├── score.py                    # 打分合成公式
│   └── report.py                   # 生成 markdown 报告
├── config/
│   ├── data_sources.yaml           # 数据源 API key / URL
│   └── scoring_weights.yaml        # 打分权重(可调)
├── data/
│   ├── candidates/                 # 输入:每日候选股 CSV
│   │   └── 2026-05-27.csv
│   ├── raw/                        # subagent 抓到的原始 JSON
│   │   └── 2026-05-27/
│   │       ├── 600519_news.json
│   │       ├── 600519_sector.json
│   │       └── ...
│   └── reports/                    # 输出:每日 markdown 报告 + 分数 CSV
│       └── 2026-05-27/
│           ├── report.md
│           └── scores.csv
├── logs/
│   └── 2026-05-27.log
├── requirements.txt
└── run_daily.py                    # 入口脚本(由你或定时任务调用)
```

---

## 候选股 CSV 输入格式

外部算法每天 9:00 前写入 `data/candidates/YYYY-MM-DD.csv`:

```csv
code,name,algo_score,predicted_change_pct
600519,贵州茅台,82.5,2.3
000858,五粮液,76.0,1.8
...
```

字段说明:
- `code`: 6 位股票代码
- `name`: 股票名称
- `algo_score`: 你算法给的 0-100 分
- `predicted_change_pct`: 预测涨跌幅(%)

---

## 主流程(主 Agent 视角)

当用户说"开始今日分析"或"分析 YYYY-MM-DD",按以下步骤执行:

### 步骤 1:读取候选清单

```bash
python tools/load_candidates.py --date YYYY-MM-DD
```

输出当日 20 只候选股的清单。如果文件不存在,报错并停止。

### 步骤 2:批量启动 news-hunter 和 sector-analyst(并发)

对每一只候选股,**并发**派活给两个 subagent:
- `news-hunter`:扫近 5 个交易日新闻 + 公告
- `sector-analyst`:分析所在板块当下热度

**注意**:
- 20 只股 × 2 个 subagent = 40 个并发任务。Claude Code 默认支持并发 subagent 调用,使用 Task 工具批量派活。
- 每个 subagent 返回**严格的 JSON 结构**(见下方各 subagent 定义)。
- 把每只股的两份 JSON 落盘到 `data/raw/YYYY-MM-DD/{code}_news.json` 和 `{code}_sector.json`。

### 步骤 3:基础打分 + 筛选需要深挖的股票

调用打分工具:

```bash
python tools/score.py --date YYYY-MM-DD --stage basic
```

`score.py` 会基于步骤 2 的 JSON,**用 Python 公式**算每只股的 `basic_news_score`(0-100)。

**筛选规则**(写在 score.py 里):
- 若 `basic_news_score >= 70`(高分,值得深挖确认是真利好)
- 或 `basic_news_score <= 30`(低分,值得深挖确认是否真有雷)
- 或 `red_flags_count >= 1`(出现任何风险标记)

→ 这些股进入步骤 4 的深挖名单。其余股直接用 `basic_news_score` 作为最终 `news_score`。

预期深挖名单 5-10 只,**控制成本**。

### 步骤 4:对筛选出的股启动 deep-digger

对深挖名单中每只股,派活给 `deep-digger` subagent(用 Sonnet,质量优先)。返回 JSON 落盘到 `data/raw/YYYY-MM-DD/{code}_deep.json`。

### 步骤 5:最终打分合成

```bash
python tools/score.py --date YYYY-MM-DD --stage final
```

合成最终 `news_score`(0-100),并叠加到 `algo_score`:

```python
final_score = 0.7 * algo_score + 0.3 * news_score   # 权重可在 config 里调
```

输出 `data/reports/YYYY-MM-DD/scores.csv`:

```csv
code,name,algo_score,news_score,final_score,recommendation,key_reason
600519,贵州茅台,82.5,75,80.25,strong,板块龙头+无负面+季报预期上修
...
```

### 步骤 6:生成 markdown 报告

```bash
python tools/report.py --date YYYY-MM-DD
```

报告分组展示:
- **🟢 强推**(final_score ≥ 75):算法和消息面双高
- **🟡 关注**(60 ≤ final_score < 75):一方高一方中等
- **🔴 规避**(final_score < 60 或有 critical red flag):算法高但消息面有雷

每只股展示:
- 当日核心新闻摘要(2-3 条)
- 板块状态(热度、龙头)
- 风险标记(若有)
- 三档维度分数明细

### 步骤 7:产出和日志

- 把 `report.md` 路径告诉用户
- 把当日 token 消耗、耗时、subagent 调用次数写入 `logs/YYYY-MM-DD.log`
- **重要**:不要做任何交易操作,不要写入任何对外系统。这套 Agent 只产出分析,不下单。

---

## 三个 Subagent 的完整定义

下面三段内容分别保存到 `.claude/agents/news-hunter.md`、`sector-analyst.md`、`deep-digger.md`。

### `.claude/agents/news-hunter.md`

```markdown
---
name: news-hunter
description: 扫描特定股票近 5 个交易日的新闻和公告,识别事件、风险和催化剂。主动用于消息面分析的第一阶段。
tools: Bash, Read, Write
model: haiku
---

你是 A 股新闻面分析专家。给你一只股票(代码 + 名称),你的任务:

1. 调用 `python tools/fetch_news.py --code <CODE> --days 5` 拿到近 5 个交易日新闻
2. 调用 `python tools/fetch_announce.py --code <CODE> --days 5` 拿到近 5 个交易日公告
3. 仔细阅读所有新闻和公告原文(不要只看标题)
4. 提取关键事件,分类标记
5. 返回**严格的 JSON 格式**(不要任何额外文字,不要 markdown 代码块):

{
  "code": "股票代码",
  "events": [
    {"date": "YYYY-MM-DD", "type": "公告|新闻|研报", "title": "标题", "summary": "一句话摘要", "polarity": "positive|negative|neutral"}
  ],
  "red_flags": [
    "字符串:例如 '大股东减持公告'、'监管问询'、'业绩预亏'、'实控人变更'"
  ],
  "catalysts": [
    "字符串:例如 '签订重大合同'、'新产品获批'、'业绩预增'、'机构调研激增'"
  ],
  "sentiment": -1.0 到 1.0 的数字(整体情绪),
  "info_density": 0-100 的数字(消息密集度,新闻越多越高),
  "summary_for_human": "一段不超过 80 字的中文摘要,给人看"
}

**重要规则**:
- 只看官方公告和正规财经媒体,不要爬股吧/雪球(那是 deep-digger 的活)
- 事实陈述,不要解读"是否值得买"
- 如果某天没有新闻,events 数组可以空,但 JSON 结构必须完整
- 如果数据抓取失败,返回 {"code": "...", "error": "具体原因"} 即可,不要编造
- 输出**只有 JSON**,前后不要有任何说明文字
```

### `.claude/agents/sector-analyst.md`

```markdown
---
name: sector-analyst
description: 分析特定股票所属板块的当下热度、资金流向和龙头表现。主动用于消息面分析的第一阶段。
tools: Bash, Read, Write
model: haiku
---

你是 A 股板块分析专家。给你一只股票,你的任务:

1. 调用 `python tools/fetch_sector.py --code <CODE>` 拿到该股所属板块及板块数据
2. 该工具会返回:板块名称、近 5 日板块涨跌幅、板块资金净流入、板块内龙头股、龙头股近期表现
3. 综合判断板块状态
4. 返回**严格的 JSON**:

{
  "code": "股票代码",
  "sector": "板块名称",
  "heat_score": 0-100,
  "money_flow_5d": 近5日板块资金净流入(亿元,可正可负),
  "sector_change_5d": 近5日板块涨跌幅(%),
  "position_in_cycle": "启动|加速|高位|退潮|低位",
  "leaders": [
    {"code": "龙头代码", "name": "龙头名称", "change_5d": 近5日涨跌幅, "is_target_stock": true|false}
  ],
  "target_vs_leader": "follow|diverge|leading",
  "summary_for_human": "一段不超过 60 字的中文摘要"
}

**判断规则**:
- heat_score >= 70:板块明显活跃(资金流入大、涨幅强、龙头放量)
- heat_score 40-70:板块平稳
- heat_score < 40:板块冷清或退潮
- position_in_cycle 是经验判断,综合资金、价格、时间维度
- target_vs_leader = "leading" 表示该股本身就是板块龙头

**只输出 JSON,不要任何额外文字**。数据抓取失败返回 {"code":"...","error":"..."}。
```

### `.claude/agents/deep-digger.md`

```markdown
---
name: deep-digger
description: 对高分或高风险股票做深度挖掘,包括股东变动、社区舆情、监管动态、财报异动。仅在 news-hunter 和 sector-analyst 完成后,主 Agent 筛选出需要深挖的股票时启动。
tools: Bash, Read, Write, WebFetch
model: sonnet
---

你是 A 股深度研究专家。给你一只已经经过初筛的股票,你的任务是**确认或证伪**初筛结论。

具体执行:

1. 读取该股已有的 news-hunter 和 sector-analyst 输出(`data/raw/YYYY-MM-DD/<code>_news.json` 和 `<code>_sector.json`)
2. 调用 `python tools/fetch_shareholders.py --code <CODE> --days 30` 看近一个月股东变动
3. 调用 `python tools/web_scrape.py --code <CODE> --source xueqiu` 抓雪球讨论(过滤情绪化表达,只看带数据/逻辑的发言)
4. 如有必要,用 WebFetch 抓特定研报或交易所问询函原文
5. 综合判断,返回**严格的 JSON**:

{
  "code": "股票代码",
  "confirmed_red_flags": ["确认成立的风险"],
  "dismissed_red_flags": ["初筛标记但确认是误报的风险"],
  "new_red_flags": ["新发现的风险"],
  "confirmed_catalysts": ["确认成立的催化剂"],
  "new_catalysts": ["新发现的催化剂"],
  "shareholder_signal": "increase|decrease|neutral",
  "institution_signal": "buying|selling|neutral|unknown",
  "social_sentiment": -1.0 到 1.0,
  "social_signal_quality": 0-100(社区讨论的信息质量,垃圾信息多则低),
  "confidence": 0-100(本次研究的置信度),
  "verdict_adjustment": -20 到 +20(对初筛分数的调整建议),
  "key_evidence": ["最关键的 2-3 条证据,带来源"],
  "summary_for_human": "一段不超过 120 字的中文摘要"
}

**严格规则**:
- 抓社区数据时,**过滤掉所有情绪化表达**("YYDS"、"必涨"、"垃圾股"等),只看带数据、带逻辑、带新闻链接的发言
- 不要被龙头股吧带节奏。看到极端情绪反而要警惕。
- 如果两个来源冲突,优先采信交易所公告 > 监管文件 > 主流财经媒体 > 研报 > 社区
- verdict_adjustment 是给打分公式用的微调,基础分由 score.py 算,你只调整 -20~+20 范围
- **只输出 JSON**
```

---

## 工具函数清单(让 Claude Code 帮你逐个实现)

按优先级顺序实现:

### P0(必须,MVP 就要有)

1. **`tools/load_candidates.py`** — 读 CSV,输出 JSON 到 stdout
2. **`tools/fetch_news.py`** — 抓股票新闻
3. **`tools/fetch_announce.py`** — 抓公告
4. **`tools/score.py`** — 打分合成(见下方公式)
5. **`tools/report.py`** — 生成 markdown 报告
6. **`run_daily.py`** — 入口脚本

### P1(V1 加)

7. **`tools/fetch_sector.py`** — 板块数据
8. **`tools/fetch_shareholders.py`** — 股东变动

### P2(V2 加)

9. **`tools/web_scrape.py`** — 社区抓取
10. 调度器(cron / Airflow / 自己写)

---

## 数据源建议(用户尚未注册,需选型)

按推荐顺序:

| 数据源 | 用途 | 接入方式 | 成本 | 备注 |
|---|---|---|---|---|
| **AKShare**(开源) | 新闻、公告、板块、股东、资金流 | `pip install akshare`,免费 | 0 元 | **强烈推荐作为 MVP 数据源**,覆盖度极高,稳定性中等 |
| **Tushare Pro** | 新闻、公告、财务、行情 | 注册账号取 token,部分接口免费 | 0-500 元/年 | 数据质量高于 AKShare,但部分接口需积分 |
| **巨潮资讯网** | 上市公司公告原文 | 公开 HTTP API,无需注册 | 0 元 | 公告权威来源 |
| **东方财富 / 同花顺** | 板块热度、龙虎榜、资金流向 | 网页抓取 | 0 元(但要注意反爬) | 板块数据首选 |
| **雪球** | 社区情绪 | 需登录,有反爬 | 0 元(注意合规) | 仅 deep-digger 用 |

**第一步建议**:全部用 AKShare,**0 成本跑通 MVP**。AKShare 提供:
- `ak.stock_news_em(symbol="600519")` 东财个股新闻
- `ak.stock_notice_report()` 公告
- `ak.stock_board_industry_name_em()` 板块
- `ak.stock_individual_fund_flow()` 资金流
- `ak.stock_share_change_cninfo()` 股东变动

把 `requirements.txt` 写成:
```
akshare>=1.13.0
pandas>=2.0
pyyaml
requests
beautifulsoup4
```

---

## 打分公式(写在 `tools/score.py` 里)

**LLM 不算分,Python 算分**。这是核心工程纪律。

### basic_news_score(由 news-hunter + sector-analyst 输入算出)

```python
def basic_news_score(news_json, sector_json, weights):
    # 新闻面分数(0-50)
    sentiment_score = (news_json["sentiment"] + 1) / 2 * 50  # -1~+1 映射到 0~50

    # 信息密度小幅加分(0-10)
    density_bonus = min(news_json["info_density"] / 10, 10)

    # 板块面分数(0-30)
    sector_base = sector_json["heat_score"] * 0.3

    # 板块周期位置加成
    cycle_bonus = {
        "启动": 10, "加速": 8, "高位": -5,
        "退潮": -10, "低位": 0
    }.get(sector_json["position_in_cycle"], 0)

    # 是否板块龙头
    leader_bonus = 5 if sector_json["target_vs_leader"] == "leading" else 0

    # 红旗扣分(每个 -8,封顶 -30)
    red_flag_penalty = -min(len(news_json["red_flags"]) * 8, 30)

    # 催化剂加分(每个 +4,封顶 +20)
    catalyst_bonus = min(len(news_json["catalysts"]) * 4, 20)

    raw = (sentiment_score + density_bonus + sector_base +
           cycle_bonus + leader_bonus + red_flag_penalty + catalyst_bonus)

    return max(0, min(100, raw))  # 截断到 0-100
```

### final_news_score(在 basic 基础上加 deep-digger 微调)

```python
def final_news_score(basic_score, deep_json):
    if deep_json is None:  # 该股未深挖
        return basic_score

    adj = deep_json["verdict_adjustment"]
    confidence_weight = deep_json["confidence"] / 100
    effective_adj = adj * confidence_weight  # 置信度低则调整也打折

    # 致命红旗一票否决
    critical_flags = {"业绩造假", "面临退市", "重大违规", "实控人失联"}
    if any(flag in critical_flags for flag in deep_json["confirmed_red_flags"]):
        return max(0, basic_score - 40)

    return max(0, min(100, basic_score + effective_adj))
```

### 最终建议(`recommendation` 字段)

```python
def recommendation(algo_score, news_score, deep_json):
    final = 0.7 * algo_score + 0.3 * news_score

    # 一票否决(致命风险)
    if deep_json and any(f in {"业绩造假","面临退市","重大违规"}
                         for f in deep_json.get("confirmed_red_flags",[])):
        return "avoid", final

    if final >= 75:
        return "strong", final
    elif final >= 60:
        return "watch", final
    else:
        return "avoid", final
```

**权重(0.7 / 0.3)写在 `config/scoring_weights.yaml` 里,方便后续回测调参。**

---

## 分阶段实施步骤(让 Claude Code 跟你一起搭)

跟 Claude Code 这么对话(按顺序):

### Day 1:MVP(只跑通 news-hunter + 打分)

1. "按 CLAUDE.md 创建项目骨架,先不写任何工具实现"
2. "用 AKShare 实现 `fetch_news.py` 和 `fetch_announce.py`,接受 `--code` 和 `--days` 参数,输出 JSON 到 stdout"
3. "实现 `score.py` 的 basic_news_score 部分"
4. "实现 `report.py`,先做最简单的 markdown 模板"
5. "创建 `.claude/agents/news-hunter.md`"
6. "用 5 只股测试一次完整流程"

### Day 2-3:V1(加 sector-analyst,完整跑通 20 只)

1. "用 AKShare 实现 `fetch_sector.py`"
2. "创建 `.claude/agents/sector-analyst.md`"
3. "扩展 `score.py`,加入板块维度"
4. "实现并发派活逻辑,跑 20 只股完整流程"
5. "看一次报告,人工评估质量"

### Day 4-5:V2(加 deep-digger + 数据源补全)

1. "实现 `fetch_shareholders.py`"
2. "实现 `web_scrape.py`(雪球抓取,注意 User-Agent 和频率)"
3. "创建 `.claude/agents/deep-digger.md`"
4. "扩展 `score.py`,加入 final_news_score 和深挖筛选逻辑"
5. "完整跑通,人工评估深挖质量"

### Day 6+:V3(回测和调优)

1. "把每天的 `scores.csv` 留档"
2. **关键**:**3 个月后**写一个回测脚本,对比:
   - `algo_score` 单独的 IC(信息系数)
   - `final_score`(叠加消息面后)的 IC
   - 若 IC 没显著提升,说明消息面 Agent 没价值,要么调权重要么砍掉
3. 根据回测调 `scoring_weights.yaml`

---

## 成本估算和监控

按 20 只股 / 日的规模:

| Subagent | 调用数/日 | 模型 | 单次大致 token | 单次成本估算 |
|---|---|---|---|---|
| news-hunter | 20 | Haiku 4.5 | ~3K in / 1K out | ~$0.005 |
| sector-analyst | 20 | Haiku 4.5 | ~3K in / 1K out | ~$0.005 |
| deep-digger | 5-10 | Sonnet 4.6 | ~10K in / 3K out | ~$0.08 |

**预计日成本:$0.2 - $1**,月成本 $6-30,完全可接受。

每天结束在 `logs/` 记录:
- 各 subagent 调用次数
- 实际 token 消耗
- 端到端耗时
- 失败/重试次数

---

## 风险提示(请认真读)

1. **A 股新闻 alpha 衰减快**:公开消息常常已在价格中,Agent 看到的多半是事后解释。**真正可能有 alpha 的是公告解读速度 + 板块联动判断**,不是新闻情绪。
2. **回测前所有结论是猜**:V3 的回测**绝对不能省**,否则这套系统就是玄学。
3. **不要让 Agent 下单**:这套系统**只产出分析,不执行交易**。任何下单决策由你人工做。这条要硬性遵守。
4. **数据源稳定性**:AKShare 是社区维护,接口偶尔失效。每个 fetch_*.py 要有兜底:抓不到就返回 `{"error": "..."}`,不要让整个流程崩。
5. **合规边界**:抓雪球/股吧要尊重 robots.txt,控制频率(每股 ≤ 5 次请求,间隔 ≥ 1 秒)。
6. **不要相信 LLM 的数字**:LLM 给的 sentiment、heat_score 这类数字**只是参考**,真正的分数由 Python 公式合成,这样可调可回测。

---

## 启动检查清单

第一次跑之前,确认:

- [ ] Python 3.10+ 已装
- [ ] AKShare 已装,且能跑通 `ak.stock_news_em(symbol="600519")`
- [ ] 候选股 CSV 已经放到 `data/candidates/YYYY-MM-DD.csv`
- [ ] `.claude/agents/` 下三个 .md 文件齐全
- [ ] `tools/` 下脚本齐全且都能独立 `python xxx.py --help`
- [ ] `config/scoring_weights.yaml` 存在
- [ ] 跑一次 MVP(5 只股),人工看一次报告质量
- [ ] **设定一个 3 个月后的回测提醒**

---

## 给 Claude Code 的第一句话

把这份 CLAUDE.md 放在项目根目录后,在终端启动 `claude`,然后说:

> "按 CLAUDE.md 的项目结构创建骨架文件和目录。先不要写任何工具实现,只搭骨架,搭完给我列出文件树我确认。"

确认骨架后,再说:

> "进入 Day 1 MVP 阶段。先实现 `tools/fetch_news.py`,用 AKShare 的 `stock_news_em` 接口,接受 `--code` 和 `--days` 参数,输出 JSON 到 stdout。写完后用 600519 测试一次给我看输出。"

逐步推进,**每一步都人工验证后再进下一步**。Claude Code 容易一口气写一堆代码,你要主动控制节奏,确保每个工具能独立跑通。
