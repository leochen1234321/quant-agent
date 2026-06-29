"""从Akshare增量更新A股数据

支持：基础行情、财务数据、公告等
"""

import akshare as ak
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional
from loguru import logger
import time


class AkshareDataUpdater:
    """Akshare数据更新器"""

    def __init__(self, save_dir: str = "data/raw"):
        self.save_dir = Path(save_dir)
        self.save_dir.mkdir(parents=True, exist_ok=True)

    def get_stock_list(self) -> pd.DataFrame:
        """获取A股股票列表"""
        logger.info("获取股票列表...")

        try:
            # 沪深A股（API已更新，使用symbol参数）
            sh_list = ak.stock_info_sh_name_code(symbol="主板A股")
            sz_list = ak.stock_info_sz_name_code(symbol="A股列表")
        except Exception as e:
            logger.warning(f"使用新API失败: {e}，尝试备用方法...")
            # 备用方法
            try:
                sh_list = ak.stock_info_sh_name_code("主板A股")
                sz_list = ak.stock_info_sz_name_code("A股列表")
            except:
                logger.error("获取股票列表失败，使用stock_zh_a_spot_em")
                # 最后备用方案：从实时行情获取
                spot_df = ak.stock_zh_a_spot_em()
                spot_df = spot_df[['代码', '名称']].copy()
                spot_df.columns = ['证券代码', '证券名称']
                # 添加市场标识
                spot_df['market'] = spot_df['证券代码'].apply(
                    lambda x: 'SH' if x.startswith('6') else 'SZ'
                )
                spot_df.to_csv(self.save_dir / "stock_list.csv", index=False, encoding="utf-8")
                logger.info(f"股票列表保存: {len(spot_df)} 只")
                return spot_df

        sh_list["market"] = "SH"
        sz_list["market"] = "SZ"

        df = pd.concat([sh_list, sz_list], ignore_index=True)
        df.to_csv(self.save_dir / "stock_list.csv", index=False, encoding="utf-8")

        logger.info(f"股票列表保存: {len(df)} 只")
        return df

    def get_daily_data(self, symbol: str, start_date: str, end_date: str) -> Optional[pd.DataFrame]:
        """
        获取单股票日线数据

        Args:
            symbol: 股票代码，如 "600000" 或 "000001"
            start_date: 开始日期
            end_date: 结束日期
        """
        try:
            # 根据代码前缀判断市场
            if symbol.startswith("6"):
                market = "sh"
            else:
                market = "sz"

            # Akshare接口
            df = ak.stock_zh_a_hist(
                symbol=symbol,
                period="daily",
                start_date=start_date.replace("-", ""),
                end_date=end_date.replace("-", ""),
                adjust="qfq"  # 前复权
            )

            if df is None or len(df) == 0:
                return None

            # 标准化列名
            df = df.rename(columns={
                "日期": "date",
                "开盘": "open",
                "收盘": "close",
                "最高": "high",
                "最低": "low",
                "成交量": "volume",
                "成交额": "amount",
                "换手率": "turnover",
                "涨跌幅": "pct_chg",
                "涨跌额": "change",
                "振幅": "amplitude"
            })

            # 添加市场前缀
            df["symbol"] = f"{market}{symbol}"

            return df[["symbol", "date", "open", "close", "high", "low",
                      "volume", "amount", "turnover", "pct_chg"]]

        except Exception as e:
            logger.warning(f"获取 {symbol} 数据失败: {e}")
            return None

    def update_all_stocks(self, start_date: str, end_date: Optional[str] = None):
        """
        更新所有股票的日线数据

        Args:
            start_date: 开始日期
            end_date: 结束日期，默认为昨天
        """
        if end_date is None:
            end_date = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

        # 获取股票列表
        stock_list = self.get_stock_list()

        # 获取所有股票数据
        all_data = []
        for idx, row in stock_list.iterrows():
            symbol = row["证券代码"] if "证券代码" in row else row.get("code", "")

            if not symbol:
                continue

            df = self.get_daily_data(symbol, start_date, end_date)
            if df is not None:
                all_data.append(df)

            # 避免请求过快
            time.sleep(0.1)

        if all_data:
            combined = pd.concat(all_data, ignore_index=True)
            combined.to_csv(self.save_dir / "daily_prices.csv", index=False)
            logger.info(f"日线数据保存: {len(combined)} 行")

    def get_index_data(self, index_code: str = "000300", start_date: str = "2010-01-01"):
        """获取指数数据（沪深300等）"""
        logger.info(f"获取指数数据: {index_code}")

        df = ak.stock_zh_index_daily(symbol=f"sh{index_code}")

        if df is not None:
            df = df.rename(columns={
                "date": "date",
                "open": "open",
                "high": "high",
                "low": "low",
                "close": "close",
                "volume": "volume"
            })

            df["index_code"] = index_code
            df = df[df["date"] >= start_date]

            save_path = self.save_dir / f"index_{index_code}.csv"
            df.to_csv(save_path, index=False)
            logger.info(f"指数数据保存: {save_path}")

        return df

    def get_financial_data(self, symbol: str):
        """获取财务数据（简版）"""
        try:
            # 主要财务指标
            df = ak.stock_financial_analysis_indicator(symbol=symbol)

            if df is not None:
                df["symbol"] = symbol
                return df

        except Exception as e:
            logger.warning(f"获取 {symbol} 财务数据失败: {e}")

        return None

    def get_announcements(self, days: int = 7):
        """
        获取最近公告

        Args:
            days: 获取最近几天的公告
        """
        logger.info(f"获取最近{days}天公告...")

        end_date = datetime.now()
        start_date = end_date - timedelta(days=days)

        all_announcements = []

        # 按日期获取
        current_date = start_date
        while current_date <= end_date:
            date_str = current_date.strftime("%Y%m%d")
            try:
                df = ak.stock_announcement_em(date=date_str)

                if df is not None and len(df) > 0:
                    df["ann_date"] = current_date.strftime("%Y-%m-%d")
                    all_announcements.append(df)

            except Exception as e:
                logger.warning(f"获取 {date_str} 公告失败: {e}")

            current_date += timedelta(days=1)

        if all_announcements:
            combined = pd.concat(all_announcements, ignore_index=True)

            save_path = self.save_dir / "announcements.csv"
            combined.to_csv(save_path, index=False, encoding="utf-8-sig")
            logger.info(f"公告保存: {len(combined)} 条")

        return combined if all_announcements else None


def main():
    """主函数：增量更新到昨天"""
    updater = AkshareDataUpdater()

    # 更新股票列表
    updater.get_stock_list()

    # 更新最近一年的日线数据
    start_date = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
    updater.update_all_stocks(start_date=start_date)

    # 更新指数数据
    updater.get_index_data(index_code="000300")  # 沪深300
    updater.get_index_data(index_code="000905")  # 中证500
    updater.get_index_data(index_code="000852")  # 中证1000

    # 获取最近公告
    updater.get_announcements(days=7)

    logger.info("数据更新完成")


if __name__ == "__main__":
    main()
