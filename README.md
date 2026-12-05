# CellGemma Desktop

**本地运行的细胞扰动预测工作台，面向 Windows 科研用户。**

CellGemma Desktop 将 Google DeepMind 的 [CellGemma E4B](https://huggingface.co/google/cellgemma-e4b) 两阶段模型带到桌面：导入对照表达，配置扰动，查看重构表达与残差，并保留可追溯的输入、参数和模型版本。原创明暗双主题界面以结果分析为中心，**首次启动默认深色**，并记忆用户手动选择的主题；推理在本机完成。

[GitHub 仓库](https://github.com/jerryyao46-ux/cellgemma-desktop) · [快速开始](#快速开始) · [数据与结果](docs/data-and-results.md) · [验证记录](docs/validation.md) · [构建说明](docs/building.md) · [参与贡献](CONTRIBUTING.md)

![CellGemma Desktop 深色工作台（默认）](docs/images/workspace-dark.png)

<details>
<summary>浅色工作台</summary>

![CellGemma Desktop 浅色工作台](docs/images/workspace-light.png)

</details>

## Windows 成品下载

无需安装 Python 或 Node.js：到 **[GitHub Releases](https://github.com/jerryyao46-ux/cellgemma-desktop/releases/latest)** 下载安装器。

| 下载入口 | 内容 | 使用方式 |
|---|---|---|
| [完整模型版安装器（推荐）](https://github.com/jerryyao46-ux/cellgemma-desktop/releases/download/v1.2.0/CellGemma-Desktop-Setup-Full.exe) | 完整 GUI、隔离运行时、全部官方模型 | 安装器自动下载约19.3GB分卷，核验 SHA256 后安装；模型就绪后可离线推理 |
| [应用版安装器](https://github.com/jerryyao46-ux/cellgemma-desktop/releases/download/v1.2.0/CellGemma-Desktop-Setup-App.exe) | 完整 GUI 和运行时，不带模型 | 约3.8GB，适合已有模型或希望稍后在应用内下载模型的用户 |
| `*.zip.001`、`*.zip.002` 等 | 上述安装包的分卷 | 安装器会自动处理；也可把同一版本的全部卷放在安装器旁进行离线安装 |
| GitHub 自动生成的 `Source code` | 源代码 | 面向开发者，不是可双击运行的 Windows 程序 |

安装器普通用户即可运行，默认安装至用户本地目录，不依赖原开发目录；会先检查目标路径长度、可写权限与空间，不覆盖已有安装或研究数据。完整版本建议预留55GB，应用版预留12GB。下载中断可恢复，损坏或缺少分卷会明确报错。项目未使用商业代码签名证书，Windows 可能显示未知发布者；发布页提供校验信息。

## 工作台能力

- **四类扰动，13 套 decoder。** 药物、遗传、细胞因子与临床处理使用各自的输入模板及数据集表达解码器。
- **真实数据导入。** CSV、TSV、H5AD；对照与处理组观测分别导入，明确记录 counts / log1p 尺度和基因覆盖率。
- **结果分析。** 表达变化、预测与对照散点、mean-global 残差、可搜索基因表；有匹配实测表达时计算误差与相关性。
- **完整追溯。** CSV 导出全部重构基因；JSON 保留 prompt、原始生成文本、参数、revision、截断标记与处理诊断。
- **科研展示。** 明暗主题、结果专注模式与独立 SVG 导图，矢量文件内嵌当前主题色和科学标注，不依赖外部字体或样式表。
- **本地任务管理。** CPU / CUDA 设备选择、模型下载与校验、进度、取消、历史记录和内存释放。
- **独立桌面应用。** PySide6 / QtWebEngine 窗口与 loopback API；模型准备后可离线推理。网络用于用户触发的模型下载和 PubChem 查询。
- **可迁移安装。** 界面与模型按应用位置查找，数据默认保存在可写的便携目录；目录只读时回退 `%LOCALAPPDATA%/CellGemmaDesktop/data`，不丢失随包模型发现。

| 扰动类型 | 数据集 / decoder |
|---|---|
| 药物 | Tahoe、EmeraldBay、SciPlex、L1000 |
| 遗传 | HepG2、Jurkat、K562、RPE1、VCC、Norman |
| 细胞因子 | Parse、Dong |
| 临床处理 | TISCH |

**公开参考对照只有 Tahoe 与 K562，各 100 个 profile。** 其余 11 套 decoder 需要导入与 assay、物种、基因命名及归一化尺度匹配的真实对照；13 套 decoder 并不代表 13 套内置参考细胞。

## 运行要求

| 项目 | 要求与验收情况 |
|---|---|
| 系统 | Windows 10 / 11 x64 |
| 推荐硬件 | NVIDIA GPU 约 24GB VRAM，系统内存至少 64GB；参考验证机器为 RTX 3090 24GB、约 96GB RAM |
| Python | 推荐 Python 3.14 x64；已验证 3.14.4。项目元数据要求 ≥3.12，其他 Python 版本尚未完整验收 |
| 核心依赖 | PyTorch 2.11.0、Transformers 5.26.0、PySide6 6.12.0；其余直接依赖见 [pyproject.toml](pyproject.toml) |
| GPU 运行时 | 推荐 PyTorch CUDA 12.8 wheel 与兼容的 NVIDIA 驱动；使用预编译 wheel 无需单独编译 CUDA |
| 磁盘 | 官方模型资产 50 个文件，共 15,605,677,331 bytes（约 15.6GB）；另为依赖、下载缓存与研究数据预留空间，构建便携包会再复制运行时 |
| CPU | 提供 float32 路径；完整主模型 CPU 推理尚未做完性能验收，优先使用已验证 CUDA 配置 |

## 快速开始

源码仓库包含应用、前端和测试，模型权重、运行时与研究数据单独存放。以下命令在源码根目录的 PowerShell 中执行。

### 1. 创建开发环境

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
```

### 2. 选择 PyTorch 构建

NVIDIA GPU（推荐）：

```powershell
.\.venv\Scripts\python.exe -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cu128
```

CPU：

```powershell
.\.venv\Scripts\python.exe -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu
```

以上两条选择一条，再安装应用依赖并启动：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe main.py
```

`pip install -e` 用于源码开发环境；桌面入口是 `python main.py`。当前 Python 包元数据仅覆盖 Python 模块，前端与桌面资源仍从源码目录加载；独立便携应用按[构建说明](docs/building.md)生成。

### 3. 准备模型并运行

在“模型与环境”下载模型，或使用命令：

```powershell
.\.venv\Scripts\python.exe main.py --download-model --download-source modelscope
# 切换到 Google 的 Hugging Face 官方源：
.\.venv\Scripts\python.exe main.py --download-model --download-source huggingface
```

两种源均按固定 Google revision 的文件摘要校验。默认 ModelScope 镜像支持 HTTP 断点续传；切换来源会复用已验证文件。默认模型目录为 `models/google-cellgemma-e4b/`，也可通过 `--model-dir` 指定已有目录。

选择 Tahoe、公开对照 `0`，输入官方药物示例：

```text
Name: Panobinostat
SMILES: Cc1[nH]c2ccccc2c1CCNCc1ccc(/C=C/C(=O)NO)cc1
Concentration: 0.5 uM
Temperature: 0.7
Max new tokens: 8192
Seed: 42
```

遗传扰动示例使用 K562、对照 `0`、基因 `MYC`。遗传及细胞因子输入由官方知识图谱句子构建。运行完成后查看图表、基因明细及导出元数据。

## 数据与科学解释

CellGemma 先生成相对 mean-global 的有序 `+GENE / -GENE` 残差，再由对应 ExpressionDecoder 重构连续表达。`delta = predicted - control`；`residual = predicted - mean_global`。变化位于所选表达尺度上，并非 log2FC，界面不赋予 p 值或统计显著性。

自有数据按导入基因与 decoder 的交集计算，记录覆盖率，缺失基因不补零。部分基因 panel 会改变重构排名与计数，应结合匹配背景解释。只有提供尺度匹配的真实处理组观测，才能开展预测误差比较。预测用于研究探索，临床处理输出不作为患者诊断或治疗依据。

8192 tokens、temperature 0.7 对应官方推荐设置。**128 tokens 仅适合连通性测试**；任何预算下达到上限而未遇到 EOS 都保留 `truncated` 标记，不能当作完整残差排名。导入格式、pseudobulk、归一化和截断细节见[数据与结果说明](docs/data-and-results.md)。

参考机器的两次真实权重推理覆盖 Tahoe / Panobinostat 与 K562 / MYC。前者达到 8192-token 上限，后者生成 838 tokens 后自然结束。这些记录验证本地执行与导出链路，不是生物学准确率测评；详见[参数、时延与验证边界](docs/validation.md)。

## 本地文件与开发

```text
main.py                    桌面 / headless 入口
cellgemma/                 推理、数据导入、下载校验、HTTP 服务
web/                       本地界面与视觉资源
tests/                     无模型下载的单元与集成测试
scripts/                   便携构建与真实模型验证
docs/                      使用、构建、验证及公开截图
models/google-cellgemma-e4b/  下载后的模型（不进 Git）
data/                      导入、运行记录、日志与界面缓存（不进 Git）
```

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe -m compileall -q main.py cellgemma scripts tests
node --check web/app.js
```

Node.js 只用于开发期 JavaScript 语法检查，桌面运行不依赖 Node.js。Windows CI 执行单元测试、Python 编译和 JavaScript 语法检查，不下载模型、不使用 GPU。参与开发见 [CONTRIBUTING.md](CONTRIBUTING.md)；报告漏洞与处理敏感数据见 [SECURITY.md](SECURITY.md)。

## 致谢

感谢 **[1Cellbio](https://1cellbio.com/)** 分享的 CellGemma Lab 产品演示与应用思路，为本项目探索本地化、可视化的细胞扰动研究工作流提供了启发。

同时感谢 **Google DeepMind** 开放 CellGemma 模型与参考实现，使这一独立 Windows 科研工作台得以构建。

## 来源与许可

应用源码采用 **Apache License 2.0**，作者为 **CellGemma Desktop contributors**。本项目是独立应用，并非 Google、Google DeepMind 或 1cellbio 的官方发布。模型名称用于标识兼容模型。

- [Google CellGemma E4B 模型卡](https://huggingface.co/google/cellgemma-e4b/blob/6212145e0131d3744171739ea5232afc6aaa7c76/README.md)：模型与附属资产按上游 Apache-2.0 声明发布；固定 revision 为 `6212145e0131d3744171739ea5232afc6aaa7c76`。
- [Google CellGemma Perturbation Studio](https://huggingface.co/spaces/google/cellgemma/tree/main)：Apache-2.0 公开参考实现；本项目保留 Google 归属并说明适配范围。
- ModelScope 镜像 revision 为 `fe239565a388df5429ed8a565252c8c52ba31479`；提交编号与 Google 不同，文件内容通过摘要匹配与下载后校验。
- 完整应用许可见 [LICENSE](LICENSE)，归属与适配说明见 [NOTICE](NOTICE)，运行时组件说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

源码发布清单与排除项见[开源发布检查表](docs/open-source-checklist.md)。
