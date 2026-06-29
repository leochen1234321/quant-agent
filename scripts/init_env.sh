#!/bin/bash
# Stage 0 环境初始化脚本

set -e

echo "========================================="
echo "  Quant Agent - Stage 0 初始化"
echo "========================================="

# 1. 检查Python版本
echo ""
echo "[1/5] 检查Python版本..."
python_version=$(python3 --version 2>&1 | awk '{print $2}')
echo "当前Python版本: $python_version"

# 2. 创建虚拟环境（可选）
echo ""
echo "[2/5] 创建虚拟环境..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
    echo "虚拟环境创建成功"
else
    echo "虚拟环境已存在"
fi

# 3. 激活虚拟环境并安装依赖
echo ""
echo "[3/5] 安装依赖包..."
source venv/bin/activate || source venv/Scripts/activate 2>/dev/null

# 先安装pyqlib（可能需要一些时间）
echo "安装Qlib（这可能需要几分钟）..."
pip install pyqlib -i https://pypi.tuna.tsinghua.edu.cn/simple

# 安装其他依赖
echo "安装其他依赖..."
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 4. 初始化Qlib数据目录
echo ""
echo "[4/5] 初始化Qlib数据目录..."
mkdir -p ~/.qlib/qlib_data/cn_data
mkdir -p data/raw
mkdir -p data/qlib_data/cn_data
mkdir -p data/llm_factors

echo "数据目录创建完成"
echo "  - Qlib数据: ~/.qlib/qlib_data/cn_data"
echo "  - 原始数据: data/raw"
echo "  - LLM因子: data/llm_factors"

# 5. 下一步提示
echo ""
echo "[5/5] 初始化完成！"
echo ""
echo "========================================="
echo "  下一步操作："
echo "========================================="
echo ""
echo "1. 获取历史数据（选择一种方式）："
echo ""
echo "   方式A - 使用Qlib官方数据（推荐）："
echo "   python scripts/get_data.py"
echo ""
echo "   方式B - 从Akshare下载（更慢但最新）："
echo "   python src/data_pipeline/update_from_akshare.py"
echo "   python src/data_pipeline/dump_to_qlib_bin.py"
echo ""
echo "2. 运行数据完整性测试："
echo "   pytest tests/test_data_integrity.py -v"
echo ""
echo "3. 运行Stage 0 baseline："
echo "   qrun configs/stage0_baseline.yaml"
echo ""
echo "========================================="
