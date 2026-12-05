# 公开验证摘要

## 基线与证据来源

本页汇总 **2026-12-05、1.0.0 基线** 的真实 Windows 验证。后续界面重设计沿用推理实现，但其视觉、布局和交互由新版本单独回归验收，不把基线 UI 记录充作新版截图验收。

参考环境为 Windows x64、NVIDIA GeForce RTX 3090（24,576MiB）、约 96GB 物理内存（系统可见 93.7GiB）；Python 3.14.4、PyTorch 2.11.0+cu128、Transformers 5.26.0、PySide6 6.12.0、safetensors 0.8.0。测试由便携 EXE 启动包内隔离 Python，真实权重推理设置 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`，使用本地资产及 `trust_remote_code=False`。这是离线模式验证，不等于整机物理断网实验。

摘要来自原始真实模型验证报告和当次基线验收记录。原始报告含本机绝对路径，因此不随公开源码分发；原始报告 SHA256 为：

```text
9a38d74e460b4baadcfaed490828ee49fd5e693cda3d7af9a6fbab8492a2026e
```

该摘要用于标识报告来源，不作为已提供原始报告的声明。随源码提供的 [真实模型验证脚本](../scripts/validate_real_model.py)可在同配置与公开输入下重新生成记录；生成时延随硬件、软件环境和模型输出变化。

## 资产与 decoder

模型为 [google/cellgemma-e4b](https://huggingface.co/google/cellgemma-e4b)，固定 revision `6212145e0131d3744171739ea5232afc6aaa7c76`。完整 50 个文件合计 **15,605,677,331 bytes**，LFS 文件以 SHA256、其余小文件以 Git blob SHA1 校验。ModelScope 固定镜像 revision `fe239565a388df5429ed8a565252c8c52ba31479` 的 19 个 LFS 资产预先核对大小与 SHA256，下载后再次验证。

| 主权重分片 | 字节数 | SHA256 |
|---|---:|---|
| 00001 | 4,953,075,430 | `d32c67754e1bf17fe98d5905fe069f31e4d713dd22851bb8e45ee54ff8bbe5b9` |
| 00002 | 6,069,289,112 | `1169c1e380b2058920ef491f7d2ce07349d29ff0d7e8b7d628b65a287eeed088` |
| 00003 | 4,438,775,486 | `8ca25d2f8050af10a6837ff7b281f2e7a890b800f39284ec2c50687eeb5bae37` |

13 套真实 ExpressionDecoder 均 strict 加载成功；与 Google 公开 Space 原始类用同一数值 probe 比较，最大绝对差均为 0.0。这是实现一致性检查，不是生物学准确率指标。

## 两次真实端到端运行

两例均使用 CUDA / BF16、公开参考对照 index 0、temperature 0.7、seed 42、max_new_tokens 8192。`top_k=64`、`top_p=0.95` 继承模型 generation config；Panobinostat 的 SMILES 与 0.5uM 浓度见 [README](../README.md#3-准备模型并运行)。

| 指标 | Tahoe / Panobinostat | K562 / MYC |
|---|---:|---:|
| 重构表达行数 | 19,720 | 18,238 |
| 输入 prompt tokens | 4,128 | 4,484 |
| 实际生成 tokens | 8,192 | 838 |
| 纯生成时间 | 556.05 秒 | 55.50 秒 |
| 生成速度 | 14.73 tokens/s | 15.10 tokens/s |
| Torch 峰值分配显存 | 16,164,434,944 bytes | 16,225,407,488 bytes |
| 自然 EOS 结束 | 否 | 是 |
| `truncated` | **true** | false |
| 有序正 / 负残差基因 | 1,894 / 1,624 | 207 / 208 |

Tahoe 到达 8192-token 预算，其结果覆盖完整重构行，但 Stage 1 排名是截断的；行数完整不表示残差枚举完整。K562 有 1 个不在表达空间内的 signed gene 被过滤。重复 signed genes 按首次出现去重。

逐行检查确认表达值有限、预测非负，并在 5e-6 容限内满足 `delta=predicted-control`、`residual=predicted-mean_global`。CSV 含表头分别为 19,721 和 18,239 行。未提供真实处理组观测，因此没有 observed 列或准确率结论。另一次真实任务主动取消后状态为 `cancelled`，无成功结果 ID。

原始 Tahoe 报告的截断警告含较宽的旧措辞，基线源码随后细化为区分短预算与 8192 预算；原始数值、生成文本和截断 flags 保持不变。

## 软件验证与范围

基线记录包括 124 项 Python 单元 / 集成测试、14 项浏览器界面检查、12 项真实结果界面检查，以及便携 EXE 原生启动与正常退出。单元测试 fixture 与 tiny Gemma4 运行时兼容检查单独标识，不作为完整模型输出。源码回归测试数量会随版本变化，以当次测试日志为准。

参考环境还验证了受污染的 `PYTHONPATH` / `PYTHONHOME` / `VIRTUAL_ENV` 不影响隔离运行时、QtWebEngine 资源完整、默认发现包内模型，以及 PubChem 的 Panobinostat / CID 6918837 查询。

完整 FP32 CPU 主模型推理、其他 GPU 型号及其他 Python 版本尚未完整验收。其他 11 套 decoder 完成权重与数值一致性检查，但因没有匹配公开对照，不记为生物学端到端预测验证。当前证据支持本地执行与数值链路，不估计外部数据集的生物学预测准确率。

## 1.1.0 视觉与开源回归

同日对原创界面重设计执行了独立验证：**127 项 Python 测试通过，19 项真实浏览器设计检查通过**。新增检查覆盖浅深主题持久化、首屏图表实际宽度、最近真实结果入口、专注模式与 Escape 退出、SVG 独立配色导出、表格时禁用图形导出，以及 1100 / 1440 / 1920 像素窗口无横向溢出。DOM 无重复 ID，全部既有输入和科学标记保持有效。新版原生 EXE 已验证默认发现包内完整模型并正常退出；另通过界面点击“填入官方示例 → 运行”，自动加载 CUDA 后真实生成 128 tokens，约 9.26 秒返回 18,238 行 K562 重构表达，保留截断标记。该短预算试验只验证新版交互与计算链路，不是新增生物学评估。

公开截图使用基线已完成的 K562 / MYC 真实结果，不是模拟绘图。设计重构没有修改模型或解码数学。抽样检查的主要标题、正文、操作按钮与导航文字达到至少 4.5:1 的文本对比；此项是抽样工程检查，不是全界面无障碍认证。

新版本源代码采用允许清单打包，自动排除模型、便携运行时、日志、研究数据、本地连接令牌与原始验收报告，并扫描个人绝对路径。后续 GitHub Windows 源码CI已实际运行通过；源码CI与成品下载安装验收分别记录，不混淆两种证据。

## 1.1.1 默认深色回归

首次启动与无有效偏好时默认深色，用户显式保存的浅色或深色设置继续保留。6 项独立主题启动测试覆盖空值、无效值、有效偏好和存储不可用；20 项真实浏览器设计检查及127项 Python测试通过。项目首页使用真实深色工作台截图，模型与解码算法未因主题默认值调整而改变。

## 1.2.0 成品可移植性与安装验收

本地回归 **178项测试通过，另4个subtests通过**，含31项路径/启动错误场景，以及15项实际C#安装器/HTTP/Zip64集成测试。路径测试不修改系统权限；对只读路径的回退采用受控失败模拟，不把它描述为所有Windows ACL组合的实机验证。

最终完整ZIP已在与开发目录不同、含中文和空格的位置独立解压，未使用软链接。清除开发工具PATH、污染PYTHONHOME/PYTHONPATH后，包内Python仍可导入Torch、Transformers、Qt、H5AD；实际加载的msvcp140/vcruntime140/vcruntime140_1均来自应用runtime目录。原生GUI正常退出，13个decoder目录、200个公开参考profile、完整15.6GB模型被正确发现，干净安装历史为0条。

同一完整ZIP再通过**生产Full安装器**从11个旁置分卷离线安装：141.27秒，11/11卷和完整ZIP SHA256通过，解压29,574个文件，下载字节为0，无覆盖既有安装、无残留暂存目录。安装器产物继续通过隔离运行时与原生GUI检查；从新安装位置运行真实128-token K562/MYC短预算预测，得到18,238行，生成10.42秒、含加载总计约34.26秒，明确保留truncated=true。这只证明安装到推理链路连通，不是生物学准确率测试。

[GitHub全新Windows源码CI](https://github.com/jerryyao46-ux/cellgemma-desktop/actions/runs/47499986328)已成功，覆盖依赖安装、安装器测试、Python编译和JS语法。

**[公开Release的全新Windows机器验收也已通过](https://github.com/jerryyao46-ux/cellgemma-desktop/actions/runs/47502996039)**：无认证下载正式App安装器，检查发布SHA256，下载实际3.83GB分卷并安装，然后用包内Python执行CPU tiny fixture、MSVC DLL来源检查、原生GUI、CSV/H5AD导入与正常退出。应用实际安装在 `D:\a\CGApp\CellGemma Desktop`，而非开发者路径；没有安装项目开发依赖。首次运行中应用已通过全部行为断言，验收脚本在英文Windows的CP1252控制台打印中文报告时退出；修正测试输出编码后整条工作流通过，已发布安装器与所有大包字节未改变。该异机验收不含GPU或完整模型生物学评估。

## 复现方式

先完成模型下载，再在两个终端分别运行：

```powershell
# 终端一：启动本地 API；qa/server.json 只在本机保留
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
.\.venv\Scripts\python.exe main.py --headless --port-file qa/server.json
```

```powershell
# 终端二：真实 CUDA 测试；需要完整模型和足够资源
.\.venv\Scripts\python.exe scripts/validate_real_model.py --connection qa/server.json --output qa/real-model
```

该脚本运行两例 8192-token 预算预测和取消测试，耗时为分钟级，输出含本地路径及研究参数。`qa/` 保持本地；公开前脱敏，并清楚区分基线复现、算法变更验证和生物学评价。
