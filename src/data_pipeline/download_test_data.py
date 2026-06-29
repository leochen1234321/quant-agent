"""下载测试数据 - Stage 0 验证用

只下载部分股票的近期数据，用于快速验证系统功能。
"""

import akshare as ak
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from loguru import logger
import time


def download_test_data():
    """下载测试数据"""
    logger.info("开始下载测试数据...")

    save_dir = Path("data/raw")
    save_dir.mkdir(parents=True, exist_ok=True)

    # 1. 获取沪深300成分股
    logger.info("获取沪深300成分股...")
    csi300 = ak.index_stock_cons(symbol='000300')
    stock_codes = csi300['品种代码'].tolist()
    logger.info(f"共 {len(stock_codes)} 只股票")

    # 2. 下载前50只股票的最近一年数据
    test_codes = stock_codes[:50]
    start_date = (datetime.now() - timedelta(days=365)).strftime("%Y%m%d")
    end_date = datetime.now().strftime("%Y%m%d")

    logger.info(f"下载前{len(test_codes)}只股票的数据 ({start_date} - {end_date})...")

    all_data = []
    for i, code in enumerate(test_codes):
        try:
            df = ak.stock_zh_a_hist(
                symbol=code,
                period="daily",
                start_date=start_date,
                end_date=end_date,
                adjust="qfq"
            )

            if df is not None and len(df) > 0:
                # 添加市场前缀
                market = "sh" if code.startswith("6") else "sz"
                df["instrument"] = f"{market}{code}"
                all_data.append(df)
                logger.info(f"[{i+1}/{len(test_codes)}] {code}: {len(df)} 行")
            else:
                logger.warning(f"[{i+1}/{len(test_codes)}] {code}: 无数据")

        except Exception as e:
            logger.warning(f"[{i+1}/{len(test_codes)}] {code}: 失败 - {e}")

        # 避免请求过快
        time.sleep(0.2)

    # 3. 合并数据
    if all_data:
        combined = pd.concat(all_data, ignore_index=True)

        # 标准化列名（Qlib格式）
        column_map = {
            "日期": "date",
            "开盘": "open",
            "收盘": "close",
            "最高": "high",
            "最低": "low",
            "成交量": "volume",
            "成交额": "amount"
        }
        combined = combined.rename(columns=column_map)

        # 保存
        output_file = save_dir / "test_daily_prices.csv"
        combined.to_csv(output_file, index=False)
        logger.success(f"测试数据保存: {output_file}")
        logger.info(f"总计: {len(combined)} 行, {combined['instrument'].nunique()} 只股票")

        # 4. 生成股票池文件
        instruments_dir = Path("~/.qlib/qlib_data/cn_data/instruments").expanduser()
        instruments_dir.mkdir(parents=True, exist_ok=True)

        test_stocks = combined['instrument'].unique().tolist()
        with open(instruments_dir / "csi300_test.txt", "w") as f:
            f.write("\n".join(test_stocks))

        logger.info(f"测试股票池: {len(test_stocks)} 只")
        logger.info(f"保存到: {instruments_dir / 'csi300_test.txt'}")

    return all_data


if __name__ == "__main__":
    download_test_data()
    logger.info("测试数据下载完成")
