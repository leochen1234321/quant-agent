"""全市场数据预处理脚本

预先计算Alpha158因子并保存，避免每次训练重新计算。
"""

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
import sys

sys.path.insert(0, "src/features")
from alpha158 import prepare_alpha158_data


def preprocess_full_market(
    input_path: str = "data/raw/full_market_5y.parquet",
    output_path: str = "data/processed/full_market_alpha158.parquet",
    forward_days: int = 5,
    n_jobs: int = 4
):
    """预处理全市场数据

    Args:
        input_path: 原始数据路径
        output_path: 输出路径
        forward_days: 标签向前天数
        n_jobs: 并行任务数
    """
    logger.info("=" * 60)
    logger.info(" 全市场数据预处理")
    logger.info("=" * 60)

    # 检查缓存
    output_file = Path(output_path)
    if output_file.exists():
        logger.info(f"缓存已存在: {output_file}")
        cached = pd.read_parquet(output_file)
        logger.info(f"缓存数据: {len(cached):,} 行, {cached['instrument'].nunique()} 只股票")
        return cached

    # 读取数据
    logger.info(f"读取数据: {input_path}")
    df = pd.read_parquet(input_path)
    logger.info(f"原始数据: {len(df):,} 行, {df['instrument'].nunique()} 只股票")

    # 计算因子
    logger.info(f"使用 {n_jobs} 个进程并行计算因子...")
    result, factor_cols = prepare_alpha158_data(
        df,
        forward_days=forward_days,
        n_jobs=n_jobs
    )

    # 保存
    output_file.parent.mkdir(parents=True, exist_ok=True)
    result.to_parquet(output_file, index=False)
    logger.success(f"\n数据已保存: {output_file}")
    logger.info(f"处理后: {len(result):,} 行, {result['instrument'].nunique()} 只股票")
    logger.info(f"因子数: {len(factor_cols)}")

    # 保存因子列表
    factor_list_path = output_file.parent / "alpha158_factors.txt"
    with open(factor_list_path, "w") as f:
        f.write("\n".join(factor_cols))
    logger.info(f"因子列表: {factor_list_path}")

    return result


if __name__ == "__main__":
    import time
    start = time.time()

    preprocess_full_market(n_jobs=4)

    elapsed = time.time() - start
    logger.info(f"\n总耗时: {elapsed/60:.1f} 分钟")
