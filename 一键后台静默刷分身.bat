@echo off
cd /d "%~dp0"
title 忘却前夜 - 启动无黑框后台静默刷分身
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
%PY_CMD% -m morimens_autofarm.launcher start %*
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if "%EXIT_CODE%"=="0" (
    echo [已就绪] 后台挂机进程正在运行中！
    echo 按任意键可关闭本提示窗口（关闭此窗口不会停止后台挂机）。
    echo 如需停止挂机，随时按键盘 [F8] 或双击「一键停止刷分身.bat」。
) else (
    echo [启动失败] 请查看上方报错信息或 logs\background_startup.log。
    echo 若提示缺少 numpy 或 PIL，请先双击运行「一键安装依赖.bat」。
    echo 按任意键关闭此窗口...
)
pause >nul
