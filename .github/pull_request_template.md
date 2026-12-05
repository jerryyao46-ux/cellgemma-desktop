## 变更

说明用户可见行为与关联问题。

## 验证

填写实际运行的命令、结果及未覆盖条件。UI 改动附当前明暗主题截图和窗口尺寸；算法改动附数值依据与测试。

- [ ] `python -m pytest tests -q`
- [ ] `python -m compileall -q main.py cellgemma scripts tests`
- [ ] `node --check web/app.js`
- [ ] UI 与科学算法改动分离，或清楚说明二者关联。
- [ ] mock / fixture / 短 token 连通性测试未表述为真实模型或生物学评价。
- [ ] 不含模型、运行时、真实研究数据、日志、token、本机路径及未获许可资源。
- [ ] 更新相关文档和 CHANGELOG，保留第三方归属。
