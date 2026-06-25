# 前端 UI/UX 优化设计

## 目标

提升界面专业感和易用性，替换原生弹窗，美化控件，建立视觉层次。

## 范围

### 第一批：体验硬伤（必做）

#### 1. Toast 通知系统
- 替代所有 8 处 `alert()` 调用
- 位置：页面右上角固定，从顶部滑入
- 类型：success（绿）、error（红）、info（蓝）
- 行为：自动 3 秒消失，可手动点击关闭
- 实现：纯 CSS animation + JS 动态创建 DOM 元素
- 添加 `.toast-container` + `.toast` CSS，JS 新增 `showToast(msg, type)` 函数

#### 2. Modal 确认对话框
- 替代所有 5 处 `confirm()` 调用
- 样式：深色背景遮罩 + 居中卡片，匹配当前主题色
- 支持键盘：Enter 确认、Esc 取消
- 实现：CSS + JS，`showModal(msg)` 返回 Promise<boolean>
- 异步化：原 `if (confirm(...))` 改为 `if (await showModal(...))`

#### 3. HTML 内联样式清理
- `index.html` 中所有 `style="..."` 提取为 CSS class
- `renderEditHistoryPanel()` 内联改为 CSS class（`.edit-item`、`.edit-undo-btn`）

#### 4. 文件上传美化
- 隐藏原生 `<input type="file">`
- 自定义 `.upload-zone`：拖拽区域，虚线边框，图标 + 文字提示
- 支持拖拽 `.mp4` 文件

### 第二批：视觉提升（顺便做）

#### 5. 面板卡片分区
- 左侧面板分 4 个卡片区：视频信息、绘制工具、处理操作、编辑历史
- 每个卡片使用 `.card` class：微亮背景 `#1a1a3a`，圆角 8px，内边距

#### 6. 字体层级调整
- 标签 11px → 12px
- 正文 10px → 11px
- 按钮 13px → 14px

#### 7. 按钮交互增强
- hover: `translateY(-1px)` + `box-shadow`
- active: `translateY(0)` + 阴影减弱
- disabled: 统一灰色处理

### 不做
- 滚轮缩放画布（改动大，需 canvas 变换矩阵）
- 进度条速度/剩余时间（需后端额外数据）
- JS 重构/ES6 模块化（保持兼容性）

## 文件影响

| 文件 | 改动 |
|------|------|
| `static/css/style.css` | 新增：toast、modal、upload-zone、card、edit-item 样式；调整字体/按钮 |
| `static/js/app.js` | 新增：showToast、showModal、拖拽上传；替换所有 alert/confirm |
| `templates/index.html` | 新增 upload-zone 结构、toast-container；清理所有 style="" |
