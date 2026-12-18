@echo off
cd /d "%~dp0"
title 忘却前夜 - 群星阖眼 / 诸世垂临 后台不抢鼠标全自动刷分身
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
echo ============================================================
echo   忘却前夜 群星阖眼 / 诸世垂临 后台不抢鼠标全自动刷分身
echo   - 默认开启 PostMessageWithWindowPos 后台点击（不抢鼠标）
echo   - 游戏窗口可被其他软件遮挡，请勿最小化游戏窗口
echo   - 自动按 Boss 1 -^> 2 -^> 3 -^> 4 刷满至 0/50 后自动停止
echo   - 运行中随时按键盘 [F8] 立刻急停
echo ============================================================
echo.
%PY_CMD% main.py --pid-file logs\autofarm.pid %*
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if "%EXIT_CODE%"=="0" (
    echo [已结束] 脚本已正常退出，按任意键关闭此窗口...
) else if "%EXIT_CODE%"=="4" (
    echo [已暂停] 请按照上方提示处理，或查看 logs 目录下的最新日志。
    echo 按任意键关闭此窗口...
) else (
    echo [异常退出] 脚本退出码=%EXIT_CODE%，请查看上方提示或 logs\ 下最新日志。
    echo 若提示缺少 numpy 或 PIL，请先双击运行「一键安装依赖.bat」。
    echo 按任意键关闭此窗口...
)
pause >nul
