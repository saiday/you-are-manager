"""Aggregate graded runs of one iteration into benchmark.json for skill-creator's eval viewer.

Pass rates count applicable checks only; each run lists its not-applicable checks with the reason."""

import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from common import SKILL_DIR, load_evals, write_json

CONFIG_LABEL = {"new": "new_skill", "old": "old_skill"}   # names the viewer colours as skill / baseline


def stats(values):
    if not values:
        return {"mean": 0.0, "stddev": 0.0, "min": 0.0, "max": 0.0}
    n = len(values)
    mean = sum(values) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1)) if n > 1 else 0.0
    return {"mean": round(mean, 4), "stddev": round(sd, 4), "min": round(min(values), 4), "max": round(max(values), 4)}


def load_runs(it):
    runs = []
    for run_dir in sorted(it.glob("eval-*/*/run-*")):
        g, t, m = (run_dir / n for n in ("grading.json", "timing.json", "eval_metadata.json"))
        if not (g.exists() and m.exists()):
            print(f"skipped (not graded): {run_dir}")
            continue
        grading, meta = json.loads(g.read_text()), json.loads(m.read_text())
        timing = json.loads(t.read_text()) if t.exists() else {}
        cfg = run_dir.parent.name
        s = grading.get("summary", {})
        runs.append({
            "eval_id": meta["eval_id"], "eval_name": meta["eval_name"],
            "configuration": CONFIG_LABEL.get(cfg, cfg), "run_number": int(run_dir.name.split("-")[1]),
            "result": {"pass_rate": s.get("pass_rate", 0.0), "passed": s.get("passed", 0),
                       "failed": s.get("failed", 0), "total": s.get("total", 0),
                       "not_applicable": s.get("not_applicable", len(grading.get("not_applicable", []))),
                       "time_seconds": timing.get("total_duration_seconds", 0.0),
                       "tokens": timing.get("total_tokens", 0), "tool_calls": 0,
                       "errors": 0 if timing.get("end_reason") in ("final_report", None) else 1},
            "expectations": grading.get("expectations", []),
            "not_applicable": grading.get("not_applicable", []),
            "notes": [n for n in [
                f"end: {timing.get('end_reason')}" if timing.get("end_reason") != "final_report" else "",
                "not applicable (left out of the pass rate): " + "; ".join(
                    f"{x['text'][:40]}… ({x.get('reason', '')[:160]})" for x in grading.get("not_applicable", []))
                if grading.get("not_applicable") else "",
                f"eval feedback: {grading['eval_feedback']}" if grading.get("eval_feedback") else ""] if n],
        })
    return runs


def build(it):
    runs = load_runs(it)
    configs = [c for c in ("new_skill", "old_skill") if any(r["configuration"] == c for r in runs)]
    configs += sorted({r["configuration"] for r in runs} - set(configs))
    summary = {}
    for c in configs:
        rs = [r["result"] for r in runs if r["configuration"] == c]
        summary[c] = {"pass_rate": stats([r["pass_rate"] for r in rs]),
                      "time_seconds": stats([r["time_seconds"] for r in rs]),
                      "tokens": stats([r["tokens"] for r in rs])}
    a = summary.get(configs[0], {}) if configs else {}
    b = summary.get(configs[1], {}) if len(configs) > 1 else {}
    d = lambda k: a.get(k, {}).get("mean", 0) - b.get(k, {}).get("mean", 0)
    summary["delta"] = {"pass_rate": f"{d('pass_rate'):+.2f}", "time_seconds": f"{d('time_seconds'):+.1f}",
                        "tokens": f"{d('tokens'):+.0f}"}

    notes = []
    per_eval = {}
    for r in runs:
        e = per_eval.setdefault(r["eval_name"], {})
        e.setdefault(r["configuration"], []).append(r["result"])
    for name, by_cfg in sorted(per_eval.items()):
        parts = []
        for c, rs in by_cfg.items():
            p, t = sum(x["passed"] for x in rs), sum(x["total"] for x in rs)
            na = sum(x.get("not_applicable", 0) for x in rs)
            parts.append((f"{c} {p}/{t} = {p / t:.0%} over {len(rs)} runs" if t else f"{c} no applicable checks")
                         + (f", {na} not applicable" if na else ""))
        notes.append(f"{name}: " + "; ".join(parts))
    # The suite's pass bar from evals.json, computed over checks pooled per eval.
    def rate(rs):
        t = sum(x["total"] for x in rs)
        return sum(x["passed"] for x in rs) / t if t else None
    if "new_skill" in configs:
        new_all = [x for r in runs if r["configuration"] == "new_skill" for x in [r["result"]]]
        overall = rate(new_all)
        below = [n for n, bc in per_eval.items() if "new_skill" in bc and "old_skill" in bc
                 and rate(bc["new_skill"]) < rate(bc["old_skill"])]
        missing = [n for n, bc in per_eval.items() if not ("new_skill" in bc and "old_skill" in bc)]
        notes.append(f"pass bar ({load_evals()['setup']['pass_bar']}): new overall {overall:.0%}; "
                     f"evals where new is below baseline: {below or 'none'}"
                     + (f"; evals lacking one config: {missing}" if missing else "")
                     + f"; met: {overall is not None and overall >= 0.9 and not below and not missing}")
    ceil = [f"{r['eval_name']}/{r['configuration']}/run-{r['run_number']}" for r in runs if "end: ceiling" in r["notes"]]
    if ceil:
        notes.append(f"runs that hit the time ceiling: {ceil}")
    reps = max([r["run_number"] for r in runs] or [0])
    return {
        "metadata": {"skill_name": "you-are-manager", "skill_path": str(SKILL_DIR),
                     "executor_model": "claude-opus (manager and agents)", "analyzer_model": "claude-opus (grader)",
                     "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "evals_run": sorted({r["eval_name"] for r in runs}), "runs_per_configuration": reps},
        "runs": runs, "run_summary": summary, "notes": notes,
    }


def markdown(b):
    s = b["run_summary"]
    cfgs = [k for k in s if k != "delta"]
    lines = ["# Benchmark: you-are-manager", "", f"Date: {b['metadata']['timestamp']}", "",
             "| Metric | " + " | ".join(cfgs) + " | Delta |", "|---" * (len(cfgs) + 2) + "|"]
    for k, fmt in (("pass_rate", "{:.0%}"), ("time_seconds", "{:.0f}s"), ("tokens", "{:.0f}")):
        lines.append(f"| {k} | " + " | ".join(fmt.format(s[c][k]["mean"]) + " ± " + fmt.format(s[c][k]["stddev"]) for c in cfgs)
                     + f" | {s['delta'][k]} |")
    lines += ["", "## Notes", ""] + [f"- {n}" for n in b["notes"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("iteration_dir")
    args = ap.parse_args(argv)
    it = Path(args.iteration_dir).expanduser().resolve()
    b = build(it)
    write_json(it / "benchmark.json", b)
    (it / "benchmark.md").write_text(markdown(b))
    print(f"wrote {it / 'benchmark.json'} ({len(b['runs'])} runs)")
