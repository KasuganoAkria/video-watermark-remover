@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo.
echo ╔══════════════════════════════════════════╗
echo ║     🎬 视频水印去除工具 (GPU 加速)       ║
echo ╚══════════════════════════════════════════╝
echo.

cd /d "D:\vibe_project\水印"

:: ── 1. 检查 IOPaint 服务 ──
echo [1/4] 检查 IOPaint 服务...
curl -s -o NUL http://127.0.0.1:8080 2>nul
if errorlevel 1 (
    echo   ⚠ IOPaint 未启动，正在启动...
    start "IOPaint" /MIN .\iopaint_env\Scripts\iopaint.exe start --model=lama --device=cuda --port=8080
    echo   等待服务就绪（约10秒）...
    timeout /t 10 /nobreak >nul
)
echo   ✅ IOPaint 服务就绪
echo.

:: ── 2. 选择视频文件 ──
echo [2/4] 请把视频文件拖到这个窗口，然后回车:
set /p VIDEO="   →> "
REM 去掉可能的引号
set VIDEO=!VIDEO:"=!
if not exist "!VIDEO!" (
    echo   ❌ 文件不存在: !VIDEO!
    pause
    exit /b 1
)
echo   ✅ 视频: !VIDEO!
echo.

:: ── 3. 水印位置 ──
echo [3/4] 水印在哪？
echo   1. 左上角
echo   2. 右下角
echo   3. 手动输入坐标 (x,y,w,h)
echo   4. 使用遮罩图片 (mask:图片.png)
echo.
set /p CHOICE="   选择 [1-4]: "

if "!CHOICE!"=="1" (
    set /p W="   水印宽度 (默认180): "
    if "!W!"=="" set W=180
    set /p H="   水印高度 (默认60): "
    if "!H!"=="" set H=60
    set REGION=topleft:!W!,!H!
)
if "!CHOICE!"=="2" (
    set /p W="   水印宽度 (默认200): "
    if "!W!"=="" set W=200
    set /p H="   水印高度 (默认80): "
    if "!H!"=="" set H=80
    set REGION=bottomright:!W!,!H!
)
if "!CHOICE!"=="3" (
    set /p X="   X坐标: "
    set /p Y="   Y坐标: "
    set /p W="   水印宽度: "
    set /p H="   水印高度: "
    set REGION=!X!,!Y!,!W!,!H!
)
if "!CHOICE!"=="4" (
    set /p MP="   遮罩图片路径: "
    set MP=!MP:"=!
    set REGION=mask:!MP!
)
echo   ✅ 水印区域: !REGION!
echo.

:: ── 4. 测试还是全量 ──
echo [4/4] 处理模式:
echo   1. 先测试几帧看效果 (推荐)
echo   2. 全量处理
echo.
set /p MODE="   选择 [1-2]: "

if "!MODE!"=="1" (
    set EXTRA=--start 0 --end 30
    echo   测试模式: 处理前30帧
) else (
    set EXTRA=
    echo   全量处理模式
)
echo.

echo ═══════════════════════════════════════════
echo   即将开始处理...
echo ═══════════════════════════════════════════
echo.

.\iopaint_env\Scripts\python.exe -u video_watermark_remove.py "!VIDEO!" "!REGION!" !EXTRA!

echo.
echo ═══════════════════════════════════════════
echo.
pause
