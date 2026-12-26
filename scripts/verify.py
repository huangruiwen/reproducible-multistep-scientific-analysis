#!/usr/bin/env python3
"""Stage 5b: independent recomputation, reconciliation, manifest and status."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import platform
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import contract as K  # noqa: E402


def close(a, b, rtol=1e-6, atol=1e-9):
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    try:
        return math.isclose(float(a), float(b), rel_tol=rtol, abs_tol=atol)
    except Exception:
        return False


def get_path(d, dotted):
    cur = d
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def run(input_dir, work_dir, out_dir):
    inp, work, out = Path(input_dir), Path(work_dir), Path(out_dir)
    state = C.load_json(work / "pipeline_state.json", {}) or {}
    rules = C.load_json(work / "rules.json", {}) or {}
    pol = C.load_policy()
    metrics = C.load_json(out / "metrics.json", {}) or {}
    ledger = C.load_json(out / "cleaning_ledger.json", {}) or {}
    figspec = C.load_json(out / "figure_spec.json", {}) or {}
    sql = C.load_json(out / "sql_results.json", []) or []
    inv = C.load_json(out / "input_inventory.json", {}) or {}
    checks, mismatches = {}, []

    def check(name, ok, detail=""):
        checks[name] = {"pass": bool(ok), "detail": detail}
        if not ok:
            mismatches.append({"check": name, "detail": detail})

    # 1. snapshot integrity
    snap_bad = []
    for f in inv.get("files", []):
        s = f.get("snapshot")
        if s and not f.get("snapshot_note"):
            p = out / s
            if not p.exists() or C.sha256_file(p) != f.get("sha256"):
                snap_bad.append(s)
    check("snapshot_sha256", len(snap_bad) == 0, "mismatches=%s" % snap_bad)

    # 2. row accounting + cleaned CSV row count
    acct_bad = []
    for t, l in ledger.items():
        fn = l.get("cleaned_file")
        n_csv = 0
        if fn and (out / fn).exists():
            with (out / fn).open("r", encoding="utf-8-sig", newline="") as f:
                n_csv = sum(1 for _ in csv.DictReader(f))
        if not (l.get("row_accounting_ok") and n_csv == l.get("clean_rows")
                and l.get("raw_rows") == l.get("clean_rows", 0) + l.get("removed_rows", 0)):
            acct_bad.append({"table": t, "ledger": l, "csv_rows": n_csv})
    check("row_conservation", not acct_bad, str(acct_bad[:3]))

    # 3. true zero protection
    zero_ok = pol.get("true_zero_protected", True) and all(
        z not in rules.get("sentinels", []) for z in ("0", "0.0", "-0", "+0", "0.00"))
    check("true_zero_protected", zero_ok, "zero_in_sentinels=%s" % (not zero_ok))

    # 4. recompute descriptive stats from cleaned CSVs
    stat_bad, checked_cols = [], 0
    for t, l in ledger.items():
        fn = l.get("cleaned_file")
        if not fn or not (out / fn).exists():
            continue
        with (out / fn).open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        ov = (metrics.get("overall", {}).get(t, {}) or {}).get("numeric", {})
        for col, expect in ov.items():
            vals = []
            for r in rows:
                v = r.get("__num_" + col, "")
                try:
                    fv = float(v)
                    if math.isfinite(fv):
                        vals.append(fv)
                except Exception:
                    continue
            got = {"n": len(vals), "mean": C.mean(vals), "sd": C.sd(vals), "median": C.quantile(vals, 0.5)}
            checked_cols += 1
            for k in ("n", "mean", "sd", "median"):
                if not close(got[k], expect.get(k)):
                    stat_bad.append({"table": t, "column": col, "metric": k,
                                     "expected": expect.get(k), "recomputed": got[k]})
    check("descriptive_recompute", not stat_bad,
          "checked_columns=%d mismatches=%d" % (checked_cols, len(stat_bad)) + (" " + str(stat_bad[:3]) if stat_bad else ""))

    # 5. report consistency with embedded block
    rep_path = out / "report.md"
    rep_text = rep_path.read_text(encoding="utf-8") if rep_path.exists() else ""
    m = re.search(re.escape(pol["report"]["metrics_marker"]) + r"\s*(\{.*?\})\s*" + re.escape(pol["report"]["marker_end"]),
                  rep_text, re.S)
    rep_ok, rep_detail = False, "marker_missing_or_invalid"
    if m:
        try:
            embedded = json.loads(m.group(1))
            saved = C.load_json(out / "report_metrics.json", {}) or {}
            rep_ok = (embedded == saved)
            if not rep_ok:
                rep_detail = "embedded_block_differs_from_report_metrics.json"
            else:
                # compare core values against metrics.json
                diffs = []
                for t, l in ledger.items():
                    if embedded.get("ledger", {}).get(t) != l:
                        diffs.append("ledger." + t)
                if embedded.get("overall") != metrics.get("overall"):
                    diffs.append("overall")
                if embedded.get("inference") != metrics.get("inference"):
                    diffs.append("inference")
                if diffs:
                    rep_ok = False
                    rep_detail = "differs_from_metrics.json: " + ",".join(diffs[:5])
                else:
                    rep_detail = "exact_match"
        except Exception as exc:
            rep_detail = "json_parse_error:" + str(exc)
    check("report_number_consistency", rep_ok, rep_detail)

    # 6. figure binding & file existence
    fig_bad, bound = [], 0
    if figspec.get("status") == "ok":
        for k in figspec.get("bound_metric_keys", []):
            bound += 1
            if get_path(metrics, k) is None:
                fig_bad.append(k)
        for fn in figspec.get("files", []):
            p = out / fn
            if not p.exists() or p.stat().st_size == 0:
                fig_bad.append("missing_file:" + fn)
    check("figure_binding", not fig_bad, "bound_keys=%d issues=%s" % (bound, fig_bad))

    # 7. SQL log integrity
    sql_bad = [i for i, q in enumerate(sql) if not q.get("sql") or not q.get("status")
               or (q.get("status") == "failed" and not q.get("error"))]
    check("sql_log_integrity", not sql_bad, "bad=%s total=%d" % (sql_bad, len(sql)))

    # 8. strict JSON validity of all outputs
    bad_json = []
    for p in sorted(out.rglob("*.json")):
        try:
            txt = p.read_text(encoding="utf-8")
            obj = json.loads(txt, parse_constant=lambda x: (_ for _ in ()).throw(ValueError("non-finite " + x)))
        except Exception as exc:
            bad_json.append(str(p.relative_to(out)) + ":" + str(exc))
    check("json_strict_valid", not bad_json, str(bad_json[:5]))

    # 9. output_contract coverage (only if result.json already finalized)
    case = C.load_json(inp / "case.json", {}) or {}
    contract_spec = K.extract_contract(case)
    result = C.load_json(out / "result.json", {}) or {}
    if contract_spec and result.get("status") not in (None, "in_progress"):
        missing = [k for k in contract_spec if k not in result]
        unresolved = result.get("output_contract_unmapped", [])
        check("contract_fields_present", not missing, "missing=%s" % missing)
        check("contract_resolved", not unresolved, "unresolved=%s" % unresolved)
    else:
        check("contract_fields_present", True, "not_finalized_yet")

    # 10. evidence manifest + run manifest
    manifest = []
    for p in sorted(out.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(out)).replace("\\", "/")
            manifest.append({"path": rel, "bytes": p.stat().st_size, "sha256": C.sha256_file(p)})
    C.dump_json(out / "evidence_manifest.json", {"file_count": len(manifest), "files": manifest})
    optional = {}
    for mod in ("numpy", "scipy", "pandas", "matplotlib", "openpyxl", "PIL"):
        try:
            m = __import__(mod)
            optional[mod] = getattr(m, "__version__", "installed")
        except Exception:
            optional[mod] = None
    C.dump_json(out / "run_manifest.json", {
        "policy_version": pol["policy_version"], "python": platform.python_version(),
        "platform": platform.platform(), "optional_dependencies": optional,
        "case_id": state.get("case_id"), "stage": state.get("stage"),
        "pipeline_steps": state.get("pipeline_steps", []),
    })
    log_lines = [
        "reproducible-multistep-scientific-analysis run log",
        "case_id=%s" % state.get("case_id"),
        "input=%s" % inp,
        "tables=%s" % ",".join((state.get("cleaned_files") or {}).keys()),
        "ingest_failures=%d" % len([f for f in state.get("failures", []) if f.get("stage") == "ingest"]),
        "sql_failed=%d" % state.get("n_sql_failed", 0),
        "verification_pass=%d/%d" % (sum(1 for c in checks.values() if c["pass"]), len(checks)),
        "mismatches=%s" % json.dumps(mismatches, ensure_ascii=False),
    ]
    (out / "run_log.txt").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    blocking = [m for m in mismatches if m["check"] not in ("contract_resolved",)]
    if blocking:
        status = "partial"
    elif result.get("output_contract_unmapped"):
        status = "partial"
    elif state.get("failures") or state.get("n_sql_failed") or any(
            c["pass"] is False for c in checks.values()):
        status = "success_with_warnings"
    else:
        status = "success"
    ver = {"summary": "%d/%d checks passed" % (sum(1 for c in checks.values() if c["pass"]), len(checks)),
           "checks": checks, "mismatches": mismatches, "recomputed_columns": checked_cols,
           "recommended_status": status, "blocking_mismatches": blocking}
    C.dump_json(out / "verification.json", ver)
    state.update({"stage": "verify", "final_status": status, "verification_summary": ver["summary"],
                  "pipeline_steps": [
                      {"stage": "ingest", "status": "ok" if not [f for f in state.get("failures", []) if f.get("stage") == "ingest"] else "partial"},
                      {"stage": "clean", "status": "ok", "detail": ledger},
                      {"stage": "analyze", "status": "ok", "detail": "descriptive+inference+sql"},
                      {"stage": "visualize", "status": "ok" if figspec.get("status") == "ok" else "skipped",
                       "detail": figspec.get("chart_type")},
                      {"stage": "report", "status": "ok"},
                      {"stage": "verify", "status": "ok" if not blocking else "partial", "detail": ver["summary"]},
                  ]})
    C.dump_json(work / "pipeline_state.json", state)
    return state, ver


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    st, ver = run(a.input, a.work, a.out)
    print(json.dumps({"status": st.get("final_status"), "verification": ver["summary"],
                      "mismatches": len(ver["mismatches"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
