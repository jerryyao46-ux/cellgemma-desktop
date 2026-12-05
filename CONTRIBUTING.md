# 参与贡献

欢迎改进桌面交互、数据验证、测试与文档。应用源码使用 Apache-2.0；提交贡献时保留既有归属，第三方代码或资源附来源及许可。作者统一使用 CellGemma Desktop contributors，提交记录保留贡献者自行提供的身份。

## 环境与目录

推荐 Python 3.14 x64、Windows 10 / 11 x64。按 [README](README.md#快速开始) 创建 `.venv`、选择 CPU 或 CUDA PyTorch，再安装 `.[dev]`。运行入口为 `python main.py`，纯前端开发仍通过本地应用加载页面。开发用 Node.js 24 LTS 执行语法检查。

| 目录 / 文件 | 职责 |
|---|---|
| `main.py` | Qt 窗口、启动参数与本地服务生命周期 |
| `cellgemma/engine.py` | 模型模板、设备选择、两阶段数学与预测追溯 |
| `cellgemma/data_io.py` | 表达矩阵、尺度、聚合与基因校验 |
| `cellgemma/downloads.py` | 固定版本资产、下载与摘要校验 |
| `cellgemma/server.py` | 本地 API、会话检查、任务与持久化 |
| `web/` | 界面、主题、交互及图表 |
| `tests/` | 无需模型权重的单元 / HTTP 集成测试 |
| `scripts/` | 便携构建、运行时自检与真实模型验证 |
| `docs/` | 使用、科学解释、构建及公开截图 |

## 改动原则

- **UI 与科学计算分离。** 颜色、间距、布局、标签及交互改动保持推理参数、表达定义、基因选择和导出语义不变。算法改动单独提交，附公式、上游依据与数值测试。
- **测试数据身份清楚。** 小型合成 fixture 可以验证解析、数学与协议；mock、tiny model 和随机 tensor 不作为真实 CellGemma 结果、性能或准确率证据。
- **短生成仅验证链路。** 128-token 运行只说明加载与执行连通。完整评估记录实际 token 数、预算、EOS、截断、设备、dtype、revision、随机种子、输入尺度和覆盖率。
- **保持生物学边界。** 部分 panel 不补造缺失表达；正负残差以 mean-global 为参考；观测比较要求真实且尺度匹配的数据；保持截断、诊断与警告可见。
- **保持本地数据边界。** 不加入遥测、研究数据上传或隐式联网；新增外部请求说明触发条件与发送字段。
- **素材可追溯。** 个人视觉模板可作为灵感；没有明确再分发许可的模板源文件、图标、字体和截图不进入仓库或发行包。

## 本地检查

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe -m compileall -q main.py cellgemma scripts tests
node --check web/app.js
```

测试默认使用临时小型 fixture，不下载 15.6GB 模型，不依赖 GPU。CI 使用 CPU PyTorch，执行相同基础检查；全模型、GPU、原生窗口及真实数据验证独立记录，见[验证说明](docs/validation.md)。

需要调试 API 时：

```powershell
.\.venv\Scripts\python.exe main.py --headless --port-file qa/server.json
```

该文件包含本次进程的会话令牌；仅在本机使用，退出后移除，勿提交或附到 issue。`qa/`、`data/` 和模型目录已加入忽略规则。

## Pull request 与问题报告

1. 说明改变的用户行为、关联问题与测试命令；纯 UI 改动附明暗主题截图及窗口尺寸，截图采用公开示例并清除个人路径。
2. 算法或依赖升级说明上游 revision、数值差异及验收范围；不在视觉改动中悄然调整默认生成预算、温度或数据归一化。
3. 提交前检查 diff 与文件列表，移除真实研究数据、患者信息、访问令牌、日志、模型、运行时、构建目录和个人工作笔记。
4. 文档中的发布链接、版本号与验证数字须有实际依据；在 [CHANGELOG](CHANGELOG.md) 的未发布节记录用户可见变化。

问题报告优先提供版本、Python / Windows / GPU 信息、预期与实际行为，以及最小合成重现。真实表达矩阵、患者元数据和会话令牌不进入公开 issue；敏感漏洞按 [SECURITY](SECURITY.md) 提交。

## 提交前发布审查

`.gitignore` 只影响未跟踪文件，不会清除已有 Git 历史。已有仓库在合并或公开前还需检查已跟踪内容及历史。请使用[开源发布检查表](docs/open-source-checklist.md)区分源码、模型、运行时和私人研究材料。
