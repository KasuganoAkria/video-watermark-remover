@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo.
echo =====================================
echo   视频水印去除工具 - 一键启动
echo   GPU加速 + Web交互界面
echo =====================================
echo.
echo   注意: 关闭此窗口将停止服务
echo =====================================
echo.

".\iopaint_env\Scripts\python.exe" "%~dp0video_watermark_app.py"
pause
