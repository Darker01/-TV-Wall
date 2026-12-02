@echo off
title 电视墙自动启动脚本
chcp 936 >nul 2>&1

:: ============================================================
:: 首次使用：把下面的 <服务器IP> 改成运行 main.py 的那台电脑地址
:: 例如：set "SERVER_URL=http://192.168.1.10:8000"
:: ============================================================
set "SERVER_URL=http://<服务器IP>:8000"

if "%SERVER_URL%"=="http://<服务器IP>:8000" (
    echo.
    echo [提示] 还没有配置服务器地址。
    echo 请右键本文件选择“编辑”，把 SERVER_URL 里的 ^<服务器IP^> 改成实际地址后保存。
    echo.
    pause
    exit /b 1
)

:: 清理旧的 Chrome 进程，确保启动参数生效
echo 正在清理旧进程...
taskkill /F /IM chrome.exe /T >nul 2>&1

:: --autoplay-policy：允许带声音自动播放
:: --start-fullscreen：全屏启动
:: --user-data-dir：独立配置目录，避免干扰日常浏览器
echo 正在启动播放端...
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" ^
--autoplay-policy=no-user-gesture-required ^
--start-fullscreen ^
--user-data-dir="C:\ChromePlayerProfile" ^
"%SERVER_URL%/player"

echo 启动成功！
exit
