"""全市场A股数据下载 - 只包含可交易股票

排除：科创板(688)、创业板(300)、ST股票
保留：主板(600/000/002)、北交所(8xx/4xx可选)
"""

import akshare as ak
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from loguru import logger
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Set, List


def get_all_a_stocks(exclude_st: bool = True) -> Set[str]:
    """获取全部A股列表

    Args:
        exclude_st: 是否排除ST股票

    Returns:
        可交易A股股票代码集合
    """
    logger.info("获取全市场A股列表...")

    try:
        # 方法1: 使用stock_info_a_code_name获取全部A股
        all_stocks = ak.stock_info_a_code_name()
        codes = all_stocks['code'].tolist()
        logger.info(f"全部A股数量: {len(codes)}")
    except Exception as e:
        logger.warning(f"方法1失败: {e}")
        # 备用方法: 使用stock_zh_a_spot_em
        try:
            all_stocks = ak.stock_zh_a_spot_em()
            codes = all_stocks['代码'].tolist()
            logger.info(f"备用方法获取数量: {len(codes)}")
        except:
            logger.error("获取股票列表失败")
            return set()

    # 过滤不可交易的板块
    filtered = []
    excluded = {'688', '300', '8', '4'}  # 科创板、创业板、北交所

    for code in codes:
        code_str = str(code).zfill(6)

        # 排除
        if any(code_str.startswith(pfx) for pfx in excluded):
            continue

        # 排除ST（如果启用）
        if exclude_st:
            # 需要获取股票名称来判断是否ST
            # 这里先暂存，后续处理
            pass

        filtered.append(code_str)

    logger.info(f"过滤后可交易股票: {len(filtered)} 只")
    logger.info(f"  - 上海主板(6): {len([c for c in filtered if c.startswith('6')])}")
    logger.info(f"  - 深圳主板(0): {len([c for c in filtered if c.startswith('0')])}")

    return set(filtered)


def get_st_stocks() -> Set[str]:
    """获取ST股票列表"""
    logger.info("获取ST股票列表...")
    st_stocks = set()

    try:
        # 使用stock_zh_a_spot_em获取ST信息
        df = ak.stock_zh_a_spot_em()
        st_names = df[df['名称'].str.contains('ST', na=False)]['代码'].tolist()
        st_stocks = {str(c).zfill(6) for c in st_names}
        logger.info(f"ST股票数量: {len(st_stocks)}")
    except Exception as e:
        logger.warning(f"获取ST列表失败: {e}")

    return st_stocks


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
            market = "sh" if code.startswith("6") else "sz"
            df["instrument"] = f"{market}{code}"
            return df

    except Exception as e:
        pass

    return None


def download_tradeable_a_stocks(
    years: int = 5,
    max_workers: int = 4,
    exclude_st: bool = True
):
    """下载可交易A股数据

    Args:
        years: 历史年数
        max_workers: 并发数
        exclude_st: 是否排除ST股票
    """
    logger.info("=" * 70)
    logger.info(" 全市场可交易A股下载")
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
    cache_file = save_dir / f"tradeable_a_stocks_{years}y.parquet"
    if cache_file.exists():
        logger.info(f"缓存存在: {cache_file}")
        cached = pd.read_parquet(cache_file)
        logger.info(f"缓存: {len(cached):,} 行, {cached['instrument'].nunique()} 只股票")

        last_date = pd.to_datetime(cached['date']).max()
        if (end_date - last_date).days <= 2:
            logger.info("数据是最新的")
            return cached

    # 获取股票列表
    all_codes = get_all_a_stocks(exclude_st=exclude_st)

    # 获取ST股票
    if exclude_st:
        st_stocks = get_st_stocks()
        all_codes = all_codes - st_stocks
        logger.info(f"排除ST后: {len(all_codes)} 只股票")

    if len(all_codes) == 0:
        logger.error("没有可下载的股票")
        return None

    logger.info(f"\n开始下载 {len(all_codes)} 只股票数据...")

    # 下载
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
            if (i + 1) % 500 == 0:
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
            except Exception:
                failed_codes.append(code)

            time.sleep(0.03)  # 控制请求速度

    logger.info(f"\n下载完成: {len(all_data)}/{len(all_codes)} 只股票成功")
    if failed_codes:
        logger.warning(f"失败 {len(failed_codes)} 只")

    # 合并保存
    if all_data:
        combined = pd.concat(all_data, ignore_index=True)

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
        combined['date'] = pd.to_datetime(combined['date'])

        numeric_cols = ['open', 'high', 'low', 'close', 'volume', 'amount', 'turnover']
        for col in numeric_cols:
            if col in combined.columns:
                combined[col] = pd.to_numeric(combined[col], errors='coerce')

        combined = combined.dropna(subset=['close'])
        combined = combined.sort_values(['instrument', 'date']).reset_index(drop=True)

        combined.to_parquet(cache_file, index=False)
        logger.success(f"\n数据保存: {cache_file}")
        logger.info(f"总计: {len(combined):,} 行, {combined['instrument'].nunique()} 只股票")
        logger.info(f"日期范围: {combined['date'].min()} - {combined['date'].max()}")

        return combined

    return None


if __name__ == "__main__":
    download_tradeable_a_stocks(years=5, max_workers=4, exclude_st=True)
    logger.info("\n下载完成")
