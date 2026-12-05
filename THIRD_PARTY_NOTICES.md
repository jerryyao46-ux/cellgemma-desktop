# Third-party notices / 第三方组件说明

## Google CellGemma

本应用使用 Google DeepMind 发布的 `google/cellgemma-e4b` 模型、tokenizer、参考 controls、知识图谱句子、mean-global 校准文件及 13 套 ExpressionDecoder 权重。

- 模型版本：`6212145e0131d3744171739ea5232afc6aaa7c76`
- 来源：https://huggingface.co/google/cellgemma-e4b
- 许可：Apache License 2.0（以该模型仓库发布声明为准）
- 模型卡：https://huggingface.co/google/cellgemma-e4b/blob/6212145e0131d3744171739ea5232afc6aaa7c76/README.md
- 参考实现：https://huggingface.co/spaces/google/cellgemma/tree/main

`cellgemma/engine.py` 中的输入 preamble、Gemma turn 格式、ExpressionDecoder 架构/前向计算、mean-global 构建、12维解码特征，依据上述公开参考代码实现与适配。相较参考实现，本应用增加 Windows 设备选择、任务取消、输入验证、重复基因处理、完整结果追溯、自定义对照交集和观测比较；不使用演示 Space 中短输出列表长度的 550 下限启发式。所有修改保持在本项目源码中可查阅。

本软件名称中的 CellGemma 用于识别兼容模型。该程序为社区独立实现，不表示 Google 或 DeepMind 对本项目的发布、认证或背书。应用界面、品牌图形与工作流布局独立设计，不包含其他桌面应用的私有源码或图形资产。

## Bundled runtime / 便携运行时

发行包内置 CPython、PySide6/QtWebEngine、PyTorch、Transformers、Hugging Face Hub、safetensors、tokenizers、NumPy、SciPy、pandas、AnnData、h5py 等依赖。准确版本、文件来源和构建信息见发行包附带的运行时 manifest 与 requirements 清单。

第三方 wheel 的 `.dist-info` 及其 `licenses`、`LICENSE`、`COPYING`、`NOTICE` 文件随运行时保留，位于 `runtime/Lib/site-packages` 或运行时实际使用的包目录。CPython 的许可随 runtime 保留。Qt / PySide6 使用其开源发行许可；QtWebEngine 包含 Chromium 及其第三方许可声明。用户可以检查、替换兼容的第三方运行时组件，应用源码没有限制其调试和重链接。

发行目录将 PySide6 wheel 随附的 Microsoft C++ 可再发行 DLL 放到包内解释器旁，保障 Torch 在 Qt 之前导入时能使用应用本地运行库。CPython 自带的 vcruntime 仍保留；各文件来源及 SHA256 记录在 dependency-manifest.json 的 app_local_msvc 项中，不从开发机 System32 抽取 DLL。

模型文件通过固定 revision 下载并校验 SHA256（LFS对象）或 Git blob SHA1（小文件）。验证清单在 `models/google-cellgemma-e4b/manifest.json`。研究者数据、输入表格和本地运行结果不上传至本项目开发者。

## Public chemical lookup / PubChem

仅当用户点击查询时，程序向 NCBI PubChem PUG REST 发出化合物名称或 CID 请求，获取名称与 SMILES。该服务依赖网络和第三方服务可用性。没有用户主动操作时，不会自动查询或传送研究表达矩阵。

https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest
