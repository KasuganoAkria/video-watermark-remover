"""
⚠️ DEPRECATED — 本脚本为 v2 命令行工具，已被 video_watermark_app.py (v4.7 Web 交互版) 取代。
   保留仅供参考。请使用「视频去水印.bat」启动新版 Web 工具。

视频水印去除工具 — 基于 IOPaint
================================
原理: 视频逐帧提取 → AI擦除水印区域 → 合成新视频

用法:
    python video_watermark_remove.py <视频路径> <水印区域> [选项]

水印区域格式 (4种方式):
    1. 矩形坐标:  x,y,w,h       例: 10,10,200,50
    2. 遮罩图片:  mask:图片.png  例: mask:mask.png  (白色=水印区域)
    3. 左上角:    topleft:w,h    例: topleft:200,50
    4. 右下角:    bottomright:w,h 例: bottomright:200,50

示例:
    python video_watermark_remove.py input.mp4 10,10,200,50
    python video_watermark_remove.py input.mp4 mask:watermark_mask.png
    python video_watermark_remove.py video.mp4 topleft:180,60 --quality high
"""

import argparse
import sys
import os
import subprocess
import tempfile
import shutil
import base64
from pathlib import Path

import cv2
import numpy as np
import requests

# ── 配置 ──────────────────────────────────────────────
IOPAINT_API = "http://127.0.0.1:8080"
MAX_FRAME_DIM = 1920          # 处理时最大分辨率（长边），超出会自动缩放
FRAMES_DIR = None              # 临时帧目录（脚本退出时自动清理）


def log(msg):
    """简单打印"""
    print(f"  {msg}")


def create_mask_from_rect(width, height, x, y, w, h):
    """根据矩形坐标创建遮罩 (白色=水印区域)"""
    mask = np.zeros((height, width), dtype=np.uint8)
    mask[y:y+h, x:x+w] = 255
    return mask

def create_mask_from_topleft(width, height, mask_w, mask_h):
    """左上角水印"""
    return create_mask_from_rect(width, height, 0, 0, mask_w, mask_h)

def create_mask_from_bottomright(width, height, mask_w, mask_h):
    """右下角水印"""
    return create_mask_from_rect(width, height, width-mask_w, height-mask_h, mask_w, mask_h)


def call_iopaint_api(frame_bgr, mask):
    """调用 IOPaint API 擦除一帧 (POST /api/v1/inpaint, JSON base64)"""
    # frame: BGR -> JPEG bytes -> base64
    _, img_encoded = cv2.imencode(".png", frame_bgr)
    img_b64 = base64.b64encode(img_encoded).decode("utf-8")

    # mask: grayscale -> PNG bytes -> base64
    _, mask_encoded = cv2.imencode(".png", mask)
    mask_b64 = base64.b64encode(mask_encoded).decode("utf-8")

    payload = {
        "image": img_b64,
        "mask": mask_b64,
    }

    try:
        resp = requests.post(
            f"{IOPAINT_API}/api/v1/inpaint",
            json=payload,
            timeout=300,
        )
        if resp.status_code == 200:
            # 返回的是图片二进制
            result = cv2.imdecode(np.frombuffer(resp.content, np.uint8), cv2.IMREAD_COLOR)
            return result  # BGR
        else:
            log(f"API返回错误: {resp.status_code} — {resp.text[:200]}")
            return None
    except Exception as e:
        log(f"API请求失败: {e}")
        return None


def process_video(input_video, output_video, mask_generator, start_frame=0, end_frame=None):
    """
    主处理流程:
        1. 读取视频基本信息
        2. 逐帧提取 → 调用IOPaint → 写入临时帧
        3. 用FFmpeg合成输出视频（保留原音频）
    """
    cap = cv2.VideoCapture(input_video)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    if end_frame is None:
        end_frame = total_frames

    print(f"\n📹 视频信息:")
    print(f"   分辨率: {width}x{height}")
    print(f"   帧率:   {fps:.2f} fps")
    print(f"   总帧数: {total_frames}")
    print(f"   处理范围: 第{start_frame}帧 → 第{end_frame}帧 ({end_frame-start_frame}帧)")
    print(f"   预估时间: {_estimate_time(end_frame-start_frame)}\n")

    # 生成遮罩（基于第一帧尺寸）
    mask = mask_generator(width, height)

    # 创建临时目录存放处理后的帧
    global FRAMES_DIR
    FRAMES_DIR = tempfile.mkdtemp(prefix="iopaint_frames_")

    # 跳帧到起始位置
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    current_frame = start_frame
    success_count = 0
    fail_count = 0

    print(f"🔄 开始逐帧处理...\n")

    while current_frame < end_frame:
        ret, frame = cap.read()
        if not ret:
            break

        # 处理这一帧
        processed = call_iopaint_api(frame, mask)

        if processed is not None:
            # 写回时的颜色转换已在 call 中处理
            output_path = os.path.join(FRAMES_DIR, f"frame_{current_frame:08d}.png")
            cv2.imwrite(output_path, processed)
            success_count += 1
        else:
            fail_count += 1
            # 失败时保留原帧
            output_path = os.path.join(FRAMES_DIR, f"frame_{current_frame:08d}.png")
            cv2.imwrite(output_path, frame)

        current_frame += 1

        # 进度显示
        if current_frame % 10 == 0 or current_frame == end_frame:
            pct = (current_frame - start_frame) / (end_frame - start_frame) * 100
            bar = "█" * int(pct // 5) + "░" * (20 - int(pct // 5))
            print(f"\r  [{bar}] {pct:.0f}%  |  帧 {current_frame}/{end_frame}  "
                  f"|  ✅ {success_count}  |  ❌ {fail_count}", end="")

    cap.release()
    print("\n")

    if success_count == 0:
        print("❌ 没有成功处理任何帧，退出。")
        return False

    # ── 合成视频 ────────────────────────────────────
    print("🎬 正在合成输出视频（保留原始音频）...")
    return _compose_video(input_video, output_video, fps, width, height, start_frame, end_frame)


def _compose_video(input_video, output_video, fps, width, height, start_frame, end_frame):
    """用 FFmpeg 合成视频 + 保留音频"""
    frames_pattern = os.path.join(FRAMES_DIR, "frame_%08d.png")
    audio_temp = os.path.join(FRAMES_DIR, "audio_temp.aac")
    frame_count = end_frame - start_frame

    # 提取原始音频
    subprocess.run([
        "ffmpeg", "-y", "-i", input_video,
        "-ss", str(start_frame / fps),
        "-t", str(frame_count / fps),
        "-vn", "-acodec", "aac", audio_temp
    ], capture_output=True)

    has_audio = os.path.exists(audio_temp) and os.path.getsize(audio_temp) > 100

    # 合成视频 (所有 -i 在前，输出选项在后)
    cmd_video = [
        "ffmpeg", "-y",
        "-framerate", str(fps),
        "-start_number", str(start_frame),
        "-i", frames_pattern,
    ]

    if has_audio:
        cmd_video += ["-i", audio_temp]
        # 计算音频时长
        audio_duration = frame_count / fps
        cmd_video += ["-t", str(audio_duration)]

    # 输出选项
    cmd_video += [
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "18",
        "-preset", "medium",
        "-frames:v", str(frame_count),
    ]

    if has_audio:
        cmd_video += ["-c:a", "aac", "-shortest"]
    else:
        cmd_video += ["-an"]

    cmd_video.append(output_video)

    result = subprocess.run(cmd_video, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        print(f"❌ FFmpeg合成失败:\n{result.stderr[-600:]}")
        return False

    output_size = os.path.getsize(output_video) / (1024 * 1024)
    print(f"✅ 处理完成！输出文件: {output_video} ({output_size:.1f} MB)")
    return True


def _estimate_time(frame_count):
    """粗略估算处理时间"""
    sec = frame_count * 3  # CPU 模式约3秒/帧 (含IO)
    if sec < 60:
        return f"约 {sec:.0f} 秒"
    elif sec < 3600:
        return f"约 {sec/60:.0f} 分 {sec%60:.0f} 秒"
    else:
        return f"约 {sec/3600:.0f} 小时"


def parse_region(region_str):
    """解析水印区域参数 → 返回 mask_generator 函数"""
    region_str = region_str.strip()

    # 格式1: mask:图片.png (遮罩图片)
    if region_str.startswith("mask:"):
        mask_path = region_str[5:]
        if not os.path.exists(mask_path):
            print(f"❌ 遮罩图片不存在: {mask_path}")
            sys.exit(1)
        mask_img = cv2.imread(mask_path, cv2.IMREAD_GRAYSCALE)
        if mask_img is None:
            print(f"❌ 无法读取遮罩图片: {mask_path}")
            sys.exit(1)
        def gen(width, height):
            if mask_img.shape[:2] != (height, width):
                return cv2.resize(mask_img, (width, height))
            return mask_img.copy()
        return gen

    # 格式2: topleft:w,h
    if region_str.startswith("topleft:"):
        parts = region_str[8:].split(",")
        w, h = int(parts[0]), int(parts[1])
        def gen(width, height):
            return create_mask_from_topleft(width, height, w, h)
        return gen

    # 格式3: bottomright:w,h
    if region_str.startswith("bottomright:"):
        parts = region_str[12:].split(",")
        w, h = int(parts[0]), int(parts[1])
        def gen(width, height):
            return create_mask_from_bottomright(width, height, w, h)
        return gen

    # 格式4: x,y,w,h (矩形坐标)
    parts = region_str.split(",")
    if len(parts) == 4:
        x, y, w, h = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
        def gen(width, height):
            return create_mask_from_rect(width, height, x, y, w, h)
        return gen

    print(f"❌ 无法解析水印区域: {region_str}")
    print("   支持格式: x,y,w,h  |  topleft:w,h  |  bottomright:w,h  |  mask:图片.png")
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="视频水印去除工具 — 基于 IOPaint (命令行版)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
    python video_watermark_remove.py input.mp4 10,10,200,50
    python video_watermark_remove.py input.mp4 mask:watermark.png
    python video_watermark_remove.py video.mp4 topleft:180,60 -o output.mp4
    python video_watermark_remove.py video.mp4 10,10,200,50 --start 100 --end 200
        """
    )
    parser.add_argument("video", help="输入视频文件路径")
    parser.add_argument("region", help="水印区域: x,y,w,h | mask:图.png | topleft:w,h | bottomright:w,h")
    parser.add_argument("-o", "--output", default=None, help="输出视频路径 (默认: 原文件名_clean.mp4)")
    parser.add_argument("--start", type=int, default=0, help="起始帧序号 (从0开始)")
    parser.add_argument("--end", type=int, default=None, help="结束帧序号 (不指定=到结尾)")
    parser.add_argument("--api", default="http://127.0.0.1:8080", help="IOPaint API地址 (默认: http://127.0.0.1:8080)")

    args = parser.parse_args()

    global IOPAINT_API
    IOPAINT_API = args.api

    # 检查输入文件
    if not os.path.exists(args.video):
        print(f"❌ 视频文件不存在: {args.video}")
        sys.exit(1)

    # 输出文件名
    if args.output is None:
        stem = Path(args.video).stem
        ext = Path(args.video).suffix or ".mp4"
        args.output = f"{stem}_clean{ext}"

    # 检查 IOPaint 服务是否在运行
    try:
        resp = requests.get(f"{IOPAINT_API}/", timeout=3)
    except Exception:
        print(f"❌ 无法连接 IOPaint 服务: {IOPAINT_API}")
        print("   请先启动 IOPaint: iopaint start --model=lama --device=cpu --port=8080")
        print("   或双击 启动IOPaint.bat")
        sys.exit(1)

    print(f"\n🔗 IOPaint 服务已连接: {IOPAINT_API}")

    # 解析水印区域
    mask_generator = parse_region(args.region)

    # 开始处理
    try:
        ok = process_video(args.video, args.output, mask_generator, args.start, args.end)
        if not ok:
            sys.exit(1)
    finally:
        # 清理临时帧
        if FRAMES_DIR and os.path.exists(FRAMES_DIR):
            shutil.rmtree(FRAMES_DIR, ignore_errors=True)
            log("临时文件已清理")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        # 双击运行时的友好提示
        print("\n" + "=" * 50)
        print("  ⚠ 这是命令行工具，请用「视频去水印.bat」启动")
        print("=" * 50)
        print("\n  用法: python video_watermark_remove.py <视频> <水印区域>")
        print("\n  示例:")
        print("    python video_watermark_remove.py input.mp4 10,10,200,50")
        print("    python video_watermark_remove.py input.mp4 topleft:180,60")
        print("    python video_watermark_remove.py input.mp4 mask:watermark.png")
        print("\n  或直接双击「视频去水印.bat」按提示操作")
        print()
        input("按 Enter 键退出...")
        sys.exit(0)
    main()
