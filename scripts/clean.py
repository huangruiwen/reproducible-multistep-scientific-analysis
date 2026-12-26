#!/usr/bin/env python3
"""Stage 2: conservative cleaning with full row accounting and distribution impact."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def sentinel_map(rules, pol):
    m = {}
    for typ, vals in pol.get("missing_sentinels", {}).items():
        for v in vals:
            m[str(v).strip().casefold()] = typ
    for v in rules.get("sentinels", []):
        m[str(v).strip().casefold()] = "entry_missing"
    if pol.get("true_zero_protected", True):
        for z in ("0", "0.0", "+0", "-0", "0.00"):
            m.pop(z, None)
    return m


def missing_type(cell, smap, num_sentinels=None):
    raw = str(cell if cell is not None else "").strip()
    if raw == "":
        return "entry_missing"
    mt = smap.get(raw.casefold())
    if mt:
        return mt
    if num_sentinels:
        f, flag = C.parse_number(raw)
        if flag == "" and f in num_sentinels:
            return num_sentinels[f]
    return None


def qc_bounds_for(col, rules):
    qc = rules.get("qc_bounds", {}) or {}
    if col not in qc:
        return None
    spec = qc[col]
    if isinstance(spec, dict):
        return spec.get("min"), spec.get("max")
    if isinstance(spec, (list, tuple)) and len(spec) == 2:
        return spec[0], spec[1]
    return None


def outlier_bounds(vals, pol):
    op = pol.get("outliers", {})
    ans = {}
    if len(vals) >= pol.get("min_n_iqr", 4):
        q1, q3 = C.quantile(vals, 0.25), C.quantile(vals, 0.75)
        if q1 is not None and q3 is not None:
            k = float(op.get("iqr_k", 1.5))
            ans["iqr"] = (q1 - k * (q3 - q1), q3 + k * (q3 - q1), k)
    if len(vals) >= pol.get("min_n_mad", 5):
        med = C.quantile(vals, 0.5)
        if med is None:
            return ans
        dev = sorted(abs(v - med) for v in vals)
        mad = C.quantile(dev, 0.5)
        if mad and mad > 0:
            ans["mad"] = (med - (float(op.get("mad_threshold", 3.5)) / 0.6745) * mad,
                          med + (float(op.get("mad_threshold", 3.5)) / 0.6745) * mad,
                          float(op.get("mad_threshold", 3.5)))
    return ans


def run(work_dir, out_dir):
    work, out = Path(work_dir), Path(out_dir)
    tables = C.load_json(work / "tables.json", {}) or {}
    state = C.load_json(work / "pipeline_state.json", {}) or {}
    rules = C.load_json(work / "rules.json", {}) or {}
    pol = C.load_policy()
    smap = sentinel_map(rules, pol)
    num_sentinels = {}
    for k, v in smap.items():
        f, flag = C.parse_number(k)
        if flag == "":
            num_sentinels[f] = v
    op = rules.get("outlier_policy", pol["outliers"])
    dedupe = rules.get("dedupe", pol["dedupe"])
    allowed_drop = str(op.get("decision", "flag")).lower() in ("drop", "winsorize") and "outlier_policy" in rules.get("explicit_case_keys", [])

    change_log, issues, outliers, conflicts = [], [], [], []
    ledger, distribution, missing_summary = {}, {}, {}
    cleaned_files = {}

    for tname, t in tables.items():
        headers, rows = t["headers"], t["rows"]
        n_raw = len(rows)
        smap_t = dict(smap)
        # Column-level sentinels from QC dict if present
        pk = rules.get("primary_key")
        pk_idx = headers.index(pk) if pk in headers else None

        # 1. cell normalization + missing typing + numeric parse
        # only attempt numeric parsing on numeric-likely columns (>=90% nonblank parse)
        num_candidates = set()
        for j, h in enumerate(headers):
            nonblank = [str(r[j]).strip() for r in rows if j < len(r) and str(r[j]).strip()]
            if nonblank:
                ok = sum(1 for v in nonblank if C.parse_number(v)[1] == "")
                if ok / len(nonblank) >= 0.9:
                    num_candidates.add(h)
        parsed = []
        col_missing = defaultdict(lambda: defaultdict(int))
        for i, r in enumerate(rows, start=1):
            rec = {"source_row_id": i, "cells": {}, "raw": {}, "missing": {}, "num": {}, "parse_flag": {}}
            for j, h in enumerate(headers):
                orig = str(r[j]) if j < len(r) else ""
                val, changed, ev = C.normalize_text(orig, pol)
                if changed:
                    change_log.append({"table": tname, "row_id": i, "field": h, "before": orig,
                                       "after": val, "action": "text_normalize", "rule_id": "R_TEXT",
                                       "basis": ev or "whitespace/encoding", "reversible": True})
                mt = missing_type(val, smap_t, num_sentinels)
                if mt:
                    col_missing[h][mt] += 1
                    rec["missing"][h] = mt
                    rec["num"][h] = None
                    continue
                if h in num_candidates:
                    f, flag = C.parse_number(val)
                    if flag == "":
                        rec["num"][h] = f
                    elif val != "":
                        rec["parse_flag"][h] = flag
                        issues.append({"table": tname, "row_id": i, "field": h, "value": val,
                                       "type": "parse_error", "detail": flag})
                rec["cells"][h] = val
                if val != orig:
                    rec["raw"][h] = orig
            parsed.append(rec)
        missing_summary[tname] = {h: dict(col_missing[h]) for h in headers if col_missing[h]}

        # 2. duplicate detection (exact full row OR normalized primary key)
        key_groups = defaultdict(list)
        exact_groups = defaultdict(list)
        for rec in parsed:
            exact_key = tuple(C.normalize_key(rec["cells"].get(h, ""), pol) for h in headers)
            exact_groups[exact_key].append(rec)
            if pk_idx is not None:
                k = C.normalize_key(rec["cells"].get(pk, ""), pol)
                key_groups[k].append(rec)
        removed_ids = set()
        groups = key_groups if (pk_idx is not None and dedupe.get("scope") == "primary_key") else exact_groups
        for key, grp in groups.items():
            if len(grp) < 2:
                continue
            if pk_idx is not None and dedupe.get("scope") == "primary_key":
                # only remove if all non-key fields equivalent
                signatures = {tuple(sorted((h, C.normalize_key(rec["cells"].get(h, ""), pol))
                                           for h in headers if h != pk)) for rec in grp}
                if len(signatures) > 1:
                    for rec in grp:
                        conflicts.append({"table": tname, "key": key, "row_id": rec["source_row_id"],
                                          "needs_review": "yes", "reason": "same_primary_key_conflicting_values"})
                        issues.append({"table": tname, "row_id": rec["source_row_id"], "field": pk,
                                       "value": key, "type": "duplicate_key_conflict",
                                       "detail": "conflicting non-key values; all rows retained"})
                    continue
            keep = grp[0]
            for rec in grp[1:]:
                removed_ids.add(rec["source_row_id"])
                change_log.append({"table": tname, "row_id": rec["source_row_id"], "field": "*ROW*",
                                   "before": "row_present", "after": "removed_exact_duplicate",
                                   "action": "drop_duplicate", "rule_id": "R_DEDUPE",
                                   "basis": "duplicate_of_row_%d;scope=%s" % (keep["source_row_id"], dedupe.get("scope")),
                                   "reversible": True})
        kept = [rec for rec in parsed if rec["source_row_id"] not in removed_ids]

        # 3. outlier diagnostics (numeric columns)
        num_cols = [h for h in headers if sum(1 for rec in kept if h in rec["num"]) >= max(3, int(0.5 * len(kept)))]
        outlier_flags = defaultdict(lambda: defaultdict(list))
        for h in num_cols:
            vals = [rec["num"][h] for rec in kept if rec["num"].get(h) is not None]
            bounds = outlier_bounds(vals, pol)
            b = qc_bounds_for(h, rules)
            for rec in kept:
                v = rec["num"].get(h)
                if v is None:
                    continue
                reasons = []
                if b and ((b[0] is not None and v < float(b[0])) or (b[1] is not None and v > float(b[1]))):
                    reasons.append("qc_bounds")
                for method, (lo, hi, param) in bounds.items():
                    if v < lo or v > hi:
                        reasons.append("%s(k=%s,lo=%.6g,hi=%.6g)" % (method, param, lo, hi))
                if reasons and not allowed_drop:
                    outlier_flags[rec["source_row_id"]][h] = reasons
                    for rsn in reasons:
                        outliers.append({"table": tname, "row_id": rec["source_row_id"], "field": h,
                                         "value": v, "criterion": rsn, "decision": "flag",
                                         "basis": "explicit_qc" if rsn == "qc_bounds" else "diagnostic_only"})
                elif reasons and allowed_drop:
                    # Explicit authorization still recorded; conservative: flag, not silently drop
                    outlier_flags[rec["source_row_id"]][h] = reasons + ["authorized_decision=" + str(op.get("decision"))]
                    change_log.append({"table": tname, "row_id": rec["source_row_id"], "field": h,
                                       "before": v, "after": v, "action": "outlier_decision_logged",
                                       "rule_id": "R_OUTLIER", "basis": ";".join(reasons), "reversible": True})

        # 4. write cleaned CSV with derived audit columns
        derived = ["__missing_type", "__parse_flag", "__raw"]
        derived += ["__num_" + h for h in num_cols]
        derived += ["flag_" + h for h in num_cols]
        out_headers = ["row_id", "source_row_id"] + headers + derived
        out_rows = []
        for new_id, rec in enumerate(kept, start=1):
            miss = ";".join(f"{k}:{v}" for k, v in rec["missing"].items())
            pf = ";".join(f"{k}:{v}" for k, v in rec["parse_flag"].items())
            raw = json.dumps(rec["raw"], ensure_ascii=False, sort_keys=True) if rec["raw"] else ""
            row = [new_id, rec["source_row_id"]] + [rec["cells"].get(h, "") for h in headers] + [miss, pf, raw]
            row += ["" if h not in rec["num"] else rec["num"][h] for h in num_cols]
            row += [";".join(outlier_flags[rec["source_row_id"]].get(h, [])) for h in num_cols]
            out_rows.append(row)
        fname = "cleaned_%s.csv" % tname
        C.write_csv(out / fname, out_headers, out_rows)
        cleaned_files[tname] = fname

        # 5. ledger + distribution impact
        def col_stats(records, h):
            vs = [rec["num"].get(h) for rec in records if h in rec["num"]]
            return {"n": len(vs), "mean": C.mean(vs), "sd": C.sd(vs), "median": C.quantile(vs, 0.5)}
        dist = {}
        for h in num_cols:
            before, after = col_stats(parsed, h), col_stats(kept, h)
            dist[h] = {"before": before, "after": after,
                       "mean_delta": (after["mean"] - before["mean"]) if (before["mean"] is not None and after["mean"] is not None) else None}
        distribution[tname] = dist
        ledger[tname] = {
            "raw_rows": n_raw, "clean_rows": len(kept), "removed_rows": len(removed_ids),
            "row_accounting_ok": n_raw == len(kept) + len(removed_ids),
            "missing_cells": sum(sum(d.values()) for d in col_missing.values()),
            "text_normalized_cells": sum(1 for c in change_log if c["table"] == tname and c["action"] == "text_normalize"),
            "parse_failures": sum(1 for i in issues if i["table"] == tname and i["type"] == "parse_error"),
            "duplicate_rows_removed": len(removed_ids),
            "duplicate_key_conflicts": sum(1 for c in conflicts if c["table"] == tname),
            "flagged_outlier_cells": sum(len(v) for rid, v in outlier_flags.items()),
            "rule_sources": rules.get("explicit_case_keys", []),
            "cleaned_file": fname,
        }

    C.write_csv(out / "change_log.csv",
                ["table", "row_id", "field", "before", "after", "action", "rule_id", "basis", "reversible"],
                [[c.get(k) for k in ["table", "row_id", "field", "before", "after", "action", "rule_id", "basis", "reversible"]]
                 for c in change_log])
    C.write_csv(out / "issues.csv", ["table", "row_id", "field", "value", "type", "detail"],
                [[i.get(k) for k in ["table", "row_id", "field", "value", "type", "detail"]] for i in issues])
    C.write_csv(out / "outliers.csv", ["table", "row_id", "field", "value", "criterion", "decision", "basis"],
                [[o.get(k) for k in ["table", "row_id", "field", "value", "criterion", "decision", "basis"]] for o in outliers])
    C.write_csv(out / "conflicts.csv", ["table", "key", "row_id", "needs_review", "reason"],
                [[c.get(k) for k in ["table", "key", "row_id", "needs_review", "reason"]] for c in conflicts])
    C.dump_json(out / "cleaning_ledger.json", ledger)
    C.dump_json(out / "distribution_impact.json", distribution)
    C.dump_json(out / "missing_summary.json", missing_summary)
    C.dump_json(work / "rules.json", rules)

    state.update({"stage": "clean", "cleaning_ledger": ledger, "cleaned_files": cleaned_files,
                  "n_change_log": len(change_log), "n_issues": len(issues),
                  "n_outlier_flags": len(outliers), "n_conflicts": len(conflicts)})
    C.dump_json(work / "pipeline_state.json", state)
    return state


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    st = run(a.work, a.out)
    print(json.dumps({"stage": "clean", "tables": list(st.get("cleaned_files", {}).keys()),
                      "ledger": st.get("cleaning_ledger")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
