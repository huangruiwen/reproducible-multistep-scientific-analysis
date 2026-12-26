#!/usr/bin/env python3
"""Stage 1: inventory, raw snapshots, rule extraction, table ingestion, dictionary."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402

DATA_EXTS = {".csv", ".tsv", ".txt", ".json", ".jsonl", ".xlsx", ".xlsm", ".db", ".sqlite", ".sqlite3"}
CASE_FILES = {"case.json", "config.json", "environment/resources.yaml", "resources.yaml"}
SNAPSHOT_LIMIT = 20 * 1024 * 1024


def _deep_get(obj, keys):
    if not isinstance(obj, dict):
        return None
    for k in keys:
        if k in obj and obj[k] not in (None, "", [], {}):
            return obj[k]
    return None


def extract_case_rules(case, task_text=""):
    pol = C.load_policy()
    rules = {
        "basis_priority": "task.md > case.json explicit rules > data dictionary > policy.json",
        "sentinels": [],
        "group_by": None,
        "target": None,
        "primary_key": None,
        "renames": {},
        "units": {},
        "qc_bounds": {},
        "dedupe": dict(pol["dedupe"]),
        "outlier_policy": dict(pol["outliers"]),
        "queries": [],
        "imputation": "none_unless_explicitly_authorized",
        "output_contract": None,
        "explicit_case_keys": [],
    }

    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                key = str(k).lower()
                p = f"{path}.{k}" if path else k
                if key in ("sentinels", "missing_sentinels", "missing_values", "na_values"):
                    if isinstance(v, dict):
                        for vals in v.values():
                            if isinstance(vals, list):
                                rules["sentinels"].extend([str(x) for x in vals])
                    elif isinstance(v, list):
                        rules["sentinels"].extend([str(x) for x in v])
                    rules["explicit_case_keys"].append(p)
                elif key in ("group_by", "groupby", "group_column", "group_col", "by"):
                    if isinstance(v, (str, list)):
                        rules["group_by"] = v
                        rules["explicit_case_keys"].append(p)
                elif key in ("target", "target_column", "response", "y_column", "dependent_variable"):
                    if isinstance(v, str):
                        rules["target"] = v
                        rules["explicit_case_keys"].append(p)
                elif key in ("primary_key", "id_column", "key_column", "row_id"):
                    if isinstance(v, str):
                        rules["primary_key"] = v
                        rules["explicit_case_keys"].append(p)
                elif key in ("renames", "column_mapping", "field_mapping", "alias"):
                    if isinstance(v, dict):
                        rules["renames"].update({str(a): str(b) for a, b in v.items()})
                        rules["explicit_case_keys"].append(p)
                elif key in ("units", "unit_map", "columns_units"):
                    if isinstance(v, dict):
                        rules["units"].update({str(a): str(b) for a, b in v.items()})
                        rules["explicit_case_keys"].append(p)
                elif key in ("qc", "qc_bounds", "bounds", "ranges", "valid_range"):
                    if isinstance(v, dict):
                        rules["qc_bounds"].update(v)
                        rules["explicit_case_keys"].append(p)
                elif key in ("dedupe", "dedupe_policy", "duplicate_policy"):
                    if isinstance(v, dict):
                        rules["dedupe"].update(v)
                        rules["explicit_case_keys"].append(p)
                elif key in ("outlier_policy", "outliers", "anomaly_policy"):
                    if isinstance(v, dict):
                        rules["outlier_policy"].update(v)
                        rules["explicit_case_keys"].append(p)
                elif key in ("queries", "sql_queries", "sql", "sql_query"):
                    qs = [v] if isinstance(v, str) else v
                    if isinstance(qs, list):
                        for q in qs:
                            if isinstance(q, str) and q.strip().lower().startswith("select"):
                                rules["queries"].append(q.strip())
                            elif isinstance(q, dict) and q.get("sql"):
                                rules["queries"].append(str(q["sql"]).strip())
                    rules["explicit_case_keys"].append(p)
                elif key in ("imputation", "missing_policy", "missing_action"):
                    rules["imputation"] = v if isinstance(v, (str, dict)) else str(v)
                    rules["explicit_case_keys"].append(p)
                if key not in ("raw", "content", "description", "task", "instruction"):
                    walk(v, p)
        elif isinstance(o, list):
            for i, item in enumerate(o):
                walk(item, f"{path}[{i}]")

    walk(case)
    # SQL in task.md fenced blocks and inline SELECT statements
    for m in re.finditer(r"```(?:sql|sqlite)\s*\n(.*?)```", task_text or "", re.S | re.I):
        q = m.group(1).strip().rstrip(";")
        if q.lower().startswith("select") and q not in rules["queries"]:
            rules["queries"].append(q)
    for m in re.finditer(r"(SELECT\s+.{10,400}?)(?:```|;|\n\s*\n|$)", task_text or "", re.S | re.I):
        q = m.group(1).strip().rstrip(";")
        if q.lower().startswith("select") and len(q) < 500 and q not in rules["queries"]:
            rules["queries"].append(q)
    # Remove duplicate sentinels, protect true zero
    rules["sentinels"] = list(dict.fromkeys(str(x).strip() for x in rules["sentinels"] if str(x).strip()))
    if pol.get("true_zero_protected", True):
        rules["sentinels"] = [s for s in rules["sentinels"] if s not in ("0", "0.0", "+0", "-0", "0.00")]
    rules["output_contract"] = _deep_get(case, ["output_contract", "outputContract"])
    return rules


def _json_to_table(obj):
    if isinstance(obj, list) and obj and all(isinstance(r, dict) for r in obj):
        headers = []
        for r in obj:
            for k in r.keys():
                if k not in headers:
                    headers.append(str(k))
        rows = [[("" if r.get(h) is None else r.get(h)) for h in headers] for r in obj]
        return headers, [[("" if v is None else str(v)) for v in r] for r in rows]
    if isinstance(obj, dict):
        for key in ("rows", "data", "records", "table"):
            if key in obj:
                return _json_to_table(obj[key])
        cols = [k for k, v in obj.items() if isinstance(v, list)]
        if cols:
            n = max(len(obj[c]) for c in cols)
            rows = [[("" if (i >= len(obj[c]) or obj[c][i] is None) else str(obj[c][i])) for c in cols]
                    for i in range(n)]
            return cols, rows
    return [], []


def read_table(path, pol, rules):
    p = Path(path)
    ext = p.suffix.lower()
    raw = p.read_bytes()
    meta = {"name": p.name, "path": str(p), "ext": ext, "bytes": len(raw), "sha256": C.sha256_bytes(raw)}
    if ext in (".db", ".sqlite", ".sqlite3"):
        return [], [], dict(meta, kind="sqlite_unavailable")  # handled separately
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        try:
            ws = wb.active
            data = [["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)]
            if not data:
                return [], [], meta
            headers = [str(h).strip() for h in data[0]]
            rows = [r + [""] * max(0, len(headers) - len(r)) for r in data[1:] if any(str(c).strip() for c in r)]
            meta.update({"kind": "xlsx", "sheet": ws.title, "encoding": "n/a", "delimiter": "n/a"})
            return headers, rows, meta
        finally:
            wb.close()
    if ext in (".json", ".jsonl"):
        if ext == ".jsonl":
            objs = [json.loads(line) for line in raw.decode("utf-8-sig", errors="replace").splitlines() if line.strip()]
            headers, rows = _json_to_table(objs)
        else:
            headers, rows = _json_to_table(json.loads(raw.decode("utf-8-sig", errors="replace")))
        meta.update({"kind": "json", "encoding": "utf-8", "delimiter": "n/a"})
        return headers, rows, meta
    enc_info = C.detect_encoding(raw, pol)
    enc = enc_info["encoding"]
    if enc is None:
        raise ValueError("无法识别编码")
    text = raw.decode(enc, errors="replace")
    sep_info = C.detect_delimiter(text, pol)
    headers, rows = C.read_csv_text(text, sep_info["delimiter"])
    meta.update({"kind": "text", "encoding": enc, "delimiter": sep_info["delimiter"],
                 "encoding_detection": enc_info, "delimiter_detection": sep_info})
    return headers, rows, meta


def normalize_headers(headers, rules):
    renames = rules.get("renames", {})
    out, mapping = [], {}
    seen = {}
    for h in headers:
        t, changed, ev = C.normalize_text(str(h))
        t = renames.get(t, renames.get(str(h), t))
        if not t:
            t = "column_%d" % (len(out) + 1)
        if t in seen:
            seen[t] += 1
            t = f"{t}_{seen[t]}"
        else:
            seen[t] = 1
        mapping[str(h)] = t
        out.append(t)
    return out, mapping


def infer_dictionary(tables, rules):
    dictionary = {}
    for name, t in tables.items():
        headers, rows = t["headers"], t["rows"]
        cols = []
        n = len(rows)
        for j, h in enumerate(headers):
            vals = [r[j] for r in rows]
            nonblank = [v for v in vals if str(v).strip() != ""]
            nums, parse_fail = [], 0
            for v in nonblank:
                f, flag = C.parse_number(v)
                if flag == "":
                    nums.append(f)
                else:
                    parse_fail += 1
            numeric_ratio = (len(nums) / len(nonblank)) if nonblank else 0.0
            distinct = list(dict.fromkeys(str(v) for v in nonblank))
            role = "numeric"
            if numeric_ratio < 0.9:
                role = "categorical" if len(distinct) <= max(20, int(0.15 * max(1, n))) else "text"
            if h.lower() in ("id", "sample_id", "sample", "name", "index", "row_id") or h in (rules.get("primary_key"),):
                role = "identifier"
            if h in (rules.get("target"),):
                role = "target"
            if isinstance(rules.get("group_by"), str) and h == rules["group_by"]:
                role = "group"
            m_unit = re.search(r"[\[(（]([^)\]）]{1,20})[\])）]\s*$", h)
            unit = rules.get("units", {}).get(h) or (m_unit.group(1).strip() if m_unit else None)
            cols.append({
                "name": h, "role": role, "unit": unit,
                "n_total": n, "n_nonblank": len(nonblank), "n_missing": n - len(nonblank),
                "missing_rate": round((n - len(nonblank)) / n, 6) if n else None,
                "n_unique": len(distinct), "numeric_ratio": round(numeric_ratio, 4),
                "parse_failures": parse_fail, "sample_values": distinct[:6],
                "min": min(nums) if nums else None, "max": max(nums) if nums else None,
                "basis": "explicit_case_rule" if (h in rules.get("units", {}) or h in (rules.get("target"),) or h == rules.get("group_by")) else "inferred_from_values",
            })
        dictionary[name] = {"n_rows": n, "n_columns": len(headers), "columns": cols}
    return dictionary


def run(input_dir, work_dir, out_dir):
    inp, work, out = Path(input_dir), Path(work_dir), Path(out_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    snap = out / "raw_snapshot"
    snap.mkdir(parents=True, exist_ok=True)
    pol = C.load_policy()

    case = C.load_json(inp / "case.json", {}) or {}
    task_path = inp / "task.md"
    task_text = task_path.read_text(encoding="utf-8-sig", errors="replace") if task_path.exists() else ""
    rules = extract_case_rules(case, task_text)
    C.dump_json(work / "rules.json", rules)

    files = C.list_input_files(inp)
    inventory = []
    for p in files:
        rel = str(p.relative_to(inp)).replace("\\", "/")
        sz = p.stat().st_size
        item = {"path": rel, "name": p.name, "bytes": sz, "sha256": C.sha256_file(p)}
        if sz <= SNAPSHOT_LIMIT:
            dst = snap / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            item["snapshot"] = "raw_snapshot/" + rel
        else:
            item["snapshot"] = None
            item["snapshot_note"] = "skipped_exceeds_limit"
        inventory.append(item)
    C.dump_json(out / "input_inventory.json", {"input_dir": str(inp), "files": inventory,
                                               "case_keys": sorted(case.keys()) if isinstance(case, dict) else []})

    tables, failures = {}, []
    for p in files:
        rel = str(p.relative_to(inp)).replace("\\", "/")
        ext = p.suffix.lower()
        if rel in CASE_FILES or p.name in ("case.json", "config.json", "task.md") or ext not in DATA_EXTS:
            continue
        if ext in (".db", ".sqlite", ".sqlite3"):
            try:
                headers, rows, meta = C.read_sqlite(p)
                # Set first table as unified analysis table too
                if headers and rows:
                    norm, mapping = normalize_headers(headers, rules)
                    tname = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.stem)
                    tables[tname] = {"headers": norm, "rows": rows, "meta": meta,
                                     "header_mapping": mapping, "source": rel}
                    # also include each table from sqlite as separate table if multiple
                    for tbn, info in meta.get("objects", {}).items():
                        if tbn == meta.get("table") or not info.get("columns"):
                            continue
                        try:
                            h2, r2, m2 = C.read_sqlite(p, table=tbn)
                            if h2 and r2:
                                n2, mp2 = normalize_headers(h2, rules)
                                tables[f"{tname}__{tbn}"] = {"headers": n2, "rows": r2, "meta": m2,
                                                              "header_mapping": mp2, "source": rel + "#" + tbn}
                        except Exception as exc:
                            failures.append({"stage": "ingest", "sqlite_table": tbn, "error": str(exc)})
                else:
                    failures.append({"stage": "ingest", "file": rel, "error": "sqlite_table_empty"})
            except Exception as exc:
                failures.append({"stage": "ingest", "file": rel, "error": "sqlite_open: " + str(exc)})
            continue
        try:
            headers, rows, meta = read_table(p, pol, rules)
            if not headers:
                failures.append({"stage": "ingest", "file": rel, "error": "empty_or_unparsable"})
                continue
            norm, mapping = normalize_headers(headers, rules)
            tname = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.stem)
            if tname in tables:
                tname = tname + "_" + C.sha256_bytes(rel.encode())[:4]
            tables[tname] = {"headers": norm, "rows": rows, "meta": dict(meta, kind=meta.get("kind")),
                             "header_mapping": mapping, "source": rel}
        except Exception as exc:
            failures.append({"stage": "ingest", "file": rel, "error": str(exc)})

    # Task-driven hints for group_by / target when not explicitly specified in case.json
    if task_text and tables:
        all_headers = list(dict.fromkeys(h for t in tables.values() for h in t["headers"]))
        for m in re.finditer(r"(?:按|依据|group\s+by|分组[列字段]?[：:]?)\s*[`'\"]?([A-Za-z_][A-Za-z0-9_ .-]*|[一-鿿_]+)[`'\"]?", task_text, re.I):
            cand = m.group(1).strip()
            if not rules.get("group_by") and cand in all_headers:
                rules["group_by"] = cand
                rules["explicit_case_keys"].append("task.md:group_by")
        for m in re.finditer(r"(?:目标列|因变量|预测目标|target[：: ]|response[：: ])\s*[`'\"]?([A-Za-z_][A-Za-z0-9_ .-]*|[一-鿿_]+)[`'\"]?", task_text, re.I):
            cand = m.group(1).strip()
            if not rules.get("target") and cand in all_headers:
                rules["target"] = cand
                rules["explicit_case_keys"].append("task.md:target")
        C.dump_json(work / "rules.json", rules)

    dictionary = infer_dictionary(tables, rules)
    # Primary table: prefer non-SQLite structured data table with most rows
    non_db = [(len(v["rows"]), k) for k, v in tables.items() if v["meta"].get("kind") != "sqlite"]
    primary = max(non_db)[1] if non_db else (max((len(v["rows"]), k) for k, v in tables.items())[1] if tables else None)
    C.dump_json(out / "data_dictionary.json", dictionary)
    # Persist tables as JSON in work for downstream stages
    C.dump_json(work / "tables.json", tables)
    state = {
        "case_id": case.get("case_id") or case.get("caseId") or case.get("id"),
        "primary_table": primary,
        "case_rules": rules, "task_text": task_text, "input_inventory": inventory,
        "tables": {k: {"headers": v["headers"], "n_rows": len(v["rows"]), "source": v["source"],
                       "meta": v["meta"]} for k, v in tables.items()},
        "dictionary": dictionary, "failures": failures,
        "uncertainty": [f for f in inventory if f.get("snapshot_note")],
        "stage": "ingest",
    }
    C.dump_json(work / "pipeline_state.json", state)
    return state


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    st = run(a.input, a.work, a.out)
    print(json.dumps({"tables": list(st["tables"].keys()), "failures": len(st["failures"]),
                      "case_id": st["case_id"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
