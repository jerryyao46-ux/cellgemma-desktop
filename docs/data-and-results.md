# 数据与结果解释

## 输入表达

CSV / TSV 首列为 `gene`、`gene_symbol` 等基因名称列，后续为一列 `expression` 或多个细胞表达列。使用 HGNC gene symbol；只有 Ensembl ID 时，先完成对应物种与版本的映射。

```csv
gene,cell_1,cell_2
TP53,10,12
MYC,8,9
ACTB,100,95
```

这三行仅说明格式。用于预测的对照应尽量覆盖所选 assay 的完整表达空间。H5AD 采用 cells × genes，优先读取 `var['gene_symbols']`，否则读取 `var_names`。

| 输入尺度 | 处理方式 |
|---|---|
| `counts` | 跨细胞求平均，按可用注释保留 protein-coding 基因，按用户指定 `target_sum` 归一化后 `log1p`；重复基因合并计数 |
| `log1p` | 不再次归一化，跨细胞求 log-space mean；重复基因取均值并保留警告 |

H5AD 的 counts 来源优先为 `layers['counts']`，其次 `raw.X`，最后 `X`。`raw.X` 的名称并不保证它保存原始 counts，输入尺度由数据提供者确认。无 protein-coding 注释时不推断该集合，而是保留基因并给出提示。

`target_sum=10000` 是可调整参数，不代表所有官方 decoder 的统一标定。官方参考对照已经归一化；对其求均值是 **log-space mean**，并非从原始 counts 重建 pseudobulk，而且可能混合不同生物学背景。

单文件 API 上限为 2GiB；稠密矩阵上限为 5,000 万元素。H5AD 使用 backed / 分块读取，辅助层内存预算为 128MiB。处理前先筛选合适的对照细胞和必要层，减少与目标问题无关的内容。

## 对照覆盖与 partial panel

官方公开 Tahoe、K562 各 100 个参考 profile。其他 11 套 decoder 使用自有对照，需匹配 assay、物种、基因命名和表达尺度。

自定义表达按输入与 decoder 标定基因的交集运行，记录输入基因数、使用基因数、decoder 基因数、排除数及覆盖率。缺失基因不补零。部分 panel 会改变进入两阶段流程的基因集合、残差排名与正负列表长度，可能偏离 decoder 的训练标定背景；覆盖率和过滤诊断与结果一起保存。

## 两阶段结果

Stage 1 生成相对数据集 mean-global 的有序残差基因；Stage 2 使用各数据集 ExpressionDecoder 重构连续表达。

```text
mean_global = max(0, control + dataset_mean_delta)
delta       = predicted - control
residual    = predicted - mean_global
```

`+GENE / -GENE` 描述相对 **mean-global** 的方向，和相对未处理对照的 `delta` 含义不同。未出现在生成列表中的基因保留 mean-global 重构基线，不表示模型单独确认该基因没有变化。重复 signed gene 以首次出现为准，并记录诊断。

表达差在相应归一化 log1p 尺度上计算，不等同于 log2FC。导出不生成 p 值、显著性标签或伪造实测数据。临床处理的模型输出用于研究探索，不用于患者诊断或治疗选择。

## 生成预算与截断

官方推荐设置为最多 8192 个新 tokens、temperature 0.7。128-token 等短运行适合验证加载、推理、图表和导出连通；它们不具备完整排名的评估含义。

达到请求上限且未遇到 EOS 时，结果保留 `truncated=true` 和警告。8192-token 运行也可能截断。token 数影响正负列表及 decoder 输入，分析时需同时报告预算、实际生成数、EOS 与截断状态，而非仅报告结果表行数。

## 实测比较与追溯

对照和真实处理组观测分别导入。已知尺度冲突时停用误差与相关性；尺度未知时标记未验证。未提供观测时仅展示模型预测与对照，不添加模拟 observed 列。

CSV 导出全部重构基因行。JSON 还保存 prompt、原始生成文本、模型 revision、decoder、对照来源、尺度、覆盖率、参数、设备、dtype、时间、截断和解析警告。研究复核时把这些字段与实验设计一并保存；公开分享前检查输入、路径和研究内容。
