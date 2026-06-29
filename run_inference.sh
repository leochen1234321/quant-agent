#!/bin/bash
# 每日在线推理运行脚本

set -e

echo "========================================="
echo "  每日在线推理"
echo "========================================="

# 检查Python环境
if ! command -v python3 &> /dev/null; then
    echo "错误: python3 未安装"
    exit 1
fi

# 检查依赖
echo "检查依赖..."
python3 -c "import akshare, lightgbm, pandas" 2>/dev/null || {
    echo "错误: 缺少依赖包"
    echo "请安装: pip install akshare lightgbm pandas pyarrow"
    exit 1
}

# 运行推理
echo ""
echo "开始推理..."
echo ""

cd "$(dirname "$0")"
python3 -m src.inference.daily_inference "$@"

echo ""
echo "========================================="
echo "  完成"
echo "========================================="
