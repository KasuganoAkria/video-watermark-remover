# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

视频水印去除工具 — 基于 IOPaint (LaMa 模型) + RTX 4060 GPU 加速，提供 Web 交互界面，支持多次非破坏性编辑、时间轴实时预览、手动导出。

## 环境

- **Python**: 3.11.9（虚拟环境 `iopaint_env/`，位于项目根目录）
- **GPU**: NVIDIA RTX 4060 Laptop 8GB, CUDA 驱动 13.2
- **PyTorch**: 2.11.0+cu128（GPU 版，三个 whl 文件在根目录，已安装无须保留）
- **IOPaint**: 1.6.0, 模型 Lama (big-lama.pt, ~196MB, 缓存于 `~/.cache/torch/hub/checkpoints/`)
- **关键依赖**: FastAPI 0.108, OpenCV 4.11, FFmpeg 8.0, Pillow 9.5.0

## 启动命令

```bash
# 进入项目目录
cd "D:/vibe_project/水印"

# 启动 IOPaint GPU 服务 (端口 8080)
.\iopaint_env\Scripts\iopaint.exe start --model=lama --device=cuda --port=8080

# 启动 Web 工具 (端口 8765)
.\iopaint_env\Scripts\python.exe video_watermark_app.py
```

**或双击 bat**：`启动IOPaint.bat`（启动 IOPaint）、`视频去水印.bat`（启动 Web 工具，会自动拉 IOPaint）

浏览器打开 `http://127.0.0.1:8765`

## 架构

单文件全栈应用 `video_watermark_app.py`（~1100行）：FastAPI 后端 + 内嵌 HTML/JS 前端

### 后端 API 端点

| 端点 | 方法 | 用途 |
|------|------|------|
| `/` | GET | 服务完整 HTML 页面 |
| `/api/upload` | POST | 上传视频，返回元数据（宽高/帧率/帧数/时长） |
| `/api/seek/{filename}/{seconds}` | GET | 获取指定秒的帧（优先返回 processed_frames 中的已处理帧） |
| `/api/apply` | POST | v4: 处理片段并存到 processed_frames，不合成 |
| `/api/export` | POST | v4: 合成最终视频到 output/ |
| `/api/edits/{filename}` | GET | 列出编辑历史 |
| `/api/undo/{filename}/{edit_id}` | POST | 撤销单次编辑 |
| `/api/reset/{filename}` | POST | 清除所有编辑 |
| `/api/progress/{type}/{job_id}` | GET | SSE 进度推送（type=apply/export） |
| `/api/process` | POST | v3 遗留：直接处理+导出（保留但前端已不用） |

### 数据流

```
用户上传视频 → .uploads/{uuid}_{name}.mp4 → video_cache[filename] = {path, width, height, fps, frames, duration}
  ↓
前端 seekToTime(t) → GET /api/seek/{fn}/{t} → 先查 frame_overrides[fn][frame_num] → 有则返回PNG，无则读原始视频返回JPEG
  ↓
用户涂遮罩 → applyEdit() → POST /api/apply → _apply_frames() → 逐帧 call_inpaint() → 写入 processed_frames/{stem}/frame_NNNNN.png
  ↓
frame_overrides[fn][frame_num].append((edit_id, png_path))  ← 堆栈设计，支持重叠编辑
  ↓
用户导出 → exportVideo() → POST /api/export → _compose_export() → 遍历全帧，有override用PNG，无则读原始 → FFmpeg合成 → output/{stem}_clean.mp4
```

### 关键全局状态

```python
video_cache = {}       # {filename: {path, width, height, fps, frames, duration}}  上传后缓存
frame_overrides = {}   # {filename: {frame_num: [(edit_id, png_path), ...]}}       堆栈，最后=最新
session_edits = {}     # {filename: [{id, start_frame, end_frame, ...}]}           编辑元数据
apply_jobs / export_jobs  # 按 job_id 隔离的后台任务进度
```

### 目录结构

```
水印/
├── iopaint_env/          # Python 3.11 虚拟环境
├── .uploads/             # 上传的视频缓存
├── output/               # 导出视频输出目录
├── processed_frames/     # v4 编辑中间帧持久目录
├── video_watermark_app.py   # 主程序（全栈单文件）
├── video_watermark_remove.py   # v2 命令行批量脚本（已弃用）
├── 启动IOPaint.bat / 视频去水印.bat
└── *.whl                 # PyTorch GPU 安装包（已安装，可删除）
```

## 已知坑

1. **Python `"""..."""` 转义问题**：HTML/JS 嵌在 Python 三引号字符串中，`\'` 会被 Python 吃掉变成 `'`，导致 JS 字符串断裂。**严禁在 JS 代码中使用 `\'` 在单引号字符串内**——用 `data-xxx` 属性 + `this.dataset.xxx` 替代 onclick 内联引号。

2. **`cv2.imwrite` 中文路径静默失败**：项目路径含中文 `水印`，`cv2.imwrite` 不报错不写文件。全部改用 `imwrite_safe()`（先 `imencode` 再 Python 写文件）。

3. **IOPaint API 必须用 PNG 传帧**：`call_inpaint()` 用 JPEG 传图会导致模型返回原图不变。帧和遮罩都必须 `.png` 编码。

4. **浏览器缓存**：修改前端后，必须 `Ctrl+Shift+R` 强制刷新，否则可能加载旧版 JS。

5. **端口占用**：重启前先 `netstat -ano | grep ":8765"` 找 PID → `taskkill //PID xxx //F`

## 调试

```bash
# 测试后端 API
curl http://127.0.0.1:8765/api/edits/{filename}

# Python 端到端测试
.\iopaint_env\Scripts\python.exe -c "
import requests, json
# ... upload/seek/apply/export cycle
"

# 验证 JS 语法（需要 Node.js）
curl -s http://127.0.0.1:8765 > _served.html
python -c "import re; js=re.search(r'<script>(.*?)</script>', open('_served.html').read(), re.DOTALL).group(1); open('_check.js','w').write(js)"
node _check.js
```
