"""
⚠️ DEPRECATED — 本脚本为 v2 交互式命令行工具，已被 video_watermark_app.py (v4.7 Web 交互版) 取代。
   保留仅供参考。请使用「视频去水印.bat」启动新版 Web 工具。

视频水印去除 - 交互式工具 (GPU加速)
双击「视频去水印.bat」启动本脚本
"""

import subprocess
import sys
import os
import time

def check_iopaint():
    """检查 IOPaint 服务是否运行，没运行就启动"""
    import urllib.request
    try:
        urllib.request.urlopen("http://127.0.0.1:8080", timeout=3)
        return True
    except:
        return False

def start_iopaint():
    """后台启动 IOPaint"""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    iopaint_exe = os.path.join(script_dir, "iopaint_env", "Scripts", "iopaint.exe")
    subprocess.Popen(
        [iopaint_exe, "start", "--model=lama", "--device=cuda", "--port=8080"],
        creationflags=subprocess.CREATE_NO_WINDOW
    )
    print("  正在启动 IOPaint 服务...", end="", flush=True)
    for _ in range(30):  # 最多等30秒
        time.sleep(2)
        print(".", end="", flush=True)
        if check_iopaint():
            print(" OK!")
            return True
    print(" 启动超时")
    return False

def print_banner():
    print()
    print("=" * 50)
    print("   视频水印去除工具 (RTX 4060 GPU)")
    print("=" * 50)
    print()

def main():
    print_banner()

    # ---- 1. 确保 IOPaint 在跑 ----
    print("[1/3] 检查 IOPaint 服务...")
    if not check_iopaint():
        print("  IOPaint 未启动，正在后台启动...")
        if not start_iopaint():
            print("  启动失败！请手动双击「启动IOPaint.bat」")
            input("\n按 Enter 退出...")
            return
    else:
        print("  IOPaint 服务已就绪")
    print()

    # ---- 2. 获取视频路径 ----
    print("[2/3] 视频文件")
    video = input("  请把视频文件拖到此处，然后回车: ").strip().strip('"')
    if not os.path.exists(video):
        print(f"  文件不存在: {video}")
        input("\n按 Enter 退出...")
        return
    print(f"  视频: {os.path.basename(video)}")
    print()

    # ---- 3. 水印位置 ----
    print("[3/3] 水印位置")
    print("  [1] 左上角")
    print("  [2] 右下角")
    print("  [3] 手输坐标 (x,y,w,h)")
    print("  [4] 遮罩图片")

    choice = input("  选择 [1-4]: ").strip()

    if choice == "1":
        w = input("  水印宽度 (默认180): ").strip() or "180"
        h = input("  水印高度 (默认60): ").strip() or "60"
        region = f"topleft:{w},{h}"
    elif choice == "2":
        w = input("  水印宽度 (默认200): ").strip() or "200"
        h = input("  水印高度 (默认80): ").strip() or "80"
        region = f"bottomright:{w},{h}"
    elif choice == "3":
        x = input("  X坐标: ").strip()
        y = input("  Y坐标: ").strip()
        w = input("  水印宽度: ").strip()
        h = input("  水印高度: ").strip()
        region = f"{x},{y},{w},{h}"
    elif choice == "4":
        mp = input("  遮罩图片路径: ").strip().strip('"')
        region = f"mask:{mp}"
    else:
        print("  无效选择")
        input("\n按 Enter 退出...")
        return

    print(f"  水印区域: {region}")
    print()

    # ---- 4. 模式 ----
    print("处理模式:")
    print("  [1] 测试 30 帧看效果 (推荐)")
    print("  [2] 全量处理")
    mode = input("  选择 [1-2]: ").strip()

    if mode == "1":
        extra = ["--start", "0", "--end", "30"]
        print("  模式: 测试前30帧")
    else:
        extra = []
        print("  模式: 全量处理")

    print()
    print("=" * 50)
    print("  处理中，请耐心等待...")
    print("=" * 50)
    print()

    # ---- 调核心脚本 ----
    script_dir = os.path.dirname(os.path.abspath(__file__))
    core_script = os.path.join(script_dir, "video_watermark_remove.py")
    python_exe = os.path.join(script_dir, "iopaint_env", "Scripts", "python.exe")

    cmd = [python_exe, "-u", core_script, video, region] + extra
    result = subprocess.run(cmd)

    print()
    if result.returncode == 0:
        stem, ext = os.path.splitext(video)
        output = f"{stem}_clean{ext or '.mp4'}"
        print(f"  输出文件: {output}")
    else:
        print("  处理出错，请检查上方错误信息")

    print()
    input("按 Enter 退出...")


if __name__ == "__main__":
    main()
