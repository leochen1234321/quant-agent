#!/usr/bin/env python3
"""股东变动数据获取工具

使用 AKShare 获取股票股东变动信息。

用法:
    python tools/fetch_shareholders.py --code 600519 --days 30
    python tools/fetch_shareholders.py --code sh600519 --days 90
"""

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import akshare as ak
import pandas as pd


def clean_code(code: str) -> str:
    """清理股票代码格式

    Args:
        code: 原始代码 (可能带 sh/sz/bj 前缀)

    Returns:
        6位纯数字代码
    """
    code = str(code).strip().lower()
    # 移除 sh/sz/bj 前缀
    if code[:2] in ['sh', 'sz', 'bj']:
        code = code[2:]
    # 移除可能存在的点号
    code = code.replace('.', '').replace('_', '')
    return code


def add_prefix(code: str) -> str:
    """添加交易所前缀（AKShare 需要）

    Args:
        code: 6位代码

    Returns:
        带前缀的代码 (如 sh600519)
    """
    code = str(code).strip()
    # 如果已经有前缀，直接返回
    if code[:2].lower() in ['sh', 'sz', 'bj']:
        return code.lower()

    # 6开头的上海，其他深圳
    if code.startswith('6'):
        return f"sh{code}"
    elif code.startswith('8') or code.startswith('4'):
        return f"bj{code}"
    else:
        return f"sz{code}"


def fetch_shareholder_changes(code: str, days: int = 30) -> dict:
    """获取股东变动数据

    使用上交所/深交所接口获取董监高持股变动数据。

    Args:
        code: 股票代码
        days: 查询天数

    Returns:
        股东变动数据字典
    """
    code = clean_code(code)

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)

    result = {
        "code": code,
        "query_period": f"{start_date.strftime('%Y-%m-%d')} 至 {end_date.strftime('%Y-%m-%d')}",
        "changes": [],
        "summary": {
            "total_changes": 0,
            "insider_changes": 0,  # 内部人（董监高）变动次数
            "net_signal": "neutral"  # increase/decrease/neutral
        }
    }

    try:
        # 判断交易所并选择对应接口
        if code.startswith('6'):
            # 上交所
            df = ak.stock_share_hold_change_sse(symbol=code)
        elif code.startswith(('0', '3')):
            # 深交所
            df = ak.stock_share_hold_change_szse(symbol=code)
        else:
            result['error'] = f'不支持的股票代码: {code}'
            return result

        if df is None or df.empty:
            result['error'] = '未获取到股东变动数据'
            return result

        # 按日期过滤（最近 N 天）
        df = df.sort_values('变动日期', ascending=False)

        # 处理数据
        for _, row in df.iterrows():
            try:
                change_date = str(row.get('变动日期', ''))
                # 检查是否在查询时间范围内
                try:
                    date_obj = datetime.strptime(change_date, '%Y-%m-%d')
                    if date_obj < start_date:
                        continue
                except:
                    pass  # 日期解析失败，仍然包含这条记录

                # 提取字段（上交所/深交所字段名可能不同）
                name = str(row.get('姓名', row.get('股东名称', row.get('董监高姓名', ''))))
                position = str(row.get('职务', row.get('职位', '')))
                change_reason = str(row.get('变动原因', row.get('变动类型', '')))
                shares_change = row.get('变动数', row.get('变动数量', row.get('变动股份数量', 0)))
                shares_before = row.get('本次变动前持股数', row.get('变动前持股数', 0))
                shares_after = row.get('变动后持股数', row.get('当日结存股数', 0))

                # 判断是否董监高
                is_insider = any(kw in position for kw in ['董事', '监事', '高级管理人员', '高管', '总经理', '董事长', '财务总监', '董秘'])

                # 解析变动方向
                change_direction = "neutral"
                if pd.notna(shares_change):
                    change_val = float(shares_change)
                    if change_val > 0:
                        change_direction = "increase"
                    elif change_val < 0:
                        change_direction = "decrease"

                change_item = {
                    "date": change_date,
                    "name": name,
                    "position": position,
                    "reason": change_reason,
                    "shares_change": str(int(shares_change)) if pd.notna(shares_change) else "",
                    "shares_before": str(int(shares_before)) if pd.notna(shares_before) else "",
                    "shares_after": str(int(shares_after)) if pd.notna(shares_after) else "",
                    "direction": change_direction,
                    "is_insider": is_insider
                }

                result['changes'].append(change_item)

                # 统计
                result['summary']['total_changes'] += 1
                if is_insider:
                    result['summary']['insider_changes'] += 1

            except Exception as e:
                continue

        # 判断净信号（基于变动方向）
        increase_count = sum(1 for c in result['changes'] if c['direction'] == 'increase')
        decrease_count = sum(1 for c in result['changes'] if c['direction'] == 'decrease')

        if increase_count > decrease_count * 1.5:
            result['summary']['net_signal'] = 'increase'
        elif decrease_count > increase_count * 1.5:
            result['summary']['net_signal'] = 'decrease'

    except Exception as e:
        result['error'] = f"获取股东变动失败: {str(e)}"

    return result


def main():
    parser = argparse.ArgumentParser(description="获取股东变动数据")
    parser.add_argument(
        '--code',
        type=str,
        required=True,
        help='股票代码 (6位数字或带sh/sz前缀)'
    )
    parser.add_argument(
        '--days',
        type=int,
        default=30,
        help='查询天数 (默认: 30)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: stdout)'
    )

    args = parser.parse_args()

    result = fetch_shareholder_changes(args.code, args.days)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"结果已保存到: {output_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
