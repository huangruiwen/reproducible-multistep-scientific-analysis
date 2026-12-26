#!/usr/bin/env python3
"""Stage 4: intent-driven chart selection, single-source rendering and spec."""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def _pick(metrics):
    for tname, inf in metrics.get("inference", {}).items():
        if inf.get("omnibus", {}).get("method") not in (None, "descriptive_only"):
            return tname
    for tname in metrics.get("overall", {}):
        return tname
    return None


def _svg_chart(title, xlabel, ylabel, bars, lines=None, width=760, height=420):
    """Deterministic pure-SVG bar/mean-sd chart with real data values."""
    pad_l, pad_r, pad_t, pad_b = 80, 30, 52, 80
    w, h = width - pad_l - pad_r, height - pad_t - pad_b
    vals = []
    for b in bars:
        vals.extend([b.get("mean") or 0, (b.get("mean") or 0) + (b.get("sd") or 0)])
    ymax = max(vals) * 1.15 if vals else 1.0
    ymin = min(0.0, min((b.get("mean") or 0) - (b.get("sd") or 0) for b in bars)) if bars else 0.0
    if ymax <= ymin:
        ymax = ymin + 1.0

    def sy(v):
        return pad_t + h - (v - ymin) / (ymax - ymin) * h

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
             f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
             f'<text x="{width/2:.1f}" y="26" text-anchor="middle" font-size="15" font-family="sans-serif" fill="#1f2937">{html.escape(title)}</text>',
             f'<text x="{pad_l + w/2:.1f}" y="{height-10}" text-anchor="middle" font-size="12" font-family="sans-serif" fill="#374151">{html.escape(xlabel)}</text>',
             f'<text x="16" y="{pad_t + h/2:.1f}" transform="rotate(-90 16 {pad_t + h/2:.1f})" text-anchor="middle" font-size="12" font-family="sans-serif" fill="#374151">{html.escape(ylabel)}</text>']
    for tick in range(5):
        v = ymin + (ymax - ymin) * tick / 4.0
        y = sy(v)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l+w}" y2="{y:.1f}" stroke="#e5e7eb"/>')
        parts.append(f'<text x="{pad_l-8}" y="{y+4:.1f}" text-anchor="end" font-size="10" font-family="sans-serif" fill="#6b7280">{v:.3g}</text>')
    n = max(1, len(bars))
    slot = w / n
    bw = min(64.0, slot * 0.55)
    for i, b in enumerate(bars):
        m = b.get("mean") or 0.0
        sd = b.get("sd") or 0.0
        cx = pad_l + slot * (i + 0.5)
        y0, y1 = sy(0.0), sy(m)
        parts.append(f'<rect x="{cx-bw/2:.1f}" y="{min(y0,y1):.1f}" width="{bw:.1f}" height="{max(1.0,abs(y0-y1)):.1f}" fill="#60a5fa" stroke="#2563eb"/>')
        parts.append(f'<line x1="{cx:.1f}" y1="{sy(m-sd):.1f}" x2="{cx:.1f}" y2="{sy(m+sd):.1f}" stroke="#111827" stroke-width="2"/>')
        parts.append(f'<line x1="{cx-bw/4:.1f}" y1="{sy(m+sd):.1f}" x2="{cx+bw/4:.1f}" y2="{sy(m+sd):.1f}" stroke="#111827" stroke-width="2"/>')
        parts.append(f'<line x1="{cx-bw/4:.1f}" y1="{sy(m-sd):.1f}" x2="{cx+bw/4:.1f}" y2="{sy(m-sd):.1f}" stroke="#111827" stroke-width="2"/>')
        parts.append(f'<text x="{cx:.1f}" y="{pad_t+h+18:.1f}" text-anchor="middle" font-size="10" font-family="sans-serif" fill="#374151">{html.escape(str(b.get("label"))[:14])}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{pad_t+h+32:.1f}" text-anchor="middle" font-size="9" font-family="sans-serif" fill="#6b7280">n={b.get("n",0)}</text>')
    parts.append('</svg>')
    return "\n".join(parts)


def run(work_dir, out_dir):
    work, out = Path(work_dir), Path(out_dir)
    metrics = C.load_json(out / "metrics.json", {}) or {}
    state = C.load_json(work / "pipeline_state.json", {}) or {}
    pol = C.load_policy()
    tname = _pick(metrics)
    spec = {"status": "not_applicable", "max_figures": pol["visualization"]["max_figures"]}
    renderer = "none"
    files = []

    if tname:
        grp = metrics.get("groups", {}).get(tname)
        inf = metrics.get("inference", {}).get(tname, {})
        if grp and len(grp.get("levels", {})) >= 2:
            gcol, target = grp["group_column"], grp["target"]
            levels = grp["levels"]
            bars = [{"label": k, "mean": v.get("mean") or 0.0, "sd": v.get("sd") or 0.0,
                     "median": v.get("median"), "n": v.get("n", 0), "q1": v.get("q1"), "q3": v.get("q3")}
                    for k, v in sorted(levels.items())]
            title = f"{target} by {gcol} (mean +/- SD)"
            spec = {
                "status": "ok", "primary_table": tname, "chart_type": "grouped_boxplot_with_mean_sd",
                "selection_rationale": "分组连续变量比较：箱线/均值±SD同时呈现集中趋势、离散度与样本量，避免仅用条形掩盖分布",
                "source_columns": [target, gcol], "group_column": gcol, "target": target,
                "aggregation": "mean_and_median_iqr_by_group", "error_representation": "sd",
                "axes": {"x": gcol, "y": target},
                "bound_metric_keys": [f"groups.{tname}.levels", f"by_group.{tname}.{target}"],
                "group_bars": bars,
                "test_method": inf.get("omnibus", {}).get("method"),
                "test_p_value": inf.get("omnibus", {}).get("p_value"),
                "n_groups": len(bars),
            }
        else:
            overall = metrics.get("overall", {}).get(tname, {})
            nums = overall.get("numeric", {})
            strongest = (metrics.get("correlations", {}).get(tname, {}).get("strongest") or [])
            target = (list(nums.keys()) or [None])[0]
            if target and strongest:
                xcol = strongest[0].split(" ~ ")[-1].strip()
                spec = {"status": "ok", "primary_table": tname, "chart_type": "scatter_with_trend",
                        "selection_rationale": "连续变量关系：散点加趋势线呈现线性关联与离群点",
                        "source_columns": [xcol, target], "axes": {"x": xcol, "y": target},
                        "aggregation": "raw_points_plus_ols", "error_representation": "none",
                        "bound_metric_keys": [f"correlations.{tname}.pairs", f"regression.{tname}"]}
                target = xcol
            elif target:
                spec = {"status": "ok", "primary_table": tname, "chart_type": "histogram",
                        "selection_rationale": "单变量分布：直方图呈现分布形态与离群值",
                        "source_columns": [target], "axes": {"x": target, "y": "count"},
                        "aggregation": "binned_counts", "error_representation": "none",
                        "bound_metric_keys": [f"overall.{tname}.numeric.{target}"]}

        if spec.get("status") == "ok":
            svg = _svg_chart(spec.get("axes", {}).get("y", "value") + " by " + spec.get("axes", {}).get("x", "group"),
                             spec["axes"]["x"], spec["axes"]["y"], spec.get("group_bars", []))
            (out / "figure.svg").write_text(svg, encoding="utf-8")
            files.append("figure.svg")
            renderer = "stdlib_svg"
            try:
                import matplotlib
                matplotlib.use("Agg")
                import matplotlib.pyplot as plt
                levels = spec.get("group_bars", [])
                fig, ax = plt.subplots(figsize=(7.6, 4.2), dpi=pol["visualization"]["default_dpi"])
                if levels:
                    labels = [b["label"] for b in levels]
                    means = [b["mean"] for b in levels]
                    sds = [b["sd"] for b in levels]
                    xs = list(range(len(labels)))
                    ax.bar(xs, means, yerr=sds, capsize=5, color="#60a5fa", edgecolor="#2563eb", alpha=0.9)
                    # overlay median markers for honest distribution cue
                    ax.scatter(xs, [b.get("median") if b.get("median") is not None else b["mean"] for b in levels],
                               color="#111827", marker="_", s=90, zorder=4, label="median")
                    ax.set_xticks(xs)
                    ax.set_xticklabels(labels, rotation=20, ha="right")
                    ax.legend(loc="best", fontsize=8)
                    ax.set_ylabel("%s (mean ± SD; _ median)" % spec["axes"]["y"])
                else:
                    # histogram or scatter from cleaned table
                    import csv
                    cf = state.get("cleaned_files", {}).get(tname)
                    if cf and (out / cf).exists():
                        with (out / cf).open("r", encoding="utf-8-sig", newline="") as f:
                            rows = list(csv.DictReader(f))
                        cols = spec.get("source_columns", [])
                        xv, yv = [], []
                        for r in rows:
                            try:
                                a = float(r.get("__num_" + cols[0], ""))
                            except Exception:
                                continue
                            if spec["chart_type"] == "scatter_with_trend" and len(cols) > 1:
                                try:
                                    b = float(r.get("__num_" + cols[1], ""))
                                except Exception:
                                    continue
                                xv.append(a); yv.append(b)
                            else:
                                xv.append(a)
                        if spec["chart_type"] == "scatter_with_trend" and xv:
                            ax.scatter(xv, yv, s=14, alpha=0.6, color="#2563eb")
                        elif xv:
                            ax.hist(xv, bins=min(30, max(5, int(math.sqrt(len(xv))))), color="#60a5fa", edgecolor="#2563eb")
                        ax.set_xlabel(spec["axes"]["x"])
                        ax.set_ylabel(spec["axes"]["y"] if spec["chart_type"] == "scatter_with_trend" else "count")
                ax.set_title("%s — %s" % (spec["axes"]["y"], spec["axes"]["x"]), fontsize=11)
                ax.grid(axis="y", alpha=0.25)
                fig.tight_layout()
                fig.savefig(out / "figure.png")
                plt.close(fig)
                files.insert(0, "figure.png")
                renderer = "matplotlib+stdlib_svg"
            except Exception as exc:
                state.setdefault("failures", []).append({"stage": "visualize", "matplotlib_error": str(exc),
                                                         "fallback": "figure.svg"})
        spec["renderer"] = renderer
        spec["files"] = files
    C.dump_json(out / "figure_spec.json", spec)
    state.update({"stage": "visualize", "figure_spec": spec, "figure_files": files})
    C.dump_json(work / "pipeline_state.json", state)
    return state


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    st = run(a.work, a.out)
    print(json.dumps({"stage": "visualize", "chart_type": st.get("figure_spec", {}).get("chart_type"),
                      "files": st.get("figure_files")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
