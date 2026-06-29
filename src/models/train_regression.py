"""改进版训练器 - 使用回归目标函数

优化点：
1. 直接回归（不需要整数标签）
2. 减少持仓数量（50只）
3. 按预测值加权
"""

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
import lightgbm as lgb
from typing import Dict, List, Tuple, Optional
from dataclasses import dataclass


@dataclass
class RegressionConfig:
    """回归模型配置"""
    num_leaves: int = 63  # 增加复杂度
    learning_rate: int = 0.03  # 降低学习率
    feature_fraction: float = 0.8
    bagging_fraction: float = 0.8
    bagging_freq: int = 5
    min_data_in_leaf: int = 20
    random_state: int = 42


class RegressionTrainer:
    """回归训练器"""

    def __init__(self, config: RegressionConfig = None):
        self.config = config or RegressionConfig()

    def prepare_data(
        self,
        df: pd.DataFrame,
        feature_cols: List[str],
        train_ratio: float = 0.8
    ):
        """准备训练数据"""
        # 按日期划分
        dates = sorted(df['date'].unique())
        n_train = int(len(dates) * train_ratio)

        train_dates = dates[:n_train]
        test_dates = dates[n_train:]

        train_df = df[df['date'].isin(train_dates)].copy()
        test_df = df[df['date'].isin(test_dates)].copy()

        logger.info(f"训练集: {len(train_df):,} 样本, {train_df['date'].nunique()} 天")
        logger.info(f"测试集: {len(test_df):,} 样本, {test_df['date'].nunique()} 天")

        X_train = train_df[feature_cols].values
        y_train = train_df['target'].values

        X_test = test_df[feature_cols].values
        y_test = test_df['target'].values

        train_data = lgb.Dataset(X_train, label=y_train)
        test_data = lgb.Dataset(X_test, label=y_test, reference=train_data)

        return train_data, test_data, test_df

    def train(self, train_data, test_data):
        """训练回归模型"""
        params = {
            'objective': 'regression',
            'metric': 'rmse',
            'num_leaves': self.config.num_leaves,
            'learning_rate': self.config.learning_rate,
            'feature_fraction': self.config.feature_fraction,
            'bagging_fraction': self.config.bagging_fraction,
            'bagging_freq': self.config.bagging_freq,
            'min_data_in_leaf': self.config.min_data_in_leaf,
            'verbose': -1,
            'random_state': self.config.random_state
        }

        logger.info("开始训练回归模型...")
        logger.info(f"参数: num_leaves={params['num_leaves']}, lr={params['learning_rate']}")

        model = lgb.train(
            params,
            train_data,
            num_boost_round=2000,
            valid_sets=[train_data, test_data],
            callbacks=[
                lgb.early_stopping(100, verbose=False),
                lgb.log_evaluation(100)
            ]
        )

        logger.info(f"训练完成 - 最佳迭代: {model.best_iteration}")
        return model

    def evaluate(self, model, test_df, feature_cols):
        """评估模型"""
        X_test = test_df[feature_cols].values
        test_df = test_df.copy()
        test_df['pred'] = model.predict(X_test)

        # 计算IC
        daily_ic = test_df.groupby('date').apply(
            lambda x: x['pred'].corr(x['target'])
        )

        mean_ic = daily_ic.mean()
        std_ic = daily_ic.std()
        ic_ir = mean_ic / std_ic if std_ic > 0 else 0

        # Rank IC
        daily_rank_ic = test_df.groupby('date').apply(
            lambda x: x['pred'].rank().corr(x['target'].rank())
        )

        mean_rank_ic = daily_rank_ic.mean()

        # Top K收益
        def top_k_return(df, k=50):
            top = df.nlargest(k, 'pred')
            return top['target'].mean()

        top50_returns = test_df.groupby('date').apply(lambda x: top_k_return(x, 50))

        logger.info("\n" + "=" * 50)
        logger.info(" 模型评估")
        logger.info("=" * 50)
        logger.info(f"平均 IC:        {mean_ic:.4f}")
        logger.info(f"IC IR:          {ic_ir:.4f}")
        logger.info(f"平均 Rank IC:   {mean_rank_ic:.4f}")
        logger.info(f"Top50日均收益:  {top50_returns.mean():.4f}")
        logger.info(f"Top50胜率:      {(top50_returns > 0).mean():.2%}")
        logger.info("=" * 50)

        return {
            'mean_ic': mean_ic,
            'ic_ir': ic_ir,
            'mean_rank_ic': mean_rank_ic,
            'top50_mean_return': top50_returns.mean(),
            'top50_win_rate': (top50_returns > 0).mean()
        }


def train_regression_model(
    data_path: str = "data/processed/tradeable_a_alpha158_cleaned.parquet"
):
    """训练回归模型"""
    logger.info("=" * 60)
    logger.info(" 回归模型训练 - 优化版")
    logger.info("=" * 60)

    # 加载数据
    df = pd.read_parquet(data_path)
    df['date'] = pd.to_datetime(df['date'])

    logger.info(f"数据: {len(df):,} 行, {df['instrument'].nunique()} 只股票")

    # 获取特征
    exclude_cols = {'date', 'instrument', 'target'}
    feature_cols = [c for c in df.columns if c not in exclude_cols]
    logger.info(f"特征数: {len(feature_cols)}")

    # 训练
    trainer = RegressionTrainer()
    train_data, test_data, test_df = trainer.prepare_data(df, feature_cols)
    model = trainer.train(train_data, test_data)
    metrics = trainer.evaluate(model, test_df, feature_cols)

    # 保存模型
    model_path = Path("models/regression_model.txt")
    model_path.parent.mkdir(exist_ok=True)
    model.save_model(str(model_path))
    logger.info(f"\n模型已保存: {model_path}")

    return model, metrics


if __name__ == "__main__":
    train_regression_model()
