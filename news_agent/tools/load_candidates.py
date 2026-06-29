#!/usr/bin/env python3
"""从推理结果加载候选股

从现有推理程序生成的报告中提取 Top N 股票作为候选股，
生成候选股 CSV 供消息面分析使用。

用法:
    python tools/load_candidates.py --date 2026-05-27 --top 20
    python tools/load_candidates.py --report-path data/online/report_20260527.txt --top 20
"""

import argparse
import re
import sys
from pathlib import Path
from datetime import datetime

import pandas as pd
import akshare as ak


def parse_report_file(report_path: Path) -> pd.DataFrame:
    """解析推理报告文件，提取预测结果

    Args:
        report_path: 报告文件路径

    Returns:
        DataFrame with columns: code, name, pred_score, rank
    """
    if not report_path.exists():
        raise FileNotFoundError(f"报告文件不存在: {report_path}")

    with open(report_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # 解析目标持仓部分
    # 格式:  排名   代码          名称        Score(%)   操作
    results = []
    in_target_section = False

    for line in content.split('\n'):
        line = line.strip()

        # 进入目标持仓部分
        if '【目标持仓' in line:
            in_target_section = True
            continue

        # 离开目标持仓部分
        if in_target_section and line.startswith('【'):
            break

        # 跳过表头和分隔线
        if not in_target_section or line.startswith('-') or line.startswith('排名'):
            continue

        # 解析数据行:  1.   sh.600519  贵州茅台   2.340%   持有
        # 或:  1.   sh605599    菜百股份    0.283%   买入
        match = re.match(r'\s*(\d+)\.\s+(\S+)\s+(\S+)\s+([\d.]+%|N/A)\s+(\S+)', line)
        if match:
            rank_str, instrument, name, score_str, action = match.groups()
            rank = int(rank_str)

            # 处理 instrument 格式 (sh.600519 -> 600519, sh605599 -> 605599, sz002052 -> 002052)
            if '.' in instrument:
                code = instrument.split('.')[-1]
            elif instrument[:2] in ['sh', 'sz', 'bj'] and len(instrument) >= 8:
                code = instrument[2:]  # 去掉前缀，保留剩余部分（包括前导零）
            else:
                code = instrument

            # 解析分数
            if score_str == 'N/A':
                score = 0.0
            else:
                score = float(score_str.replace('%', '')) / 100

            results.append({
                'code': code,
                'name': name,
                'pred_score': score,
                'rank': rank
            })

    if not results:
        raise ValueError("未能从报告文件中解析出候选股票，请检查报告格式")

    return pd.DataFrame(results)


def parse_prediction_file(pred_path: Path) -> pd.DataFrame:
    """解析预测结果 parquet 文件

    Args:
        pred_path: prediction_YYYYMMDD.parquet 文件路径

    Returns:
        DataFrame with columns: code, name, pred_score, rank
    """
    if not pred_path.exists():
        raise FileNotFoundError(f"预测文件不存在: {pred_path}")

    df = pd.read_parquet(pred_path)

    # 提取6位代码（处理 sh600000 或 sh.600000 格式）
    df['code'] = df['instrument'].str.replace(r'^(sh|sz)\.?', '', regex=True).astype(str)

    # 按 rolling_score 排序取 top N
    df = df.sort_values('rolling_score', ascending=False).head(50)

    # 计算排名
    df['rank'] = range(1, len(df) + 1)

    # 获取股票名称（使用缓存，避免重复请求）
    try:
        # 尝试从缓存加载
        cache_file = Path(__file__).parent.parent / "data/cache/stock_names.csv"
        if cache_file.exists():
            name_map_df = pd.read_csv(cache_file)
            name_map = dict(zip(name_map_df['code'].astype(str), name_map_df['name']))
            print(f"从缓存加载 {len(name_map)} 只股票名称")
        else:
            name_map_df = ak.stock_info_a_code_name()
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            name_map_df.to_csv(cache_file, index=False)
            name_map = dict(zip(name_map_df['code'].astype(str), name_map_df['name']))
            print(f"从 AKShare 获取 {len(name_map)} 只股票名称")

        # 映射名称
        df['name'] = df['code'].map(name_map).fillna(df['code'])

        # 打印未匹配的股票
        unmatched = df[df['name'] == df['code']]
        if not unmatched.empty:
            print(f"警告: {len(unmatched)} 只股票未找到名称")
    except Exception as e:
        print(f"获取股票名称失败: {e}")
        df['name'] = df['code']

    # 重命名 rolling_score 为 pred_score
    df['pred_score'] = df['rolling_score']

    return df[['code', 'name', 'pred_score', 'rank']]


def generate_candidates_csv(
    df: pd.DataFrame,
    top_n: int,
    output_path: Path
) -> Path:
    """生成候选股 CSV 文件

    Args:
        df: 候选股 DataFrame
        top_n: 取前 N 只
        output_path: 输出文件路径

    Returns:
        输出文件路径
    """
    # 取前 N 只
    candidates = df.head(top_n).copy()

    # 添加预测涨跌幅百分比 (将预测收益率转为百分比)
    candidates['predicted_change_pct'] = (candidates['pred_score'] * 100).round(2)

    # 将原始预测分数 (收益率) 转换为 0-100 的算法分数
    # 使用相对排名方式: 在当前候选股中按收益率排名转换为分数
    # 第1名 = 100分, 最后一名 = 40分, 中间线性分布
    pred_scores = candidates['pred_score'].values
    min_score = pred_scores.min()
    max_score = pred_scores.max()

    if max_score > min_score:
        # 线性映射到 40-100 分 (保留最低40分表示算法仍有推荐)
        candidates['algo_score'] = (
            40 + (pred_scores - min_score) / (max_score - min_score) * 60
        ).round(2)
    else:
        # 所有分数相同，给中等分
        candidates['algo_score'] = 70.0

    # 选择并排序列
    output_columns = ['code', 'name', 'algo_score', 'predicted_change_pct']
    candidates = candidates[output_columns]

    # 确保输出目录存在
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 写入 CSV
    candidates.to_csv(output_path, index=False, encoding='utf-8')

    return output_path


def main():
    parser = argparse.ArgumentParser(description="从推理结果加载候选股")
    parser.add_argument(
        '--date',
        type=str,
        default=None,
        help='日期 YYYY-MM-DD，用于查找报告文件'
    )
    parser.add_argument(
        '--report-path',
        type=str,
        default=None,
        help='直接指定报告文件路径'
    )
    parser.add_argument(
        '--pred-path',
        type=str,
        default=None,
        help='直接指定预测 parquet 文件路径'
    )
    parser.add_argument(
        '--online-dir',
        type=str,
        default=None,
        help='推理结果目录 (默认: 自动查找项目根目录/data/online)'
    )
    parser.add_argument(
        '--top',
        type=int,
        default=20,
        help='取前 N 只股票 (默认: 20)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: data/candidates/YYYY-MM-DD.csv)'
    )

    args = parser.parse_args()

    # 确定项目根目录和 online 目录
    script_dir = Path(__file__).parent
    if args.online_dir:
        online_dir = Path(args.online_dir)
    else:
        # 尝试自动查找: 从 news_agent/tools/ 往上找
        # 可能的路径: ../../data/online 或 ../../../data/online
        possible_dirs = [
            script_dir.parent.parent.parent / "data/online",  # news_agent/../.. 即项目根
            script_dir.parent.parent / "data/online",  # news_agent/../data/online
            Path("../data/online"),  # 相对路径
        ]

        online_dir = None
        for d in possible_dirs:
            if d.exists():
                online_dir = d
                break

        if online_dir is None:
            print("错误: 未找到 data/online 目录")
            print(f"  尝试的路径: {[str(d) for d in possible_dirs]}")
            print("  请使用 --online-dir 参数指定")
            sys.exit(1)

    print(f"使用数据目录: {online_dir}")

    # 确定输入文件
    df = None

    if args.report_path:
        # 优先使用报告文件（与算法预测结果一致）
        report_path = Path(args.report_path)
        print(f"读取报告文件: {report_path}")
        df = parse_report_file(report_path)

    elif args.pred_path:
        # 使用指定的预测文件
        pred_path = Path(args.pred_path)
        print(f"读取预测文件: {pred_path}")
        df = parse_prediction_file(pred_path)

    elif args.date:
        # 根据日期查找文件（优先使用 report.txt）
        date_str = args.date.replace('-', '')
        report_path = online_dir / f"report_{date_str}.txt"
        pred_path = online_dir / f"prediction_{date_str}.parquet"

        if report_path.exists():
            print(f"读取报告文件: {report_path}")
            df = parse_report_file(report_path)
        elif pred_path.exists():
            print(f"读取预测文件: {pred_path}")
            df = parse_prediction_file(pred_path)
        else:
            print(f"错误: 未找到 {date_str} 的数据文件")
            print(f"  查找路径: {report_path}, {pred_path}")
            sys.exit(1)

    else:
        # 尝试使用最新的文件
        pred_files = sorted(online_dir.glob("prediction_*.parquet"), reverse=True)
        report_files = sorted(online_dir.glob("report_*.txt"), reverse=True)

        if pred_files:
            print(f"使用最新预测文件: {pred_files[0]}")
            df = parse_prediction_file(pred_files[0])
        elif report_files:
            print(f"使用最新报告文件: {report_files[0]}")
            df = parse_report_file(report_files[0])
        else:
            print("错误: 未找到任何数据文件")
            sys.exit(1)

    # 确定输出路径 (使用脚本所在目录作为基准)
    script_dir = Path(__file__).parent.parent  # news_agent/
    if args.output:
        output_path = Path(args.output)
    elif args.date:
        output_path = script_dir / f"data/candidates/{args.date}.csv"
    else:
        today = datetime.now().strftime('%Y-%m-%d')
        output_path = script_dir / f"data/candidates/{today}.csv"

    # 生成候选股 CSV
    output_path = generate_candidates_csv(df, args.top, output_path)

    print(f"\n成功生成候选股文件: {output_path}")
    print(f"候选股数量: {min(args.top, len(df))} 只")

    # 读取生成的文件来显示
    result_df = pd.read_csv(output_path)
    print("\n前5只候选股:")
    print(result_df.head(5)[['code', 'name', 'algo_score', 'predicted_change_pct']].to_string(index=False))


if __name__ == "__main__":
    main()
