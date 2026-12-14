@echo off
cd /d "%~dp0"
python -m morimens_autofarm.launcher start %*
if errorlevel 1 pause
