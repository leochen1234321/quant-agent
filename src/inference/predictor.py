"""在线预测模块"""

import pandas as pd
import numpy as np
import lightgbm as lgb
from pathlib import Path
from loguru import logger
from typing import List, Optional, Dict
from datetime import datetime
import json

from .config import InferenceConfig


class OnlinePredictor:
    """在线预测器

    功能：
    1. 加载模型
    2. 预测score
    3. 滚动平均平滑
    4. 排名计算
    5. 历史score管理
    """

    def __init__(
        self,
        model_path: str = "models/regression_model.txt",
        score_history_path: str = "data/online/score_history.parquet",
        rolling_window: int = None
    ):
        if rolling_window is None:
            rolling_window = InferenceConfig.get('rolling_window', 10)
        self.model_path = Path(model_path)
        self.score_history_path = Path(score_history_path)
        self.rolling_window = rolling_window

        # 确保目录存在
        self.score_history_path.parent.mkdir(parents=True, exist_ok=True)

        # 加载模型
        self.model = None
        self.feature_cols = None

        # 加载历史score
        self.score_history = self._load_score_history()

    def _load_score_history(self) -> pd.DataFrame:
        """加载历史score数据"""
        if self.score_history_path.exists():
            df = pd.read_parquet(self.score_history_path)
            df['date'] = pd.to_datetime(df['date'])
            logger.info(f"加载历史score: {len(df):,} 行")
            return df
        return pd.DataFrame(columns=['date', 'instrument', 'score'])

    def _save_score_history(self, df: pd.DataFrame = None):
        """保存score历史

        Args:
            df: 如果提供，则合并到历史后保存；否则保存当前历史
        """
        if df is not None:
            # 合并新数据到历史
            df = df.copy()
            df['date'] = pd.to_datetime(df['date'])

            # 去除重复（同一股票同一日期保留最新的）
            if not self.score_history.empty:
                # 只保留新数据中日期大于历史的部分
                latest_hist_date = self.score_history['date'].max()
                df = df[df['date'] > latest_hist_date]

            if len(df) > 0:
                self.score_history = pd.concat([
                    self.score_history,
                    df
                ], ignore_index=True)

        # 去重并排序
        self.score_history = self.score_history.drop_duplicates(
            subset=['instrument', 'date'],
            keep='last'
        ).sort_values(['date', 'instrument'])

        # 只保留最近90天
        if len(self.score_history) > 0:
            cutoff_date = self.score_history['date'].max() - pd.Timedelta(days=90)
            self.score_history = self.score_history[self.score_history['date'] >= cutoff_date]

        # 保存
        self.score_history.to_parquet(self.score_history_path, index=False)

    def load_model(self, feature_cols: List[str]):
        """加载模型"""
        logger.info(f"加载模型: {self.model_path}")
        self.model = lgb.Booster(model_file=str(self.model_path))
        self.feature_cols = feature_cols
        logger.info("模型加载完成")

    def predict(
        self,
        df: pd.DataFrame,
        update_history: bool = True
    ) -> pd.DataFrame:
        """预测

        Args:
            df: 特征数据（必须有 date, instrument 和特征列）
            update_history: 是否更新score历史

        Returns:
            添加了 score, rolling_score, rank 的数据
        """
        if self.model is None:
            raise ValueError("请先调用 load_model()")

        logger.info(f"预测: {len(df):,} 行")

        df = df.copy()

        # 预测
        X = df[self.feature_cols].values
        df['score'] = self.model.predict(X)

        # 更新历史
        if update_history:
            new_scores = df[['date', 'instrument', 'score']].copy()

            # 去除重复日期的数据
            if not self.score_history.empty:
                latest_date = self.score_history['date'].max()
                new_scores = new_scores[new_scores['date'] > latest_date]

            if len(new_scores) > 0:
                # 合并到历史
                self.score_history = pd.concat([
                    self.score_history,
                    new_scores
                ], ignore_index=True)
                # 保存完整历史（包含新数据）
                self._save_score_history(None)

        # 计算滚动平均
        df = self._apply_rolling_score(df)

        # 计算排名
        df = self._calculate_rank(df)

        return df

    def _apply_rolling_score(self, df: pd.DataFrame) -> pd.DataFrame:
        """应用滚动平均平滑

        使用历史score和今日新预测计算滚动平均
        """
        # 合并历史数据
        if not self.score_history.empty:
            combined = pd.concat([
                self.score_history[['date', 'instrument', 'score']],
                df[['date', 'instrument', 'score']]
            ], ignore_index=True)
        else:
            combined = df[['date', 'instrument', 'score']]

        combined = combined.sort_values(['instrument', 'date'])

        # 计算滚动平均
        combined['rolling_score'] = combined.groupby('instrument')['score'].transform(
            lambda x: x.rolling(
                window=self.rolling_window,
                min_periods=1
            ).mean()
        )

        # 只返回今日数据
        latest_date = df['date'].max()
        result = df.merge(
            combined[combined['date'] == latest_date][['instrument', 'rolling_score']],
            on='instrument',
            how='left'
        )

        # 如果merge失败，使用原始score
        result['rolling_score'] = result['rolling_score'].fillna(result['score'])

        # 去重：同一股票只保留最新一行
        result = result.drop_duplicates(subset=['instrument'], keep='last')

        return result

    def _calculate_rank(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算排名"""
        df['rank'] = df['rolling_score'].rank(ascending=False)
        return df

    def get_top_stocks(
        self,
        df: pd.DataFrame,
        top_k: int = 20,
        min_score: Optional[float] = None
    ) -> pd.DataFrame:
        """获取排名靠前的股票

        Args:
            df: 预测结果
            top_k: 返回数量
            min_score: 最低score阈值

        Returns:
            top_k 股票
        """
        result = df.nlargest(top_k, 'rolling_score')

        if min_score is not None:
            result = result[result['rolling_score'] >= min_score]

        return result

    def get_prediction_summary(
        self,
        df: pd.DataFrame,
        top_k: int = 20
    ) -> Dict:
        """获取预测摘要"""
        latest_date = df['date'].max()

        summary = {
            'date': latest_date.strftime('%Y-%m-%d'),
            'total_stocks': len(df),
            'top_stocks': df.nlargest(top_k, 'rolling_score')[
                ['instrument', 'rolling_score', 'rank']
            ].to_dict('records')
        }

        return summary


def main():
    """测试预测"""
    from feature_engine import OnlineFeatureEngine
    from data_updater import OnlineDataUpdater

    # 更新数据
    updater = OnlineDataUpdater()
    ohlcv_data = updater.update()

    # 计算特征
    engine = OnlineFeatureEngine()
    feature_cols = engine.load_feature_columns(
        "data/processed/tradeable_a_alpha158_cleaned.parquet"
    )
    feature_data = engine.prepare_for_prediction(ohlcv_data)
    latest_features = engine.get_latest_features(feature_data)

    # 预测
    predictor = OnlinePredictor()
    predictor.load_model(feature_cols)

    result = predictor.predict(latest_features)

    print("\n" + "=" * 60)
    print(f" 预测结果 - {result['date'].max().date()}")
    print("=" * 60)
    print(result.nlargest(20, 'rolling_score')[
        ['rank', 'instrument', 'score', 'rolling_score']
    ].to_string(index=False))


if __name__ == "__main__":
    main()
