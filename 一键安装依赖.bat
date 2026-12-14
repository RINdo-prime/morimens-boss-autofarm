@echo off
cd /d "%~dp0"
title 忘却前夜刷分身工具 - 一键安装 Python 依赖
echo 正在安装 numpy 与 pillow ...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo 默认源安装失败，尝试使用清华镜像源...
    python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)
echo.
echo 安装流程结束。
pause
