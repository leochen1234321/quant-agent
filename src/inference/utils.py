"""在线推理工具函数"""


def format_instrument(code: str) -> str:
    """格式化股票代码为带市场前缀的格式

    统一使用此函数确保代码格式一致性

    Args:
        code: 6位数字代码(如"600000")或已带前缀的代码(如"sh600000")

    Returns:
        sh600000 或 sz000001 格式

    Examples:
        >>> format_instrument("600000")
        'sh600000'
        >>> format_instrument("000001")
        'sz000001'
        >>> format_instrument("SH600000")
        'sh600000'
    """
    code = str(code).strip().lower()
    if code.startswith(('sh', 'sz')):
        return code
    prefix = "sh" if code.startswith("6") else "sz"
    return f"{prefix}{code}"


def is_a_stock(code: str) -> bool:
    """判断是否为A股（排除ETF、港股等）"""
    code = str(code).strip()
    # 移除市场前缀
    if code.lower().startswith(('sh', 'sz')):
        code = code[2:]

    # A股代码前缀
    a_stock_prefixes = ('000', '001', '002', '003', '600', '601', '603', '605')
    return code.startswith(a_stock_prefixes)
