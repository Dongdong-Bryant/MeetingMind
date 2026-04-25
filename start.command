#!/bin/bash
# MeetingMind 启动脚本（macOS 双击运行）

cd "$(dirname "$0")"
echo "正在启动 MeetingMind…"

# 安装依赖（如果需要）
if ! python3 -c "import flask" 2>/dev/null; then
    echo "安装依赖…"
    pip3 install -r requirements.txt --quiet
fi

# 启动
exec python3 meetingmind.py
