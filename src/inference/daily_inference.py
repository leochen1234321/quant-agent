"""每日在线推理主程序

运行流程：
1. 更新数据
2. 计算特征
3. 模型预测
4. 生成调仓建议

用法：
    python -m src.inference.daily_inference
    python -m src.inference.daily_inference --target-positions 20
"""

import sys
import argparse
from pathlib import Path
from loguru import logger
from datetime import datetime

# 添加项目路径
project_root = Path(__file__).parents[2]
sys.path.insert(0, str(project_root))

from src.inference.data_updater import OnlineDataUpdater
from src.inference.feature_engine import OnlineFeatureEngine
from src.inference.predictor import OnlinePredictor
from src.inference.portfolio_manager import HoldingsManager, PortfolioRebalancer
from src.inference.config import InferenceConfig


def run_daily_inference(
    force_update: bool = False,
    target_positions: int = None,
    rolling_window: int = None,
    min_hold_days: int = None
):
    """运行每日推理

    Args:
        force_update: 强制更新行情数据
        target_positions: 目标持仓数量
        rolling_window: 滚动平滑窗口
        min_hold_days: 最小持仓天数
    """

    # 从配置文件读取参数
    if target_positions is None:
        target_positions = InferenceConfig.get('target_positions', 15)
    if rolling_window is None:
        rolling_window = InferenceConfig.get('rolling_window', 10)
    if min_hold_days is None:
        min_hold_days = InferenceConfig.get('min_hold_days', 10)

    start_time = datetime.now()
    logger.info("=" * 70)
    logger.info(f" 每日在线推理 - {start_time.strftime('%Y-%m-%d %H:%M:%S')}")
    logger.info(f" 配置: {target_positions}只持仓, {rolling_window}日平滑, {min_hold_days}日最小持仓")
    logger.info("=" * 70)

    # 1. 更新数据
    logger.info("\n[1/4] 更新数据...")
    updater = OnlineDataUpdater()
    latest_data = updater.update(force_download=force_update)

    # 2. 计算特征
    logger.info("\n[2/4] 计算特征...")
    feature_engine = OnlineFeatureEngine()
    feature_cols = feature_engine.load_feature_columns(
        "data/processed/tradeable_a_alpha158_cleaned.parquet"
    )
    feature_data = feature_engine.prepare_for_prediction(latest_data, feature_cols)

    # 如果最新日期数据不完整，使用前一个日期
    latest_date = feature_data['date'].max()
    latest_count = len(feature_data[feature_data['date'] == latest_date])

    MIN_STOCK_THRESHOLD = 100  # 最少股票数阈值

    if latest_count < MIN_STOCK_THRESHOLD:
        logger.warning(f"最新日期 {latest_date.date()} 只有 {latest_count} 只股票，数据不完整")
        # 获取前一个有足够数据的日期
        date_counts = feature_data.groupby('date').size()
        valid_dates = date_counts[date_counts >= MIN_STOCK_THRESHOLD].index
        if len(valid_dates) > 0:
            use_date = valid_dates.max()
            logger.info(f"使用 {use_date.date()} 的数据，有 {date_counts[use_date]} 只股票")
            latest_features = feature_data[feature_data['date'] == use_date].copy()
        else:
            logger.warning(f"没有找到足够数据的日期，使用最新数据")
            latest_features = feature_engine.get_latest_features(feature_data)
    else:
        latest_features = feature_engine.get_latest_features(feature_data)

    # 3. 模型预测
    logger.info("\n[3/4] 模型预测...")
    predictor = OnlinePredictor(rolling_window=rolling_window)
    predictor.load_model(feature_cols)
    prediction_result = predictor.predict(latest_features)

    # 4. 生成调仓建议
    logger.info("\n[4/4] 生成调仓建议...")
    holdings_mgr = HoldingsManager()
    a_holdings = holdings_mgr.get_a_stock_holdings()
    etf_holdings = holdings_mgr.get_etf_holdings()

    rebalancer = PortfolioRebalancer(
        target_positions=target_positions,
        min_hold_days=min_hold_days
    )
    plan = rebalancer.generate_rebalance_plan(
        prediction_result,
        a_holdings
    )
    report = rebalancer.format_rebalance_report(plan)

    # 输出报告
    logger.success("\n" + report)

    # 保存报告
    report_path = Path("data/online") / f"report_{datetime.now().strftime('%Y%m%d')}.txt"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(report)
    logger.info(f"\n报告已保存: {report_path}")

    # 保存预测结果
    pred_path = Path("data/online") / f"prediction_{datetime.now().strftime('%Y%m%d')}.parquet"
    prediction_result.to_parquet(pred_path, index=False)
    logger.info(f"预测结果已保存: {pred_path}")

    elapsed = (datetime.now() - start_time).total_seconds()
    logger.info(f"\n推理完成，耗时: {elapsed:.1f} 秒")

    return plan, prediction_result


def main():
    parser = argparse.ArgumentParser(description="每日在线推理")
    parser.add_argument(
        '--force-update',
        action='store_true',
        help='强制重新下载数据'
    )
    parser.add_argument(
        '--target-positions',
        type=int,
        default=15,
        help='目标持仓数 (默认: 15)'
    )
    parser.add_argument(
        '--rolling-window',
        type=int,
        default=10,
        help='滚动平滑窗口 (默认: 10)'
    )

    args = parser.parse_args()

    try:
        run_daily_inference(
            force_update=args.force_update,
            target_positions=args.target_positions,
            rolling_window=args.rolling_window
        )
    except Exception as e:
        logger.exception(f"推理失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
