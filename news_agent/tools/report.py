#!/usr/bin/env python3
"""生成消息面分析报告

根据打分结果生成人类可读的 markdown 报告。

用法:
    python tools/report.py --date 2026-05-27
    python tools/report.py --date 2026-05-27 --positions data/positions/positions.csv
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import yaml


def load_config(config_path: str = "config/scoring_weights.yaml") -> dict:
    """加载配置"""
    config_file = Path(__file__).parent.parent / config_path
    with open(config_file, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def get_emoji(level: str) -> str:
    """获取等级表情符号"""
    emoji_map = {
        'strong': '🟢',
        'watch': '🟡',
        'avoid': '🔴'
    }
    return emoji_map.get(level, '⚪')


def get_recommendation_text(level: str) -> str:
    """获取建议文本"""
    text_map = {
        'strong': '强推',
        'watch': '关注',
        'avoid': '规避'
    }
    return text_map.get(level, '未知')


def get_position_action(final_score: float, return_pct: float, holding_days: int) -> str:
    """根据分数和持仓情况给出操作建议

    Args:
        final_score: 最终分数
        return_pct: 收益率 (%)
        holding_days: 持仓天数

    Returns:
        操作建议: 加仓 / 持有 / 减仓 / 清仓
    """
    # 清仓信号
    if final_score < 45:
        return "清仓"

    # 减仓信号
    if final_score < 55:
        return "减仓"

    # 加仓信号：分数高且收益不错或新买入
    if final_score >= 75 and return_pct > -5:
        return "加仓"

    # 持有
    return "持有"


def load_stock_news(code: str, date: str, base_dir: Path) -> dict:
    """加载股票新闻数据"""
    news_file = base_dir / f"data/raw/{date}/{code}_news.json"
    if news_file.exists():
        with open(news_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def load_stock_sector(code: str, date: str, base_dir: Path) -> dict:
    """加载股票板块数据"""
    sector_file = base_dir / f"data/raw/{date}/{code}_sector.json"
    if sector_file.exists():
        with open(sector_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def load_positions(positions_path: Path) -> pd.DataFrame:
    """加载持仓数据"""
    if positions_path.exists():
        return pd.read_csv(positions_path)
    return pd.DataFrame()


def generate_report(date: str, scores_df: pd.DataFrame, config: dict, positions_df: pd.DataFrame = pd.DataFrame(), base_dir: Path = None) -> str:
    """生成 markdown 报告

    Args:
        date: 日期
        scores_df: 分数数据
        config: 配置
        positions_df: 持仓数据
        base_dir: 基础目录

    Returns:
        markdown 报告内容
    """
    if base_dir is None:
        base_dir = Path(__file__).parent.parent

    lines = []

    # 标题
    lines.append("# 消息面增强分析报告")
    lines.append(f"\n**日期**: {date}")
    lines.append(f"**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"**分析股票数**: {len(scores_df)} 只")

    # 如果有持仓数据，添加持仓操作建议
    if not positions_df.empty:
        # 合并分数和持仓信息
        positions_df['code'] = positions_df['code'].astype(str)
        scores_df_local = scores_df.copy()
        scores_df_local['code'] = scores_df_local['code'].astype(str)
        merged = pd.merge(positions_df, scores_df_local, on='code', how='left')

        # 计算操作建议
        for idx, row in merged.iterrows():
            final_score = row.get('final_score', 50) if pd.notna(row.get('final_score')) else 50
            return_pct = row.get('return_pct', 0)
            holding_days = row.get('holding_days', 0)
            action = get_position_action(final_score, return_pct, holding_days)
            merged.loc[idx, 'action'] = action

        # 按操作建议分组
        lines.append("\n---\n")
        lines.append("## 📋 持仓操作建议")
        lines.append("")

        # 清仓建议
        sell_df = merged[merged['action'] == '清仓']
        if not sell_df.empty:
            lines.append("### 🔴 建议清仓")
            lines.append("")
            for _, row in sell_df.iterrows():
                name = row.get('name_y', row.get('name_x', row.get('name', '')))
                lines.append(f"- **{row['code']} {name}**: news_score={row.get('news_score', 0):.1f}, 收益={row.get('return_pct', 0):.2f}%, 持仓{row.get('holding_days', 0)}天")
            lines.append("")

        # 减仓建议
        reduce_df = merged[merged['action'] == '减仓']
        if not reduce_df.empty:
            lines.append("### 🟡 建议减仓")
            lines.append("")
            for _, row in reduce_df.iterrows():
                name = row.get('name_y', row.get('name_x', row.get('name', '')))
                lines.append(f"- **{row['code']} {name}**: news_score={row.get('news_score', 0):.1f}, 收益={row.get('return_pct', 0):.2f}%, 持仓{row.get('holding_days', 0)}天")
            lines.append("")

        # 加仓建议
        add_df = merged[merged['action'] == '加仓']
        if not add_df.empty:
            lines.append("### 🟢 建议加仓")
            lines.append("")
            for _, row in add_df.iterrows():
                name = row.get('name_y', row.get('name_x', row.get('name', '')))
                lines.append(f"- **{row['code']} {name}**: news_score={row.get('news_score', 0):.1f}, 收益={row.get('return_pct', 0):.2f}%, 持仓{row.get('holding_days', 0)}天")
            lines.append("")

        # 持有建议
        hold_df = merged[merged['action'] == '持有']
        if not hold_df.empty:
            lines.append("### ⏸️ 建议持有")
            lines.append("")
            for _, row in hold_df.iterrows():
                name = row.get('name_y', row.get('name_x', row.get('name', '')))
                lines.append(f"- **{row['code']} {name}**: news_score={row.get('news_score', 0):.1f}, 收益={row.get('return_pct', 0):.2f}%, 持仓{row.get('holding_days', 0)}天")
            lines.append("")

        lines.append("---\n")

    lines.append("\n---\n")

    # 配置说明
    final_weights = config.get('final_score', {})
    lines.append("## 分数合成说明")
    lines.append(f"- 算法权重: **{final_weights.get('algo_weight', 0.7) * 100:.0f}%**")
    lines.append(f"- 消息面权重: **{final_weights.get('news_weight', 0.3) * 100:.0f}%**")
    lines.append(f"- 合成公式: `final_score = {final_weights.get('algo_weight', 0.7)} × algo_score + {final_weights.get('news_weight', 0.3)} × news_score`")
    lines.append("\n---\n")

    # 分组统计
    strong_count = len(scores_df[scores_df['recommendation'] == 'strong'])
    watch_count = len(scores_df[scores_df['recommendation'] == 'watch'])
    avoid_count = len(scores_df[scores_df['recommendation'] == 'avoid'])

    lines.append("## 投资建议分布")
    lines.append(f"| 🟢 强推 | 🟡 关注 | 🔴 规避 |")
    lines.append(f"|--------|--------|--------|")
    lines.append(f"| {strong_count} 只 | {watch_count} 只 | {avoid_count} 只 |")
    lines.append("\n---\n")

    # 🟢 强推组
    strong_df = scores_df[scores_df['recommendation'] == 'strong'].sort_values('final_score', ascending=False)
    if not strong_df.empty:
        lines.append("## 🟢 强推 (final_score ≥ 75)")
        lines.append("算法和消息面双高，建议优先考虑\n")

        for _, row in strong_df.iterrows():
            lines.append(f"### {row['code']} {row['name']} (final_score: {row['final_score']:.1f})")
            lines.append(f"- 算法分数: {row['algo_score']:.1f}")
            lines.append(f"- 消息面分数: {row['news_score']:.1f}")

            # 添加板块信息
            sector_data = load_stock_sector(row['code'], date, base_dir)
            if sector_data and not sector_data.get('error'):
                lines.append(f"\n**板块分析**:")
                lines.append(f"- 所属板块: {sector_data.get('sector', '未知')}")
                lines.append(f"- 板块热度: {sector_data.get('heat_score', 0):.0f}/100")
                lines.append(f"- 周期位置: {sector_data.get('position_in_cycle', '未知')}")
                if sector_data.get('target_vs_leader') == 'leading':
                    lines.append(f"- ⭐ 板块龙头")

            lines.append("")

    # 🟡 关注组
    watch_df = scores_df[scores_df['recommendation'] == 'watch'].sort_values('final_score', ascending=False)
    if not watch_df.empty:
        lines.append("## 🟡 关注 (60 ≤ final_score < 75)")
        lines.append("一方高一方中等，需结合自身判断\n")

        for _, row in watch_df.iterrows():
            lines.append(f"### {row['code']} {row['name']} (final_score: {row['final_score']:.1f})")
            lines.append(f"- 算法分数: {row['algo_score']:.1f}")
            lines.append(f"- 消息面分数: {row['news_score']:.1f}")
            lines.append("")

    # 🔴 规避组
    avoid_df = scores_df[scores_df['recommendation'] == 'avoid'].sort_values('final_score', ascending=False)
    if not avoid_df.empty:
        lines.append("## 🔴 规避 (final_score < 60 或有重大风险)")
        lines.append("算法高但消息面有雷，建议谨慎\n")

        for _, row in avoid_df.iterrows():
            lines.append(f"### {row['code']} {row['name']} (final_score: {row['final_score']:.1f})")
            lines.append(f"- 算法分数: {row['algo_score']:.1f}")
            lines.append(f"- 消息面分数: {row['news_score']:.1f}")
            lines.append("")

    # 完整分数表
    lines.append("---\n")
    lines.append("## 完整分数表")
    lines.append("\n| 代码 | 名称 | 算法分 | 消息面分 | 最终分 | 建议 |")
    lines.append("|------|------|--------|----------|--------|------|")

    for _, row in scores_df.iterrows():
        emoji = get_emoji(row['recommendation'])
        lines.append(f"| {row['code']} | {row['name']} | {row['algo_score']:.1f} | {row['news_score']:.1f} | {row['final_score']:.1f} | {emoji} {get_recommendation_text(row['recommendation'])} |")

    lines.append("\n---")
    lines.append(f"\n*本报告由消息面增强 Agent 自动生成，仅供参考，不构成投资建议。*")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="生成消息面分析报告")
    parser.add_argument(
        '--date',
        type=str,
        required=True,
        help='日期 YYYY-MM-DD'
    )
    parser.add_argument(
        '--scores',
        type=str,
        default=None,
        help='分数 CSV 文件路径 (默认: data/reports/YYYY-MM-DD/scores.csv)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: data/reports/YYYY-MM-DD/report.md)'
    )
    parser.add_argument(
        '--config',
        type=str,
        default='config/scoring_weights.yaml',
        help='配置文件路径'
    )
    parser.add_argument(
        '--positions',
        type=str,
        default=None,
        help='持仓 CSV 文件路径 (用于生成持仓操作建议)'
    )

    args = parser.parse_args()

    # 加载配置
    config = load_config(args.config)

    # 确定输入输出路径
    base_dir = Path(__file__).parent.parent

    if args.scores:
        scores_path = Path(args.scores)
    else:
        scores_path = base_dir / f"data/reports/{args.date}/scores.csv"

    if not scores_path.exists():
        print(f"错误: 分数文件不存在: {scores_path}")
        print("请先运行 score.py 生成分数文件")
        return 1

    # 读取分数数据
    scores_df = pd.read_csv(scores_path)

    # 加载持仓数据
    positions_df = pd.DataFrame()
    if args.positions:
        positions_df = load_positions(Path(args.positions))

    # 生成报告
    report_content = generate_report(args.date, scores_df, config, positions_df, base_dir)

    # 保存报告
    output_path = Path(args.output) if args.output else base_dir / f"data/reports/{args.date}/report.md"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(report_content)

    print(f"报告已生成: {output_path}")

    # 统计摘要
    strong = len(scores_df[scores_df['recommendation'] == 'strong'])
    watch = len(scores_df[scores_df['recommendation'] == 'watch'])
    avoid = len(scores_df[scores_df['recommendation'] == 'avoid'])

    print(f"\n建议分布: 🟢 强推 {strong} | 🟡 关注 {watch} | 🔴 规避 {avoid}")

    if not positions_df.empty:
        # 统计持仓操作建议
        positions_df['code'] = positions_df['code'].astype(str)
        scores_df_local = scores_df.copy()
        scores_df_local['code'] = scores_df_local['code'].astype(str)
        merged = pd.merge(positions_df, scores_df_local, on='code', how='left')

        for idx, row in merged.iterrows():
            final_score = row.get('final_score', 50) if pd.notna(row.get('final_score')) else 50
            return_pct = row.get('return_pct', 0)
            holding_days = row.get('holding_days', 0)
            action = get_position_action(final_score, return_pct, holding_days)
            merged.loc[idx, 'action'] = action

        add_count = len(merged[merged['action'] == '加仓'])
        hold_count = len(merged[merged['action'] == '持有'])
        reduce_count = len(merged[merged['action'] == '减仓'])
        sell_count = len(merged[merged['action'] == '清仓'])

        print(f"持仓操作: 🟢 加仓 {add_count} | ⏸️ 持有 {hold_count} | 🟡 减仓 {reduce_count} | 🔴 清仓 {sell_count}")

    return 0


if __name__ == "__main__":
    exit(main())
