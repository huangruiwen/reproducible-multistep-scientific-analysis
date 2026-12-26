# 统计口径、假设校验与纯标准库算法

## 描述统计

- 数值列：`n`, `n_missing`, `mean`, `sd`（样本标准差，`ddof=1`）, `min`, `q1`, `median`, `q3`, `max`, `iqr`。
- 分位数统一 R-7 线性插值：`pos=(n-1)*q`，`lo=floor(pos)`，`hi=min(lo+1,n-1)`，线性插值。
- 分母为 `n-1` 或 0 的方差/标准差一律输出 `null` 并记录 `zero_variance` / `insufficient_n`，禁止 `inf`/`NaN` 进入 JSON。
- 分类列：`n`, `n_missing`, `n_unique`, `levels`（受 `max_inline_rows` 限制并标注是否截断）。

## 前提校验

1. 样本量：每组 `n>=3` 才做正态性检验，`n<3` 记 `insufficient_n` 并直接走非参数/仅描述。
2. 正态性：优先 `scipy.stats.shapiro`；无 scipy 时 D'Agostino-Pearson K²（样本偏度与峰度矩，转卡方 df=2），在 `method` 字段如实写 `dagostino_k2`。
3. 方差齐性：Brown-Forsythe（组中位数中心化后的单因素 ANOVA），与方法名一起记录。
4. 独立性：由案例设计/分组结构决定，无法自动验证时在 `uncertainty` 明确声明「独立性依据任务设计假定」。

## 检验与效应量

| 场景 | 参数路线 | 非参数路线 | 效应量 |
|---|---|---|---|
| 2 组 | Welch t 检验（`df` 用 Welch–Satterthwaite） | Mann-Whitney U（正态近似 + tie 修正） | Cohen's d / rank-biserial |
| ≥3 组 | 单因素 ANOVA（`F, df1, df2, p`） | Kruskal-Wallis（`H, df, p`, tie 修正） | η² / ε² |
| 事后两两 | Tukey HSD（scipy 可用时）或 Welch t + Holm | 两两 Mann-Whitney + Holm | 每对差值与 p |

- 总体检验 `p<alpha` 才解释事后比较；无论是否显著都给出全部两两结果与校正方法。
- 事后比较对数 > `max_groups_for_posthoc*(max_groups_for_posthoc-1)/2` 时拒绝展开并写入 `failures`。
- 相关：Pearson（`r, t, df=n-2, p`）与 Spearman（秩相关）并列；`|r|=1` 或 `n<3` 时防除零。
- 回归：带截距 OLS，高斯消元解正规方程；输出 `coefficients`, `r_squared`, `adjusted_r_squared`, `residual_sd`, 系数 `se/t/p` 与 `f_statistic/p`；奇异矩阵或 `n<=k+1` 拒绝拟合。

## 数值实现（无 scipy 时）

- 正则化不完全 beta `I_x(a,b)`：连分数（Lentz 算法）实现，用于 t 分布与 F 分布双尾 p 值：
  - t 分布：`p = I_{df/(df+t²)}(df/2, 1/2)`；
  - F 分布：`p = I_{df2/(df2+df1*F)}(df2/2, df1/2)`。
- 正则化上不完全 gamma `Q(s,x)`：级数 + 连分数，用于卡方分布右尾 `p = Q(df/2, x/2)`。
- 正态尾概率用 `math.erfc`；大样本 U 检验用正态近似并注明。
- 与 scipy 结果在常规样本上误差应 < 1e-6；在 `methodology.json` 标注 `backend=scipy|stdlib`。
- 所有 p 值 clip 到 `[0,1]`，所有浮点数在输出前做有限性检查，非有限值转 `null` 并记录原因。

## 解释边界

- `p>=0.05`：写「在当前样本量与检验方法下未检出显著差异」，不写「两组无差异」。
- 正态性/方差齐性不满足：说明已改用非参数与稳健方法，而非忽略前提。
- 多重检验：明确报告校正前后 p 与校正方法。
- 相关与回归：仅描述关联，不宣称因果；报告样本量与置信水平限制。
