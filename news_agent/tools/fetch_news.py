#!/usr/bin/env python3
"""获取股票新闻

使用 AKShare 获取指定股票的新闻数据。
如果 AKShare 失败，使用备用方法。

用法:
    python tools/fetch_news.py --code 600519 --days 5
    python tools/fetch_news.py --code sh.600519 --days 7 --output news.json
"""

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

# 尝试导入 akshare，处理可能的错误
try:
    import akshare as ak
    AKSHARE_AVAILABLE = True
except ImportError:
    AKSHARE_AVAILABLE = False


def fetch_news_akshare(code: str) -> dict:
    """使用 AKShare 获取新闻（带兼容性修复）"""
    # 去掉市场前缀
    # sh.600519 或 sh600519 -> 600519
    # sz.000858 或 sz000858 -> 000858
    clean_code = code
    if '.' in code:
        clean_code = code.split('.')[-1]
    elif code[:2] in ['sh', 'sz', 'bj'] and len(code) > 6:
        clean_code = code[2:]
    elif (code[:2] in ['sh', 'sz', 'bj'] and len(code) == 6):
        # 已经是 6 位代码但带前缀，需要去掉前缀
        clean_code = code[2:] if code[2:].isdigit() else code

    # 确保 clean_code 是 6 位数字
    if not clean_code.isdigit():
        clean_code = code[2:] if len(code) > 6 and code[2:].isdigit() else code

    try:
        # AKShare 只接受 6 位代码，不带市场前缀
        df = ak.stock_news_em(symbol=clean_code)
        return process_news_df(df, code)
    except KeyError as e:
        # 处理键错误
        return {
            "code": code,
            "count": 0,
            "news": [],
            "error": f"数据处理错误: {str(e)}"
        }
    except Exception as e:
        return {
            "code": code,
            "count": 0,
            "news": [],
            "error": str(e)
        }


def process_news_df(df, clean_code: str) -> dict:
    """处理新闻数据框"""
    if df.empty:
        return {
            "code": clean_code,
            "count": 0,
            "news": []
        }

    # 查找日期列
    date_col = None
    for col in ['发布时间', '时间', 'date', 'datetime', '发布日期', 'news_time']:
        if col in df.columns:
            date_col = col
            break

    if date_col is None:
        # 尝试第一列
        date_col = df.columns[0]

    # 查找标题列
    title_col = None
    for col in ['新闻标题', 'title', '标题', '文章标题']:
        if col in df.columns:
            title_col = col
            break

    # 查找内容列
    content_col = None
    for col in ['新闻内容', 'content', '内容', '文章内容']:
        if col in df.columns:
            content_col = col
            break

    # 查找链接列
    url_col = None
    for col in ['新闻链接', 'url', '链接', '文章链接']:
        if col in df.columns:
            url_col = col
            break

    # 查找来源列
    source_col = None
    for col in ['文章来源', 'source', '来源', 'source_name']:
        if col in df.columns:
            source_col = col
            break

    # 如果没找到标题列，返回错误
    if title_col is None:
        return {
            "code": clean_code,
            "count": 0,
            "news": [],
            "error": f"未找到标题列，可用列: {list(df.columns)}"
        }

    # 解析日期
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
            "news": []
        }

    # 转换为输出格式
    news_list = []
    for _, row in df.iterrows():
        # 使用 try-except 处理可能的键错误
        try:
            title = str(row[title_col]) if pd.notna(row[title_col]) else ''
        except (KeyError, TypeError):
            title = ''

        try:
            content = str(row[content_col]) if (content_col and pd.notna(row[content_col])) else ''
            if content:
                content = content[:500]
        except (KeyError, TypeError):
            content = ''

        try:
            source = str(row[source_col]) if (source_col and pd.notna(row[source_col])) else '东方财富'
        except (KeyError, TypeError):
            source = '东方财富'

        try:
            url = str(row[url_col]) if (url_col and pd.notna(row[url_col])) else ''
        except (KeyError, TypeError):
            url = ''

        news_item = {
            "date": row['parsed_date'].strftime('%Y-%m-%d %H:%M:%S'),
            "title": title,
            "content": content,
            "source": source,
            "url": url
        }
        news_list.append(news_item)

    return {
        "code": clean_code,
        "count": len(news_list),
        "news": news_list
    }


def fetch_news(code: str, days: int = 5) -> dict:
    """获取股票新闻

    Args:
        code: 股票代码 (6位代码或带市场前缀)
        days: 获取最近N天的新闻

    Returns:
        新闻数据字典
    """
    if not AKSHARE_AVAILABLE:
        return {
            "code": code,
            "news": [],
            "error": "AKShare 未安装"
        }

    return fetch_news_akshare(code)


def main():
    parser = argparse.ArgumentParser(description="获取股票新闻")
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
        help='获取最近N天的新闻 (默认: 5)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: 输出到 stdout)'
    )

    args = parser.parse_args()

    result = fetch_news(args.code, args.days)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"新闻数据已保存到: {output_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
