/**
 * 视频水印去除工具 — 前端逻辑 (v4.7)
 *
 * 全局状态、画布绘制、时间轴控制、编辑管理、导出
 */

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
var showMask = true;          // Tab键切换：是否显示遮罩
var mouseX = -1, mouseY = -1; // 当前鼠标在canvas内部坐标
// v4: 多次编辑状态
var edits = [];
var hasEdits = false;
var isApplying = false;
var isExporting = false;
var isPlaying = false;        // 是否正在播放
var playbackTimer = null;     // 播放定时器

// 初始画布（初始隐藏，仅显示 placeholder 提示，避免双行文字叠加）
canvas.width = 640; canvas.height = 360;
canvas.style.display = 'none';
resizeCanvas();

// ==================== UI 组件: Toast 通知 ====================
var toastContainer = null;

function getToastContainer() {
    if (!toastContainer) {
        toastContainer = document.createElement('div');
        toastContainer.className = 'toast-container';
        document.body.appendChild(toastContainer);
    }
    return toastContainer;
}

function showToast(msg, type) {
    type = type || 'info';
    var container = getToastContainer();
    var el = document.createElement('div');
    el.className = 'toast ' + type;
    var icons = { success: '✅', error: '❌', warning: '⚠️', info: 'ℹ️' };
    el.textContent = (icons[type] || '') + ' ' + msg;
    el.addEventListener('click', function () { removeToast(el); });
    container.appendChild(el);
    var timer = setTimeout(function () { removeToast(el); }, 3000);
    el._timer = timer;
}

function removeToast(el) {
    if (el._removing) return;
    el._removing = true;
    clearTimeout(el._timer);
    el.classList.add('removing');
    setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
    }, 200);
}

// ==================== UI 组件: Modal 确认对话框 ====================
function showModal(msg) {
    return new Promise(function (resolve) {
        var existing = document.querySelector('.modal-overlay');
        if (existing) existing.remove();

        var overlay = document.createElement('div');
        overlay.className = 'modal-overlay';

        var dialog = document.createElement('div');
        dialog.className = 'modal-dialog';

        var p = document.createElement('p');
        p.textContent = msg;

        var btns = document.createElement('div');
        btns.className = 'modal-buttons';

        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'modal-btn-cancel';
        cancelBtn.textContent = '取消';
        cancelBtn.addEventListener('click', function () {
            overlay.remove();
            resolve(false);
        });

        var confirmBtn = document.createElement('button');
        confirmBtn.className = 'modal-btn-confirm';
        confirmBtn.textContent = '确定';
        confirmBtn.addEventListener('click', function () {
            overlay.remove();
            resolve(true);
        });

        btns.appendChild(cancelBtn);
        btns.appendChild(confirmBtn);
        dialog.appendChild(p);
        dialog.appendChild(btns);
        overlay.appendChild(dialog);
        document.body.appendChild(overlay);

        function onKey(e) {
            if (e.key === 'Escape') { overlay.remove(); resolve(false); cleanup(); }
            if (e.key === 'Enter')  { overlay.remove(); resolve(true);  cleanup(); }
        }
        function cleanup() { document.removeEventListener('keydown', onKey); }
        document.addEventListener('keydown', onKey);

        setTimeout(function () { confirmBtn.focus(); }, 50);
    });
}

// ==================== 工具 ====================
function updateBrushSize() {
    brushSize = parseInt(document.getElementById('brushSize').value);
    document.getElementById('sizeVal').textContent = brushSize;
}

function setTool(t) {
    tool = t;
    document.getElementById('btnBrush').classList.toggle('active', t === 'brush');
    document.getElementById('btnEraser').classList.toggle('active', t === 'eraser');
    canvas.style.cursor = t === 'brush' ? 'crosshair' : 'cell';
}

// ==================== 画布自适应 ====================
function resizeCanvas() {
    var c = document.getElementById('canvasContainer');
    if (!c.clientWidth || !c.clientHeight) return;
    var s = Math.min(c.clientWidth * 0.92 / canvas.width, c.clientHeight * 0.92 / canvas.height, 1.0);
    if (s <= 0.01) s = 0.5;
    canvas.style.width = Math.round(canvas.width * s) + 'px';
    canvas.style.height = Math.round(canvas.height * s) + 'px';
}

// ==================== 绘制 ====================
function redrawCanvas() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    if (frameImage) ctx.drawImage(frameImage, 0, 0);
    // 遮罩叠加（Tab键按下时隐藏）
    if (maskData && showMask) {
        var o = document.createElement('canvas');
        o.width = canvas.width;
        o.height = canvas.height;
        o.getContext('2d').putImageData(maskData, 0, 0);
        ctx.save();
        ctx.globalAlpha = 0.45;
        ctx.drawImage(o, 0, 0);
        ctx.restore();
    }
    // 帧号标注（右上角）
    if (frameImage) {
        ctx.save();
        ctx.fillStyle = 'rgba(0,0,0,0.55)';
        ctx.fillRect(canvas.width - 155, 2, 153, 28);
        ctx.fillStyle = '#fff';
        ctx.font = '13px "Microsoft YaHei",sans-serif';
        ctx.textAlign = 'right';
        ctx.fillText('帧 ' + Math.floor(currentTime * videoFps) + ' / ' + formatTime(currentTime), canvas.width - 8, 22);
        ctx.restore();
    }
    // 画笔预览圈（鼠标在画布上但未绘制时）
    if (frameImage && !isDrawing && mouseX >= 0 && mouseY >= 0) {
        ctx.save();
        ctx.strokeStyle = 'rgba(233,69,96,0.7)';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(mouseX, mouseY, brushSize / 2, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
    }
    // Tab键提示（隐藏遮罩时）
    if (!showMask && frameImage) {
        ctx.save();
        ctx.fillStyle = 'rgba(0,0,0,0.55)';
        ctx.fillRect(4, canvas.height - 28, 140, 24);
        ctx.fillStyle = '#4ecca3';
        ctx.font = '12px "Microsoft YaHei",sans-serif';
        ctx.textAlign = 'left';
        ctx.fillText('🔍 原始画面 (Tab查看)', 10, canvas.height - 10);
        ctx.restore();
    }
}

function drawOnMask(cx, cy, erase) {
    if (!maskData) return;
    var r = Math.floor(brushSize / 2),
        w = canvas.width,
        h = canvas.height,
        d = maskData.data;
    for (var dy = -r; dy <= r; dy++) {
        for (var dx = -r; dx <= r; dx++) {
            if (dx * dx + dy * dy > r * r) continue;
            var px = cx + dx,
                py = cy + dy;
            if (px < 0 || px >= w || py < 0 || py >= h) continue;
            d[(py * w + px) * 4 + 3] = erase ? 0 : 255;
        }
    }
}

// ==================== 加载视频 ====================
async function loadVideo(input) {
    var f = input.files[0];
    if (!f) return;
    document.getElementById('status').textContent = '⏳ 上传视频中...';

    var fd = new FormData();
    fd.append('video', f);
    try {
        var resp = await fetch('/api/upload', { method: 'POST', body: fd });
        var d = await resp.json();
        if (d.error) { showToast('上传失败: ' + d.error, 'error'); return; }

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
    } catch (e) {
        console.error('Upload error:', e);
        document.getElementById('status').textContent = '❌ 上传失败: ' + e.message;
        showToast('上传失败: ' + e.message, 'error');
    }
}

// ==================== 时间轴 ====================
function formatTime(sec) {
    var m = Math.floor(sec / 60),
        s = Math.floor(sec % 60),
        ms = Math.floor((sec % 1) * 10);
    return String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0') + '.' + ms;
}

var scrubTimer = null;

function onTimelineScrub(val) {
    if (isPlaying) pausePlayback();
    // 防抖：拖动滑块时避免每秒几十次 HTTP 请求
    clearTimeout(scrubTimer);
    scrubTimer = setTimeout(function () {
        seekToTime(parseFloat(val));
    }, 80);
}

async function seekToTime(t) {
    t = Math.max(0, Math.min(t, videoDuration));
    currentTime = t;
    document.getElementById('timelineSlider').value = t;
    document.getElementById('currentTimeLabel').textContent = formatTime(t);
    document.getElementById('status').textContent = '⏳ 加载第 ' + formatTime(t) + ' 帧...';

    var img = new Image();
    img.onload = function () {
        frameImage = img;
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        // 如果还没有遮罩就创建新的；如果有就保留（水印位置不变）
        if (!maskData || maskData.width != canvas.width || maskData.height != canvas.height) {
            maskData = ctx.createImageData(canvas.width, canvas.height);
            for (var i = 3; i < maskData.data.length; i += 4) maskData.data[i] = 0;
        }
        redrawCanvas();
        resizeCanvas();
        document.getElementById('placeholder').style.display = 'none';
        canvas.style.display = 'block';
        document.getElementById('status').textContent = '✅ 当前帧: ' + formatTime(t);
    };
    img.onerror = function (e) {
        console.error('Frame load error at ' + t + 's:', e);
        document.getElementById('status').textContent = '❌ 加载帧失败 — 请确认 IOPaint 在 :8080 运行';
    };
    img.src = '/api/seek/' + videoFilename + '/' + t + '?t=' + Date.now();
}

function seekToPercent(pct) {
    if (isPlaying) pausePlayback();
    seekToTime(videoDuration * pct / 100);
}

function seekRelative(dt) {
    if (isPlaying) pausePlayback();
    seekToTime(currentTime + dt);
}

function setRangeFromCurrent() {
    document.getElementById('rangeStart').value = formatTime(currentTime);
    document.getElementById('status').textContent = '📍 起始时间设为: ' + formatTime(currentTime);
}

function setRangeEndFromCurrent() {
    document.getElementById('rangeEnd').value = formatTime(currentTime);
    document.getElementById('status').textContent = '📍 结束时间设为: ' + formatTime(currentTime);
}

// ==================== 播放控制 ====================
function togglePlay() {
    if (!frameImage) { return; }
    if (isPlaying) { pausePlayback(); }
    else { startPlayback(); }
}

function startPlayback() {
    if (isPlaying) return;
    isPlaying = true;
    document.getElementById('btnPlay').textContent = '⏸ 暂停';
    document.getElementById('btnPlay').style.background = '#e94560';
    if (currentTime >= videoDuration - 0.05) { seekToTime(0); }
    var step = 1 / videoFps;                         // 每帧真实时间间隔
    var interval = Math.round(1000 * step);           // 对应的毫秒数
    if (interval < 16) interval = 16;                 // 不低于 60fps
    if (interval > 100) interval = 100;               // 不慢于 10fps
    playbackTimer = setInterval(function () {
        if (!isPlaying) { return; }
        var nextTime = currentTime + step;
        if (nextTime >= videoDuration - step / 2) {
            pausePlayback();
            seekToTime(0);
            document.getElementById('status').textContent = '⏹ 播放结束';
            return;
        }
        seekToTime(nextTime);
    }, interval);
}

function pausePlayback() {
    isPlaying = false;
    clearInterval(playbackTimer);
    playbackTimer = null;
    document.getElementById('btnPlay').textContent = '▶ 播放';
    document.getElementById('btnPlay').style.background = '';
}

function stepFrame(delta) {
    // 前进/后退 1 帧
    pausePlayback();
    var frameNum = Math.round(currentTime * videoFps) + delta;
    frameNum = Math.max(0, Math.min(frameNum, videoFrames - 1));
    seekToTime(frameNum / videoFps);
}

// ==================== 鼠标涂抹 ====================
function canvasCoords(e) {
    var rect = canvas.getBoundingClientRect();
    var sx = canvas.width / rect.width;
    var sy = canvas.height / rect.height;
    return { x: Math.floor((e.clientX - rect.left) * sx), y: Math.floor((e.clientY - rect.top) * sy) };
}

canvas.addEventListener('mousedown', function (e) {
    if (!frameImage) return;
    isDrawing = true;
    applyBrush(e);
});

canvas.addEventListener('mousemove', function (e) {
    // 始终跟踪鼠标位置（画笔预览）
    var p = canvasCoords(e);
    mouseX = p.x;
    mouseY = p.y;
    if (!frameImage) return;
    if (isDrawing) { applyBrush(e); return; }
    redrawCanvas();  // 重绘以更新预览圈
});

canvas.addEventListener('mouseleave', function () {
    mouseX = -1;
    mouseY = -1;
    if (frameImage) redrawCanvas();
});

document.addEventListener('mouseup', function () { isDrawing = false; });

function applyBrush(e) {
    var p = canvasCoords(e);
    drawOnMask(p.x, p.y, tool === 'eraser');
    redrawCanvas();
}

// 触摸
canvas.addEventListener('touchstart', function (e) {
    e.preventDefault();
    if (!frameImage) return;
    isDrawing = true;
    applyTouch(e);
});
canvas.addEventListener('touchmove', function (e) {
    e.preventDefault();
    if (!isDrawing || !frameImage) return;
    applyTouch(e);
});
canvas.addEventListener('touchend', function () {
    isDrawing = false;
    mouseX = -1;
    mouseY = -1;
    redrawCanvas();
});

function applyTouch(e) {
    var p = canvasCoords(e.touches[0]);
    drawOnMask(p.x, p.y, tool === 'eraser');
    redrawCanvas();
}

// ==================== 拖拽上传 ====================
var uploadZone = document.getElementById('uploadZone');

uploadZone.addEventListener('click', function () {
    document.getElementById('videoFile').click();
});

uploadZone.addEventListener('dragover', function (e) {
    e.preventDefault();
    e.stopPropagation();
    uploadZone.classList.add('drag-over');
});

uploadZone.addEventListener('dragleave', function (e) {
    e.preventDefault();
    e.stopPropagation();
    uploadZone.classList.remove('drag-over');
});

uploadZone.addEventListener('drop', function (e) {
    e.preventDefault();
    e.stopPropagation();
    uploadZone.classList.remove('drag-over');
    var files = e.dataTransfer.files;
    if (files.length > 0) {
        var input = document.getElementById('videoFile');
        var dt = new DataTransfer();
        dt.items.add(files[0]);
        input.files = dt.files;
        loadVideo(input);
    }
});

// 画布区域也支持拖拽上传（无视频时）
var canvasContainer = document.getElementById('canvasContainer');

canvasContainer.addEventListener('dragover', function (e) {
    if (frameImage) return;  // 已有视频时不响应
    e.preventDefault();
    e.stopPropagation();
    canvasContainer.classList.add('drag-target');
});

canvasContainer.addEventListener('dragleave', function (e) {
    canvasContainer.classList.remove('drag-target');
});

canvasContainer.addEventListener('drop', function (e) {
    if (frameImage) return;
    e.preventDefault();
    e.stopPropagation();
    canvasContainer.classList.remove('drag-target');
    var files = e.dataTransfer.files;
    if (files.length > 0) {
        var input = document.getElementById('videoFile');
        var dt = new DataTransfer();
        dt.items.add(files[0]);
        input.files = dt.files;
        loadVideo(input);
    }
});

// 快捷键
document.addEventListener('keydown', function (e) {
    if (e.key == 'b' || e.key == 'B') { e.preventDefault(); setTool('brush'); }
    if (e.key == 'e' || e.key == 'E') { e.preventDefault(); setTool('eraser'); }
    if (e.key == '[') { brushSize = Math.max(5, brushSize - 5); document.getElementById('brushSize').value = brushSize; updateBrushSize(); }
    if (e.key == ']') { brushSize = Math.min(200, brushSize + 5); document.getElementById('brushSize').value = brushSize; updateBrushSize(); }
    if (e.key == 'c' && e.ctrlKey) { e.preventDefault(); clearMask(); }
    if (e.key == 'ArrowRight') { e.preventDefault(); stepFrame(1); }        // 右键：前进1帧
    if (e.key == 'ArrowLeft') { e.preventDefault(); stepFrame(-1); }        // 左键：后退1帧
    if (e.key == ' ') { e.preventDefault(); togglePlay(); }                  // 空格：播放/暂停
    if (e.key == 'Tab') { e.preventDefault(); showMask = false; if (frameImage) redrawCanvas(); }  // Tab：隐藏遮罩
});

document.addEventListener('keyup', function (e) {
    if (e.key == 'Tab') { showMask = true; if (frameImage) redrawCanvas(); }    // 松开Tab：恢复遮罩
});

window.addEventListener('resize', resizeCanvas);

// ==================== 清除遮罩 ====================
function clearMask() {
    if (!maskData) return;
    for (var i = 3; i < maskData.data.length; i += 4) maskData.data[i] = 0;
    redrawCanvas();
}

// ==================== 开始处理 ====================
function parseTimeToSec(str) {
    str = str.trim();
    if (!str) return null;
    // 支持 mm:ss 或纯秒数
    if (str.indexOf(':') >= 0) {
        var parts = str.split(':');
        if (parts.length == 2) return parseInt(parts[0]) * 60 + parseFloat(parts[1]);
        if (parts.length == 3) return parseInt(parts[0]) * 3600 + parseInt(parts[1]) * 60 + parseFloat(parts[2]);
    }
    return parseFloat(str);
}

// ==================== v4: 应用编辑、导出、撤销 ====================

// 构建遮罩 PNG data URI（共用）
function buildMaskB64() {
    var tmp = document.createElement('canvas');
    tmp.width = canvas.width;
    tmp.height = canvas.height;
    var tctx = tmp.getContext('2d');
    tctx.fillStyle = '#000';
    tctx.fillRect(0, 0, tmp.width, tmp.height);
    var visMask = tctx.createImageData(tmp.width, tmp.height);
    for (var i = 0; i < maskData.data.length; i += 4) {
        if (maskData.data[i + 3] > 128) {
            visMask.data[i] = 255;
            visMask.data[i + 1] = 255;
            visMask.data[i + 2] = 255;
            visMask.data[i + 3] = 255;
        } else {
            visMask.data[i] = 0;
            visMask.data[i + 1] = 0;
            visMask.data[i + 2] = 0;
            visMask.data[i + 3] = 255;
        }
    }
    tctx.putImageData(visMask, 0, 0);
    return tmp.toDataURL('image/png');
}

function getFrameRange() {
    var startStr = document.getElementById('rangeStart').value.trim();
    var endStr = document.getElementById('rangeEnd').value.trim();
    var startSec = startStr ? parseTimeToSec(startStr) : currentTime;
    var endSec = endStr ? parseTimeToSec(endStr) : Math.min(currentTime + 2, videoDuration);
    if (startSec == null) startSec = currentTime;
    if (endSec == null) endSec = Math.min(currentTime + 2, videoDuration);
    startSec = Math.max(0, Math.min(startSec, videoDuration));
    endSec = Math.max(startSec, Math.min(endSec, videoDuration));
    var sf = Math.floor(startSec * videoFps);
    var ef = Math.floor(endSec * videoFps);
    if (ef > videoFrames) ef = videoFrames;
    if (sf >= ef) ef = sf + 1;
    return { startSec: startSec, endSec: endSec, startFrame: sf, endFrame: ef };
}

async function applyEdit() {
    if (!maskData || !frameImage) return;
    if (isApplying) {
        showToast('已有任务进行中，请等待完成', 'warning');
        return;
    }

    var hasMask = false;
    for (var i = 3; i < maskData.data.length; i += 4) {
        if (maskData.data[i] > 128) { hasMask = true; break; }
    }
    if (!hasMask) { showToast('请先涂抹水印位置（红色区域）！', 'warning'); return; }

    var r = getFrameRange();
    var confirmed = await showModal('将对 ' + formatTime(r.startSec) + ' 到 ' + formatTime(r.endSec)
        + '\n共 ' + (r.endFrame - r.startFrame) + ' 帧，应用当前遮罩？');
    if (!confirmed) return;

    var btn = document.getElementById('btnApply'),
        statusEl = document.getElementById('status');
    btn.disabled = true;
    btn.textContent = '⏳ 处理中...';
    isApplying = true;
    statusEl.textContent = '⏳ 正在处理片段...';
    document.getElementById('progText').textContent = '准备中...';

    var maskB64 = buildMaskB64();
    try {
        var resp = await fetch('/api/apply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ filename: videoFilename, mask: maskB64, start_frame: r.startFrame, end_frame: r.endFrame })
        });
        var data = await resp.json();
        if (data.error) { showToast('应用失败: ' + data.error, 'error'); resetApplyBtn(); return; }

        var evt = new EventSource('/api/progress/apply/' + data.job_id);
        evt.onmessage = function (e) {
            var p = JSON.parse(e.data);
            document.getElementById('progFill').style.width = p.pct + '%';
            document.getElementById('progText').textContent = p.current + '/' + p.total + ' 帧';
            if (p.pct >= 100) {
                evt.close();
                statusEl.textContent = '✅ 片段已处理！拖动时间轴预览效果';
                document.getElementById('progText').textContent = '✅ 完成，可继续编辑或导出';
                resetApplyBtn();
                refreshEditHistory();
                renderTimelineSegments();
                document.getElementById('btnExport').disabled = false;
                document.getElementById('btnReset').disabled = false;
                // 刷新当前帧显示
                seekToTime(currentTime);
            }
        };
        evt.onerror = function () { evt.close(); resetApplyBtn(); };
    } catch (e) { showToast('请求失败: ' + e, 'error'); resetApplyBtn(); }
}

function resetApplyBtn() {
    document.getElementById('btnApply').disabled = false;
    document.getElementById('btnApply').textContent = '🎯 应用到片段';
    isApplying = false;
}

async function exportVideo() {
    if (isExporting) return;
    if (!await showModal('将合成所有编辑生成完整视频\n确认导出？')) return;
    var btn = document.getElementById('btnExport'),
        statusEl = document.getElementById('status');
    btn.disabled = true;
    btn.textContent = '⏳ 导出中...';
    isExporting = true;
    statusEl.textContent = '⏳ 正在合成导出...';
    document.getElementById('progText').textContent = '准备中...';
    try {
        var resp = await fetch('/api/export', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ filename: videoFilename })
        });
        var data = await resp.json();
        if (data.error) { showToast('导出失败: ' + data.error, 'error'); resetExportBtn(); return; }
        var evt = new EventSource('/api/progress/export/' + data.job_id);
        evt.onmessage = async function (e) {
            var p = JSON.parse(e.data);
            document.getElementById('progFill').style.width = p.pct + '%';
            document.getElementById('progText').textContent = p.current + '/' + p.total + ' 帧';
            if (p.pct >= 100) {
                evt.close();
                statusEl.textContent = '✅ 导出完成！工作文件已自动清理';
                document.getElementById('progText').textContent = '✅ 完成 → output/' + data.output;
                resetExportBtn();
                // v4.5: 导出后自动清理 — 完全重置前端状态
                videoFilename = '';
                edits = [];
                hasEdits = false;
                renderEditHistoryPanel();
                renderTimelineSegments();
                document.getElementById('btnApply').disabled = true;
                document.getElementById('btnExport').disabled = true;
                document.getElementById('btnReset').disabled = true;
                document.getElementById('timelineBox').classList.add('hidden');
                // 重置画布显示
                frameImage = null;
                maskData = null;
                canvas.width = 640;
                canvas.height = 360;
                ctx.fillStyle = '#f0f0f0';
                ctx.fillRect(0, 0, 640, 360);
                ctx.fillStyle = '#aaa';
                ctx.font = '15px "Microsoft YaHei",sans-serif';
                ctx.textAlign = 'center';
                ctx.fillText('导出完成，可上传新视频', 320, 180);
                document.getElementById('placeholder').style.display = 'block';
                canvas.style.display = 'none';
                resizeCanvas();
                if (await showModal('导出完成！\n文件: output/' + data.output + '\n\n中间文件已自动清理\n是否打开输出文件夹？')) {
                    fetch('/api/open-output', { method: 'POST' });
                }
            }
        };
        evt.onerror = function () { evt.close(); resetExportBtn(); };
    } catch (e) { showToast('请求失败: ' + e, 'error'); resetExportBtn(); }
}

function resetExportBtn() {
    document.getElementById('btnExport').disabled = false;
    document.getElementById('btnExport').textContent = '📦 导出完整视频';
    isExporting = false;
}

async function refreshEditHistory() {
    try {
        var resp = await fetch('/api/edits/' + videoFilename);
        var d = await resp.json();
        edits = d.edits;
        hasEdits = edits.length > 0;
        renderEditHistoryPanel();
        renderTimelineSegments();
        document.getElementById('btnExport').disabled = !hasEdits;
        document.getElementById('btnReset').disabled = !hasEdits;
    } catch (e) {}
}

function renderEditHistoryPanel() {
    var c = document.getElementById('editHistoryList');
    if (!edits.length) { c.innerHTML = '<span class="edit-empty">暂无编辑记录</span>'; return; }
    var h = '';
    for (var i = edits.length - 1; i >= 0; i--) {
        var e = edits[i];
        h += '<div class="edit-item">';
        h += '<span class="edit-item-label">#' + (i + 1) + ' ' + formatTime(e.start_time) + '-' + formatTime(e.end_time) + ' (' + e.frame_count + '帧)</span>';
        h += '<button class="edit-undo-btn" data-eid="' + e.id + '" onclick="undoEdit(this.dataset.eid)">↩撤销</button>';
        h += '</div>';
    }
    c.innerHTML = h;
}

async function undoEdit(eid) {
    if (!await showModal('撤销此编辑？\n该片段将恢复原始状态。')) return;
    try {
        var resp = await fetch('/api/undo/' + videoFilename + '/' + eid, { method: 'POST' });
        var d = await resp.json();
        if (d.error) { showToast('撤销失败: ' + d.error, 'error'); return; }
        refreshEditHistory();
        renderTimelineSegments();
        seekToTime(currentTime);
        document.getElementById('status').textContent = '↩ 编辑已撤销';
    } catch (e) { showToast('请求失败: ' + e, 'error'); }
}

async function resetEdits() {
    if (!await showModal('清除所有编辑？\n所有处理过的帧将丢失！')) return;
    try {
        await fetch('/api/reset/' + videoFilename, { method: 'POST' });
        edits = [];
        hasEdits = false;
        renderEditHistoryPanel();
        renderTimelineSegments();
        seekToTime(currentTime);
        document.getElementById('btnExport').disabled = true;
        document.getElementById('btnReset').disabled = true;
        document.getElementById('status').textContent = '🗑 所有编辑已清除';
    } catch (e) { showToast('请求失败: ' + e, 'error'); }
}

function renderTimelineSegments() {
    var bar = document.getElementById('segmentBar');
    if (!edits.length) { bar.innerHTML = ''; return; }
    var h = '';
    for (var i = 0; i < edits.length; i++) {
        var e = edits[i];
        var lp = (e.start_time / videoDuration) * 100;
        var wp = ((e.end_time - e.start_time) / videoDuration) * 100;
        h += '<div style="position:absolute;left:' + lp + '%;width:'
            + wp + '%;height:100%;background:#4ecca3;opacity:0.6;border-radius:1px"'
            + ' title="编辑#' + (i + 1) + ': ' + formatTime(e.start_time) + '-' + formatTime(e.end_time) + '"></div>';
    }
    bar.innerHTML = h;
}
