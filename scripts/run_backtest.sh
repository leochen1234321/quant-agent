#!/bin/bash
# 运行Stage 0 baseline回测

set -e

echo "========================================="
echo "  运行 Stage 0 Baseline 回测"
echo "========================================="

# 检查Qlib是否安装
python3 -c "import qlib; print(f'Qlib version: {qlib.__version__}')" 2>/dev/null || {
    echo "错误: Qlib未安装"
    echo "请先运行: bash scripts/init_env.sh"
    exit 1
}

# 检查数据
echo "检查数据..."
if [ ! -d "~/.qlib/qlib_data/cn_data/instruments" ]; then
    echo "错误: Qlib数据不存在"
    echo "请先运行: python scripts/get_data.py"
    exit 1
fi

# 运行回测
echo ""
echo "运行回测..."
echo "配置文件: configs/stage0_baseline.yaml"
echo ""

qrun configs/stage0_baseline.yaml

echo ""
echo "========================================="
echo "  回测完成"
echo "========================================="
echo "结果保存在: outputs/"
