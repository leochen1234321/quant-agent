# 东方财富持仓抓取功能

## 功能说明

此功能可以从东方财富网页版自动抓取持仓数据，包括：
- 当前持仓股票列表
- 持仓数量、成本价、市值等信息
- 盈亏金额和盈亏比例
- 入场日期（从历史成交记录获取）

## 首次使用

1. 安装依赖：

```bash
pip install playwright
playwright install chromium
```

2. 首次登录（需要手动完成登录）：

```bash
python scripts/update_holdings.py --no-headless
```

浏览器会自动打开，请在浏览器中完成登录操作，登录成功后返回终端按回车键继续。

## 日常使用

登录状态会自动保存，后续可以直接使用无头模式更新：

```bash
python scripts/update_holdings.py
```

## 在代码中使用

```python
from src.data_pipeline.eastmoney_holdings import (
    update_holdings,
    load_holdings,
    get_holdings_codes,
)

# 更新持仓信息
update_holdings()

# 加载持仓配置
data = load_holdings()
holdings = data["holdings"]
watchlist = data["watchlist"]

# 获取所有股票代码
codes = get_holdings_codes()
```

## 配置文件

持仓数据保存在 `configs/holdings.json`，格式如下：

```json
{
  "description": "持仓信息配置文件 - 东方财富网页自动抓取更新",
  "last_update": "2026-05-08",
  "holdings": [
    {
      "code": "600000",
      "name": "浦发银行",
      "quantity": 1000,
      "entry_price": 10.5,
      "entry_date": "2026-01-15",
      "profit_amount": 500.0,
      "market_value": 11000.0,
      "profit_pct": 4.76
    }
  ],
  "watchlist": []
}
```

## 注意事项

1. 登录状态保存在 `data/browser_session/state.json`
2. 如果登录过期，使用 `--no-headless` 重新登录
3. 每次更新会保留原有的入场日期信息
4. 不会覆盖 watchlist 中的关注股票
