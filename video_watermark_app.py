"""
视频水印去除 — 交互式 Web 工具
================================
双击运行后，浏览器打开可视化界面：
  - 上传/拖入视频 → 显示首帧
  - 用画笔涂抹水印区域
  - 一键批量处理全部帧
  - FFmpeg 合成输出视频

依赖: IOPaint 必须在 :8080 运行
"""

import io
import os
import sys
import json
import base64
import signal
import subprocess
import tempfile
import shutil
import uuid
import asyncio
import threading
import time
from pathlib import Path
from queue import Queue

import cv2
import numpy as np
import requests
from fastapi import FastAPI, UploadFile, File, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response
import uvicorn

# ── 常量 ─────────────────────────────────────────
IOPAINT_API = "http://127.0.0.1:8080"
PORT = 8765
SCRIPT_DIR = Path(__file__).parent.absolute()

# ── 全局状态 ─────────────────────────────────────
progress_queue: Queue = Queue()  # 进度推送
current_job = {"running": False, "progress": 0, "total": 0, "msg": ""}

# ── FastAPI app ───────────────────────────────────
app = FastAPI(title="视频水印去除工具")

HTML = r"""
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>视频水印去除工具</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Segoe UI',system-ui,sans-serif;background:#1a1a2e;color:#eee;min-height:100vh}
.header{background:#16213e;padding:12px 24px;display:flex;align-items:center;gap:16px;border-bottom:2px solid #0f3460}
.header h1{font-size:20px;color:#e94560}
.header .badge{font-size:12px;background:#0f3460;padding:4px 10px;border-radius:12px}
.main{display:flex;height:calc(100vh - 60px);gap:0}
.sidebar{width:260px;background:#16213e;padding:16px;display:flex;flex-direction:column;gap:14px;overflow-y:auto}
.canvas-area{flex:1;display:flex;align-items:center;justify-content:center;background:#111;position:relative;overflow:hidden}
canvas{border:1px solid #333;cursor:crosshair;max-width:95%;max-height:95%;object-fit:contain}
.toolbar{display:flex;flex-wrap:wrap;gap:6px}
.toolbar button{padding:8px 14px;border:1px solid #333;background:#1a1a2e;color:#ccc;border-radius:6px;cursor:pointer;font-size:13px;transition:all .2s}
.toolbar button:hover{background:#0f3460;border-color:#e94560}
.toolbar button.active{background:#e94560;color:#fff;border-color:#e94560}
.section-title{font-size:13px;color:#888;text-transform:uppercase;letter-spacing:1px;margin-top:4px}
input[type=range]{width:100%;accent-color:#e94560}
.input-file{width:100%;padding:8px;background:#1a1a2e;border:1px dashed #444;border-radius:6px;color:#aaa;font-size:12px;cursor:pointer}
.input-file:hover{border-color:#e94560}
.progress-bar{width:100%;height:6px;background:#0f3460;border-radius:3px;overflow:hidden;margin-top:4px}
.progress-fill{height:100%;background:#e94560;width:0%;transition:width .3s}
.progress-text{font-size:11px;color:#888;margin-top:4px;text-align:center}
.btn-process{width:100%;padding:12px;background:#e94560;color:#fff;border:none;border-radius:8px;font-size:15px;cursor:pointer;font-weight:bold;transition:all .2s}
.btn-process:hover{background:#ff6b81}
.btn-process:disabled{background:#555;cursor:not-allowed}
.info-row{display:flex;justify-content:space-between;font-size:12px;color:#888}
.tip{font-size:11px;color:#666;line-height:1.5}
.status{font-size:12px;color:#4ecca3;text-align:center;min-height:20px}
.mask-color{display:flex;gap:8px;align-items:center}
.mask-dot{width:16px;height:16px;border-radius:50%}
</style>
</head>
<body>
<div class="header">
    <h1>🎬 视频水印去除</h1>
    <span class="badge">RTX 4060 GPU</span>
    <span style="flex:1"></span>
    <span class="status" id="status">就绪</span>
</div>

<div class="main">
    <!-- 侧边栏 -->
    <div class="sidebar">
        <span class="section-title">📁 视频文件</span>
        <input type="file" id="videoFile" class="input-file" accept="video/*" onchange="loadVideo(this)">
        <div class="info-row"><span>分辨率:</span><span id="infoRes">-</span></div>
        <div class="info-row"><span>帧率:</span><span id="infoFps">-</span></div>
        <div class="info-row"><span>总帧数:</span><span id="infoFrames">-</span></div>

        <span class="section-title">🖌️ 绘图工具</span>
        <div class="toolbar">
            <button id="btnBrush" class="active" onclick="setTool('brush')">🖊 画笔</button>
            <button id="btnEraser" onclick="setTool('eraser')">◻ 橡皮</button>
            <button onclick="clearMask()">🗑 清除</button>
        </div>
        <span style="font-size:12px;color:#888">画笔大小</span>
        <input type="range" id="brushSize" min="5" max="200" value="40" oninput="document.getElementById('sizeVal').textContent=this.value+'px'">
        <span id="sizeVal" style="font-size:12px;color:#e94560">40px</span>

        <div class="mask-color">
            <span style="font-size:12px;color:#888">遮罩:</span>
            <div class="mask-dot" style="background:rgba(233,69,96,0.4)"></div>
            <span style="font-size:11px;color:#666">红色半透明=水印区域</span>
        </div>

        <span class="section-title">🎯 处理</span>
        <button class="btn-process" id="btnProcess" onclick="startProcess()" disabled>🚀 开始去除水印</button>
        <div class="progress-bar"><div class="progress-fill" id="progFill"></div></div>
        <div class="progress-text" id="progText">等待开始...</div>

        <div class="tip">💡 提示：用画笔在画布上涂抹水印位置，红色区域将被 AI 擦除。滚轮缩放画布，右键拖拽平移。</div>
    </div>

    <!-- 画布 -->
    <div class="canvas-area" id="canvasContainer">
        <canvas id="canvas"></canvas>
    </div>
</div>

<script>
// ── 状态 ───────────────────────────
let tool = 'brush';
let brushSize = 40;
let isDrawing = false;
let maskData = null;       // ImageData of the mask
let frameImage = null;     // the video frame Image
let videoFilename = '';
let canvas = document.getElementById('canvas');
let ctx = canvas.getContext('2d');
let scale = 1, offsetX = 0, offsetY = 0;

// ── 工具切换 ────────────────────────
function setTool(t) {
    tool = t;
    document.getElementById('btnBrush').classList.toggle('active', t==='brush');
    document.getElementById('btnEraser').classList.toggle('active', t==='eraser');
    canvas.style.cursor = t==='brush' ? 'crosshair' : 'cell';
}
document.getElementById('brushSize').addEventListener('input', ()=>{
    brushSize = parseInt(document.getElementById('brushSize').value);
    document.getElementById('sizeVal').textContent = brushSize + 'px';
});

// ── 加载视频 ────────────────────────
async function loadVideo(input) {
    const file = input.files[0];
    if (!file) return;
    document.getElementById('status').textContent = '加载视频中...';

    const formData = new FormData();
    formData.append('video', file);

    try {
        const resp = await fetch('/api/upload', {method:'POST', body:formData});
        const data = await resp.json();
        if (data.error) { alert(data.error); return; }

        videoFilename = data.filename;
        document.getElementById('infoRes').textContent = data.width + '×' + data.height;
        document.getElementById('infoFps').textContent = data.fps.toFixed(2);
        document.getElementById('infoFrames').textContent = data.frames;
        document.getElementById('status').textContent = '视频已加载';
        document.getElementById('btnProcess').disabled = false;

        // 显示首帧
        const img = new Image();
        img.onload = ()=>{
            frameImage = img;
            // 创建空白遮罩
            canvas.width = img.naturalWidth;
            canvas.height = img.naturalHeight;
            maskData = ctx.createImageData(canvas.width, canvas.height);
            for (let i=3; i<maskData.data.length; i+=4) maskData.data[i] = 0;
            drawAll();
            fitCanvas();
        };
        img.src = data.frame_url + '?t=' + Date.now();
    } catch(e) {
        document.getElementById('status').textContent = '加载失败: ' + e;
    }
}

// ── 画布适配 ────────────────────────
function fitCanvas() {
    if (!frameImage) return;
    const container = document.getElementById('canvasContainer');
    const cw = container.clientWidth * 0.95;
    const ch = container.clientHeight * 0.95;
    scale = Math.min(cw / canvas.width, ch / canvas.height, 1.0);
    canvas.style.width = (canvas.width * scale) + 'px';
    canvas.style.height = (canvas.height * scale) + 'px';
}

// ── 绘制 ────────────────────────────
function drawAll() {
    if (!frameImage) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    // 底图
    ctx.drawImage(frameImage, 0, 0);
    // 遮罩叠加 (红色半透明)
    if (maskData) {
        const temp = document.createElement('canvas');
        temp.width = canvas.width;
        temp.height = canvas.height;
        const tctx = temp.getContext('2d');
        tctx.putImageData(maskData, 0, 0);
        ctx.save();
        ctx.globalAlpha = 0.45;
        ctx.drawImage(temp, 0, 0);
        ctx.restore();
    }
}

// ── 绘制遮罩 ────────────────────────
function drawOnMask(cx, cy, erase) {
    if (!maskData) return;
    const r = Math.floor(brushSize / 2);
    for (let dy=-r; dy<=r; dy++) {
        for (let dx=-r; dx<=r; dx++) {
            if (dx*dx + dy*dy > r*r) continue;
            const px = cx + dx;
            const py = cy + dy;
            if (px<0 || px>=canvas.width || py<0 || py>=canvas.height) continue;
            const idx = (py * canvas.width + px) * 4;
            maskData.data[idx+3] = erase ? 0 : 255;
        }
    }
}

// ── 鼠标事件 ────────────────────────
canvas.addEventListener('mousedown', (e)=>{
    if (!frameImage) return;
    isDrawing = true;
    const r = canvas.getBoundingClientRect();
    const cx = Math.floor((e.clientX - r.left) / scale);
    const cy = Math.floor((e.clientY - r.top) / scale);
    drawOnMask(cx, cy, tool==='eraser');
    drawAll();
});

canvas.addEventListener('mousemove', (e)=>{
    if (!isDrawing || !frameImage) return;
    const r = canvas.getBoundingClientRect();
    const cx = Math.floor((e.clientX - r.left) / scale);
    const cy = Math.floor((e.clientY - r.top) / scale);
    drawOnMask(cx, cy, tool==='eraser');
    drawAll();
});

canvas.addEventListener('mouseup', ()=> isDrawing = false);
canvas.addEventListener('mouseleave', ()=> isDrawing = false);

// 触摸支持
canvas.addEventListener('touchstart', (e)=>{
    e.preventDefault();
    if (!frameImage) return;
    isDrawing = true;
    const r = canvas.getBoundingClientRect();
    const cx = Math.floor((e.touches[0].clientX - r.left) / scale);
    const cy = Math.floor((e.touches[0].clientY - r.top) / scale);
    drawOnMask(cx, cy, tool==='eraser');
    drawAll();
});
canvas.addEventListener('touchmove', (e)=>{
    e.preventDefault();
    if (!isDrawing || !frameImage) return;
    const r = canvas.getBoundingClientRect();
    const cx = Math.floor((e.touches[0].clientX - r.left) / scale);
    const cy = Math.floor((e.touches[0].clientY - r.top) / scale);
    drawOnMask(cx, cy, tool==='eraser');
    drawAll();
});
canvas.addEventListener('touchend', ()=> isDrawing = false);

// 键盘快捷键
document.addEventListener('keydown', (e)=>{
    if (e.key==='b') setTool('brush');
    if (e.key==='e') setTool('eraser');
    if (e.key==='[') { brushSize=Math.max(5,brushSize-5); document.getElementById('brushSize').value=brushSize; document.getElementById('sizeVal').textContent=brushSize+'px'; }
    if (e.key===']') { brushSize=Math.min(200,brushSize+5); document.getElementById('brushSize').value=brushSize; document.getElementById('sizeVal').textContent=brushSize+'px'; }
    if (e.key==='c' && e.ctrlKey) { e.preventDefault(); clearMask(); }
});

window.addEventListener('resize', fitCanvas);

// ── 按钮动作 ────────────────────────
function clearMask() {
    if (!maskData) return;
    for (let i=3; i<maskData.data.length; i+=4) maskData.data[i] = 0;
    drawAll();
}

async function startProcess() {
    if (!maskData || !frameImage) return;

    // 检查是否有遮罩内容
    let hasMask = false;
    for (let i=3; i<maskData.data.length; i+=4) {
        if (maskData.data[i] > 128) { hasMask = true; break; }
    }
    if (!hasMask) { alert('请先在画布上涂抹水印位置！'); return; }

    document.getElementById('btnProcess').disabled = true;
    document.getElementById('btnProcess').textContent = '⏳ 处理中...';
    document.getElementById('status').textContent = '正在处理...';

    // 把遮罩转为 PNG 发送
    const tempCanvas = document.createElement('canvas');
    tempCanvas.width = canvas.width;
    tempCanvas.height = canvas.height;
    const tctx = tempCanvas.getContext('2d');
    tctx.putImageData(maskData, 0, 0);
    const maskUrl = tempCanvas.toDataURL('image/png');

    try {
        const resp = await fetch('/api/process', {
            method: 'POST',
            headers: {'Content-Type':'application/json'},
            body: JSON.stringify({
                filename: videoFilename,
                mask: maskUrl
            })
        });
        const data = await resp.json();
        if (data.error) { alert(data.error); resetBtn(); return; }

        // SSE 进度监听
        const evtSource = new EventSource('/api/progress/' + data.job_id);
        evtSource.onmessage = (e)=>{
            const p = JSON.parse(e.data);
            document.getElementById('progFill').style.width = p.pct + '%';
            document.getElementById('progText').textContent =
                p.current + ' / ' + p.total + ' 帧  ✅' + p.ok + '  ❌' + p.fail;
            document.getElementById('status').textContent = '处理中 ' + p.pct + '%';
            if (p.pct >= 100) {
                evtSource.close();
                document.getElementById('status').textContent = '完成！输出: ' + data.output;
                document.getElementById('progText').textContent = '✅ 完成 — ' + data.output;
                resetBtn();
            }
        };
        evtSource.onerror = ()=>{
            evtSource.close();
            resetBtn();
        };
    } catch(e) {
        alert('处理失败: ' + e);
        resetBtn();
    }
}

function resetBtn() {
    document.getElementById('btnProcess').disabled = false;
    document.getElementById('btnProcess').textContent = '🚀 开始去除水印';
}
</script>
</body>
</html>
"""

# ── 临时文件管理 ─────────────────────────────────
UPLOAD_DIR = SCRIPT_DIR / ".uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
frames_cache = {}  # job_id -> frame_dir
video_cache = {}   # filename -> video info

@app.get("/", response_class=HTMLResponse)
async def index():
    return HTML

@app.post("/api/upload")
async def upload_video(video: UploadFile = File(...)):
    """接收视频，提取首帧，返回信息"""
    try:
        filename = f"{uuid.uuid4().hex}_{video.filename}"
        filepath = UPLOAD_DIR / filename
        content = await video.read()
        filepath.write_bytes(content)

        # 用 OpenCV 读视频信息
        cap = cv2.VideoCapture(str(filepath))
        if not cap.isOpened():
            return JSONResponse({"error": "无法打开视频文件"})

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        # 提取首帧
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return JSONResponse({"error": "无法读取视频帧"})

        cap.release()

        # 保存首帧为 JPEG
        frame_path = UPLOAD_DIR / f"{filename}_frame.jpg"
        cv2.imwrite(str(frame_path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

        # 缓存视频信息
        video_cache[filename] = {
            "path": str(filepath),
            "width": width, "height": height,
            "fps": fps, "frames": frames
        }

        return {
            "filename": filename,
            "width": width, "height": height,
            "fps": round(fps, 2),
            "frames": frames,
            "frame_url": f"/api/frame/{filename}"
        }
    except Exception as e:
        return JSONResponse({"error": str(e)})

@app.get("/api/frame/{filename}")
async def get_frame(filename: str):
    """返回视频首帧图片"""
    frame_path = UPLOAD_DIR / f"{filename}_frame.jpg"
    if not frame_path.exists():
        return JSONResponse({"error": "图片不存在"}, status_code=404)
    content = frame_path.read_bytes()
    return Response(content, media_type="image/jpeg")

@app.post("/api/process")
async def process_video(request: Request):
    """接收遮罩，启动逐帧处理"""
    try:
        body = await request.json()
        filename = body["filename"]
        mask_b64 = body["mask"]  # data:image/png;base64,...

        if filename not in video_cache:
            return JSONResponse({"error": "视频未找到，请重新上传"}, status_code=400)

        info = video_cache[filename]
        input_video = info["path"]
        width, height = info["width"], info["height"]
        fps = info["fps"]
        total_frames = info["frames"]

        # 解码遮罩
        mask_b64 = mask_b64.split(",", 1)[-1]
        mask_bytes = base64.b64decode(mask_b64)
        mask_arr = np.frombuffer(mask_bytes, np.uint8)
        mask_img = cv2.imdecode(mask_arr, cv2.IMREAD_GRAYSCALE)

        if mask_img is None:
            return JSONResponse({"error": "遮罩解码失败"}, status_code=400)
        if mask_img.shape[:2] != (height, width):
            mask_img = cv2.resize(mask_img, (width, height))

        # 二值化遮罩
        _, mask_img = cv2.threshold(mask_img, 32, 255, cv2.THRESH_BINARY)

        # 输出文件
        output_video = str(UPLOAD_DIR / f"{Path(filename).stem}_clean.mp4")

        # 创建 job
        job_id = uuid.uuid4().hex[:12]
        current_job["running"] = True
        current_job["progress"] = 0
        current_job["total"] = total_frames
        current_job["msg"] = ""

        # 后台线程处理
        def bg_process():
            try:
                _process_frames(job_id, input_video, output_video, mask_img,
                                width, height, fps, total_frames)
            finally:
                current_job["running"] = False

        threading.Thread(target=bg_process, daemon=True).start()
        frames_cache[job_id] = job_id
        return {"job_id": job_id, "output": str(Path(output_video).name)}

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

def _process_frames(job_id, input_video, output_video, mask_img, width, height, fps, total_frames):
    """逐帧处理并合成"""
    cap = cv2.VideoCapture(input_video)
    frame_dir = tempfile.mkdtemp(prefix="vwr_frames_")

    ok = 0
    fail = 0

    for i in range(total_frames):
        ret, frame = cap.read()
        if not ret:
            break

        # 调用 IOPaint API
        result = call_inpaint(frame, mask_img)

        out_path = os.path.join(frame_dir, f"f{i:08d}.png")
        if result is not None:
            cv2.imwrite(out_path, result)
            ok += 1
        else:
            cv2.imwrite(out_path, frame)
            fail += 1

        # 更新进度
        pct = int((i + 1) / total_frames * 100)
        current_job["progress"] = pct
        current_job["total"] = total_frames
        current_job["msg"] = json.dumps({
            "current": i+1, "total": total_frames,
            "pct": pct, "ok": ok, "fail": fail
        })

    cap.release()

    # FFmpeg 合成
    _compose_ffmpeg(input_video, output_video, frame_dir, fps, total_frames)
    shutil.rmtree(frame_dir, ignore_errors=True)

    # 最终进度
    current_job["progress"] = 100
    current_job["msg"] = json.dumps({
        "current": total_frames, "total": total_frames,
        "pct": 100, "ok": ok, "fail": fail
    })

@app.get("/api/progress/{job_id}")
async def stream_progress(job_id: str):
    """SSE 流式推送进度"""
    async def generate():
        last_pct = -1
        while True:
            pct = current_job["progress"]
            if pct != last_pct:
                last_pct = pct
                msg = current_job.get("msg", "{}")
                yield f"data: {msg}\n\n"
            if pct >= 100:
                break
            if not current_job.get("running"):
                break
            await asyncio.sleep(0.5)
    return StreamingResponse(generate(), media_type="text/event-stream")

def call_inpaint(frame_bgr, mask):
    """调用 IOPaint API"""
    try:
        _, ib = cv2.imencode(".jpg", frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        _, mb = cv2.imencode(".png", mask)
        payload = {
            "image": base64.b64encode(ib).decode(),
            "mask": base64.b64encode(mb).decode(),
        }
        resp = requests.post(f"{IOPAINT_API}/api/v1/inpaint", json=payload, timeout=300)
        if resp.status_code == 200:
            return cv2.imdecode(np.frombuffer(resp.content, np.uint8), cv2.IMREAD_COLOR)
    except:
        pass
    return None

def _compose_ffmpeg(input_video, output_video, frame_dir, fps, total_frames):
    """FFmpeg 合成"""
    frames_pattern = os.path.join(frame_dir, "f%08d.png")
    audio_temp = os.path.join(frame_dir, "audio.aac")

    # 提取音频
    subprocess.run([
        "ffmpeg", "-y", "-i", input_video, "-vn", "-acodec", "aac",
        "-t", str(total_frames / fps), audio_temp
    ], capture_output=True)

    has_audio = os.path.exists(audio_temp) and os.path.getsize(audio_temp) > 100

    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(fps),
        "-i", frames_pattern,
    ]
    if has_audio:
        cmd += ["-i", audio_temp]

    cmd += [
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "18", "-preset", "medium",
        "-frames:v", str(total_frames),
    ]

    if has_audio:
        cmd += ["-c:a", "aac", "-shortest", "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-an"]

    cmd.append(output_video)
    subprocess.run(cmd, capture_output=True)


# ── 启动逻辑 ──────────────────────────────────────
def check_iopaint():
    try:
        requests.get(IOPAINT_API, timeout=2)
        return True
    except:
        return False

def main():
    import webbrowser
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

    # 检查并自动启动 IOPaint
    if not check_iopaint():
        print("\n[!] IOPaint 未运行，正在自动启动...")
        iopaint_exe = str(Path(sys.executable).parent.parent / "Scripts" / "iopaint.exe")
        if not Path(iopaint_exe).exists():
            iopaint_exe = str(SCRIPT_DIR / "iopaint_env" / "Scripts" / "iopaint.exe")
        subprocess.Popen(
            [iopaint_exe, "start", "--model=lama", "--device=cuda", "--port=8080"],
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )
        print("  等待 IOPaint 就绪...", end="", flush=True)
        for i in range(40):
            time.sleep(2)
            print(".", end="", flush=True)
            if check_iopaint():
                print(" OK!")
                break
        else:
            print("\n  启动超时！请手动双击 启动IOPaint.bat 后重试")
            try:
                input("按 Enter 退出...")
            except EOFError:
                pass
            return

    print("\n" + "=" * 56)
    print("  [*] 视频水印去除 - 交互式 Web 工具")
    print("=" * 56)
    print(f"\n  浏览器打开: http://127.0.0.1:{PORT}")
    print("\n  使用方法:")
    print("    1. 选择视频文件")
    print("    2. 用画笔涂抹水印位置")
    print("    3. 点击开始去除水印")
    print("\n  Ctrl+C 停止服务\n")

    webbrowser.open(f"http://127.0.0.1:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
