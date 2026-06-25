# UI/UX 前端优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace native alert/confirm with custom Toast/Modal, beautify upload area, clean inline styles, add visual card partitions, improve typography and button interactions.

**Architecture:** Pure CSS + vanilla JS, zero new dependencies. Toast is a DOM element factory with CSS animation auto-dismiss. Modal is a Promise-returning async overlay. HTML inline styles extracted to CSS classes. Upload zone replaces hidden native input with drag-drop target.

**Tech Stack:** HTML5, CSS3, vanilla JavaScript (ES5-compatible for broad browser support)

---

### Task 1: Add Toast and Modal CSS (style.css)

**Files:**
- Modify: `static/css/style.css` (append to end)

**Steps:**

- [ ] **Step 1: Append Toast, Modal, UploadZone, Card, Edit-item, and enhanced button CSS to style.css**

Append the following block to the end of `static/css/style.css`:

```css
/* ================================================
   v4.7 UI Enhancements: Toast, Modal, Cards, Upload
   ================================================ */

/* === Toast 通知 === */
.toast-container {
    position: fixed;
    top: 56px;
    right: 16px;
    z-index: 9999;
    display: flex;
    flex-direction: column;
    gap: 8px;
    pointer-events: none;
}

.toast {
    pointer-events: auto;
    padding: 10px 16px;
    border-radius: 6px;
    font-size: 13px;
    font-weight: 500;
    color: #fff;
    max-width: 360px;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.4);
    animation: toastSlideIn 0.25s ease-out;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 8px;
}

.toast.success { background: #1e8a4e; }
.toast.error   { background: #c0392b; }
.toast.warning { background: #d4780a; }
.toast.info    { background: #2471a3; }

.toast.removing {
    animation: toastSlideOut 0.2s ease-in forwards;
}

@keyframes toastSlideIn {
    from { transform: translateX(120%); opacity: 0; }
    to   { transform: translateX(0);    opacity: 1; }
}
@keyframes toastSlideOut {
    from { transform: translateX(0);    opacity: 1; }
    to   { transform: translateX(120%); opacity: 0; }
}

/* === Modal 确认对话框 === */
.modal-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.6);
    z-index: 9998;
    display: flex;
    align-items: center;
    justify-content: center;
    animation: modalFadeIn 0.15s ease-out;
}

.modal-dialog {
    background: #1e1e3a;
    border: 1px solid #0f3460;
    border-radius: 10px;
    padding: 24px 28px;
    min-width: 320px;
    max-width: 440px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.5);
}

.modal-dialog p {
    font-size: 14px;
    color: #ddd;
    line-height: 1.6;
    margin-bottom: 20px;
    white-space: pre-wrap;
}

.modal-buttons {
    display: flex;
    justify-content: flex-end;
    gap: 10px;
}

.modal-buttons button {
    padding: 8px 22px;
    border: none;
    border-radius: 6px;
    font-size: 13px;
    font-weight: bold;
    cursor: pointer;
    transition: 0.15s;
}

.modal-btn-cancel {
    background: #2a2a4a;
    color: #aaa;
}
.modal-btn-cancel:hover {
    background: #3a3a5a;
    color: #eee;
}

.modal-btn-confirm {
    background: #e94560;
    color: #fff;
}
.modal-btn-confirm:hover {
    background: #ff6b81;
}

@keyframes modalFadeIn {
    from { opacity: 0; }
    to   { opacity: 1; }
}

/* === 上传拖拽区域 === */
.upload-zone {
    border: 2px dashed #555;
    border-radius: 8px;
    padding: 16px 12px;
    text-align: center;
    cursor: pointer;
    transition: border-color 0.2s, background 0.2s;
}

.upload-zone:hover,
.upload-zone.drag-over {
    border-color: #e94560;
    background: rgba(233, 69, 96, 0.08);
}

.upload-zone .upload-icon {
    font-size: 24px;
    margin-bottom: 4px;
}

.upload-zone .upload-text {
    font-size: 12px;
    color: #ccc;
    font-weight: 500;
}

.upload-zone .upload-sub {
    font-size: 10px;
    color: #777;
    margin-top: 2px;
}

.upload-zone input[type=file] {
    display: none;
}

/* === 面板卡片 === */
.card {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 8px;
    padding: 10px;
}

.card label:first-child {
    margin-top: 0;
}

/* === 编辑历史列表 === */
.edit-item {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 3px 0;
    border-bottom: 1px solid #1a1a2e;
}

.edit-item-label {
    font-size: 11px;
    color: #aaa;
}

.edit-undo-btn {
    background: #e94560;
    color: #fff;
    border: none;
    padding: 2px 7px;
    border-radius: 4px;
    font-size: 10px;
    cursor: pointer;
    transition: 0.15s;
}

.edit-undo-btn:hover {
    background: #ff6b81;
}

.edit-empty {
    color: #666;
    font-size: 11px;
}

/* === 工具区域 === */
.brush-size-label {
    font-size: 11px;
    color: #888;
}

/* === 处理范围 === */
.range-row {
    display: flex;
    gap: 4px;
    align-items: center;
    font-size: 11px;
    color: #888;
}

.range-input {
    width: 60px;
    padding: 4px 6px;
    background: #1a1a2e;
    border: 1px solid #444;
    border-radius: 4px;
    color: #eee;
    font-size: 11px;
    text-align: center;
}

.range-hint {
    font-size: 10px;
    color: #666;
}

/* === 按钮变体 === */
.btn-export {
    background: #0f3460;
    color: #4ecca3;
}

.btn-export:hover:not(:disabled) {
    background: #13407a;
}

.btn-danger {
    background: #2a1a1a;
    color: #e94560;
    font-size: 11px;
    padding: 5px;
}

.btn-danger:hover:not(:disabled) {
    background: #3a1a1a;
}

.btn-range-set {
    background: #0f3460;
}

.btn-range-set:hover {
    background: #13407a;
}

/* === 进度文本 === */
.prog-text {
    font-size: 11px;
    color: #888;
    text-align: center;
}

/* === 弹性占位 === */
.flex-spacer {
    flex: 1;
}

/* === 时间轴行 === */
.timeline-play-row {
    display: flex;
    align-items: center;
    gap: 10px;
}

.timeline-buttons-row {
    display: flex;
    gap: 8px;
    align-items: center;
}

.timeline-segments {
    position: relative;
    height: 6px;
    background: #1a1a2e;
    border-radius: 3px;
    overflow: hidden;
    margin-top: 2px;
}

.segment-bar {
    position: absolute;
    top: 0;
    left: 0;
    height: 100%;
    width: 100%;
}

/* === 字体层级调整 === */
.panel label {
    font-size: 12px;
}

.tip {
    font-size: 11px;
}

.btn {
    font-size: 14px;
}

/* === 按钮交互增强 === */
.btn:not(:disabled):hover {
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(233, 69, 96, 0.2);
}

.btn:not(:disabled):active {
    transform: translateY(0);
    box-shadow: none;
}

.btn:disabled {
    opacity: 0.5;
    cursor: not-allowed;
}

.btn-go:not(:disabled):hover {
    transform: translateY(-1px);
    box-shadow: 0 3px 8px rgba(233, 69, 96, 0.25);
}

.btn-go:not(:disabled):active {
    transform: translateY(0);
}

.toolbar button:not(.active):hover {
    transform: translateY(-1px);
}

/* === 状态栏增强 === */
.topbar .status {
    font-size: 13px;
}
```

- [ ] **Step 2: Verify CSS file is valid**

```bash
# No easy CSS validator in project — manual review of the appended section
wc -l static/css/style.css
```

Expected: ~490 lines (original ~290 + ~200 new)

---

### Task 2: Add showToast() and showModal() JS functions

**Files:**
- Modify: `static/js/app.js` (insert after line 35, before the `// ==================== 工具 ====================` section)

**Steps:**

- [ ] **Step 1: Insert showToast() and showModal() after the init block**

Insert this code block after line 33 (`resizeCanvas();`) and before line 35 (`// ==================== 工具 ====================`):

```javascript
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
    // 图标映射
    var icons = { success: '✅', error: '❌', warning: '⚠️', info: 'ℹ️' };
    el.textContent = (icons[type] || '') + ' ' + msg;
    el.addEventListener('click', function () { removeToast(el); });
    container.appendChild(el);
    // 3秒后自动移除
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
        // 移除已有 modal（如果有）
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
        cancelBtn.textContent = '取消';  // 取消
        cancelBtn.addEventListener('click', function () {
            overlay.remove();
            resolve(false);
        });

        var confirmBtn = document.createElement('button');
        confirmBtn.className = 'modal-btn-confirm';
        confirmBtn.textContent = '确定';  // 确定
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

        // 键盘支持
        function onKey(e) {
            if (e.key === 'Escape') { overlay.remove(); resolve(false); cleanup(); }
            if (e.key === 'Enter')  { overlay.remove(); resolve(true);  cleanup(); }
        }
        function cleanup() { document.removeEventListener('keydown', onKey); }
        document.addEventListener('keydown', onKey);

        // 自动聚焦确定按钮
        setTimeout(function () { confirmBtn.focus(); }, 50);
    });
}
```

- [ ] **Step 2: Verify insert position**

Read around the insert area:
```bash
sed -n '30,38p' static/js/app.js
```

Expected: New code appears between `resizeCanvas();` and `// ==================== 工具 ====================`

---

### Task 3: Clean up HTML inline styles

**Files:**
- Modify: `templates/index.html`

**Steps:**

- [ ] **Step 1: Replace all static inline styles with CSS classes in index.html**

Apply these replacements (use Edit tool for each):

**3a. Upload area** — Replace `<input type="file" id="videoFile" ...>` block:
```html
<div class="upload-zone" id="uploadZone">
    <div class="upload-icon">📁</div>
    <div class="upload-text">拖拽或点击上传视频</div>
    <div class="upload-sub">支持 mp4 / avi / mkv / mov</div>
    <input type="file" id="videoFile" accept="video/*" onchange="loadVideo(this)">
</div>
```

**3b. Brush size text** — Replace:
```html
<span style="font-size:10px;color:#888">画笔大小: <span id="sizeVal" style="color:#e94560">40</span> 像素</span>
```
with:
```html
<span class="brush-size-label">画笔大小: <span id="sizeVal" style="color:#e94560">40</span> 像素</span>
```

**3c. Range row** — Replace:
```html
<div style="display:flex;gap:4px;align-items:center;font-size:11px;color:#888">
    <span>从</span><input id="rangeStart" value="0" style="width:55px;...">
    <span>秒到</span><input id="rangeEnd" value="" style="width:55px;...">
    <span>秒</span>
</div>
<div style="font-size:10px;color:#666">留空=处理整段视频</div>
```
with:
```html
<div class="range-row">
    <span>从</span><input id="rangeStart" value="0" class="range-input">
    <span>秒到</span><input id="rangeEnd" value="" class="range-input">
    <span>秒</span>
</div>
<div class="range-hint">留空=处理整段视频</div>
```

**3d. Buttons** — Replace export button `style="background:#0f3460;color:#4ecca3"` with class `btn-export`:
```html
<button class="btn btn-export" id="btnExport" onclick="exportVideo()" disabled>📦 导出完整视频</button>
```

Replace reset button `style="background:#2a1a1a;color:#e94560;font-size:11px;padding:5px"` with class `btn-danger`:
```html
<button class="btn btn-danger" id="btnReset" onclick="resetEdits()" disabled>🗑 清除所有编辑</button>
```

**3e. Progress text** — Replace `style="font-size:11px;color:#888;text-align:center"` with class `prog-text`:
```html
<div class="prog-text" id="progText">等待开始...</div>
```

**3f. Edit history** — Replace:
```html
<div id="editHistoryList" style="font-size:10px;color:#888;max-height:160px;overflow-y:auto">
    <span style="color:#555">暂无编辑记录</span>
</div>
```
with:
```html
<div id="editHistoryList" style="max-height:160px;overflow-y:auto">
    <span class="edit-empty">暂无编辑记录</span>
</div>
```

**3g. Flex spacers** — Replace all `<span style="flex:1"></span>` and `<span style="flex:1"></span>` with `<span class="flex-spacer"></span>` (2 occurrences).

**3h. Timeline play row** — Replace `<div style="display:flex;align-items:center;gap:10px">` (the one with time label + play button) with `<div class="timeline-play-row">`

**3i. Timeline buttons row** — Replace `<div style="display:flex;gap:8px;align-items:center">` (the one with skip buttons) with `<div class="timeline-buttons-row">`

**3j. Set range buttons** — Replace the two buttons with `style="background:#0f3460"` with class `btn-range-set`:
```html
<button class="btn-go btn-range-set" onclick="setRangeFromCurrent()">📍 设为起始</button>
<button class="btn-go btn-range-set" onclick="setRangeEndFromCurrent()">📍 设为结尾</button>
```

**3k. Timeline segments** — Replace:
```html
<div id="timelineSegments" style="position:relative;height:6px;background:#1a1a2e;border-radius:3px;overflow:hidden;margin-top:2px">
    <div id="segmentBar" style="position:absolute;top:0;left:0;height:100%;width:100%"></div>
</div>
```
with:
```html
<div id="timelineSegments" class="timeline-segments">
    <div id="segmentBar" class="segment-bar"></div>
</div>
```

---

### Task 4: Replace alert() calls with showToast()

**Files:**
- Modify: `static/js/app.js`

**Steps:**

- [ ] **Step 1: Replace all 11 alert() calls**

Make these exact string replacements (using Edit tool, each individually for safety):

| # | Find | Replace with |
|---|------|------------|
| 1 | `alert('上传失败: ' + d.error)` | `showToast('上传失败: ' + d.error, 'error')` |
| 2 | `alert('上传失败: ' + e.message)` | `showToast('上传失败: ' + e.message, 'error')` |
| 3 | `alert('已有处理任务进行中，请等待完成');` | `showToast('已有任务进行中，请等待完成', 'warning');` |
| 4 | `alert('请先在画面上涂抹水印位置（红色区域）！');` | `showToast('请先涂抹水印位置（红色区域）！', 'warning');` |
| 5 | `alert('应用失败: ' + data.error)` | `showToast('应用失败: ' + data.error, 'error')` |
| 6 | `alert('请求失败: ' + e)` (applyEdit catch) | `showToast('请求失败: ' + e, 'error')` |
| 7 | `alert('导出失败: ' + data.error)` | `showToast('导出失败: ' + data.error, 'error')` |
| 8 | `alert('请求失败: ' + e)` (exportVideo catch) | `showToast('请求失败: ' + e, 'error')` |
| 9 | `alert('撤销失败: ' + d.error)` | `showToast('撤销失败: ' + d.error, 'error')` |
| 10 | `alert('请求失败: ' + e)` (undoEdit catch) | `showToast('请求失败: ' + e, 'error')` |
| 11 | `alert('请求失败: ' + e)` (resetEdits catch) | `showToast('请求失败: ' + e, 'error')` |

---

### Task 5: Replace confirm() calls with showModal() (async)

**Files:**
- Modify: `static/js/app.js`

**Steps:**

- [ ] **Step 1: Replace 5 confirm() calls. Each MUST add `await` because showModal() returns a Promise.**

**5a.** In `applyEdit()` (line ~445), replace:
```javascript
if (!confirm('将对 ' + formatTime(r.startSec) + ' 到 ' + formatTime(r.endSec)
    + '（' + (r.endFrame - r.startFrame) + ' 帧）应用当前遮罩，确认？')) return;
```
with:
```javascript
var confirmed = await showModal('将对 ' + formatTime(r.startSec) + ' 到 ' + formatTime(r.endSec)
    + '\n共 ' + (r.endFrame - r.startFrame) + ' 帧，应用当前遮罩？');
if (!confirmed) return;
```

**5b.** In `exportVideo()` (line ~496), replace:
```javascript
if (!confirm('将合成所有编辑生成完整视频，确认导出？')) return;
```
with:
```javascript
if (!await showModal('将合成所有编辑生成完整视频\n确认导出？')) return;
```

**5c.** In `exportVideo()` SSE callback (line ~546), replace:
```javascript
if (confirm('✅ 导出完成！\n\n文件: output/' + data.output + '\n\n中间文件已自动清理（processed_frames + .uploads）。\n\n是否打开输出文件夹？')) {
    fetch('/api/open-output', { method: 'POST' });
}
```
with:
```javascript
if (await showModal('导出完成！\n文件: output/' + data.output + '\n\n中间文件已自动清理\n是否打开输出文件夹？')) {
    fetch('/api/open-output', { method: 'POST' });
}
```
AND add `async` to the SSE callback:
```
evt.onmessage = async function (e) {
```

**5d.** In `undoEdit()` (line ~589), replace:
```javascript
if (!confirm('撤销此编辑？该片段将恢复原始状态。')) return;
```
with:
```javascript
if (!await showModal('撤销此编辑？\n该片段将恢复原始状态。')) return;
```

**5e.** In `resetEdits()` (line ~602), replace:
```javascript
if (!confirm('清除所有编辑？所有处理过的帧将丢失！')) return;
```
with:
```javascript
if (!await showModal('清除所有编辑？\n所有处理过的帧将丢失！')) return;
```

---

### Task 6: Add drag-and-drop upload support

**Files:**
- Modify: `static/js/app.js` (add after `canvas` event listeners section)

**Steps:**

- [ ] **Step 1: Add drag-drop event handlers**

Insert after the `canvas.addEventListener('touchend', ...)` block and before `// 快捷键`, add:

```javascript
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
        // 将拖拽的文件设置到 input 上，触发 loadVideo
        var input = document.getElementById('videoFile');
        // 使用 DataTransfer 构造 FileList
        var dt = new DataTransfer();
        dt.items.add(files[0]);
        input.files = dt.files;
        loadVideo(input);
    }
});
```

---

### Task 7: Clean edit history panel inline styles (app.js)

**Files:**
- Modify: `static/js/app.js`

**Steps:**

- [ ] **Step 1: Replace inline styles in renderEditHistoryPanel()**

Replace lines in `renderEditHistoryPanel()`:

```javascript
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
```

---

### Task 8: Add card partitions to panel HTML

**Files:**
- Modify: `templates/index.html`

**Steps:**

- [ ] **Step 1: Wrap panel sections in card divs**

Update the panel content so logical sections are wrapped:

```html
<div class="panel">
    <!-- 上传区 -->
    <div class="card">
        <label>📁 视频文件</label>
        <div class="upload-zone" id="uploadZone">
            <div class="upload-icon">📁</div>
            <div class="upload-text">拖拽或点击上传视频</div>
            <div class="upload-sub">支持 mp4 / avi / mkv / mov</div>
            <input type="file" id="videoFile" accept="video/*" onchange="loadVideo(this)">
        </div>
        <div class="info-row"><span>分辨率</span><span id="infoRes">-</span></div>
        <div class="info-row"><span>帧率</span><span id="infoFps">-</span></div>
        <div class="info-row"><span>总帧数</span><span id="infoFrames">-</span></div>
        <div class="info-row"><span>时长</span><span id="infoDuration">-</span></div>
    </div>

    <!-- 绘制工具 -->
    <div class="card">
        <label>🖌️ 绘制工具</label>
        <div class="toolbar">
            <button id="btnBrush" class="active" onclick="setTool('brush')">🖊 画笔</button>
            <button id="btnEraser" onclick="setTool('eraser')">◻ 橡皮</button>
            <button onclick="clearMask()">🗑 清除遮罩</button>
        </div>
        <span class="brush-size-label">画笔大小: <span id="sizeVal" style="color:#e94560">40</span> 像素</span>
        <input type="range" id="brushSize" min="5" max="200" value="40" oninput="updateBrushSize()">
    </div>

    <!-- 处理范围 + 操作 -->
    <div class="card">
        <label>🎯 处理范围</label>
        <div class="range-row">
            <span>从</span><input id="rangeStart" value="0" class="range-input">
            <span>秒到</span><input id="rangeEnd" value="" class="range-input">
            <span>秒</span>
        </div>
        <div class="range-hint">留空=处理整段视频</div>
        <button class="btn btn-primary" id="btnApply" onclick="applyEdit()" disabled>🎯 应用到片段</button>
        <button class="btn btn-export" id="btnExport" onclick="exportVideo()" disabled>📦 导出完整视频</button>
        <button class="btn btn-danger" id="btnReset" onclick="resetEdits()" disabled>🗑 清除所有编辑</button>
        <div class="progress-bar"><div class="progress-fill" id="progFill"></div></div>
        <div class="prog-text" id="progText">等待开始...</div>
    </div>

    <!-- 编辑历史 -->
    <div class="card">
        <label>📋 编辑历史</label>
        <div id="editHistoryList" style="max-height:160px;overflow-y:auto">
            <span class="edit-empty">暂无编辑记录</span>
        </div>
    </div>

    <!-- 使用说明 -->
    <div class="card">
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
</div>
```

Note: The right area (canvas + timeline) stays unchanged except for inline style cleanups done in Task 3.

---

### Task 9: Final verification

**Steps:**

- [ ] **Step 1: Verify all files syntax**

```bash
# CSS: no formal validator available, review visually
# JS: check with Node
node static/js/app.js
# Should show "document is not defined" (normal for browser code, NOT SyntaxError)

# Python: verify module still loads
cd "D:/vibe_project/水印"
./iopaint_env/Scripts/python.exe -c "import sys; sys.path.insert(0,'.'); import importlib.util; spec=importlib.util.spec_from_file_location('v','video_watermark_app.py'); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); print('OK')"
```

- [ ] **Step 2: Manual smoke test checklist**
  1. Start app → open in browser
  2. Verify upload zone appears (not raw file input)
  3. Drag a video file onto upload zone → verifies drag-drop works
  4. Verify card partitions visible in left panel
  5. Click apply without mask → Toast warning appears (not alert)
  6. Apply with mask → Modal confirm appears (not confirm dialog)
  7. Press Enter on modal → confirms, Esc → cancels
  8. Export → final modal appears instead of nested confirm

- [ ] **Step 3: Commit**

```bash
git add static/css/style.css static/js/app.js templates/index.html
git commit -m "v4.7: UI/UX优化 - Toast通知 + Modal确认框 + 拖拽上传 + 面板卡片分区 + 内联样式清理 + 字体/按钮增强"
```
