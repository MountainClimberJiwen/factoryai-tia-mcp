@echo off
rem TiaBridge 启动器 —— 由 open_bridge.py 经 explorer 代理调用，或用户手动双击。
rem %~dp0 定位到本文件所在目录，整个包可随意移动。
cd /d "%~dp0"
if not exist TiaBridge.exe (
    echo [launch_bridge] TiaBridge.exe not found, building...
    call "%~dp0build_bridge.cmd" || exit /b 1
)
rem 桥目标工程：..\bridge_target.txt 第一行（可选）
set "TARGET="
set /p TARGET=<"%~dp0..\bridge_target.txt" 2>nul
if "%TARGET%"=="" (
    start "TiaBridge" /min "%~dp0TiaBridge.exe" >> "%~dp0tia_bridge_stdout.log" 2>&1
) else (
    start "TiaBridge" /min "%~dp0TiaBridge.exe" --target "%TARGET%" >> "%~dp0tia_bridge_stdout.log" 2>&1
)
