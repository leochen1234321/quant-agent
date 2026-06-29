#!/usr/bin/env python3
"""消息面打分工具

基于 news-hunter 和 sector-analyst 的输出来计算消息面分数。
使用确定性 Python 公式，确保可回测、可解释、可调优。

用法:
    python tools/score.py --date 2026-05-27 --stage basic
    python tools/score.py --date 2026-05-27 --stage final
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, Optional

import pandas as pd
import yaml


def load_weights(config_path: str = "config/scoring_weights.yaml") -> dict:
    """加载打分权重配置

    Args:
        config_path: 配置文件路径

    Returns:
        权重配置字典
    """
    config_file = Path(__file__).parent.parent / config_path
    with open(config_file, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def extract_features_from_raw_news(news_json: dict) -> dict:
    """从原始新闻数据中提取特征（当没有 LLM 分析时使用）

    Args:
        news_json: 包含原始新闻的 JSON

    Returns:
        提取的特征: sentiment, red_flags, catalysts, info_density
    """
    news_list = news_json.get('news', [])
    announcements = news_json.get('announcements', [])

    # 关键词字典
    negative_keywords = ['亏损', '下滑', '下降', '减持', '违规', '处罚', '问询', '风险', '退市', '造假', '减持', '质押', '冻结']
    positive_keywords = ['增长', '上涨', '增持', '回购', '中标', '签约', '获批', '分红', '高送转', '突破']

    # 风险关键词（更严重）
    red_flag_keywords = ['违规', '处罚', '问询', '退市', '造假', '立案', '调查', '冻结', '实控人', '质押平仓']

    # 催化剂关键词
    catalyst_keywords = ['中标', '签约', '合作', '获批', '新品', '突破', '重组', '并购', '增持', '回购']

    sentiment_score = 0
    red_flags = []
    catalysts = []

    # 分析新闻标题
    for item in news_list + announcements:
        title = item.get('title', '')

        # 检查风险标记
        for kw in red_flag_keywords:
            if kw in title:
                flag_text = f"{title[:30]}..."
                if flag_text not in red_flags:
                    red_flags.append(flag_text)
                break

        # 检查催化剂
        for kw in catalyst_keywords:
            if kw in title:
                catalyst_text = f"{title[:30]}..."
                if catalyst_text not in catalysts:
                    catalysts.append(catalyst_text)
                break

        # 计算情绪
        for kw in positive_keywords:
            if kw in title:
                sentiment_score += 1
                break
        for kw in negative_keywords:
            if kw in title:
                sentiment_score -= 1
                break

    # 归一化情绪到 -1 到 1
    if news_list:
        sentiment = max(-1, min(1, sentiment_score / max(1, len(news_list))))
    else:
        sentiment = 0

    # 信息密度基于新闻数量
    info_density = min(100, len(news_list) * 5)

    return {
        'sentiment': sentiment,
        'red_flags': red_flags[:5],  # 最多5个
        'catalysts': catalysts[:5],  # 最多5个
        'info_density': info_density
    }


def basic_news_score(news_json: dict, sector_json: dict = None, weights: dict = None) -> dict:
    """计算基础消息面分数

    公式:
        sentiment_score = (sentiment + 1) / 2 * 50  # -1~+1 映射到 0~50
        density_bonus = min(info_density / 10, 10)  # 0-10
        sector_base = heat_score * 0.3  # 0-30
        cycle_bonus = 根据板块周期位置  # -10 到 +10
        leader_bonus = is_leading ? 5 : 0
        red_flag_penalty = -min(red_flags * 8, 30)  # 封顶 -30
        catalyst_bonus = min(catalysts * 4, 20)  # 封顶 +20

    Args:
        news_json: news-hunter 输出的 JSON 或原始新闻 JSON
        sector_json: sector-analyst 输出的 JSON (可选)
        weights: 权重配置

    Returns:
        打分结果字典
    """
    if weights is None:
        weights = load_weights()

    basic_weights = weights.get('basic', {})

    # 检查是否有错误
    if news_json.get('error'):
        return {
            'code': news_json.get('code', ''),
            'basic_score': 50,  # 中性分数
            'error': news_json.get('error'),
            'breakdown': {}
        }

    # 如果没有 LLM 分析的特征，从原始新闻提取
    if 'sentiment' not in news_json and 'news' in news_json:
        features = extract_features_from_raw_news(news_json)
        # 将提取的特征合并到 news_json 中用于后续计算
        news_json = {**news_json, **features}

    # 1. 新闻情绪分数 (0-50)
    sentiment = news_json.get('sentiment', 0)
    sentiment_score = ((sentiment + 1) / 2) * basic_weights.get('sentiment_max', 50)

    # 2. 信息密度加分 (0-10)
    info_density = news_json.get('info_density', 0)
    density_bonus = min(info_density / 10, basic_weights.get('info_density_max', 10))

    # 3. 板块分数 (0-30)
    sector_base = 0
    cycle_bonus = 0
    leader_bonus = 0

    if sector_json and not sector_json.get('error'):
        heat_score = sector_json.get('heat_score', 50)
        sector_base = heat_score * basic_weights.get('sector_heat_weight', 0.3)

        # 板块周期位置加成
        position = sector_json.get('position_in_cycle', '低位')
        cycle_bonus_map = basic_weights.get('cycle_bonus', {})
        cycle_bonus = cycle_bonus_map.get(position, 0)

        # 是否龙头
        if sector_json.get('target_vs_leader') == 'leading':
            leader_bonus = basic_weights.get('leader_bonus', 5)

    # 4. 红旗扣分
    red_flags = news_json.get('red_flags', [])
    red_flag_penalty = -min(
        len(red_flags) * abs(basic_weights.get('red_flag_penalty', -8)),
        abs(basic_weights.get('red_flag_max', -30))
    )

    # 5. 催化剂加分
    catalysts = news_json.get('catalysts', [])
    catalyst_bonus = min(
        len(catalysts) * basic_weights.get('catalyst_bonus', 4),
        basic_weights.get('catalyst_max', 20)
    )

    # 合成总分
    raw_score = (sentiment_score + density_bonus + sector_base +
                 cycle_bonus + leader_bonus + red_flag_penalty + catalyst_bonus)

    basic_score = max(0, min(100, raw_score))

    return {
        'code': news_json.get('code', ''),
        'basic_score': round(basic_score, 2),
        'breakdown': {
            'sentiment_score': round(sentiment_score, 2),
            'density_bonus': round(density_bonus, 2),
            'sector_base': round(sector_base, 2),
            'cycle_bonus': cycle_bonus,
            'leader_bonus': leader_bonus,
            'red_flag_penalty': red_flag_penalty,
            'catalyst_bonus': catalyst_bonus,
            'raw_score': round(raw_score, 2)
        },
        'red_flags_count': len(red_flags),
        'catalysts_count': len(catalysts),
        'extracted_features': {
            'sentiment': sentiment,
            'info_density': info_density
        }
    }


def final_news_score(basic_score: float, deep_json: Optional[dict], weights: dict = None) -> dict:
    """计算最终消息面分数

    在基础分数上加 deep-digger 的微调

    Args:
        basic_score: 基础消息面分数
        deep_json: deep-digger 输出的 JSON (可选)
        weights: 权重配置

    Returns:
        最终分数结果
    """
    if weights is None:
        weights = load_weights()

    deep_dig_weights = weights.get('deep_dig', {})

    if deep_json is None:
        return {
            'final_score': basic_score,
            'adjustment': 0,
            'has_critical_flags': False
        }

    # 获取调整值和置信度
    adj = deep_json.get('verdict_adjustment', 0)
    confidence = deep_json.get('confidence', 50)
    confidence_weight = deep_dig_weights.get('confidence_weight', 1.0)

    # 置信度低则调整也打折
    effective_adj = adj * (confidence / 100) * confidence_weight

    # 检查致命红旗
    critical_flags = {"业绩造假", "面临退市", "重大违规", "实控人失联", "财务造假"}
    confirmed_red_flags = deep_json.get('confirmed_red_flags', [])
    has_critical = any(flag in critical_flags for flag in confirmed_red_flags)

    if has_critical:
        # 致命红旗一票否决
        critical_penalty = deep_dig_weights.get('critical_penalty', -40)
        final_score = max(0, basic_score + critical_penalty)
    else:
        final_score = max(0, min(100, basic_score + effective_adj))

    return {
        'final_score': round(final_score, 2),
        'adjustment': round(effective_adj, 2),
        'has_critical_flags': has_critical,
        'confirmed_red_flags': confirmed_red_flags,
        'confirmed_catalysts': deep_json.get('confirmed_catalysts', [])
    }


def should_deep_dig(score_result: dict, weights: dict = None) -> bool:
    """判断是否需要深度挖掘

    筛选规则:
        - basic_score >= 70 (高分，值得深挖确认)
        - basic_score <= 30 (低分，值得深挖确认风险)
        - red_flags_count >= 1 (有风险标记)

    Args:
        score_result: basic_news_score 的返回结果
        weights: 权重配置

    Returns:
        是否需要深度挖掘
    """
    if weights is None:
        weights = load_weights()

    trigger = weights.get('deep_dig_trigger', {})

    basic_score = score_result.get('basic_score', 50)
    red_flags_count = score_result.get('red_flags_count', 0)

    if basic_score >= trigger.get('min_score', 70):
        return True
    if basic_score <= trigger.get('max_score', 30):
        return True
    if red_flags_count >= trigger.get('red_flags', 1):
        return True

    return False


def calculate_final_score(algo_score: float, news_score: float, weights: dict = None) -> float:
    """计算最终合成分数

    final_score = algo_weight * algo_score + news_weight * news_score

    Args:
        algo_score: 算法分数 (0-100)
        news_score: 消息面分数 (0-100)
        weights: 权重配置

    Returns:
        最终分数 (0-100)
    """
    if weights is None:
        weights = load_weights()

    final_weights = weights.get('final_score', {})
    algo_weight = final_weights.get('algo_weight', 0.7)
    news_weight = final_weights.get('news_weight', 0.3)

    final_score = algo_weight * algo_score + news_weight * news_score
    return round(final_score, 2)


def get_recommendation(final_score: float, deep_json: Optional[dict] = None) -> str:
    """获取投资建议

    Args:
        final_score: 最终分数
        deep_json: deep-digger 结果 (可选)

    Returns:
        建议类型: strong, watch, avoid
    """
    # 一票否决
    if deep_json:
        critical_flags = {"业绩造假", "面临退市", "重大违规", "实控人失联", "财务造假"}
        confirmed_red_flags = deep_json.get('confirmed_red_flags', [])
        if any(flag in critical_flags for flag in confirmed_red_flags):
            return "avoid"

    if final_score >= 75:
        return "strong"
    elif final_score >= 60:
        return "watch"
    else:
        return "avoid"


def load_json_file(file_path: Path) -> Optional[dict]:
    """加载 JSON 文件

    Args:
        file_path: 文件路径

    Returns:
        JSON 数据或 None
    """
    if file_path.exists():
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def main():
    parser = argparse.ArgumentParser(description="消息面打分工具")
    parser.add_argument(
        '--date',
        type=str,
        required=True,
        help='日期 YYYY-MM-DD'
    )
    parser.add_argument(
        '--stage',
        type=str,
        choices=['basic', 'final'],
        default='basic',
        help='打分阶段: basic (基础分数), final (最终分数)'
    )
    parser.add_argument(
        '--config',
        type=str,
        default='config/scoring_weights.yaml',
        help='权重配置文件路径'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: data/reports/YYYY-MM-DD/scores.csv)'
    )

    args = parser.parse_args()

    # 加载权重
    weights = load_weights(args.config)

    # 数据目录
    raw_dir = Path(__file__).parent.parent / f"data/raw/{args.date}"
    candidates_file = Path(__file__).parent.parent / f"data/candidates/{args.date}.csv"

    # 读取候选股
    if not candidates_file.exists():
        print(f"错误: 候选股文件不存在: {candidates_file}")
        print("请先运行 load_candidates.py 生成候选股文件")
        sys.exit(1)

    candidates_df = pd.read_csv(candidates_file)

    results = []
    deep_dig_list = []

    for _, row in candidates_df.iterrows():
        code = row['code']
        algo_score = row['algo_score']

        # 加载 news-hunter 结果
        news_file = raw_dir / f"{code}_news.json"
        news_json = load_json_file(news_file) or {'code': code, 'error': '文件不存在'}

        # 加载 sector-analyst 结果 (可选)
        sector_file = raw_dir / f"{code}_sector.json"
        sector_json = load_json_file(sector_file)

        # 计算基础分数
        basic_result = basic_news_score(news_json, sector_json, weights)

        if args.stage == 'basic':
            # 基础阶段：判断是否需要深挖
            news_score = basic_result['basic_score']
            final_score = calculate_final_score(algo_score, news_score, weights)
            recommendation = get_recommendation(final_score)

            results.append({
                'code': code,
                'name': row['name'],
                'algo_score': algo_score,
                'news_score': news_score,
                'final_score': final_score,
                'recommendation': recommendation,
                'red_flags_count': basic_result.get('red_flags_count', 0),
                'needs_deep_dig': should_deep_dig(basic_result, weights)
            })

            if should_deep_dig(basic_result, weights):
                deep_dig_list.append(str(code))

        else:
            # 最终阶段：加载 deep-digger 结果
            deep_file = raw_dir / f"{code}_deep.json"
            deep_json = load_json_file(deep_file)

            final_result = final_news_score(basic_result['basic_score'], deep_json, weights)
            news_score = final_result['final_score']
            final_score = calculate_final_score(algo_score, news_score, weights)
            recommendation = get_recommendation(final_score, deep_json)

            # 生成关键原因
            reason_parts = []
            if news_score >= 70:
                reason_parts.append("消息面强势")
            elif news_score <= 30:
                reason_parts.append("消息面弱势")

            if deep_json:
                if deep_json.get('confirmed_catalysts'):
                    reason_parts.append(f"催化剂: {deep_json['confirmed_catalysts'][0]}")
                if final_result.get('has_critical_flags'):
                    reason_parts.append("有重大风险")

            key_reason = "; ".join(reason_parts) if reason_parts else "-"

            results.append({
                'code': code,
                'name': row['name'],
                'algo_score': algo_score,
                'news_score': news_score,
                'final_score': final_score,
                'recommendation': recommendation,
                'key_reason': key_reason
            })

    # 保存结果
    output_path = Path(args.output) if args.output else Path(f"data/reports/{args.date}/scores.csv")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    results_df = pd.DataFrame(results)
    results_df.to_csv(output_path, index=False, encoding='utf-8')

    print(f"打分完成，结果已保存到: {output_path}")
    print(f"\n处理股票数: {len(results_df)}")

    if args.stage == 'basic' and deep_dig_list:
        print(f"\n需要深度挖掘的股票 ({len(deep_dig_list)} 只):")
        print(", ".join(deep_dig_list))

    print(f"\n分数分布:")
    print(results_df[['code', 'name', 'algo_score', 'news_score', 'final_score', 'recommendation']].to_string(index=False))


if __name__ == "__main__":
    main()
