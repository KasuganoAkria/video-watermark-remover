@echo off
chcp 65001 >nul
echo ========================================
echo   IOPaint 视频/图片水印去除工具
echo ========================================
echo.
echo 正在启动服务...
echo 服务地址: http://127.0.0.1:8080
echo 按 Ctrl+C 停止服务
echo.

cd /d "D:\vibe_project\水印"
call .\iopaint_env\Scripts\activate.bat
iopaint start --model=lama --device=cuda --port=8080 --inbrowser
pause
