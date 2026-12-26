#!/usr/bin/env python3
"""Single-entry orchestrator for reproducible multistep scientific analysis."""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
import ingest, clean, analyze, visualize, report, contract, verify  # noqa: E402

STAGES = ["ingest", "clean", "analyze", "visualize", "report", "verify", "finalize"]


def _outcome(state, out_dir):
    return {"stage": state.get("stage"), "status": state.get("final_status"),
            "case_id": state.get("case_id"),
            "contract_unmapped": (C.load_json(Path(out_dir) / "result.json", {}) or {}).get("output_contract_unmapped", []),
            "verification": state.get("verification_summary"),
            "failures": len(state.get("failures", []))}


def auto(input_dir, work_dir, out_dir):
    inp, work, out = Path(input_dir), Path(work_dir), Path(out_dir)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    case = C.load_json(inp / "case.json", {}) or {}
    contract.skeleton(case, out)
    try:
        ingest.run(inp, work, out)
        clean.run(work, out)
        analyze.run(inp, work, out)
        visualize.run(work, out)
        report.run(work, out)
        state, _ = verify.run(inp, work, out)
        contract.finalize(case, state, out)
        state, ver = verify.run(inp, work, out)
        contract.finalize(case, state, out)
        # refresh result.json hash in evidence manifest after final contract binding
        man = C.load_json(out / "evidence_manifest.json", {}) or {}
        for f in man.get("files", []):
            if f.get("path") == "result.json":
                f["sha256"] = C.sha256_file(out / "result.json")
                f["bytes"] = (out / "result.json").stat().st_size
        C.dump_json(out / "evidence_manifest.json", man)
        return _outcome(state, out)
    except Exception as exc:
        state = C.load_json(work / "pipeline_state.json", {}) or {}
        state.setdefault("failures", []).append({"stage": "auto", "error": str(exc),
                                                 "traceback": traceback.format_exc()[-2500:]})
        state["final_status"] = "failed"
        C.dump_json(work / "pipeline_state.json", state)
        contract.finalize(case, state, out)
        return _outcome(state, out)


def step(stage, input_dir, work_dir, out_dir):
    inp, work, out = Path(input_dir), Path(work_dir), Path(out_dir)
    case = C.load_json(inp / "case.json", {}) or {}
    if stage == "ingest":
        st = ingest.run(inp, work, out)
    elif stage == "clean":
        st = clean.run(work, out)
    elif stage == "analyze":
        st = analyze.run(inp, work, out)
    elif stage == "visualize":
        st = visualize.run(work, out)
    elif stage == "report":
        st = report.run(work, out)
    elif stage == "verify":
        st, _ = verify.run(inp, work, out)
    elif stage == "finalize":
        st = C.load_json(work / "pipeline_state.json", {}) or {}
        contract.finalize(case, st, out)
        st["stage"] = "finalize"
        C.dump_json(work / "pipeline_state.json", st)
    else:
        raise ValueError("unknown stage: " + stage)
    return _outcome(st, out)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_auto = sub.add_parser("auto")
    p_step = sub.add_parser("step")
    for p in (p_auto, p_step):
        p.add_argument("--input", default="/input")
        p.add_argument("--work", default="/app/work")
        p.add_argument("--out", default="/app/output")
    p_step.add_argument("--stage", required=True, choices=STAGES)
    a = ap.parse_args()
    res = auto(a.input, a.work, a.out) if a.cmd == "auto" else step(a.stage, a.input, a.work, a.out)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res.get("status") not in ("failed", "unable") else 2


if __name__ == "__main__":
    raise SystemExit(main())
