# 异常诊断与失败恢复

## 常见故障与处置

| 现象 | 诊断顺序 | 处置 |
|---|---|---|
| 输入目录无数据表 | 列目录 → 看 `case.json.inputs` / `task.md` 引用路径 | `status=unable`，列出缺件；不凭案例名造数据 |
| 中文乱码 / 列数错位 | BOM → 编码候选评分 → 分隔符一致性评分 | 采用得分最高者并写入 `input_inventory.json`；不确定标 `encoding_uncertain` |
| 列名不一致 / 多表主键对不齐 | 打印所有表头与共享列 → 查字典/renames | 显式 `field_mapping`；无依据不模糊合并 |
| SQL 报 `no such table` / `syntax error` | `sqlite_master` 列实际表名与列 | 逐字记录失败 SQL 与错误文本，继续其他查询，降 `partial` |
| 统计量出现 `NaN`/`inf` | 查 n、方差、分母、缺失列 | 输出 `null` + `zero_variance`/`insufficient_n`/`division_by_zero`，继续其余指标 |
| 正态性/方差齐性不成立 | 看 `test_selection.json.assumptions` | 自动切非参数路线并记录理由，不在报告里硬套 ANOVA |
| 分组样本量过小（n<3） | 看 `group_sizes` | 仅描述统计 + 标注不可推断，避免假 p 值 |
| 图表渲染失败 | 看 `run_manifest.json.renderer` | 自动切纯 SVG；仍失败则 `figure=null`，降 `partial` 并在 `failures` 说明 |
| 报告数字与表不一致 | 看 `verification.json.mismatches` | 以 `metrics.json` 为唯一源重建报告，不手改数字 |
| 契约出现未知字段 | 看 `output_contract_unmapped` | 类型保留 `null` + 原因，降 `partial`，不臆造 |

## 恢复策略

- 任何阶段失败都先保留 `/app/output/result.json` 骨架与已完成产物，再定位；禁止清空已落盘证据。
- 分步模式可编辑 `/app/work/rules.json` 后仅重跑 `clean` 及其下游阶段。
- 同一策略连续两次失败即停止重试，检查原始文件字节与日志；不要靠反复重跑掩盖根因。
- 平台预算 64 请求 / 900 秒：优先单命令 `auto` 完成确定性计算，把模型推理留给需要解释与判断的环节。
