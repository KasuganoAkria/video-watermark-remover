@echo off
cd /d "%~dp0"
start "" "http://127.0.0.1:8765"
".\iopaint_env\Scripts\python.exe" "%~dp0video_watermark_app.py"
pause
