"""
视频水印去除 — 交互式 Web 工具 (v2)
====================================
双击 视频去水印.bat 启动，浏览器打开交互页面
"""

import io, os, sys, json, base64, signal, subprocess
import tempfile, shutil, uuid, asyncio, threading, time
from pathlib import Path
from queue import Queue

import cv2, numpy as np, requests
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response
import uvicorn

IOPAINT_API = "http://127.0.0.1:8080"
PORT = 8765
SCRIPT_DIR = Path(__file__).parent.absolute()
UPLOAD_DIR = SCRIPT_DIR / ".uploads"
OUTPUT_DIR = SCRIPT_DIR / "output"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

def imwrite_safe(path, img, params=None):
    """cv2.imwrite 替代版，避免 Windows 中文路径静默失败"""
    import os as _os
    ext = _os.path.splitext(str(path))[1]
    ok, buf = cv2.imencode(ext, img, params or [])
    if ok:
        Path(path).write_bytes(buf.tobytes())
    return ok

current_job = {"running": False, "progress": 0, "total": 0, "msg": "{}"}
video_cache = {}
frames_cache = {}

app = FastAPI(title="Video Watermark Remover")

# ===== 前端 HTML =====
HTML = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>视频水印去除工具</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Microsoft YaHei','Segoe UI',sans-serif;background:#1a1a2e;color:#eee;min-height:100vh;overflow:hidden}
.header{background:#16213e;padding:10px 20px;display:flex;align-items:center;gap:12px;border-bottom:2px solid #0f3460;height:50px}
.header h1{font-size:18px;color:#e94560}
.header .badge{font-size:11px;background:#0f3460;padding:3px 8px;border-radius:10px;color:#aaa}
.main{display:flex;height:calc(100vh - 50px)}
.sidebar{width:250px;min-width:250px;background:#16213e;padding:14px;display:flex;flex-direction:column;gap:10px;overflow-y:auto;border-right:1px solid #0f3460}
.canvas-area{flex:1;display:flex;align-items:center;justify-content:center;background:#2a2a3e;position:relative;overflow:hidden;min-height:300px}
.canvas-wrap{position:relative;display:flex;align-items:center;justify-content:center}
canvas{border:1px solid #555;cursor:crosshair;background:#fff;display:block}
.canvas-placeholder{color:#999;font-size:15px;text-align:center;pointer-events:none;position:absolute}
.toolbar{display:flex;flex-wrap:wrap;gap:5px}
.toolbar button{padding:6px 10px;border:1px solid #444;background:#1a1a2e;color:#ccc;border-radius:5px;cursor:pointer;font-size:12px;transition:all .15s}
.toolbar button:hover{background:#0f3460;border-color:#e94560}
.toolbar button.active{background:#e94560;color:#fff;border-color:#e94560}
.section-title{font-size:12px;color:#888;text-transform:uppercase;letter-spacing:1px;margin-top:2px;font-weight:bold}
input[type=range]{width:100%;accent-color:#e94560}
.input-file{width:100%;padding:8px;background:#1a1a2e;border:1px dashed #555;border-radius:6px;color:#ccc;font-size:12px;cursor:pointer}
.input-file:hover{border-color:#e94560}
.progress-bar{width:100%;height:5px;background:#0f3460;border-radius:3px;overflow:hidden;margin-top:2px}
.progress-fill{height:100%;background:#e94560;width:0%;transition:width .3s}
.progress-text{font-size:11px;color:#888;margin-top:2px;text-align:center}
.btn-process{width:100%;padding:10px;background:#e94560;color:#fff;border:none;border-radius:8px;font-size:14px;cursor:pointer;font-weight:bold;transition:all .15s}
.btn-process:hover{background:#ff6b81}
.btn-process:disabled{background:#444;color:#888;cursor:not-allowed}
.info-row{display:flex;justify-content:space-between;font-size:12px;color:#888}
.tip{font-size:11px;color:#888;line-height:1.4;margin-top:4px}
.status{font-size:12px;color:#4ecca3;text-align:center}
#sizeVal{font-size:11px;color:#e94560;min-width:30px;display:inline-block}
</style>
</head>
<body>

<div class="header">
    <h1>Video Watermark Remover</h1>
    <span class="badge">RTX 4060 GPU</span>
    <span style="flex:1"></span>
    <span class="status" id="status">Ready - Upload a video</span>
</div>

<div class="main">
    <div class="sidebar">
        <span class="section-title">Video File</span>
        <input type="file" id="videoFile" class="input-file" accept="video/*" onchange="loadVideo(this)">

        <div class="info-row"><span>Resolution:</span><span id="infoRes">-</span></div>
        <div class="info-row"><span>FPS:</span><span id="infoFps">-</span></div>
        <div class="info-row"><span>Frames:</span><span id="infoFrames">-</span></div>

        <span class="section-title">Draw Tools</span>
        <div class="toolbar">
            <button id="btnBrush" class="active" onclick="setTool('brush')">Brush</button>
            <button id="btnEraser" onclick="setTool('eraser')">Eraser</button>
            <button onclick="clearMask()">Clear All</button>
        </div>
        <span style="font-size:11px;color:#888">Brush size: <span id="sizeVal">40</span>px</span>
        <input type="range" id="brushSize" min="5" max="200" value="40" oninput="updateBrushSize()">

        <span class="section-title">Process</span>
        <button class="btn-process" id="btnProcess" onclick="startProcess()" disabled>Start Remove Watermark</button>
        <div class="progress-bar"><div class="progress-fill" id="progFill"></div></div>
        <div class="progress-text" id="progText">Waiting...</div>

        <div class="tip">
            <strong>Steps:</strong><br>
            1. Upload video<br>
            2. Paint over watermark with brush<br>
            3. Use eraser to fix edges<br>
            4. Click Start<br><br>
            <strong>Keys:</strong> B=Brush E=Eraser<br>
            [ / ] = size &nbsp; Ctrl+C = clear
        </div>
    </div>

    <div class="canvas-area" id="canvasContainer">
        <div class="canvas-wrap" id="canvasWrap">
            <canvas id="canvas"></canvas>
        </div>
        <div class="canvas-placeholder" id="placeholder">
            Upload a video file on the left
        </div>
    </div>
</div>

<script>
// ===== GLOBAL STATE =====
var tool = 'brush';
var brushSize = 40;
var isDrawing = false;
var maskData = null;
var frameImage = null;
var videoFilename = '';
var canvas = document.getElementById('canvas');
var ctx = canvas.getContext('2d');
var scale = 1;

// Initialize canvas with placeholder
(function initCanvas() {
    canvas.width = 640;
    canvas.height = 360;
    ctx.fillStyle = '#f0f0f0';
    ctx.fillRect(0, 0, 640, 360);
    ctx.fillStyle = '#aaa';
    ctx.font = '16px "Microsoft YaHei","Segoe UI",sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('Upload a video to begin', 320, 180);
    resizeCanvas();
})();

function updateBrushSize() {
    brushSize = parseInt(document.getElementById('brushSize').value);
    document.getElementById('sizeVal').textContent = brushSize;
}

function setTool(t) {
    tool = t;
    document.getElementById('btnBrush').classList.toggle('active', t==='brush');
    document.getElementById('btnEraser').classList.toggle('active', t==='eraser');
    canvas.style.cursor = t==='brush' ? 'crosshair' : 'cell';
}

// ===== CANVAS SIZING =====
function resizeCanvas() {
    var container = document.getElementById('canvasContainer');
    if (!container.clientWidth || !container.clientHeight) return;
    var cw = container.clientWidth * 0.92;
    var ch = container.clientHeight * 0.92;
    scale = Math.min(cw / canvas.width, ch / canvas.height, 1.0);
    if (scale <= 0.01) scale = 0.5;
    canvas.style.width = Math.round(canvas.width * scale) + 'px';
    canvas.style.height = Math.round(canvas.height * scale) + 'px';
}

// ===== DRAW CANVAS =====
function redrawCanvas() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    // white background
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    // video frame
    if (frameImage) {
        ctx.drawImage(frameImage, 0, 0);
    }
    // mask overlay
    if (maskData) {
        var overlay = document.createElement('canvas');
        overlay.width = canvas.width;
        overlay.height = canvas.height;
        var octx = overlay.getContext('2d');
        octx.putImageData(maskData, 0, 0);
        ctx.save();
        ctx.globalAlpha = 0.45;
        ctx.drawImage(overlay, 0, 0);
        ctx.restore();
    }
}

// ===== DRAW ON MASK =====
function drawOnMask(cx, cy, erase) {
    if (!maskData) return;
    var r = Math.floor(brushSize / 2);
    var w = canvas.width;
    var h = canvas.height;
    var data = maskData.data;
    for (var dy = -r; dy <= r; dy++) {
        for (var dx = -r; dx <= r; dx++) {
            if (dx*dx + dy*dy > r*r) continue;
            var px = cx + dx;
            var py = cy + dy;
            if (px < 0 || px >= w || py < 0 || py >= h) continue;
            data[(py * w + px) * 4 + 3] = erase ? 0 : 255;
        }
    }
}

// ===== LOAD VIDEO =====
async function loadVideo(input) {
    var file = input.files[0];
    if (!file) return;

    var statusEl = document.getElementById('status');
    statusEl.textContent = 'Uploading video...';

    var formData = new FormData();
    formData.append('video', file);

    try {
        var resp = await fetch('/api/upload', {method:'POST', body:formData});
        var data = await resp.json();
        if (data.error) { alert('Upload failed: ' + data.error); return; }

        videoFilename = data.filename;
        document.getElementById('infoRes').textContent = data.width + ' x ' + data.height;
        document.getElementById('infoFps').textContent = data.fps.toFixed(2) + ' fps';
        document.getElementById('infoFrames').textContent = data.frames + ' frames';

        statusEl.textContent = 'Loading first frame...';

        var img = new Image();
        img.onload = function() {
            console.log('Frame loaded: ' + img.naturalWidth + 'x' + img.naturalHeight);
            frameImage = img;
            // Set canvas to image size
            canvas.width = img.naturalWidth;
            canvas.height = img.naturalHeight;
            // Create empty mask (all transparent)
            maskData = ctx.createImageData(canvas.width, canvas.height);
            for (var i = 3; i < maskData.data.length; i += 4) maskData.data[i] = 0;
            // Draw
            redrawCanvas();
            resizeCanvas();
            document.getElementById('placeholder').style.display = 'none';
            canvas.style.display = 'block';
            document.getElementById('btnProcess').disabled = false;
            statusEl.textContent = 'Ready - Paint watermark area';
        };

        img.onerror = function(e) {
            console.error('Image load failed:', e);
            statusEl.textContent = 'Failed to load frame - check IOPaint at :8080';
            alert('Failed to load video frame. Make sure IOPaint is running on port 8080.');
        };

        var url = data.frame_url + '?t=' + Date.now();
        console.log('Loading frame from:', url);
        img.src = url;

    } catch(e) {
        console.error('Upload error:', e);
        statusEl.textContent = 'Upload error: ' + e.message;
    }
}

// ===== MOUSE EVENTS =====
canvas.addEventListener('mousedown', function(e) {
    if (!frameImage) return;
    isDrawing = true;
    applyBrush(e);
});

canvas.addEventListener('mousemove', function(e) {
    if (!isDrawing || !frameImage) return;
    applyBrush(e);
});

document.addEventListener('mouseup', function() { isDrawing = false; });

function applyBrush(e) {
    var rect = canvas.getBoundingClientRect();
    // Convert screen coords to canvas internal coords
    var sx = canvas.width / rect.width;
    var sy = canvas.height / rect.height;
    var cx = Math.floor((e.clientX - rect.left) * sx);
    var cy = Math.floor((e.clientY - rect.top) * sy);
    drawOnMask(cx, cy, tool === 'eraser');
    redrawCanvas();
}

// ===== TOUCH SUPPORT =====
canvas.addEventListener('touchstart', function(e) {
    e.preventDefault();
    if (!frameImage) return;
    isDrawing = true;
    applyTouch(e);
});
canvas.addEventListener('touchmove', function(e) {
    e.preventDefault();
    if (!isDrawing || !frameImage) return;
    applyTouch(e);
});
canvas.addEventListener('touchend', function() { isDrawing = false; });

function applyTouch(e) {
    var rect = canvas.getBoundingClientRect();
    var sx = canvas.width / rect.width;
    var sy = canvas.height / rect.height;
    var t = e.touches[0];
    var cx = Math.floor((t.clientX - rect.left) * sx);
    var cy = Math.floor((t.clientY - rect.top) * sy);
    drawOnMask(cx, cy, tool === 'eraser');
    redrawCanvas();
}

// ===== KEYBOARD =====
document.addEventListener('keydown', function(e) {
    if (e.key === 'b' || e.key === 'B') { setTool('brush'); }
    if (e.key === 'e' || e.key === 'E') { setTool('eraser'); }
    if (e.key === '[') {
        brushSize = Math.max(5, brushSize - 5);
        document.getElementById('brushSize').value = brushSize;
        updateBrushSize();
    }
    if (e.key === ']') {
        brushSize = Math.min(200, brushSize + 5);
        document.getElementById('brushSize').value = brushSize;
        updateBrushSize();
    }
    if (e.key === 'c' && e.ctrlKey) { e.preventDefault(); clearMask(); }
});

window.addEventListener('resize', resizeCanvas);

// ===== CLEAR MASK =====
function clearMask() {
    if (!maskData) return;
    for (var i = 3; i < maskData.data.length; i += 4) maskData.data[i] = 0;
    redrawCanvas();
}

// ===== START PROCESSING =====
async function startProcess() {
    if (!maskData || !frameImage) return;

    // Check mask has content
    var hasMask = false;
    for (var i = 3; i < maskData.data.length && i < maskData.data.length; i += 4) {
        if (maskData.data[i] > 128) { hasMask = true; break; }
    }
    if (!hasMask) { alert('Please paint over the watermark area first!'); return; }

    var btn = document.getElementById('btnProcess');
    var statusEl = document.getElementById('status');
    btn.disabled = true;
    btn.textContent = 'Processing...';
    statusEl.textContent = 'Starting...';

    // Convert mask to base64 PNG
    var tempCanvas = document.createElement('canvas');
    tempCanvas.width = canvas.width;
    tempCanvas.height = canvas.height;
    var tctx = tempCanvas.getContext('2d');
    tctx.putImageData(maskData, 0, 0);
    var maskB64 = tempCanvas.toDataURL('image/png');

    try {
        var resp = await fetch('/api/process', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({filename: videoFilename, mask: maskB64})
        });
        var data = await resp.json();
        if (data.error) { alert('Error: ' + data.error); resetBtn(); return; }

        // SSE progress
        var evt = new EventSource('/api/progress/' + data.job_id);
        evt.onmessage = function(e) {
            var p = JSON.parse(e.data);
            document.getElementById('progFill').style.width = p.pct + '%';
            document.getElementById('progText').textContent =
                p.current + '/' + p.total + ' frames  OK:' + p.ok + '  Fail:' + p.fail;
            statusEl.textContent = 'Processing ' + p.pct + '%';
            if (p.pct >= 100) {
                evt.close();
                statusEl.textContent = 'Done! Saved: output/' + data.output;
                document.getElementById('progText').textContent = 'Done -> output/' + data.output;
                resetBtn();
            }
        };
        evt.onerror = function() { evt.close(); resetBtn(); };
    } catch(e) {
        alert('Request failed: ' + e);
        resetBtn();
    }
}

function resetBtn() {
    var btn = document.getElementById('btnProcess');
    btn.disabled = false;
    btn.textContent = 'Start Remove Watermark';
}
</script>
</body>
</html>
"""

# ===== API ROUTES =====

@app.get("/", response_class=HTMLResponse)
async def index():
    return HTML

@app.post("/api/upload")
async def upload_video(video: UploadFile = File(...)):
    try:
        filename = f"{uuid.uuid4().hex}_{video.filename}"
        filepath = UPLOAD_DIR / filename
        content = await video.read()
        filepath.write_bytes(content)

        cap = cv2.VideoCapture(str(filepath))
        if not cap.isOpened():
            return JSONResponse({"error": "Cannot open video file"})

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        ret, frame = cap.read()
        cap.release()
        if not ret:
            return JSONResponse({"error": "Cannot read video frame"})

        # Save first frame
        frame_path = UPLOAD_DIR / f"{filename}_frame.jpg"
        imwrite_safe(str(frame_path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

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
    frame_path = UPLOAD_DIR / f"{filename}_frame.jpg"
    if not frame_path.exists():
        return JSONResponse({"error": "Frame not found"}, status_code=404)
    return Response(frame_path.read_bytes(), media_type="image/jpeg")

@app.post("/api/process")
async def process_video(request: Request):
    try:
        body = await request.json()
        filename = body["filename"]
        mask_b64 = body["mask"]

        if filename not in video_cache:
            return JSONResponse({"error": "Video not found, re-upload"}, status_code=400)

        info = video_cache[filename]
        input_video = info["path"]
        width, height = info["width"], info["height"]
        fps = info["fps"]
        total_frames = info["frames"]

        # Decode mask
        mask_b64_data = mask_b64.split(",", 1)[-1]
        mask_bytes = base64.b64decode(mask_b64_data)
        mask_arr = np.frombuffer(mask_bytes, np.uint8)
        mask_img = cv2.imdecode(mask_arr, cv2.IMREAD_GRAYSCALE)

        if mask_img is None:
            return JSONResponse({"error": "Mask decode failed"}, status_code=400)
        if mask_img.shape[:2] != (height, width):
            mask_img = cv2.resize(mask_img, (width, height))

        # Binarize mask
        _, mask_img = cv2.threshold(mask_img, 32, 255, cv2.THRESH_BINARY)

        output_video = str(OUTPUT_DIR / f"{Path(filename).stem}_clean.mp4")
        job_id = uuid.uuid4().hex[:12]
        current_job["running"] = True
        current_job["progress"] = 0
        current_job["total"] = total_frames
        current_job["msg"] = json.dumps({"current": 0, "total": total_frames, "pct": 0, "ok": 0, "fail": 0})

        def bg_process():
            try:
                _process_frames(input_video, output_video, mask_img, fps, total_frames)
            finally:
                current_job["running"] = False

        threading.Thread(target=bg_process, daemon=True).start()
        return {"job_id": job_id, "output": str(Path(output_video).name), "output_dir": str(OUTPUT_DIR)}

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

def _process_frames(input_video, output_video, mask_img, fps, total_frames):
    cap = cv2.VideoCapture(input_video)
    frame_dir = tempfile.mkdtemp(prefix="vwr_")
    ok = 0
    fail = 0

    for i in range(total_frames):
        ret, frame = cap.read()
        if not ret:
            break

        result = call_inpaint(frame, mask_img)
        out_path = os.path.join(frame_dir, f"f{i:08d}.png")
        if result is not None:
            imwrite_safe(out_path, result)
            ok += 1
        else:
            imwrite_safe(out_path, frame)
            fail += 1

        pct = int((i + 1) / total_frames * 100)
        current_job["progress"] = pct
        current_job["msg"] = json.dumps({
            "current": i + 1, "total": total_frames,
            "pct": pct, "ok": ok, "fail": fail
        })

    cap.release()
    _compose_ffmpeg(input_video, output_video, frame_dir, fps, total_frames)
    shutil.rmtree(frame_dir, ignore_errors=True)

    current_job["progress"] = 100
    current_job["msg"] = json.dumps({
        "current": total_frames, "total": total_frames,
        "pct": 100, "ok": ok, "fail": fail
    })

@app.get("/api/progress/{job_id}")
async def stream_progress(job_id: str):
    async def generate():
        last_pct = -1
        while True:
            pct = current_job["progress"]
            if pct != last_pct:
                last_pct = pct
                yield f"data: {current_job['msg']}\n\n"
            if pct >= 100:
                break
            if not current_job.get("running"):
                break
            await asyncio.sleep(0.5)
    return StreamingResponse(generate(), media_type="text/event-stream")

def call_inpaint(frame_bgr, mask):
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
    frames_pattern = os.path.join(frame_dir, "f%08d.png")
    audio_temp = os.path.join(frame_dir, "audio.aac")

    subprocess.run([
        "ffmpeg", "-y", "-i", input_video,
        "-vn", "-acodec", "aac",
        "-t", str(total_frames / fps),
        audio_temp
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

# ===== STARTUP =====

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
    except:
        pass

    # Auto-start IOPaint if needed
    if not check_iopaint():
        print("\n[!] IOPaint not running, auto-starting...")
        iopaint_exe = str(SCRIPT_DIR / "iopaint_env" / "Scripts" / "iopaint.exe")
        subprocess.Popen(
            [iopaint_exe, "start", "--model=lama", "--device=cuda", "--port=8080"],
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )
        print("   Waiting for IOPaint...", end="", flush=True)
        for i in range(40):
            time.sleep(2)
            print(".", end="", flush=True)
            if check_iopaint():
                print(" OK!")
                break
        else:
            print("\n   Timeout! Please manually run StartIOPaint.bat first")
            try:
                input("Press Enter to exit...")
            except EOFError:
                pass
            return

    print("\n" + "=" * 54)
    print("  Video Watermark Remover - Interactive Web Tool")
    print("=" * 54)
    print(f"\n  Open: http://127.0.0.1:{PORT}")
    print("  Ctrl+C to stop\n")

    webbrowser.open(f"http://127.0.0.1:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")

if __name__ == "__main__":
    main()
