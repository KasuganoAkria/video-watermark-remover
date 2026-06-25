# 前后端分离设计

## 目标

将 `video_watermark_app.py` 从单文件全栈应用拆分为：
- 纯后端 Python 文件（FastAPI）
- 独立前端文件（HTML / CSS / JS）

不引入额外依赖，不影响现有功能。

## 文件结构

```
水印/
├── video_watermark_app.py       # 纯后端（去掉 HTML 三引号字符串）
├── templates/
│   └── index.html               # 纯 HTML 结构（从 Python 字符串中抽出）
├── static/
│   ├── css/
│   │   └── style.css            # 样式（从 <style> 标签抽出）
│   └── js/
│       └── app.js               # 前端逻辑（从 <script> 标签抽出）
```

## 方案细节

### 后端改动 (`video_watermark_app.py`)

1. **新增导入**：
   - `from fastapi.staticfiles import StaticFiles`
   - `from pathlib import Path`

2. **删除变量**：去掉 `HTML = """..."""` 整段字符串（72-763 行）

3. **挂载静态文件**：
   ```python
   app.mount("/static", StaticFiles(directory=str(SCRIPT_DIR / "static")), name="static")
   ```

4. **首页路由** 改为读取文件：
   ```python
   @app.get("/", response_class=HTMLResponse)
   async def index():
       return (SCRIPT_DIR / "templates" / "index.html").read_text(encoding="utf-8")
   ```

5. **其他所有 API / 内部函数保持不变**。

### 前端改动

将原三引号字符串中的三个部分分别写入独立文件：

| 原位置 | 新文件 |
|--------|--------|
| `<style>...</style>` | `static/css/style.css` |
| `<script>...</script>` | `static/js/app.js` |
| 其余 HTML 结构 | `templates/index.html` |

`index.html` 中通过 `<link>` 和 `<script src>` 引用外部资源：
```html
<link rel="stylesheet" href="/static/css/style.css">
<script src="/static/js/app.js"></script>
```

### 功能等价性保证

- **CSS**：逐字复制，无任何修改
- **JS**：逐字复制，不再被 Python `"""..."""` 包裹，彻底消除转义问题
- **HTML**：`<style>` 和 `<script>` 标签替换为外部引用，其余结构不变
- **API**：路由路径、参数、返回值完全不变

### 启动兼容

`视频去水印.bat` 无需修改，启动命令不变。
