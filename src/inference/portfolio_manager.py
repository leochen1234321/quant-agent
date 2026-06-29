"""持仓管理与调仓建议模块"""

import pandas as pd
import json
import akshare as ak
from pathlib import Path
from datetime import datetime
from loguru import logger
from typing import List, Dict, Optional, Set

from .utils import format_instrument, is_a_stock


class HoldingsManager:
    """持仓管理器"""

    def __init__(self, holdings_path: str = "configs/holdings.json"):
        self.holdings_path = Path(holdings_path)
        self.holdings = self._load_holdings()
        self._name_cache = None  # 股票名称缓存

    def _load_holdings(self) -> Dict:
        """加载持仓配置"""
        if self.holdings_path.exists():
            with open(self.holdings_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                logger.info(f"加载持仓: {len(data['holdings'])} 个")
                return data
        return {'holdings': [], 'watchlist': []}

    def get_stock_name(self, instrument: str) -> str:
        """获取股票名称"""
        # 从持仓缓存中获取
        for h in self.holdings.get('holdings', []):
            code = h['code']
            normalized = format_instrument(code)
            if normalized == instrument:
                return h['name']

        # 从在线数据更新器保存的名称映射获取
        if self._name_cache is None:
            try:
                from .data_updater import OnlineDataUpdater
                updater = OnlineDataUpdater()
                self._name_cache = updater.load_name_map()
                if not self._name_cache:
                    # 备用：从akshare获取
                    df = ak.stock_info_a_code_name()
                    self._name_cache = dict(zip(df['code'], df['name']))
            except:
                try:
                    df = ak.stock_info_a_code_name()
                    self._name_cache = dict(zip(df['code'], df['name']))
                except:
                    self._name_cache = {}

        # 提取6位代码
        code = instrument[2:] if len(instrument) > 6 else instrument
        return self._name_cache.get(code, instrument)

    def get_a_stock_holdings(self) -> pd.DataFrame:
        """获取A股持仓

        Returns:
            包含标准化instrument格式的持仓DataFrame
        """
        holdings = []

        for item in self.holdings['holdings']:
            code = item['code']

            # 只保留A股
            if is_a_stock(code):
                # 标准化instrument格式（添加市场前缀）
                normalized_code = format_instrument(code)
                holdings.append({
                    'instrument': normalized_code,  # 使用标准化格式
                    'name': item['name'],
                    'quantity': item['quantity'],
                    'entry_price': item['entry_price'],
                    'profit_pct': item['profit_pct'],
                    'market_value': item['market_value'],
                    'entry_date': item.get('entry_date', '')  # 买入日期
                })

        df = pd.DataFrame(holdings)
        if not df.empty:
            logger.info(f"A股持仓: {len(df)} 只")
        else:
            logger.info("无A股持仓")

        return df

    def get_etf_holdings(self) -> pd.DataFrame:
        """获取ETF/非A股持仓"""
        holdings = []

        for item in self.holdings['holdings']:
            code = item['code']
            if not is_a_stock(code):
                holdings.append({
                    'instrument': code,
                    'name': item['name'],
                    'quantity': item['quantity'],
                    'entry_price': item['entry_price'],
                    'profit_pct': item['profit_pct'],
                    'market_value': item['market_value']
                })

        return pd.DataFrame(holdings)

    def get_holdings_set(self) -> Set[str]:
        """获取当前持仓股票代码集合（标准化格式）"""
        a_stocks = self.get_a_stock_holdings()
        if not a_stocks.empty:
            # instrument已经在get_a_stock_holdings中标准化过了
            return set(a_stocks['instrument'].tolist())
        return set()


class PortfolioRebalancer:
    """组合再平衡器

    根据预测结果生成调仓建议
    """

    def __init__(
        self,
        target_positions: int = None,
        top_candidates: int = 30,  # 从top30中选择
        min_hold_days: int = None  # 最小持仓天数
    ):
        if target_positions is None:
            target_positions = 20  # 默认值
        if min_hold_days is None:
            min_hold_days = 10

        self.target_positions = target_positions
        self.top_candidates = top_candidates
        self.min_hold_days = min_hold_days
        self.holdings_mgr = HoldingsManager()  # 用于获取股票名称

    def generate_rebalance_plan(
        self,
        prediction_result: pd.DataFrame,
        current_holdings: pd.DataFrame
    ) -> Dict:
        """生成调仓计划

        Args:
            prediction_result: 预测结果（含rolling_score, rank）
            current_holdings: 当前A股持仓

        Returns:
            调仓计划字典
        """
        logger.info("=" * 60)
        logger.info(" 生成调仓建议")
        logger.info("=" * 60)

        # 过滤掉北交所(920/8xxxx/4xxxx)、科创板(688)、创业板(300/301)股票
        def is_restricted_stock(instrument: str) -> bool:
            """检查是否为限制交易的股票"""
            code = instrument[2:]  # 去掉市场前缀
            # 科创板: 688xxx
            # 创业板: 300xxx, 301xxx
            # 北交所: 920xxx, 8xxxxx, 4xxxxx
            if code.startswith('688'):
                return True
            if code.startswith('300') or code.startswith('301'):
                return True
            if code.startswith('920') or len(code) == 5 and code[0] in '84':
                return True
            return False

        # 首先过滤限制性股票（在计算排名前）
        prediction_result = prediction_result[
            ~prediction_result['instrument'].apply(is_restricted_stock)
        ].copy()
        logger.info(f"过滤后股票数: {len(prediction_result)}")

        latest_date = prediction_result['date'].max()

        # 当前持仓集合
        holdings_set = set(current_holdings['instrument'].tolist()) if not current_holdings.empty else set()

        # 计算持仓天数
        holding_days = {}
        if not current_holdings.empty and 'entry_date' in current_holdings.columns:
            for _, holding in current_holdings.iterrows():
                entry_date = holding.get('entry_date', '')
                if entry_date:
                    try:
                        entry_dt = pd.to_datetime(entry_date)
                        days_held = (latest_date - entry_dt).days
                        holding_days[holding['instrument']] = days_held
                    except:
                        holding_days[holding['instrument']] = 999  # 解析失败视为已满足
                else:
                    holding_days[holding['instrument']] = 999  # 无日期视为已满足

        logger.info(f"最小持仓天数: {self.min_hold_days}天")

        # 使用原始rolling_score排名
        prediction_result['rank'] = prediction_result.groupby('date')['rolling_score'].rank(ascending=False)

        # 去重：取每只股票的最高分（同一股票可能有多行数据）
        prediction_unique = prediction_result.sort_values('rolling_score', ascending=False) \
            .drop_duplicates(subset=['instrument'], keep='first')

        # 创建完整数据的字典以便快速查找
        rank_map = dict(zip(prediction_unique['instrument'], prediction_unique['rank']))
        score_map = dict(zip(prediction_unique['instrument'], prediction_unique['rolling_score']))

        # 选择目标股票
        target_stocks = set(
            prediction_unique.nlargest(self.target_positions, 'rolling_score')['instrument'].tolist()
        )
        logger.info(f"候选池: top{self.top_candidates} (已过滤北交所、科创板、创业板)")

        # 分析当前持仓
        holdings_analysis = []
        for _, holding in current_holdings.iterrows():
            code = holding['instrument']
            # 从完整数据中获取真实排名和分数
            rank = rank_map.get(code, 9999)
            score = score_map.get(code, -999.999)

            holdings_analysis.append({
                'instrument': code,
                'name': holding['name'],
                'current_quantity': holding['quantity'],
                'rank': rank,
                'score': score,
                'profit_pct': holding['profit_pct'],
                'holding_days': holding_days.get(code, 999)
            })

        holdings_df = pd.DataFrame(holdings_analysis)

        # 决定保留/调出
        keep_stocks = set()
        sell_stocks = []

        # 分析当前持仓
        if not holdings_df.empty:
            for _, row in holdings_df.iterrows():
                code = row['instrument']
                days_held = row['holding_days']

                if code in target_stocks:
                    keep_stocks.add(code)
                else:
                    # 检查最小持仓天数约束
                    if days_held < self.min_hold_days:
                        # 持仓天数不足，保留
                        keep_stocks.add(code)
                    else:
                        # 显示真实排名和分数
                        rank_display = int(row['rank']) if row['rank'] < 1000 else ">1000"
                        score_display = f"{row['score']:.4f}" if row['score'] > -900 else "N/A"
                        sell_stocks.append({
                            'instrument': code,
                            'name': row['name'],
                            'rank': row['rank'],
                            'score': row['score'],
                            'reason': f"排名{rank_display}，超出目标持仓",
                            'holding_days': days_held
                        })

        # 确定买入股票
        buy_stocks = []
        needed = self.target_positions - len(keep_stocks)

        if needed > 0:
            # 按排名排序的候选列表（去重后）
            candidates_sorted = prediction_unique.nlargest(self.top_candidates, 'rolling_score')

            seen = set()

            for _, row in candidates_sorted.iterrows():
                code = row['instrument']
                if code in seen:
                    continue
                seen.add(code)

                if code not in holdings_set and code not in keep_stocks:
                    buy_info = {
                        'instrument': code,
                        'name': self.holdings_mgr.get_stock_name(code),
                        'rank': int(row['rank']),
                        'score': float(row['rolling_score'])
                    }

                    buy_stocks.append(buy_info)
                    if len(buy_stocks) >= needed:
                        break

        # 构建结果
        result = {
            'date': latest_date.strftime('%Y-%m-%d'),
            'target_positions': self.target_positions,
            'current_a_stock_count': len(holdings_set) if holdings_set else 0,
            'keep_count': len(keep_stocks),
            'sell_count': len(sell_stocks),
            'buy_count': len(buy_stocks),
            'keep_stocks': list(keep_stocks),
            'sell_list': sell_stocks,
            'buy_list': buy_stocks,
            'target_portfolio': list(target_stocks),
            'holdings_analysis': holdings_df.to_dict('records') if not holdings_df.empty else []
        }

        return result

    def format_rebalance_report(self, plan: Dict) -> str:
        """格式化调仓报告"""
        lines = []
        lines.append("=" * 70)
        lines.append(f" 调仓建议 - {plan['date']}")
        lines.append("=" * 70)

        # 模型预测说明
        lines.append("\n【模型预测说明】")
        lines.append("  预测目标: 下一个交易日收益率")
        lines.append("  评分标准: Score = 预测收益率 (滚动平滑)")
        lines.append("  选股逻辑: 按Score排序，选择topN股票")
        lines.append("  风险过滤: 排除北交所、科创板、创业板")

        # 当前持仓分析
        lines.append("\n【当前A股持仓分析】")
        if plan['holdings_analysis']:
            lines.append(f"持有数量: {plan['current_a_stock_count']} 只")
            lines.append(f"  代码      名称        排名      Score(%)   收益率   持仓天数")
            lines.append("-" * 65)
            # 按排名排序显示
            sorted_holdings = sorted(plan['holdings_analysis'], key=lambda x: x['rank'])
            for h in sorted_holdings:
                rank_display = f"{int(h['rank'])}" if h['rank'] < 1000 else ">1000"
                score_display = f"{h['score']*100:.3f}%" if h['score'] > -900 else "N/A"
                lines.append(f"  {h['instrument']:10s}  {h['name'][:8]:8s}   {rank_display:>6s}   {score_display:>8s}   {h['profit_pct']:+.2f}%   {int(h['holding_days'])}天")
        else:
            lines.append("  无A股持仓")

        # 目标持仓
        lines.append(f"\n【目标持仓 top{plan['target_positions']}】")
        lines.append("  排名   代码          名称        Score(%)   操作")
        lines.append("-" * 55)

        target_set = set(plan['target_portfolio'])

        # 从plan中获取每个目标股票的分数
        target_scores = {}
        for h in plan.get('holdings_analysis', []):
            target_scores[h['instrument']] = h['score']
        for b in plan.get('buy_list', []):
            target_scores[b['instrument']] = b['score']

        for i, code in enumerate(plan['target_portfolio'], 1):
            if code in plan['keep_stocks']:
                action = "持有"
            elif code in set(s['instrument'] for s in plan['sell_list']):
                action = "卖出"
            else:
                action = "买入"

            score = target_scores.get(code, 0)
            score_display = f"{score*100:.3f}%" if score > -900 else "N/A"
            name = self.holdings_mgr.get_stock_name(code)
            name_display = name if name != code else code

            lines.append(f"  {i:2d}.   {code:10s}  {name_display[:8]:8s}   {score_display:>8s}   {action:4s}")

        # 操作建议
        lines.append("\n【操作建议】")

        if plan['sell_list']:
            # 按排名排序
            sorted_sell = sorted(plan['sell_list'], key=lambda x: x.get('rank', 9999))
            lines.append(f"\n卖出 ({len(sorted_sell)}只):")
            for s in sorted_sell:
                rank_display = f"{int(s['rank'])}" if s.get('rank', 9999) < 1000 else ">1000"
                score_display = f"{s['score']*100:.3f}%" if s.get('score', -999) > -900 else "N/A"
                lines.append(f"  - {s['instrument']} ({s['name']}): 排名{rank_display}, Score={score_display}, {s['reason']}")
        else:
            lines.append("\n卖出: 无")

        if plan['buy_list']:
            # 按排名排序
            sorted_buy = sorted(plan['buy_list'], key=lambda x: x['rank'])
            lines.append(f"\n买入 ({len(sorted_buy)}只):")
            for b in sorted_buy:
                name = b.get('name', '')
                name_str = f" ({name})" if name and name != b['instrument'] else ""
                score_display = f"{b['score']*100:.3f}%"
                lines.append(f"  - {b['instrument']}{name_str}: 排名{b['rank']}, Score={score_display}")
        else:
            lines.append("\n买入: 无")

        lines.append("\n" + "=" * 70)

        return "\n".join(lines)


def main():
    """测试调仓建议"""
    # 加载持仓
    manager = HoldingsManager()
    a_holdings = manager.get_a_stock_holdings()
    etf_holdings = manager.get_etf_holdings()

    print("\n=== 当前持仓 ===")
    print(f"A股: {len(a_holdings)} 只")
    if not a_holdings.empty:
        print(a_holdings[['instrument', 'name', 'profit_pct']])
    print(f"\nETF/其他: {len(etf_holdings)} 只")
    if not etf_holdings.empty:
        print(etf_holdings[['instrument', 'name']])


if __name__ == "__main__":
    main()
