@echo off
cd /d "%~dp0"
title 忘却前夜 - 图形化模板校准向导
set "PY_CMD="
python -c "import sys" >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"
if not defined PY_CMD (
    py -3 -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    echo [错误] 未检测到可用的 Python 3 环境！
    echo 请前往 https://www.python.org/downloads/ 安装 Python 3.10+，
    echo 安装界面底部务必勾选 "Add python.exe to PATH"，安装后重启电脑重试。
    echo.
    echo 按任意键关闭此窗口...
    pause >nul
    exit /b 1
)
%PY_CMD% main.py --calibrate
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [异常退出] 校准向导退出码=%EXIT_CODE%，若提示缺少依赖请先运行「一键安装依赖.bat」。
    echo 按任意键关闭此窗口...
    pause >nul
)
