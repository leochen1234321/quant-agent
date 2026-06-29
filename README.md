# A股日频量化交易系统

基于 LightGBM + Alpha158 特征的截面排序选股系统。

## 设计原则

- **截面排序**：5000股票横截面提供高信噪比
- **Walk-forward验证**：严格防止未来信息泄漏
- **滚动平滑**：降低预测波动，控制换手率
- **交易成本**：双边0.1%手续费 + 0.1%滑点

## 项目结构

```
quant-agnet/
├── data/
│   ├── raw/                   # 原始数据
│   ├── processed/             # 处理后的特征数据
│   ├── online/                # 在线推理输出
│   └── benchmark/             # 基准数据
├── configs/
│   ├── holdings.json          # 持仓配置文件
│   └── inference_config.yaml  # 策略参数配置
├── src/
│   ├── data_pipeline/         # 数据处理管道
│   ├── inference/             # 在线推理模块
│   └── backtest/              # 回测引擎
├── models/                    # 训练好的模型
├── reports/                   # 回测报告
└── requirements.txt
```

## 快速开始

### 安装依赖

```bash
pip install -r requirements.txt
```

### 配置说明

策略参数配置文件：`configs/inference_config.yaml`

```yaml
# 持仓管理
target_positions: 20      # 目标持仓数量
min_hold_days: 10         # 最小持仓天数（自然日）

# 预测平滑
rolling_window: 3         # Score平滑滚动窗口（越大越稳定，换手率越低）

# 调仓频率
rebalance_freq: weekly    # 调仓频率: daily/weekly/monthly
```

### 股票过滤

系统自动过滤以下股票：
- **北交所**：920xxx, 8xxxx, 4xxxx
- **科创板**：688xxx
- **创业板**：300xxx, 301xxx

## 核心操作

### 1. 数据更新

更新最新的行情数据：

```bash
python -m src.inference.data_updater
```

### 2. 模型训练

训练 LightGBM 回归模型：

```bash
python -m src.models.train_model
```

输出：
- `models/regression_model.txt` - 模型文件
- `models/feature_importance.csv` - 特征重要性

### 3. 回测验证

#### 单配置回测

使用当前配置进行回测：

```bash
python -m src.backtest.backtest_engine
```

#### 超参数网格搜索

搜索最佳参数组合：

```bash
python -m src.backtest.grid_search
```

测试参数：
- 持仓数量：10, 15, 20
- 平滑窗口：3, 5, 10
- 最小持仓：3, 5, 10

输出结果按年化收益率和夏普比率排序。

### 4. 每日推理

生成调仓建议：

```bash
# 常规运行
python -m src.inference.daily_inference

# 强制更新数据
python -m src.inference.daily_inference --force-update

# 自定义参数
python -m src.inference.daily_inference --target-positions 15 --rolling-window 5
```

输出：
- `data/online/report_YYYYMMDD.txt` - 调仓报告
- `data/online/prediction_YYYYMMDD.parquet` - 预测结果

### 5. 调仓操作说明

**重要**：调仓频率需要用户自行控制。

- **每周一运行一次**：对应 `rebalance_freq: weekly`
- **每个交易日运行**：对应 `rebalance_freq: daily`

回测表明，每周调仓显著优于每日调仓（年化收益 36.76% vs 9.07%）。

## 当前最优参数

根据网格搜索结果，当前最优配置：

| 参数 | 值 | 说明 |
|------|-----|------|
| target_positions | 20 | 持仓20只股票 |
| rolling_window | 3 | 3日滚动平滑 |
| min_hold_days | 10 | 最小持仓10天 |
| rebalance_freq | weekly | 每周调仓一次 |

回测表现（测试集）：
- 年化收益率：36.76%
- 夏普比率：1.32
- 最大回撤：-18.42%
- 平均换手率：24.01%

## 持仓管理

### 更新持仓配置

编辑 `configs/holdings.json`：

```json
{
  "holdings": [
    {
      "code": "sh600519",
      "name": "贵州茅台",
      "quantity": 100,
      "entry_price": 1800.00,
      "entry_date": "2024-01-15"
    }
  ],
  "watchlist": ["sz000001", "sh600000"]
}
```

### 查看当前持仓

```bash
python -m src.inference.portfolio_manager
```

## 模块说明

### 数据处理 (src/data_pipeline/)

- `data_updater.py` - 在线数据更新
- `feature_engine.py` - Alpha158特征计算

### 推理模块 (src/inference/)

- `predictor.py` - 模型预测器（带滚动平滑）
- `portfolio_manager.py` - 持仓管理与调仓建议
- `daily_inference.py` - 每日推理主程序

### 回测模块 (src/backtest/)

- `backtest_engine.py` - 回测引擎
- `grid_search.py` - 超参数网格搜索

## 环境要求

- Python 3.10+
- 依赖包见 `requirements.txt`

## 许可证

MIT License
