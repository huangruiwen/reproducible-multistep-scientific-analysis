# output_contract 映射、状态语义与核验清单

## 契约形状

`case.json` 的 `output_contract` 可能为：
- dict：`{"cleaned_data": "path", "anova_p": "number", ...}`
- list：`[{"name": "...", "type": "...", "description": "..."}, ...]`
- `{"fields": {...}}` 或 JSON Schema `{"properties": {...}}`

`contract.py` 先抽取字段名与描述文本，再按三级映射：
1. **精确别名**：`assets/policy.json.contract.semantic_aliases`（中英兼容）。
2. **描述语义**：描述含「路径/文件/csv/png/图表/报告/sql/统计/规则/日志/核验」等线索时绑定到对应真实产物或指标对象。
3. **产物名匹配**：在 `/app/output` 的真实文件名与 `metrics.json` 键中查找完全匹配。

若仍无法确定：按 schema 类型给类型保留占位（`null`/`""`/`[]`/`{}`/`0`/`false`），写入 `null_reasons` 与 `output_contract_unmapped`，**强制 `partial`**。绝不把无关文件路径塞进未知语义字段。

## `result.json` 顶层必备

`case_id`, `status`, `summary`, `artifacts`, `sources`, `uncertainty`, `change_records`, `failures`, `pipeline_steps`, `quality_checks`, `contract_fields`, `contract_field_bindings`, `null_reasons`；以及 `output_contract` 全部字段逐字置顶。

## 独立核验清单（`verify.py`）

1. 每个输入 SHA-256 与 `raw_snapshot/` 一致。
2. 行数守恒：`rows_raw == rows_clean + rows_removed`；逐行 `change_log` 所指 row_id 存在。
3. 真 0 未被写入哨兵集合。
4. 从 `cleaned_*.csv` 重算总体/分组均值、标准差、中位数、n_missing，与 `metrics.json` 一致（容差 1e-6 相对 / 1e-9 绝对）。
5. `report.md` 内嵌 `<<<REPORT_METRICS_JSON>>>` 与 `report_metrics.json`、`metrics.json` 一致。
6. `figure_spec.json` 的 `bound_metric_keys` 全部存在且图表文件非空。
7. `sql_results.json` 每条执行记录的 SQL 逐字保留，失败项有明确错误原因。
8. `output_contract` 字段覆盖检查，未知项有 `null_reasons`。
9. 所有 JSON 无 `NaN`/`Infinity`；所有产物路径真实存在。
10. 核验失败项写入 `verification.json.mismatches`，有任一阻断差异时禁止 `status=success`。
