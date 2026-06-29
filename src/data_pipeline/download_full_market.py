"""全市场A股数据下载 - Stage 1

获取沪深300+中证500+中证1000成分股，5年历史数据。
"""

import akshare as ak
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from loguru import logger
import time
from typing import List, Set
from concurrent.futures import ThreadPoolExecutor, as_completed
import multiprocessing


# 主要指数代码
INDEX_MAP = {
    '沪深300': '000300',
    '中证500': '000905',
    '中证1000': '000852'
}


def get_index_constituents(index_code: str) -> List[str]:
    """获取指数成分股"""
    try:
        df = ak.index_stock_cons(symbol=index_code)
        return df['品种代码'].tolist()
    except Exception as e:
        logger.warning(f"获取指数 {index_code} 成分股失败: {e}")
        return []


def get_all_stocks() -> Set[str]:
    """获取所有目标股票代码（去重）"""
    all_codes = set()

    for name, code in INDEX_MAP.items():
        logger.info(f"获取 {name} 成分股...")
        codes = get_index_constituents(code)
        all_codes.update(codes)
        logger.info(f"  {name}: {len(codes)} 只")

    logger.info(f"总计去重后: {len(all_codes)} 只股票")
    return all_codes


def download_single_stock(code: str, start_date: str, end_date: str) -> pd.DataFrame | None:
    """下载单只股票数据"""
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
            return df

    except Exception as e:
        logger.debug(f"{code}: {e}")

    return None


def download_full_market(
    years: int = 5,
    max_workers: int = 4,
    use_cache: bool = True
):
    """下载全市场数据

    Args:
        years: 历史年数
        max_workers: 并发线程数
        use_cache: 是否使用缓存
    """
    logger.info("=" * 70)
    logger.info(" 全市场数据下载 - Stage 1")
    logger.info("=" * 70)

    save_dir = Path("data/raw")
    save_dir.mkdir(parents=True, exist_ok=True)

    # 日期范围
    end_date = datetime.now()
    start_date = end_date - timedelta(days=years*365)
    start_str = start_date.strftime("%Y%m%d")
    end_str = end_date.strftime("%Y%m%d")

    logger.info(f"日期范围: {start_date.date()} - {end_date.date()}")

    # 检查缓存
    cache_file = save_dir / f"full_market_{years}y.parquet"
    if use_cache and cache_file.exists():
        logger.info(f"发现缓存文件: {cache_file}")
        cached = pd.read_parquet(cache_file)
        logger.info(f"缓存数据: {len(cached)} 行, {cached['instrument'].nunique()} 只股票")

        # 检查是否需要更新
        last_date = pd.to_datetime(cached['date']).max()
        if (end_date - last_date).days <= 2:
            logger.info("数据是最新的，无需更新")
            return cached
        else:
            logger.info(f"数据过期（最新: {last_date.date()}），继续下载...")

    # 获取股票列表
    all_codes = get_all_stocks()
    logger.info(f"\n开始下载 {len(all_codes)} 只股票数据...")

    # 下载（使用线程池）
    all_data = []
    failed_codes = []
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(download_single_stock, code, start_str, end_str): code
            for code in all_codes
        }

        for i, future in enumerate(as_completed(futures)):
            code = futures[future]
            if (i + 1) % 100 == 0:
                elapsed = time.time() - start_time
                speed = (i + 1) / elapsed
                eta = (len(all_codes) - i - 1) / speed
                logger.info(f"进度: {i+1}/{len(all_codes)} ({(i+1)/len(all_codes)*100:.1f}%) | "
                           f"ETA: {int(eta//60)}分{int(eta%60)}秒")

            try:
                df = future.result(timeout=30)
                if df is not None:
                    all_data.append(df)
                else:
                    failed_codes.append(code)
            except Exception as e:
                logger.debug(f"{code}: 超时或失败")
                failed_codes.append(code)

            # 控制请求速度
            time.sleep(0.05)

    logger.info(f"\n下载完成: {len(all_data)}/{len(all_codes)} 只股票成功")

    if failed_codes:
        logger.warning(f"失败 {len(failed_codes)} 只: {failed_codes[:10]}...")

    # 合并数据
    if all_data:
        combined = pd.concat(all_data, ignore_index=True)

        # 标准化列名
        column_map = {
            "日期": "date",
            "开盘": "open",
            "收盘": "close",
            "最高": "high",
            "最低": "low",
            "成交量": "volume",
            "成交额": "amount",
            "换手率": "turnover"
        }
        combined = combined.rename(columns=column_map)

        # 数据清洗
        combined['date'] = pd.to_datetime(combined['date'])

        numeric_cols = ['open', 'high', 'low', 'close', 'volume', 'amount', 'turnover']
        for col in numeric_cols:
            if col in combined.columns:
                combined[col] = pd.to_numeric(combined[col], errors='coerce')

        # 移除无效行
        combined = combined.dropna(subset=['close'])

        # 排序
        combined = combined.sort_values(['instrument', 'date']).reset_index(drop=True)

        # 保存为parquet（更高效）
        combined.to_parquet(cache_file, index=False)
        logger.success(f"\n数据保存: {cache_file}")
        logger.info(f"总计: {len(combined):,} 行, {combined['instrument'].nunique()} 只股票")
        logger.info(f"日期范围: {combined['date'].min()} - {combined['date'].max()}")

        # 保存股票池
        instruments_dir = Path("data/instruments")
        instruments_dir.mkdir(parents=True, exist_ok=True)

        all_instruments = sorted(combined['instrument'].unique())
        for idx_name, idx_code in INDEX_MAP.items():
            idx_file = instruments_dir / f"{idx_code}.txt"
            # 获取该指数成分股
            idx_codes = get_index_constituents(idx_code)
            idx_instruments = [f"{'sh' if c.startswith('6') else 'sz'}{c}"
                              for c in idx_codes]
            idx_instruments = [x for x in idx_instruments if x in all_instruments]
            with open(idx_file, "w") as f:
                f.write("\n".join(sorted(idx_instruments)))
            logger.info(f"{idx_name} 股票池: {len(idx_instruments)} 只")

        # 全市场股票池
        with open(instruments_dir / "all.txt", "w") as f:
            f.write("\n".join(all_instruments))

        return combined

    logger.error("没有成功下载任何数据")
    return None


if __name__ == "__main__":
    # 下载5年全市场数据
    download_full_market(years=5, max_workers=4)
    logger.info("\n全市场数据下载完成")
