"""将CSV数据转换为Qlib格式

Qlib使用特定的目录结构和文件格式存储数据。
"""

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
import pickle
from datetime import datetime


def convert_csv_to_qlib_format():
    """将CSV数据转换为Qlib格式"""

    csv_path = Path("data/raw/test_daily_prices.csv")
    if not csv_path.exists():
        logger.error(f"数据文件不存在: {csv_path}")
        return False

    # 读取数据
    logger.info(f"读取数据: {csv_path}")
    df = pd.read_csv(csv_path)

    # 检查列
    logger.info(f"数据列: {df.columns.tolist()}")
    logger.info(f"数据量: {len(df)} 行, {df['instrument'].nunique()} 只股票")

    # 转换日期格式
    df['date'] = pd.to_datetime(df['date'])

    # 确保数值列正确
    numeric_cols = ['open', 'high', 'low', 'close', 'volume', 'amount']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    # 按日期分组保存（Qlib格式）
    qlib_data_dir = Path("~/.qlib/qlib_data/cn_data/snapshots").expanduser()
    qlib_data_dir.mkdir(parents=True, exist_ok=True)

    logger.info("转换数据为Qlib snapshot格式...")

    # 按日期分组
    grouped = df.groupby('date')

    for date, group in grouped:
        # 创建年/月目录
        year = date.year
        month = f"{date.month:02d}"
        day_dir = qlib_data_dir / str(year) / month
        day_dir.mkdir(parents=True, exist_ok=True)

        # 保存该日的snapshot
        filename = f"{date.strftime('%Y%m%d')}.pkl"
        filepath = day_dir / filename

        # 转换为Qlib期望的格式
        # 格式: DataFrame with index=instruments, columns=[open, high, low, close, volume, amount]
        snapshot = group.set_index('instrument')[numeric_cols]

        # 保存
        with open(filepath, 'wb') as f:
            pickle.dump(snapshot, f)

    logger.success(f"Qlib数据转换完成")
    logger.info(f"数据目录: {qlib_data_dir}")
    logger.info(f"日期范围: {df['date'].min()} - {df['date'].max()}")

    # 更新instruments文件
    instruments_dir = Path("~/.qlib/qlib_data/cn_data/instruments").expanduser()
    instruments_dir.mkdir(parents=True, exist_ok=True)

    instruments = sorted(df['instrument'].unique())
    with open(instruments_dir / "all.txt", "w") as f:
        f.write("\n".join(instruments))

    logger.info(f"股票池更新: {len(instruments)} 只")

    return True


def create_simple_qlib_data():
    """创建简化的Qlib数据用于测试"""

    # 直接使用pandas数据作为数据源
    logger.info("创建简化Qlib数据...")

    csv_path = Path("data/raw/test_daily_prices.csv")
    if not csv_path.exists():
        logger.error(f"数据文件不存在: {csv_path}")
        return False

    df = pd.read_csv(csv_path)
    df['date'] = pd.to_datetime(df['date'])

    # 按股票分组保存
    stocks_data_dir = Path("~/.qlib/qlib_data/cn_data/stocks").expanduser()
    stocks_data_dir.mkdir(parents=True, exist_ok=True)

    for instrument in df['instrument'].unique():
        stock_df = df[df['instrument'] == instrument].copy()
        stock_df = stock_df.sort_values('date')
        stock_df = stock_df.set_index('date')

        # 保存
        filepath = stocks_data_dir / f"{instrument}.pkl"
        stock_df.to_pickle(filepath)

    logger.success(f"股票数据保存: {stocks_data_dir}")
    logger.info(f"股票数: {df['instrument'].nunique()}")

    return True


if __name__ == "__main__":
    logger.info("开始转换...")

    # 尝试转换为Qlib snapshot格式
    # convert_csv_to_qlib_format()

    # 创建简化版本
    create_simple_qlib_data()

    logger.info("转换完成")
