"""超参数网格搜索 - 寻找最佳组合"""

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
from dataclasses import dataclass
from typing import List, Dict
import lightgbm as lgb
import sys
sys.path.insert(0, 'src')

from backtest.backtest_engine import StableBacktestEngine, StablePortfolioConfig


@dataclass
class GridSearchParams:
    """网格搜索参数"""
    target_positions_list: List[int] = None
    rolling_window_list: List[int] = None
    min_hold_days_list: List[int] = None
    rebalance_freq_list: List[str] = None

    def __post_init__(self):
        if self.target_positions_list is None:
            self.target_positions_list = [10, 15, 20]
        if self.rolling_window_list is None:
            self.rolling_window_list = [3, 5, 10]
        if self.min_hold_days_list is None:
            self.min_hold_days_list = [3, 5, 10]
        if self.rebalance_freq_list is None:
            self.rebalance_freq_list = ['weekly']


def generate_grid(params: GridSearchParams) -> List[StablePortfolioConfig]:
    """生成参数组合"""
    configs = []
    for top_k in params.target_positions_list:
        for rolling in params.rolling_window_list:
            for hold_days in params.min_hold_days_list:
                for freq in params.rebalance_freq_list:
                    configs.append(StablePortfolioConfig(
                        top_k=top_k,
                        rolling_window=rolling,
                        min_hold_days=hold_days,
                        rebalance_freq=freq,
                        rank_keep_threshold=top_k * 2
                    ))
    logger.info(f"生成 {len(configs)} 组参数组合")
    return configs


def run_grid_search():
    """运行网格搜索"""
    logger.info("=" * 60)
    logger.info(" 超参数网格搜索")
    logger.info("=" * 60)

    # 加载数据
    logger.info("加载数据...")
    df = pd.read_parquet("data/processed/tradeable_a_alpha158_cleaned.parquet")
    df['date'] = pd.to_datetime(df['date'])

    # 加载模型
    logger.info("加载模型...")
    model = lgb.Booster(model_file="models/regression_model.txt")

    # 获取特征列
    exclude_cols = {'date', 'instrument', 'target'}
    feature_cols = [c for c in df.columns if c not in exclude_cols]

    # 使用测试集
    dates = sorted(df['date'].unique())
    test_dates = dates[int(len(dates) * 0.7):]
    test_df = df[df['date'].isin(test_dates)].copy()

    # 加载基准
    benchmark = pd.read_csv('data/benchmark/hs300.csv')
    benchmark['date'] = pd.to_datetime(benchmark['date'])
    benchmark = benchmark.set_index('date')
    benchmark_returns = benchmark['return']

    # 定义参数网格
    params = GridSearchParams(
        target_positions_list=[10, 15, 20],
        rolling_window_list=[3, 5, 10],
        min_hold_days_list=[3, 5, 10],
        rebalance_freq_list=['daily']
    )

    # 生成所有组合
    configs = generate_grid(params)

    # 运行所有配置
    all_results = []

    for i, config in enumerate(configs):
        logger.info(f"\n\n{'='*80}")
        logger.info(f" 配置 {i+1}/{len(configs)}: "
                   f"top_k={config.top_k}, "
                   f"rolling={config.rolling_window}, "
                   "min_hold={config.min_hold_days}")
        logger.info(f"{'='*80}")

        engine = StableBacktestEngine(config=config, benchmark_returns=benchmark_returns)
        results = engine.run_backtest(
            df=test_df,
            model=model,
            feature_cols=feature_cols
        )

        all_results.append({
            'config': config,
            'metrics': results['metrics']
        })

    # 汇总结果
    logger.info("\n\n" + "=" * 80)
    logger.info(" 网格搜索结果汇总")
    logger.info("=" * 80)

    summary_data = []
    for r in all_results:
        c = r['config']
        m = r['metrics']
        summary_data.append({
            '持仓数': c.top_k,
            '平滑窗口': c.rolling_window,
            '最小持仓': c.min_hold_days,
            '年化收益率': f"{m.get('annual_return', 0):.2%}",
            '夏普比率': f"{m.get('sharpe_ratio', 0):.2f}",
            '最大回撤': f"{m.get('max_drawdown', 0):.2%}",
            '换手率': f"{m.get('avg_turnover', 0):.2%}",
            '超额收益': f"{m.get('excess_return', 0):.2%}"
        })

    summary_df = pd.DataFrame(summary_data)
    logger.info(f"\n{summary_df.to_string(index=False)}")

    # 找出最佳配置
    logger.info("\n" + "=" * 80)
    logger.info(" 最佳配置（按年化收益率排序）")
    logger.info("=" * 80)

    sorted_results = sorted(
        all_results,
        key=lambda x: x['metrics'].get('annual_return', 0),
        reverse=True
    )

    for i, r in enumerate(sorted_results[:5]):
        c = r['config']
        m = r['metrics']
        logger.info(f"\n第{i+1}名: top_k={c.top_k}, rolling={c.rolling_window}, min_hold={c.min_hold_days}")
        logger.info(f"  年化收益: {m.get('annual_return', 0):.2%}, "
                   f"夏普: {m.get('sharpe_ratio', 0):.2f}, "
                   f"回撤: {m.get('max_drawdown', 0):.2%}")

    # 按夏普比率排序
    logger.info("\n" + "=" * 80)
    logger.info(" 最佳配置（按夏普比率排序 - 风险调整后收益）")
    logger.info("=" * 80)

    sorted_by_sharpe = sorted(
        all_results,
        key=lambda x: x['metrics'].get('sharpe_ratio', 0),
        reverse=True
    )

    for i, r in enumerate(sorted_by_sharpe[:5]):
        c = r['config']
        m = r['metrics']
        logger.info(f"\n第{i+1}名: top_k={c.top_k}, rolling={c.rolling_window}, min_hold={c.min_hold_days}")
        logger.info(f"  夏普: {m.get('sharpe_ratio', 0):.2f}, "
                   f"年化收益: {m.get('annual_return', 0):.2%}, "
                   f"回撤: {m.get('max_drawdown', 0):.2%}")

    return all_results


if __name__ == "__main__":
    run_grid_search()
