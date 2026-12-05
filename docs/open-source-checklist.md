# 开源发布检查表

## 源码许可

应用选择 Apache License 2.0；归属为 **CellGemma Desktop contributors**。根目录 [LICENSE](../LICENSE) 保留完整许可证正文，[NOTICE](../NOTICE) 保留 Google CellGemma 模型与参考实现归属及适配说明。第三方运行时各自的许可证独立保留，见 [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md)。

模型与参考实现的 Apache-2.0 依据分别来自 [Google 模型卡](https://huggingface.co/google/cellgemma-e4b/blob/6212145e0131d3744171739ea5232afc6aaa7c76/README.md) 与 [Google Space 声明](https://huggingface.co/spaces/google/cellgemma/blob/main/README.md)。应用名用于标识模型兼容性，不表示 Google、Google DeepMind 或 1cellbio 发布或背书。

个人视觉模板只作为审美灵感；没有明确许可证据的模板源文件、图标、字体、样式包及原始截图不进入开源包。公开截图由本项目实际界面与公开示例生成，检查窗口、文件选择器及系统区域是否泄露个人信息。

## 可包含在源码仓库 / 源码 ZIP 的内容

| 内容 | 审核条件 |
|---|---|
| `main.py`、`cellgemma/`、`web/` | 应用源码和自有前端资源；Google 适配归属保留 |
| `tests/` | 小型、明确标注的合成 fixture；无真实私有数据和模型权重 |
| `scripts/` | 可复现构建、模型验证脚本；检查本机硬编码、绝对路径与临时凭证 |
| `tools/qa/*.mjs`、其 `package.json` 与锁文件 | 可复跑的界面测试脚本；不含连接令牌、浏览器下载或生成输出 |
| `pyproject.toml`、`requirements-portable-lock.txt` | 依赖与版本一致；不包含本机 file URL 或私人包源 |
| `README.md`、`CONTRIBUTING.md`、`SECURITY.md`、`CHANGELOG.md` | 面向公开用户，不指向虚构仓库或不存在的正式 release |
| `LICENSE`、`NOTICE`、`THIRD_PARTY_NOTICES.md`、`licenses/` | 许可正文和第三方归属完整 |
| `.gitignore`、`.github/` | 源码忽略规则与不含秘密的 CI / issue 模板 |
| `docs/` | 公开使用、构建、验证说明；经审查的原创应用截图 |

## 从源码发布中排除的内容

| 内容 | 处理方式 |
|---|---|
| `models/`、`weights/`、checkpoints、safetensors | 独立下载；不要把 50 个模型资产的 15.6GB 内容塞入 Git |
| `runtime/`、`.venv/`、wheel 缓存、二进制依赖 | 由锁文件重建；便携运行时作为另一类产物审核 |
| `data/`、imports、runs、logs、cache、浏览器 profile | 包含研究数据、prompt、记录与本机状态，排除 |
| `qa/`、`validation/`、`tools/qa/` 中生成的连接文件与输出、原始截图 | 保留在本地；只公开已审阅的重跑脚本和 `docs/validation.md` |
| `build/`、`dist/`、`release/`、`deliverables/`、压缩包 | 不嵌套进源码包 |
| `WORKLOG.md`、原始 `VALIDATION.md`、研究笔记、参考素材目录 | 内部工作材料不随源码发布 |
| `.env`、密钥、token、会话文件、账户名、完整本机路径 | 移除或用明确占位符替换；还需检查截图和 Git 历史 |
| 无再分发许可证据的视觉模板及原始资源 | 排除模板源文件；保留独立实现 |

## 发布前核对

1. 在新的暂存目录按上述允许清单组装源码，逐项查看文件名、大小及文本内容。`.gitignore` 不是 ZIP 过滤器；直接压缩工作目录会带入被忽略的文件。
2. 若使用 Git，检查 `git status --short`、`git ls-files` 和 `git diff --check`；对已跟踪的大文件、数据和凭证另外处理历史，忽略规则不会清除它们。
3. 检查用户名、绝对路径、token、私有 URL、旧截图叙事与不存在的 release 链接。验证 README 的明暗截图均存在，并显示当前版本的真实界面。
4. 运行单元测试、Python 编译和 `node --check web/app.js`；源码 CI 不代表 GPU 或全模型验收，完整模型验证另列条件与结果。
5. 检查版本号、CHANGELOG 状态和应用标识一致，核对许可证，生成最终源码 ZIP 的 SHA256；发布者完成上述审核后再自行创建仓库、commit、push 或 release。

此清单不自动发布、不创建远端仓库，也不代替便携运行时和模型附带包的独立许可与文件审查。
