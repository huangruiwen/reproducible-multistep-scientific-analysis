# 五段串行协议与证据链

## 规则优先级

1. `task.md` / 清洗工单的逐条字面要求（含明确列、阈值、方法、输出文件名）。
2. `case.json` 的机器可读字段（`rules`, `sentinels`, `units`, `qc`, `dedupe`, `group_by`, `target`, `queries`, `output_contract`）。
3. 数据字典（列名、单位、取值范围、缺失码、主键、字段语义）。
4. `assets/policy.json` 的保守默认值。

冲突时不得静默择一：在 `rules.json` 记录冲突双方与最终依据（`basis`），并在 `uncertainty` 标注。

## 五段依赖

```
ingest  ──> raw_snapshot + input_inventory + data_dictionary + rules.json
clean   ──> cleaned_*.csv + change_log + cleaning_ledger + issues/outliers/conflicts + distribution_impact
analyze ──> metrics.json (唯一数字源) + methodology + test_selection + sql_results
visualize ─> figure.png/svg + figure_spec.json (绑定 metrics 键)
report  ──> report.md (回填 metrics) + result.json (契约映射)
verify  ──> verification.json (独立重算对账；不通过则禁止 success)
```

每一段把本段状态写入 `/app/work/pipeline_state.json`，下一段只消费上一段落盘产物；中断后可从最近一段恢复，不必从头重跑。

## 证据链最低要求

- 每个输入文件有 SHA-256 与读取方式（编码、分隔符、SQLite 表/查询）。
- 每条清洗规则有 `rule_id`, `basis`, `action`, `affected_rows`。
- 行数守恒：`rows_raw == rows_clean + rows_removed`，且被删行在 `change_log.csv` 逐行可查。
- 每个统计量能由 `cleaned_*.csv` 按 `methodology.json` 声明的公式复算。
- 每张图表能由 `figure_spec.json` 回到 `metrics.json` 与源列。
- `report.md` 内嵌指标块与 `metrics.json` 逐字一致。
- `result.json` 的 `output_contract` 字段与真实值/真实产物路径一一对应，未知项 `null` + 原因。

## 何时主动降状态

| 情况 | 状态 |
|---|---|
| 契约全映射 + 核验全过 + 无未决项 | `success` |
| 有可解释的非阻断不确定（如无 scipy 降级、小样本正态性不满足已改用非参数） | `success_with_warnings` |
| 有未决契约字段 / 部分表失败 / 核验有差异 | `partial` |
| 核心目标未完成但产出部分证据 | `partial` |
| 关键输入不可读或核心分析无法执行 | `failed` / `unable` |

## 禁止行为

- 用 `0`、均值、中位数或前值填补未授权缺失；把真 `0` 当缺失哨兵。
- 静默删除异常值、重复行或「看起来不整齐」的列。
- 不校验前提直接报 ANOVA / t 检验 p 值；不做多重比较校正就宣称某组显著。
- 把图表聚合口径与统计口径混用（如统计用中位数、图用均值却不标注）。
- 用占位数字、假路径、假软件状态或编造官方分数凑满契约字段。
