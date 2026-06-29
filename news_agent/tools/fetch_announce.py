#!/usr/bin/env python3
"""获取股票公告

使用 AKShare 获取指定股票的公告数据。

用法:
    python tools/fetch_announce.py --code 600519 --days 5
    python tools/fetch_announce.py --code sh.600519 --days 7 --output announce.json
"""

import argparse
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

# 尝试导入 akshare
try:
    import akshare as ak
    AKSHARE_AVAILABLE = True
except ImportError:
    AKSHARE_AVAILABLE = False


def fetch_announce(code: str, days: int = 5) -> dict:
    """获取股票公告

    Args:
        code: 股票代码 (6位代码或带市场前缀)
        days: 获取最近N天的公告

    Returns:
        公告数据字典
    """
    # 去掉市场前缀
    clean_code = code
    if '.' in code:
        clean_code = code.split('.')[-1]
    elif code[:2] in ['sh', 'sz', 'bj'] and len(code) > 6:
        clean_code = code[2:]
    elif (code[:2] in ['sh', 'sz', 'bj'] and len(code) == 6):
        clean_code = code[2:] if code[2:].isdigit() else code

    # 确保 clean_code 是 6 位数字
    if not clean_code.isdigit():
        clean_code = code[2:] if len(code) > 6 and code[2:].isdigit() else code

    if not AKSHARE_AVAILABLE:
        return {
            "code": clean_code,
            "announcements": [],
            "error": "AKShare 未安装"
        }

    try:
        # 使用 AKShare 获取巨潮资讯公告
        df = ak.stock_notice_report(symbol=clean_code)

        if df.empty:
            return {
                "code": clean_code,
                "count": 0,
                "announcements": []
            }

        # 处理日期列
        date_col = None
        for col in ['公告日期', '发布日期', 'date', 'datetime', '公告时间', 'notice_date']:
            if col in df.columns:
                date_col = col
                break

        if date_col is None:
            date_col = df.columns[0]

        # 处理标题列
        title_col = None
        for col in ['公告标题', 'title', '标题', 'notice_title']:
            if col in df.columns:
                title_col = col
                break

        # 处理链接列
        url_col = None
        for col in ['http_url', 'url', '链接', 'notice_url', '超链接']:
            if col in df.columns:
                url_col = col
                break

        # 解析日期并过滤
        try:
            df['parsed_date'] = pd.to_datetime(df[date_col], errors='coerce')
            df = df.dropna(subset=['parsed_date'])
        except:
            df['parsed_date'] = pd.to_datetime(df[date_col], format='mixed', errors='coerce')
            df = df.dropna(subset=['parsed_date'])

        if df.empty:
            return {
                "code": clean_code,
                "count": 0,
                "announcements": []
            }

        # 获取最近的公告
        cutoff_date = datetime.now() - timedelta(days=days)
        df = df[df['parsed_date'] >= cutoff_date]

        # 按时间倒序
        df = df.sort_values('parsed_date', ascending=False)

        # 转换为输出格式
        announce_list = []
        for _, row in df.iterrows():
            title = str(row.get(title_col, row.get('公告标题', '')))

            announce_type = classify_announce_type(title)

            announce_item = {
                "date": row['parsed_date'].strftime('%Y-%m-%d'),
                "title": title,
                "type": announce_type,
                "url": str(row.get(url_col, '')) if url_col else '',
                "summary": extract_announce_summary(title)
            }
            announce_list.append(announce_item)

        return {
            "code": clean_code,
            "count": len(announce_list),
            "announcements": announce_list
        }

    except Exception as e:
        # 如果是 pandas 版本兼容性问题，返回空结果而不是错误
        error_msg = str(e)
        if 'Invalid regular expression' in error_msg or 'ArrowInvalid' in error_msg:
            return {
                "code": clean_code,
                "count": 0,
                "announcements": [],
                "warning": "AKShare 与当前 pandas 版本不兼容"
            }
        else:
            return {
                "code": clean_code,
                "announcements": [],
                "error": error_msg
            }


def classify_announce_type(title: str) -> str:
    """根据公告标题分类公告类型

    Args:
        title: 公告标题

    Returns:
        公告类型: 重大事项 | 业绩 | 股东变动 | 分红 | 人事变动 | 其他
    """
    # 重要公告
    if any(kw in title for kw in ['重大资产', '重大合同', '重大投资', '重大事项', '重组', '收购', '并购']):
        return '重大事项'

    # 业绩公告
    if any(kw in title for kw in ['年报', '半年报', '季报', '业绩', '预告', '快报', '财报']):
        return '业绩'

    # 股东变动
    if any(kw in title for kw in ['减持', '增持', '质押', '解押', '股东', '股份变动']):
        return '股东变动'

    # 分红转增
    if any(kw in title for kw in ['分红', '转增', '送股', '权益分派', '利润分配']):
        return '分红'

    # 高管变动
    if any(kw in title for kw in ['高管', '辞职', '聘任', '任命', '人事']):
        return '人事变动'

    # 其他
    return '其他'


def extract_announce_summary(title: str) -> str:
    """从公告标题提取简短摘要

    Args:
        title: 公告标题

    Returns:
        摘要文本
    """
    # 简单截取标题前50字
    return title[:50] + "..." if len(title) > 50 else title


def main():
    parser = argparse.ArgumentParser(description="获取股票公告")
    parser.add_argument(
        '--code',
        type=str,
        required=True,
        help='股票代码 (如: 600519 或 sh.600519)'
    )
    parser.add_argument(
        '--days',
        type=int,
        default=5,
        help='获取最近N天的公告 (默认: 5)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: 输出到 stdout)'
    )

    args = parser.parse_args()

    result = fetch_announce(args.code, args.days)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"公告数据已保存到: {output_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
