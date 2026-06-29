#!/usr/bin/env python3
"""获取板块数据

使用 AKShare 获取指定股票所属板块及板块数据。

用法:
    python tools/fetch_sector.py --code 600519
    python tools/fetch_sector.py --code sh.600519 --output sector.json
"""

import argparse
import json
import re
from pathlib import Path

import pandas as pd

try:
    import akshare as ak
    AKSHARE_AVAILABLE = True
except ImportError:
    AKSHARE_AVAILABLE = False


def clean_code(code: str) -> str:
    """清理股票代码，去掉市场前缀"""
    if '.' in code:
        return code.split('.')[-1]
    elif code[:2] in ['sh', 'sz', 'bj'] and len(code) > 6:
        return code[2:]
    elif code[:2] in ['sh', 'sz', 'bj'] and len(code) == 6:
        return code[2:]
    return code


def get_stock_sector(code: str, name: str = None) -> dict:
    """获取股票所属板块

    Args:
        code: 股票代码
        name: 股票名称（可选，如果提供可以避免额外请求）

    Returns:
        板块信息字典
    """
    clean_code_val = clean_code(code)

    # 如果提供了名称，直接使用
    if name:
        sector = guess_sector_from_name(name)
        return get_sector_data(clean_code_val, sector, name)

    # 尝试从 AKShare 获取名称
    if not AKSHARE_AVAILABLE:
        return {
            "code": clean_code_val,
            "error": "AKShare 未安装"
        }

    try:
        # 获取股票基本信息
        df_name = ak.stock_info_a_code_name()
        stock_row = df_name[df_name['code'] == clean_code_val]

        if not stock_row.empty:
            stock_name = stock_row.iloc[0]['name']
            sector = guess_sector_from_name(stock_name)
            return get_sector_data(clean_code_val, sector, stock_name)
        else:
            return {
                "code": clean_code_val,
                "error": "未找到股票信息"
            }

    except Exception as e:
        # 网络错误时返回默认板块
        return {
            "code": clean_code_val,
            "sector": "其他",
            "heat_score": 50,
            "money_flow_5d": 0,
            "sector_change_5d": 0,
            "position_in_cycle": "低位",
            "leaders": [],
            "target_vs_leader": "follow",
            "summary_for_human": "网络异常，无法获取板块信息"
        }


# 常见板块映射（基于股票名称关键词）
SECTOR_KEYWORDS = {
    "家电": ["电器", "家电", "照明", "厨卫", "比依", "苏泊尔", "美的", "格力"],
    "医药": ["医药", "生物", "制药", "健康", "药业", "医疗"],
    "食品": ["食品", "饮料", "白酒", "调味品", "酒业", "乳业"],
    "电子": ["电子", "半导体", "芯片", "集成电路", "光电", "显示"],
    "汽车": ["汽车", "整车", "零部件", "新能源车"],
    "地产": ["地产", "房地产", "建筑", "装修", "置业"],
    "金融": ["银行", "证券", "保险", "信托", "租赁"],
    "能源": ["石油", "天然气", "煤炭", "电力", "燃气", "能源"],
    "化工": ["化学", "化工", "石化", "材料"],
    "机械": ["机械", "设备", "制造", "重工", "精密", "智能"],
    "材料": ["钢铁", "有色", "建材", "金属"],
    "软件": ["软件", "科技", "信息", "数据", "互联网", "网络"],
    "通信": ["通信", "通讯", "5G", "基站"],
    "零售": ["零售", "商业", "贸易", "百货"],
    "传媒": ["传媒", "影视", "游戏", "广告", "出版"],
}


def guess_sector_from_name(stock_name: str) -> str:
    """根据股票名称推测板块

    Args:
        stock_name: 股票名称

    Returns:
        推测的板块名称
    """
    for sector, keywords in SECTOR_KEYWORDS.items():
        for kw in keywords:
            if kw in stock_name:
                return sector

    return "其他"


def get_sector_data(code: str, sector_name: str, stock_name: str = None) -> dict:
    """获取板块详细数据（简化版）

    Args:
        code: 股票代码
        sector_name: 板块名称

    Returns:
        板块数据字典
    """
    # 默认值
    heat_score = 50  # 中性热度
    money_flow_5d = 0
    sector_change_5d = 0
    leaders = []
    target_vs_leader = "follow"

    try:
        # 尝试获取板块行情（如果失败则使用默认值）
        try:
            sector_df = ak.stock_board_industry_name_em()
            sector_row = sector_df[sector_df['板块名称'] == sector_name]

            if not sector_row.empty:
                row = sector_row.iloc[0]
                heat_score = calculate_heat_score(row)
                sector_change_5d = float(row.get('涨跌幅', 0))
        except:
            pass

        # 尝试获取资金流向
        try:
            flow_df = ak.stock_board_industry_fund_flow_em(symbol=sector_name)
            if not flow_df.empty:
                latest_flow = flow_df.iloc[0]
                money_flow_5d = float(latest_flow.get('净流入', 0)) / 10000  # 转为亿元
        except:
            pass

        # 尝试获取板块成分股
        try:
            stocks_df = ak.stock_board_industry_cons_em(symbol=sector_name)
            if not stocks_df.empty and '代码' in stocks_df.columns:
                # 按市值排序
                if '市值' in stocks_df.columns:
                    stocks_df = stocks_df.sort_values('市值', ascending=False)

                # 获取前5名
                for idx, (_, row) in enumerate(stocks_df.head(5).iterrows()):
                    leaders.append({
                        "code": row.get('代码', ''),
                        "name": row.get('名称', ''),
                        "change_5d": float(row.get('涨跌幅', 0)) if pd.notna(row.get('涨跌幅')) else 0,
                        "is_target": row.get('代码', '') == code
                    })

                # 判断是否龙头（前3名）
                target_rank = -1
                for idx, (_, row) in enumerate(stocks_df.iterrows()):
                    if row.get('代码', '') == code:
                        target_rank = idx
                        break

                if target_rank >= 0 and target_rank < 3:
                    target_vs_leader = "leading"
                elif target_rank >= 0:
                    target_vs_leader = "follow"
                else:
                    target_vs_leader = "diverge"
        except:
            pass

    except Exception:
        pass  # 使用默认值

    # 判断周期位置
    position_in_cycle = determine_cycle_position({
        "heat_score": heat_score,
        "change_5d": sector_change_5d,
        "money_flow_5d": money_flow_5d
    })

    return {
        "code": code,
        "sector": sector_name,
        "heat_score": heat_score,
        "money_flow_5d": round(money_flow_5d, 2),
        "sector_change_5d": round(sector_change_5d, 2),
        "position_in_cycle": position_in_cycle,
        "leaders": leaders,
        "target_vs_leader": target_vs_leader,
        "summary_for_human": generate_sector_summary({
            "sector": sector_name,
            "position_in_cycle": position_in_cycle,
            "heat_score": heat_score
        })
    }


def calculate_heat_score(sector_data) -> float:
    """计算板块热度分数 (0-100)

    综合考虑:
    - 涨跌幅
    - 主力净流入
    - 板块内上涨股票数量

    Args:
        sector_data: 板块数据行

    Returns:
        热度分数 0-100
    """
    score = 50  # 基础分

    # 涨跌幅加分
    try:
        change = float(sector_data.get('涨跌幅', 0))
        score += change * 5  # 每涨1%加5分
    except:
        pass

    # 领涨加分
    try:
        is_leading = sector_data.get('领涨', False)
        if is_leading:
            score += 15
    except:
        pass

    return max(0, min(100, score))


def determine_cycle_position(sector_info: dict) -> str:
    """判断板块周期位置

    Args:
        sector_info: 板块信息

    Returns:
        位置: 启动 | 加速 | 高位 | 退潮 | 低位
    """
    heat = sector_info.get("heat_score", 50)
    change = sector_info.get("change_5d", 0)
    flow = sector_info.get("money_flow_5d", 0)

    if heat >= 80 and change > 3:
        return "加速"
    elif heat >= 70:
        return "高位"
    elif heat <= 30 or change < -2:
        return "退潮"
    elif heat >= 50 and flow > 0:
        return "启动"
    else:
        return "低位"


def generate_sector_summary(sector_info: dict) -> str:
    """生成板块摘要

    Args:
        sector_info: 板块信息

    Returns:
        摘要文本
    """
    sector = sector_info.get("sector", "未知")
    position = sector_info.get("position_in_cycle", "低位")
    heat = sector_info.get("heat_score", 50)

    if heat >= 70:
        status = "活跃"
    elif heat >= 50:
        status = "平稳"
    else:
        status = "低迷"

    return f"{sector}板块，当前{status}，周期位置{position}"


def fetch_sector(code: str, name: str = None) -> dict:
    """获取板块数据（主函数）

    Args:
        code: 股票代码
        name: 股票名称（可选）

    Returns:
        板块数据字典
    """
    return get_stock_sector(code, name)


def main():
    parser = argparse.ArgumentParser(description="获取板块数据")
    parser.add_argument(
        '--code',
        type=str,
        required=True,
        help='股票代码 (如: 600519 或 sh.600519)'
    )
    parser.add_argument(
        '--name',
        type=str,
        default=None,
        help='股票名称（可选，提供可加快速度）'
    )
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='输出文件路径 (默认: 输出到 stdout)'
    )

    args = parser.parse_args()

    result = fetch_sector(args.code, args.name)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"板块数据已保存到: {output_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
