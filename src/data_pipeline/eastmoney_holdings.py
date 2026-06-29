#!/usr/bin/env python
"""东方财富持仓抓取模块

自动从东方财富网页版抓取持仓数据。

用法:
    # 首次运行（会打开浏览器，需要手动登录）
    python -m src.data_pipeline.eastmoney_holdings

    # 从其他脚本调用
    from src.data_pipeline.eastmoney_holdings import update_holdings
    update_holdings()

环境要求:
    pip install playwright
    playwright install chromium
"""

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from playwright.sync_api import sync_playwright, Browser, Page, BrowserContext
from loguru import logger

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.parent.parent

# 配置常量
EASTMONEY_LOGIN_URL = "https://jywg.18.cn/Login?el=1&clear=1"
SESSION_DIR = PROJECT_ROOT / "data" / "browser_session"
COOKIES_FILE = SESSION_DIR / "cookies.json"
STATE_FILE = SESSION_DIR / "state.json"


def ensure_session_dir() -> None:
    """确保会话目录存在"""
    SESSION_DIR.mkdir(parents=True, exist_ok=True)


def save_state(context: BrowserContext) -> None:
    """保存浏览器状态（cookies和localStorage）"""
    ensure_session_dir()
    context.storage_state(path=str(STATE_FILE))
    logger.debug(f"浏览器状态已保存到: {STATE_FILE}")


def load_state() -> Optional[dict]:
    """加载保存的浏览器状态"""
    if STATE_FILE.exists():
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def is_logged_in(page: Page) -> bool:
    """检查是否已登录

    通过检查页面上是否存在登录相关元素来判断
    未登录时会有"忘记密码""找回资金账号"等登录相关元素
    已登录后会显示持仓表格或交易界面
    """
    try:
        # 检查是否有登录表单的标志元素
        page.wait_for_selector("body", timeout=5000)

        # 检查是否有"忘记密码"链接（登录页面的特征）
        forget_password = page.query_selector("text=忘记密码")
        if forget_password and forget_password.is_visible():
            return False

        # 检查是否有持仓表格（已登录的特征）
        holdings_tab = page.query_selector("text=我的持仓")
        if holdings_tab:
            return True

        # 检查是否有交易相关的输入框（已登录的特征）
        buy_button = page.query_selector("text=买入")
        if buy_button and buy_button.is_visible():
            return True

        return False
    except Exception as e:
        logger.debug(f"检查登录状态时出错: {e}")
        return False


def manual_login(page: Page) -> bool:
    """等待用户手动完成登录

    Args:
        page: Playwright 页面对象

    Returns:
        是否成功登录
    """
    import sys

    logger.info("=" * 50)
    logger.info("📱 请在浏览器中完成登录操作")
    logger.info("=" * 50)

    # 检查是否是交互式终端
    is_interactive = sys.stdin.isatty()

    if is_interactive:
        try:
            input("\n登录成功后按回车键继续...")
        except (EOFError, KeyboardInterrupt):
            # 非交互式环境或用户中断，使用等待方式
            pass
    else:
        # 轮询检查登录状态，最多等待5分钟
        max_wait = 300  # 5分钟
        check_interval = 3  # 每3秒检查一次
        waited = 0

        while waited < max_wait:
            page.wait_for_timeout(check_interval * 1000)
            waited += check_interval

            if waited % 30 == 0:  # 每30秒打印一次
                logger.info(f"等待登录中... ({waited}/{max_wait}秒)")

            if is_logged_in(page):
                return True

        logger.error("等待超时")
        return False

    # 等待页面更新并检查登录状态
    page.wait_for_timeout(2000)

    return is_logged_in(page)


def navigate_to_holdings(page: Page) -> bool:
    """导航到持仓页面

    Args:
        page: Playwright 页面对象

    Returns:
        是否成功导航到持仓页面
    """
    try:
        # 等待页面加载
        page.wait_for_selector("body", timeout=10000)

        # 查找并点击"我的持仓"标签
        holdings_tab = page.query_selector("text=我的持仓")
        if holdings_tab:
            holdings_tab.click()
            page.wait_for_timeout(1000)

        return True

    except Exception as e:
        logger.debug(f"导航到持仓页面时出错: {e}")
        return True


def get_entry_dates_from_history(page: Page, stock_codes: List[str]) -> Dict[str, str]:
    """从历史成交页面获取每只股票的入场日期

    Args:
        page: Playwright 页面对象
        stock_codes: 需要查询的股票代码列表

    Returns:
        股票代码到入场日期的映射 {code: entry_date}
    """
    entry_dates = {}

    try:
        # 点击"查询"展开子菜单
        clicked_query = False
        query_items = page.query_selector_all("text=查询")
        for item in query_items:
            try:
                if item.is_visible():
                    item.click()
                    page.wait_for_timeout(500)
                    clicked_query = True
                    break
            except:
                continue

        # 再点击"历史成交"
        page.wait_for_timeout(500)
        clicked_history = False
        history_items = page.query_selector_all("text=历史成交")
        for item in history_items:
            try:
                if item.is_visible():
                    item.click()
                    page.wait_for_timeout(1000)
                    clicked_history = True
                    break
            except:
                continue

        if not clicked_history:
            return entry_dates

        # 等待页面加载
        page.wait_for_timeout(2000)

        # 查找成交记录表格
        tables = page.query_selector_all("table")

        history_table = None
        for table in tables:
            headers = table.query_selector_all("th")
            header_texts = [h.inner_text().strip().replace('\n', '') for h in headers]
            # 查找包含"成交日期"和"委托方向"的表格
            if "成交日期" in header_texts and "委托方向" in header_texts:
                history_table = table
                break

        if not history_table:
            return entry_dates

        # 解析成交记录
        all_rows = history_table.query_selector_all("tr")
        rows = [r for r in all_rows if not r.query_selector("th")]

        # 需要查找的股票代码集合
        codes_to_find = set(stock_codes)

        for row in rows:
            try:
                cells = row.query_selector_all("td")
                if len(cells) < 6:
                    continue

                # 列顺序：0:交收日期, 1:成交日期, 2:成交时间, 3:证券代码, 4:证券名称, 5:委托方向
                trade_date = cells[1].inner_text().strip()  # 成交日期
                code = cells[3].inner_text().strip()  # 证券代码
                direction = cells[5].inner_text().strip()  # 委托方向

                # 只处理买入记录
                if "买入" not in direction:
                    continue

                # 只关心我们持仓的股票
                if code not in codes_to_find:
                    continue

                # 记录最早买入日期（如果还没有记录）
                if code not in entry_dates:
                    entry_dates[code] = trade_date
                else:
                    # 如果已有记录，比较日期取更早的
                    if trade_date < entry_dates[code]:
                        entry_dates[code] = trade_date

            except (ValueError, IndexError) as e:
                logger.debug(f"解析成交行时出错: {e}")
                continue

        if entry_dates:
            logger.info(f"获取到 {len(entry_dates)} 只股票的入场日期")

    except Exception as e:
        logger.debug(f"获取历史成交时出错: {e}")

    return entry_dates


def parse_holdings_table(page: Page) -> List[Dict[str, Any]]:
    """解析持仓表格数据

    Args:
        page: Playwright 页面对象

    Returns:
        持仓数据列表
    """
    holdings = []

    try:
        # 等待页面内容加载
        page.wait_for_timeout(3000)

        # 查找 table 元素
        tables = page.query_selector_all("table")

        if tables:
            # 查找包含持仓数据的表格（通常包含"证券代码"列）
            holdings_table = None
            for table in tables:
                headers = table.query_selector_all("th")
                header_texts = [h.inner_text().strip().replace('\n', '') for h in headers]
                if "证券代码" in header_texts or any("证券" in h and "代码" in h for h in header_texts):
                    holdings_table = table
                    break

            if holdings_table:
                # 解析表格行
                all_rows = holdings_table.query_selector_all("tr")
                # 过滤掉包含 th 的行（表头行）
                rows = [r for r in all_rows if not r.query_selector("th")]

                if rows:
                    holdings = _parse_table_rows(rows)

        if not holdings:
            logger.warning("未获取到持仓数据")

    except Exception as e:
        logger.error(f"解析持仓表格时出错: {e}")

    return holdings


def _parse_table_rows(rows) -> List[Dict[str, Any]]:
    """解析表格行数据"""
    holdings = []
    for row in rows:
        try:
            cells = row.query_selector_all("td")
            if len(cells) < 8:
                continue

            code = cells[0].inner_text().strip()
            name = cells[1].inner_text().strip()
            quantity_text = cells[2].inner_text().strip()

            if not code or not name or code == "证券代码":
                continue

            # 清理数量（处理可能的空值或非数字）
            quantity_text = quantity_text.replace(",", "").strip()
            if not quantity_text or quantity_text == "-" or quantity_text == "0":
                continue
            quantity = int(quantity_text)

            market_value_text = cells[6].inner_text().strip() if len(cells) > 6 else "0"
            profit_amount_text = cells[7].inner_text().strip() if len(cells) > 7 else "0"
            profit_pct_text = cells[8].inner_text().strip() if len(cells) > 8 else "0"

            # 清理市值
            market_value_text = market_value_text.replace(",", "").strip()
            if not market_value_text or market_value_text == "-":
                market_value = 0
            else:
                market_value = float(market_value_text)

            # 清理盈亏金额
            profit_amount_text = profit_amount_text.replace("+", "").replace(",", "").strip()
            if not profit_amount_text or profit_amount_text == "-":
                profit_amount = 0
            else:
                profit_amount = float(profit_amount_text)

            # 清理盈亏比例
            profit_pct_text = profit_pct_text.replace("+", "").replace("%", "").strip()
            if not profit_pct_text or profit_pct_text == "-":
                profit_pct = 0
            else:
                profit_pct = float(profit_pct_text)

            # 计算成本价
            if quantity > 0 and profit_pct != -100:
                entry_price = market_value / (1 + profit_pct / 100) / quantity
            else:
                # 无法计算，使用0或从其他列获取
                if len(cells) > 4:
                    cost_text = cells[4].inner_text().strip().replace(",", "")
                    try:
                        entry_price = float(cost_text) if cost_text else 0
                    except ValueError:
                        entry_price = 0
                else:
                    entry_price = 0

            holdings.append({
                "code": code,
                "name": name,
                "quantity": quantity,
                "entry_price": round(entry_price, 3),
                "profit_amount": round(profit_amount, 2),
                "market_value": round(market_value, 2),
                "profit_pct": round(profit_pct, 3),
            })

        except (ValueError, IndexError, ZeroDivisionError):
            continue

    return holdings


def preserve_entry_date(
    new_holdings: List[Dict],
    old_holdings: List[Dict]
) -> List[Dict]:
    """保留原有持仓的入场日期

    Args:
        new_holdings: 新抓取的持仓数据
        old_holdings: 原有的持仓数据

    Returns:
        合并了入场日期的持仓数据
    """
    # 创建一个代码到入场日期的映射
    entry_date_map = {}
    for old in old_holdings:
        code = old.get("code")
        entry_date = old.get("entry_date")
        if code and entry_date:
            entry_date_map[code] = entry_date

    # 为新持仓添加入场日期（但不覆盖已有的entry_date）
    for new in new_holdings:
        code = new.get("code")
        # 只有当新持仓没有entry_date时，才从旧数据中补充
        if "entry_date" not in new or not new.get("entry_date"):
            if code in entry_date_map:
                new["entry_date"] = entry_date_map[code]
            else:
                # 新建持仓，使用空字符串
                new["entry_date"] = ""

    return new_holdings


def update_holdings_json(
    holdings: List[Dict],
    config_path: str = None,
    preserve_watchlist: bool = True
) -> bool:
    """更新 holdings.json 文件

    Args:
        holdings: 新的持仓数据
        config_path: 配置文件路径
        preserve_watchlist: 是否保留原有的关注列表

    Returns:
        是否成功更新
    """
    if config_path is None:
        config_path = PROJECT_ROOT / "configs" / "holdings.json"

    config_file = Path(config_path)

    try:
        # 读取原有配置
        old_data = {}
        old_watchlist = []
        if config_file.exists():
            with open(config_file, "r", encoding="utf-8") as f:
                old_data = json.load(f)
                old_watchlist = old_data.get("watchlist", [])
                old_holdings = old_data.get("holdings", [])

            # 保留入场日期
            holdings = preserve_entry_date(holdings, old_holdings)

        # 构建新配置
        new_data = {
            "description": "持仓信息配置文件 - 东方财富网页自动抓取更新",
            "last_update": datetime.now().strftime("%Y-%m-%d"),
            "holdings": holdings,
        }

        if preserve_watchlist:
            new_data["watchlist"] = old_watchlist

        # 确保目录存在
        config_file.parent.mkdir(parents=True, exist_ok=True)

        # 原子写入（先写临时文件，再重命名）
        temp_file = config_file.with_suffix(".json.tmp")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(new_data, f, ensure_ascii=False, indent=2)

        temp_file.replace(config_file)

        logger.info(f"✅ 更新持仓 {len(holdings)} 只，关注列表 {len(old_watchlist) if preserve_watchlist else 0} 只")
        return True

    except Exception as e:
        logger.error(f"更新配置文件时出错: {e}")
        return False


def _run_browser_session(
    p,
    headless: bool,
    force_login: bool,
    config_path: str = None
) -> bool:
    """执行一次浏览器会话（内部函数，支持重试）

    Args:
        p: Playwright 实例
        headless: 是否使用无头模式
        force_login: 是否强制重新登录
        config_path: 配置文件路径

    Returns:
        是否成功更新（False表示需要切换到有头模式重试）
    """
    browser = None
    context = None
    page = None

    try:
        # 启动浏览器
        browser = p.chromium.launch(
            headless=headless,
            args=[
                "--disable-blink-features=AutomationControlled",
            ]
        )

        # 创建浏览器上下文
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )

        # 尝试加载保存的状态
        if not force_login:
            state = load_state()
            if state:
                context.add_cookies(state.get("cookies", []))

        page = context.new_page()

        # 访问登录页面
        page.goto(EASTMONEY_LOGIN_URL, wait_until="networkidle")

        # 检查是否需要登录
        if not is_logged_in(page):
            if headless:
                logger.info("需要登录，请使用 --no-headless 参数")
                return "RETRY_WITH_HEADLESS_OFF"

            if not manual_login(page):
                logger.error("登录失败")
                return False

            # 保存登录状态
            save_state(context)

        # 导航到持仓页面
        navigate_to_holdings(page)

        # 解析持仓数据
        holdings = parse_holdings_table(page)

        if not holdings:
            logger.warning("未获取到任何持仓数据")
            return False

        # 获取入场日期（从历史成交页面）
        stock_codes = [h["code"] for h in holdings]
        entry_dates = get_entry_dates_from_history(page, stock_codes)

        # 将入场日期添加到持仓数据
        for h in holdings:
            code = h["code"]
            if code in entry_dates:
                h["entry_date"] = entry_dates[code]

        # 更新配置文件
        return update_holdings_json(holdings, config_path)

    except Exception as e:
        logger.error(f"抓取持仓信息时出错: {e}")
        return False

    finally:
        if page:
            page.close()
        if context:
            context.close()
        if browser:
            browser.close()


def update_holdings(
    config_path: str = None,
    headless: bool = True,
    force_login: bool = False
) -> bool:
    """主函数：抓取并更新持仓信息

    Args:
        config_path: 配置文件路径（默认为 configs/holdings.json）
        headless: 是否使用无头模式
        force_login: 是否强制重新登录

    Returns:
        是否成功更新
    """
    with sync_playwright() as p:
        logger.info("📡 正在抓取持仓信息...")

        # 第一次尝试（使用指定模式）
        result = _run_browser_session(p, headless=headless, force_login=force_login, config_path=config_path)

        # 如果在无头模式下检测到未登录，自动切换到有头模式重试
        if result == "RETRY_WITH_HEADLESS_OFF" and headless:
            result = _run_browser_session(p, headless=False, force_login=force_login, config_path=config_path)

        return bool(result)


def load_holdings(config_path: str = None) -> Dict[str, Any]:
    """加载持仓配置

    Args:
        config_path: 配置文件路径（默认为 configs/holdings.json）

    Returns:
        持仓配置字典，包含 holdings 和 watchlist
    """
    if config_path is None:
        config_path = PROJECT_ROOT / "configs" / "holdings.json"

    config_file = Path(config_path)

    if not config_file.exists():
        return {"holdings": [], "watchlist": []}

    with open(config_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    return data


def get_holdings_codes(config_path: str = None) -> List[str]:
    """获取所有持仓股票代码

    Args:
        config_path: 配置文件路径（默认为 configs/holdings.json）

    Returns:
        股票代码列表
    """
    data = load_holdings(config_path)
    holdings = data.get("holdings", [])
    watchlist = data.get("watchlist", [])
    return [h["code"] for h in holdings] + [w["code"] for w in watchlist]


def main():
    """命令行入口"""
    import argparse

    parser = argparse.ArgumentParser(description="东方财富持仓抓取脚本")
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="持仓配置文件路径（默认: configs/holdings.json）"
    )
    parser.add_argument(
        "--no-headless",
        action="store_true",
        help="使用有头模式（显示浏览器窗口）"
    )
    parser.add_argument(
        "--force-login",
        action="store_true",
        help="强制重新登录"
    )

    args = parser.parse_args()

    success = update_holdings(
        config_path=args.config,
        headless=not args.no_headless,
        force_login=args.force_login
    )

    if success:
        print("\n✅ 持仓信息更新成功!")
        return 0
    else:
        print("\n❌ 持仓信息更新失败!")
        return 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
