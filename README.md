# 文件中转站

一个置顶的小工具窗口：把文件、文件夹、文字拖进来暂存、整理，再拖出去到其它软件。支持系统托盘、贴边收起，可打包为单文件 exe。

许可 AGPL-3.0，版本见 `filetransfer/__init__.py` 的 `__version__`（关于页同步显示）。

## 功能

### 添加与暂存

- **拖入窗口**，或点「添加文件… / 添加文件夹…」：
  - 资源管理器、聊天软件等提供的文件 / 文件夹
  - 办公软件中打开文件后拖出的内容：文字与表格 → 文字条目（保留 HTML 样式）；图片 → PNG（提供多种格式时取像素最多的原图）
  - 浏览器拖出的链接、图片 → 文字 URL 条目
  - 纯位图（无文件路径的图片）→ 保存为 PNG 文件条目
  - 选中的文字 → 文字条目（保留样式）
  - 单行绝对路径文本 → 文件条目
- 列表内 **Ctrl+V** 粘贴，处理逻辑与拖入一致
- 位于系统临时目录的源文件在加入时复制 / 硬链接到 `filetransfer_staged\`；已失效的路径按文字条目暂存
- 相同内容只保留一条

### 列表

- 分类标签：全部 / 文件 / 文件夹 / 文字
- 文件、文件夹不存在时条目显示为红色
- 固定条目显示 `[已固定]` 前缀
- 文字条目显示首行预览，悬停提示完整内容

### 拖出

- 在条目上按住左键拖到目标软件，可多选
- 默认输出：文件 / 文件夹 → 文件 URL，文字 → 纯文本
- **触发修饰键**（键位可在设置中选 Ctrl / Alt / Shift，默认 Shift）：
  - **按住**（默认）：拖出时文字附带 HTML 样式，文件 / 文件夹改为给出路径文本
  - **状态锁定**：按一次修饰键等同按住，再按一次恢复；底部右侧固定显示「状态锁定：按住 / 未按」，仅此模式显示
- 拖出成功后可自动复制到剪贴板（文件同右键「复制」，文字为「带样式复制」），默认开启

### 双击条目

- 文件 → 用系统默认程序打开
- 文件夹 → 在资源管理器中打开
- 文字 → 弹窗编辑（编辑后为纯文本，换行保留）

### 右键菜单

文件 / 文件夹：

- 打开所在位置
- 复制（文件 URL，可直接粘贴到资源管理器）
- 复制路径为文本

文字：

- 复制为纯文本
- 带样式复制（HTML）

全部条目通用：

- 固定 / 取消固定
- 调整顺序（新窗口中上移 / 下移）

### 固定与顺序

- 固定条目保存在启动目录 `list.json`，启动时恢复；「清空」只清未固定项
- 调整后的顺序一并保存，固定项的顺序跨重启保留

### 窗口行为

- 置顶显示（可设置）
- 贴边收起：拖到屏幕边缘吸附，鼠标离开设定时长后收起为一条窄边，鼠标靠近或切回窗口时弹出，拖离边缘取消吸附
- 系统托盘：菜单「显示主界面 / 设置 / 退出」，双击托盘图标显示主界面
- 最小化到托盘（默认关）；启动时不显示主界面（默认关）
- 「退出」执行退出清理（见下）并结束进程

### 设置

「设置」按钮打开，保存在启动目录 `settings.json`：

| 设置项 | 默认值 |
|--------|--------|
| 窗口置顶 | 开 |
| 贴边收起 | 开 |
| 贴边容差 (px) | 60 |
| 收起延迟 (秒) | 1.5 |
| 触发修饰键 | Shift（可选 Ctrl / Alt / Shift） |
| 触发方式 | 按住（可选 按住 / 状态锁定） |
| 拖出到其它软件后从列表移除（固定项除外） | 关 |
| 自动复制到剪贴板 | 开 |
| 退出时删除暂存目录中的临时文件 | 开 |
| 启动时不显示主界面 | 关 |
| 最小化到托盘图标 | 关 |


### 数据文件位置

开发运行时位于启动目录（`run.bat` 所在目录），打包后位于 exe 所在目录：

| 文件 | 用途 |
|------|------|
| `settings.json` | 设置 |
| `list.json` | 固定条目及其顺序 |
| `filetransfer_staged\` | 暂存保全的源文件与拖入的图片（按需创建） |

## 平台兼容

程序核心（Python / Qt 代码）为跨平台实现，无平台专用 API。各平台差异：

| 能力 | Windows | macOS | Linux |
|------|---------|-------|-------|
| 运行 | `run.bat` 或 `python -m filetransfer` | `python -m filetransfer` | 同左 |
| 打包 | `build.bat` | `pyinstaller`（`--add-data` 分隔符为 `:`） | 同左 |
| 打开所在位置 | `explorer /select,` | `open -R` | D-Bus FileManager1 定位选中，不可用时 `xdg-open` 打开父目录 |
| 临时文件保全（硬链接） | NTFS 支持，失败自动改为复制 | ✓ | 文件系统不支持时自动改为复制 |
| 系统托盘 | ✓ | ✓ | 取决于桌面环境；托盘不可用时“启动不显示主界面”会强制显示主窗口 |
| 贴边收起、拖出落点判定 | ✓ | ✓ | X11 正常；Wayland 下窗口定位与全局光标位置受合成器限制，行为可能退化 |

冒烟测试依赖 Qt offscreen 平台插件，各平台均可离屏运行。

## 从源码构建

环境要求：Windows、Python 3（开发与打包环境为 Python 3.15）。

### 安装依赖并运行

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
run.bat
```

`run.bat` 等价于 `.venv\Scripts\python.exe -m filetransfer`。

### 测试

```bat
.venv\Scripts\python.exe -m tests.smoke
```

离屏冒烟测试，覆盖添加、分类、拖出、固定、顺序、设置、托盘、贴边等；测试数据全部使用临时目录。

### 打包

```bat
build.bat
```

产出 `dist\FileTransfer.exe`：

- 单文件（onefile）、无控制台窗口
- exe 图标使用 `filetransfer\ico\file-transfer_256x256.ico`
- 生成的 `FileTransfer.spec` 位于项目根目录（与 `build.bat` 同目录）
- 脚本内全部为相对路径，项目目录可整体移动或在其它机器上构建；构建依赖已包含在 `requirements.txt`

打包前请关闭正在运行的 `FileTransfer.exe`，否则因文件占用构建失败。构建成功输出 `Build OK`，失败输出 `Build FAILED` 并返回非零退出码。

## 项目结构

| 路径 | 职责 |
|------|------|
| `filetransfer/storage.py` | 条目模型（文件 / 文件夹 / 文字）：去重、增删、文本编辑、固定清单，纯 Python |
| `filetransfer/filelist.py` | 可拖出列表控件、MIME 生成、右键菜单 |
| `filetransfer/snap.py` | 贴边吸附、收起 / 弹出动画 |
| `filetransfer/settings.py` | 设置读写、启动目录定位、图标路径 |
| `filetransfer/window.py` | 主窗口：标签过滤、拖入粘贴、托盘、设置 / 关于 |
| `filetransfer/__main__.py` | 程序入口（`python -m filetransfer`） |
| `tests/smoke.py` | 离屏冒烟自检（`python -m tests.smoke`） |
| `app.py` | 打包入口（PyInstaller 用） |
| `build.bat` | 打包脚本 |

## 许可

- 代码：AGPL-3.0
- 图标：[File transfer icons created by Ajmal Naha - Flaticon](https://www.flaticon.com/free-icon/file-transfer_5442202)
- Qt / PyQt6：GPL-3.0，详见软件内「关于Qt」
