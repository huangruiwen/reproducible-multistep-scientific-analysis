# 最小调用示例（合成数据，非正式案例答案）

## 输入

`assets/demo/` 含人工合成的 12 行分组实验表 `experiment.csv`、示例 `case.json` 与 `task.md`；
`make_demo_db.py` 生成配套 SQLite 库 `demo.db`。

```bash
python "$SKILL_DIR/assets/demo/make_demo_db.py" /tmp/msa-demo-input/demo.db
cp "$SKILL_DIR/assets/demo/"{case.json,task.md,experiment.csv} /tmp/msa-demo-input/
```

## 调用

```bash
python "$SKILL_DIR/scripts/run.py" auto \
  --input /tmp/msa-demo-input \
  --work /tmp/msa-demo-work \
  --out /tmp/msa-demo-out
```

## 示意输出（合成示例，非官方结果）

- `result.json`：`case_id=synthetic_demo_msa_v1`，`status=success`（或核验/契约未决时为 `partial`），
  `summary.rows_by_table.experiment=12`（原始 13 行删除 1 条完全重复行；`-999` 仅标为缺失单元格、不删行；
  实际行数以运行产物为准），`contract_fields` 与示例 `case.json` 的 6 个字段一一对应。
- `cleaning_ledger.json` / `change_log.csv`：行数守恒、`-999` 缺失分型、重复行删除依据与 `99.9` 异常标记。
- `metrics.json` / `test_selection.json`：三组描述统计、正态性与方差齐性、单因素 ANOVA 或 Kruskal-Wallis 与事后比较。
- `sql_results.json`：示例 SQL 的逐字文本与结果行。
- `figure.png` / `figure.svg` / `figure_spec.json`：分组均值±SD 图与同源绑定。
- `report.md`：数字由 `metrics.json` 回填，内嵌机器可读指标块。

> 该示例仅说明接口与完整流程，示意输出使用合成数据，不得冒充任何正式案例结果。
