#!/usr/bin/env python3
"""Stage 5a: single-source report generation with embedded metric block."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def fnum(v, digits=4):
    if v is None or isinstance(v, str):
        return "—" if v is None else str(v)
    try:
        return f"{float(v):.{digits}g}"
    except Exception:
        return str(v)


def _csv_rows(path, limit=12):
    import csv
    p = Path(path)
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))[:limit]


def build_report(state, metrics, ledger, selections, dictionary, figspec, sql_results,
                 details=None):
    pol = C.load_policy()
    case_id = state.get("case_id") or "unknown"
    lines = []
    lines.append(f"# 科研多步骤数据分析报告 — {case_id}\n")
    lines.append("> 本报告所有数字由 `metrics.json` 自动回填，与清洗表和图表同源；可用 `scripts/verify.py` 独立重算对账。\n")

    lines.append("## 1. 输入与字段字典\n")
    inv = state.get("input_inventory", [])
    lines.append(f"输入文件 {len(inv)} 个；原始快照保存在 `raw_snapshot/`，SHA-256 见 `input_inventory.json`。")
    for tname, d in dictionary.items():
        led = ledger.get(tname, {})
        lines.append(f"- 表 `{tname}`：原始 {led.get('raw_rows')} 行 / {d.get('n_columns')} 列，清洗后 {led.get('clean_rows')} 行。")
        cols = ", ".join(f"`{c['name']}`({c['role']}" + (f",{c['unit']}" if c.get("unit") else "") + ")"
                         for c in d.get("columns", [])[:25])
        lines.append(f"  字段：{cols}" + (" …" if len(d.get("columns", [])) > 25 else ""))

    lines.append("\n## 2. 清洗规则、行数守恒与异常账目\n")
    rules = state.get("case_rules", {})
    lines.append(f"- 规则优先级：{rules.get('basis_priority')}")
    lines.append(f"- 显式 case 规则路径：{', '.join(rules.get('explicit_case_keys', [])) or '无（使用保守默认策略）'}")
    lines.append(f"- 缺失哨兵数：{len(rules.get('sentinels', []))}（真值 0 受保护，不作为哨兵）；缺失填补：{rules.get('imputation')}")
    lines.append(f"- 重复策略：scope={rules.get('dedupe', {}).get('scope')}；冲突策略={rules.get('dedupe', {}).get('conflict_policy')}")
    lines.append(f"- 异常策略：decision={rules.get('outlier_policy', {}).get('decision')}；IQR k={pol['outliers']['iqr_k']}，MAD 阈值={pol['outliers']['mad_threshold']}")
    lines.append("\n| 表 | 原始行 | 清洗行 | 删除重复 | 缺失格 | 解析失败 | 异常标记 | 行数守恒 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
    for t, l in ledger.items():
        lines.append(f"| {t} | {l.get('raw_rows')} | {l.get('clean_rows')} | {l.get('duplicate_rows_removed')} | "
                     f"{l.get('missing_cells')} | {l.get('parse_failures')} | {l.get('flagged_outlier_cells')} | "
                     f"{'是' if l.get('row_accounting_ok') else '否'} |")
    lines.append("\n逐格细节见 `change_log.csv`、`issues.csv`、`outliers.csv`、`conflicts.csv`；清洗前后分布变化见 `distribution_impact.json`。")
    details = details or {}
    outr = details.get("outliers", [])
    if outr:
        lines.append("\n**异常标记明细（前 12 条，完整见 `outliers.csv`）**：\n")
        lines.append("| 表 | 源行 | 字段 | 原值 | 判据 | 决策 |")
        lines.append("|---|---:|---|---:|---|---|")
        for o in outr[:12]:
            lines.append(f"| {o.get('table')} | {o.get('row_id')} | {o.get('field')} | {fnum(o.get('value'))} | {o.get('criterion')} | {o.get('decision')} |")
    dups = [c for c in details.get("change_log", []) if c.get("action") == "drop_duplicate"]
    if dups:
        lines.append("\n**重复删除明细（前 12 条，完整见 `change_log.csv`）**：\n")
        lines.append("| 表 | 源行 | 依据 |")
        lines.append("|---|---:|---|")
        for c in dups[:12]:
            lines.append(f"| {c.get('table')} | {c.get('row_id')} | {c.get('basis')} |")
    iss = details.get("issues", [])
    if iss:
        lines.append("\n**解析/质量问题明细（前 12 条）**：\n")
        lines.append("| 表 | 源行 | 字段 | 原值 | 类型 |")
        lines.append("|---|---:|---|---|---|")
        for i in iss[:12]:
            lines.append(f"| {i.get('table')} | {i.get('row_id')} | {i.get('field')} | {i.get('value')} | {i.get('type')}:{i.get('detail')} |")

    lines.append("\n## 3. 描述统计（总体）\n")
    for tname, ov in metrics.get("overall", {}).items():
        lines.append(f"### {tname}\n")
        lines.append("| 数值列 | n | 均值 | 标准差 | 中位数 | Q1 | Q3 | 最小 | 最大 |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for col, s in list(ov.get("numeric", {}).items())[:20]:
            lines.append(f"| {col} | {s['n']} | {fnum(s['mean'])} | {fnum(s['sd'])} | {fnum(s['median'])} | "
                         f"{fnum(s['q1'])} | {fnum(s['q3'])} | {fnum(s['min'])} | {fnum(s['max'])} |")

    lines.append("\n## 4. 假设校验与分组比较\n")
    for tname, inf in metrics.get("inference", {}).items():
        sel = selections.get(tname, {})
        ass = sel.get("assumptions", {})
        lines.append(f"### {tname}：目标 `{inf.get('target')}`，分组列 `{sel.get('group_column')}`\n")
        lines.append(f"- 方法选择：{sel.get('method')}；选择依据：{sel.get('rationale')}")
        lines.append(f"- 样本量：{sel.get('group_sizes')}；正态性：" +
                     "; ".join(f"{k} {v.get('method')} p={fnum(v.get('p_value'))}"
                               for k, v in ass.get("normality", {}).items()))
        lev = ass.get("variance_homogeneity", {})
        lines.append(f"- 方差齐性：{lev.get('method')} 统计量={fnum(lev.get('statistic'))} p={fnum(lev.get('p_value'))}；独立性按案例设计假定，表格无法自动验证。")
        omni = inf.get("omnibus", {}) or {}
        lines.append(f"- 总体检验：{omni.get('method')} 统计量={fnum(omni.get('statistic'))} "
                     f"df={omni.get('df1', omni.get('df'))}" + (f"/{omni.get('df2')}" if omni.get('df2') is not None else "") +
                     f" p={fnum(omni.get('p_value'))}" +
                     (f" 效应量 η²={fnum(omni.get('eta_squared'))}" if omni.get('eta_squared') is not None else "") +
                     (f" 效应量 ε²={fnum(omni.get('epsilon_squared'))}" if omni.get('epsilon_squared') is not None else "") +
                     (f" 效应量 d={fnum(omni.get('cohens_d'))}" if omni.get('cohens_d') is not None else "") + "。")
        if omni.get("p_value") is not None and omni["p_value"] < 0.05:
            lines.append("  解释：在本样本量与检验方法下检出显著组间差异（p<0.05）。")
        else:
            lines.append("  解释：在本样本量与检验方法下未检出显著组间差异（不等于证明无差异）。")
        sens = inf.get("sensitivity") or {}
        if sens:
            lines.append("- 参数/非参数稳健性对照：" +
                         "; ".join(f"{k}={fnum(v.get('p_value'))}" for k, v in sens.items() if isinstance(v, dict)) +
                         f"；结论一致={'是' if sens.get('conclusion_agreement') else '否'}。")
        post = inf.get("posthoc") or inf.get("pairwise") or []
        if post:
            lines.append("\n| 组A | 组B | 统计量/差值 | 原始 p | 校正 p | 方法 | 显著 |")
            lines.append("|---|---|---:|---:|---:|---|---|")
            for p in post[:24]:
                lines.append(f"| {p.get('group_a')} | {p.get('group_b')} | {fnum(p.get('mean_diff', p.get('statistic')))} | "
                             f"{fnum(p.get('p_value'))} | {fnum(p.get('p_adjusted'))} | {p.get('method', sel.get('posthoc_method', 'pairwise'))} | "
                             f"{'是' if p.get('significant') else '否'} |")
        lines.append("")

    lines.append("## 5. 关联、回归与数据库查询\n")
    for tname, cs in metrics.get("correlations", {}).items():
        top = cs.get("strongest", [])
        if top:
            lines.append(f"- `{tname}` 最强关联：{', '.join(f'`{k}` (r={fnum(cs['pairs'][k]['pearson_r'])}, p={fnum(cs['pairs'][k]['pearson_p'])})' for k in top[:5])}")
    for tname, reg in metrics.get("regression", {}).items():
        if "r_squared" in reg:
            lines.append(f"- `{tname}` 完全样本 OLS 回归（目标 `{reg.get('target')}`，n={reg.get('complete_case_n')}，"
                         f"排除缺失行 {reg.get('excluded_incomplete_rows')}，不填补）：R²={fnum(reg['r_squared'])}，"
                         f"调整 R²={fnum(reg['adjusted_r_squared'])}，残差 SD={fnum(reg['residual_sd'])}。")
        else:
            lines.append(f"- `{tname}` 回归未执行：{reg.get('reason')}")
    sq = metrics.get("sql", {})
    lines.append(f"- SQLite 查询：共 {sq.get('n_queries', 0)} 条，成功 {sq.get('n_ok', 0)}，失败 {sq.get('n_failed', 0)}；逐字 SQL 与结果见 `sql_results.json`。")
    for q in sql_results[:4]:
        lines.append(f"  - `{q.get('sql')}` → {q.get('status')}，返回 {q.get('row_count', 0)} 行" +
                     (f"，错误：{q.get('error')}" if q.get("status") == "failed" else
                      f"；首行={q.get('rows', [[]])[0][:8]}" if q.get("rows") else ""))

    lines.append("\n## 6. 图表与同源说明\n")
    if figspec.get("status") == "ok":
        lines.append(f"- 图型：`{figspec['chart_type']}`；理由：{figspec['selection_rationale']}")
        lines.append(f"- 坐标轴：x=`{figspec['axes']['x']}`，y=`{figspec['axes']['y']}`；聚合={figspec['aggregation']}；误差={figspec['error_representation']}")
        lines.append(f"- 绑定指标：{', '.join('`'+k+'`' for k in figspec.get('bound_metric_keys', []))}；文件：{', '.join('`'+x+'`' for x in figspec.get('files', []))}")
        if figspec.get("test_p_value") is not None:
            lines.append(f"- 图中分组与检验一致：{figspec.get('test_method')} p={fnum(figspec['test_p_value'])}")
    else:
        lines.append("- 无可用图表（数据不足），已如实记录。")

    lines.append("\n## 7. 不确定性、异常与复跑\n")
    unc = state.get("uncertainty", [])
    fails = state.get("failures", [])
    lines.append(f"- 未决/不确定项 {len(unc)} 条，执行失败 {len(fails)} 条；详情见 `result.json` 的 `uncertainty`/`failures` 与 `run_log.txt`。")
    for u in unc[:10]:
        lines.append(f"  - 不确定性[{u.get('type', 'general')}]：{u.get('detail')}")
    for fl in fails[:10]:
        lines.append(f"  - 执行失败[{fl.get('stage', 'unknown')}]：{fl.get('error') or fl.get('sql', '')}")
    lines.append("- 适用边界：仅对实际读入的表与 SQL 结果作描述与推断；不填补未授权缺失、不推断总体以外的因果、不代替实验设计判断。")
    lines.append(f"- 复跑：`python /skills/weekly-skill/scripts/run.py auto --input /input --work /app/work --out /app/output`（策略版本 {pol['policy_version']}）。")

    # Single source of truth block: compact but exact subset used in report
    compact = {
        "case_id": case_id,
        "counts": metrics.get("counts", {}),
        "ledger": ledger,
        "overall": metrics.get("overall", {}),
        "groups": metrics.get("groups", {}),
        "inference": metrics.get("inference", {}),
        "correlations_strongest": {k: v.get("strongest", []) for k, v in metrics.get("correlations", {}).items()},
        "regression_summary": {k: {"r_squared": v.get("r_squared"), "n": v.get("complete_case_n"),
                                   "reason": v.get("reason")} for k, v in metrics.get("regression", {}).items()},
        "sql_summary": {"n_queries": sq.get("n_queries"), "n_ok": sq.get("n_ok"), "n_failed": sq.get("n_failed")},
        "figure": {k: figspec.get(k) for k in ("chart_type", "error_representation", "bound_metric_keys", "files")},
    }
    lines.append("\n## 8. 机器可读指标块（与 `metrics.json` / `report_metrics.json` 同源）\n")
    lines.append(pol["report"]["metrics_marker"])
    lines.append(json.dumps(compact, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False))
    lines.append(pol["report"]["marker_end"])
    return "\n".join(lines) + "\n", compact


def run(work_dir, out_dir):
    work, out = Path(work_dir), Path(out_dir)
    state = C.load_json(work / "pipeline_state.json", {}) or {}
    metrics = C.load_json(out / "metrics.json", {}) or {}
    ledger = C.load_json(out / "cleaning_ledger.json", {}) or {}
    selections = C.load_json(out / "test_selection.json", {}) or {}
    dictionary = C.load_json(out / "data_dictionary.json", {}) or {}
    figspec = C.load_json(out / "figure_spec.json", {}) or {}
    sql_results = C.load_json(out / "sql_results.json", []) or []
    details = {"outliers": _csv_rows(out / "outliers.csv"),
               "change_log": _csv_rows(out / "change_log.csv", 200),
               "issues": _csv_rows(out / "issues.csv")}
    text, compact = build_report(state, metrics, ledger, selections, dictionary, figspec, sql_results, details)
    (out / "report.md").write_text(text, encoding="utf-8")
    C.dump_json(out / "report_metrics.json", compact)
    answer = build_answer(state, metrics, ledger, selections, figspec, sql_results)
    (out / "answer.md").write_text(answer, encoding="utf-8")
    state.update({"stage": "report", "report_bytes": len(text.encode("utf-8")),
                  "answer_bytes": len(answer.encode("utf-8"))})
    C.dump_json(work / "pipeline_state.json", state)
    return state


def build_answer(state, metrics, ledger, selections, figspec, sql_results):
    """Concise checkpoint-by-checkpoint answers tied to actual computed numbers."""
    lines = ["# 案例任务逐条答复（同源摘要，详见 report.md 与 metrics.json）\n",
             "- case_id：`%s`" % state.get("case_id"),
             "- 输入表：%s；清洗后行数：%s；行数守恒：%s" % (
                 ", ".join("`%s`" % k for k in ledger),
                 {k: v.get("clean_rows") for k, v in ledger.items()},
                 all(v.get("row_accounting_ok") for v in ledger.values())),
             "- 缺失格：%s；去重行：%s；异常标记格：%s；解析失败：%s" % (
                 sum(v.get("missing_cells", 0) for v in ledger.values()),
                 sum(v.get("duplicate_rows_removed", 0) for v in ledger.values()),
                 sum(v.get("flagged_outlier_cells", 0) for v in ledger.values()),
                 sum(v.get("parse_failures", 0) for v in ledger.values())),
             "- 清洗规则与依据：`rules.json`、`change_log.csv`、`cleaning_ledger.json`；未授权缺失不填补、异常只标记。\n",
             "## 统计检验与假设\n"]
    for t, inf in metrics.get("inference", {}).items():
        sel = selections.get(t, {})
        om = inf.get("omnibus", {}) or {}
        sens = inf.get("sensitivity") or {}
        lines.append("- `%s`：目标 `%s`、分组 `%s`；正态性 %s；方差齐性 p=%s；选用 %s，统计量=%s，p=%s%s。" % (
            t, inf.get("target"), sel.get("group_column"),
            "、".join("%s p=%s" % (k, fnum(v.get("p_value"))) for k, v in sel.get("assumptions", {}).get("normality", {}).items()),
            fnum(sel.get("assumptions", {}).get("variance_homogeneity", {}).get("p_value")),
            om.get("method"), fnum(om.get("statistic")), fnum(om.get("p_value")),
            "；参数/非参数结论一致=%s" % sens.get("conclusion_agreement") if sens else ""))
        lines.append("  选择依据：%s" % sel.get("rationale"))
    lines.append("\n## 关联与回归\n")
    for t, reg in metrics.get("regression", {}).items():
        if "r_squared" in reg:
            lines.append("- `%s`：完全样本 OLS（n=%s，排除缺失行 %s）R²=%s，调整 R²=%s。" % (
                t, reg.get("complete_case_n"), reg.get("excluded_incomplete_rows"),
                fnum(reg.get("r_squared")), fnum(reg.get("adjusted_r_squared"))))
    lines.append("\n## 数据库查询与图表\n")
    lines.append("- SQL：共 %s 条，成功 %s，失败 %s；逐字 SQL 与结果见 `sql_results.json`。" % (
        metrics.get("sql", {}).get("n_queries"), metrics.get("sql", {}).get("n_ok"),
        metrics.get("sql", {}).get("n_failed")))
    if figspec.get("status") == "ok":
        lines.append("- 图表：%s（%s），误差=%s，绑定 %s，文件 %s。" % (
            figspec["chart_type"], figspec["selection_rationale"], figspec["error_representation"],
            ", ".join("`%s`" % k for k in figspec.get("bound_metric_keys", [])),
            ", ".join("`%s`" % f for f in figspec.get("files", []))))
    lines.append("\n## 不确定性与失败状态\n")
    for u in state.get("uncertainty", []):
        lines.append("- [%s] %s" % (u.get("type", "general"), u.get("detail")))
    for fl in state.get("failures", []):
        lines.append("- 失败[%s] %s" % (fl.get("stage", "unknown"), fl.get("error") or fl.get("sql", "")))
    if not state.get("failures"):
        lines.append("- 无执行失败。")
    lines.append("\n> 核验结果：`verification.json` — %s；状态 `result.json.status`。所有数字来自 `metrics.json`，可独立重算。" %
                 state.get("verification_summary", "见 verification.json"))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    st = run(a.work, a.out)
    print(json.dumps({"stage": "report", "bytes": st.get("report_bytes")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
