"""数据更新模块 - 增量更新最新行情"""

import akshare as ak
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta, date
from loguru import logger
from typing import Optional, Set, Tuple
import time

from .utils import format_instrument


class OnlineDataUpdater:
    """在线推理数据更新器

    策略：
    - 首次：下载180天历史数据
    - 增量：只下载最近7天数据，合并到历史

    instrument格式：sh600000 或 sz000001
    """

    def __init__(self, data_dir: str = "data/online"):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

        # 数据路径
        self.data_path = self.data_dir / "latest_data.parquet"
        self.name_map_path = self.data_dir / "stock_name_map.json"
        self.historical_path = Path("data/processed/tradeable_a_alpha158_cleaned.parquet")

        # 增量下载天数（多下几天确保不遗漏）
        self.incremental_days = 7

    def get_stock_list(self) -> Set[str]:
        """获取可交易A股列表（排除科创板、创业板、ST）"""
        logger.info("获取股票列表...")

        try:
            all_stocks = ak.stock_info_a_code_name()
            codes = all_stocks['code'].tolist()

            # 保存股票名称映射
            name_map = dict(zip(all_stocks['code'], all_stocks['name']))
            self._save_name_map(name_map)
        except Exception as e:
            logger.warning(f"获取股票列表失败: {e}，使用备用方法")
            all_stocks = ak.stock_zh_a_spot_em()
            codes = all_stocks['代码'].tolist()

            # 保存股票名称映射
            name_map = dict(zip(all_stocks['代码'], all_stocks['名称']))
            self._save_name_map(name_map)

        # 过滤
        filtered = []
        for code in codes:
            code_str = str(code).zfill(6)
            if any(code_str.startswith(pfx) for pfx in ['688', '300', '920', '8', '4']):
                continue
            filtered.append(code_str)

        logger.info(f"可交易股票: {len(filtered)} 只")
        return set(filtered)

    def _save_name_map(self, name_map: dict):
        """保存股票名称映射"""
        import json
        try:
            with open(self.name_map_path, 'w', encoding='utf-8') as f:
                json.dump(name_map, f, ensure_ascii=False)
            logger.info(f"股票名称映射已保存: {len(name_map)} 只")
        except Exception as e:
            logger.warning(f"保存名称映射失败: {e}")

    def load_name_map(self) -> dict:
        """加载股票名称映射"""
        import json
        if self.name_map_path.exists():
            try:
                with open(self.name_map_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"加载名称映射失败: {e}")
        return {}

    def get_st_stocks(self) -> Set[str]:
        """获取ST股票列表"""
        try:
            df = ak.stock_zh_a_spot_em()
            st_codes = df[df['名称'].str.contains('ST', na=False)]['代码'].tolist()
            return {str(c).zfill(6) for c in st_codes}
        except Exception as e:
            logger.warning(f"获取ST列表失败: {e}")
            return set()

    def download_data(
        self,
        stock_list: Set[str],
        start_date: str,
        end_date: str
    ) -> pd.DataFrame:
        """下载指定日期范围的数据

        Args:
            stock_list: 股票代码集合（6位数字）
            start_date: 开始日期 (YYYYMMDD)
            end_date: 结束日期 (YYYYMMDD)

        Returns:
            合并后的行情数据（instrument格式：sh600000 或 sz000001）
        """
        logger.info(f"下载数据: {start_date} - {end_date} ({len(stock_list)} 只股票)")

        all_data = []
        failed = []

        for i, code in enumerate(stock_list):
            if (i + 1) % 500 == 0:
                logger.info(f"进度: {i+1}/{len(stock_list)}")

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
                    df['instrument'] = f"{market}{code}"
                    all_data.append(df)
                else:
                    failed.append(code)
            except Exception as e:
                failed.append(code)

            # 减少延迟加速下载（akshare对并发限制严格，串行更稳定）
            time.sleep(0.005)

        logger.info(f"下载完成: {len(all_data)}/{len(stock_list)} 成功")
        if failed:
            logger.warning(f"失败: {len(failed)} 只")

        if not all_data:
            raise ValueError("没有下载到任何数据")

        return self._process_downloaded_data(all_data)

    def _process_downloaded_data(self, all_data: list) -> pd.DataFrame:
        """处理下载的数据"""
        # 合并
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
        combined['date'] = pd.to_datetime(combined['date'])

        # 类型转换
        numeric_cols = ['open', 'high', 'low', 'close', 'volume', 'amount', 'turnover']
        for col in numeric_cols:
            if col in combined.columns:
                combined[col] = pd.to_numeric(combined[col], errors='coerce')

        combined = combined.dropna(subset=['close'])
        combined = combined.sort_values(['instrument', 'date']).reset_index(drop=True)

        return combined

    def _load_cached_data(self) -> Optional[pd.DataFrame]:
        """加载缓存的在线数据"""
        if self.data_path.exists():
            df = pd.read_parquet(self.data_path)
            df['date'] = pd.to_datetime(df['date'])
            return df
        return None

    def _load_initial_data(self) -> Optional[pd.DataFrame]:
        """加载历史训练数据作为初始数据"""
        if self.historical_path.exists():
            df = pd.read_parquet(self.historical_path)
            # 只保留OHLCV列
            ohlcv_cols = ['date', 'instrument', 'open', 'high', 'low', 'close', 'volume', 'amount', 'turnover']
            available_cols = [c for c in ohlcv_cols if c in df.columns]
            df = df[available_cols].copy()
            df['date'] = pd.to_datetime(df['date'])
            return df
        return None

    def _get_date_range_for_download(self, cached_data: Optional[pd.DataFrame]) -> Tuple[str, str, bool]:
        """获取需要下载的日期范围

        Returns:
            (start_date, end_date, is_incremental) 或 (None, None, True) 表示无需更新
        """
        today = date.today()

        # 首次运行或缓存为空
        if cached_data is None or len(cached_data) == 0:
            # 下载180天作为初始数据
            start_date = datetime.now() - timedelta(days=180)
            end_date = datetime.now()
            logger.info("首次运行，下载180天历史数据")
            return (
                start_date.strftime("%Y%m%d"),
                end_date.strftime("%Y%m%d"),
                False
            )

        # 增量更新 - 检查数据是否最新
        last_date = cached_data['date'].max().date()
        days_since_update = (today - last_date).days

        # 如果数据是今天或昨天的，视为最新（考虑节假日和盘后更新）
        if days_since_update <= 1:
            logger.info(f"数据已是最新: {last_date}")
            return None, None, True

        # 计算下载范围
        end_date = datetime.now()
        start_date = end_date - timedelta(days=self.incremental_days + 3)

        # 确保不重复下载已有数据
        if start_date.date() < last_date:
            start_date = datetime.combine(last_date, datetime.min.time()) + timedelta(days=1)

        logger.info(f"增量更新: 从 {start_date.date()} 到 {today} ({days_since_update}天)")
        return (
            start_date.strftime("%Y%m%d"),
            end_date.strftime("%Y%m%d"),
            True
        )

    def _merge_data(
        self,
        cached_data: Optional[pd.DataFrame],
        new_data: pd.DataFrame,
        is_incremental: bool
    ) -> pd.DataFrame:
        """合并缓存数据和新数据"""
        if cached_data is None or not is_incremental:
            return new_data

        # 增量合并：去除重复日期
        cached = cached_data.copy()
        last_cached_date = cached['date'].max()

        # 只保留新数据中更新的部分
        new_data = new_data[new_data['date'] > last_cached_date]

        if len(new_data) == 0:
            logger.info("没有新数据需要合并")
            return cached

        logger.info(f"合并增量数据: {len(new_data):,} 行")

        # 合并
        merged = pd.concat([cached, new_data], ignore_index=True)
        merged = merged.sort_values(['instrument', 'date']).reset_index(drop=True)

        # 去重（同一股票同一日期保留最新）
        merged = merged.drop_duplicates(subset=['instrument', 'date'], keep='last')

        return merged

    def update(self, force_download: bool = False) -> pd.DataFrame:
        """执行更新

        Args:
            force_download: 是否强制重新下载

        Returns:
            更新后的数据
        """
        logger.info("=" * 60)
        logger.info(" 数据更新 (增量模式)")
        logger.info("=" * 60)

        # 加载缓存
        cached_data = self._load_cached_data() if not force_download else None

        # 初始化时使用历史数据
        if cached_data is None and not force_download:
            cached_data = self._load_initial_data()
            if cached_data is not None:
                logger.info(f"从历史数据初始化: {len(cached_data):,} 行")

        # 获取下载日期范围
        start_date, end_date, is_incremental = self._get_date_range_for_download(cached_data)

        # 如果数据已是最新
        if start_date is None:
            return cached_data

        # 获取股票列表
        stock_list = self.get_stock_list()
        st_stocks = self.get_st_stocks()
        stock_list = stock_list - st_stocks
        logger.info(f"排除ST后: {len(stock_list)} 只")

        # 下载数据
        new_data = self.download_data(stock_list, start_date, end_date)

        # 合并数据
        merged = self._merge_data(cached_data, new_data, is_incremental)

        # 只保留最近365天数据（避免文件过大）
        cutoff_date = merged['date'].max() - pd.Timedelta(days=365)
        merged = merged[merged['date'] >= cutoff_date]

        # 保存
        merged.to_parquet(self.data_path, index=False)

        logger.success(f"数据保存: {self.data_path}")
        logger.info(f"总计: {len(merged):,} 行, {merged['instrument'].nunique()} 只股票")
        logger.info(f"日期范围: {merged['date'].min()} - {merged['date'].max()}")

        return merged


def main():
    """测试数据更新"""
    updater = OnlineDataUpdater()

    # 测试增量更新
    data = updater.update()

    print(f"\n数据预览:")
    print(data.tail())


if __name__ == "__main__":
    main()
