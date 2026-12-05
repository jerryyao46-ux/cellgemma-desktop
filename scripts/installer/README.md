# Windows 单文件安装器

面向 Windows 10/11 x64 和系统 .NET Framework 4.8；普通账户双击运行，不安装 Python、Node、GitHub CLI，不请求管理员权限。安装器使用内置固定 GitHub Release 清单，公开资源不要求登录。

## 构建

```powershell
python scripts/installer/build_installer.py --manifest build/release-v1.2.0/full-manifest.json --out build/installer/CellGemma-Desktop-Setup.exe
python scripts/installer/build_installer.py --manifest build/release-v1.2.0/app-manifest.json --out build/installer/CellGemma-Desktop-App-Setup.exe
```

构建使用系统 `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`，程序集版本 `1.2.0.0`，图标来自 `web/icon.ico`，资源名称为 `CellGemma.Installer.Manifest.json`。没有 NuGet 或额外第三方二进制。`--test-build` 生成专用 fixture EXE，**不要发布测试构建**。

清单沿用发布约定：`format`、`version`、`repository`、`release_tag`、`archive`、`parts`、`required_free_bytes`；额外支持：

- `flavor: "full"`：默认值，ZIP 名为 `CellGemma-Desktop-v1.2.0-Windows-x64-Full.zip`，完整离线模型版。
- `flavor: "app"`：ZIP 名为 `CellGemma-Desktop-v1.2.0-Windows-x64-App.zip`，应用运行时版，GUI 明示首次启动后另下模型。
- `max_relative_path_chars`：ZIP 完整 member 名最长字符数，**包括 `CellGemma Desktop/` 根目录**；缺省 195。值须与最终 ZIP 对应。

清单数字按 64 位整数读取。下载地址精确固定为 `https://github.com/jerryyao46-ux/cellgemma-desktop/releases/download/v1.2.0/<分卷名称>`；连续编号 `.001` 到 `.999`，每卷小于 2 GiB。仓库、版本、根目录、执行文件、哈希和总字节数同时验证。

## 用户操作与恢复

双击后选择较短的本机目录，默认 `%LOCALAPPDATA%\CellGemmaDesktop`；该目录与归档最长路径组合过长时，自动缩短为 `%LOCALAPPDATA%\CG`。实际程序位置是 `<所选目录>\CellGemma Desktop\CellGemma Desktop.exe`。程序显式限制完整展开路径少于 240 字符；路径过长会在下载前要求选择更短目录，不宣称任意长路径支持。

完整发行包可通过 HTTPS 自动下载；也可把**所有分卷放到安装器旁**再运行，逐卷 SHA256 正确即直接使用，不重复联网下载。下载缓存放在 `<所选目录>\download-cache\<版本-归档哈希前缀>`。取消或下载失败保留缓存和 `.part` 文件；重新点击“重试 / 继续”可断点续传。

HTTP 仅在 `206` 且 `Content-Range` 起点、终点、总大小正确时追加；收到 `200` 从头覆盖自身 `.part`。中断会自动重试，最多四次请求尝试、指数退避上限 8 秒；GUI 仍可手动重试。SHA 错误的缓存分卷重命名为 `.invalid-<随机值>`，不混入后续 ZIP。使用系统代理、TLS 1.2 和默认证书校验，不读取浏览器 cookie/token。

安装顺序：逐卷 SHA256 → 拼接流完整 ZIP SHA256 → ZIP64 路径预检 → 流式解压 → 原子发布目录。拼接流可随机 seek，不另存第二份 19 GB ZIP。临时目录形如 `<所选目录>\.cg-xxxxxxxx`，内部去掉规范 ZIP 根目录，最终重命名为 `CellGemma Desktop`。失败或取消仅清理本轮创建的暂存目录；已有安装和用户 data 保持原样，目标已存在时要求选择新目录。安装后保留下载缓存，用户可手动清理。

桌面快捷方式是可选复选框，已有同名快捷方式保持原样。安装完成只启用“启动程序”按钮，不自动启动后台服务，不更改系统设置。

## 正式静默安装与验收

```powershell
.\CellGemma-Desktop-Setup.exe --self-test --report-json manifest-check.json
.\CellGemma-Desktop-Setup.exe --install --target C:\CellGemma --report install-report.json --no-launch
```

`--self-test` 只校验内置清单，不下载，不声称已验证模型。`--install` 走与 GUI 相同的安装引擎；只使用嵌入清单、系统代理和安装器旁分卷，默认不启动应用、不建快捷方式。`--report` 和 `--report-json` 等价。退出码：`0` 成功，`1` 出错，测试取消为 `2`。报告包含阶段、错误、逐卷校验数、下载/恢复字节数、重试数、完整归档校验状态、解压文件数及最终路径。

正式构建不接受 `--manifest`、`--test-install`、测试下载地址或外部远程清单。`--no-launch` 明示静默模式行为；静默安装即使省略该标记也不自动启动程序。

## 自动化测试

```powershell
python -m unittest discover -s tests -p test_installer_manifest.py -v
```

测试在 `build/installer/tests-<随机值>` 创建明确标记的约 2 MB 合成 ZIP64，分别编译生产参数和 TEST_BUILD 参数 EXE，真实运行 C# 安装引擎与 loopback HTTP 服务器。测试覆盖 SHA/断点/200 回退/错误 Range/连接中断/取消/离线/ZIP slip/符号链接/长路径/重复安装保护/生产内置清单限制。汇总写入 `build/installer/test-summary.json`。这些测试确认安装器行为，**不代表合成 ZIP 包含真实应用或模型**。

测试专用命令（只在 `--test-build` EXE 中存在）：

```powershell
.\Fixture-Setup.exe --test-install --manifest fixture.json --dest C:\FixtureInstall --offline-dir C:\FixtureParts --report-json report.json
.\Fixture-Setup.exe --test-install --manifest fixture.json --dest C:\FixtureInstall --cancel-after-bytes 100000 --report-json cancelled.json
```

测试清单下载 URL 仅接受 `localhost` 或 loopback IP；生产安装路径没有任意远端 endpoint CLI。测试产物只用于本机测试，不进入发行应用包。
