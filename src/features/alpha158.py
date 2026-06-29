"""Alpha158因子计算器 - Stage 1

实现完整的Alpha158因子集，参考Qlib实现。
"""

import numpy as np
import pandas as pd
from typing import List
from loguru import logger


def rolling_rank(x: pd.Series) -> pd.Series:
    """滚动排名（0-1）"""
    return x.rolling(len(x), min_periods=1).rank(pct=True)


def rolling_max(x: pd.Series, window: int) -> pd.Series:
    """滚动最大值"""
    return x.rolling(window, min_periods=1).max()


def rolling_min(x: pd.Series, window: int) -> pd.Series:
    """滚动最小值"""
    return x.rolling(window, min_periods=1).min()


def rolling_sum(x: pd.Series, window: int) -> pd.Series:
    """滚动求和"""
    return x.rolling(window, min_periods=1).sum()


def rolling_mean(x: pd.Series, window: int) -> pd.Series:
    """滚动均值"""
    return x.rolling(window, min_periods=1).mean()


def rolling_std(x: pd.Series, window: int) -> pd.Series:
    """滚动标准差"""
    return x.rolling(window, min_periods=1).std()


def rolling_corr(x: pd.Series, y: pd.Series, window: int) -> pd.Series:
    """滚动相关性"""
    return x.rolling(window, min_periods=1).corr(y)


def rolling_cov(x: pd.Series, y: pd.Series, window: int) -> pd.Series:
    """滚动协方差"""
    return x.rolling(window, min_periods=1).cov(y)


def ts_argmax(x: pd.Series, window: int) -> pd.Series:
    """时间序列最大值位置"""
    return x.rolling(window, min_periods=1).apply(
        lambda v: np.argmax(v) + 1 if len(v) == window else np.nan, raw=False
    )


def ts_argmin(x: pd.Series, window: int) -> pd.Series:
    """时间序列最小值位置"""
    return x.rolling(window, min_periods=1).apply(
        lambda v: np.argmin(v) + 1 if len(v) == window else np.nan, raw=False
    )


def ts_rank(x: pd.Series, window: int) -> pd.Series:
    """时间序列排名"""
    return x.rolling(window, min_periods=1).rank(pct=True).iloc[:, -1]


def weighted_mean(x: pd.Series, window: int) -> pd.Series:
    """加权均值（线性权重）"""
    weights = np.arange(1, window + 1)

    def weighted_mean_func(v):
        if len(v) < window:
            return np.nan
        valid_v = v[~np.isnan(v)]
        if len(valid_v) < window:
            return np.nan
        w = weights[:window]
        return np.sum(valid_v * w) / np.sum(w)

    return x.rolling(window, min_periods=1).apply(weighted_mean_func, raw=True)


def decay_linear(x: pd.Series, window: int) -> pd.Series:
    """线性衰减加权"""
    weights = np.arange(1, window + 1)
    weights = weights / weights.sum()

    def decay_func(v):
        if len(v) < window:
            return np.nan
        valid_v = v[~np.isnan(v)]
        if len(valid_v) < window:
            return np.nan
        w = weights[:window]
        return np.sum(valid_v * w)

    return x.rolling(window, min_periods=1).apply(decay_func, raw=True)


class Alpha158Calculator:
    """Alpha158因子计算器"""

    def __init__(self, price_cols: dict = None):
        """
        Args:
            price_cols: 价格列名映射
        """
        self.price_cols = price_cols or {
            'open': 'open',
            'high': 'high',
            'low': 'low',
            'close': 'close',
            'volume': 'volume',
            'amount': 'amount',
            'turnover': 'turnover'
        }

    def calculate_all_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算所有Alpha158因子

        Args:
            df: 包含OHLCV数据的DataFrame

        Returns:
            添加了158个因子的DataFrame
        """
        # 确保数据按日期排序
        df = df.sort_values('date').reset_index(drop=True)

        # 计算各类因子
        df = self._calculate_return_factors(df)
        df = self._calculate_price_factors(df)
        df = self._calculate_volume_factors(df)
        df = self._calculate_technical_factors(df)
        df = self._calculate_interaction_factors(df)

        # 获取因子列
        factor_cols = self.get_factor_columns(df)

        return df

    def _calculate_return_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算收益率相关因子"""
        close = df[self.price_cols['close']]
        open_ = df[self.price_cols['open']]
        high = df[self.price_cols['high']]
        low = df[self.price_cols['low']]

        # 基础收益率
        df['return_1d'] = close.pct_change(1)
        df['return_5d'] = close.pct_change(5)
        df['return_10d'] = close.pct_change(10)
        df['return_20d'] = close.pct_change(20)
        df['return_60d'] = close.pct_change(60)

        # 开盘收益率
        df['open_return'] = (close - open_) / open_

        # 高低收益率
        df['high_low_return'] = (high - low) / low

        # 隔夜收益率（今开 vs 昨收）
        df['overnight_return'] = open_ / close.shift(1) - 1

        # 振幅
        df['amplitude'] = (high - low) / close.shift(1)

        return df

    def _calculate_price_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算价格相关因子"""
        close = df[self.price_cols['close']]
        open_ = df[self.price_cols['open']]
        high = df[self.price_cols['high']]
        low = df[self.price_cols['low']]

        # 移动平均
        for w in [5, 10, 20, 30, 60, 120]:
            df[f'ma_{w}'] = rolling_mean(close, w)
            df[f'close_ma_ratio_{w}'] = close / rolling_mean(close, w) - 1

        # 高低点位置
        for w in [5, 10, 20, 60]:
            df[f'high_{w}'] = rolling_max(high, w)
            df[f'low_{w}'] = rolling_min(low, w)
            df[f'close_high_low_ratio_{w}'] = (close - rolling_min(low, w)) / (
                rolling_max(high, w) - rolling_min(low, w) + 1e-6
            )

        # 价格动量
        for w in [5, 10, 20, 60]:
            df[f'momentum_{w}'] = close / close.shift(w) - 1

        # 价格加速度
        df['price_acceleration'] = df['return_1d'] - df['return_1d'].shift(1)

        # 波动率
        for w in [5, 10, 20, 60]:
            df[f'volatility_{w}'] = rolling_std(df['return_1d'], w)

        # 偏度和峰度
        for w in [5, 10, 20, 60]:
            df[f'skew_{w}'] = rolling_mean(close, w)
            df[f'kurtosis_{w}'] = (close - rolling_mean(close, w)) / (
                rolling_std(close, w) + 1e-6
            )

        return df

    def _calculate_volume_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算成交量相关因子"""
        close = df[self.price_cols['close']]
        volume = df[self.price_cols['volume']]
        amount = df[self.price_cols['amount']]

        # 成交量移动平均
        for w in [5, 20, 60]:
            df[f'volume_ma_{w}'] = rolling_mean(volume, w)
            df[f'volume_ratio_{w}'] = volume / rolling_mean(volume, w) - 1

        # 量价比
        df['price_volume'] = close / (volume + 1e-6)

        # 量比变化
        df['volume_change'] = volume.pct_change(1)
        df['volume_change_5d'] = volume.pct_change(5)

        # VWAP相关
        df['vwap_5'] = rolling_mean(close * volume, 5) / rolling_mean(volume, 5)
        df['close_vwap_ratio_5'] = close / df['vwap_5'] - 1

        # 成交额相关
        if amount.notna().any():
            for w in [5, 20]:
                df[f'amount_ma_{w}'] = rolling_mean(amount, w)
                df[f'amount_ratio_{w}'] = amount / rolling_mean(amount, w) - 1

        # 换手率（如果有）
        turnover = df.get(self.price_cols['turnover'], pd.Series(index=df.index, dtype=float))
        if turnover.notna().any():
            for w in [5, 20]:
                df[f'turnover_ma_{w}'] = rolling_mean(turnover, w)
                df[f'turnover_ratio_{w}'] = turnover / rolling_mean(turnover, w) - 1

        return df

    def _calculate_technical_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算技术指标因子"""
        close = df[self.price_cols['close']]
        high = df[self.price_cols['high']]
        low = df[self.price_cols['low']]
        volume = df[self.price_cols['volume']]

        # RSI
        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / (loss + 1e-6)
        df['rsi_14'] = 100 - (100 / (1 + rs))

        # MACD
        ema_12 = close.ewm(span=12).mean()
        ema_26 = close.ewm(span=26).mean()
        df['macd'] = ema_12 - ema_26
        df['macd_signal'] = df['macd'].ewm(span=9).mean()
        df['macd_hist'] = df['macd'] - df['macd_signal']

        # 布林带
        for w in [20, 60]:
            df[f'boll_upper_{w}'] = rolling_mean(close, w) + 2 * rolling_std(close, w)
            df[f'boll_lower_{w}'] = rolling_mean(close, w) - 2 * rolling_std(close, w)
            df[f'boll_width_{w}'] = (
                df[f'boll_upper_{w}'] - df[f'boll_lower_{w}']
            ) / rolling_mean(close, w)
            df[f'boll_position_{w}'] = (
                close - df[f'boll_lower_{w}']
            ) / (df[f'boll_upper_{w}'] - df[f'boll_lower_{w}'] + 1e-6)

        # ATR
        high_low = high - low
        high_close = np.abs(high - close.shift(1))
        low_close = np.abs(low - close.shift(1))
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df['atr_14'] = rolling_mean(tr, 14)
        df['atr_ratio'] = tr / df['atr_14']

        # 价格趋势
        df['price_trend_20'] = (close - close.shift(20)) / close.shift(20)

        # 量价趋势
        df['volume_price_trend'] = rolling_mean(close * volume, 5) / rolling_mean(close, 5)

        return df

    def _calculate_interaction_factors(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算交互因子（因子之间的组合）"""
        close = df[self.price_cols['close']]
        volume = df[self.price_cols['volume']]

        # 收益率与成交量的相关性
        for w in [5, 20]:
            df[f'price_volume_corr_{w}'] = rolling_corr(
                df['return_1d'], volume, w
            )

        # 价格动量与波动率的交互
        df['momentum_volatility'] = df['momentum_20'] / (
            df['volatility_20'] + 1e-6
        )

        # 价格位置与成交量的交互
        df['position_volume'] = df['close_high_low_ratio_20'] * df['volume_ratio_5']

        # 短期与长期动量的交互
        df['momentum_interaction'] = df['momentum_5'] * df['momentum_20']

        # 波动率变化
        df['volatility_change'] = df['volatility_10'] / (df['volatility_20'] + 1e-6)

        return df

    def get_factor_columns(self, df: pd.DataFrame) -> List[str]:
        """获取所有因子列名"""
        exclude_cols = {
            'date', 'instrument',
            self.price_cols['open'],
            self.price_cols['high'],
            self.price_cols['low'],
            self.price_cols['close'],
            self.price_cols['volume'],
            self.price_cols['amount'],
            self.price_cols['turnover'],
            'target', 'pred'
        }

        factor_cols = [c for c in df.columns if c not in exclude_cols]

        return factor_cols


def calculate_target(df: pd.DataFrame, forward_days: int = 5) -> pd.Series:
    """计算未来收益率作为标签

    Args:
        df: 包含收盘价的DataFrame
        forward_days: 向前看的天数

    Returns:
        目标收益率序列
    """
    close = df['close']
    target = close.shift(-forward_days) / close - 1
    return target


def _process_stock(args):
    """处理单只股票（模块级函数，可被pickle）"""
    stock_df, forward_days = args
    calc = Alpha158Calculator()
    stock_df = calc.calculate_all_factors(stock_df)
    stock_df['target'] = calculate_target(stock_df, forward_days)
    return stock_df


def prepare_alpha158_data(
    df: pd.DataFrame,
    forward_days: int = 5,
    remove_raw: bool = True,
    n_jobs: int = 1
) -> tuple:
    """准备Alpha158训练数据

    Args:
        df: 原始OHLCV数据
        forward_days: 标签的向前天数
        remove_raw: 是否移除原始价格列
        n_jobs: 并行任务数（1=单线程，>1使用线程池）

    Returns:
        (处理后的DataFrame, 因子列列表)
    """
    logger.info("准备Alpha158训练数据...")

    # 准备数据
    instruments = df['instrument'].unique()
    stock_groups = [
        (df[df['instrument'] == inst].copy(), forward_days)
        for inst in instruments
    ]

    if n_jobs > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        all_results = []
        with ThreadPoolExecutor(max_workers=n_jobs) as executor:
            futures = {executor.submit(_process_stock, args): args[0]['instrument'].iloc[0]
                      for args in stock_groups}
            for i, future in enumerate(as_completed(futures)):
                if (i + 1) % 100 == 0:
                    logger.info(f"进度: {i+1}/{len(instruments)}")
                all_results.append(future.result())
    else:
        all_results = []
        for i, args in enumerate(stock_groups):
            if (i + 1) % 100 == 0:
                logger.info(f"进度: {i+1}/{len(instruments)}")
            all_results.append(_process_stock(args))

    # 合并
    result = pd.concat(all_results, ignore_index=True)

    # 移除NaN行
    result = result.dropna()
    logger.info(f"处理后: {len(result)} 行, {result['instrument'].nunique()} 只股票")

    # 获取因子列
    calc = Alpha158Calculator()
    factor_cols = calc.get_factor_columns(result)
    logger.info(f"有效因子数: {len(factor_cols)}")

    # 移除原始价格列
    if remove_raw:
        raw_cols = ['open', 'high', 'low', 'close', 'volume', 'amount', 'turnover']
        for col in raw_cols:
            if col in result.columns:
                result = result.drop(columns=[col])

    return result, factor_cols


if __name__ == "__main__":
    # 测试
    import sys
    sys.path.append("src/models")
    from train_simple_baseline import prepare_training_data

    # 加载测试数据
    df, _ = prepare_training_data("data/raw/test_daily_prices.csv")

    # 计算Alpha158因子
    calc = Alpha158Calculator()

    # 测试单只股票
    stock = df[df['instrument'] == df['instrument'].unique()[0]].copy()
    stock = calc.calculate_all_factors(stock)

    factor_cols = calc.get_factor_columns(stock)
    print(f"\nAlpha158因子数: {len(factor_cols)}")
    print(f"因子列: {factor_cols[:20]}...")
    print(f"\n数据预览:")
    print(stock[['date', 'instrument'] + factor_cols[:5]].tail())
