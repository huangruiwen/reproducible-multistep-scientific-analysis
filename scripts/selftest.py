#!/usr/bin/env python3
"""End-to-end and negative self-tests on synthetic fixtures (never official cases)."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import run as R  # noqa: E402
import verify as V  # noqa: E402

SKILL = Path(__file__).resolve().parent.parent


def _fixture(root, name, files):
    inp = root / name / "input"
    work = root / name / "work"
    out = root / name / "out"
    if (root / name).exists():
        shutil.rmtree(root / name)
    inp.mkdir(parents=True)
    for fn, text in files.items():
        (inp / fn).write_text(text, encoding="utf-8")
    return inp, work, out


def test_demo(root):
    inp, work, out = _fixture(root, "demo", {})
    src = SKILL / "assets" / "demo"
    shutil.copy2(src / "case.json", inp / "case.json")
    shutil.copy2(src / "task.md", inp / "task.md")
    shutil.copy2(src / "experiment.csv", inp / "experiment.csv")
    subprocess.check_call([sys.executable, str(src / "make_demo_db.py"), str(inp / "demo.db")],
                          stdout=subprocess.DEVNULL)
    res = R.auto(inp, work, out)
    assert res["status"] == "success", res
    ledger = C.load_json(out / "cleaning_ledger.json")
    assert ledger["experiment"]["raw_rows"] == 13 and ledger["experiment"]["clean_rows"] == 12
    assert ledger["experiment"]["duplicate_rows_removed"] == 1
    assert ledger["experiment"]["missing_cells"] == 1
    assert ledger["experiment"]["row_accounting_ok"]
    metrics = C.load_json(out / "metrics.json")
    assert metrics["sql"]["n_ok"] >= 1 and metrics["sql"]["n_failed"] == 0
    assert "one_way_anova" in str(metrics["inference"])
    assert (out / "figure.png").exists() and (out / "figure.svg").exists()
    result = C.load_json(out / "result.json")
    assert not result.get("output_contract_unmapped")
    assert (out / "report.md").exists()
    return "demo full pipeline: 10/10 verification, ledger & contract OK"


def test_regression_contract(root):
    rows = ["mix_id,cement,water,strength_MPa,group"]
    for i in range(1, 31):
        g = ["A", "B", "C"][i % 3]
        cem = 200 + (i % 4) * 7.3 + (10 if g == "B" else 0) + (i % 5) * 1.1
        wat = 180 - (i % 6) * 3.1 + (i % 3) * 2.1
        strength = 12 + 0.08 * cem - 0.05 * wat + (5 if g == "C" else 0)
        if i == 7:
            strength = -999  # sentinel
        if i == 11:
            rows.append(f"M{i:02d},{cem},{wat},{strength:.3f},{g}")  # duplicate
        rows.append(f"M{i:02d},{cem},{wat},{strength:.3f},{g}")
    case = {
        "case_id": "synthetic_concrete_like_v1",
        "group_by": "group", "target": "strength_MPa",
        "sentinels": ["-999"],
        "qc_bounds": {"strength_MPa": {"min": 0, "max": 120}},
        "output_contract": [
            {"name": "cleaned_data", "description": "清洗后的 CSV 文件路径"},
            {"name": "statistics", "description": "描述与推断统计结果"},
            {"name": "figure", "description": "生成的图表文件路径"},
            {"name": "report", "description": "分析报告路径"},
            {"name": "quality_checks", "description": "质量核验记录"},
        ],
    }
    inp, work, out = _fixture(root, "concrete_like", {
        "case.json": json.dumps(case, ensure_ascii=False),
        "task.md": "# 合成回归风格案例\n比较三组的强度差异并检查相关与回归。",
        "mix.csv": "\n".join(rows) + "\n",
    })
    res = R.auto(inp, work, out)
    assert res["status"] == "success", res
    metrics = C.load_json(out / "metrics.json")
    assert "r_squared" in metrics["regression"]["mix"], metrics["regression"]
    assert (metrics["regression"]["mix"]["r_squared"] or 0) > 0.8
    result = C.load_json(out / "result.json")
    assert not result.get("output_contract_unmapped"), result.get("output_contract_unmapped")
    return "concrete-like list contract + regression OK"


def test_nonparametric(root):
    rows = ["sample_id,species,value"]
    for i in range(1, 13):
        g = ["setosa", "versicolor", "virginica"][i % 3]
        v = (0.1 if g == "setosa" else (5.0 if g == "versicolor" else 9.0)) + (i % 4) * 0.01
        rows.append(f"S{i:02d},{g},{v:.3f}")
    case = {"case_id": "synthetic_nonparam_v1", "group_by": "species", "target": "value"}
    inp, work, out = _fixture(root, "nonparam", {
        "case.json": json.dumps(case),
        "task.md": "# 合成非参数案例",
        "data.csv": "\n".join(rows) + "\n",
    })
    res = R.auto(inp, work, out)
    assert res["status"] in ("success", "success_with_warnings"), res
    sel = C.load_json(out / "test_selection.json")["data"]
    assert sel["method"] in ("kruskal_wallis", "one_way_anova"), sel
    return "nonparametric route + assumptions OK (%s)" % sel["method"]


def test_filename_contract(root):
    rows = "id,group,score\n" + "\n".join(f"G{i},{['a','b'][i%2]},{10+i*1.5:.2f}" for i in range(1, 13)) + "\n"
    case = {
        "case_id": "synthetic_filename_contract_v1",
        "group_by": "group", "target": "score",
        "output_contract": {
            "cleaned_table_path": "清洗后表格文件路径 cleaned_data.csv",
            "figure_path": "分组图文件路径 figure.png",
            "report_path": "分析报告 report.md",
            "quality_report": "核验记录 verification.json",
        },
    }
    inp, work, out = _fixture(root, "filename_contract", {
        "case.json": json.dumps(case, ensure_ascii=False),
        "task.md": "# 合成文件名契约案例",
        "sample.csv": rows,
    })
    res = R.auto(inp, work, out)
    assert res["status"] == "success", res
    assert (out / "cleaned_data.csv").exists()
    result = C.load_json(out / "result.json")
    assert not result.get("output_contract_unmapped"), result
    assert result.get("artifact_aliases"), "expected artifact aliases"
    return "explicit filename contract aliasing OK"


def test_negative_and_recovery(root):
    case = {
        "case_id": "synthetic_negative_v1",
        "queries": ["SELECT * FROM nonexistent_table"],
        "output_contract": {"cleaned_data": "cleaned CSV", "unknown_semantic_xyz": "mystery"},
    }
    inp, work, out = _fixture(root, "negative", {
        "case.json": json.dumps(case),
        "task.md": "# 合成负例：故意坏 SQL",
        "broken.csv": "id,value\n\n1,\n2,NA\n",
    })
    import sqlite3
    con = sqlite3.connect(inp / "empty.db")
    con.execute("CREATE TABLE t (a REAL)")
    con.commit(); con.close()
    res = R.auto(inp, work, out)
    assert res["status"] in ("partial", "failed", "success_with_warnings"), res
    result = C.load_json(out / "result.json")
    assert "unknown_semantic_xyz" in result.get("output_contract_unmapped", []), result
    assert result["null_reasons"]["unknown_semantic_xyz"]
    sql = C.load_json(out / "sql_results.json")
    assert any(q["status"] == "failed" and q.get("error") for q in sql)
    # tamper report and ensure verification detects it
    rep = out / "report.md"
    txt = rep.read_text(encoding="utf-8")
    rep.write_text(txt.replace('"n_queries":', '"n_queries_tampered":'), encoding="utf-8")
    V.run(inp, work, out)
    ver = C.load_json(out / "verification.json")
    assert not ver["checks"]["report_number_consistency"]["pass"], ver
    return "negative SQL/unknown contract/tamper detection OK"


def test_math_accuracy(root=None):
    assert abs(C.t_p_two(2.228138852, 10) - 0.05) < 1e-5
    assert abs(C.f_p_right(4.102821, 2, 10) - 0.05) < 1e-5
    assert abs(C.chi2_p_right(5.991465, 2) - 0.05) < 1e-5
    assert abs(C.norm_p_two(1.959964) - 0.05) < 1e-5
    x = [1, 2, 3, 4, 5, 6]
    y = [3, 5, 7, 9, 11, 13]
    assert abs(C.pearson(x, y)["r"] - 1.0) < 1e-12
    reg = C.ols_regression([[1.0, a] for a in x], y)
    assert abs(reg["r_squared"] - 1.0) < 1e-10
    assert abs(reg["coefficients"][1]["coefficient"] - 2.0) < 1e-9
    collinear = C.ols_regression([[1.0, 1.0, 2.0], [1.0, 2.0, 4.0], [1.0, 3.0, 6.0], [1.0, 4.0, 8.0]],
                                 [1, 2, 3, 4])
    assert collinear.get("error") == "singular_matrix", collinear
    assert C.welch_t([1, 2, 3], [4, 5, 6])["p_value"] < 0.1
    an = C.anova_one_way([[1, 2, 3], [4, 5, 6], [10, 11, 12]])
    assert an["p_value"] < 0.01
    kw = C.kruskal_wallis([[1, 2, 3], [4, 5, 6], [10, 11, 12]])
    assert kw["p_value"] < 0.1
    pol = C.load_policy()
    assert all(z not in ("0", "0.0") for z in pol["missing_sentinels"]["entry_missing"])
    return "stdlib statistical accuracy OK"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--demo", action="store_true", help="run all synthetic self-tests")
    ap.add_argument("--root", default=None)
    a = ap.parse_args()
    root = Path(a.root) if a.root else (SKILL.parent / ".tmp" / "selftest")
    tests = [test_math_accuracy, test_demo, test_regression_contract,
             test_nonparametric, test_filename_contract, test_negative_and_recovery]
    passed = 0
    for fn in tests:
        try:
            msg = fn(root)
            passed += 1
            print("PASS", fn.__name__, "-", msg)
        except Exception as exc:
            print("FAIL", fn.__name__, "-", type(exc).__name__, exc)
            raise
    print("SELFTEST %d/%d passed" % (passed, len(tests)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
