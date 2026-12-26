---
name: reproducible-multistep-scientific-analysis
description: >-
  面向「科研多步骤数据分析」的可复跑编排 Skill：在固定科研数据案例上按「输入盘点与字段对齐 → 保守清洗与异常留痕 →
  统计描述与假设校验 → 图表选型与同源聚合 → 报告数字回填与独立核验」五段串行执行，输出原始快照、规则表、
  逐行变更账目、描述与推断统计、假设检验与多重比较校正、SQL 查询结果、图表及图表规格、组会级报告、
  独立重算对账和逐字段映射的 result.json。触发：多步骤数据分析、科研数据分析、数据清洗、缺失值、重复记录、
  异常值、分组差异、统计假设检验、方差分析、相关性、回归、SQL 查询、图表选型、分析报告、结果可复核、
  multistep data analysis、scientific data analysis、data cleaning、statistics、visualization。
  不触发：实验设计、论文润色、数据库运维、纯图像生成、与数据无关的编程题。
---

# 可复跑科研多步骤数据分析（Reproducible Multistep Scientific Analysis）

## 0. 定位与六条硬约束

本 Skill 把一条真实科研分析任务从**原始表**推进到**可交回、可复算的报告**，覆盖导入、清洗、统计、可视化、报告五段，并让每一步的输入、规则、结果与失败状态都可回溯。它不是答案表，也不包含任何正式案例的预制数值。

**规则优先级**：`task.md` 逐条要求 ＞ `case.json` 显式规则（sentinels / units / qc / dedupe / group_by / queries / threshold）＞ 数据字典与字段语义 ＞ `output_contract` ＞ 本 Skill 的保守默认策略。正式任务字面要求永远优先。

**六条红线**：

1. **先读再算**：先盘点 `/input` 全部文件、读取 `case.json` / `task.md` / 数据字典并保存原字节快照与 SHA-256；不按文件名或领域标签猜字段、不凭标签补造数据。
2. **不静默改数**：缺失、异常、重复、单位不明、解析失败一律先诊断、后决策；**默认只标记不删除、不填补、不盖帽**，除非工单/字典逐字授权并记录依据（`basis`）。
3. **行数守恒**：任何删行都必须能由 `raw_rows = clean_rows + removed_rows` 对上，并在 `change_log.csv` / `cleaning_ledger.json` 逐行给出 row_id、规则与依据；清洗前后均值/标准差/分位数变化写入 `distribution_impact.json`。
4. **推断先校验前提**：分组比较先检查样本量、正态性与方差齐性，再选参数/非参数方法；多重比较必须校正（Holm/Bonferroni），报告写清选择依据、统计量、自由度、p 值、效应量与不确定性。
5. **单一事实来源**：`metrics.json` 是唯一数字源；`report.md` 的数字、`figure.png` / `figure.svg` 的聚合值、`result.json` 的字段全部由它回填，并由 `verify.py` 从原始快照和清洗表**独立重算对账**。任一不一致禁止标 `success`。
6. **诚实状态**：输入缺失、SQL 失败、列不存在、除零、依赖不可用、无法解释的结果逐条写入 `failures` / `uncertainty`；未决契约字段写 `null` 并降为 `partial`；不编造平台分数或隐藏白板。

## 1. 快速开始（900 秒 / 64 请求预算内首选路径）

`SKILL_DIR` 为技能安装目录（平台通常为 `/skills/weekly-skill`），全程使用绝对路径；`/app/work` 为工作区，`/app/output` 为最终交付。

```bash
python "$SKILL_DIR/scripts/run.py" auto \
  --input /input --work /app/work --out /app/output
```

`auto` 顺序执行且**先落盘诚实骨架再增量完善**：

1. `ingest.py`：输入盘点、原字节快照、编码与分隔符探测、CSV/TSV/XLSX/JSON/SQLite 读入、字段字典与角色识别（id / target / group / numeric / unit / datetime）、`case.json` 规则与 `task.md` 工单抽取。
2. `clean.py`：保守清洗与账目（缺失分型、重复判定、异常诊断、类型与单位处理、行数守恒、分布影响）。
3. `analyze.py`：描述统计（总体 + 分组）、假设校验、组间检验与效应量、相关与回归、SQLite 查询执行与结果留证。
4. `visualize.py`：按数据形态与结论意图自动选型，生成真实图表（matplotlib PNG，缺失时纯 SVG 兜底）与 `figure_spec.json`（图型、坐标轴、聚合层级、误差表示、绑定数字）。
5. `report.py`：由 `metrics.json` 回填 `report.md`，内嵌 `<<<REPORT_METRICS_JSON>>>`；`contract.py` 将 `output_contract` 逐字段映射到真实值/真实产物路径。
6. `verify.py`：独立从原快照与规则重放、重读清洗表与报告、核对行数守恒/统计重算/报告一致/图表绑定/契约覆盖，输出 `verification.json`，最终写 `result.json`。

### Agent 执行清单（必做，避免只跑命令不解释）

1. **实名读输入**：先读取 `/input/case.json`、`task.md`、数据字典与全部表头，确认 `case_id`、`output_contract`、分组/目标列、显式 SQL 与清洗口径；不要把文件名当成数据语义。
2. **运行确定性管线**：执行上面的 `auto` 命令；若任务书明确要求的列、检验、图型或 SQL 与自动推断不一致，编辑 `/app/work/rules.json`（逐条写 `basis`）后按下述分步命令重跑 `clean` 及下游阶段。
3. **回读并逐条答复**：回读 `/app/output/rules.json`、`test_selection.json`、`metrics.json`、`sql_results.json`、`verification.json`、`answer.md`，在最终回复中按任务书逐条回答每个子问题，并引用具体数字与产物路径；若 `status` 非 `success` 或存在 `uncertainty`/`failures`，必须显式说明边界，不得粉饰。

若需人工调整规则或补充特定统计，可分步执行（每步均读写 `/app/work` 的 JSON 状态）：

```bash
python "$SKILL_DIR/scripts/contract.py" skeleton --case /input/case.json --out /app/output
python "$SKILL_DIR/scripts/run.py" step --stage ingest --input /input --work /app/work --out /app/output
# 按需修改 /app/work/rules.json 后继续
python "$SKILL_DIR/scripts/run.py" step --stage clean --input /input --work /app/work --out /app/output
python "$SKILL_DIR/scripts/run.py" step --stage analyze --input /input --work /app/work --out /app/output
python "$SKILL_DIR/scripts/run.py" step --stage visualize --input /input --work /app/work --out /app/output
python "$SKILL_DIR/scripts/run.py" step --stage finalize --input /input --work /app/work --out /app/output
```

**依赖策略**：核心流水线仅依赖 Python 3 标准库；有 `numpy/scipy/matplotlib/pandas/openpyxl` 时自动启用增强（scipy 精确检验、matplotlib 出图、openpyxl 读 XLSX），没有时使用内置等价实现与纯 SVG，并将降级记入 `run_manifest.json`；不得假装依赖存在。

## 2. 五段口径（脚本不可用时亦须遵守）

### 2.1 导入与字段对齐

- 枚举 `/input` 全部文件（含隐藏文件）与 SHA-256；逐个实名读入，不得只看文件名。
- 编码按 BOM 优先、候选评分 `utf-8-sig / utf-8 / gb18030 / big5 / cp1252 / latin-1` 探测；分隔符按 30 行内列数一致性在 `, / \t / ; / |` 中择优；无法确定记 `encoding_uncertain` / `delimiter_uncertain`。
- 列名做保守规范化（去 BOM / 首尾空白 / 零宽字符），记录 `raw_header -> normalized_header` 映射；同名异写按字典或显式 `renames` 对齐，不模糊合并语义不同的列。
- 角色识别：`case.json`/字典显式声明优先，其次按列名与取值模式识别 `primary_key`、`group_by`、`target`、`numeric`、`unit`、`datetime`；SQLite 只读 URI 打开，先列 `sqlite_master` 全部表和 `PRAGMA table_info`，再执行显式 SQL 或默认汇总查询。
- 单位与量纲：只执行字典/工单给出的换算并做反向 `roundtrip_ok`；未知单位不猜，记 `unit_uncertain`。

### 2.2 清洗与异常处理

- **缺失**：空串、`NA/N/A/null/NaN/None/-999/9999/#N/A` 等按显式哨兵表优先分型（录入缺失 / 低于检出限 / 未检测 / 不适用）；**真 `0` 永远不是缺失**，引擎级拒绝把 `0` 放进哨兵表；缺失格保留原值于 `<col>__raw`，不带猜测填补。
- **重复**：有主键时按规范化主键分组；仅组内非键字段完全等价才删除完全重复行，主键相同内容冲突全部保留并写 `conflicts.csv` 标 `needs_review=yes`；无主键时仅去完全重复行并注明依据。永远保留首次出现的 `source_row_id` 与被删行快照。
- **异常**：显式 QC 物理范围优先；辅助判据 Tukey 1.5×IQR、修正 MAD（阈值 3.5）与 |z|>3；默认 `decision=flag` 写 `outliers.csv`（含判据、值、界限、来源行）；`drop`/`winsorize` 需工单显式授权，否则自动降级为 `flag`。
- **数值解析**：全角数字、千分位、逗号小数、科学计数法与 `%` 规范化到 `__num`；解析失败写 `<col>__parse_flag` 与 `issues.csv`，绝不替换为 0 或均值。
- **账目**：`change_log.csv` 逐格/逐行记录 `row_id, field, before, after, action, rule_id, basis, reversible`；`cleaning_ledger.json` 记录每步输入/输出行数、受影响行数与分布变化。

### 2.3 统计分析与假设校验

- **描述统计**：每个数值列输出 `n, n_missing, mean, sd, min, q1, median, q3, max, iqr`，总体与分组各算一套；分类列输出频数与占比。所有样本均值/标准差用 `n-1` 自由度，分位数用线性插值（R-7 口径），并在 `methodology.json` 声明。
- **前提校验**：每组 `n>=3` 才做正态性检验；优先 Shapiro-Wilk（scipy），无 scipy 时 D'Agostino-Pearson K² 并明确标注方法名；方差齐性用 Brown-Forsythe/Levene；同时报告样本量与各组分布摘要。
- **方法选择树**（写入 `test_selection.json` 的 `rationale`）：
  - 2 组 + 正态且方差齐 → Student/Welch t 检验 + Cohen's d；否则 Mann-Whitney U + rank-biserial 效应量。
  - ≥3 组 + 正态且方差齐 → 单因素 ANOVA（`F, df1, df2, p`）+ η²；否则 Kruskal-Wallis（`H, df, p`）+ ε²。
  - **参数/非参数双路线稳健性**：始终并行计算两条路线写入 `sensitivity`，报告结论是否一致；小样本（任一组 `n<20`）与结论不一致自动记入 `uncertainty`。
  - 总体显著后做事后两两比较：scipy 可用时 Tukey HSD，否则 Welch t / Mann-Whitney + **Holm 校正**，并注明替代原因。
  - 数值-数值关系：Pearson（正态/线性）与 Spearman（秩/单调）并列，给 `r/t/p/n` 与斜率；多元关系用带截距 OLS 线性回归（R²、调整 R²、系数标准误与 t/p、残差摘要），奇异矩阵或 `n<=k+1` 拒绝拟合并说明。
- **多重比较与可解释性**：所有 p 值标注是否校正及校正方法；`p>=0.05` 不得写成「证明无差异」，写成「在本样本与检验功效下未检出显著差异」；相关不等于因果。
- **SQL 查询**：逐个执行 `case.json` / `task.md` 中显式 SQL；若无显式查询，对 SQLite 每张表执行 `SELECT COUNT(*)`、数值列 `AVG/MIN/MAX` 与分组汇总；保存**逐字 SQL**、列名、结果行、行数、耗时级状态与错误原因；只读连接，出错不中断其余查询。

### 2.4 图表选型与同源校验

按下表选型并把理由写入 `figure_spec.json`；误差线必须与底层聚合口径一致（分组均值 ± SD 或 ± 95% CI 明确标注，禁止用均值条的误差线冒充原始数据分布）：

| 数据形态与意图 | 图型 | 必备元素 |
|---|---|---|
| ≥3 组连续变量比较、含分布 | 分组箱线图 / 均值±误差条形图 | 分组标签、单位、样本量、误差定义 |
| 2 组比较 | 双箱线图 + 均值点 | 组名、单位、n |
| 两个连续变量关系 | 散点图 + 回归/趋势线 | x/y 名与单位、r 或 R² |
| 单变量分布 | 直方图 | 列名、单位、分箱数 |
| 分组占比 | 堆叠条形图 | 百分比与原始计数 |

图表数量控制在 **1–3 张**（多面板合成优先），避免评测证据超限；每张图都记录 `source_columns`, `aggregation`, `error_representation`, `bound_metric_keys`，`verify.py` 检查图中聚合值与 `metrics.json` 一致。matplotlib 不可用时输出确定性纯 SVG，仍保留真实数据与坐标轴。

### 2.5 报告回填与证据链

`report.md` 由模板自动回填 `metrics.json`，必须包含：任务与输入标识、数据字典与字段映射、清洗规则与行数守恒、缺失/重复/异常账目、描述统计表、假设检验前提与方法依据、检验结果表、SQL 查询结果、图表与图注、局限性与人工确认项、复跑命令与版本；正文内嵌 `<<<REPORT_METRICS_JSON>>> ... >>>` 与 `metrics.json` 同源，供独立核验逐字比对。

## 3. 输出物（全部写入 `/app/output`）

| 文件 | 内容 |
|---|---|
| `result.json` | `case_id`, `status`, `summary`, `artifacts`, `sources`, `uncertainty`, `change_records`, `failures`, `pipeline_steps`, `quality_checks` 及 `output_contract` **全部字段逐字置于顶层** |
| `raw_snapshot/` | 输入原字节快照（只读复制） |
| `input_inventory.json` / `data_dictionary.json` | 文件清单与哈希、字段语义/角色/单位/唯一值/缺失率 |
| `rules.json` / `cleaning_ledger.json` / `change_log.csv` / `issues.csv` / `outliers.csv` / `conflicts.csv` / `distribution_impact.json` | 规则（逐条 `basis`）、行数守恒账目、逐格改动与分布影响 |
| `cleaned_<name>.csv` | 清洗表：源列 + `__raw` / `__missing_type` / `__num` / `flag_<col>` 派生列 |
| `metrics.json` / `methodology.json` / `test_selection.json` | 唯一数字源与统计方法/假设校验/选择依据 |
| `sql_results.json` / `sql_results.csv` | 逐字 SQL、表结构、结果行与失败原因 |
| `figure.png` / `figure.svg` / `figure_spec.json` | 真实图表与同源规格（按可用渲染器产出） |
| `report.md` / `answer.md` / `report_metrics.json` | 组会级报告（数字回填）、逐条任务答复与同源指标块 |
| `verification.json` / `evidence_manifest.json` / `run_manifest.json` / `run_log.txt` | 独立重算对账、SHA-256 清单、运行环境与降级记录 |

## 4. `result.json` 契约与状态

`status` 取值：`success`（五段贯通、核验全过、契约全覆盖、无未决项）、`success_with_warnings`（结果可用但有非阻断不确定）、`partial`（有交付但部分要求/契约未覆盖或核验有差异）、`failed`（数据不可读或核心目标未达成）、`unable`（输入或依赖缺失）。

`output_contract` 支持 dict / list / `{"fields": [...]}` / JSON Schema `properties`。脚本按**字段名 + 描述语义**将真实值或真实产物路径映射到顶层；若某字段无法由实际产物确定，填 `null`、写入 `output_contract.unresolved` 并强制降为 `partial`。`sources` 给出每个输入 SHA-256；`uncertainty`、`change_records`、`failures` 分别记录未决判断、改动依据与执行失败。

## 5. 异常处理矩阵

| 症状 | 处置 |
|---|---|
| 输入缺失 / 目录为空 | `status=unable`，逐项列出缺件，不伪造数据 |
| 编码乱码 / 分隔符不明 | 候选评分探测；无法唯一判定记 `encoding_uncertain`，保留原值 |
| 空表 / 全列缺失 / 常数列 | 跳过不适用统计，写 `failures` 并降 `partial`，不产生 NaN 数字 |
| 列缺失 / 类型不符 / 解析失败 | 记 `issues.csv`，派生 `__parse_flag`，不填 0 或均值 |
| 分母为零 / 方差为零 / 奇异矩阵 | 统计量写 `null` 并说明原因，禁止 inf/NaN 进入 JSON |
| 除零、负数开方、单样本检验 | 先校验前置条件再计算，写 `assumption_failed` 并改用可用方法 |
| 数据库连接失败 / SQL 语法错 / 只读权限 | 记 `sql_results.json.errors`，继续其余查询，状态降 `partial` |
| 异常值无授权改值 | 自动降级 `flag` 并写明原因 |
| 报告/图表与 `metrics.json` 不一致 | `verification.json.mismatches` 记录具体项，禁止 `success` |
| 契约出现未知字段 | 类型保留 `null` + `null_reasons`，降 `partial`，不臆造 |

连续两次同策略失败即停止重试，回读日志与原始数据定位原因。

## 6. 最小调用示例（合成示例，非正式案例结果）

`assets/demo/` 含人工合成的 12 行分组实验表、`demo.db` 生成脚本与示例 `case.json`（明确标注为示例）。

```bash
python "$SKILL_DIR/scripts/selftest.py" --demo
# 或针对合成输入跑完整管线：
python "$SKILL_DIR/scripts/run.py" auto --input "$SKILL_DIR/assets/demo" \
  --work /tmp/msa-demo-work --out /tmp/msa-demo-out
```

示意输出：`/tmp/msa-demo-out/result.json` 中 `status=success`、`rows_raw=12`、`rows_clean=11`、`anova.p_value` 等来自合成数据；**不得冒充任何正式案例答案**。

## 7. 配套资源与边界

- `references/protocol.md`：五段串行决策树、规则优先级与证据链规范
- `references/statistics.md`：前提校验、参数/非参数选择、效应量与纯标准库数值算法
- `references/visualization.md`：图表选型矩阵、误差表示与同源校验
- `references/contract_and_status.md`：`output_contract` 映射、状态语义与核验清单
- `references/troubleshooting.md`：异常诊断与失败恢复
- `assets/policy.json`：哨兵、QC/IQR/MAD 阈值、检验与图表策略参数
- `scripts/`：`common.py`、`ingest.py`、`clean.py`、`analyze.py`、`visualize.py`、`report.py`、`contract.py`、`verify.py`、`run.py`、`selftest.py`、`baseline_compare.py`
- `examples/minimal-example.md`：输入输出与调用的最小说明

**适用**：结构化科研表格/SQLite 的导入对齐、保守清洗、分组描述与推断统计、图表与报告回填。**不适用**：原始仪器信号再分析、实验设计、未授权的整体数据改写、数据库运维、论文写作润色、隐藏白板或官方评分复现。

> 若评测环境仅注入 `SKILL.md` 正文而无脚本目录：严格按第 0、2、4、5 节手工执行，在 `/app/output` 产出清洗表、规则与账目、统计与图表、报告、`verification` 与 `result.json`，坚持「原始快照留存、行数守恒、前提先校验、数字同源、异常如实说明」。
