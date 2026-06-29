#!/usr/bin/env python
"""更新持仓信息脚本

从东方财富网页版抓取持仓数据并更新到 configs/holdings.json

用法:
    # 首次运行（需要手动登录）
    python scripts/update_holdings.py --no-headless

    # 后续更新（使用保存的登录状态）
    python scripts/update_holdings.py
"""

import sys
from pathlib import Path

# 添加项目根目录到路径
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.data_pipeline.eastmoney_holdings import update_holdings
from loguru import logger


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="更新东方财富持仓信息")
    parser.add_argument("--no-headless", action="store_true", help="显示浏览器窗口（首次登录需要）")
    parser.add_argument("--force-login", action="store_true", help="强制重新登录")

    args = parser.parse_args()

    success = update_holdings(
        headless=not args.no_headless,
        force_login=args.force_login,
    )

    if not success and args.no_headless is False:
        logger.info("提示: 首次运行请使用 --no-headless 参数进行手动登录")

    sys.exit(0 if success else 1)
