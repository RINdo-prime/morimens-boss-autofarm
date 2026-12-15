@echo off
cd /d "%~dp0"
title 忘却前夜刷分身工具 - 一键安装 Python 依赖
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
echo 正在使用 %PY_CMD% 安装 numpy 与 pillow ...
%PY_CMD% -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo 默认源安装失败，尝试使用清华镜像源...
    %PY_CMD% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
)
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if "%EXIT_CODE%"=="0" (
    echo [完成] 依赖安装成功！现在可以双击「一键全自动刷分身.bat」开刷。
) else (
    echo [失败] 依赖安装失败 退出码=%EXIT_CODE%，请检查网络或 Python 环境。
)
echo 按任意键关闭此窗口...
pause >nul
