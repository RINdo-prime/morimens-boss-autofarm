@echo off
cd /d "%~dp0"
title 忘却前夜 - 停止后台刷分身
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
%PY_CMD% -m morimens_autofarm.launcher stop
echo.
echo 按任意键关闭此窗口...
pause >nul
