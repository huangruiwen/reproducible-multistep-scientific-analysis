#!/usr/bin/env python3
"""Stage 3: descriptive + inferential statistics, assumption checks, SQL queries."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

ALPHA = 0.05


def read_cleaned(path):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def describe(vals):
    v = [x for x in vals if x is not None and math.isfinite(x)]
    n = len(v)
    q1, med, q3 = C.quantile(v, 0.25), C.quantile(v, 0.5), C.quantile(v, 0.75)
    return {"n": n, "mean": C.mean(v), "sd": C.sd(v, 1), "min": min(v) if v else None,
            "q1": q1, "median": med, "q3": q3, "max": max(v) if v else None,
            "iqr": (q3 - q1) if (q1 is not None and q3 is not None) else None}


def numeric_columns(rows, headers):
    return [h for h in headers if h.startswith("__num_") and any(r.get(h, "") not in ("", None) for r in rows)]


def infer_group_column(headers, raw_headers, rules, rows):
    g = rules.get("group_by")
    if isinstance(g, list):
        g = g[0] if g else None
    if isinstance(g, str) and g in raw_headers:
        return g
    cands = []
    for h in raw_headers:
        if h.startswith("__") or h in ("row_id", "source_row_id") or h == rules.get("primary_key"):
            continue
        vals = [str(r.get(h, "")).strip() for r in rows]
        levels = [x for x in dict.fromkeys(vals) if x]
        if 2 <= len(levels) <= 12:
            counts = [vals.count(x) for x in levels]
            balance = min(counts) / max(counts) if max(counts) else 0
            cands.append((balance, -len(levels), len(levels), h, levels))
    if not cands:
        return None
    cands.sort(reverse=True)
    return cands[0][3]


def tukey_from_scipy(groups_dict, alpha=ALPHA):
    try:
        import scipy.stats as st
        names = list(groups_dict.keys())
        arrays = [groups_dict[k] for k in names]
        res = st.tukey_hsd(*arrays)
        out = []
        pmat = res.pvalue
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a, b = groups_dict[names[i]], groups_dict[names[j]]
                diff = C.mean(a) - C.mean(b)
                out.append({"group_a": names[i], "group_b": names[j], "mean_diff": diff,
                            "p_value": float(pmat[i][j]), "p_adjusted": float(pmat[i][j]),
                            "method": "tukey_hsd", "significant": float(pmat[i][j]) < alpha})
        return out
    except Exception:
        return None


def run_group_inference(groups_dict, target, rules, group_by=None):
    names = list(groups_dict.keys())
    gs = [groups_dict[k] for k in names]
    sizes = {k: len(v) for k, v in groups_dict.items()}
    pol = C.load_policy()
    st_cfg = pol["statistics"]
    alpha = float(st_cfg.get("alpha", ALPHA))
    normality = {k: C.normality_test(v) for k, v in groups_dict.items()}
    levene = C.levene_test(gs)
    all_normal = all(normality[k].get("p_value") is not None and normality[k]["p_value"] >= alpha
                     for k in names)
    min_n = min(sizes.values())
    equal_var = levene.get("p_value") is not None and levene["p_value"] >= alpha
    parametric = all_normal and min_n >= 3
    rationale = []
    if min_n < 3:
        rationale.append("至少一个分组样本量<3，仅做描述统计")
    if not all_normal:
        rationale.append("至少一组正态性检验 p<%.2f（%s），改用非参数方法" %
                         (alpha, ";".join("%s=%s" % (k, normality[k]["method"]) for k in names)))
    if not equal_var:
        rationale.append("方差齐性检验 p<%.2f（%s），参数路线采用 Welch 校正" % (alpha, levene["method"]))
    if parametric:
        rationale.append("各组样本量>=3 且未拒绝正态性，采用参数检验")
    if any((normality[k].get("n") or 0) < 20 for k in names):
        rationale.append("存在 n<20 的分组，正态性检验功效有限，结论仅作参考并在不确定性中标注")

    selection = {"target": target, "group_column": group_by,
                 "group_levels": names, "group_sizes": sizes,
                 "assumptions": {"normality": normality, "variance_homogeneity": levene,
                                 "min_group_n": min_n, "independence": "assumed_from_case_design_unverifiable_from_table"},
                 "parametric_route": parametric, "equal_variance": equal_var,
                 "method": None, "rationale": "；".join(rationale) or "默认参数路线"}

    inference = {"target": target, "omnibus": None, "posthoc": [], "pairwise": [], "sensitivity": {}}
    if len(names) >= 3 and min_n >= 2:
        par = C.anova_one_way(gs)
        nonpar = C.kruskal_wallis(gs)
        res = par if parametric else nonpar
        method = "one_way_anova" if parametric else "kruskal_wallis"
        selection["method"] = method
        inference["omnibus"] = {"method": method, **res}
        inference["sensitivity"] = {
            "parametric_one_way_anova": {"statistic": par.get("statistic"), "p_value": par.get("p_value"),
                                         "eta_squared": par.get("eta_squared"), "reason": par.get("reason")},
            "nonparametric_kruskal_wallis": {"statistic": nonpar.get("statistic"), "p_value": nonpar.get("p_value"),
                                             "epsilon_squared": nonpar.get("epsilon_squared"), "reason": nonpar.get("reason")},
            "conclusion_agreement": ((par.get("p_value") is None or nonpar.get("p_value") is None) or
                                     ((par["p_value"] < alpha) == (nonpar["p_value"] < alpha))),
        }
        if res.get("p_value") is not None and res["p_value"] < alpha and len(names) <= st_cfg.get("max_groups_for_posthoc", 12):
            if parametric:
                ph = tukey_from_scipy(groups_dict, alpha)
                if ph is not None:
                    inference["posthoc"] = ph
                    selection["posthoc_method"] = "tukey_hsd"
                else:
                    inference["posthoc"] = _pairwise_holm(groups_dict, parametric and equal_var, alpha)
                    selection["posthoc_method"] = "pairwise_welch_t_holm"
            else:
                inference["posthoc"] = _pairwise_holm(groups_dict, False, alpha)
                selection["posthoc_method"] = "pairwise_mann_whitney_holm"
    elif len(names) == 2 and min_n >= 2:
        par = C.welch_t(gs[0], gs[1])
        nonpar = C.mann_whitney_u(gs[0], gs[1])
        res = par if parametric else nonpar
        method = "welch_t" if parametric else "mann_whitney_u"
        selection["method"] = method
        inference["omnibus"] = {"method": method, "groups": names, **res}
        inference["sensitivity"] = {
            "parametric_welch_t": {"statistic": par.get("statistic"), "p_value": par.get("p_value"),
                                   "cohens_d": par.get("cohens_d"), "reason": par.get("reason")},
            "nonparametric_mann_whitney_u": {"statistic": nonpar.get("statistic"), "p_value": nonpar.get("p_value"),
                                             "rank_biserial": nonpar.get("rank_biserial"), "reason": nonpar.get("reason")},
            "conclusion_agreement": ((par.get("p_value") is None or nonpar.get("p_value") is None) or
                                     ((par["p_value"] < alpha) == (nonpar["p_value"] < alpha))),
        }
        inference["pairwise"] = [{"group_a": names[0], "group_b": names[1], **res,
                                  "p_adjusted": res.get("p_value"), "correction": "none_single_test"}]
    else:
        selection["method"] = "descriptive_only"
        inference["omnibus"] = {"method": "descriptive_only", "reason": "insufficient_groups_or_n"}
    if inference["sensitivity"] and inference["sensitivity"].get("conclusion_agreement") is False:
        rationale.append("参数与非参数路线结论不一致，已在 sensitivity 中并列给出，需谨慎解释")
    selection["rationale"] = "；".join(rationale) or "默认参数路线"
    return inference, selection


def _pairwise_holm(groups_dict, welch, alpha):
    names = list(groups_dict.keys())
    pairs, pvals = [], []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = groups_dict[names[i]], groups_dict[names[j]]
            res = C.welch_t(a, b) if welch else C.mann_whitney_u(a, b)
            pairs.append({"group_a": names[i], "group_b": names[j],
                          "mean_diff": (C.mean(a) - C.mean(b)) if welch else None, **res})
            pvals.append(res.get("p_value"))
    adj = C.holm_adjust(pvals)
    for p, a in zip(pairs, adj):
        p["p_adjusted"] = a
        p["correction"] = "holm"
        p["significant"] = (a is not None and a < alpha)
    return pairs


def sql_queries(input_dir, rules, task_text):
    inp = Path(input_dir)
    dbs = [p for p in C.list_input_files(inp) if p.suffix.lower() in (".db", ".sqlite", ".sqlite3")]
    results = []
    explicit = list(rules.get("queries", []))
    for db in dbs:
        try:
            headers, rows, meta = C.read_sqlite(db)
        except Exception as exc:
            results.append({"database": str(db.relative_to(inp)).replace("\\", "/"),
                            "sql": "CONNECT", "status": "failed", "error": str(exc)})
            continue
        rel = str(db.relative_to(inp)).replace("\\", "/")
        entries = []
        for sql in explicit:
            entries.append(sql)
        # default introspection + count queries
        for tbn, info in meta.get("objects", {}).items():
            entries.append('SELECT COUNT(*) AS n_rows FROM "%s"' % tbn.replace('"', '""'))
            numcols = [c["name"] for c in info.get("columns", [])
                       if any(k in str(c.get("declared_type", "")).upper() for k in ("INT", "REAL", "FLOA", "DOUB", "NUM"))]
            if numcols:
                cols = ", ".join('AVG("%s") AS avg_%s, MIN("%s") AS min_%s, MAX("%s") AS max_%s'
                                 % (c.replace('"', '""'), c, c.replace('"', '""'), c, c.replace('"', '""'), c)
                                 for c in numcols[:5])
                entries.append('SELECT %s FROM "%s"' % (cols, tbn.replace('"', '""')))
        for sql in dict.fromkeys(entries):
            try:
                h, r, m = C.read_sqlite(db, query=sql)
                results.append({"database": rel, "sql": sql, "status": "ok",
                                "columns": h, "row_count": len(r), "rows": r[:200],
                                "truncated": len(r) > 200, "source": "explicit_rule_or_task" if sql in explicit else "auto_introspection"})
            except Exception as exc:
                results.append({"database": rel, "sql": sql, "status": "failed", "error": str(exc),
                                "source": "explicit_rule_or_task" if sql in explicit else "auto_introspection"})
    return results


def run(input_dir, work_dir, out_dir):
    work, out = Path(work_dir), Path(out_dir)
    state = C.load_json(work / "pipeline_state.json", {}) or {}
    rules = C.load_json(work / "rules.json", {}) or {}
    cleaned_files = state.get("cleaned_files", {})
    metrics = {"tables": {}, "groups": {}, "overall": {}, "by_group": {},
               "inference": {}, "correlations": {}, "regression": {}, "sql": {}, "counts": {}}
    methodology = {
        "mean_sd": "sample mean, sample sd with ddof=1",
        "quantiles": "R-7 linear interpolation",
        "alpha": ALPHA,
        "multiple_comparison_correction": "holm (or Tukey HSD when scipy available)",
        "backend": "scipy" if _has_scipy() else "stdlib",
        "sql_mode": "read-only URI",
    }
    selections = {}
    failures = list(state.get("failures", []))
    uncertainty = list(state.get("uncertainty", []))

    ordered_tables = list(cleaned_files.keys())
    primary = state.get("primary_table")
    if primary in ordered_tables:
        ordered_tables.remove(primary)
        ordered_tables.insert(0, primary)
    for tname in ordered_tables:
        fname = cleaned_files[tname]
        rows = read_cleaned(out / fname)
        headers = list(rows[0].keys()) if rows else []
        raw_headers = [h for h in headers if not (h.startswith("__") or h.startswith("flag_") or h in ("row_id", "source_row_id"))]
        ncols = numeric_columns(rows, headers)
        metrics["tables"][tname] = {"n_rows": len(rows), "raw_columns": raw_headers,
                                    "numeric_columns": [h[6:] for h in ncols]}
        overall = {h[6:]: describe([_f(r.get(h)) for r in rows]) for h in ncols}
        categorical = {}
        for h in raw_headers:
            vals = [str(r.get(h, "")).strip() for r in rows if str(r.get(h, "")).strip()]
            levels = {}
            for v in dict.fromkeys(vals):
                levels[v] = vals.count(v)
            categorical[h] = {"n_unique": len(levels), "levels": dict(list(levels.items())[:30]),
                              "truncated": len(levels) > 30}
        metrics["overall"][tname] = {"numeric": overall, "categorical": categorical}

        gcol = infer_group_column(headers, raw_headers, rules, rows)
        target = rules.get("target")
        if target not in raw_headers:
            # choose numeric column with largest variance as default target
            cands = [(overall[h[6:]]["sd"] or 0, h[6:]) for h in ncols]
            cands.sort(reverse=True)
            target = cands[0][1] if cands else None
        if gcol and target and target in overall:
            byg = defaultdict(list)
            for r in rows:
                v = _f(r.get("__num_" + target))
                if v is not None:
                    byg[str(r.get(gcol, "")).strip()].append(v)
            groups_dict = {k: v for k, v in sorted(byg.items()) if k}
            metrics["groups"][tname] = {"group_column": gcol, "target": target,
                                        "levels": {k: describe(v) for k, v in groups_dict.items()}}
            metrics["by_group"][tname] = {target: {k: describe(v) for k, v in groups_dict.items()}}
            inf, sel = run_group_inference(groups_dict, target, rules, gcol)
            metrics["inference"][tname] = inf
            selections[tname] = sel
            if sel.get("assumptions", {}).get("min_group_n", 99) < 20:
                uncertainty.append({"table": tname, "type": "small_sample",
                                    "detail": "最小分组 n=%s < 20，正态性与方差齐性检验功效有限；已并列给出参数/非参数结果" %
                                              sel["assumptions"]["min_group_n"]})
            if inf.get("sensitivity", {}).get("conclusion_agreement") is False:
                uncertainty.append({"table": tname, "type": "method_sensitivity",
                                    "detail": "参数与非参数路线在 alpha=0.05 下结论不一致，请结合效应量与样本量解释"})
            if not sel.get("equal_variance", True):
                uncertainty.append({"table": tname, "type": "heteroscedasticity",
                                    "detail": "方差齐性检验未通过，参数路线已采用 Welch 校正并以非参数结果复核"})
        else:
            selections[tname] = {"method": "descriptive_only", "rationale": "no suitable group column or target",
                                 "group_column": gcol, "target": target}

        # Correlations on numeric columns
        ncols_cap = ncols[:25]
        corr = {}
        for i, hx in enumerate(ncols_cap):
            for hy in ncols_cap[i + 1:]:
                x = [_f(r.get(hx)) for r in rows]
                y = [_f(r.get(hy)) for r in rows]
                p = C.pearson(x, y)
                s = C.spearman(x, y)
                key = hx[6:] + " ~ " + hy[6:]
                corr[key] = {"pearson_r": p.get("r"), "pearson_p": p.get("p_value"), "n": p.get("n"),
                             "spearman_rho": s.get("rho"), "spearman_p": s.get("p_value")}
        top = sorted((abs(v["pearson_r"] or 0), k) for k, v in corr.items())[:10]
        metrics["correlations"][tname] = {"pairs": corr, "strongest": [k for _, k in top]}

        # OLS regression: complete-case target ~ numeric predictors + categorical dummies (no imputation)
        predictors = [h[6:] for h in ncols if h != "__num_" + target][:12]
        dummy_specs = []
        for h in raw_headers:
            if h in ("row_id", "source_row_id", target, rules.get("primary_key")) or h in predictors:
                continue
            levels = list(dict.fromkeys(str(r.get(h, "")).strip() for r in rows if str(r.get(h, "")).strip()))
            if 2 <= len(levels) <= 8:
                for lv in levels[1:]:
                    dummy_specs.append((h, lv, levels[0]))
                    predictors.append(f"{h}={lv}")
            if len(predictors) >= 20:
                break
        pairs = []
        if target and predictors:
            for r in rows:
                yy = _f(r.get("__num_" + target))
                xx, ok = [], True
                for p in predictors:
                    if "=" not in p:
                        v = _f(r.get("__num_" + p))
                        if v is None:
                            ok = False
                            break
                        xx.append(v)
                    else:
                        col, lv = p.split("=", 1)
                        xx.append(1.0 if str(r.get(col, "")).strip() == lv else 0.0)
                if ok and yy is not None:
                    pairs.append(([1.0] + xx, yy))
        if len(pairs) > len(predictors) + 2:
            reg = C.ols_regression([p[0] for p in pairs], [p[1] for p in pairs])
            reg["target"] = target
            reg["predictors"] = predictors
            reg["categorical_reference_levels"] = {h: ref for h, _, ref in dummy_specs}
            reg["complete_case_n"] = len(pairs)
            reg["excluded_incomplete_rows"] = len(rows) - len(pairs)
            reg["missing_policy"] = "complete_case_no_imputation"
            metrics["regression"][tname] = reg
        else:
            metrics["regression"][tname] = {"reason": "insufficient_complete_cases_or_predictors",
                                            "target": target, "complete_case_n": len(pairs)}

    sql = sql_queries(input_dir, rules, state.get("task_text", ""))
    metrics["sql"] = {"n_queries": len(sql), "n_ok": sum(1 for q in sql if q["status"] == "ok"),
                      "n_failed": sum(1 for q in sql if q["status"] == "failed"), "results": sql}
    C.write_csv(out / "sql_results.csv", ["database", "status", "row_count", "sql", "error"],
                [[q.get("database"), q.get("status"), q.get("row_count"), q.get("sql"), q.get("error")]
                 for q in sql])
    metrics["counts"] = {k: v.get("clean_rows") for k, v in state.get("cleaning_ledger", {}).items()}
    C.dump_json(out / "metrics.json", metrics)
    C.dump_json(out / "methodology.json", methodology)
    C.dump_json(out / "test_selection.json", selections)
    C.dump_json(out / "sql_results.json", sql)

    for q in sql:
        if q["status"] == "failed":
            failures.append({"stage": "analyze", "sql": q["sql"], "error": q["error"]})
    uncertainty.append({"type": "independence", "detail": "分组观测独立性依据案例设计假定，无法仅由表格自动验证"})
    uncertainty.append({"type": "no_imputation", "detail": "未授权缺失/异常一律保留原值并标记，未做填补、盖帽或静默删行"})
    state.update({"stage": "analyze", "methodology": methodology,
                  "n_sql_ok": metrics["sql"]["n_ok"], "n_sql_failed": metrics["sql"]["n_failed"],
                  "failures": failures, "uncertainty": uncertainty})
    C.dump_json(work / "pipeline_state.json", state)
    return state


def _f(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _has_scipy():
    try:
        import scipy  # noqa: F401
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    st = run(a.input, a.work, a.out)
    print(json.dumps({"stage": "analyze", "tables": list(st.get("cleaned_files", {}).keys()),
                      "sql_ok": st.get("n_sql_ok"), "sql_failed": st.get("n_sql_failed")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
