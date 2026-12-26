# SUBMISSION：可复跑科研多步骤数据分析 Skill（reproducible-multistep-scientific-analysis）

## 好任务

科研人员交给 Agent 的往往不是干净的编程题，而是一批原始表格、一个 SQLite 库与一句模糊需求：先核对字段和缺失码，清洗重复与异常，比较几组之间有没有差异，出图，最后给一份能放进组会材料的说明。真实链条包含**导入与字段对齐 → 保守清洗 → 统计与假设校验 → 图表选型 → 报告数字回填**，每一步都依赖上一步产物；任一口径走偏，后面的数字和图形整体失真。

基础 Agent 在这条链上的典型失败是：不读字典就写通用脚本、用均值填补 `-999`、把真 `0` 当缺失、不做正态性/方差齐性校验就报 ANOVA p 值、不做多重比较校正、静默删掉异常值或重复行、报告数字与清洗表对不上、SQL 失败后无记录、产物没有可复算证据。因此真正值得做的不是「再写一个统计脚本」，而是把整条链做成**有规则优先级、有行数守恒账目、有前提校验、有单一数字源、有独立核验、有诚实状态**的可复跑 Skill。

本题固定 3 个科研案例（带出处的 UCI Concrete 1030 行、Iris 150 行 bezdek 变体、Wine 178 行快照及真实 SQLite 数据库），题面已声明「实际效果 40 / 使用增益 25 / 创新增益 15 / 可靠体验 10 / 生态贡献 10 + GitHub 5」，并要求提交 Skill 本体与必要资源，**不得用预制答案代替实际运行**。本作品完全按此设计：只交付通用协议与确定性脚本，所有数值在评测运行时由 `/input` 实际数据计算得出。

## 好作品

Skill 位于提交包根目录 `SKILL.md`（合法 YAML frontmatter），配套 5 份 `references/*.md`、`assets/policy.json`、`assets/demo/` 合成示例、`examples/minimal-example.md` 与 11 个 `scripts/*.py`；全部 UTF-8 文本、无二进制、无符号链接、无凭证，共 26 个文件约 190 KB。

**怎么用**：平台将 Skill 安装于 `/skills/weekly-skill` 后，Agent 在正式案例上只需一条命令：

```bash
python /skills/weekly-skill/scripts/run.py auto \
  --input /input --work /app/work --out /app/output
```

`auto` 按「先落盘诚实 `result.json` 骨架 → 增量完善 → 独立核验 → 契约回填」执行六段：

1. **输入盘点与字段对齐**（`ingest.py`）：枚举 `/input` 全部文件与原字节 SHA-256 快照；BOM 优先 + 候选评分探测编码与分隔符；CSV/TSV/XLSX/JSON/SQLite 只读读入；规范列名并保留映射；从 `case.json`、`task.md`（含内联/代码块 SQL 与分组/目标列提示）和数据字典推导带 `basis` 的 `rules.json`；识别字段角色、单位与主键。
2. **保守清洗与账目**（`clean.py`）：数值等价哨兵识别（`-999` / `-999.000` 均生效）、真 `0` 引擎级保护；缺失分型只标不填补；完全重复行按规范化主键或整行删除，键同值异全部保留并写 `conflicts.csv`；异常默认 `flag`（显式 QC 界 + Tukey 1.5×IQR + MAD 3.5），无授权自动拒绝 `drop`/`winsorize`；逐格 `change_log.csv`、`issues.csv`、`cleaning_ledger.json` 与 `distribution_impact.json` 保证 `rows_raw = rows_clean + rows_removed`。
3. **统计与假设校验**（`analyze.py`）：唯一数字源 `metrics.json`；总体与分组描述统计（ddof=1、R-7 分位数）；正态性（Shapiro-Wilk，无 scipy 时 D'Agostino K²）、Brown-Forsythe 方差齐性、样本量与独立性边界说明；按前提选择 Welch t / Mann-Whitney U、单因素 ANOVA / Kruskal-Wallis，**并行计算参数/非参数双路线写入 `sensitivity` 并报告结论是否一致**，小样本与路线分歧自动记入 `uncertainty`；事后 Tukey HSD 或两两检验 + Holm 校正，并输出效应量；Pearson/Spearman 相关与完全样本 OLS 回归（含分类哑变量；列共线奇异矩阵明确拒绝，不产生 inf/NaN）；SQLite 逐字 SQL、结果行与失败原因留证。核心分布函数（不完全 beta / gamma）纯标准库实现并与 scipy 等价，无 scipy 也能算出真实 p 值。
4. **图表选型与同源**（`visualize.py`）：按数据形态与结论意图自动选择分组箱线/均值±SD、散点+趋势线或直方图，1–3 张图优先合成，matplotlib 不可用时输出确定性纯 SVG；`figure_spec.json` 记录坐标轴、聚合层级、误差定义与 `bound_metric_keys`，回指 `metrics.json`。
5. **报告回填**（`report.py`）：`report.md` 由 `metrics.json` 自动回填，内嵌 `<<<REPORT_METRICS_JSON>>>` 机器可读指标块与 `report_metrics.json` 同源，涵盖字典、规则、行数守恒、统计前提与方法依据、异常/重复/质量问题明细、SQL 逐条结果、图表、局限与复跑命令；另生成 `answer.md` 逐条摘要答复。
6. **独立核验与契约**（`verify.py` + `contract.py`）：从原始快照与清洗表重算均值/标准差/中位数/样本量与报告一致，检查快照哈希、行数守恒、真 0 保护、图表绑定、SQL 日志、严格 JSON 无 NaN、契约字段覆盖；支持 `output_contract` 的 dict/list/JSON Schema 形式，按精确别名 + 标量指标 + 描述语义 + 产物名匹配映射真实值或真实路径；如契约或 `task.md` 指定具体文件名（如 `cleaned_data.csv`、`report.md`），复制真实产物并在 `artifact_aliases.json` 登记来源；无法确定的字段填 `null` + `null_reasons` 并强制降 `partial`，绝不臆造。

**输入输出与适用条件**：输入 `/input` 中的 `case.json`、`task.md`、数据字典、CSV/TSV/XLSX/JSON 与 SQLite 库；输出落 `/app/output`。适用：结构化科研表格与 SQLite 的多步骤分析。**不适用**：原始仪器信号再分析、实验设计、未授权的整体数据改写、数据库运维、论文润色、隐藏白板或官方分数复现。

**异常处理**：覆盖空表/全列缺失、编码乱码、分隔符不明、列缺失、类型不符、除零、零方差、共线回归矩阵、单样本/小样本检验、主键冲突、异常决策未授权、SQL 语法/表缺失、渲染器缺失、报告篡改与契约未知字段；连续两次同策略失败即停止重试。

## 好效果

**本地可核验证据（合成数据，非官方平台分数）**：

- `python scripts/selftest.py --demo` —— **6/6 端到端与负例自测通过**：纯标准库分布函数精度（t/F/χ²/normal 临界 p 值误差 <1e-5、OLS 与共线守卫）、合成示例 10/10 核验、Concrete 风格列表契约与回归、非参数路线、显式文件名契约别名、坏 SQL + 未知契约字段降 `partial` + 报告篡改检出。
- 1030 行 × 9 数值列规模压测：1.5 秒完成全流程，`status=success`，9/9 核验通过，输出目录约 443 KB（避免评测证据汇总超限）。
- `python scripts/baseline_compare.py` —— 同一合成 13 行案例上「朴素基线（均值填补 `-999` + 无账目/无假设校验/无 SQL/无报告对账）」与本 Skill 的公平对照，详见 `benchmark_synthetic.json`：

| 指标 | 朴素基线 | 本 Skill |
|---|---|---|
| 违规均值填补单元格 | 1 | 0（`-999` 仅标缺失、保留原行） |
| 缺失语义分型数 | 0 | 2（`-999` 数值等价哨兵 / 空串） |
| 行数守恒账目 | 否 | 是（13 = 12 + 1 重复行） |
| 异常标记单元格 | 0 | 2（IQR/MAD 诊断，只标不删） |
| 正态性/方差齐性/样本量校验 | 0 | 4 |
| SQL 查询执行并留证 | 0 | 3 |
| 图表与 `metrics.json` 绑定 | 否 | 是 |
| 报告数字独立重算对账 | 否 | 是（10/10 通过） |
| `output_contract` 覆盖 | 0 | 6/6 |
| 分组 ANOVA p 值 | 0.26316（填补扭曲方差） | 0.28156（保留缺失原始口径） |

同一份数据上，仅「均值填补」一项就把 ANOVA p 值从 0.28156 改为 0.26316——这正是基础 Agent 容易把存储故障变成虚假结论的实证；本 Skill 通过不填补、账目守恒与独立重算避免该失真。

**相对基础 Agent 的增益机制**：确定性单命令管线减少手工改代码与重跑；规则优先级与 `basis` 让每一步口径可追；前提校验与多重比较校正保证推断有效；单一数字源 + 独立核验堵住「报告好看但数字错」；动态契约映射与文件名别名适配不同案例的输出约定。正式平台对照成绩以组织方 Harbor 评测为准，本说明不编造官方分数。

**最小调用示例**：`assets/demo/` 为人工合成脏数据、示例 `case.json`、`task.md` 与 `make_demo_db.py`（文本、可生成配套 SQLite），说明见 `examples/minimal-example.md`，明确标注为示例，不是正式案例答案。

**仓库与版本**：公开仓库见 `GITHUB_URL.txt`（第二行 `SKILL.md`），策略版本 `policy.json` v1.0.0，全部脚本与依赖说明随仓库公开。
