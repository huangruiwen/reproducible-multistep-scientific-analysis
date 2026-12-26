#!/usr/bin/env python3
"""Contract-first result.json: skeleton before work, semantic binding after work."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def extract_contract(case):
    spec = case.get("output_contract") or case.get("outputContract")
    fields = {}
    if isinstance(spec, dict):
        if "fields" in spec and isinstance(spec["fields"], (dict, list)):
            return extract_contract({"output_contract": spec["fields"]})
        if "properties" in spec and isinstance(spec["properties"], dict):
            return {str(k): v for k, v in spec["properties"].items()}
        return {str(k): v for k, v in spec.items()}
    if isinstance(spec, list):
        for item in spec:
            if isinstance(item, str):
                fields[item] = {"type": "string"}
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if name:
                    fields[str(name)] = item
    return fields


def extract_case_id(case):
    for k in ("case_id", "caseId", "caseID", "id"):
        if isinstance(case.get(k), (str, int)) and str(case.get(k)).strip():
            return str(case[k])
    for parent in ("case", "metadata", "meta", "input"):
        sub = case.get(parent)
        if isinstance(sub, dict):
            for k in ("case_id", "caseId", "caseID", "id"):
                if isinstance(sub.get(k), (str, int)) and str(sub.get(k)).strip():
                    return str(sub[k])
    return None


def placeholder_for(name, schema):
    t = ""
    if isinstance(schema, dict):
        t = str(schema.get("type") or "").lower()
    elif isinstance(schema, str):
        t = schema.lower()
    if "array" in t or "list" in t:
        return []
    if "object" in t or "dict" in t:
        return {}
    if "num" in t or "int" in t or "float" in t:
        return None
    if "bool" in t:
        return False
    if "str" in t or "path" in t:
        return ""
    return None


def _hint_text(name, schema, out_dir):
    desc = ""
    if isinstance(schema, dict):
        desc = " ".join(str(schema.get(k, "")) for k in ("description", "desc", "type", "path", "example", "format"))
    elif isinstance(schema, str):
        desc = schema
    return (str(name) + " " + desc).lower()


def catalog(state, out_dir, metrics, ledger, verification):
    out = Path(out_dir)
    cleaned = state.get("cleaned_files", {})
    first_clean = cleaned.get(state.get("primary_table")) or (next(iter(cleaned.values())) if cleaned else None)
    files = sorted(str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file()
                   and p.name != "result.json")
    figspec = C.load_json(out / "figure_spec.json", {}) or {}
    fig_file = (figspec.get("files") or [None])[0]
    summary = {
        "tables": list(cleaned.keys()),
        "rows_by_table": {k: v.get("clean_rows") for k, v in ledger.items()},
        "raw_rows_by_table": {k: v.get("raw_rows") for k, v in ledger.items()},
        "removed_duplicate_rows": sum(v.get("duplicate_rows_removed", 0) for v in ledger.values()),
        "missing_cells": sum(v.get("missing_cells", 0) for v in ledger.values()),
        "flagged_outliers": sum(v.get("flagged_outlier_cells", 0) for v in ledger.values()),
        "sql_queries_ok": metrics.get("sql", {}).get("n_ok", 0),
        "sql_queries_failed": metrics.get("sql", {}).get("n_failed", 0),
        "omnibus_tests": {k: v.get("omnibus", {}).get("method") for k, v in metrics.get("inference", {}).items()},
        "omnibus_p_values": {k: v.get("omnibus", {}).get("p_value") for k, v in metrics.get("inference", {}).items()},
        "regression_r_squared": {k: v.get("r_squared") for k, v in metrics.get("regression", {}).items()},
    }
    sm = summary
    first_table = state.get("primary_table") or (summary["tables"][0] if summary["tables"] else None)
    scalar_map = {
        "p_value": (sm["omnibus_p_values"] or {}).get(first_table),
        "anova_p_value": (sm["omnibus_p_values"] or {}).get(first_table),
        "omnibus_p_value": (sm["omnibus_p_values"] or {}).get(first_table),
        "test_p_value": (sm["omnibus_p_values"] or {}).get(first_table),
        "test_method": (sm["omnibus_tests"] or {}).get(first_table),
        "r_squared": (sm["regression_r_squared"] or {}).get(first_table),
        "n_rows": sm["rows_by_table"].get(first_table),
        "rows_clean": sm["rows_by_table"].get(first_table),
        "rows_raw": sm["raw_rows_by_table"].get(first_table),
        "removed_duplicate_rows": sm["removed_duplicate_rows"],
        "missing_count": sm["missing_cells"],
        "missing_cells": sm["missing_cells"],
        "outlier_count": sm["flagged_outliers"],
        "outlier_flags": sm["flagged_outliers"],
        "sql_query_count": sm["sql_queries_ok"],
        "sql_ok": sm["sql_queries_ok"],
        "sql_failed": sm["sql_queries_failed"],
    }
    return {
        "case_id": state.get("case_id"),
        "status": state.get("final_status", "partial"),
        "summary": summary,
        "scalar_map": scalar_map,
        "artifacts": files,
        "sources": state.get("input_inventory", []),
        "uncertainty": state.get("uncertainty", []),
        "change_records": [
            {"stage": "ingest", "action": "raw_snapshot_and_inventory", "count": len(state.get("input_inventory", []))},
            {"stage": "clean", "action": "conservative_cleaning", "count": state.get("n_change_log", 0),
             "detail": "see change_log.csv and cleaning_ledger.json"},
            {"stage": "analyze", "action": "descriptive_and_inferential_statistics", "detail": "see methodology.json"},
            {"stage": "visualize", "action": "chart_selection_and_render", "detail": figspec.get("chart_type")},
            {"stage": "report", "action": "single_source_number_backfill", "detail": "see report.md"},
            {"stage": "verify", "action": "independent_recomputation", "detail": verification.get("summary")},
        ],
        "failures": state.get("failures", []),
        "pipeline_steps": state.get("pipeline_steps", []),
        "quality_checks": verification.get("checks", {}),
        "cleaned_table": first_clean,
        "cleaning_ledger": "cleaning_ledger.json",
        "rules": "rules.json",
        "change_log": "change_log.csv",
        "issues": "issues.csv",
        "outliers": "outliers.csv",
        "conflicts": "conflicts.csv",
        "distribution_impact": "distribution_impact.json",
        "data_dictionary": "data_dictionary.json",
        "input_inventory": "input_inventory.json",
        "metrics": "metrics.json",
        "descriptive": metrics.get("overall", {}),
        "inference": metrics.get("inference", {}),
        "test_selection": "test_selection.json",
        "methodology": "methodology.json",
        "correlations": metrics.get("correlations", {}),
        "regression": metrics.get("regression", {}),
        "sql_results": "sql_results.json",
        "figure": fig_file,
        "figure_spec": "figure_spec.json",
        "report": "report.md",
        "answer": "answer.md",
        "verification": "verification.json",
        "evidence_manifest": "evidence_manifest.json",
        "missing_summary": "missing_summary.json",
        "summary_object": summary,
    }


def bind_field(name, schema, cat, out_dir, aliases):
    key = aliases.get(str(name).lower())
    if key and key in cat:
        v = cat[key]
        if v not in (None, "", [], {}):
            return v, "exact_alias"
    h = _hint_text(name, schema, out_dir)
    smap = cat.get("scalar_map", {})
    if str(name).lower() in smap and smap[str(name).lower()] is not None:
        return smap[str(name).lower()], "exact_scalar_metric"
    # semantic description matching
    rules = [
        (("report", "报告", ".md", "markdown"), "report"),
        (("figure", "chart", "plot", "图", ".png", ".svg", "visualization"), "figure"),
        (("sql", "query", "数据库", "查询"), "sql_results"),
        (("clean", "清洗", ".csv"), "cleaned_table"),
        (("rule", "规则"), "rules"),
        (("change_log", "变更", "账目", "改动"), "change_log"),
        (("outlier", "异常"), "outliers"),
        (("missing", "缺失"), "missing_summary"),
        (("duplicat", "重复"), "conflicts"),
        (("dictionary", "字段", "字典", "schema"), "data_dictionary"),
        (("verif", "核验", "check", "quality"), "verification"),
        (("evidence", "证据"), "evidence_manifest"),
        (("statistic", "统计", "descriptive", "描述"), "metrics"),
        (("test", "检验", "p_value", "hypothesis", "anova", "推断"), "inference"),
        (("correlat", "相关"), "correlations"),
        (("regress", "回归"), "regression"),
        (("uncertain", "不确定"), "uncertainty"),
        (("failure", "失败", "error"), "failures"),
        (("change_record", "变更记录"), "change_records"),
        (("source", "来源"), "sources"),
        (("inventory", "清单"), "input_inventory"),
    ]
    for kws, cat_key in rules:
        if any(kw in h for kw in kws) and cat_key in cat:
            v = cat[cat_key]
            if v not in (None, "", [], {}):
                return v, "description_semantic"
    # direct file name match
    for fname in cat.get("artifacts", []):
        stem = Path(fname).stem.lower()
        if stem == str(name).lower() or Path(fname).name.lower() == str(name).lower():
            return "output/" + fname, "artifact_name_match"
    # exact key in metrics
    if str(name) in cat:
        v = cat[str(name)]
        if v not in (None, "", [], {}):
            return v, "exact_key"
    return None, "unmapped"


def skeleton(case, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    spec = extract_contract(case)
    res = {"case_id": extract_case_id(case), "status": "in_progress"}
    for k in spec:
        if k not in res:
            res[k] = placeholder_for(k, spec[k])
    res["contract_fields"] = list(spec.keys())
    C.dump_json(out / "result.json", res)
    return res


FILE_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:csv|tsv|json|md|txt|png|svg)", re.I)


def ensure_contract_files(case, out_dir, cat, state=None):
    """If the contract or task.md names explicit filenames, provide real copies of matching artifacts."""
    out = Path(out_dir)
    spec = extract_contract(case)
    created = C.load_json(out / "artifact_aliases.json", []) or []
    task_text = (state or {}).get("task_text", "")
    for name, schema in spec.items():
        desc = _hint_text(name, schema, out_dir)
        candidates = FILE_RE.findall(str(name) + " " + (
            str(schema.get("description", "")) if isinstance(schema, dict) else str(schema)) + " " + str(task_text))
        for fn in dict.fromkeys(candidates):
            fn = fn.strip()
            if (out / fn).exists() or fn == "result.json":
                continue
            key = None
            for kws, cat_key in [
                (("report", "报告", ".md"), "report"),
                (("figure", "chart", "plot", "图", ".png", ".svg"), "figure"),
                (("sql", "query", "查询"), "sql_results"),
                (("clean", "清洗", ".csv"), "cleaned_table"),
                (("outlier", "异常"), "outliers"),
                (("rule", "规则"), "rules"),
                (("change", "账目", "变更"), "change_log"),
                (("stat", "统计", "metric"), "metrics"),
                (("verif", "核验", "check"), "verification"),
                (("dict", "字典"), "data_dictionary"),
            ]:
                if any(kw in desc.lower() for kw in kws):
                    key = cat_key
                    break
            src_name = cat.get(key) if key else None
            if not src_name or "/" in str(src_name):
                # fallback by extension / unique produced file
                ext = Path(fn).suffix.lower()
                pool = [p for p in cat.get("artifacts", []) if Path(p).suffix.lower() == ext]
                src_name = pool[0] if pool else None
            if src_name and (out / src_name).exists() and (out / src_name).is_file():
                import shutil
                shutil.copy2(out / src_name, out / fn)
                created.append({"requested": fn, "copied_from": src_name, "contract_field": name})
    if created:
        C.dump_json(out / "artifact_aliases.json", created)
    return created


def finalize(case, state, out_dir, metrics=None, ledger=None, verification=None):
    out = Path(out_dir)
    pol = C.load_policy()
    aliases = pol["contract"]["semantic_aliases"]
    metrics = metrics or C.load_json(out / "metrics.json", {}) or {}
    ledger = ledger or C.load_json(out / "cleaning_ledger.json", {}) or {}
    verification = verification or C.load_json(out / "verification.json", {}) or {}
    cat = catalog(state, out_dir, metrics, ledger, verification)
    created = ensure_contract_files(case, out_dir, cat, state)
    if created:
        state.setdefault("change_records", [])
        state["artifact_aliases"] = created
        cat = catalog(state, out_dir, metrics, ledger, verification)
    spec = extract_contract(case)
    if cat.get("case_id") is None:
        cat["case_id"] = extract_case_id(case)

    result = {k: cat.get(k) for k in ("case_id", "status", "summary", "artifacts", "sources",
                                      "uncertainty", "change_records", "failures",
                                      "pipeline_steps", "quality_checks")}
    sm = cat["summary_object"]
    result["summary"] = (
        "case=%s; tables=%s; rows=%s; removed_duplicates=%s; missing_cells=%s; outliers_flagged=%s; "
        "tests=%s; sql_ok=%s; status=%s"
        % (cat.get("case_id"), ",".join(sm["tables"]), sm["rows_by_table"], sm["removed_duplicate_rows"],
           sm["missing_cells"], sm["flagged_outliers"], sm["omnibus_tests"], sm["sql_queries_ok"],
           result.get("status"))
    )
    result["summary_metrics"] = sm
    bindings, unmapped, reasons = {}, [], {}
    for k, schema in spec.items():
        if k in ("case_id", "status", "summary", "artifacts", "sources", "uncertainty",
                 "change_records", "failures", "pipeline_steps", "quality_checks"):
            bindings[k] = "reserved_meta_field"
            continue
        val, how = bind_field(k, schema, cat, out_dir, aliases)
        if how == "unmapped":
            result[k] = placeholder_for(k, schema)
            unmapped.append(k)
            reasons[k] = "no verified mapping from output_contract field '%s' to a produced artifact; null retained" % k
        else:
            result[k] = val
            bindings[k] = how
    result["contract_fields"] = list(spec.keys())
    result["contract_field_bindings"] = bindings
    aliases_used = C.load_json(out / "artifact_aliases.json", []) or []
    if aliases_used:
        result["artifact_aliases"] = aliases_used
    result["output_contract_unmapped"] = unmapped
    if reasons:
        result["null_reasons"] = reasons
    if unmapped and pol["contract"].get("force_partial_on_unresolved", True):
        if result["status"] in ("success", "success_with_warnings"):
            result["status"] = "partial"
    C.dump_json(out / "result.json", result)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["skeleton", "finalize"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--state", default="/app/work/pipeline_state.json")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    case = C.load_json(a.case, {}) or {}
    if a.mode == "skeleton":
        r = skeleton(case, a.out)
    else:
        r = finalize(case, C.load_json(a.state, {}) or {}, a.out)
    print(json.dumps({"status": r.get("status"), "case_id": r.get("case_id"),
                      "contract_fields": len(r.get("contract_fields", []))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
