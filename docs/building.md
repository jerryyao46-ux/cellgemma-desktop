# 构建 Windows 便携应用

## 产物与前提

构建目标是保留应用源码的独立目录：C# Windows 启动器、隔离 CPython、wheel 依赖、QtWebEngine 资源及本地页面。启动器调用包内 Python，不使用用户全局 Python 环境。整个目录一起分发，不能只移动 EXE。

构建推荐 Windows 10 / 11 x64、**Python 3.14 x64** 与系统 .NET Framework 4.x C# 编译器。已验收 Python 3.14.4；脚本按实际解释器版本生成隔离路径配置（3.14 对应 `python314._pth`），其他 Python 版本尚未完整实测。项目的 `requires-python >=3.12` 表示 Python 源包下限，不代表便携构建已跨版本验收。

先按 [README](../README.md#快速开始) 准备 `.venv`。复现已验证 CUDA 运行时可使用：

```powershell
.\.venv\Scripts\python.exe -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install -r requirements-portable-lock.txt
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pip check
```

锁文件记录 Python 3.14 x64 的完整 CUDA 依赖闭包，包含 `torch==2.11.0+cu128`。CPU 开发环境按 README 的 CPU wheel 命令安装，使用 `pyproject.toml` 中的同版本直接依赖；不要把 CUDA 锁文件当作 CPU 锁文件。PySide6 及其 QtWebEngine、Pdf、Addons、Essentials 组件应保持锁文件所记录的兼容组合。

## 构建和检查

```powershell
# 先审阅依赖闭包；此步骤不复制运行时
.\.venv\Scripts\python.exe scripts/build_portable.py --plan

# 运行源码测试
.\.venv\Scripts\python.exe -m pytest tests -q
node --check web/app.js

# 构建隔离运行时、启动器和应用目录
.\.venv\Scripts\python.exe scripts/build_portable.py

# 运行时与启动器检查
.\.venv\Scripts\python.exe scripts/build_smoke.py --gui
```

输出为 `release/CellGemma Desktop/`。脚本从已安装 wheel 的 RECORD 收集文件，保留原生库、Qt 资源、包元数据、Python 源码及第三方许可，不另行下载模型。完整构建会刷新依赖 manifest 与锁文件；提交前审阅变化。

仅在应用或前端改变、依赖不变时同步：

```powershell
.\.venv\Scripts\python.exe scripts/build_portable.py --sync-app
```

`--sync-app` 保留输出目录中已有的 `models/` 与 `data/`。这有利于本地开发，也意味着**已有发行目录并非干净的发布暂存目录**。发布前在新的暂存目录按清单组装，不把开发过程的研究数据与日志一起打包。

## 模型与数据分离

源码仓库和基础便携目录不携带 15.6GB 权重。用户可以在界面下载，或者运行：

```powershell
& ".\release\CellGemma Desktop\runtime\python.exe" ".\release\CellGemma Desktop\main.py" --download-model --download-source modelscope
```

附带模型的分发属于单独产物：保留上游模型许可和 attribution，核对固定 revision 与 manifest，说明 50 个模型资产的大小及哈希验证结果。不要把 `data/` 当作模型资产复制。

## 发布验收

1. 在独立、干净的暂存目录检查应用、运行时、前端、图标和许可证；运行时保留 CPython LICENSE、各 wheel `.dist-info` / licenses 及 QtWebEngine 第三方声明。
2. 核对根目录有 `LICENSE`、`NOTICE`、`THIRD_PARTY_NOTICES.md`，以及 README 所链接的公开文档和截图；检查应用与依赖 manifest 的实际覆盖范围。
3. 在无开发环境依赖的路径启动 EXE，验证原生窗口、中文显示、导入、取消与导出；启用离线环境变量后验证已下载模型加载。离线变量测试与物理断网测试分别记录。
4. 清理暂存目录中的研究数据、历史结果、缓存、日志、会话令牌、本机路径、内部验证材料及原始截图；按[源码检查表](open-source-checklist.md)另行检查源码包。
5. 对最终包生成 SHA256 并保留版本、依赖清单、构建参数与测试记录。先完成实物验收，再创建发布页面或填写下载链接。

GitHub Actions 只验证源码基础检查，不构建完整便携运行时，不下载模型，不运行 GPU 基准，也不自动发布产物。
