# Windows 安装、下载与维护

## 普通用户

到 [GitHub Releases](https://github.com/jerryyao46-ux/cellgemma-desktop/releases/latest) 获取 `CellGemma-Desktop-Setup-Full.exe`。它包含固定版本下载清单，自动下载完整 GUI、运行时与模型的分卷，完成 SHA256 检查后解压。`CellGemma-Desktop-Setup-App.exe` 只安装应用及运行时，模型随后从应用内下载；两者都不是依赖开发者电脑的快捷方式。

默认安装到当前用户的 LocalAppData 下，无需 Python、Node.js 或管理员权限。推理仍需足够内存；推荐 NVIDIA 24GB VRAM、64GB系统内存及兼容显卡驱动。完整安装预留55GB，应用安装预留12GB。安装器会拒绝不满足路径长度/空间要求的目录，不覆盖现有程序或数据。

每个 GitHub Release 资产必须小于2GiB，完整归档因此拆为约1.9GB一卷。**不要只下载一个`.zip.001`当作完整压缩包，也不要只复制桌面启动器EXE。** 正常使用只需运行对应 Setup，下载/合并逻辑由安装器处理。

## 离线安装与恢复

将同一版本、同一类型的全部分卷放在对应安装器旁，安装器会先核验再使用本地卷，不重复下载。下载缓存保留在安装目标下的缓存目录，取消后重新运行即可恢复。断点返回范围、逐卷SHA256、拼接后的完整ZIP SHA256都要通过，错误内容不会进入最终安装目录。

解压发生在随机暂存目录；成功后再发布完整应用目录。已有目录非空时选一个新的安装目录，旧数据原样保留。安装器目前不执行覆盖升级或自动删除旧数据。

## 安装后的目录

```text
CellGemma Desktop/
  CellGemma Desktop.exe
  main.py
  cellgemma/
  web/
  runtime/                    内置Python、Qt及科学依赖
  models/google-cellgemma-e4b/ 完整版包含；App版后续下载
  data/                       可写便携目录下的研究数据与日志
```

默认数据可写时放在应用目录；只读安装位置回退到 `%LOCALAPPDATA%/CellGemmaDesktop/data`。应用界面和已完整随包模型仍从应用目录读取。显式指定 `--data-root` 的不可写目录会直接报错，而不是暗中改用另一位置。只读、不完整模型目录会提示复制整个模型目录并显式指定 `--model-dir`，避免悄悄重复下载大权重。

## 自动化安装

生产安装器只使用编译内嵌的固定 GitHub Release 清单，不接收任意远程清单：

```powershell
.\CellGemma-Desktop-Setup-App.exe --install --target "C:\CGApps" --report "C:\CGApps\install-report.json" --no-launch
```

上例要求目标位置对当前用户可写；默认图形模式会给出用户目录。安装完成的详细相对路径以安装器报告和完成页为准。

## 验收方法与边界

源码 CI 验证干净环境安装、CPU单元测试、Python编译和JS语法；Windows成品另验以下项目：

1. 将最终ZIP或安装器产物放到与开发目录不同的路径，含中文与空格，不使用软链接指回开发目录。
2. 清除 PATH 中开发Python/Node工具路径，并污染 PYTHONHOME/PYTHONPATH，确保所有模块与MSVC DLL实际来自包内。
3. 运行原生GUI、CSV/H5AD导入、模型目录发现、任务取消和导出；无内置模型时不伪造推理结果。
4. 用安装器的本地HTTP fixture测试断点、断连、损坏哈希、缺卷、Zip Slip、超长路径、取消和重复安装保护。
5. 从公开Release下载相同资产并验证SHA256，再安装和测试。干净GitHub Windows runner可验证跨机CPU与GUI运行时；它不提供3090 GPU，也不代表所有Windows/驱动组合。

每次发布的实际结果与未覆盖项写入[验证记录](validation.md)，不以“本机能开”替代干净环境验收。
