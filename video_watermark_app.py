"""
视频水印去除 — 交互式 Web 工具 (v4.7)
=====前后端分离 + 中文界面 + 时间轴拖动 + GPU加速 + 多次编辑 + 累积遮罩=====
双击 视频去水印.bat 启动
"""

import io, os, sys, json, base64, subprocess, logging
import tempfile, shutil, uuid, asyncio, threading, time
from pathlib import Path

import cv2, numpy as np, requests
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
import uvicorn

IOPAINT_API = "http://127.0.0.1:8080"
PORT = 8765
SCRIPT_DIR = Path(__file__).parent.absolute()
UPLOAD_DIR = SCRIPT_DIR / ".uploads"
OUTPUT_DIR = SCRIPT_DIR / "output"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

# ── 日志 ──
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s', datefmt='%H:%M:%S')
log = logging.getLogger("vwr")

def imwrite_safe(path, img, params=None):
    ext = os.path.splitext(str(path))[1]
    ok, buf = cv2.imencode(ext, img, params or [])
    if ok:
        Path(path).write_bytes(buf.tobytes())
    return ok

# ── v4.5: 帧缓存层（加速播放时重复读取同一帧）──
frame_cache: dict = {}   # {filename: {frame_num: bytes}}

# ── v4.5: 线程安全锁 ──
gpu_lock = threading.Lock()       # GPU 互斥锁：同一时间仅一个任务使用 GPU
state_lock = threading.Lock()     # 编辑状态锁：保护 frame_overrides / session_edits
jobs_lock = threading.Lock()      # 任务状态锁：保护 apply_jobs / export_jobs

video_cache = {}

# ==== v4: 多次编辑状态 ====
PROCESSED_DIR = SCRIPT_DIR / "processed_frames"
PROCESSED_DIR.mkdir(exist_ok=True)
# frame_overrides[filename][frame_num] = [(edit_id, png_path), ...]  堆栈，最新编辑在最后
frame_overrides: dict = {}
# session_edits[filename] = [{id, start_frame, end_frame, start_time, end_time, timestamp, frame_count}]
session_edits: dict = {}
# v4.5: 存储每个编辑的遮罩图像，用于累积遮罩计算
edit_masks: dict = {}       # {edit_id: numpy_mask_array}
# 按 job_id 隔离的进度跟踪
apply_jobs: dict = {}
export_jobs: dict = {}

def _init_session(filename):
    """确保编辑会话存在"""
    with state_lock:
        if filename not in frame_overrides:
            frame_overrides[filename] = {}
        if filename not in session_edits:
            session_edits[filename] = []
    store_dir = PROCESSED_DIR / Path(filename).stem
    store_dir.mkdir(exist_ok=True)
    return store_dir

app = FastAPI(title="Video Watermark Remover")

# ==== 静态文件挂载（前端 CSS/JS） ====
app.mount("/static", StaticFiles(directory=str(SCRIPT_DIR / "static")), name="static")

# ==================== 前端 HTML（模板文件） ====================
# HTML 已拆分到 templates/index.html + static/css/style.css + static/js/app.js

# ==================== v4.2 API 接口 ====================

# ── 上传大小限制中间件 ──
@app.middleware("http")
async def limit_upload_size(request: Request, call_next):
    if request.method == "POST" and request.url.path == "/api/upload":
        cl = request.headers.get("content-length")
        if cl and int(cl) > 2 * 1024 * 1024 * 1024:  # 2 GB
            return JSONResponse({"error": "文件过大，最大支持 2 GB"}, status_code=413)
    return await call_next(request)

@app.get("/", response_class=HTMLResponse)
async def index():
    return (SCRIPT_DIR / "templates" / "index.html").read_text(encoding="utf-8")

# ── 公共 helper ──
def _decode_mask(mask_b64: str, target_width: int, target_height: int):
    """解码前端 base64 遮罩 → 灰度 numpy array"""
    mask_b64_data = mask_b64.split(",", 1)[-1]
    mask_bytes = base64.b64decode(mask_b64_data)
    mask_arr = np.frombuffer(mask_bytes, np.uint8)
    mask_img = cv2.imdecode(mask_arr, cv2.IMREAD_GRAYSCALE)
    if mask_img is None:
        return None
    if mask_img.shape[:2] != (target_height, target_width):
        mask_img = cv2.resize(mask_img, (target_width, target_height))
    _, mask_img = cv2.threshold(mask_img, 32, 255, cv2.THRESH_BINARY)
    return mask_img

def _update_job_msg(job_store: dict, job_id: str, pct: int, current: int, total: int, ok_count: int, fail_count: int):
    """统一更新 job 进度消息并通知 SSE"""
    job_store[job_id]["progress"] = pct
    job_store[job_id]["msg"] = json.dumps({
        "current": current, "total": total, "pct": pct, "ok": ok_count, "fail": fail_count
    })
    event = job_store[job_id].get("_event")
    if event:
        event.set()

def _run_ffmpeg(cmd: list, description: str = "FFmpeg") -> bool:
    """运行 FFmpeg 命令，检查返回值并记录 stderr"""
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log.error("%s 失败 (rc=%d): %s", description, result.returncode, result.stderr[-500:])
        return False
    return True

@app.post("/api/upload")
async def upload_video(video: UploadFile = File(...)):
    try:
        filename = f"{uuid.uuid4().hex}_{video.filename}"
        filepath = UPLOAD_DIR / filename
        content = await video.read()
        filepath.write_bytes(content)

        cap = cv2.VideoCapture(str(filepath))
        if not cap.isOpened():
            return JSONResponse({"error": "无法打开视频文件"}, status_code=400)

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = frames / fps
        cap.release()

        cap = cv2.VideoCapture(str(filepath))
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return JSONResponse({"error": "无法读取视频帧"}, status_code=400)

        frame_path = UPLOAD_DIR / f"{filename}_frame.jpg"
        imwrite_safe(str(frame_path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

        video_cache[filename] = {
            "path": str(filepath), "width": width, "height": height,
            "fps": fps, "frames": frames, "duration": duration
        }
        frame_cache[filename] = {}  # 初始化帧缓存

        return {
            "filename": filename,
            "width": width, "height": height,
            "fps": round(fps, 2), "frames": frames,
            "duration": round(duration, 2),
            "frame_url": f"/api/seek/{filename}/0"
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/seek/{filename}/{seconds}")
async def seek_frame(filename: str, seconds: float):
    """获取视频指定时间的帧图片（v4: 优先覆盖帧; v4.2: +帧缓存层）"""
    if filename not in video_cache:
        return JSONResponse({"error": "视频未找到，请重新上传"}, status_code=404)

    info = video_cache[filename]
    frame_num = int(seconds * info["fps"])

    # v4: 优先返回已处理覆盖帧
    with state_lock:
        overrides = frame_overrides.get(filename, {})
        if frame_num in overrides and len(overrides[frame_num]) > 0:
            png_path = overrides[frame_num][-1][1]
            if os.path.exists(png_path):
                return Response(Path(png_path).read_bytes(), media_type="image/png")
            else:
                overrides[frame_num].pop()
                if not overrides[frame_num]:
                    del overrides[frame_num]

    # v4.2: 帧缓存层（避免播放时重复解码）
    cache = frame_cache.get(filename, {})
    if frame_num in cache:
        return Response(cache[frame_num], media_type="image/jpeg")

    # 回退：读原始视频
    cap = cv2.VideoCapture(info["path"])
    if not cap.isOpened():
        return JSONResponse({"error": "无法打开视频"}, status_code=500)

    cap.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
    ret, frame = cap.read()
    cap.release()

    if not ret:
        cap = cv2.VideoCapture(info["path"])
        cap.set(cv2.CAP_PROP_POS_MSEC, 0)
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return JSONResponse({"error": "无法读取帧"}, status_code=500)

    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    data = buf.tobytes()

    # 写入缓存（超限时淘汰前半部分）
    if len(cache) >= 300:
        keys = list(cache.keys())
        for k in keys[:len(keys) // 2]:
            del cache[k]
    cache[frame_num] = data

    return Response(data, media_type="image/jpeg")

@app.post("/api/apply")
async def apply_edit(request: Request):
    """处理片段并存储到 processed_frames，不导出"""
    if not gpu_lock.acquire(blocking=False):
        return JSONResponse({"error": "已有处理任务进行中，请等待完成"}, status_code=409)

    try:
        body = await request.json()
        filename = body["filename"]
        mask_b64 = body["mask"]
        start_frame = body.get("start_frame", 0)
        end_frame = body.get("end_frame", None)

        if filename not in video_cache:
            return JSONResponse({"error": "视频未找到，请重新上传"}, status_code=400)

        info = video_cache[filename]
        width, height = info["width"], info["height"]
        fps = info["fps"]
        if end_frame is None:
            end_frame = info["frames"]

        mask_img = _decode_mask(mask_b64, width, height)
        if mask_img is None:
            return JSONResponse({"error": "遮罩解码失败"}, status_code=400)

        store_dir = _init_session(filename)
        edit_id = uuid.uuid4().hex[:12]
        job_id = uuid.uuid4().hex[:12]

        # v4.5: 保存遮罩图像供后续累积计算
        mask_path = str(store_dir / f"mask_{edit_id}.npy")
        np.save(mask_path, mask_img)
        edit_masks[edit_id] = mask_img  # 内存中缓存

        entry = {
            "id": edit_id, "start_frame": start_frame, "end_frame": end_frame,
            "start_time": round(start_frame / fps, 2), "end_time": round(end_frame / fps, 2),
            "timestamp": time.strftime("%H:%M:%S"), "frame_count": end_frame - start_frame,
            "mask_path": mask_path
        }
        with state_lock:
            session_edits[filename].append(entry)

        event = threading.Event()
        with jobs_lock:
            apply_jobs[job_id] = {
                "running": True, "progress": 0,
                "total": end_frame - start_frame,
                "msg": json.dumps({"current": 0, "total": end_frame - start_frame, "pct": 0, "ok": 0, "fail": 0}),
                "filename": filename, "edit_id": edit_id,
                "_event": event
            }

        def bg():
            try:
                _apply_frames(info["path"], mask_img, fps, start_frame, end_frame,
                              filename, edit_id, store_dir, job_id)
            finally:
                gpu_lock.release()

        threading.Thread(target=bg, daemon=True).start()

        return {
            "edit_id": edit_id, "job_id": job_id,
            "start_frame": start_frame, "end_frame": end_frame,
            "start_time": entry["start_time"], "end_time": entry["end_time"],
            "frame_count": end_frame - start_frame
        }
    except Exception as e:
        gpu_lock.release()
        log.exception("apply 失败")
        return JSONResponse({"error": str(e)}, status_code=500)

@app.post("/api/export")
async def export_video(request: Request):
    """合成最终视频：合并所有编辑 + 原帧"""
    try:
        body = await request.json()
        filename = body["filename"]
        if filename not in video_cache:
            return JSONResponse({"error": "视频未找到"}, status_code=400)
        info = video_cache[filename]
        output_file = f"{Path(filename).stem}_clean.mp4"
        output_video = str(OUTPUT_DIR / output_file)
        job_id = uuid.uuid4().hex[:12]
        total = info["frames"]

        event = threading.Event()
        with jobs_lock:
            export_jobs[job_id] = {
                "running": True, "progress": 0, "total": total,
                "msg": json.dumps({"current": 0, "total": total, "pct": 0, "ok": 0, "fail": 0}),
                "filename": filename, "_event": event
            }

        def bg():
            _compose_export(info["path"], output_video, filename,
                            info["width"], info["height"], info["fps"], total, job_id)
        threading.Thread(target=bg, daemon=True).start()
        return {"job_id": job_id, "output": output_file}
    except Exception as e:
        log.exception("export 失败")
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/edits/{filename}")
async def list_edits(filename: str):
    with state_lock:
        edits = list(session_edits.get(filename, []))
    return {"edits": edits, "count": len(edits)}

@app.post("/api/undo/{filename}/{edit_id}")
async def undo_edit(filename: str, edit_id: str):
    with state_lock:
        if filename not in session_edits:
            return JSONResponse({"error": "没有编辑记录"}, status_code=404)
        target = None
        for e in session_edits[filename]:
            if e["id"] == edit_id:
                target = e
                break
        if target is None:
            return JSONResponse({"error": "编辑未找到"}, status_code=404)
        session_edits[filename].remove(target)

    # v4.5: 清理遮罩存储
    edit_masks.pop(edit_id, None)
    mask_file = target.get("mask_path", "")
    if mask_file and os.path.exists(mask_file):
        os.unlink(mask_file)

    # 清除该编辑产生的所有帧文件 + 缓存
    store_dir = PROCESSED_DIR / Path(filename).stem
    for fn in range(target["start_frame"], target["end_frame"]):
        p = store_dir / f"frame_{fn:08d}.png"
        if p.exists():
            p.unlink()
        frame_cache.get(filename, {}).pop(fn, None)

    # v4.5: 清除受影响帧的所有 overrides（包括其他编辑的，因为它们基于旧累积遮罩）
    with state_lock:
        overrides = frame_overrides.get(filename, {})
        for fn in range(target["start_frame"], target["end_frame"]):
            overrides.pop(fn, None)

    # v4.5: 重新计算受影响帧范围内仍存在的编辑
    with state_lock:
        remaining = [e for e in session_edits.get(filename, [])
                     if e["end_frame"] > target["start_frame"] and e["start_frame"] < target["end_frame"]]

    if remaining and filename in video_cache:
        info = video_cache[filename]
        def bg_recompute():
            _recompute_range(filename, info["path"], target["start_frame"],
                             target["end_frame"], remaining, store_dir)
        threading.Thread(target=bg_recompute, daemon=True).start()

    return {"success": True, "remaining": session_edits.get(filename, []),
            "recomputing": len(remaining) > 0}

@app.post("/api/reset/{filename}")
async def reset_session(filename: str):
    with state_lock:
        # v4.5: 清理该视频的所有遮罩记录
        edits = session_edits.pop(filename, None) or []
        for e in edits:
            edit_masks.pop(e.get("id"), None)
        frame_overrides.pop(filename, None)
    frame_cache.pop(filename, None)
    d = PROCESSED_DIR / Path(filename).stem
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    return {"success": True}

@app.get("/api/progress/{job_type}/{job_id}")
async def stream_progress_v4(job_type: str, job_id: str):
    store = apply_jobs if job_type == "apply" else export_jobs
    if job_id not in store:
        return JSONResponse({"error": "任务未找到"}, status_code=404)

    async def gen():
        job = store[job_id]
        event = job.get("_event")
        last_msg = None
        loop = asyncio.get_event_loop()
        while True:
            # 优先等待事件通知（线程安全地等待 threading.Event）
            if event:
                await loop.run_in_executor(None, event.wait, 15)
                event.clear()
            else:
                await asyncio.sleep(0.3)

            current_msg = job["msg"]
            if current_msg != last_msg:
                last_msg = current_msg
                yield f"data: {current_msg}\n\n"

            if job["progress"] >= 100:
                break
            if not job.get("running"):
                break
            if not event:
                await asyncio.sleep(0.3)
    return StreamingResponse(gen(), media_type="text/event-stream")

# ==================== 内部函数 ====================

def _recompute_range(filename, input_video, range_start, range_end, edits, store_dir):
    """v4.5: 撤销后重新计算受影响帧的累积遮罩 + LaMa。"""
    # 等待 GPU 锁（与 _apply_frames 互斥，防止并发打 GPU）
    gpu_lock.acquire()
    try:
        cap = cv2.VideoCapture(input_video)
        ok = 0; fail = 0
        cap.set(cv2.CAP_PROP_POS_FRAMES, range_start)
        for i in range(range_end - range_start):
            ret, frame = cap.read()
            if not ret: break
            fn = range_start + i
            orig = frame

            cum_mask = None
            for e in edits:
                if e["start_frame"] <= fn < e["end_frame"]:
                    m = edit_masks.get(e["id"])
                    if m is None and "mask_path" in e and os.path.exists(e["mask_path"]):
                        m = np.load(e["mask_path"])
                        edit_masks[e["id"]] = m
                    if m is not None:
                        cum_mask = m.copy() if cum_mask is None else cv2.bitwise_or(cum_mask, m)

            if cum_mask is None:
                continue

            result = call_inpaint(orig, cum_mask)
            out_path = str(store_dir / f"frame_{fn:08d}.png")
            if result is not None:
                m3 = cv2.cvtColor(cum_mask, cv2.COLOR_GRAY2BGR).astype(np.float32) / 255.0
                blended = (result.astype(np.float32) * m3
                           + orig.astype(np.float32) * (1.0 - m3)).astype(np.uint8)
                imwrite_safe(out_path, blended); ok += 1
            else:
                imwrite_safe(out_path, orig); fail += 1

            with state_lock:
                if fn not in frame_overrides[filename]:
                    frame_overrides[filename][fn] = []
                for e in edits:
                    if e["start_frame"] <= fn < e["end_frame"]:
                        frame_overrides[filename][fn].append((e["id"], out_path))
            frame_cache.get(filename, {}).pop(fn, None)
        cap.release()
    finally:
        gpu_lock.release()

def call_inpaint(frame_bgr, mask):
    """调用 IOPaint LaMa 模型进行图像修复"""
    try:
        _, ib = cv2.imencode(".png", frame_bgr)
        _, mb = cv2.imencode(".png", mask)
        payload = {
            "image": base64.b64encode(ib).decode(),
            "mask": base64.b64encode(mb).decode()
        }
        resp = requests.post(f"{IOPAINT_API}/api/v1/inpaint", json=payload, timeout=300)
        if resp.status_code == 200:
            result = cv2.imdecode(np.frombuffer(resp.content, np.uint8), cv2.IMREAD_COLOR)
            if result is not None:
                return result
            log.error("无法解码 IOPaint 返回图像")
        else:
            log.error("IOPaint API 返回 %d: %s", resp.status_code, resp.text[:200])
    except Exception as e:
        log.error("IOPaint API 调用失败: %s", e)
    return None

def _apply_frames(input_video, mask_img, fps, start_frame, end_frame,
                  filename, edit_id, store_dir, job_id):
    """处理帧 — v4.5 累积遮罩方案

    核心思路：每个编辑的遮罩被持久化存储（.npy文件）。处理新编辑时，
    对每帧计算「累积遮罩 = 当前遮罩 ∪ 所有历史编辑的遮罩」，
    在**原始视频帧**上对累积遮罩运行 LaMa。

    这从根本上杜绝水印复现问题，因为：
    1. 每次都从原始帧开始（无二次生成偏差）
    2. 累积遮罩一次覆盖所有水印区域（不会留下碎片被 LaMa 用作上下文）
    3. 不使用不可靠的 diff-based 检测（无阈值问题）
    """
    cap = cv2.VideoCapture(input_video)
    total = end_frame - start_frame
    ok = 0; fail = 0
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    # ── 预收集所有与本编辑范围重叠的历史编辑（按帧范围+遮罩） ──
    prev_edits = []
    with state_lock:
        for e in session_edits.get(filename, []):
            if e["id"] != edit_id and e["end_frame"] > start_frame and e["start_frame"] < end_frame:
                m = edit_masks.get(e["id"])
                if m is None and "mask_path" in e and os.path.exists(e["mask_path"]):
                    m = np.load(e["mask_path"])
                    edit_masks[e["id"]] = m
                if m is not None:
                    prev_edits.append({"s": e["start_frame"], "e": e["end_frame"], "mask": m})

    for i in range(total):
        ret, frame = cap.read()
        if not ret: break
        fn = start_frame + i
        orig = frame  # 始终使用原始帧

        # ── 构建累积遮罩：当前遮罩 OR 所有覆盖此帧的历史遮罩 ──
        cum_mask = mask_img.copy()
        for pe in prev_edits:
            if pe["s"] <= fn < pe["e"]:
                cum_mask = cv2.bitwise_or(cum_mask, pe["mask"])

        # ── 调用 LaMa（原始帧 + 累积遮罩，一次处理） ──
        result = call_inpaint(orig, cum_mask)
        out_path = str(store_dir / f"frame_{fn:08d}.png")
        if result is not None:
            # 混合：累积遮罩区域用 LaMa 结果，其余保留原始帧像素
            m3 = cv2.cvtColor(cum_mask, cv2.COLOR_GRAY2BGR).astype(np.float32) / 255.0
            blended = (result.astype(np.float32) * m3
                       + orig.astype(np.float32) * (1.0 - m3)).astype(np.uint8)
            imwrite_safe(out_path, blended); ok += 1
        else:
            imwrite_safe(out_path, orig); fail += 1

        with state_lock:
            if fn not in frame_overrides[filename]:
                frame_overrides[filename][fn] = []
            frame_overrides[filename][fn].append((edit_id, out_path))
        frame_cache.get(filename, {}).pop(fn, None)

        pct = int((i + 1) / total * 100)
        _update_job_msg(apply_jobs, job_id, pct, i + 1, total, ok, fail)
    cap.release()
    _update_job_msg(apply_jobs, job_id, 100, total, total, ok, fail)
    apply_jobs[job_id]["running"] = False

def _compose_export(input_video, output_video, filename, width, height, fps, total_frames, job_id):
    """合成最终视频（v4.2: 硬链接代替复制 + FFmpeg 错误检查）"""
    compose_dir = tempfile.mkdtemp(prefix="vwr_export_")
    with state_lock:
        overrides = dict(frame_overrides.get(filename, {}))
    cap = cv2.VideoCapture(input_video)
    ok = 0
    fail = 0
    for fn in range(total_frames):
        if fn in overrides and len(overrides[fn]) > 0:
            src = overrides[fn][-1][1]
            if os.path.exists(src):
                dst = os.path.join(compose_dir, f"f{fn:08d}.png")
                try:
                    os.link(src, dst)  # 硬链接，不占额外磁盘
                except OSError:
                    shutil.copy2(src, dst)  # 跨文件系统回退
                ok += 1
                if fn % 30 == 0:
                    pct = int((fn + 1) / total_frames * 100)
                    _update_job_msg(export_jobs, job_id, pct, fn + 1, total_frames, ok, fail)
                continue
        cap.set(cv2.CAP_PROP_POS_FRAMES, fn)
        ret, frame = cap.read()
        if ret:
            imwrite_safe(os.path.join(compose_dir, f"f{fn:08d}.png"), frame)
            ok += 1
        else:
            fail += 1
        if fn % 30 == 0:
            pct = int((fn + 1) / total_frames * 100)
            _update_job_msg(export_jobs, job_id, pct, fn + 1, total_frames, ok, fail)
    cap.release()

    # FFmpeg 提取音频
    frames_pattern = os.path.join(compose_dir, "f%08d.png")
    audio_temp = os.path.join(compose_dir, "audio.aac")
    dur = total_frames / fps
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", input_video,
        "-t", str(dur), "-vn", "-acodec", "aac", audio_temp
    ], "音频提取")
    has_audio = os.path.exists(audio_temp) and os.path.getsize(audio_temp) > 100

    # FFmpeg 合成
    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-i", frames_pattern]
    if has_audio:
        cmd += ["-i", audio_temp]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium", "-frames:v", str(total_frames)]
    if has_audio:
        cmd += ["-c:a", "aac", "-shortest", "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-an"]
    cmd.append(output_video)

    export_ok = _run_ffmpeg(cmd, "视频合成")

    shutil.rmtree(compose_dir, ignore_errors=True)

    if export_ok:
        # v4.5: 导出成功后自动清理工作文件和上传缓存
        _cleanup_after_export(filename)

    _update_job_msg(export_jobs, job_id, 100, total_frames, total_frames, ok, fail)
    export_jobs[job_id]["running"] = False

# ==================== 导出后自动清理 ====================

def _cleanup_after_export(filename):
    """导出成功后删除 processed_frames/ 和 .uploads/ 中的中间文件，释放磁盘空间"""
    stem = Path(filename).stem
    proc_dir = PROCESSED_DIR / stem
    if proc_dir.exists():
        shutil.rmtree(proc_dir, ignore_errors=True)
        log.info("已清理: %s", proc_dir)

    # 删除上传目录中该视频的所有文件
    for pattern in [f"{filename}", f"{filename}_*"]:
        for p in UPLOAD_DIR.glob(pattern):
            p.unlink(missing_ok=True)
            log.info("已删除: %s", p)

    # 清除内存状态
    with state_lock:
        edits = session_edits.pop(filename, [])
        for e in edits:
            edit_masks.pop(e.get("id"), None)
        frame_overrides.pop(filename, None)
    video_cache.pop(filename, None)
    frame_cache.pop(filename, None)
    log.info("已释放内存状态: %s", filename)

# ==================== 启动 ====================

@app.post("/api/open-output")
async def open_output_folder():
    """在资源管理器中打开输出目录"""
    subprocess.Popen(['explorer', str(OUTPUT_DIR)])
    return {"success": True}

def check_iopaint():
    try:
        requests.get(IOPAINT_API, timeout=2)
        return True
    except Exception:
        return False

def main():
    import webbrowser
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

    if not check_iopaint():
        print("\n[!] IOPaint 未运行，正在自动启动...")
        iopaint_exe = str(SCRIPT_DIR / "iopaint_env" / "Scripts" / "iopaint.exe")
        subprocess.Popen(
            [iopaint_exe, "start", "--model=lama", "--device=cuda", "--port=8080"],
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )
        print("   等待 IOPaint 就绪...", end="", flush=True)
        for i in range(40):
            time.sleep(2)
            print(".", end="", flush=True)
            if check_iopaint():
                print(" OK!")
                break
        else:
            print("\n   超时！请手动双击 启动IOPaint.bat 后重试")
            try:
                input("按 Enter 退出...")
            except EOFError:
                pass
            return

    print("\n" + "=" * 54)
    print("  视频水印去除工具 — 交互式 Web (v4.6)")
    print("=" * 54)
    print(f"\n  浏览器打开: http://127.0.0.1:{PORT}")
    print("  支持: 时间轴拖动 | 画笔标记 | 范围选择 | 多次编辑\n")
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")

if __name__ == "__main__":
    main()
