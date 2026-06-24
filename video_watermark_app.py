"""
视频水印去除 — 交互式 Web 工具 (v3)
=====中文界面 + 时间轴拖动 + GPU加速=====
双击 视频去水印.bat 启动
"""

import io, os, sys, json, base64, subprocess
import tempfile, shutil, uuid, asyncio, threading, time
from pathlib import Path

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
    ext = os.path.splitext(str(path))[1]
    ok, buf = cv2.imencode(ext, img, params or [])
    if ok:
        Path(path).write_bytes(buf.tobytes())
    return ok

current_job = {"running": False, "progress": 0, "total": 0, "msg": "{}"}
video_cache = {}

# ==== v4: 多次编辑状态 ====
PROCESSED_DIR = SCRIPT_DIR / "processed_frames"
PROCESSED_DIR.mkdir(exist_ok=True)
# frame_overrides[filename][frame_num] = [(edit_id, png_path), ...]  堆栈，最新编辑在最后
frame_overrides: dict = {}
# session_edits[filename] = [{id, start_frame, end_frame, start_time, end_time, timestamp, frame_count}]
session_edits: dict = {}
# 按 job_id 隔离的进度跟踪
apply_jobs: dict = {}
export_jobs: dict = {}

def _init_session(filename):
    """确保编辑会话存在"""
    if filename not in frame_overrides:
        frame_overrides[filename] = {}
    if filename not in session_edits:
        session_edits[filename] = []
    store_dir = PROCESSED_DIR / Path(filename).stem
    store_dir.mkdir(exist_ok=True)
    return store_dir

def _apply_frames(input_video, mask_img, fps, start_frame, end_frame,
                  filename, edit_id, store_dir, job_id):
    """处理帧写入持久目录，逐帧更新 frame_overrides"""
    cap = cv2.VideoCapture(input_video)
    total = end_frame - start_frame
    ok = 0; fail = 0
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    for i in range(total):
        ret, frame = cap.read()
        if not ret: break
        result = call_inpaint(frame, mask_img)
        fn = start_frame + i
        out_path = str(store_dir / f"frame_{fn:08d}.png")
        if result is not None:
            imwrite_safe(out_path, result); ok += 1
        else:
            imwrite_safe(out_path, frame); fail += 1
        if fn not in frame_overrides[filename]:
            frame_overrides[filename][fn] = []
        frame_overrides[filename][fn].append((edit_id, out_path))
        pct = int((i + 1) / total * 100)
        apply_jobs[job_id]["progress"] = pct
        apply_jobs[job_id]["msg"] = json.dumps({"current": i+1, "total": total, "pct": pct, "ok": ok, "fail": fail})
    cap.release()
    apply_jobs[job_id]["progress"] = 100
    apply_jobs[job_id]["msg"] = json.dumps({"current": total, "total": total, "pct": 100, "ok": ok, "fail": fail})
    apply_jobs[job_id]["running"] = False

def _compose_export(input_video, output_video, filename, width, height, fps, total_frames, job_id):
    """合成最终视频：有 override 用 override，否则读原始帧"""
    compose_dir = tempfile.mkdtemp(prefix="vwr_export_")
    overrides = frame_overrides.get(filename, {})
    cap = cv2.VideoCapture(input_video)
    ok = 0; fail = 0
    for fn in range(total_frames):
        if fn in overrides and len(overrides[fn]) > 0:
            src = overrides[fn][-1][1]
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(compose_dir, f"f{fn:08d}.png"))
                ok += 1
                if fn % 30 == 0:
                    pct = int((fn + 1) / total_frames * 100)
                    export_jobs[job_id]["progress"] = pct
                    export_jobs[job_id]["msg"] = json.dumps({"current": fn+1, "total": total_frames, "pct": pct, "ok": ok, "fail": fail})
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
            export_jobs[job_id]["progress"] = pct
            export_jobs[job_id]["msg"] = json.dumps({"current": fn+1, "total": total_frames, "pct": pct, "ok": ok, "fail": fail})
    cap.release()
    # FFmpeg 合成
    frames_pattern = os.path.join(compose_dir, "f%08d.png")
    audio_temp = os.path.join(compose_dir, "audio.aac")
    dur = total_frames / fps
    subprocess.run(["ffmpeg","-y","-i",input_video,"-t",str(dur),"-vn","-acodec","aac",audio_temp], capture_output=True)
    has_audio = os.path.exists(audio_temp) and os.path.getsize(audio_temp) > 100
    cmd = ["ffmpeg","-y","-framerate",str(fps),"-i",frames_pattern]
    if has_audio: cmd += ["-i",audio_temp]
    cmd += ["-c:v","libx264","-pix_fmt","yuv420p","-crf","18","-preset","medium","-frames:v",str(total_frames)]
    if has_audio: cmd += ["-c:a","aac","-shortest","-map","0:v:0","-map","1:a:0"]
    else: cmd += ["-an"]
    cmd.append(output_video)
    subprocess.run(cmd, capture_output=True)
    shutil.rmtree(compose_dir, ignore_errors=True)
    export_jobs[job_id]["progress"] = 100
    export_jobs[job_id]["msg"] = json.dumps({"current": total_frames, "total": total_frames, "pct": 100, "ok": ok, "fail": fail})
    export_jobs[job_id]["running"] = False

app = FastAPI(title="Video Watermark Remover")

# ==================== 前端 HTML (v4: 多次编辑) ====================
HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>视频水印去除工具</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Microsoft YaHei',sans-serif;background:#1a1a2e;color:#eee;min-height:100vh;overflow:hidden}
/* 顶部栏 */
.topbar{background:#16213e;padding:8px 20px;display:flex;align-items:center;gap:14px;border-bottom:2px solid #0f3460;height:48px}
.topbar h1{font-size:17px;color:#e94560;white-space:nowrap}
.topbar .tag{font-size:10px;background:#0f3460;padding:2px 8px;border-radius:10px;color:#aaa;white-space:nowrap}
.topbar .status{font-size:12px;color:#4ecca3;flex:1;text-align:right}
/* 主布局 */
.main{display:flex;height:calc(100vh - 48px)}
/* 左侧控制面板 */
.panel{width:260px;min-width:260px;background:#16213e;padding:12px;display:flex;flex-direction:column;gap:10px;overflow-y:auto;border-right:1px solid #0f3460}
.panel label{font-size:11px;color:#888;text-transform:uppercase;letter-spacing:1px;font-weight:bold;margin-top:2px}
/* 右侧画布区+时间轴 */
.right-area{flex:1;display:flex;flex-direction:column;background:#1e1e36}
.canvas-area{flex:1;display:flex;align-items:center;justify-content:center;position:relative;overflow:hidden;min-height:200px}
canvas{border:1px solid #555;cursor:crosshair;background:#fff;display:block}
.placeholder{color:#777;font-size:15px;text-align:center;pointer-events:none;position:absolute}
/* 底部时间轴 */
.timeline-box{background:#16213e;border-top:2px solid #0f3460;padding:10px 20px 14px;display:flex;flex-direction:column;gap:6px}
.timeline-box.hidden{display:none}
.timeline-row{display:flex;align-items:center;gap:10px}
.timeline-row input[type=range]{flex:1;accent-color:#e94560}
.timeline-time{font-size:11px;color:#aaa;min-width:50px;text-align:center}
.timeline-range-row{display:flex;align-items:center;gap:8px;font-size:11px;color:#888}
.timeline-range-row input{width:65px;padding:3px 6px;background:#1a1a2e;border:1px solid #444;border-radius:4px;color:#eee;font-size:11px;text-align:center}
.timeline-range-row span{color:#666}
.btn-go{background:#e94560;color:#fff;border:none;padding:4px 12px;border-radius:4px;font-size:11px;cursor:pointer}
.current-time-label{font-size:13px;color:#e94560;font-weight:bold}
/* 通用组件 */
.btn{width:100%;padding:9px;border:none;border-radius:7px;font-size:13px;cursor:pointer;font-weight:bold;transition:.15s}
.btn-primary{background:#e94560;color:#fff}.btn-primary:hover{background:#ff6b81}.btn-primary:disabled{background:#444;color:#888;cursor:not-allowed}
.toolbar{display:flex;flex-wrap:wrap;gap:4px}
.toolbar button{padding:5px 10px;border:1px solid #444;background:#1a1a2e;color:#ccc;border-radius:5px;cursor:pointer;font-size:11px;transition:.15s}
.toolbar button:hover{background:#0f3460;border-color:#e94560}
.toolbar button.active{background:#e94560;color:#fff;border-color:#e94560}
input[type=range]{accent-color:#e94560}
input[type=file]{width:100%;padding:7px;background:#1a1a2e;border:1px dashed #555;border-radius:5px;color:#ccc;font-size:11px;cursor:pointer}
input[type=file]:hover{border-color:#e94560}
.progress-bar{width:100%;height:5px;background:#0f3460;border-radius:3px;overflow:hidden;margin-top:2px}
.progress-fill{height:100%;background:#e94560;width:0%;transition:width .3s}
.info-row{display:flex;justify-content:space-between;font-size:11px;color:#888}
.tip{font-size:10px;color:#777;line-height:1.5;margin-top:2px}
</style>
</head>
<body>

<div class="topbar">
    <h1>🎬 视频水印去除工具 v4</h1>
    <span class="tag">多次编辑版</span>
    <span style="flex:1"></span>
    <span class="status" id="status">📂 请上传视频文件</span>
</div>

<div class="main">
    <!-- ===== 左侧面板 ===== -->
    <div class="panel">
        <label>📁 视频文件</label>
        <input type="file" id="videoFile" accept="video/*" onchange="loadVideo(this)">

        <div class="info-row"><span>分辨率</span><span id="infoRes">-</span></div>
        <div class="info-row"><span>帧率</span><span id="infoFps">-</span></div>
        <div class="info-row"><span>总帧数</span><span id="infoFrames">-</span></div>
        <div class="info-row"><span>时长</span><span id="infoDuration">-</span></div>

        <label>🖌️ 绘制工具</label>
        <div class="toolbar">
            <button id="btnBrush" class="active" onclick="setTool('brush')">🖊 画笔</button>
            <button id="btnEraser" onclick="setTool('eraser')">◻ 橡皮</button>
            <button onclick="clearMask()">🗑 清除遮罩</button>
        </div>
        <span style="font-size:10px;color:#888">画笔大小: <span id="sizeVal" style="color:#e94560">40</span> 像素</span>
        <input type="range" id="brushSize" min="5" max="200" value="40" oninput="updateBrushSize()">

        <label>🎯 处理范围</label>
        <div style="display:flex;gap:4px;align-items:center;font-size:11px;color:#888">
            <span>从</span><input id="rangeStart" value="0" style="width:55px;padding:3px 5px;background:#1a1a2e;border:1px solid #444;border-radius:4px;color:#eee;font-size:11px;text-align:center">
            <span>秒到</span><input id="rangeEnd" value="" style="width:55px;padding:3px 5px;background:#1a1a2e;border:1px solid #444;border-radius:4px;color:#eee;font-size:11px;text-align:center">
            <span>秒</span>
        </div>
        <div style="font-size:10px;color:#666">留空=处理整段视频</div>

        <button class="btn btn-primary" id="btnApply" onclick="applyEdit()" disabled>🎯 应用到片段</button>
        <button class="btn" id="btnExport" onclick="exportVideo()" disabled style="background:#0f3460;color:#4ecca3">📦 导出完整视频</button>
        <button class="btn" id="btnReset" onclick="resetEdits()" disabled style="background:#2a1a1a;color:#e94560;font-size:11px;padding:5px">🗑 清除所有编辑</button>

        <div class="progress-bar"><div class="progress-fill" id="progFill"></div></div>
        <div class="progress-text" id="progText" style="font-size:11px;color:#888;text-align:center">等待开始...</div>

        <label style="margin-top:4px">📋 编辑历史</label>
        <div id="editHistoryList" style="font-size:10px;color:#888;max-height:160px;overflow-y:auto">
            <span style="color:#555">暂无编辑记录</span>
        </div>

        <div class="tip">
            <strong>使用说明：</strong><br>
            ① 上传视频 → 拖动时间轴<br>
            ② 用画笔涂抹水印区域<br>
            ③ 设置处理范围 → 点「应用到片段」<br>
            ④ 移动到其他位置，重复②③<br>
            ⑤ 拖动时间轴预览所有编辑<br>
            ⑥ 满意后点「导出完整视频」<br><br>
            <strong>快捷键：</strong>
            空格=播放  Tab=看原图  B=画笔  E=橡皮<br>
            ← → =逐帧  [ / ] =调大小  Ctrl+C=清除
        </div>
    </div>

    <!-- ===== 右侧：画布 + 时间轴 ===== -->
    <div class="right-area">
        <div class="canvas-area" id="canvasContainer">
            <canvas id="canvas"></canvas>
            <div class="placeholder" id="placeholder">📂 请在左侧上传视频文件</div>
        </div>

        <!-- 时间轴 -->
        <div class="timeline-box hidden" id="timelineBox">
            <!-- 当前时间 -->
            <div style="display:flex;align-items:center;gap:10px">
                <span style="font-size:11px;color:#888">当前帧时刻:</span>
                <span class="current-time-label" id="currentTimeLabel">00:00.0</span>
                <button id="btnPlay" class="btn-go" onclick="togglePlay()" style="font-size:14px;padding:4px 14px;min-width:60px">▶ 播放</button>
            </div>
            <!-- 滑动条 -->
            <div class="timeline-row">
                <span class="timeline-time">00:00</span>
                <input type="range" id="timelineSlider" min="0" max="100" value="0" step="0.1" oninput="onTimelineScrub(this.value)">
                <span class="timeline-time" id="endTimeLabel">00:00</span>
            </div>
            <!-- 跳转按钮 -->
            <div style="display:flex;gap:8px;align-items:center">
                <button class="btn-go" onclick="seekToPercent(0)">⏮ 开头</button>
                <button class="btn-go" onclick="seekRelative(-1)">⏪ -1秒</button>
                <button class="btn-go" onclick="seekRelative(1)">⏩ +1秒</button>
                <button class="btn-go" onclick="seekToPercent(100)">⏭ 结尾</button>
                <span style="flex:1"></span>
                <button class="btn-go" onclick="setRangeFromCurrent()" style="background:#0f3460">📍 设为起始</button>
                <button class="btn-go" onclick="setRangeEndFromCurrent()" style="background:#0f3460">📍 设为结尾</button>
            </div>
            <!-- 已处理片段色条 -->
            <div id="timelineSegments" style="position:relative;height:6px;background:#1a1a2e;border-radius:3px;overflow:hidden;margin-top:2px">
                <div id="segmentBar" style="position:absolute;top:0;left:0;height:100%;width:100%"></div>
            </div>
        </div>
    </div>
</div>

<script>
// ==================== 全局状态 ====================
var tool = 'brush';
var brushSize = 40;
var isDrawing = false;
var maskData = null;         // 遮罩 ImageData
var frameImage = null;       // 当前显示的帧图片
var videoFilename = '';      // 服务端文件名
var videoDuration = 0;       // 视频总时长(秒)
var videoFps = 0;
var videoFrames = 0;
var currentTime = 0;         // 当前显示帧的时间(秒)
var canvas = document.getElementById('canvas');
var ctx = canvas.getContext('2d');
var showMask = true;          // 空格键切换：是否显示遮罩
var mouseX = -1, mouseY = -1; // 当前鼠标在canvas内部坐标
// v4: 多次编辑状态
var edits = [];
var hasEdits = false;
var isApplying = false;
var isExporting = false;
var isPlaying = false;        // 是否正在播放
var playbackTimer = null;     // 播放定时器

// 初始画布
canvas.width = 640; canvas.height = 360;
ctx.fillStyle = '#f0f0f0'; ctx.fillRect(0,0,640,360);
ctx.fillStyle = '#aaa'; ctx.font = '15px "Microsoft YaHei",sans-serif';
ctx.textAlign = 'center'; ctx.fillText('请先上传视频文件', 320, 180);
resizeCanvas();

// ==================== 工具 ====================
function updateBrushSize(){
    brushSize = parseInt(document.getElementById('brushSize').value);
    document.getElementById('sizeVal').textContent = brushSize;
}
function setTool(t){
    tool = t;
    document.getElementById('btnBrush').classList.toggle('active', t==='brush');
    document.getElementById('btnEraser').classList.toggle('active', t==='eraser');
    canvas.style.cursor = t==='brush' ? 'crosshair' : 'cell';
}

// ==================== 画布自适应 ====================
function resizeCanvas(){
    var c = document.getElementById('canvasContainer');
    if(!c.clientWidth || !c.clientHeight) return;
    var s = Math.min(c.clientWidth*0.92/canvas.width, c.clientHeight*0.92/canvas.height, 1.0);
    if(s<=0.01) s=0.5;
    canvas.style.width = Math.round(canvas.width*s) + 'px';
    canvas.style.height = Math.round(canvas.height*s) + 'px';
}

// ==================== 绘制 ====================
function redrawCanvas(){
    ctx.clearRect(0,0,canvas.width,canvas.height);
    ctx.fillStyle='#fff'; ctx.fillRect(0,0,canvas.width,canvas.height);
    if(frameImage) ctx.drawImage(frameImage, 0, 0);
    // 遮罩叠加（空格键按下时隐藏）
    if(maskData && showMask){
        var o = document.createElement('canvas'); o.width=canvas.width; o.height=canvas.height;
        o.getContext('2d').putImageData(maskData,0,0);
        ctx.save(); ctx.globalAlpha=0.45; ctx.drawImage(o,0,0); ctx.restore();
    }
    // 帧号标注（右上角）
    if(frameImage){
        ctx.save();
        ctx.fillStyle='rgba(0,0,0,0.55)'; ctx.fillRect(canvas.width-155,2,153,28);
        ctx.fillStyle='#fff'; ctx.font = '13px "Microsoft YaHei",sans-serif';
        ctx.textAlign='right'; ctx.fillText('帧 '+Math.floor(currentTime*videoFps)+' / '+formatTime(currentTime), canvas.width-8, 22);
        ctx.restore();
    }
    // 画笔预览圈（鼠标在画布上但未绘制时）
    if(frameImage && !isDrawing && mouseX>=0 && mouseY>=0){
        ctx.save();
        ctx.strokeStyle='rgba(233,69,96,0.7)'; ctx.lineWidth=2;
        ctx.beginPath(); ctx.arc(mouseX, mouseY, brushSize/2, 0, Math.PI*2);
        ctx.stroke();
        ctx.restore();
    }
    // 空格键提示（隐藏遮罩时）
    if(!showMask && frameImage){
        ctx.save();
        ctx.fillStyle='rgba(0,0,0,0.55)'; ctx.fillRect(4,canvas.height-28,140,24);
        ctx.fillStyle='#4ecca3'; ctx.font='12px "Microsoft YaHei",sans-serif';
        ctx.textAlign='left'; ctx.fillText('🔍 原始画面 (Tab查看)', 10, canvas.height-10);
        ctx.restore();
    }
}

function drawOnMask(cx, cy, erase){
    if(!maskData) return;
    var r=Math.floor(brushSize/2), w=canvas.width, h=canvas.height, d=maskData.data;
    for(var dy=-r; dy<=r; dy++){
        for(var dx=-r; dx<=r; dx++){
            if(dx*dx+dy*dy>r*r) continue;
            var px=cx+dx, py=cy+dy;
            if(px<0||px>=w||py<0||py>=h) continue;
            d[(py*w+px)*4+3] = erase ? 0 : 255;
        }
    }
}

// ==================== 加载视频 ====================
async function loadVideo(input){
    var f = input.files[0]; if(!f) return;
    document.getElementById('status').textContent = '⏳ 上传视频中...';

    var fd = new FormData(); fd.append('video', f);
    try{
        var resp = await fetch('/api/upload', {method:'POST', body:fd});
        var d = await resp.json();
        if(d.error){ alert('上传失败: '+d.error); return; }

        videoFilename = d.filename;
        videoDuration = d.duration;
        videoFps = d.fps;
        videoFrames = d.frames;
        document.getElementById('infoRes').textContent = d.width + ' x ' + d.height;
        document.getElementById('infoFps').textContent = d.fps.toFixed(2) + ' fps';
        document.getElementById('infoFrames').textContent = d.frames + ' 帧';
        var durStr = formatTime(d.duration);
        document.getElementById('infoDuration').textContent = durStr;

        // 初始化时间轴
        var slider = document.getElementById('timelineSlider');
        slider.max = d.duration;
        slider.value = 0;
        document.getElementById('endTimeLabel').textContent = durStr;
        document.getElementById('rangeEnd').value = durStr;
        document.getElementById('timelineBox').classList.remove('hidden');

        // 加载首帧
        await seekToTime(0);

        document.getElementById('btnApply').disabled = false;
        document.getElementById('status').textContent = '✅ 就绪 — 请在水印区域涂抹标记';
        refreshEditHistory();
    }catch(e){
        console.error('Upload error:', e);
        document.getElementById('status').textContent = '❌ 上传失败: '+e.message;
        alert('上传失败: '+e.message);
    }
}

// ==================== 时间轴 ====================
function formatTime(sec){
    var m=Math.floor(sec/60), s=Math.floor(sec%60), ms=Math.floor((sec%1)*10);
    return String(m).padStart(2,'0')+':'+String(s).padStart(2,'0')+'.'+ms;
}

function onTimelineScrub(val){
    if(isPlaying) pausePlayback();
    seekToTime(parseFloat(val));
}

async function seekToTime(t){
    t = Math.max(0, Math.min(t, videoDuration));
    currentTime = t;
    document.getElementById('timelineSlider').value = t;
    document.getElementById('currentTimeLabel').textContent = formatTime(t);
    document.getElementById('status').textContent = '⏳ 加载第 '+formatTime(t)+' 帧...';

    var img = new Image();
    img.onload = function(){
        frameImage = img;
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        // 如果还没有遮罩就创建新的；如果有就保留（水印位置不变）
        if(!maskData || maskData.width != canvas.width || maskData.height != canvas.height){
            maskData = ctx.createImageData(canvas.width, canvas.height);
            for(var i=3; i<maskData.data.length; i+=4) maskData.data[i]=0;
        }
        redrawCanvas();
        resizeCanvas();
        document.getElementById('placeholder').style.display = 'none';
        canvas.style.display = 'block';
        document.getElementById('status').textContent = '✅ 当前帧: '+formatTime(t);
    };
    img.onerror = function(e){
        console.error('Frame load error at '+t+'s:', e);
        document.getElementById('status').textContent = '❌ 加载帧失败 — 请确认 IOPaint 在 :8080 运行';
    };
    img.src = '/api/seek/'+videoFilename+'/'+t+'?t='+Date.now();
}

function seekToPercent(pct){
    if(isPlaying) pausePlayback();
    seekToTime(videoDuration * pct / 100);
}
function seekRelative(dt){
    if(isPlaying) pausePlayback();
    seekToTime(currentTime + dt);
}
function setRangeFromCurrent(){
    document.getElementById('rangeStart').value = formatTime(currentTime);
    document.getElementById('status').textContent = '📍 起始时间设为: '+formatTime(currentTime);
}
function setRangeEndFromCurrent(){
    document.getElementById('rangeEnd').value = formatTime(currentTime);
    document.getElementById('status').textContent = '📍 结束时间设为: '+formatTime(currentTime);
}

// ==================== 播放控制 ====================
function togglePlay(){
    if(!frameImage){ return; }
    if(isPlaying){ pausePlayback(); }
    else { startPlayback(); }
}
function startPlayback(){
    if(isPlaying) return;
    isPlaying = true;
    document.getElementById('btnPlay').textContent = '⏸ 暂停';
    document.getElementById('btnPlay').style.background = '#e94560';
    if(currentTime >= videoDuration - 0.05){ seekToTime(0); }
    var interval = Math.round(1000 / videoFps);
    if(interval < 30) interval = 33;
    playbackTimer = setInterval(function(){
        if(!isPlaying){ return; }
        var nextTime = currentTime + 0.033;
        if(nextTime >= videoDuration - 0.03){
            pausePlayback();
            seekToTime(0);
            document.getElementById('status').textContent = '⏹ 播放结束';
            return;
        }
        seekToTime(nextTime);
    }, interval);
}
function pausePlayback(){
    isPlaying = false;
    clearInterval(playbackTimer);
    playbackTimer = null;
    document.getElementById('btnPlay').textContent = '▶ 播放';
    document.getElementById('btnPlay').style.background = '';
}
function stepFrame(delta){
    // 前进/后退 1 帧
    pausePlayback();
    var frameNum = Math.round(currentTime * videoFps) + delta;
    frameNum = Math.max(0, Math.min(frameNum, videoFrames - 1));
    seekToTime(frameNum / videoFps);
}

// ==================== 鼠标涂抹 ====================
function canvasCoords(e){
    var rect = canvas.getBoundingClientRect();
    var sx = canvas.width / rect.width;
    var sy = canvas.height / rect.height;
    return {x: Math.floor((e.clientX - rect.left) * sx), y: Math.floor((e.clientY - rect.top) * sy)};
}
canvas.addEventListener('mousedown', function(e){
    if(!frameImage) return;
    isDrawing = true;
    applyBrush(e);
});
canvas.addEventListener('mousemove', function(e){
    // 始终跟踪鼠标位置（画笔预览）
    var p = canvasCoords(e);
    mouseX = p.x; mouseY = p.y;
    if(!frameImage) return;
    if(isDrawing){ applyBrush(e); return; }
    redrawCanvas();  // 重绘以更新预览圈
});
canvas.addEventListener('mouseleave', function(){
    mouseX = -1; mouseY = -1;
    if(frameImage) redrawCanvas();
});
document.addEventListener('mouseup', function(){ isDrawing = false; });

function applyBrush(e){
    var p = canvasCoords(e);
    drawOnMask(p.x, p.y, tool==='eraser');
    redrawCanvas();
}

// 触摸
canvas.addEventListener('touchstart', function(e){ e.preventDefault(); if(!frameImage)return; isDrawing=true; applyTouch(e); });
canvas.addEventListener('touchmove', function(e){ e.preventDefault(); if(!isDrawing||!frameImage)return; applyTouch(e); });
canvas.addEventListener('touchend', function(){ isDrawing=false; mouseX=-1;mouseY=-1; redrawCanvas(); });
function applyTouch(e){
    var p = canvasCoords(e.touches[0]);
    drawOnMask(p.x, p.y, tool==='eraser'); redrawCanvas();
}

// 快捷键
document.addEventListener('keydown', function(e){
    if(e.key=='b'||e.key=='B'){ e.preventDefault(); setTool('brush'); }
    if(e.key=='e'||e.key=='E'){ e.preventDefault(); setTool('eraser'); }
    if(e.key=='['){ brushSize=Math.max(5,brushSize-5); document.getElementById('brushSize').value=brushSize; updateBrushSize(); }
    if(e.key==']'){ brushSize=Math.min(200,brushSize+5); document.getElementById('brushSize').value=brushSize; updateBrushSize(); }
    if(e.key=='c'&&e.ctrlKey){ e.preventDefault(); clearMask(); }
    if(e.key=='ArrowRight'){ e.preventDefault(); stepFrame(1); }        // 右键：前进1帧
    if(e.key=='ArrowLeft'){ e.preventDefault(); stepFrame(-1); }        // 左键：后退1帧
    if(e.key==' '){ e.preventDefault(); togglePlay(); }                  // 空格：播放/暂停
    if(e.key=='Tab'){ e.preventDefault(); showMask=false; if(frameImage) redrawCanvas(); }  // Tab：隐藏遮罩
});
document.addEventListener('keyup', function(e){
    if(e.key=='Tab'){ showMask=true; if(frameImage) redrawCanvas(); }    // 松开Tab：恢复遮罩
});
window.addEventListener('resize', resizeCanvas);

// ==================== 清除遮罩 ====================
function clearMask(){
    if(!maskData) return;
    for(var i=3; i<maskData.data.length; i+=4) maskData.data[i]=0;
    redrawCanvas();
}

// ==================== 开始处理 ====================
function parseTimeToSec(str){
    str = str.trim(); if(!str) return null;
    // 支持 mm:ss 或纯秒数
    if(str.indexOf(':')>=0){
        var parts=str.split(':');
        if(parts.length==2) return parseInt(parts[0])*60 + parseFloat(parts[1]);
        if(parts.length==3) return parseInt(parts[0])*3600 + parseInt(parts[1])*60 + parseFloat(parts[2]);
    }
    return parseFloat(str);
}

// ==================== v4: 应用编辑、导出、撤销 ====================

// 构建遮罩 PNG data URI（共用）
function buildMaskB64(){
    var tmp=document.createElement('canvas'); tmp.width=canvas.width; tmp.height=canvas.height;
    var tctx=tmp.getContext('2d');
    tctx.fillStyle='#000'; tctx.fillRect(0,0,tmp.width,tmp.height);
    var visMask = tctx.createImageData(tmp.width, tmp.height);
    for(var i=0; i<maskData.data.length; i+=4){
        if(maskData.data[i+3] > 128){
            visMask.data[i]=255; visMask.data[i+1]=255; visMask.data[i+2]=255; visMask.data[i+3]=255;
        } else {
            visMask.data[i]=0; visMask.data[i+1]=0; visMask.data[i+2]=0; visMask.data[i+3]=255;
        }
    }
    tctx.putImageData(visMask, 0, 0);
    return tmp.toDataURL('image/png');
}

function getFrameRange(){
    var startStr = document.getElementById('rangeStart').value.trim();
    var endStr = document.getElementById('rangeEnd').value.trim();
    var startSec = startStr ? parseTimeToSec(startStr) : currentTime;
    var endSec = endStr ? parseTimeToSec(endStr) : Math.min(currentTime+2, videoDuration);
    if(startSec == null) startSec = currentTime;
    if(endSec == null) endSec = Math.min(currentTime+2, videoDuration);
    startSec = Math.max(0, Math.min(startSec, videoDuration));
    endSec = Math.max(startSec, Math.min(endSec, videoDuration));
    var sf = Math.floor(startSec * videoFps);
    var ef = Math.floor(endSec * videoFps);
    if(ef > videoFrames) ef = videoFrames;
    if(sf >= ef) ef = sf + 1;
    return {startSec:startSec, endSec:endSec, startFrame:sf, endFrame:ef};
}

async function applyEdit(){
    if(!maskData || !frameImage) return;
    if(isApplying){ alert('已有处理任务进行中，请等待完成'); return;
    }

    var hasMask=false;
    for(var i=3; i<maskData.data.length; i+=4){ if(maskData.data[i]>128){ hasMask=true; break; } }
    if(!hasMask){ alert('请先在画面上涂抹水印位置（红色区域）！'); return; }

    var r = getFrameRange();
    if(!confirm('将对 '+formatTime(r.startSec)+' 到 '+formatTime(r.endSec)
        +'（'+(r.endFrame-r.startFrame)+' 帧）应用当前遮罩，确认？')) return;

    var btn=document.getElementById('btnApply'), statusEl=document.getElementById('status');
    btn.disabled=true; btn.textContent='⏳ 处理中...'; isApplying=true;
    statusEl.textContent='⏳ 正在处理片段...';
    document.getElementById('progText').textContent='准备中...';

    var maskB64 = buildMaskB64();
    try{
        var resp=await fetch('/api/apply',{
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({filename:videoFilename, mask:maskB64, start_frame:r.startFrame, end_frame:r.endFrame})
        });
        var data=await resp.json();
        if(data.error){ alert('应用失败: '+data.error); resetApplyBtn(); return; }

        var evt=new EventSource('/api/progress/apply/'+data.job_id);
        evt.onmessage=function(e){
            var p=JSON.parse(e.data);
            document.getElementById('progFill').style.width=p.pct+'%';
            document.getElementById('progText').textContent=p.current+'/'+p.total+' 帧';
            if(p.pct>=100){
                evt.close();
                statusEl.textContent='✅ 片段已处理！拖动时间轴预览效果';
                document.getElementById('progText').textContent='✅ 完成，可继续编辑或导出';
                resetApplyBtn();
                refreshEditHistory(); renderTimelineSegments();
                document.getElementById('btnExport').disabled=false;
                document.getElementById('btnReset').disabled=false;
                // 刷新当前帧显示
                seekToTime(currentTime);
            }
        };
        evt.onerror=function(){ evt.close(); resetApplyBtn(); };
    }catch(e){ alert('请求失败: '+e); resetApplyBtn(); }
}

function resetApplyBtn(){
    document.getElementById('btnApply').disabled=false;
    document.getElementById('btnApply').textContent='🎯 应用到片段';
    isApplying=false;
}

async function exportVideo(){
    if(isExporting) return;
    if(!confirm('将合成所有编辑生成完整视频，确认导出？')) return;
    var btn=document.getElementById('btnExport'), statusEl=document.getElementById('status');
    btn.disabled=true; btn.textContent='⏳ 导出中...'; isExporting=true;
    statusEl.textContent='⏳ 正在合成导出...';
    document.getElementById('progText').textContent='准备中...';
    try{
        var resp=await fetch('/api/export',{
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({filename:videoFilename})
        });
        var data=await resp.json();
        if(data.error){ alert('导出失败: '+data.error); resetExportBtn(); return; }
        var evt=new EventSource('/api/progress/export/'+data.job_id);
        evt.onmessage=function(e){
            var p=JSON.parse(e.data);
            document.getElementById('progFill').style.width=p.pct+'%';
            document.getElementById('progText').textContent=p.current+'/'+p.total+' 帧';
            if(p.pct>=100){
                evt.close();
                statusEl.textContent='✅ 导出完成！output/'+data.output;
                document.getElementById('progText').textContent='✅ 完成 → output/'+data.output;
                resetExportBtn();
                if(confirm('✅ 导出完成！\\n\\n文件: output/'+data.output+'\\n\\n是否打开输出文件夹？')){
                    window.open('/api/open-output', '_blank');
                }
            }
        };
        evt.onerror=function(){ evt.close(); resetExportBtn(); };
    }catch(e){ alert('请求失败: '+e); resetExportBtn(); }
}

function resetExportBtn(){
    document.getElementById('btnExport').disabled=false;
    document.getElementById('btnExport').textContent='📦 导出完整视频';
    isExporting=false;
}

async function refreshEditHistory(){
    try{
        var resp=await fetch('/api/edits/'+videoFilename);
        var d=await resp.json();
        edits=d.edits; hasEdits=edits.length>0;
        renderEditHistoryPanel(); renderTimelineSegments();
        document.getElementById('btnExport').disabled=!hasEdits;
        document.getElementById('btnReset').disabled=!hasEdits;
    }catch(e){}
}

function renderEditHistoryPanel(){
    var c=document.getElementById('editHistoryList');
    if(!edits.length){ c.innerHTML='<span style="color:#555">暂无编辑记录</span>'; return; }
    var h='';
    for(var i=edits.length-1; i>=0; i--){
        var e=edits[i];
        h+='<div style="display:flex;justify-content:space-between;align-items:center;padding:2px 0;border-bottom:1px solid #1a1a2e">';
        h+='<span style="font-size:10px">#'+(i+1)+' '+formatTime(e.start_time)+'-'+formatTime(e.end_time)+' ('+e.frame_count+'帧)</span>';
        h+='<button data-eid="'+e.id+'" onclick="undoEdit(this.dataset.eid)" style="background:#e94560;color:#fff;border:none;padding:1px 5px;border-radius:3px;font-size:9px;cursor:pointer">↩撤销</button>';
        h+='</div>';
    }
    c.innerHTML=h;
}

async function undoEdit(eid){
    if(!confirm('撤销此编辑？该片段将恢复原始状态。')) return;
    try{
        var resp=await fetch('/api/undo/'+videoFilename+'/'+eid,{method:'POST'});
        var d=await resp.json();
        if(d.error){ alert('撤销失败: '+d.error); return; }
        refreshEditHistory(); renderTimelineSegments();
        seekToTime(currentTime);
        document.getElementById('status').textContent='↩ 编辑已撤销';
    }catch(e){ alert('请求失败: '+e); }
}

async function resetEdits(){
    if(!confirm('清除所有编辑？所有处理过的帧将丢失！')) return;
    try{
        await fetch('/api/reset/'+videoFilename,{method:'POST'});
        edits=[]; hasEdits=false;
        renderEditHistoryPanel(); renderTimelineSegments();
        seekToTime(currentTime);
        document.getElementById('btnExport').disabled=true;
        document.getElementById('btnReset').disabled=true;
        document.getElementById('status').textContent='🗑 所有编辑已清除';
    }catch(e){ alert('请求失败: '+e); }
}

function renderTimelineSegments(){
    var bar=document.getElementById('segmentBar');
    if(!edits.length){ bar.innerHTML=''; return; }
    var h='';
    for(var i=0; i<edits.length; i++){
        var e=edits[i];
        var lp=(e.start_time/videoDuration)*100;
        var wp=((e.end_time-e.start_time)/videoDuration)*100;
        h+='<div style="position:absolute;left:'+lp+'%;width:'
          +wp+'%;height:100%;background:#4ecca3;opacity:0.6;border-radius:1px"'
          +' title="编辑#'+(i+1)+': '+formatTime(e.start_time)+'-'+formatTime(e.end_time)+'"></div>';
    }
    bar.innerHTML=h;
}
</script>
</body>
</html>
"""

# ==================== API 接口 ====================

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
            return JSONResponse({"error": "无法打开视频文件"}, status_code=400)

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = frames / fps  # 总时长（秒）
        cap.release()

        # 保存首帧
        cap = cv2.VideoCapture(str(filepath))
        ret, frame = cap.read()
        cap.release()
        if not ret:
            return JSONResponse({"error": "无法读取视频帧"}, status_code=400)

        frame_path = UPLOAD_DIR / f"{filename}_frame.jpg"
        imwrite_safe(str(frame_path), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

        video_cache[filename] = {
            "path": str(filepath),
            "width": width, "height": height,
            "fps": fps, "frames": frames, "duration": duration
        }

        return {
            "filename": filename,
            "width": width, "height": height,
            "fps": round(fps, 2),
            "frames": frames,
            "duration": round(duration, 2),
            "frame_url": f"/api/seek/{filename}/0"
        }
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/seek/{filename}/{seconds}")
async def seek_frame(filename: str, seconds: float):
    """获取视频指定时间的帧图片（v4: 优先返回已处理帧）"""
    if filename not in video_cache:
        return JSONResponse({"error": "视频未找到，请重新上传"}, status_code=404)

    info = video_cache[filename]

    # ==== v4: 检查是否有已处理的覆盖帧 ====
    frame_num = int(seconds * info["fps"])
    overrides = frame_overrides.get(filename, {})
    if frame_num in overrides and len(overrides[frame_num]) > 0:
        png_path = overrides[frame_num][-1][1]  # 堆栈顶 = 最新编辑
        if os.path.exists(png_path):
            return Response(Path(png_path).read_bytes(), media_type="image/png")
        else:
            # 文件丢失则清理引用
            overrides[frame_num].pop()
            if not overrides[frame_num]:
                del overrides[frame_num]

    # ==== 回退：读原始视频 ====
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
    return Response(buf.tobytes(), media_type="image/jpeg")

@app.get("/api/frame/{filename}")
async def get_frame(filename: str):
    """兼容旧 API"""
    return await seek_frame(filename, 0)

@app.post("/api/process")
async def process_video(request: Request):
    try:
        body = await request.json()
        filename = body["filename"]
        mask_b64 = body["mask"]
        start_frame = body.get("start_frame", 0)
        end_frame = body.get("end_frame", None)

        if filename not in video_cache:
            return JSONResponse({"error": "视频未找到，请重新上传"}, status_code=400)

        info = video_cache[filename]
        input_video = info["path"]
        width, height = info["width"], info["height"]
        fps = info["fps"]

        if end_frame is None:
            end_frame = info["frames"]

        # 解码遮罩
        mask_b64_data = mask_b64.split(",", 1)[-1]
        mask_bytes = base64.b64decode(mask_b64_data)
        mask_arr = np.frombuffer(mask_bytes, np.uint8)
        mask_img = cv2.imdecode(mask_arr, cv2.IMREAD_GRAYSCALE)

        if mask_img is None:
            return JSONResponse({"error": "遮罩解码失败"}, status_code=400)
        if mask_img.shape[:2] != (height, width):
            mask_img = cv2.resize(mask_img, (width, height))
        _, mask_img = cv2.threshold(mask_img, 32, 255, cv2.THRESH_BINARY)

        output_file = f"{Path(filename).stem}_clean.mp4"
        output_video = str(OUTPUT_DIR / output_file)
        job_id = uuid.uuid4().hex[:12]

        current_job["running"] = True
        current_job["progress"] = 0
        current_job["total"] = end_frame - start_frame
        current_job["msg"] = json.dumps({"current":0,"total":end_frame-start_frame,"pct":0,"ok":0,"fail":0})

        def bg_process():
            try:
                _process_frames(input_video, output_video, mask_img, fps,
                                start_frame, end_frame)
            finally:
                current_job["running"] = False

        threading.Thread(target=bg_process, daemon=True).start()
        return {"job_id": job_id, "output": output_file}

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

def _process_frames(input_video, output_video, mask_img, fps, start_frame, end_frame):
    cap = cv2.VideoCapture(input_video)
    frame_dir = tempfile.mkdtemp(prefix="vwr_")
    total = end_frame - start_frame
    ok = 0; fail = 0

    # 定位到起始帧
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    for i in range(total):
        ret, frame = cap.read()
        if not ret: break

        result = call_inpaint(frame, mask_img)
        out_path = os.path.join(frame_dir, f"f{i:08d}.png")
        if result is not None:
            imwrite_safe(out_path, result); ok += 1
        else:
            imwrite_safe(out_path, frame); fail += 1

        pct = int((i + 1) / total * 100)
        current_job["progress"] = pct
        current_job["msg"] = json.dumps({
            "current": i+1, "total": total,
            "pct": pct, "ok": ok, "fail": fail
        })

    cap.release()
    _compose_ffmpeg(input_video, output_video, frame_dir, fps, total, start_frame)
    shutil.rmtree(frame_dir, ignore_errors=True)

    current_job["progress"] = 100
    current_job["msg"] = json.dumps({"current":total,"total":total,"pct":100,"ok":ok,"fail":fail})

@app.get("/api/progress/{job_id}")
async def stream_progress(job_id: str):
    async def generate():
        last = -1
        while True:
            pct = current_job["progress"]
            if pct != last:
                last = pct
                yield f"data: {current_job['msg']}\n\n"
            if pct >= 100: break
            if not current_job.get("running"): break
            await asyncio.sleep(0.5)
    return StreamingResponse(generate(), media_type="text/event-stream")

# ==================== v4 新端点 ====================

@app.post("/api/apply")
async def apply_edit(request: Request):
    """处理片段并存储到 processed_frames，不导出"""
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
        if end_frame is None: end_frame = info["frames"]

        mask_b64_data = mask_b64.split(",", 1)[-1]
        mask_bytes = base64.b64decode(mask_b64_data)
        mask_arr = np.frombuffer(mask_bytes, np.uint8)
        mask_img = cv2.imdecode(mask_arr, cv2.IMREAD_GRAYSCALE)
        if mask_img is None:
            return JSONResponse({"error": "遮罩解码失败"}, status_code=400)
        if mask_img.shape[:2] != (height, width):
            mask_img = cv2.resize(mask_img, (width, height))
        _, mask_img = cv2.threshold(mask_img, 32, 255, cv2.THRESH_BINARY)

        store_dir = _init_session(filename)
        edit_id = uuid.uuid4().hex[:12]
        job_id = uuid.uuid4().hex[:12]

        entry = {"id": edit_id, "start_frame": start_frame, "end_frame": end_frame,
                 "start_time": round(start_frame/fps,2), "end_time": round(end_frame/fps,2),
                 "timestamp": time.strftime("%H:%M:%S"), "frame_count": end_frame-start_frame}
        session_edits[filename].append(entry)

        apply_jobs[job_id] = {"running": True, "progress": 0, "total": end_frame-start_frame,
                              "msg": json.dumps({"current":0,"total":end_frame-start_frame,"pct":0,"ok":0,"fail":0}),
                              "filename": filename, "edit_id": edit_id}

        def bg(): _apply_frames(info["path"], mask_img, fps, start_frame, end_frame,
                                filename, edit_id, store_dir, job_id)
        threading.Thread(target=bg, daemon=True).start()

        return {"edit_id": edit_id, "job_id": job_id, "start_frame": start_frame,
                "end_frame": end_frame, "start_time": entry["start_time"],
                "end_time": entry["end_time"], "frame_count": end_frame-start_frame}
    except Exception as e:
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
        export_jobs[job_id] = {"running": True, "progress": 0, "total": total,
                               "msg": json.dumps({"current":0,"total":total,"pct":0,"ok":0,"fail":0}),
                               "filename": filename}
        def bg(): _compose_export(info["path"], output_video, filename,
                                  info["width"], info["height"], info["fps"], total, job_id)
        threading.Thread(target=bg, daemon=True).start()
        return {"job_id": job_id, "output": output_file}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

@app.get("/api/edits/{filename}")
async def list_edits(filename: str):
    return {"edits": session_edits.get(filename, []), "count": len(session_edits.get(filename, []))}

@app.post("/api/undo/{filename}/{edit_id}")
async def undo_edit(filename: str, edit_id: str):
    if filename not in session_edits:
        return JSONResponse({"error": "没有编辑记录"}, status_code=404)
    target = None
    for e in session_edits[filename]:
        if e["id"] == edit_id: target = e; break
    if target is None: return JSONResponse({"error": "编辑未找到"}, status_code=404)
    session_edits[filename].remove(target)
    overrides = frame_overrides.get(filename, {})
    store_dir = PROCESSED_DIR / Path(filename).stem
    for fn in range(target["start_frame"], target["end_frame"]):
        if fn in overrides:
            overrides[fn] = [(eid, p) for (eid, p) in overrides[fn] if eid != edit_id]
            if not overrides[fn]:
                del overrides[fn]
                p = store_dir / f"frame_{fn:08d}.png"
                if p.exists(): p.unlink()
    return {"success": True, "remaining": session_edits[filename]}

@app.post("/api/reset/{filename}")
async def reset_session(filename: str):
    frame_overrides.pop(filename, None)
    session_edits.pop(filename, None)
    d = PROCESSED_DIR / Path(filename).stem
    if d.exists(): shutil.rmtree(d, ignore_errors=True)
    return {"success": True}

@app.get("/api/progress/{job_type}/{job_id}")
async def stream_progress_v4(job_type: str, job_id: str):
    store = apply_jobs if job_type == "apply" else export_jobs
    if job_id not in store: return JSONResponse({"error": "任务未找到"}, status_code=404)
    async def gen():
        job = store[job_id]; last = -1
        while True:
            pct = job["progress"]
            if pct != last: last = pct; yield f"data: {job['msg']}\n\n"
            if pct >= 100: break
            if not job.get("running"): break
            await asyncio.sleep(0.5)
    return StreamingResponse(gen(), media_type="text/event-stream")

def call_inpaint(frame_bgr, mask):
    try:
        # PNG 格式保证模型正常工作 (JPEG 会导致模型返回原图不变)
        _, ib = cv2.imencode(".png", frame_bgr)
        _, mb = cv2.imencode(".png", mask)
        payload = {"image": base64.b64encode(ib).decode(),
                   "mask": base64.b64encode(mb).decode()}
        resp = requests.post(f"{IOPAINT_API}/api/v1/inpaint", json=payload, timeout=300)
        if resp.status_code == 200:
            result = cv2.imdecode(np.frombuffer(resp.content, np.uint8), cv2.IMREAD_COLOR)
            if result is not None:
                return result
            print(f"  [ERROR] Failed to decode IOPaint result image")
        else:
            print(f"  [ERROR] IOPaint API returned {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        print(f"  [ERROR] IOPaint API call failed: {e}")
    return None

def _compose_ffmpeg(input_video, output_video, frame_dir, fps, total_frames, start_frame):
    frames_pattern = os.path.join(frame_dir, "f%08d.png")
    audio_temp = os.path.join(frame_dir, "audio.aac")
    duration = total_frames / fps

    subprocess.run([
        "ffmpeg", "-y", "-i", input_video,
        "-ss", str(start_frame / fps),
        "-t", str(duration),
        "-vn", "-acodec", "aac", audio_temp
    ], capture_output=True)

    has_audio = os.path.exists(audio_temp) and os.path.getsize(audio_temp) > 100

    cmd = ["ffmpeg", "-y", "-framerate", str(fps), "-i", frames_pattern]
    if has_audio: cmd += ["-i", audio_temp]
    cmd += ["-c:v","libx264","-pix_fmt","yuv420p","-crf","18","-preset","medium","-frames:v",str(total_frames)]
    if has_audio: cmd += ["-c:a","aac","-shortest","-map","0:v:0","-map","1:a:0"]
    else: cmd += ["-an"]
    cmd.append(output_video)
    subprocess.run(cmd, capture_output=True)

# ==================== 启动 ====================

@app.get("/api/open-output")
async def open_output_folder():
    """在资源管理器中打开输出目录"""
    subprocess.Popen(['explorer', str(OUTPUT_DIR)])
    return {"success": True}

def check_iopaint():
    try: requests.get(IOPAINT_API, timeout=2); return True
    except: return False

def main():
    import webbrowser
    try: sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except: pass

    if not check_iopaint():
        print("\n[!] IOPaint 未运行，正在自动启动...")
        iopaint_exe = str(SCRIPT_DIR / "iopaint_env" / "Scripts" / "iopaint.exe")
        subprocess.Popen(
            [iopaint_exe, "start", "--model=lama", "--device=cuda", "--port=8080"],
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform=="win32" else 0
        )
        print("   等待 IOPaint 就绪...", end="", flush=True)
        for i in range(40):
            time.sleep(2); print(".", end="", flush=True)
            if check_iopaint(): print(" OK!"); break
        else:
            print("\n   超时！请手动双击 启动IOPaint.bat 后重试")
            try: input("按 Enter 退出...")
            except EOFError: pass
            return

    print("\n" + "="*54)
    print("  视频水印去除工具 — 交互式 Web (v3)")
    print("="*54)
    print(f"\n  浏览器打开: http://127.0.0.1:{PORT}")
    print("  支持: 时间轴拖动 | 画笔标记 | 范围选择\n")
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")

if __name__ == "__main__":
    main()
