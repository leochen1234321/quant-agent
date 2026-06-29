#!/usr/bin/env python3
"""
Qlib官方数据下载脚本

使用Qlib自带的data server下载A股历史数据。
这是最可靠的数据获取方式。
"""

import argparse
import subprocess
import sys
from pathlib import Path
from loguru import logger


def check_qlib_installed():
    """检查Qlib是否已安装"""
    try:
        import qlib
        logger.info(f"Qlib版本: {qlib.__version__}")
        return True
    except ImportError:
        logger.error("Qlib未安装，请先运行: pip install pyqlib")
        return False


def download_qlib_data(target_dir: str, region: str = "cn", interval: str = "1d"):
    """
    下载Qlib数据

    Args:
        target_dir: 数据保存目录
        region: 区域代码 (cn, us)
        interval: 数据频率 (1d, 1h, 1m)
    """
    if not check_qlib_installed():
        return False

    target_path = Path(target_dir).expanduser()
    target_path.mkdir(parents=True, exist_ok=True)

    logger.info(f"开始下载数据到: {target_path}")
    logger.info("这可能需要一些时间，请耐心等待...")

    try:
        from qlib.tests.data import GetData

        # 使用Qlib的GetData工具
        data_getter = GetData()

        # 下载A股数据
        if region == "cn":
            logger.info("下载A股市场数据...")
            data_getter.cn_data_all(target_dir=str(target_path))
        else:
            logger.error(f"暂不支持区域: {region}")
            return False

        logger.success(f"数据下载完成: {target_path}")

        # 验证下载
        instruments_dir = target_path / "instruments"
        if instruments_dir.exists():
            files = list(instruments_dir.glob("*.txt"))
            logger.info(f"已下载 {len(files)} 个股票池文件")

        return True

    except Exception as e:
        logger.error(f"下载失败: {e}")
        logger.info("尝试手动下载...")

        # 手动使用命令行
        cmd = [
            sys.executable, "-m", "qlib.tests.data",
            "--target_dir", str(target_path),
            "--region", region
        ]

        logger.info(f"执行命令: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)

        if result.returncode == 0:
            logger.success("数据下载完成")
            return True
        else:
            logger.error(f"下载失败: {result.stderr}")
            return False


def verify_data(data_dir: str):
    """验证数据完整性"""
    from pathlib import Path

    data_path = Path(data_dir).expanduser()

    logger.info("验证数据完整性...")

    # 检查目录结构
    required_dirs = ["instruments"]
    for dir_name in required_dirs:
        dir_path = data_path / dir_name
        if not dir_path.exists():
            logger.warning(f"缺少目录: {dir_name}")
        else:
            logger.info(f"✓ {dir_name}")

    # 检查股票池文件
    instruments_dir = data_path / "instruments"
    if instruments_dir.exists():
        pools = ["all.txt", "csi300.txt", "csi500.txt"]
        for pool in pools:
            pool_path = instruments_dir / pool
            if pool_path.exists():
                with open(pool_path) as f:
                    count = len(f.read().splitlines())
                logger.info(f"✓ {pool}: {count} 只股票")


def init_qlib(data_dir: str = "~/.qlib/qlib_data/cn_data", region: str = "cn"):
    """初始化Qlib"""
    try:
        import qlib
        from qlib.constant import REG_CN

        qlib.init(provider_uri=data_dir, region=region)
        logger.success("Qlib初始化成功")

        # 打印基本信息
        from qlib.data import D
        instruments = D.instruments(market="csi300")
        logger.info(f"沪深300成分股: {len(instruments)} 只")

        return True

    except Exception as e:
        logger.error(f"Qlib初始化失败: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="下载Qlib数据")
    parser.add_argument("--target_dir", default="~/.qlib/qlib_data/cn_data",
                        help="数据保存目录")
    parser.add_argument("--region", default="cn", choices=["cn", "us"],
                        help="市场区域")
    parser.add_argument("--skip_download", action="store_true",
                        help="跳过下载，仅初始化")
    parser.add_argument("--verify_only", action="store_true",
                        help="仅验证数据")

    args = parser.parse_args()

    if args.verify_only:
        verify_data(args.target_dir)
        return

    if not args.skip_download:
        success = download_qlib_data(args.target_dir, args.region)
        if not success:
            logger.error("数据下载失败")
            sys.exit(1)

    # 验证数据
    verify_data(args.target_dir)

    # 初始化Qlib
    init_qlib(args.target_dir, args.region)


if __name__ == "__main__":
    main()
