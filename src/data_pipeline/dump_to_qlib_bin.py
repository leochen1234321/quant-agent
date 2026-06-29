"""将Akshare下载的CSV数据转换为Qlib bin格式

Qlib使用自定义的二进制格式存储数据，需要转换。
"""

import pandas as pd
import numpy as np
from pathlib import Path
from loguru import logger
from typing import Optional
import shutil

try:
    from qlib.constant import REG_CN
    from qlib.data.dataset import DatasetH
    from qlib.data.data import LocalDataHandler
except ImportError:
    logger.warning("Qlib未安装，无法使用dump功能")


class QlibDataDumper:
    """Qlib数据转换器"""

    def __init__(self, csv_dir: str = "data/raw", target_dir: str = "~/.qlib/qlib_data/cn_data"):
        self.csv_dir = Path(csv_dir).expanduser()
        self.target_dir = Path(target_dir).expanduser()
        self.target_dir.mkdir(parents=True, exist_ok=True)

    def convert_daily_prices(self):
        """转换日线价格为Qlib格式"""
        csv_path = self.csv_dir / "daily_prices.csv"

        if not csv_path.exists():
            logger.error(f"文件不存在: {csv_path}")
            return

        logger.info(f"读取日线数据: {csv_path}")
        df = pd.read_csv(csv_path)

        # 检查必要列
        required_cols = ["symbol", "date", "open", "high", "low", "close", "volume"]
        missing = [c for c in required_cols if c not in df.columns]
        if missing:
            logger.error(f"缺少列: {missing}")
            return

        # 转换为Qlib格式
        # Qlib期望的格式: instrument, datetime, open, high, low, close, volume, amount
        df = df.rename(columns={"symbol": "instrument"})

        # 按股票分组处理
        instruments = df["instrument"].unique()
        logger.info(f"共 {len(instruments)} 只股票")

        # 这里简化处理，实际需要使用Qlib的dump工具
        # 通常使用: qlib-data-getter 或 qlib.dump

        logger.info("数据转换需要Qlib dump工具")
        logger.info("建议使用: python scripts/get_data.py 下载官方数据")

    def prepare_qlib_format(self):
        """
        准备Qlib格式的数据

        Qlib期望的目录结构:
        ~/qlib/qlib_data/cn_data/
        ├── instruments/
        │   ├── all.txt
        │   ├── csi300.txt
        │   └── ...
        └── snapshots/
            ├── 2020/
            │   ├── 01/
            │   │   ├── 01.pkl
            │   │   └── ...
            └── ...
        """

        logger.info("准备Qlib格式数据...")

        # 创建instruments目录
        instruments_dir = self.target_dir / "instruments"
        instruments_dir.mkdir(parents=True, exist_ok=True)

        # 读取股票列表
        stock_list_path = self.csv_dir / "stock_list.csv"
        if stock_list_path.exists():
            df = pd.read_csv(stock_list_path)

            # 保存全市场股票
            all_codes = []
            for _, row in df.iterrows():
                code = row.get("证券代码", row.get("code", ""))
                if code:
                    # 添加市场前缀
                    if code.startswith("6"):
                        all_codes.append(f"SH{code}")
                    elif code.startswith(("0", "3")):
                        all_codes.append(f"SZ{code}")

            # 保存到all.txt
            with open(instruments_dir / "all.txt", "w") as f:
                f.write("\n".join(all_codes))

            logger.info(f"保存 {len(all_codes)} 只股票到 instruments/all.txt")

        logger.info(f"Qlib数据目录: {self.target_dir}")
        logger.warning("注意: 完整的数据dump需要使用Qlib官方工具")


def prepare_simple_data():
    """
    准备简化的测试数据

    用于Stage 0快速验证
    """
    logger.info("准备简化测试数据...")

    # 创建最小化股票池（沪深300部分成分股）
    test_stocks = [
        "sh600000",  # 浦发银行
        "sh600519",  # 贵州茅台
        "sh601318",  # 中国平安
        "sz000001",  # 平安银行
        "sz000002",  # 万科A
        "sz300750",  # 宁德时代
    ]

    instruments_dir = Path("~/.qlib/qlib_data/cn_data/instruments").expanduser()
    instruments_dir.mkdir(parents=True, exist_ok=True)

    with open(instruments_dir / "csi300_test.txt", "w") as f:
        f.write("\n".join(test_stocks))

    logger.info(f"测试股票池保存: {len(test_stocks)} 只")
    logger.info(f"文件: {instruments_dir / 'csi300_test.txt'}")


def main():
    """主函数"""
    dumper = QlibDataDumper()

    # 尝试转换
    dumper.convert_daily_prices()

    # 准备Qlib格式
    dumper.prepare_qlib_format()

    # 或者创建最小测试数据
    prepare_simple_data()


if __name__ == "__main__":
    main()
