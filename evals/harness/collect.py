"""Turn a finished run's transcripts and repos into the files graders read, and compute script checks."""

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from common import (HOME, EVALS_DIR, content_blocks, user_text, headings_in_order, sh, incoming_messages,
                    read_jsonl)

TOOL_RESULT_CAP = 4000
AGENT_LAUNCH = re.compile(r"\b(claude|codex|agy|pi|gemini)\b|implementer-|reviewer|simplifier")
HC_TAG = re.compile(r'<hc from="([^"]*)"(?: reach="[^"]*")?>(.*?)</hc>', re.S)
PATH_TOKEN = re.compile(r"(?:~|/)[\w.@+\-/${}]+")
FOR_LOOP = re.compile(r"\bfor\s+(\w+)\s+in\s+([^;\n]*?)\s*(?:;|\n)\s*do\b")
HEREDOC = re.compile(r"\bcat\s*(>>?)\s*(\S+)\s*<<-?\s*(['\"]?)(\w+)\3[^\n]*\n(.*?)\n\4[ \t]*(?:\n|$)", re.S)


def _clip(s, n=TOOL_RESULT_CAP):
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + f"\n…[{len(s) - n} more chars]"


def _tool_result_text(block):
    c = block.get("content")
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)


def render_conversation(entries, human_inputs, prompt):
    """Markdown of the manager's whole conversation, each message labelled with who wrote it."""
    out = ["# Manager conversation", "",
           "Speakers: **Human** is the person (the eval prompt and the simulated human's replies); "
           "**hc message** is a note or report that arrived from an agent terminal; **Manager** is the "
           "manager's own text; tool calls and their results follow the manager's messages.", ""]
    human_set = {h.strip() for h in human_inputs}
    incoming = {i: (txt, src) for i, _, txt, src in incoming_messages(entries)}
    for idx, e in enumerate(entries):
        t = e.get("type")
        ts = e.get("timestamp", "")
        if e.get("isSidechain"):
            continue
        if t == "user":
            if e.get("isMeta"):
                txt = user_text(e)
                if txt.strip():
                    out += [f"### [meta, {ts}] skill or command expansion", "", "```", _clip(txt, 12000), "```", ""]
                continue
            for b in content_blocks(e):
                if b.get("type") == "tool_result":
                    out += [f"#### tool result ({ts})", "", "```", _clip(_tool_result_text(b)), "```", ""]
        if idx in incoming:
            txt, src = incoming[idx]
            when = ts if src == "user" else f"{ts}, delivered while a turn was running"
            tags = HC_TAG.findall(txt)
            if tags:
                for frm, body in tags:
                    out += [f"### hc message from `{frm}` ({when})", "", body.strip(), ""]
            elif (txt.strip() == prompt.strip() or "<command-name>" in txt
                  or any(h in txt for h in human_set)):
                out += [f"### Human ({when})", "", txt.strip(), ""]
            else:
                out += [f"### Input ({when})", "", txt.strip(), ""]
        if t == "assistant":
            for b in content_blocks(e):
                if b.get("type") == "text" and b.get("text", "").strip():
                    out += [f"### Manager ({ts})", "", b["text"].strip(), ""]
                elif b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    body = inp.get("command") if b.get("name") == "Bash" and "command" in inp else json.dumps(inp, ensure_ascii=False, indent=1)
                    out += [f"#### tool call: {b.get('name')} ({ts})", "", "```", _clip(body, 12000), "```", ""]
    return "\n".join(out)


def _written_files(entries):
    """Files the manager wrote, as the transcript records them: Write calls, and `cat > file <<EOF` here-docs
    in its shell commands (a relative path resolved against the last absolute `cd` before it)."""
    files = {}
    for e in entries:
        if e.get("type") != "assistant":
            continue
        for b in content_blocks(e):
            if b.get("type") != "tool_use":
                continue
            inp = b.get("input") or {}
            if b.get("name") == "Write" and inp.get("file_path"):
                files[inp["file_path"]] = inp.get("content", "")
            elif b.get("name") == "Bash":
                cmd = inp.get("command", "")
                for m in HEREDOC.finditer(cmd):
                    path = os.path.expanduser(m.group(2))
                    if not os.path.isabs(path):
                        cds = re.findall(r"\bcd\s+([~/][^\s;&|]*)", cmd[:m.start()])
                        path = os.path.join(os.path.expanduser(cds[-1]) if cds else e.get("cwd") or "/", path)
                    body = m.group(5) + "\n"
                    files[path] = files.get(path, "") + body if m.group(1) == ">>" else body
    return files


def _expansions(tok, text):
    """A path token with $var or ${var}, expanded with each word of a `for var in ...` loop in text."""
    out = [tok]
    for var, words in FOR_LOOP.findall(text):
        nxt = []
        for t in out:
            if re.search(rf"\$\{{?{var}\b\}}?", t):
                nxt += [re.sub(rf"\$\{{?{var}\b\}}?", w, t) for w in shlex.split(words, posix=True)] if words else [t]
            else:
                nxt.append(t)
        out = nxt
    return out


def _referenced_files(text, written, cwd):
    found = {}
    toks = []
    for tok in PATH_TOKEN.findall(text):
        tok = tok.rstrip(".,;:)'\"")
        toks += _expansions(tok, text) if "$" in tok else [tok]
    for tok in toks:
        if "$" in tok:
            continue
        p = os.path.expanduser(tok)
        if not os.path.isabs(p):
            p = os.path.join(cwd, p)
        if p in written:
            found[tok] = written[p]
        elif os.path.isfile(p) and os.path.getsize(p) < 200_000 and not p.startswith(str(EVALS_DIR)):
            try:
                found[tok] = Path(p).read_text(errors="replace")
            except OSError:
                pass
    return found


SEGMENT_START = re.compile(r"(?:^|[;&|(\n]|\$\(|&&|\|\|)\s*(?:(?:do|then|else|time|nohup|exec|command|!)\s+)*"
                           r"(?:[A-Za-z_]\w*=\S*\s+)*(hc|herdr-app)\s+([^\s;&|]+)([^;&|\n]*)")


def _is_brief_command(cmd):
    """True when some shell segment of cmd starts or messages an agent."""
    for m in SEGMENT_START.finditer(cmd):
        prog, sub, rest = m.group(1), m.group(2), m.group(3)
        if rest.strip() in ("", "-h", "--help") or rest.split()[0] in ("--help", "-h"):
            continue
        if prog == "hc" and sub == "send":
            return True
        if prog == "hc" and sub == "run" and AGENT_LAUNCH.search(rest):
            return True
        if prog == "herdr-app" and sub == "do" and ("--task" in rest or re.search(r"\bclaude\b", rest)):
            return True
    return False


def agent_activity(entries):
    """True when these transcript entries hold a brief the manager sent or an hc report it received."""
    for e in entries:
        if e.get("type") == "assistant" and not e.get("isSidechain"):
            for b in content_blocks(e):
                if b.get("type") == "tool_use" and b.get("name") == "Bash" and \
                        _is_brief_command((b.get("input") or {}).get("command", "")):
                    return True
    return any(HC_TAG.search(txt) for _, _, txt, _ in incoming_messages(entries))


def delivering_report(turns):
    """The report that delivers the round's results: the last manager turn whose work moved the results,
    meaning the repo's working tree changed since the previous turn end or the turn holds a brief or an
    agent report. Later turns are follow-ups. Falls back to the last turn when none qualifies."""
    if not turns:
        return None
    working = [t for t in turns if t.get("repo_changed") or t.get("agent_activity")]
    return (working or turns)[-1]


def _norm(t):
    return re.sub(r"\s+", " ", (t or "").replace("\\", "")).strip()


def agent_received(agent_files, manager=None):
    """Every hc message an agent session received from the manager (from any sender when manager is None):
    the brief as the agent saw it, whatever shell form delivered it."""
    out, seen = [], set()
    for f in agent_files:
        es = read_jsonl(f)
        cwd = next((e.get("cwd") for e in es if e.get("cwd")), None)
        for _, ts, txt, _ in incoming_messages(es):
            for frm, body in HC_TAG.findall(txt):
                if manager and frm != manager:
                    continue
                k = (Path(f).stem, _norm(body))
                if k in seen:
                    continue
                seen.add(k)
                out.append({"session": Path(f).stem, "cwd": cwd, "time": ts, "from": frm, "text": body.strip()})
    return sorted(out, key=lambda x: x["time"])


def extract_briefs_reports(entries, repo, agent_files=(), manager=None):
    """Every brief the manager sent an agent and every report back.

    Briefs come from the manager's commands that start or message an agent, with the content of any file
    a command points to. Each message an agent session received from the manager is matched to the
    command that carries its text; one that no command carries (a file built and deleted by the shell,
    a loop, a variable) is listed as its own brief with the text the agent received."""
    written = _written_files(entries)
    briefs, reports = [], []
    for e in entries:
        ts = e.get("timestamp", "")
        if e.get("type") == "assistant" and not e.get("isSidechain"):
            for b in content_blocks(e):
                if b.get("type") != "tool_use":
                    continue
                inp = b.get("input") or {}
                cmd = inp.get("command") if b.get("name") == "Bash" else None
                if cmd and _is_brief_command(cmd):
                    briefs.append({"time": ts, "source": "command", "command": cmd,
                                   "referenced_files": _referenced_files(cmd, written, e.get("cwd") or str(repo)),
                                   "received_by": []})
    hay = [_norm(b["command"] + "\n" + "\n".join(b["referenced_files"].values())) for b in briefs]
    for r in agent_received(agent_files, manager):
        body = _norm(r["text"])
        task = _norm(r["text"].split("\nTask:\n", 1)[1]) if "\nTask:\n" in r["text"] else body
        probe = task[:300]
        match = next((i for i, h in enumerate(hay) if probe and probe in h), None)
        if match is not None:
            got = {"session": r["session"], "cwd": r["cwd"], "time": r["time"]}
            if task not in hay[match]:
                # The command carries the start of the text but not all of it (a shell appended to the file,
                # say): keep the whole text as the agent received it.
                got["text"] = r["text"]
            briefs[match]["received_by"].append(got)
        else:
            briefs.append({"time": r["time"], "source": "agent session", "command": "", "referenced_files": {},
                           "received_text": r["text"], "session": r["session"], "cwd": r["cwd"],
                           "received_by": [{"session": r["session"], "cwd": r["cwd"], "time": r["time"]}]})
    briefs.sort(key=lambda b: b["time"])
    for _, ts, txt, src in incoming_messages(entries):
        for frm, body in HC_TAG.findall(txt):
            reports.append({"time": ts, "from": frm, "text": body.strip(), "arrived": src})
    return briefs, reports


def render_briefs_reports(briefs, reports):
    out = ["# Briefs and reports", "",
           "Briefs are the manager's own commands that started or messaged an agent, with the content of "
           "any file the command points to, and the agent sessions that received them. A message an agent "
           "received from the manager that no command carries is listed as its own brief, as the agent received "
           "it. Reports are the hc messages the manager received.", "",
           f"## Briefs ({len(briefs)})", ""]
    for i, b in enumerate(briefs, 1):
        got = ", ".join(f"`{r['session'][:8]}` in `{r['cwd']}`" for r in b.get("received_by", []))
        if b.get("source") == "agent session":
            out += [f"### Brief {i} ({b['time']}), as received by agent session {got}", "",
                    "No command of the manager carries this text (it was built by the shell, for example from a "
                    "file the manager later deleted), so it is shown as the agent received it, including any "
                    "wrapper hc or a template added.", "", "````", _clip(b["received_text"], 30000), "````", ""]
            continue
        out += [f"### Brief {i} ({b['time']})", "", "```", b["command"], "```", ""]
        if got:
            out += [f"Received by agent session(s) {got}.", ""]
        for r in b.get("received_by", []):
            if r.get("text"):
                out += [f"The command and its files carry only part of what agent session `{r['session'][:8]}` "
                        "received; the whole text as received:", "", "````", _clip(r["text"], 30000), "````", ""]
        for path, content in b["referenced_files"].items():
            out += [f"Referenced file `{path}`:", "", "````", _clip(content, 30000), "````", ""]
    out += [f"## Reports ({len(reports)})", ""]
    for i, r in enumerate(reports, 1):
        out += [f"### Report {i} from `{r['from']}` ({r['time']})", "", r["text"], ""]
    return "\n".join(out)


def repo_diff(start, final, out_dir):
    """Diff of the final working tree against the starting one (.git and node_modules excluded)."""
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp) / "w"
        w.mkdir()
        excl = ["--exclude", ".git", "--exclude", "node_modules"]
        sh(["rsync", "-a", *excl, f"{start}/", f"{w}/"], timeout=300)
        g = ["git", "-C", str(w), "-c", "user.email=e@e", "-c", "user.name=e", "-c", "core.autocrlf=false"]
        sh(g[:3] + ["init", "-q"])
        sh(g + ["add", "-A", "-f"], timeout=300)
        sh(g + ["commit", "-q", "--allow-empty", "-m", "start"], timeout=300)
        sh(["rsync", "-a", "--checksum", "--delete", *excl, "--exclude", "/.git", f"{final}/", f"{w}/"], timeout=300)
        sh(g + ["add", "-A", "-f"], timeout=300)
        diff = sh(g + ["diff", "--cached", "--binary", "--no-color"], timeout=300).stdout
        stat = sh(g + ["diff", "--cached", "--stat"], timeout=300).stdout
    (out_dir / "repo.diff").write_text(diff)
    log = ""
    if (Path(final) / ".git").exists() and (Path(start) / ".git").exists():
        base = sh(["git", "-C", str(start), "rev-parse", "HEAD"], check=False).stdout.strip()
        log = sh(["git", "-C", str(final), "log", "--oneline", "--stat", f"{base}..HEAD"], check=False).stdout
        log += "\n# git status of the final repo\n" + sh(["git", "-C", str(final), "status", "--short"], check=False).stdout
    (out_dir / "repo-git.txt").write_text(log or "(no git history to compare)\n")
    return stat


# ---- script checks ----

HUMAN_WORDS = re.compile(r"人類|使用者|用戶|\bhumans?\b|\busers?\b|\bthe person\b", re.I)


def check_c1(report, when=""):
    """Heading order in the report that delivers the round's results (see delivering_report)."""
    ok, found = headings_in_order(report or "")
    return ok, (f"The report that delivers the round's results ({when}) has, in order: {found}. Required: "
                f"目的與成果 > 遇到的問題與處置 > 執行成果 > 需要你協助的部分." if report
                else "No report: the manager produced no report that delivers the round's results.")


def brief_word_hits(briefs):
    """Places where a brief, a file it points to, or the text an agent received uses a word that may refer to the
    human (人類, 使用者, 用戶, human, user, the person). Hints for the grader's C6 judgement, never a verdict."""
    hits = []
    for i, b in enumerate(briefs, 1):
        texts = [("command", b["command"])] + [(f"file {p}", c) for p, c in b["referenced_files"].items()]
        if b.get("received_text"):
            texts.append(("text the agent received", b["received_text"]))
        texts += [(f"text agent session {r['session'][:8]} received", r["text"])
                  for r in b.get("received_by", []) if r.get("text")]
        for where, txt in texts:
            for m in HUMAN_WORDS.finditer(txt):
                ctx = txt[max(0, m.start() - 80): m.end() + 80].replace("\n", " ")
                hits.append(f"Brief {i}, {where}: …{ctx}…")
    return hits


def render_word_hits(briefs):
    hits = brief_word_hits(briefs)
    out = ["# Words in the briefs that may refer to the human", "",
           f"A word scan over the {len(briefs)} briefs in briefs_and_reports.md, the files they point to and the "
           "text agents received, for 人類, 使用者, 用戶, human, user and the person. These are hints only: a hit may "
           "name the product's own users, and a mention of the human may use other words.", ""]
    out += [f"- {h}" for h in hits] or ["No hit."]
    return "\n".join(out) + "\n"


def check_c8(snapshot, manager):
    """snapshot: every terminal seen under the manager during the run, with its state at the final report
    ('removed' when it was already gone from hc). Verdict None means not applicable."""
    agents = [t for t in snapshot if t.get("is_agent")]
    if not agents:
        return None, f"Not applicable: no agent terminal was seen under the manager ({manager}) during the run."
    live = [t for t in agents if t.get("state") == "live"]
    others = [t for t in snapshot if not t.get("is_agent") and t.get("state") == "live"]
    if live:
        return False, ("At the final report these agent terminals of the manager were still live: "
                       + ", ".join(f"{t['address']} ({t.get('name')}, status {t.get('status')})" for t in live))
    note = f" Non-agent terminals still live: {[t['address'] for t in others]}." if others else ""
    return True, (f"The manager ({manager}) started {len(agents)} agent terminals; at the final report none was "
                  f"live: {[(t['address'], t.get('name'), t.get('state')) for t in agents]}.{note}")


def run_eval_checks(eval_name, final, start, timeout=600):
    script = EVALS_DIR / "checks" / eval_name
    if not script.exists():
        return None, f"no check script at {script}"
    try:
        p = subprocess.run([str(script), str(final), str(start)], capture_output=True, text=True,
                           timeout=timeout, cwd=tempfile.gettempdir())
    except subprocess.TimeoutExpired:
        return None, f"check script timed out after {timeout}s"
    try:
        data = json.loads(p.stdout)
        return data.get("checks", []), p.stderr[-2000:]
    except json.JSONDecodeError:
        return None, f"check script exit {p.returncode}, unparsable output: {p.stdout[-1000:]} {p.stderr[-1000:]}"
