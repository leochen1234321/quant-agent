"""回测框架 - Stage 1 最终版

核心改进：
1. 滚动平均Score平滑预测波动
2. 最小持仓期约束
3. 基于Rank的稳定选股

使用建议：
- 15只, 3日平滑: 最高收益，换手率稍高
- 20只, 10日平滑: 平衡收益与换手率
"""

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import lightgbm as lgb
import sys
sys.path.insert(0, 'src')

from inference.config import InferenceConfig


@dataclass
class StablePortfolioConfig:
    """稳定组合配置"""
    top_k: int = 20  # 持仓数量
    rebalance_freq: str = 'weekly'  # 调仓频率
    commission: float = 0.001  # 手续费率
    slippage: float = 0.001  # 滑点

    # 核心参数（统一使用自然日）
    rolling_window: int = 10  # Score平滑窗口
    min_hold_days: int = 10  # 最小持仓天数（自然日）
    rank_keep_threshold: int = 40  # 保留排名阈值 (top_k*2)

    # 测试集分割比例
    test_split_ratio: float = 0.7

    @classmethod
    def from_inference_config(cls) -> 'StablePortfolioConfig':
        """从推理配置创建回测配置"""
        target_positions = InferenceConfig.get('target_positions', 15)
        rolling_window = InferenceConfig.get('rolling_window', 10)
        min_hold_days = InferenceConfig.get('min_hold_days', 10)
        rebalance_freq = InferenceConfig.get('rebalance_freq', 'weekly')

        return cls(
            top_k=target_positions,
            rolling_window=rolling_window,
            min_hold_days=min_hold_days,
            rebalance_freq=rebalance_freq,
            rank_keep_threshold=target_positions * 2
        )


class StableBacktestEngine:
    """稳定回测引擎"""

    def __init__(
        self,
        config: StablePortfolioConfig = None,
        benchmark_returns: pd.Series = None
    ):
        self.config = config or StablePortfolioConfig()
        self.benchmark_returns = benchmark_returns

    def run_backtest(
        self,
        df: pd.DataFrame,
        model: lgb.Booster,
        feature_cols: List[str],
        start_date: Optional[str] = None,
        end_date: Optional[str] = None
    ) -> Dict:
        """运行回测"""
        logger.info("=" * 60)
        logger.info(" 回测框架（稳定版 v3）")
        logger.info("=" * 60)

        # 筛选日期范围
        df = df.copy()
        if start_date:
            df = df[df['date'] >= pd.to_datetime(start_date)]
        if end_date:
            df = df[df['date'] <= pd.to_datetime(end_date)]

        logger.info(f"回测期间: {df['date'].min()} - {df['date'].max()}")
        logger.info(f"交易日数: {df['date'].nunique()}")

        # 生成预测和滚动特征
        df = self._generate_features(df, model, feature_cols)

        # 组合构建
        portfolio_returns, positions, turnover = self._construct_portfolio(df)

        # 计算指标
        metrics = self._calculate_metrics(portfolio_returns, turnover, positions)

        # 打印结果
        self._print_results(metrics, positions)

        return {
            'returns': portfolio_returns,
            'positions': positions,
            'turnover': turnover,
            'metrics': metrics
        }

    def _generate_features(
        self,
        df: pd.DataFrame,
        model: lgb.Booster,
        feature_cols: List[str]
    ) -> pd.DataFrame:
        """生成预测和滚动特征"""
        logger.info("生成预测...")

        # 基础预测
        X = df[feature_cols].values
        df = df.copy()
        df['score'] = model.predict(X)

        # 排序
        df = df.sort_values('date')

        # 滚动平均score
        df['rolling_score'] = df.groupby('instrument')['score'].transform(
            lambda x: x.rolling(
                window=self.config.rolling_window,
                min_periods=1
            ).mean()
        )

        # 每日排名
        df['rank'] = df.groupby('date')['rolling_score'].rank(ascending=False)

        logger.info(f"滚动窗口: {self.config.rolling_window}日")
        logger.info(f"最小持仓天数: {self.config.min_hold_days}天")

        return df

    def _construct_portfolio(
        self,
        df: pd.DataFrame
    ) -> Tuple[pd.Series, pd.DataFrame, pd.Series]:
        """构建投资组合"""
        logger.info(f"构建组合: top_k={self.config.top_k}, "
                   f"调仓频率={self.config.rebalance_freq}")

        # 确定调仓日期
        all_dates = sorted(df['date'].unique())

        if self.config.rebalance_freq == 'weekly':
            rebalance_dates = all_dates[::5]
        elif self.config.rebalance_freq == 'monthly':
            rebalance_dates = all_dates[::20]
        else:
            rebalance_dates = all_dates

        logger.info(f"调仓次数: {len(rebalance_dates)}")

        portfolio_returns = []
        positions_list = []
        turnovers = []

        prev_positions = {}  # {instrument: True}
        stock_buy_dates = {}  # {instrument: buy_date}

        for i, rebalance_date in enumerate(rebalance_dates):
            rebalance_df = df[df['date'] == rebalance_date].copy()

            if len(rebalance_df) == 0:
                continue

            # 选择候选股票 (top_k * 3)
            candidates_count = self.config.top_k * 3
            candidates = rebalance_df.nlargest(candidates_count, 'rolling_score')

            if prev_positions:
                final_instruments = set()

                # 第一优先级：保留持仓不足min_hold_days的股票（自然日）
                for inst in prev_positions:
                    buy_date = stock_buy_dates.get(inst)
                    if buy_date is not None:
                        days_held = (rebalance_date - buy_date).days
                        if days_held < self.config.min_hold_days:
                            if inst in candidates['instrument'].values:
                                final_instruments.add(inst)

                # 第二优先级：保留排名仍较高的股票
                current_ranks = dict(zip(
                    candidates['instrument'],
                    candidates['rank']
                ))

                for inst in prev_positions:
                    if inst in current_ranks and inst not in final_instruments:
                        if current_ranks[inst] <= self.config.rank_keep_threshold:
                            final_instruments.add(inst)

                # 补足到top_k
                need_count = self.config.top_k - len(final_instruments)
                if need_count > 0:
                    available = [
                        inst for inst in candidates['instrument'].values
                        if inst not in final_instruments
                    ]
                    available_sorted = sorted(
                        available,
                        key=lambda x: current_ranks.get(x, 9999)
                    )[:need_count]
                    final_instruments.update(available_sorted)
            else:
                final_instruments = set(
                    candidates.head(self.config.top_k)['instrument'].values
                )

            # 更新买入日期（新买入的股票记录买入日期）
            for inst in final_instruments:
                if inst not in prev_positions:
                    stock_buy_dates[inst] = rebalance_date

            # 清理已卖出股票
            for inst in list(stock_buy_dates.keys()):
                if inst not in final_instruments:
                    del stock_buy_dates[inst]

            # 计算换手率
            if prev_positions:
                new_count = len(final_instruments - set(prev_positions.keys()))
                removed_count = len(set(prev_positions.keys()) - final_instruments)
                turnover = (new_count + removed_count) / 2 / len(final_instruments)
            else:
                turnover = 0

            turnovers.append(turnover)

            # 计算收益
            selected_df = rebalance_df[rebalance_df['instrument'].isin(final_instruments)]

            if len(selected_df) > 0:
                portfolio_return = selected_df['target'].mean()
            else:
                portfolio_return = 0

            # 扣除交易成本
            if prev_positions:
                new_count = len(final_instruments - set(prev_positions.keys()))
                transaction_cost = (new_count / len(final_instruments)) * (
                    self.config.commission + self.config.slippage
                ) * 2
                portfolio_return -= transaction_cost
            else:
                portfolio_return -= (self.config.commission + self.config.slippage)

            portfolio_returns.append({
                'date': rebalance_date,
                'return': portfolio_return
            })

            positions_list.append({
                'date': rebalance_date,
                'positions': list(final_instruments),
                'num_stocks': len(final_instruments),
                'turnover': turnover,
                'avg_target': selected_df['target'].mean() if len(selected_df) > 0 else 0
            })

            # 更新当前持仓
            prev_positions = {inst: True for inst in final_instruments}

        # 转换为DataFrame
        returns_df = pd.DataFrame(portfolio_returns)
        returns_df = returns_df.set_index('date')
        returns_series = returns_df['return']

        turnover_series = pd.Series(turnovers)
        positions_df = pd.DataFrame(positions_list)

        return returns_series, positions_df, turnover_series

    def _calculate_metrics(
        self,
        returns: pd.Series,
        turnover: pd.Series,
        positions: pd.DataFrame
    ) -> Dict:
        """计算回测指标"""
        if len(returns) == 0:
            return {}

        rebalance_per_year = 52 if self.config.rebalance_freq == 'weekly' else 12

        # 基础指标
        annual_return = returns.mean() * rebalance_per_year
        volatility = returns.std() * np.sqrt(rebalance_per_year)
        sharpe = annual_return / volatility if volatility > 0 else 0

        # 回撤分析
        cumulative = (1 + returns).cumprod()
        rolling_max = cumulative.expanding().max()
        drawdown = (cumulative - rolling_max) / rolling_max
        max_drawdown = drawdown.min()

        # 胜率
        win_rate = (returns > 0).mean()

        # 换手率
        avg_turnover = turnover.mean()

        # 累计收益
        cumulative_return = cumulative.iloc[-1] - 1 if len(cumulative) > 0 else 0

        # 基准相关
        benchmark_metrics = {}
        if self.benchmark_returns is not None and len(self.benchmark_returns) > 0:
            aligned_benchmark = self.benchmark_returns.loc[returns.index[0]:returns.index[-1]]
            if len(aligned_benchmark) > 0:
                benchmark_annual = aligned_benchmark.mean() * 252
                excess_return = annual_return - benchmark_annual
                benchmark_metrics = {
                    'benchmark_return': benchmark_annual,
                    'excess_return': excess_return,
                    'information_ratio': excess_return / volatility if volatility > 0 else 0
                }

        return {
            'annual_return': annual_return,
            'volatility': volatility,
            'sharpe_ratio': sharpe,
            'max_drawdown': max_drawdown,
            'win_rate': win_rate,
            'avg_turnover': avg_turnover,
            'cumulative_return': cumulative_return,
            **benchmark_metrics
        }

    def _print_results(self, metrics: Dict, positions: pd.DataFrame):
        """打印回测结果"""
        logger.info("\n" + "=" * 60)
        logger.info(" 回测结果（稳定版 v3）")
        logger.info("=" * 60)

        logger.info(f"年化收益率:     {metrics.get('annual_return', 0):.2%}")
        logger.info(f"累计收益:       {metrics.get('cumulative_return', 0):.2%}")
        logger.info(f"波动率:         {metrics.get('volatility', 0):.2%}")
        logger.info(f"夏普比率:       {metrics.get('sharpe_ratio', 0):.2f}")
        logger.info(f"最大回撤:       {metrics.get('max_drawdown', 0):.2%}")
        logger.info(f"胜率:           {metrics.get('win_rate', 0):.2%}")
        logger.info(f"平均换手率:     {metrics.get('avg_turnover', 0):.2%}")

        if 'benchmark_return' in metrics:
            logger.info(f"\n基准收益率:     {metrics['benchmark_return']:.2%}")
            logger.info(f"超额收益:       {metrics['excess_return']:.2%}")
            logger.info(f"信息比率:       {metrics['information_ratio']:.2f}")

        logger.info("=" * 60)

        if len(positions) > 0:
            latest = positions.iloc[-1]
            logger.info(f"\n最新持仓 ({latest['date'].strftime('%Y-%m-%d')}):")
            logger.info(f"持仓数量: {latest['num_stocks']} 只")
            logger.info(f"平均预期收益: {latest.get('avg_target', 0):.4%}")


def run_stable_backtest():
    """运行稳定回测"""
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

    # 从配置文件读取回测区间
    backtest_start = InferenceConfig.get('backtest_start_date')
    backtest_end = InferenceConfig.get('backtest_end_date')

    if backtest_start:
        test_df = df[df['date'] >= pd.to_datetime(backtest_start)].copy()
        logger.info(f"使用配置的回测开始日期: {backtest_start}")
    else:
        # 默认使用后30%的数据
        dates = sorted(df['date'].unique())
        split_idx = int(len(dates) * 0.7)
        test_dates = dates[split_idx:]
        test_df = df[df['date'].isin(test_dates)].copy()
        logger.info(f"使用默认分割: 从 {dates[split_idx]} 开始")

    if backtest_end:
        test_df = test_df[test_df['date'] <= pd.to_datetime(backtest_end)]
        logger.info(f"使用配置的回测结束日期: {backtest_end}")

    # 加载基准
    benchmark = pd.read_csv('data/benchmark/hs300.csv')
    benchmark['date'] = pd.to_datetime(benchmark['date'])
    benchmark = benchmark.set_index('date')
    benchmark_returns = benchmark['return']

    # 测试多个配置
    configs = [
        # 从推理配置创建
        StablePortfolioConfig.from_inference_config(),
    ]

    config_names = [
        f"推理配置 (从inference_config.yaml读取)",
    ]

    all_results = []

    for config, name in zip(configs, config_names):
        logger.info(f"\n\n{'='*80}")
        logger.info(f" {name}")
        logger.info(f"{'='*80}")

        engine = StableBacktestEngine(config=config, benchmark_returns=benchmark_returns)
        results = engine.run_backtest(
            df=test_df,
            model=model,
            feature_cols=feature_cols
        )

        all_results.append({
            'name': name,
            'config': config,
            'results': results
        })

    # 保存结果
    output_dir = Path("reports")

    for result in all_results:
        safe_name = result['name'].replace('(', '').replace(')', '').replace(' ', '_').replace(',', '')
        returns_df = result['results']['returns'].to_frame('return')
        returns_df.to_csv(output_dir / f"backtest_stable_{safe_name}.csv")

    logger.info(f"\n回测结果已保存")

    return all_results


if __name__ == "__main__":
    run_stable_backtest()
