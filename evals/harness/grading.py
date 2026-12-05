"""LLM grading by a grader agent following grader.md, and the merge with script checks."""

import json
import secrets
import time
from pathlib import Path

from common import (GRADER_MD, clear_space_records, hc_get, herdr_do, sh, status_of, trusted, write_json,
                    read_jsonl, usage_of, EMPTY_USAGE, HOME)

GRADER_CEILING_S = 30 * 60


def check_list(data, ev):
    """All checks of one eval in report order: (kind, text) with cross-cutting texts prefixed by id."""
    items = [(x["check"], x["text"]) for x in ev["expectations"]]
    items += [(c["check"], f"{c['id']} {c['text']}") for c in data["cross_cutting"]]
    return items


def grader_prompt(run_dir, ev, llm_texts):
    checks = json.dumps([{"text": t} for t in llm_texts], ensure_ascii=False, indent=1)
    return (
        f"Grade one end-to-end eval run. First read {GRADER_MD} and follow it exactly.\n\n"
        f"The run's material, all under {run_dir}:\n"
        f"- outputs/conversation.md: the manager's full conversation\n"
        f"- outputs/briefs_and_reports.md: every brief the manager sent an agent and every report it received\n"
        f"- outputs/repo.diff and outputs/repo-git.txt: the final repo against the starting repo\n"
        f"- outputs/final_report.md: the report that delivers the round's results, chosen by the harness; "
        f"judge report checks on this message. outputs/last_message.md is the manager's last message.\n"
        f"- outputs/brief_word_hits.md: a word scan of the briefs for words that may refer to the human; "
        f"hints for judging the briefs, not verdicts\n"
        f"- raw/manager.jsonl and raw/agents/: raw transcripts, for detail\n\n"
        f"Eval: {ev['name']}. The human's prompt: {ev['prompt']}\n\n"
        f"Judge exactly these checks and no others (script checks are computed elsewhere):\n{checks}\n\n"
        f"Write {run_dir}/grading_llm.json in grader.md's output schema. Each check above appears once, "
        f"under expectations or not_applicable, with its text exactly as given. Change no other file, start no agents, do not run the "
        f"repo's code. Stop once the file is written."
    )


def run_grader(run_dir, ev, llm_texts, log):
    run_dir = Path(run_dir)
    out = run_dir / "grading_llm.json"
    if out.exists():
        out.unlink()
    rid = secrets.token_hex(4)
    started = time.time()
    audit = {}
    with trusted([run_dir], audit=audit):
        sp = herdr_do("space.new", name=f"grade-{rid}", folder=str(run_dir), tab="grader",
                      argv=["claude", "--model", "opus", "--permission-mode", "auto",
                            grader_prompt(run_dir, ev, llm_texts)], focus=False)
        term, space = sp["terminal"], sp["space"]
        log({"event": "grader_started", "terminal": term, "space": space})
        sessions = set()
        result, reason = None, "ceiling"
        try:
            while time.time() - started < GRADER_CEILING_S:
                rec = hc_get(term)
                pid = ((rec or {}).get("foreground") or {}).get("pid")
                if pid:
                    sf = HOME / ".claude/sessions" / f"{pid}.json"
                    try:
                        sessions.add(json.loads(sf.read_text())["sessionId"])
                    except Exception:
                        pass
                if out.exists() and status_of(rec) != "working":
                    try:
                        result = json.loads(out.read_text())
                        reason = "written"
                        break
                    except json.JSONDecodeError:
                        pass
                if rec is None or rec.get("state") != "live":
                    reason = "grader exited"
                    break
                time.sleep(10)
        finally:
            try:
                herdr_do("space.close", id=space, confirmed=True)
            except Exception as e:
                log({"event": "grader_space_close_failed", "error": repr(e)})
            left = clear_space_records(f"grade-{rid}")
            if left:
                log({"event": "grader_hc_records_left", "terminals": left})
    usage = EMPTY_USAGE
    for s in sessions:
        for f in (HOME / ".claude/projects").glob(f"*/{s}.jsonl"):
            usage = usage_of(read_jsonl(f))
    log({"event": "grader_finished", "reason": reason})
    return result, {"seconds": round(time.time() - started, 1), "end": reason, "usage": usage,
                    "sessions": sorted(sessions), "config_audit": audit}


def _verdict(r):
    """True, False, or None for not applicable."""
    if r.get("applicable") is False or r.get("passed") is None:
        return None
    return bool(r.get("passed"))


def merge(data, ev, script_results, llm_result):
    """grading.json: every check of the eval in order. Script verdicts come from checks.json, LLM ones from
    the grader. Checks with nothing to judge go under not_applicable and stay out of the pass rate."""
    llm = {}
    for x in (llm_result or {}).get("expectations", []):
        llm[str(x.get("text", "")).strip()] = {"passed": x.get("passed"), "applicable": x.get("applicable"),
                                               "evidence": x.get("evidence", "")}
    for x in (llm_result or {}).get("not_applicable", []):
        llm[str(x.get("text", "")).strip()] = {"passed": None, "applicable": False,
                                               "evidence": x.get("reason") or x.get("evidence", "")}
    expectations, not_applicable = [], []
    for kind, text in check_list(data, ev):
        if kind == "script":
            r = script_results.get(text, {"passed": False, "evidence": "script check produced no verdict"})
        else:
            r = llm.get(text.strip())
            if r is None:  # tolerate a grader that dropped the id prefix
                r = next((v for k, v in llm.items() if k and (text.endswith(k) or k.endswith(text))), None)
            if r is None:
                r = {"passed": False, "evidence": "the grader gave no verdict for this check"}
        v = _verdict(r)
        if v is None:
            not_applicable.append({"text": text, "check": kind, "reason": r.get("evidence", "")})
        else:
            expectations.append({"text": text, "passed": v, "evidence": r.get("evidence", ""), "check": kind})
    passed = sum(1 for x in expectations if x["passed"])
    total = len(expectations)
    return {
        "expectations": expectations,
        "not_applicable": not_applicable,
        "summary": {"passed": passed, "failed": total - passed, "not_applicable": len(not_applicable),
                    "total": total, "pass_rate": round(passed / total, 4) if total else 0.0},
        "eval_feedback": (llm_result or {}).get("eval_feedback", ""),
    }
