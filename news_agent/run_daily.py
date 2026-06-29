#!/usr/bin/env python3
"""消息面增强系统 - 每日分析入口

每日运行此脚本，对候选股票和持仓股票进行消息面分析并生成报告。

工作流程:
1. 从推理结果加载候选股
2. 加载当前持仓股
3. 并发启动 news-hunter 分析所有股票
4. 计算基础消息面分数
5. 筛选需要深挖的股票 (可选)
6. 生成最终报告（含持仓操作建议）

用法:
    python run_daily.py --date 2026-05-27 --top 20
    python run_daily.py --date 2026-05-27 --include-positions
    python run_daily.py --date 2026-05-27 --positions-only  # 只分析持仓
"""

import argparse
import json
import sys
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import List, Dict

import pandas as pd
from loguru import logger


def setup_logging(date_str: str):
    """设置日志"""
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / f"{date_str}.log"

    logger.add(
        log_file,
        rotation="10 MB",
        retention="30 days",
        level="INFO",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}"
    )


def load_positions(base_dir: Path) -> pd.DataFrame:
    """加载当前持仓

    Args:
        base_dir: 基础目录

    Returns:
        持仓 DataFrame
    """
    positions_file = base_dir / "data/positions/positions.csv"

    if positions_file.exists():
        logger.info(f"加载持仓文件: {positions_file}")
        df = pd.read_csv(positions_file)
        logger.info(f"当前持仓: {len(df)} 只")
        return df
    else:
        logger.warning(f"持仓文件不存在: {positions_file}")
        return pd.DataFrame()


def load_candidates(date: str, top_n: int) -> pd.DataFrame:
    """加载候选股

    Args:
        date: 日期
        top_n: 取前 N 只

    Returns:
        候选股 DataFrame
    """
    candidates_file = Path(__file__).parent / f"data/candidates/{date}.csv"

    if candidates_file.exists():
        logger.info(f"加载候选股文件: {candidates_file}")
        return pd.read_csv(candidates_file)

    # 如果候选股文件不存在，从推理结果生成
    logger.info("候选股文件不存在，从推理结果生成...")

    # 获取工具脚本的正确路径
    base_dir = Path(__file__).parent
    load_script = base_dir / "tools/load_candidates.py"
    output_path = base_dir / f"data/candidates/{date}.csv"

    try:
        result = subprocess.run(
            ["python", str(load_script), "--date", date, "--top", str(top_n),
             "--output", str(output_path)],
            capture_output=True,
            text=True,
            check=True
        )
        logger.info(result.stdout)

        if candidates_file.exists():
            return pd.read_csv(candidates_file)
        else:
            logger.error("候选股文件生成失败")
            return pd.DataFrame()

    except subprocess.CalledProcessError as e:
        logger.error(f"生成候选股失败: {e}")
        logger.error(e.stderr)
        return pd.DataFrame()


def run_news_hunter(code: str, name: str, date: str, base_dir: Path) -> Dict:
    """运行 news-hunter subagent

    Args:
        code: 股票代码
        name: 股票名称
        date: 日期
        base_dir: 基础目录

    Returns:
        分析结果 JSON
    """
    raw_dir = base_dir / f"data/raw/{date}"
    raw_dir.mkdir(parents=True, exist_ok=True)

    output_file = raw_dir / f"{code}_news.json"

    # 工具脚本路径
    fetch_news_script = base_dir / "tools/fetch_news.py"
    fetch_announce_script = base_dir / "tools/fetch_announce.py"
    fetch_sector_script = base_dir / "tools/fetch_sector.py"

    try:
        # 获取新闻
        result = subprocess.run(
            ["python", str(fetch_news_script), "--code", code, "--days", "5",
             "--output", str(output_file.with_name(f"{code}_news_raw.json"))],
            capture_output=True,
            text=True,
            timeout=60
        )

        # 同时获取公告
        announce_result = subprocess.run(
            ["python", str(fetch_announce_script), "--code", code, "--days", "5",
             "--output", str(output_file.with_name(f"{code}_announce_raw.json"))],
            capture_output=True,
            text=True,
            timeout=60
        )

        # 获取板块数据
        sector_result = subprocess.run(
            ["python", str(fetch_sector_script), "--code", code, "--name", name,
             "--output", str(output_file.with_name(f"{code}_sector_raw.json"))],
            capture_output=True,
            text=True,
            timeout=30
        )

        # 读取结果
        news_file = output_file.with_name(f"{code}_news_raw.json")
        announce_file = output_file.with_name(f"{code}_announce_raw.json")
        sector_file = output_file.with_name(f"{code}_sector_raw.json")

        news_data = {}
        announce_data = {}
        sector_data = {}

        if news_file.exists():
            with open(news_file, 'r', encoding='utf-8') as f:
                news_data = json.load(f)

        if announce_file.exists():
            with open(announce_file, 'r', encoding='utf-8') as f:
                announce_data = json.load(f)

        if sector_file.exists():
            with open(sector_file, 'r', encoding='utf-8') as f:
                sector_data = json.load(f)

        # 合并新闻和公告结果
        combined = {
            "code": code,
            "name": name,
            "news": news_data.get('news', []),
            "announcements": announce_data.get('announcements', []),
            "fetched_at": datetime.now().isoformat()
        }

        # 保存合并的 news 数据
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(combined, f, ensure_ascii=False, indent=2)

        # 保存 sector 数据（单独文件）
        sector_output_file = raw_dir / f"{code}_sector.json"
        with open(sector_output_file, 'w', encoding='utf-8') as f:
            json.dump(sector_data, f, ensure_ascii=False, indent=2)

        logger.success(f"[{code}] {name}: 获取成功")

        return {
            'code': code,
            'success': True,
            'news_count': len(news_data.get('news', [])),
            'announce_count': len(announce_data.get('announcements', [])),
            'sector': sector_data.get('sector', '未知')
        }

    except subprocess.TimeoutExpired:
        logger.error(f"[{code}] {name}: 超时")
        return {'code': code, 'success': False, 'error': 'timeout'}
    except Exception as e:
        logger.error(f"[{code}] {name}: {e}")
        return {'code': code, 'success': False, 'error': str(e)}


def run_deep_digger(code: str, name: str, date: str, base_dir: Path) -> Dict:
    """运行 deep-digger subagent

    使用 LLM 对股票进行深度分析。

    Args:
        code: 股票代码
        name: 股票名称
        date: 日期
        base_dir: 基础目录

    Returns:
        分析结果 JSON
    """
    raw_dir = base_dir / f"data/raw/{date}"
    output_file = raw_dir / f"{code}_deep.json"

    # 检查是否已有分析结果
    if output_file.exists():
        with open(output_file, 'r', encoding='utf-8') as f:
            return json.load(f)

    # 获取股东变动数据
    fetch_shareholders_script = base_dir / "tools/fetch_shareholders.py"
    shareholder_file = raw_dir / f"{code}_shareholder.json"

    try:
        subprocess.run(
            ["python", str(fetch_shareholders_script), "--code", code, "--days", "30",
             "--output", str(shareholder_file)],
            capture_output=True,
            text=True,
            timeout=30
        )
    except Exception as e:
        logger.warning(f"[{code}] 获取股东变动失败: {e}")

    # 获取社区舆情
    web_scrape_script = base_dir / "tools/web_scrape.py"
    social_file = raw_dir / f"{code}_social.json"

    try:
        subprocess.run(
            ["python", str(web_scrape_script), "--code", code, "--source", "xueqiu",
             "--output", str(social_file)],
            capture_output=True,
            text=True,
            timeout=30
        )
    except Exception as e:
        logger.warning(f"[{code}] 获取社区舆情失败: {e}")

    # 读取已有分析
    news_file = raw_dir / f"{code}_news.json"
    sector_file = raw_dir / f"{code}_sector.json"

    news_data = {}
    sector_data = {}
    shareholder_data = {}
    social_data = {}

    if news_file.exists():
        with open(news_file, 'r', encoding='utf-8') as f:
            news_data = json.load(f)

    if sector_file.exists():
        with open(sector_file, 'r', encoding='utf-8') as f:
            sector_data = json.load(f)

    if shareholder_file.exists():
        with open(shareholder_file, 'r', encoding='utf-8') as f:
            shareholder_data = json.load(f)

    if social_file.exists():
        with open(social_file, 'r', encoding='utf-8') as f:
            social_data = json.load(f)

    # 这里应该调用 deep-digger subagent (LLM 分析)
    # 由于需要 LLM 调用，暂时返回一个占位结果
    # 实际使用时需要通过 Claude Code 的 Agent 工具调用
    result = {
        "code": code,
        "note": "deep-digger 需要通过 Claude Code Agent 调用",
        "shareholder_summary": shareholder_data.get('summary', {}),
        "social_summary": social_data.get('summary', {}),
        "analyzed_at": datetime.now().isoformat()
    }

    # 保存结果
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    return result


def get_deep_dig_list(date: str, base_dir: Path) -> List[str]:
    """获取需要深度挖掘的股票列表

    Args:
        date: 日期
        base_dir: 基础目录

    Returns:
        需要深挖的股票代码列表
    """
    scores_file = base_dir / f"data/reports/{date}/scores.csv"

    if not scores_file.exists():
        return []

    df = pd.read_csv(scores_file)

    # 筛选条件: needs_deep_dig 为 True
    if 'needs_deep_dig' in df.columns:
        deep_dig_df = df[df['needs_deep_dig'] == True]
        return deep_dig_df['code'].astype(str).tolist()

    # 如果没有 needs_deep_dig 列，使用规则筛选
    deep_dig_list = []
    for _, row in df.iterrows():
        news_score = row.get('news_score', 50)
        red_flags = row.get('red_flags_count', 0)

        if news_score >= 70 or news_score <= 30 or red_flags >= 1:
            deep_dig_list.append(str(row['code']))

    return deep_dig_list


def run_daily_analysis(
    date: str,
    top_n: int,
    stage: str = 'basic',
    max_workers: int = 5,
    enable_deep_dig: bool = False,
    include_positions: bool = False,
    positions_only: bool = False
):
    """运行每日消息面分析

    Args:
        date: 日期 YYYY-MM-DD
        top_n: 候选股数量
        stage: 分析阶段 (basic / final)
        max_workers: 并发数
        enable_deep_dig: 是否启用深度挖掘 (V2)
        include_positions: 是否包含持仓股
        positions_only: 只分析持仓股
    """
    # 获取基础目录
    base_dir = Path(__file__).parent

    logger.info("=" * 60)
    logger.info(f" 消息面增强分析 - {date} (stage: {stage})")
    logger.info("=" * 60)

    # 合并需要分析的股票
    all_stocks = pd.DataFrame()
    positions_df = pd.DataFrame()

    if not positions_only:
        # 加载候选股
        logger.info(f"\n[1/6] 加载候选股 (top {top_n})...")
        candidates_df = load_candidates(date, top_n)
        if not candidates_df.empty:
            candidates_df['type'] = 'candidate'  # 标记为候选股
            all_stocks = pd.concat([all_stocks, candidates_df], ignore_index=True)
            logger.info(f"候选股数量: {len(candidates_df)} 只")

    if include_positions or positions_only:
        # 加载持仓股
        logger.info(f"\n加载持仓股...")
        positions_df = load_positions(base_dir)
        if not positions_df.empty:
            # 确保有 name 列
            if 'name' not in positions_df.columns:
                positions_df['name'] = positions_df['code']
            # 设置默认 algo_score
            if 'algo_score' not in positions_df.columns:
                positions_df['algo_score'] = 50.0
            positions_df['type'] = 'position'  # 标记为持仓股
            all_stocks = pd.concat([all_stocks, positions_df], ignore_index=True)
            logger.info(f"持仓股数量: {len(positions_df)} 只")

    if all_stocks.empty:
        logger.error("没有需要分析的股票")
        return

    # 去重（持仓股优先保留）
    all_stocks = all_stocks.drop_duplicates(subset=['code'], keep='last')

    logger.info(f"\n总计分析股票: {len(all_stocks)} 只")
    logger.info("\n" + all_stocks[['code', 'name', 'type']].head(15).to_string(index=False))

    # 2. 并发获取新闻和公告
    logger.info(f"\n[2/6] 获取新闻和公告 (并发数: {max_workers})...")

    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(run_news_hunter, str(row['code']), row['name'], date, base_dir): row['code']
            for _, row in all_stocks.iterrows()
        }

        for future in as_completed(futures):
            code = futures[future]
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                logger.error(f"[{code}] 处理失败: {e}")
                results.append({'code': code, 'success': False, 'error': str(e)})

    # 统计结果
    success_count = sum(1 for r in results if r.get('success'))
    fail_count = len(results) - success_count

    logger.info(f"\n获取完成: 成功 {success_count} 只，失败 {fail_count} 只")

    # 3. 保存合并的候选股文件（用于打分）
    merged_candidates_path = base_dir / f"data/reports/{date}/all_stocks.csv"
    merged_candidates_path.parent.mkdir(parents=True, exist_ok=True)
    all_stocks[['code', 'name', 'algo_score']].to_csv(merged_candidates_path, index=False)

    # 4. 计算基础消息面分数
    logger.info(f"\n[3/6] 计算基础消息面分数...")

    score_script = base_dir / "tools/score.py"
    try:
        # 使用临时文件传递股票列表
        temp_candidates = base_dir / f"data/candidates/{date}.csv"
        temp_candidates.parent.mkdir(parents=True, exist_ok=True)
        all_stocks[['code', 'name', 'algo_score']].to_csv(temp_candidates, index=False)

        score_result = subprocess.run(
            ["python", str(score_script), "--date", date, "--stage", "basic"],
            capture_output=True,
            text=True,
            check=True
        )
        logger.info(score_result.stdout)
    except subprocess.CalledProcessError as e:
        logger.error(f"打分失败: {e}")
        logger.error(e.stderr)
        return

    # 5. 深度挖掘 (V2)
    if stage == 'final' or enable_deep_dig:
        logger.info(f"\n[5/6] 深度挖掘分析...")

        deep_dig_list = get_deep_dig_list(date, base_dir)

        if deep_dig_list:
            logger.info(f"需要深挖的股票 ({len(deep_dig_list)} 只): {', '.join(deep_dig_list)}")
            logger.info("deep-digger 需要通过 Claude Code Agent 调用 LLM 分析")
        else:
            logger.info("无需深挖的股票")

        # 计算最终分数
        logger.info(f"\n计算最终消息面分数...")

        try:
            score_result = subprocess.run(
                ["python", str(score_script), "--date", date, "--stage", "final"],
                capture_output=True,
                text=True,
                check=True
            )
            logger.info(score_result.stdout)
        except subprocess.CalledProcessError as e:
            logger.error(f"最终打分失败: {e}")
            logger.error(e.stderr)
            return
    else:
        logger.info(f"\n[5/6] 跳过深度挖掘 (stage: basic)")

    # 6. 生成报告
    logger.info(f"\n[6/6] 生成分析报告...")

    report_script = base_dir / "tools/report.py"
    try:
        # 传递持仓信息
        cmd = ["python", str(report_script), "--date", date]
        if include_positions or positions_only:
            cmd.extend(["--positions", str(base_dir / "data/positions/positions.csv")])

        report_result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True
        )
        logger.info(report_result.stdout)
    except subprocess.CalledProcessError as e:
        logger.error(f"报告生成失败: {e}")
        logger.error(e.stderr)
        return

    # 完成
    report_path = Path(__file__).parent / f"data/reports/{date}/report.md"
    scores_path = Path(__file__).parent / f"data/reports/{date}/scores.csv"

    logger.success("\n" + "=" * 60)
    logger.success(" 分析完成!")
    logger.success("=" * 60)
    logger.success(f"报告文件: {report_path}")
    logger.success(f"分数文件: {scores_path}")


def main():
    parser = argparse.ArgumentParser(description="消息面增强系统 - 每日分析")
    parser.add_argument(
        '--date',
        type=str,
        default=None,
        help='日期 YYYY-MM-DD (默认: 今天)'
    )
    parser.add_argument(
        '--top',
        type=int,
        default=20,
        help='候选股数量 (默认: 20)'
    )
    parser.add_argument(
        '--stage',
        type=str,
        choices=['basic', 'final'],
        default='basic',
        help='分析阶段: basic (基础), final (含深挖)'
    )
    parser.add_argument(
        '--workers',
        type=int,
        default=5,
        help='并发数 (默认: 5)'
    )
    parser.add_argument(
        '--enable-deep-dig',
        action='store_true',
        help='启用深度挖掘 (V2 功能)'
    )
    parser.add_argument(
        '--include-positions',
        action='store_true',
        help='同时分析持仓股'
    )
    parser.add_argument(
        '--positions-only',
        action='store_true',
        help='只分析持仓股（不分析候选股）'
    )

    args = parser.parse_args()

    # 确定日期
    if args.date:
        date_str = args.date
    else:
        date_str = datetime.now().strftime('%Y-%m-%d')

    # 设置日志
    setup_logging(date_str)

    try:
        run_daily_analysis(
            date=date_str,
            top_n=args.top,
            stage=args.stage,
            max_workers=args.workers,
            enable_deep_dig=args.enable_deep_dig,
            include_positions=args.include_positions,
            positions_only=args.positions_only
        )
    except KeyboardInterrupt:
        logger.info("\n用户中断")
    except Exception as e:
        logger.exception(f"分析失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
