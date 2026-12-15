@echo off
cd /d "%~dp0"
title 忘却前夜 - 群星阖眼 / 诸世垂临 后台不抢鼠标全自动刷分身
echo ============================================================
echo   忘却前夜 群星阖眼 / 诸世垂临 后台不抢鼠标全自动刷分身
echo   - 默认开启 PostMessageWithWindowPos 后台点击（不抢鼠标）
echo   - 游戏窗口可被其他软件遮挡，请勿最小化游戏窗口
echo   - 自动按 Boss 1 -^> 2 -^> 3 -^> 4 刷满至 0/50 后自动停止
echo   - 运行中随时按键盘 [F8] 立刻急停
echo ============================================================
echo.
python main.py --pid-file logs\autofarm.pid %*
echo.
pause
