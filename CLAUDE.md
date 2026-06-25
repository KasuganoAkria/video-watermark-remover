# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

视频水印去除工具 — 基于 IOPaint (LaMa 模型) + RTX 4060 GPU 加速，提供 Web 交互界面，支持多次非破坏性编辑、时间轴实时预览、手动导出。

## 环境

- **Python**: 3.11.9（虚拟环境 `iopaint_env/`，位于项目根目录。**严禁升级到 3.12+**，IOPaint 1.6.0 的依赖 `Pillow 9.5.0` 等不适配 Python 3.13）
- **GPU**: NVIDIA RTX 4060 Laptop 8GB, CUDA 驱动 13.2
- **PyTorch**: 2.11.0+cu128（GPU 版，已安装。根目录的 whl 文件已删除）
- **IOPaint**: 1.6.0, 模型 Lama (big-lama.pt, ~196MB, 缓存于 `~/.cache/torch/hub/checkpoints/`)
- **关键依赖**: FastAPI 0.108, OpenCV 4.11, FFmpeg 8.0, Pillow 9.5.0（强制锁版本）

### 显卡环境

- PyTorch CUDA 版安装因 download.pytorch.org 不稳定，**必须用 `pip download` 而非 `pip install`** 先下到本地再装
- 国内用阿里云镜像 `mirrors.aliyun.com/pypi/simple/` 下载 CPU 版无问题，但 CUDA 版仅在 pytorch.org
- 驱动 CUDA 13.2 向下兼容 cu128，已验证可用
- 参见 tag `gpu加速刚装好` (`a3f2c45`)

## 版本演进

| 版本 | 标签 | 内容 |
|------|------|------|
| v1 | `v1.0-初始存档` | 基础项目骨架、IOPaint 安装 |
| v2 | `v1.0-视频处理基本功能实现` | 命令行批量脚本 + 基础 Web 交互 |
| v3 | - | 全中文界面、视频时间轴拖动取帧、处理范围选择 |
| v4 | `最终版1.0` | 非破坏性多次编辑、手动导出、撤销、时间轴预览 |
| v4.1 | (历史) | 播放/暂停、逐帧步进、画笔预览、一键启动 |
| v4.2 | (历史) | 线程安全+GPU互斥锁、帧缓存层、SSE事件驱动、FFmpeg错误检查、上传大小限制、v3遗留清理 |
| v4.5 | (历史) | 遮罩持久化(.npy)+累积遮罩方案——每次从原始帧+累积遮罩运行LaMa，杜绝水印复现 |
| v4.6 | (历史) | 导出后自动清理(processed_frames+.uploads)、撤销GPU锁修复、UI完全重置、死代码清理 |
| v4.7 | `master` (当前) | 前后端分离(独立HTML/CSS/JS文件)、Toast通知+Modal对话框替代alert/confirm、拖拽上传(面板+画布)、面板卡片分区、内联样式清理、字体/按钮交互增强、纯黑配色 |

## 启动命令

```bash
# 一键启动（推荐）
双击 "视频去水印.bat"    # 自动启动 IOPaint + Web 工具 + 打开浏览器

# 或手动分步启动
cd "D:/vibe_project/水印"
.\iopaint_env\Scripts\iopaint.exe start --model=lama --device=cuda --port=8080
.\iopaint_env\Scripts\python.exe video_watermark_app.py
```

浏览器打开 `http://127.0.0.1:8765`

**端口分配**：IOPaint=8080，Web=8765，不可更改（硬编码）

## 架构

前后端分离项目（v4.7）：

```
video_watermark_app.py       (~712行) FastAPI 后端 — 纯 API 逻辑 + 内部函数
templates/
  index.html                 HTML 结构（~120行）
static/
  css/style.css              样式表（~644行）
  js/app.js                  前端逻辑（~500行）
```

FastAPI 通过 `StaticFiles` 挂载 `static/` 目录，`GET /` 读取 `templates/index.html` 返回。

### 已解决：Python 转义问题

**此问题已根除。** 前端文件独立后不再经过 Python `"""..."""` 字符串，转义 bug 不复存在。修改前端只需编辑对应的 `.html`/`.css`/`.js` 文件，刷新浏览器即可生效，无需重启后端。

### 后端 API 端点（全部在 8765 端口）

| 端点 | 方法 | 用途 |
|------|------|------|
| `/` | GET | 服务 `templates/index.html`（独立前端文件，CSS/JS 通过 `/static/` 路由） |
| `/api/upload` | POST | 上传视频，存入 `.uploads/`，返回宽高/帧率/帧数/时长 |
| `/api/seek/{filename}/{seconds}` | GET | 获取指定秒的帧。**核心差异点**：先查 `frame_overrides`，命中返回 PNG，未命中读原始视频返回 JPEG |
| `/api/apply` | POST | v4 核心：处理片段 → 写入 `processed_frames/` → 更新 `frame_overrides` → 不导出 |
| `/api/export` | POST | v4 核心：遍历全帧，有 override 用 PNG 无则读原始 → FFmpeg 合成 → `output/` |
| `/api/edits/{filename}` | GET | 返回 `session_edits[filename]` |
| `/api/undo/{filename}/{edit_id}` | POST | 从堆栈弹出该 edit 的帧，清理文件 |
| `/api/reset/{filename}` | POST | 清空所有编辑 + 删除 `processed_frames/{stem}/` |
| `/api/progress/{type}/{job_id}` | GET | SSE 进度推送，`type` = `apply` 或 `export` |
| `/api/open-output` | GET | 资源管理器打开 `output/` 目录 |
| `/api/process` | POST | **v3 遗留**：直接处理+导出（前端已不用，保留备查） |

### 数据流

```
用户上传视频 → .uploads/{uuid}_{name}.mp4 → video_cache[filename] = {path, width, height, fps, frames, duration}
   ↓
seekToTime(t) → GET /api/seek/{fn}/{t} → 先查 frame_overrides[fn][frame_num] → 命中返回PNG / 未命中读原视频返回JPEG
   ↓
用户涂遮罩 → applyEdit() → POST /api/apply → _apply_frames() → 逐帧 call_inpaint(PNG) → processed_frames/{stem}/frame_NNNNN.png
   ↓
frame_overrides[fn][frame_num].append((edit_id, png_path))  ← 堆栈设计，支持重叠编辑
   ↓
用户导出 → exportVideo() → POST /api/export → _compose_export() → 遍历全帧做选择 → FFmpeg → output/{stem}_clean.mp4
```

### 关键全局状态（Python 端，内存常驻，重启丢失）

```python
video_cache = {}       # {filename: {path, width, height, fps, frames, duration}}
frame_overrides = {}   # {filename: {frame_num: [(edit_id, png_path), ...]}}      ← 堆栈
session_edits = {}     # {filename: [{id, start_frame, end_frame, start_time, end_time, timestamp, frame_count}]}
apply_jobs = {}        # {job_id: {running, progress, total, msg, filename, edit_id}}
export_jobs = {}       # {job_id: {running, progress, total, msg, filename}}
current_job = {}       # v3 遗留，v4 不再使用
```

### 关键全局变量（前端 JS）

| 变量 | 用途 |
|------|------|
| `videoFilename` | 上传后服务端返回的 UUID 前缀文件名 |
| `videoDuration/videoFps/videoFrames` | 视频元数据 |
| `currentTime` | 当前显示帧的秒数 |
| `maskData` | Canvas `ImageData`，仅 alpha 通道有意义 |
| `frameImage` | 当前帧的 HTML Image 对象 |
| `showMask` | 布尔，Tab 键控制是否绘制遮罩层 |
| `mouseX/mouseY` | 鼠标在 canvas 内部坐标，-1 表示鼠标在画布外 |
| `isPlaying` / `playbackTimer` | 播放状态和 setInterval 句柄 |
| `edits` / `hasEdits` | 从 `/api/edits` 拉取的编辑历史缓存 |
| `isApplying` / `isExporting` | 防止重复提交的锁 |

### 目录结构

```
水印/
├── iopaint_env/                  # Python 3.11 虚拟环境（gitignore）
├── .uploads/                     # 上传的视频缓存（gitignore）
├── output/                       # 导出视频输出（gitignore）
├── processed_frames/             # v4 编辑中间帧持久目录（gitignore）
├── templates/
│   └── index.html                # 前端 HTML 模板
├── static/
│   ├── css/style.css             # 样式表
│   └── js/app.js                 # 前端逻辑
├── video_watermark_app.py        # 主程序 — FastAPI 后端（~712行）
├── video_watermark_remove.py     # v2 命令行批量脚本（已弃用）
├── video_watermark_interactive.py # v2 交互式命令行（已弃用）
├── 启动IOPaint.bat               # 单独启动 IOPaint（仅调试用）
├── 视频去水印.bat                 # 一键启动（主入口）
└── CLAUDE.md                     # 本文档
```

### 用户交互流程

```
① 双击「视频去水印.bat」→ IOPaint+Web自动启动 → 浏览器打开
② 上传视频 → 首帧显示在画布 + 时间轴亮起
③ 拖时间轴或按空格播放定位到水印位置
④ 画笔(红色)涂抹水印区域 → 橡皮修正 → Tab按住对比原图
⑤ 点「📍设为起始」「📍设为结尾」确定范围
⑥ 点「应用到片段」→ GPU逐帧处理 → 时间轴绿色色条标记
⑦ 可跳到其他位置重复③-⑥（用不同遮罩）
⑧ 拖动时间轴预览所有编辑
⑨ 满意后点「导出完整视频」→ output/
```

### 快捷键

| 键 | 功能 |
|----|------|
| `Space` | 播放 / 暂停 |
| `←` `→` | 退1帧 / 进1帧 |
| `Tab` | 按住看原始画面（隐藏遮罩） |
| `B` / `E` | 画笔 / 橡皮 |
| `[` `]` | 画笔缩小 / 放大 |
| `Ctrl+C` | 清除所有遮罩标记 |

## 命名约定

- API 路径前缀：`/api/`，REST 风格命名（`/api/apply` 而非 `/api/applyEdit`）
- 文件名：中文 bat（面向用户），全英文 `.py` 文件
- Python 函数：下划线风格 `_apply_frames`、`call_inpaint`
- 前端函数：驼峰风格 `applyEdit`、`seekToTime`、`buildMaskB64`
- 内部 helper 函数以 `_` 开头：`_init_session`、`_apply_frames`、`_compose_export`
- 帧存储命名：`frame_{帧号:08d}.png`，如 `frame_00000123.png`
- 输出文件命名：`{原文件名_stem}_clean.mp4`

## 已知陷阱（按影响严重程度排序）

### 1. Python `"""..."""` 转义问题 — ✅ 已根治（v4.6+）

前端文件已独立于 Python 之外（`templates/index.html` + `static/css/style.css` + `static/js/app.js`），转义问题不复存在。修改前端直接编辑独立文件，刷新浏览器即可，无需重启后端。

历史记录：JS 嵌在 Python `"""` 三引号时，`\'` 被 Python 解释为转义（`\'` → `'`），导致 `undoEdit(\''+e.id+'\')` → `undoEdit(''+e.id+'')`，页面瘫痪。当时用 `data-eid` + `this.dataset.eid` 绕过了这个问题。

### 2. `cv2.imwrite` 中文路径静默失败

项目路径 `D:\vibe_project\水印\` 含中文。`cv2.imwrite(str(path))` 返回 `True` 但**不写文件**——因为 OpenCV 内部用 C++ 窄字符 API 处理 GBK 路径失败。

**解决方案**：全局使用 `imwrite_safe()` 替代 `cv2.imwrite`：
```python
def imwrite_safe(path, img, params=None):
    ext = os.path.splitext(str(path))[1]
    ok, buf = cv2.imencode(ext, img, params or [])
    if ok:
        Path(path).write_bytes(buf.tobytes())
    return ok
```
先 `cv2.imencode` 编码到内存，再用 Python 的 `Path.write_bytes` 写盘——Python I/O 原生支持 UTF-8 路径。

**影响范围**：`video_watermark_app.py` 中所有图片写出（上传首帧、apply 帧存储、export 帧组装）。

### 3. IOPaint API JPEG → 模型返回原图不变

`call_inpaint()` 中 `cv2.imencode(".jpg", ...)` 传给 IOPaint `/api/v1/inpaint`，API 返回 200 但结果是原图——**模型对 JPEG 编码的图像无效**。

**确认**：用红色纯色块测试——JPEG 传图 diff=0，PNG 传图 diff>0（水印被清除）。

**解决方案**：帧和遮罩**必须都用 `.png` 编码**：
```python
_, ib = cv2.imencode(".png", frame_bgr)  # JPEG → PNG
_, mb = cv2.imencode(".png", mask)
```

### 4. 遮罩 alpha 通道丢失

前端 `maskData` 只有 `data[i+3]`（alpha）有值，R/G/B 全是 0。直接 `canvas.toDataURL('image/png')` 导出，OpenCV 解码为灰度图后——全黑！

**解决方案**：前端 `buildMaskB64()` 中手动构造可见 ImageData：
```javascript
// alpha>128 → 白色(RGB=255)，其余 → 黑色(RGB=0)
if(maskData.data[i+3] > 128){
    visMask.data[i]=255; visMask.data[i+1]=255; visMask.data[i+2]=255; visMask.data[i+3]=255;
} else {
    visMask.data[i]=0; visMask.data[i+1]=0; visMask.data[i+2]=0; visMask.data[i+3]=255;
}
```

### 5. 浏览器缓存

前端修改后浏览器可能缓存旧版 JS。页面顶部版本标识（`v4`）未变时尤其容易踩坑。

**操作**：每次改完前端，提醒用户或自行 `Ctrl+Shift+R` 强制刷新。

### 6. FFmpeg 参数顺序

`-frames:v` 和其他输出选项必须放在**所有 `-i` 之后**，否则 FFmpeg 误将其应用于前面的输入文件。

### 7. LaMa vs CV2 模型

IOPaint 内置两个模型。`lama` 是深度学习 AI 修复（效果好，需要 GPU），`cv2` 是 OpenCV 传统 inpainting（极快但效果糊）。**项目始终用 `lama`**，cv2 不可用于水印去除。

### 8. Python 版本避坑

Python 3.13 太新，IOPaint 1.6.0 依赖 `Pillow==9.5.0` 的源码编译失败、`numpy` 旧版无 py313 wheel。**必须用 Python 3.11**，3.12 理论上可行但未经测试。

### 9. 端口占用排查

两个端口 8765 和 8080 分别被 Web 和 IOPaint 占用。重启前：
```bash
netstat -ano | grep -E ":(8765|8080)" | grep LISTENING
# 只杀确定是 Web/IOPaint 的进程
taskkill //PID <pid> //F
```

## 调试速查

```bash
# 测试后端 alive
curl http://127.0.0.1:8765 && curl http://127.0.0.1:8080

# 测试 upload + seek
.\iopaint_env\Scripts\python.exe -c "
import requests; fn = requests.post('http://127.0.0.1:8765/api/upload',
  files={'video': open('.uploads/xxx.mp4','rb')}).json()['filename'];
print(requests.get(f'http://127.0.0.1:8765/api/seek/{fn}/0').headers['content-type'])"

# 查编辑历史
curl http://127.0.0.1:8765/api/edits/{filename}

# JS 语法验证（需要 Node.js — 前端已是独立文件，可直接检查）
node static/js/app.js
```

## 后续优化方向（已讨论，未实现）

以下在对话中讨论并确认了优先级，但尚未执行：

1. ✅ **分离前后端文件**：已完成（v4.6+）。HTML/CSS/JS 已拆出到 `templates/` + `static/`。
2. **编辑历史持久化**：每次 apply/undo 序列化到 `processed_frames/{stem}/session.json`，重启可恢复。
3. **自动清理上传缓存**：.uploads 超过 24h 自动删除。
4. **遮罩预设模板**：左上角/右下角/底部横条一键生成遮罩。
5. **画布滚轮缩放 + 拖拽平移**：Ctrl+滚轮缩放，按住拖拽平移。
6. **处理速度显示**：apply 过程中实时显示 `X.X 帧/秒`。

## 未完成/已知问题

- 编辑历史在服务重启后丢失（磁盘文件 `processed_frames/` 仍在但内存 `session_edits` 为空）
- 同时只能处理一个视频，上传第二个不会清理前一个的缓存
- 无移动端适配——需要桌面浏览器
