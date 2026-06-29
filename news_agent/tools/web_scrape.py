#!/usr/bin/env python3
"""社区舆情抓取工具

抓取雪球等社区讨论，用于了解市场情绪。

用法:
    python tools/web_scrape.py --code 600519 --source xueqiu
    python tools/web_scrape.py --code sh600519 --source xueqiu --limit 20
"""

import argparse
import json
import re
import time
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup


def clean_code(code: str) -> str:
    """清理股票代码格式"""
    code = str(code).strip().lower()
    if code[:2] in ['sh', 'sz', 'bj']:
        code = code[2:]
    code = code.replace('.', '').replace('_', '')
    return code


def add_prefix(code: str) -> str:
    """添加交易所前缀（雪球需要）"""
    code = str(code).strip()
    if code[:2].lower() in ['sh', 'sz', 'bj']:
        return code.lower()

    if code.startswith('6'):
        return f"SH{code}"
    elif code.startswith('8') or code.startswith('4'):
        return f"BJ{code}"
    else:
        return f"SZ{code}"


def fetch_xueqiu_discussions(code: str, limit: int = 20) -> dict:
    """抓取雪球讨论

    注意：雪球有反爬机制，这里使用简化版方案，
    实际生产环境建议使用官方 API 或付费数据源。

    Args:
        code: 股票代码
        limit: 获取帖子数量

    Returns:
        讨论数据字典
    """
    code = clean_code(code)
    code_with_prefix = add_prefix(code)

    result = {
        "code": code,
        "source": "xueqiu",
        "posts": [],
        "summary": {
            "total_posts": 0,
            "sentiment_score": 0.0,  # -1 到 1
            "quality_score": 0.0,     # 0 到 100
            "key_points": []          # 提取的关键观点
        }
    }

    # 雪球股票页面 URL
    url = f"https://xueqiu.com/S/{code_with_prefix}"

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        'Connection': 'keep-alive',
    }

    try:
        response = requests.get(url, headers=headers, timeout=10)

        if response.status_code != 200:
            result['error'] = f"HTTP {response.status_code}"
            return result

        soup = BeautifulSoup(response.text, 'html.parser')

        # 尝试提取讨论内容
        # 注意：雪球是动态加载的，直接抓取可能获取不到完整内容
        # 这里是一个基础实现，实际生产环境建议使用 API

        # 简化版：从页面元数据提取一些信息
        title = soup.find('title')
        if title:
            result['stock_name'] = title.text.split('(')[0].strip() if '(' in title.text else code

        # 提取页面描述（可能包含关键信息）
        meta_desc = soup.find('meta', attrs={'name': 'description'})
        if meta_desc:
            desc = meta_desc.get('content', '')
            result['page_info'] = desc[:200]

        # 由于雪球动态加载，我们返回一个提示
        result['warning'] = '雪球内容为动态加载，建议使用 API 或手动查看'
        result['url'] = url

    except requests.RequestException as e:
        result['error'] = f"网络请求失败: {str(e)}"
    except Exception as e:
        result['error'] = f"解析失败: {str(e)}"

    return result


def analyze_post_quality(post_text: str) -> tuple:
    """分析帖子质量

    过滤情绪化表达，判断是否有实质内容

    Args:
        post_text: 帖子文本

    Returns:
        (quality_score, has_data) 质量分数和是否包含数据
    """
    if not post_text:
        return 0, False

    # 情绪化关键词（质量低）
    low_quality_keywords = [
        'YYDS', '必涨', '涨停', '跌停', '冲啊', '垃圾', '骗局',
        '呵呵', '牛逼', '傻', '韭菜', '主力', '庄家'
    ]

    # 有实质内容的信号（质量高）
    high_quality_signals = [
        r'\d+%?',  # 数字/百分比
        r'\d{4}-\d{2}',  # 日期
        '财报', '业绩', '营收', '利润',  # 财务术语
        '市盈率', '市净率', 'ROE', '估值',  # 估值术语
        'https?://',  # 链接
        '公告', '研报',  # 资料引用
    ]

    # 检查低质量关键词
    low_count = sum(1 for kw in low_quality_keywords if kw in post_text)

    # 检查高质量信号
    high_count = 0
    for pattern in high_quality_signals:
        if re.search(pattern, post_text):
            high_count += 1

    # 计算质量分数
    quality_score = 50 + high_count * 10 - low_count * 15
    quality_score = max(0, min(100, quality_score))

    has_data = high_count >= 2

    return quality_score, has_data


def filter_sentiment(post_text: str) -> str:
    """判断帖子情绪

    Args:
        post_text: 帖子文本

    Returns:
        'positive', 'negative', 或 'neutral'
    """
    if not post_text:
        return 'neutral'

    positive_keywords = ['上涨', '涨', '利好', '突破', '买入', '增持', '推荐', '看好', '机会']
    negative_keywords = ['下跌', '跌', '利空', '破位', '卖出', '减持', '回避', '风险', '担心']

    pos_count = sum(1 for kw in positive_keywords if kw in post_text)
    neg_count = sum(1 for kw in negative_keywords if kw in post_text)

    if pos_count > neg_count * 1.2:
        return 'positive'
    elif neg_count > pos_count * 1.2:
        return 'negative'
    else:
        return 'neutral'


def main():
    parser = argparse.ArgumentParser(description="社区舆情抓取")
    parser.add_argument(
        '--code',
        type=str,
        required=True,
        help='股票代码'
    )
    parser.add_argument(
        '--source',
        type=str,
        default='xueqiu',
        choices=['xueqiu'],
        help='数据源 (目前仅支持 xueqiu)'
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=20,
        help='获取帖子数量 (默认: 20)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径'
    )

    args = parser.parse_args()

    if args.source == 'xueqiu':
        result = fetch_xueqiu_discussions(args.code, args.limit)
    else:
        result = {'error': f'不支持的数据源: {args.source}'}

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
