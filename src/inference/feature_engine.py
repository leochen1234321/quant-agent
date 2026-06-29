"""特征工程模块 - 在线推理专用"""

import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
from typing import List, Optional
from tqdm import tqdm
import sys
sys.path.insert(0, 'src')

from features.alpha158 import Alpha158Calculator


class OnlineFeatureEngine:
    """在线推理特征工程

    与训练时保持一致的特征计算
    """

    # 最小数据天数要求（用于计算MA120等因子）
    MIN_DATA_DAYS = 120

    def __init__(self):
        self.calculator = Alpha158Calculator()
        self.feature_cols = None

    def load_feature_columns(self, data_path: str) -> List[str]:
        """从训练数据加载特征列（确保顺序一致）"""
        df = pd.read_parquet(data_path)
        exclude_cols = {'date', 'instrument', 'target'}
        self.feature_cols = [c for c in df.columns if c not in exclude_cols]
        logger.info(f"加载特征列: {len(self.feature_cols)} 个")
        return self.feature_cols

    def calculate_features(
        self,
        df: pd.DataFrame,
        keep_raw: bool = False
    ) -> pd.DataFrame:
        """计算Alpha158特征

        Args:
            df: OHLCV数据
            keep_raw: 是否保留原始价格列

        Returns:
            添加了特征的数据
        """
        # 按股票分组计算
        instruments = df['instrument'].unique()

        all_results = []
        skipped = 0

        for inst in tqdm(instruments, desc="计算特征", unit="股"):
            stock_df = df[df['instrument'] == inst].copy()
            stock_df = stock_df.sort_values('date').reset_index(drop=True)

            # 检查数据量：过滤新股/数据不足的股票
            if len(stock_df) < self.MIN_DATA_DAYS:
                skipped += 1
                continue

            # 计算特征
            stock_df = self.calculator.calculate_all_factors(stock_df)
            all_results.append(stock_df)

        if skipped > 0:
            logger.warning(f"跳过 {skipped} 只数据不足{self.MIN_DATA_DAYS}天的股票")

        result = pd.concat(all_results, ignore_index=True)

        # 确保特征列存在
        if self.feature_cols is not None:
            missing = set(self.feature_cols) - set(result.columns)
            if missing:
                logger.warning(f"缺少 {len(missing)} 个特征，填充为0")
                for col in missing:
                    result[col] = 0

            # 按训练时的特征列顺序排列（重要：模型输入顺序必须一致）
            base_cols = ['date', 'instrument']
            other_cols = [c for c in result.columns if c not in base_cols and c not in self.feature_cols]
            result = result[base_cols + self.feature_cols + other_cols]
            result = result.sort_values(['date', 'instrument'])

        # 移除原始价格列
        if not keep_raw:
            raw_cols = ['open', 'high', 'low', 'close', 'volume', 'amount', 'turnover']
            for col in raw_cols:
                if col in result.columns:
                    result = result.drop(columns=[col])

        logger.info(f"特征计算完成: {len(result):,} 行")

        return result

    def prepare_for_prediction(
        self,
        df: pd.DataFrame,
        feature_cols: Optional[List[str]] = None
    ) -> pd.DataFrame:
        """准备预测数据

        Args:
            df: 原始OHLCV数据
            feature_cols: 特征列列表（如None则使用加载的）

        Returns:
            准备好的特征数据
        """
        # 计算特征
        df = self.calculate_features(df, keep_raw=False)

        # 确定特征列
        if feature_cols is None:
            feature_cols = self.feature_cols

        if feature_cols is None:
            raise ValueError("请先调用 load_feature_columns() 或传入 feature_cols")

        # 确保所有特征列存在
        for col in feature_cols:
            if col not in df.columns:
                df[col] = 0

        # 填充NaN
        df[feature_cols] = df[feature_cols].fillna(0)

        # 确保列顺序与训练时完全一致
        return df[['date', 'instrument'] + feature_cols]

    def get_latest_features(
        self,
        df: pd.DataFrame,
        feature_cols: Optional[List[str]] = None
    ) -> pd.DataFrame:
        """获取最新日期的特征

        Args:
            df: 包含特征的数据
            feature_cols: 特征列

        Returns:
            最新日期的特征数据
        """
        latest_date = df['date'].max()
        latest_df = df[df['date'] == latest_date].copy()

        logger.info(f"最新日期: {latest_date.date()}, 股票数: {len(latest_df)}")

        return latest_df


def main():
    """测试特征工程"""
    from data_updater import OnlineDataUpdater

    # 更新数据
    updater = OnlineDataUpdater()
    ohlcv_data = updater.update()

    # 计算特征
    engine = OnlineFeatureEngine()
    engine.load_feature_columns("data/processed/tradeable_a_alpha158_cleaned.parquet")

    feature_data = engine.prepare_for_prediction(ohlcv_data)
    print(f"\n特征数据: {feature_data.shape}")
    print(feature_data.tail())


if __name__ == "__main__":
    main()
