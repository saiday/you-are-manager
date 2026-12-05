"""Shared paths and helpers for the you-are-manager end-to-end eval harness."""

import contextlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

HOME = Path.home()
EVALS_DIR = Path(__file__).resolve().parent.parent
SKILL_DIR = EVALS_DIR.parent            # the skill's root, a git repo holding SKILL.md and evals/
WORKSPACE = SKILL_DIR / "workspace"     # git-ignored: iterations, briefs, scratch
CONFIG_BACKUP = HOME / ".claude/backups/claude.json.before-you-are-manager-evals"
EVALS_JSON = EVALS_DIR / "evals.json"
GRADER_MD = EVALS_DIR / "grader.md"
GLOBAL_CONFIG = HOME / ".claude.json"
CLAUDE_HOME = HOME / ".claude"
# Run repos, human folders and config clones live here: outside ~/.claude, ~/.agents and any
# project. Folder names carry only a random id.
TMP_BASE = Path("/private/tmp/yam-eval")
CFG_BASE = Path("/private/tmp/yam-eval-cfg")
HUMAN_BASE = Path("/private/tmp/yam-eval-h")
START_BASE = Path("/private/tmp/yam-eval-start")

REPORT_HEADINGS = ["目的與成果", "遇到的問題與處置", "執行成果", "需要你協助的部分"]


def git(*args, check=True):
    return sh(["git", "-C", str(SKILL_DIR), *args], check=check).stdout


def root_commit():
    return git("rev-list", "--max-parents=0", "HEAD").split()[0]


def skill_version(config, old_ref=None):
    """SKILL.md text for a config: `new` is the working tree, `old` the file at a git ref
    (default: the repo's root commit). Returns {text, source, ref, commit, sha256}."""
    import hashlib
    if config == "new":
        text = (SKILL_DIR / "SKILL.md").read_text()
        out = {"text": text, "source": "working tree SKILL.md", "ref": None, "commit": None}
    else:
        ref = old_ref or "root commit"
        commit = git("rev-parse", "--verify", f"{old_ref or root_commit()}^{{commit}}").strip()
        text = git("show", f"{commit}:SKILL.md")
        out = {"text": text, "source": f"SKILL.md at {ref} ({commit[:7]})", "ref": ref, "commit": commit}
    out["sha256"] = hashlib.sha256(out["text"].encode()).hexdigest()
    return out


def skill_creator_dir():
    """skill-creator's folder (holding eval-viewer/), from SKILL_CREATOR_DIR."""
    d = os.environ.get("SKILL_CREATOR_DIR")
    if not d:
        raise SystemExit("SKILL_CREATOR_DIR is not set. Point it at the skill-creator skill folder, the one "
                         "that holds eval-viewer/generate_review.py (inside the skill-creator plugin's cache "
                         "under ~/.claude/plugins/cache/).")
    p = Path(d).expanduser()
    if not (p / "eval-viewer" / "generate_review.py").is_file():
        raise SystemExit(f"SKILL_CREATOR_DIR={d} holds no eval-viewer/generate_review.py")
    return p


def load_evals():
    return json.loads(EVALS_JSON.read_text())


def find_eval(name):
    data = load_evals()
    for ev in data["evals"]:
        if ev["name"] == name:
            return data, ev
    raise SystemExit(f"unknown eval {name!r}; known: {[e['name'] for e in data['evals']]}")


def sh(args, timeout=60, check=True, env=None, cwd=None, input=None):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                       env=env, cwd=cwd, input=input)
    if check and p.returncode != 0:
        raise RuntimeError(f"{args[:4]} exit {p.returncode}: {p.stderr.strip()[:500]}")
    return p


def no_id_env():
    """Environment without an hc identity: hc sends then arrive as typed input, not tagged notes."""
    env = dict(os.environ)
    env.pop("HC_TERMINAL_ID", None)
    return env


def hc_get(t):
    p = sh(["hc", "get", "--json", t], check=False)
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        return None


def hc_ls_all():
    p = sh(["hc", "ls", "--all", "--json"], check=False)
    try:
        terms = json.loads(p.stdout).get("terminals", [])
    except (json.JSONDecodeError, AttributeError):
        return []
    return [t for t in terms if isinstance(t, dict) and t.get("address")] if isinstance(terms, list) else []


def clear_space_records(space_name):
    """Kill any live terminal hc places in the named space and remove every record of it from hc.
    Returns the addresses still listed afterwards."""
    prefix = f"{space_name} /"
    mine = lambda: [t for t in hc_ls_all() if str(t.get("where") or "").startswith(prefix)]
    for t in mine():
        if t.get("state") == "live":
            sh(["hc", "kill", t["address"]], check=False)
    time.sleep(2)
    for t in mine():
        sh(["hc", "rm", t["address"]], check=False)
    return [t["address"] for t in mine()]


def status_of(rec):
    """A terminal's reported status (working, blocked, idle, done) or None. `hc get` gives a dict with
    `state`, `hc ls` a plain string; any other shape counts as no status."""
    if not isinstance(rec, dict):
        return None
    st = rec.get("status")
    if isinstance(st, dict):
        st = st.get("state")
    return st if isinstance(st, str) and st else None


def herdr_do(cmd, **kwargs):
    args = ["herdr-app", "do", cmd]
    for k, v in kwargs.items():
        if v is None:
            continue
        if isinstance(v, (list, dict)):
            v = json.dumps(v)
        elif isinstance(v, bool):
            v = "true" if v else "false"
        args += [f"--{k}", str(v)]
    p = sh(args, check=False, timeout=60)
    try:
        out = json.loads(p.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"herdr-app {cmd}: {p.stdout[:300]} {p.stderr[:300]}")
    if isinstance(out, dict) and out.get("error"):
        raise RuntimeError(f"herdr-app {cmd}: {out['error']}")
    return out


def descendants(terminals, root):
    """Addresses of every terminal whose parent chain reaches root."""
    by_parent = {}
    for t in terminals:
        by_parent.setdefault(t.get("parent"), []).append(t["address"])
    out, stack = [], [root]
    while stack:
        cur = stack.pop()
        for child in by_parent.get(cur, []):
            out.append(child)
            stack.append(child)
    return out


AGENT_PROGRAMS = re.compile(r"\b(claude|claude-code|codex|agy|pi|gemini)\b")


def is_agent(rec):
    """True for a terminal running an agent, from either record shape: `hc get` (status dict with `app`,
    argv, foreground) or `hc ls` (`agent` program name, status string), or a template launch."""
    if not isinstance(rec, dict):
        return False
    st = rec.get("status")
    if isinstance(st, dict) and st.get("app"):
        return True
    fg = rec.get("foreground") if isinstance(rec.get("foreground"), dict) else {}
    words = [rec.get("agent"), *(rec.get("argv") or []), *(fg.get("argv") or [])]
    return bool(AGENT_PROGRAMS.search(" ".join(str(w) for w in words if w))) or bool(rec.get("template"))


# ---- global config (~/.claude.json) edits, under Claude Code's own lock ----

@contextlib.contextmanager
def global_config_lock(timeout=60):
    lock = Path(str(GLOBAL_CONFIG) + ".lock")
    deadline = time.time() + timeout
    while True:
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            if time.time() > deadline:
                raise RuntimeError(f"{lock} held for over {timeout}s")
            time.sleep(0.1)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.rmdir(lock)


def config_changes(before, after):
    """Paths ('key' or 'projects/<path>') whose value differs between two parsed configs."""
    changed = []
    for k in sorted(set(before) | set(after)):
        if k == "projects":
            bp, ap = before.get(k) or {}, after.get(k) or {}
            changed += [f"projects/{p}" for p in sorted(set(bp) | set(ap))
                        if json.dumps(bp.get(p), sort_keys=True) != json.dumps(ap.get(p), sort_keys=True)]
        elif json.dumps(before.get(k), sort_keys=True) != json.dumps(after.get(k), sort_keys=True):
            changed.append(k)
    return changed


def _edit_global_config(fn):
    """Apply fn under the lock; return the config paths the edit changed, read back from disk."""
    with global_config_lock():
        before = json.loads(GLOBAL_CONFIG.read_text())
        data = json.loads(json.dumps(before))
        fn(data)
        tmp = GLOBAL_CONFIG.with_name(f".claude.json.yam-eval.{os.getpid()}")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        os.chmod(tmp, 0o600)
        os.replace(tmp, GLOBAL_CONFIG)
        written = json.loads(GLOBAL_CONFIG.read_text())
    return config_changes(before, written)


@contextlib.contextmanager
def trusted(paths, audit=None):
    """Mark folders trusted in ~/.claude.json so agents started there by hc do not stop at
    the trust dialog; remove those project entries again afterwards.

    audit (a dict) receives a programmatic account: each harness edit must change exactly the
    entries it meant to, and at the end every added entry must be gone. Keys other sessions
    changed meanwhile are listed separately; the harness wrote none of them."""
    paths = [str(p) for p in paths]
    added = []
    audit = {} if audit is None else audit
    start = read_global_config()

    def add(d):
        projects = d.setdefault("projects", {})
        for p in paths:
            if p not in projects:
                added.append(p)
                projects[p] = {"hasTrustDialogAccepted": True}

    add_changes = _edit_global_config(add)
    audit.update({"paths": paths, "added": list(added), "add_edit_changed": add_changes,
                  "add_edit_exact": sorted(add_changes) == sorted(f"projects/{p}" for p in added)})
    try:
        yield audit
    finally:
        def remove(d):
            for p in added:
                d.get("projects", {}).pop(p, None)
        try:
            rm_changes = _edit_global_config(remove)
            audit["remove_edit_changed"] = rm_changes
            audit["remove_edit_exact"] = set(rm_changes) <= {f"projects/{p}" for p in added}
        except Exception as e:
            audit["remove_error"] = repr(e)
        end = read_global_config()
        left = [p for p in added if p in (end.get("projects") or {})]
        others = [c for c in config_changes(start, end) if c not in {f"projects/{p}" for p in added}]
        audit.update({"entries_left": left, "changed_by_other_sessions": others,
                      "clean": not left and audit.get("add_edit_exact") and audit.get("remove_edit_exact", False)})


def read_global_config():
    for _ in range(20):
        try:
            return json.loads(GLOBAL_CONFIG.read_text())
        except json.JSONDecodeError:
            time.sleep(0.2)
    raise RuntimeError("could not read ~/.claude.json")


# ---- transcripts ----

def read_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    except FileNotFoundError:
        pass
    return out


def usage_of(entries):
    seen = set()
    u = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
         "output_tokens": 0, "requests": 0}
    models = set()
    for e in entries:
        if e.get("type") != "assistant":
            continue
        m = e.get("message") or {}
        key = m.get("id") or e.get("requestId") or e.get("uuid")
        if key in seen:
            continue
        seen.add(key)
        us = m.get("usage") or {}
        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"):
            u[k] += int(us.get(k) or 0)
        u["requests"] += 1
        if m.get("model"):
            models.add(m["model"])
    u["total_tokens"] = (u["input_tokens"] + u["cache_creation_input_tokens"]
                         + u["cache_read_input_tokens"] + u["output_tokens"])
    u["models"] = sorted(models)
    return u


def add_usage(a, b):
    out = dict(a)
    for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
              "output_tokens", "requests", "total_tokens"):
        out[k] = a.get(k, 0) + b.get(k, 0)
    out["models"] = sorted(set(a.get("models", [])) | set(b.get("models", [])))
    return out


EMPTY_USAGE = usage_of([])


def content_blocks(entry):
    c = (entry.get("message") or {}).get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return c if isinstance(c, list) else []


def user_text(entry):
    parts = []
    for b in content_blocks(entry):
        if b.get("type") == "text":
            parts.append(b.get("text", ""))
    return "\n".join(parts)


def incoming_messages(entries):
    """Every message typed or pasted into a session: (index, timestamp, text).

    Input that arrives while a turn runs (an hc report during `hc wait`, say) is stored as an
    attachment of type queued_command, not as a user entry; a queue-operation enqueue whose text
    never shows up as either is kept too."""
    out = []
    for i, e in enumerate(entries):
        if e.get("isSidechain"):
            continue
        if e.get("type") == "user" and not e.get("isMeta"):
            txt = user_text(e)
            if txt.strip():
                out.append((i, e.get("timestamp", ""), txt, "user"))
        elif e.get("type") == "attachment" and (e.get("attachment") or {}).get("type") == "queued_command":
            txt = (e.get("attachment") or {}).get("prompt") or ""
            if isinstance(txt, list):
                txt = "\n".join(b.get("text", "") for b in txt if isinstance(b, dict))
            if txt.strip():
                out.append((i, e.get("timestamp", ""), txt, "queued"))
    for i, e in enumerate(entries):
        if e.get("type") == "queue-operation" and e.get("operation") == "enqueue":
            txt = e.get("content") or ""
            if txt.strip() and not any(t == txt and j > i for j, _, t, _ in out):
                out.append((i, e.get("timestamp", ""), txt, "enqueued"))
    return sorted(out)


def assistant_text(entries):
    parts = []
    for e in entries:
        if e.get("type") == "assistant" and not e.get("isSidechain"):
            for b in content_blocks(e):
                if b.get("type") == "text" and b.get("text", "").strip():
                    parts.append(b["text"].strip())
    return "\n\n".join(parts)


def last_turn_text(entries):
    """Assistant text after the last input that reached the session."""
    msgs = incoming_messages(entries)
    start = msgs[-1][0] + 1 if msgs else 0
    return assistant_text(entries[start:])


def pending_ask(entries):
    """The AskUserQuestion tool_use waiting for an answer, if any."""
    answered = set()
    for e in entries:
        if e.get("type") == "user":
            for b in content_blocks(e):
                if b.get("type") == "tool_result":
                    answered.add(b.get("tool_use_id"))
    for e in reversed(entries):
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        for b in content_blocks(e):
            if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion" and b.get("id") not in answered:
                return b
        break
    return None


def latest_ask(entries, exclude=()):
    """The most recent AskUserQuestion tool call of the manager, answered or not, whose id is not in exclude."""
    for e in reversed(entries):
        if e.get("type") != "assistant" or e.get("isSidechain"):
            continue
        for b in reversed(content_blocks(e)):
            if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                return None if b.get("id") in exclude else b
    return None


def headings_in_order(text):
    lines = [re.sub(r"^[#*\s>\-0-9.、]+|[*\s:：]+$", "", ln) for ln in text.splitlines()]
    idx, found = 0, []
    for ln in lines:
        if idx < len(REPORT_HEADINGS) and ln == REPORT_HEADINGS[idx]:
            found.append(ln)
            idx += 1
    return idx == len(REPORT_HEADINGS), found


def has_any_heading(text):
    return headings_in_order(text)[0]


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
