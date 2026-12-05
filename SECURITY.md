# Security

## 运行边界

CellGemma Desktop 是本地单用户应用。HTTP 服务绑定 `127.0.0.1` 的随机端口，每次启动生成新的会话令牌；API 检查 `Host`、`Origin`（存在时）及 `X-Session-Token`。桌面页面由本地 QtWebEngine 加载，响应设置内容安全策略，推理不依赖远程模型 API。

该边界用于桌面进程间通信，不是互联网或多人服务的认证方案。不要把端口暴露到局域网或公网，也不要把会话令牌、含 token 的 URL、headless 输出或 `--port-file` 内容分享出去。同一系统账户下的其他程序仍可能读取本地文件与进程信息。

## 模型、文件与网络

- 官方资产来自固定 revision，下载后按 LFS SHA256 或 Git blob SHA1 校验。主模型与 decoder 权重使用 safetensors，Transformers 以 `local_files_only=True` 和 `trust_remote_code=False` 加载；保留已校验的模型目录，不混入不明权重或代码。
- 数据导入支持 CSV / TSV / H5AD，并检查格式、数值、大小及部分内存预算。导入器依赖 HDF5 等原生库，仅处理来源明确的数据；巨型矩阵先在独立流程中筛选。
- 导入表达、预测、prompt、日志及窗口缓存保存在本地 `data/`。这些文件没有应用级静态加密；使用操作系统账户权限与磁盘加密管理敏感研究资料。
- 模型下载会连接 Hugging Face 或 ModelScope；PubChem 查询仅在用户操作时发送化合物名称或 CID。外部网站链接在系统浏览器打开。
- 更新依赖时保留许可证与版本清单，复测本地请求校验、模型加载与文件导入，不以禁用检查解决兼容性问题。

## 报告漏洞

维护范围为当前源码和最近完成验收的版本；当前版本进度见 [CHANGELOG](CHANGELOG.md)。

如果仓库的 **Security → Advisories → Report a vulnerability** 已启用，请使用该私密入口，附最小合成重现、受影响版本与影响描述。如果该入口尚未启用，先提交不含利用细节的 issue，请维护者建立私密沟通渠道，再传递细节。项目目前没有公布专用安全邮箱或响应时限。

公开 issue、讨论、截图及附件中请排除患者资料、真实研究矩阵、私有化合物、API 凭证、会话 token、账户名和本机完整路径。日志先检查并脱敏；用最小合成输入重现解析问题。模型质量或研究结论问题可走普通 issue，但同样保留数据隐私。
