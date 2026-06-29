"""线上推理预处理模块

确保线上推理时数据预处理与训练时一致
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from loguru import logger


class InferencePreprocessor:
    """推理时数据预处理

    关键：必须与训练时的预处理完全一致
    """

    # 目标变量去极值范围
    TARGET_CLIP_LIMIT = 0.15  # ±15%

    def __init__(self):
        self.feature_cols = None

    def load_feature_columns(self, data_path: str) -> List[str]:
        """从数据文件加载特征列"""
        df = pd.read_parquet(data_path)
        exclude_cols = {'date', 'instrument', 'target'}
        self.feature_cols = [c for c in df.columns if c not in exclude_cols]
        logger.info(f"加载特征列: {len(self.feature_cols)} 个")
        return self.feature_cols

    def prepare_single_stock(
        self,
        df: pd.DataFrame,
        instrument: str
    ) -> pd.DataFrame:
        """预处理单只股票数据

        Args:
            df: 原始价格/因子数据
            instrument: 股票代码

        Returns:
            预处理后的数据，包含预测所需的特征
        """
        df = df.copy()

        # 1. 确保必要列存在
        required_cols = {'date', 'instrument'}
        missing = required_cols - set(df.columns)
        if missing:
            raise ValueError(f"缺少必要列: {missing}")

        # 2. 添加instrument
        df['instrument'] = instrument

        # 3. 确保日期格式
        df['date'] = pd.to_datetime(df['date'])

        # 4. 确保特征列存在
        if self.feature_cols is None:
            raise ValueError("请先调用 load_feature_columns() 加载特征列")

        missing_features = set(self.feature_cols) - set(df.columns)
        if missing_features:
            logger.warning(f"缺少 {len(missing_features)} 个特征列，将填充为0")
            for col in missing_features:
                df[col] = 0

        return df

    def prepare_multi_stocks(
        self,
        df_dict: Dict[str, pd.DataFrame]
    ) -> pd.DataFrame:
        """预处理多只股票数据

        Args:
            df_dict: {instrument: dataframe} 字典

        Returns:
            合并预处理后的数据
        """
        dfs = []
        for instrument, df in df_dict.items():
            prepared = self.prepare_single_stock(df, instrument)
            dfs.append(prepared)

        result = pd.concat(dfs, ignore_index=True)
        logger.info(f"预处理完成: {len(result)} 行, {result['instrument'].nunique()} 只股票")
        return result

    def post_process_prediction(
        self,
        df: pd.DataFrame,
        score_col: str = 'score',
        rolling_window: int = 10
    ) -> pd.DataFrame:
        """预测后处理

        与回测引擎中的处理保持一致：
        1. 滚动平均平滑
        2. 计算排名

        Args:
            df: 包含原始预测score的数据
            score_col: 预测分数列名
            rolling_window: 滚动窗口大小

        Returns:
            添加了 rolling_score 和 rank 列的数据
        """
        df = df.copy()
        df = df.sort_values('date')

        # 滚动平均score
        df['rolling_score'] = df.groupby('instrument')[score_col].transform(
            lambda x: x.rolling(
                window=rolling_window,
                min_periods=1
            ).mean()
        )

        # 每日排名
        df['rank'] = df.groupby('date')['rolling_score'].rank(ascending=False)

        return df


def create_prediction_module_template() -> str:
    """生成线上预测模块模板"""
    return '''
"""线上预测模块示例

使用方法：
    1. 加载最新数据
    2. 预处理
    3. 模型预测
    4. 后处理（滚动平滑、排名）
    5. 输出选股结果
"""

import lightgbm as lgb
from src.inference.preprocessor import InferencePreprocessor
from loguru import logger

# 1. 初始化
preprocessor = InferencePreprocessor()
preprocessor.load_feature_columns("data/processed/tradeable_a_alpha158_cleaned.parquet")

# 2. 加载模型
model = lgb.Booster(model_file="models/regression_model.txt")

# 3. 加载当日数据（需要从数据源获取Alpha158因子）
# df = get_today_data()  # 你需要实现这个函数

# 4. 预处理
# df = preprocessor.prepare_multi_stocks(df_dict)

# 5. 预测
# X = df[preprocessor.feature_cols].values
# df['score'] = model.predict(X)

# 6. 后处理
# df = preprocessor.post_process_prediction(df, rolling_window=10)

# 7. 选股（取最新日期的top20）
# latest = df[df['date'] == df['date'].max()]
# selected = latest.nlargest(20, 'rolling_score')['instrument'].tolist()

# logger.info(f"今日选股: {selected}")
'''


if __name__ == "__main__":
    print(create_prediction_module_template())
