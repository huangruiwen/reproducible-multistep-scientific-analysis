# 图表选型与同源校验

## 选型矩阵

| 条件 | 图型 | 理由 |
|---|---|---|
| 目标为比较 ≥2 个分组的连续变量，且需呈现分布 | 分组箱线图 + 均值点 | 同时呈现中位数、四分位与离群点，避免仅用条形掩盖分布 |
| 目标为比较分组均值并强调误差 | 分组条形图 + 误差线 | 误差定义必须为 SD 或 95% CI，并在图注标明 |
| 两个连续变量关系 | 散点图 + 最小二乘趋势线 | 呈现线性/非线性趋势与离群点，图注给 r/R² |
| 单变量分布 / 异常诊断 | 直方图 | 分箱数按 √n 或 Sturges 上限，标单位 |
| 分类占比 | 水平条形 / 堆叠条形 | 同时标计数与百分比，避免百分比误导 |

## 必须写进 `figure_spec.json`

- `chart_type`, `selection_rationale`（数据形态 + 结论意图）
- `source_columns`, `group_column`, `aggregation`（如 `mean`, `median`, `raw`）
- `error_representation`（如 `sd`, `ci95`, `none`）与 `n_by_group`
- `axes`（x/y 名称与单位）、`bound_metric_keys`（指向 `metrics.json` 的路径）
- `renderer`（`matplotlib` 或 `stdlib_svg`）、真实产物路径与尺寸

## 同源与体积约束

图表使用的数据直接来自 `metrics.json` 或清洗表；`verify.py` 对 `bound_metric_keys` 逐项回读比对。图数控制在 1–3 张，多面板优先合成一张；图片只作为 `figure.png`（或 `figure.svg`）落盘，不逐子图另存大量 PNG，防止评测证据汇总超限。

## 降级

无 matplotlib 时输出确定性纯 SVG（真实坐标、真实分组数值、误差线与图例），不用空白占位或截图冒充；无中文字体时轴标签使用 ASCII 列名并保留单位，报告正文给出中文对应说明。
