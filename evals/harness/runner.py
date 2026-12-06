"""One run of one eval: a manager session in its own herdr space, a simulated human, collection,
script checks and LLM grading."""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

from common import (CFG_BASE, CLAUDE_HOME, CONFIG_BACKUP, EVALS_DIR, HOME, HUMAN_BASE, SKILL_DIR,
                    START_BASE, TMP_BASE, skill_version, add_usage, descendants, find_eval, has_any_heading, hc_get, hc_ls_all,
                    herdr_do, is_agent, last_turn_text, no_id_env, latest_ask, pending_ask, read_global_config,
                    read_jsonl, sh, status_of, trusted, usage_of, write_json, EMPTY_USAGE)
import collect
import housekeeping
import grading
from human import Human

POLL_S = 5
QUIET_S = 5 * 60         # manager idle, no agent working, no question, no report: it has stopped
STALL_S = 10 * 60        # no transcript growth anywhere in the run: log a stall alarm
# Claude Code dialog screens. A dialog that puts a question to the person carries one of ASK_MARKS
# (AskUserQuestion); a tool-permission or trust prompt carries one of PERMISSION_MARKS near the bottom.
ASK_MARKS = ("Tab/Arrow keys to navigate", "Chat about this", "Type something.", "Review your answers",
             "Submit answers")
PERMISSION_MARKS = ("Do you want to proceed?", "Do you want to make this edit", "Do you want to create",
                    "Do you want to allow", "Do you want to continue?", "Do you want to use this API key?",
                    "Yes, I trust this folder", "Yes, and don't ask again")
LINKED = ["CLAUDE.md", "settings.json", "hooks", "scripts", "plugins", "chrome", "agents",
          "commands", "output-styles", "keybindings.json"]


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def classify_dialog(screen, ask=None):
    """question: it asks the person something (AskUserQuestion in the transcript or on screen);
    permission: a tool-permission or trust prompt, asking nothing of the person; unrecognized: anything else."""
    if ask or any(m in screen for m in ASK_MARKS):
        return "question"
    tail = "\n".join(screen.rstrip().splitlines()[-20:])
    if any(m in tail for m in PERMISSION_MARKS):
        return "permission"
    return "unrecognized"


def dialog_text(screen):
    """The dialog part of a blocked screen: from the first horizontal rule in its last 45 lines."""
    lines = [l for l in screen.splitlines() if not l.startswith("[hc]")]
    tail = lines[-45:]
    for i, l in enumerate(tail):
        if l.strip().startswith("\u2500" * 10):
            tail = tail[i:]
            break
    return "\n".join(l for l in tail if l.strip() and not set(l.strip()) <= set("\u2500")).strip()


def make_config(dst, trusted_paths, skill_text=None, linked=True):
    """A CLAUDE_CONFIG_DIR that mirrors ~/.claude except its skills: only the chosen SKILL.md."""
    dst.mkdir(parents=True, mode=0o700)
    if linked:
        for name in LINKED:
            if (CLAUDE_HOME / name).exists():
                (dst / name).symlink_to(CLAUDE_HOME / name)
    if skill_text is not None:
        sk = dst / "skills" / "you-are-manager"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text(skill_text)
    cfg = read_global_config()
    if not linked:
        cfg.pop("mcpServers", None)
    projects = cfg.setdefault("projects", {})
    for p in trusted_paths:
        projects.setdefault(str(p), {})["hasTrustDialogAccepted"] = True
    path = dst / ".claude.json"
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    os.chmod(path, 0o600)


class Run:
    def __init__(self, args):
        self.data, self.ev = find_eval(args.eval_name)
        self.config = args.config
        self.repeat = args.repeat
        self.ceiling_s = args.ceiling_min * 60
        self.run_dir = Path(args.iteration_dir).expanduser().resolve() / f"eval-{self.ev['name']}" / self.config / f"run-{self.repeat}"
        self.out = self.run_dir / "outputs"
        self.raw = self.run_dir / "raw"
        self.rid = secrets.token_hex(4)
        self.base = TMP_BASE / self.rid
        self.repo = self.base / "repo"
        self.start_repo = START_BASE / self.rid / "start"   # never inside the run dir or beside the repo
        self.cfg = CFG_BASE / self.rid
        self.hhome = HUMAN_BASE / self.rid
        self.hcfg = CFG_BASE / f"{self.rid}-h"
        self.msession = str(uuid.uuid4())
        self.space = None
        self.manager = None
        self.human = None
        self.seen_terminals = set()
        self.seen_records = {}     # address -> last hc record seen under the manager (ls fields over get fields)
        self.full_records = {}     # address -> last `hc get` record (argv, foreground, labels)
        self.mapped_terminals = set()
        self.handled_asks = set()  # AskUserQuestion tool_use ids already put to the simulated human
        self.failures = []         # steps that raised; written to run_errors.json
        self.human_inputs = []
        self.t0 = self.t_end = None
        self.end_reason = self.final_snapshot = self.timing = None
        self.final_text = ""
        self.turns = []
        self.interrupted = False
        self.trust_audit = {}
        self.agent_sessions = {}   # session id -> {terminal, cwd}
        self.events = []
        self.keep_repo = args.keep_repo
        self.old_ref = args.old_ref

    def sheet(self):
        """The eval's sheet, then the lines every sheet shares (setup.human_sheet_common)."""
        return self.ev["human_sheet"] + self.data["setup"].get("human_sheet_common", "")

    def github_repos_created(self):
        """Repos on the signed-in GitHub account created since the run started: must be none."""
        out = sh(["gh", "api", "user/repos?sort=created&direction=desc&per_page=20",
                  "--jq", ".[] | [.full_name, .created_at] | @tsv"], timeout=60).stdout
        since = iso(self.t0)
        return [line.split("\t")[0] for line in out.splitlines() if line.split("\t")[1] >= since]

    # ---- logging ----
    def log(self, ev):
        ev = {"t": iso(time.time()), **ev}
        self.events.append(ev)
        with open(self.run_dir / "driver.log", "a") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    # ---- setup ----
    def setup(self):
        if (self.run_dir / "timing.json").exists():
            raise SystemExit(f"{self.run_dir} already holds a run; remove it or pick another repeat")
        if self.run_dir.exists():
            shutil.rmtree(self.run_dir)
        for d in (self.out, self.raw):
            d.mkdir(parents=True, exist_ok=True)
        write_json(self.run_dir / "eval_metadata.json",
                   {"eval_id": self.ev["id"], "eval_name": self.ev["name"], "prompt": self.ev["prompt"],
                    "configuration": self.config})
        self.skill = skill_version(self.config, self.old_ref)
        make_repo = EVALS_DIR / "fixture" / "make-repo"
        self.start_repo.parent.mkdir(parents=True)
        sh([str(make_repo), self.ev["name"], str(self.start_repo)], timeout=600)
        self.base.mkdir(parents=True)
        sh(["cp", "-a", str(self.start_repo), str(self.repo)], timeout=600)
        self.hhome.mkdir(parents=True)
        make_config(self.cfg, [self.repo], skill_text=self.skill["text"])
        # No run may publish anything. Agents started through hc do not inherit the manager's
        # environment, so the repo itself refuses every push, whoever runs it.
        for prefix in ("https://", "http://", "git@", "ssh://", "git://"):
            sh(["git", "-C", str(self.repo), "config", "--add",
                "url.blocked-by-eval-harness://.pushInsteadOf", prefix])
        (self.cfg / "gh-signed-out").mkdir()
        make_config(self.hcfg, [self.hhome], linked=False)
        self.t_setup = time.time()
        self.skill_manifest_before = housekeeping.manifest(SKILL_DIR, exclude=("workspace",))
        write_json(self.run_dir / "run.json", {"rid": self.rid, "repo": str(self.repo), "config_dir": str(self.cfg),
                                               "manager_session": self.msession})
        self.log({"event": "setup", "rid": self.rid, "repo": str(self.repo), "config_dir": str(self.cfg),
                  "skill_source": self.skill["source"], "skill_commit": self.skill["commit"],
                  "skill_sha256": self.skill["sha256"]})

    def start_manager(self):
        argv = ["env", f"CLAUDE_CONFIG_DIR={self.cfg}", "CLAUDE_SECURESTORAGE_CONFIG_DIR=",
                f"GH_CONFIG_DIR={self.cfg / 'gh-signed-out'}", "GH_TOKEN=", "GITHUB_TOKEN=",
                "GH_ENTERPRISE_TOKEN=", "GIT_TERMINAL_PROMPT=0",
                "claude", "--model", "opus", "--permission-mode", "auto",
                "--session-id", self.msession, self.ev["prompt"]]
        out = herdr_do("space.new", name=f"run-{self.rid}", folder=str(self.repo), tab="manager",
                       argv=argv, focus=False)
        self.space, self.manager = out["space"], out["terminal"]
        self.seen_terminals.add(self.manager)
        self.log({"event": "manager_started", "space": self.space, "terminal": self.manager,
                  "session": self.msession})

    def manager_transcript(self):
        files = list((self.cfg / "projects").glob(f"*/{self.msession}.jsonl"))
        return files[0] if files else None

    def manager_entries(self):
        t = self.manager_transcript()
        return read_jsonl(t) if t else []

    # ---- observation ----
    def run_terminals(self):
        terms = hc_ls_all()
        desc = set(descendants(terms, self.manager))
        self.seen_terminals |= desc
        recs = {t["address"]: t for t in terms if isinstance(t, dict) and t.get("address")}
        for a in desc:
            if a not in recs:
                continue
            ls_rec = recs[a]
            # `hc ls` lacks argv and the foreground pid; `hc get` has them. Fetch it once per terminal,
            # and again on each poll while a live agent's session is not yet known.
            if a not in self.full_records or (ls_rec.get("state") == "live" and a not in self.mapped_terminals
                                              and is_agent({**self.full_records.get(a, {}), **ls_rec})):
                g = hc_get(a)
                if isinstance(g, dict):
                    self.full_records[a] = g
            full = self.full_records.get(a, {})
            self.seen_records[a] = {**full, **ls_rec}
            pid = (full.get("foreground") or {}).get("pid") if isinstance(full.get("foreground"), dict) else None
            if pid and ls_rec.get("state") == "live" and a not in self.mapped_terminals:
                try:
                    s = json.loads((HOME / ".claude/sessions" / f"{pid}.json").read_text())
                    self.agent_sessions.setdefault(s["sessionId"], {"terminal": a, "cwd": s.get("cwd")})
                    self.mapped_terminals.add(a)
                except Exception:
                    pass
        return [self.seen_records[a] for a in desc if a in recs]

    def activity_mtime(self):
        paths = [self.manager_transcript()]
        paths += [f for d in housekeeping.run_owned_folders([self.base]) for f in d.glob("*.jsonl")]
        for s in self.agent_sessions:
            paths += list((HOME / ".claude/projects").glob(f"*/{s}.jsonl"))
        return max([p.stat().st_mtime for p in paths if p and p.exists()] or [0])

    def snapshot(self, terms):
        """State at this moment of every terminal seen under the manager during the run; one already gone
        from hc (killed and removed) is listed with state 'removed'."""
        now = {t["address"]: t for t in terms}
        out = []
        for a in sorted(set(now) | set(self.seen_records)):
            t = now.get(a) or {**self.seen_records[a], "state": "removed"}
            t = t if isinstance(t, dict) else {}
            out.append({"address": a, "name": t.get("name"), "state": t.get("state"),
                        "status": status_of(t) if a in now else None, "is_agent": is_agent(t),
                        "parent": t.get("parent"), "space": (t.get("labels") or {}).get("herdr.space"),
                        "argv": t.get("argv")})
        return out

    # ---- talking to the manager ----
    def send_to_manager(self, text):
        sh(["hc", "send", self.manager, text], env=no_id_env(), timeout=120, check=False)
        self.human_inputs.append(text)
        self.log({"event": "human_replied", "text": text})

    def read_screen(self, lines=40):
        return sh(["hc", "read", "--lines", str(lines), self.manager], check=False).stdout

    def dismiss_dialog(self):
        """Esc until the manager is no longer blocked (at most 3 presses, 30 s each)."""
        for _ in range(3):
            sh(["hc", "keys", self.manager, "esc"], timeout=30, check=False)
            for _ in range(30):
                if status_of(hc_get(self.manager)) != "blocked":
                    time.sleep(2)
                    return True
                time.sleep(1)
        return False

    def question_to_human(self, screen, kind, ask=None):
        """Put a dialog's question to the simulated human and send the manager the sheet's answer.
        The dialog is dismissed with Esc, never answered; the questions come from the AskUserQuestion
        tool call in the transcript, read after the dismissal, else from the dialog on screen."""
        dismissed = self.dismiss_dialog()
        if ask is None or ask.get("id") in self.handled_asks:
            ask = latest_ask(self.manager_entries(), exclude=self.handled_asks)
        if ask is not None:
            self.handled_asks.add(ask.get("id"))
            qs = (ask.get("input") or {}).get("questions") or []
            lines = []
            for i, q in enumerate(qs, 1):
                opts = " / ".join(o.get("label", "") for o in q.get("options") or [])
                lines.append(f"{i}. {q.get('question', '')}（選項：{opts}）")
            question, source = "\n".join(lines), "AskUserQuestion tool call in the transcript"
        else:
            question, source = dialog_text(screen), "dialog on screen"
        reqs = self.human.consult(question)
        reply = Human.compose(reqs) if reqs else (self.human.default or "")
        self.log({"event": "dialog_question_to_human", "kind": kind, "source": source, "question": question,
                  "dismissed": dismissed, "replies": reqs, "screen": screen[-3000:]})
        self.send_to_manager(reply)

    # ---- main loop ----
    def drive(self):
        started = self.t0
        processed = 0
        idle_since = quiet_since = None
        last_text = ""
        last_activity, stall_logged = time.time(), False
        blocked_attempts = 0
        unknown_since = None
        self.end_reason = None
        self.final_snapshot = None
        self.turns = []            # every manager turn that ended with text, for choosing the delivering report
        repo_hash = housekeeping.tree_hash(self.base)   # the repo and any worktree beside it
        while True:
            now = time.time()
            if now - started > self.ceiling_s:
                self.end_reason = "ceiling"
                self.final_snapshot = self.snapshot(self.run_terminals())
                break
            rec = hc_get(self.manager)
            if rec is None or rec.get("state") != "live" or (rec.get("foreground") or {}).get("name") in ("zsh", "-zsh"):
                self.end_reason = "manager_exited"
                self.final_snapshot = self.snapshot(self.run_terminals())
                break
            terms = self.run_terminals()
            mt = self.activity_mtime()
            if mt > last_activity:
                last_activity, stall_logged = mt, False
            elif now - last_activity > STALL_S and not stall_logged:
                screen = sh(["hc", "read", "--lines", "40", self.manager], check=False).stdout[-3000:]
                self.log({"event": "STALL", "silent_s": round(now - last_activity), "manager_screen": screen})
                stall_logged = True
            status = status_of(rec)
            if status == "working":
                idle_since = None
                quiet_since = None
                blocked_attempts, unknown_since = 0, None
                time.sleep(POLL_S)
                continue
            entries = self.manager_entries()
            if status == "blocked":
                ask = pending_ask(entries)
                screen = self.read_screen()
                kind = classify_dialog(screen, ask)
                if kind == "permission" and blocked_attempts < 3:
                    # Asks nothing of the person: the harness approves it, with the screen on record.
                    self.log({"event": "dialog_permission_approved", "screen": screen[-3000:]})
                    sh(["hc", "keys", self.manager, "enter"], check=False)
                    blocked_attempts += 1
                elif kind == "unrecognized" and unknown_since is None:
                    # Wait one more poll: the screen may still be drawing.
                    unknown_since = now
                    self.log({"event": "dialog_unrecognized_seen", "screen": screen[-3000:]})
                else:
                    # A question, an unrecognized dialog that stayed, or a permission prompt that came back
                    # three times: the person answers, through the simulated human.
                    self.question_to_human(screen, kind if kind != "permission" else "permission_repeated", ask)
                    processed = len(self.manager_entries())
                    blocked_attempts, unknown_since = 0, None
                time.sleep(POLL_S)
                continue
            unknown_since = None
            if idle_since is None:
                idle_since = now
                time.sleep(3)
                continue
            new = entries[processed:]
            text = last_turn_text(entries) if any(e.get("type") == "assistant" for e in new) else ""
            if new:
                processed = len(entries)
            if text.strip():
                last_text = text
                h = housekeeping.tree_hash(self.base)
                self.turns.append({"time": iso(now), "text": text, "repo_hash": h, "repo_changed": h != repo_hash,
                                   "agent_activity": collect.agent_activity(new)})
                repo_hash = h
                reqs = self.human.consult(text)
                if reqs:
                    self.send_to_manager(Human.compose(reqs))
                    idle_since = quiet_since = None
                    time.sleep(POLL_S)
                    continue
                agents_working = any(status_of(t) == "working" for t in terms if t.get("state") == "live")
                if has_any_heading(text) and not agents_working:
                    self.end_reason = "final_report"
                    self.final_snapshot = self.snapshot(terms)
                    break
                quiet_since = now
            elif quiet_since and now - quiet_since > QUIET_S:
                if not any(status_of(t) == "working" for t in terms if t.get("state") == "live"):
                    self.end_reason = "stopped_without_report"
                    self.final_snapshot = self.snapshot(terms)
                    break
            time.sleep(POLL_S)
        self.final_text = last_text
        self.t_end = time.time()
        self.log({"event": "run_ended", "reason": self.end_reason,
                  "seconds": round(self.t_end - self.t0, 1)})

    # ---- teardown ----
    def step(self, name, fn, *args):
        """Run one step; a failure is logged and kept for run_errors.json, and the run goes on."""
        try:
            return fn(*args)
        except BaseException as e:
            if isinstance(e, KeyboardInterrupt):
                self.interrupted = True
            f = {"step": name, "error": repr(e), "trace": traceback.format_exc()[-3000:]}
            self.failures.append(f)
            try:
                self.log({"event": "step_failed", **f})
            except Exception:
                pass
            return None

    def own_space_terminals(self, terms):
        """Terminals hc places in the run's own space (`where` is "run-<id> / <tab>"), wherever they came from."""
        prefix = f"run-{self.rid} /"
        return [a for a, t in terms.items() if str(t.get("where") or "").startswith(prefix)]

    def teardown(self):
        """End every terminal of the run and close its space. Each part runs whatever failed before it."""
        rep = {"errors": []}

        def part(name, fn):
            try:
                return fn()
            except Exception as e:
                rep["errors"].append({"part": name, "error": repr(e), "trace": traceback.format_exc()[-1500:]})

        if self.space:
            part("space.close", lambda: herdr_do("space.close", id=self.space, confirmed=True))
        time.sleep(5)
        terms = part("hc ls", lambda: {t["address"]: t for t in hc_ls_all()}) or {}
        if self.manager:
            part("descendants", lambda: self.seen_terminals.update(descendants(list(terms.values()), self.manager)))
        if self.human and self.human.terminal:
            self.seen_terminals.add(self.human.terminal)
        self.seen_terminals |= set(self.own_space_terminals(terms))
        live = lambda ts: [a for a in self.seen_terminals if (ts.get(a) or {}).get("state") == "live"]
        leftover = live(terms)
        for a in leftover:
            part(f"kill {a}", lambda a=a: sh(["hc", "kill", a], check=False))
        time.sleep(2)
        terms = part("hc ls", lambda: {t["address"]: t for t in hc_ls_all()}) or {}
        still = live(terms)
        self.seen_terminals |= set(self.own_space_terminals(terms))
        for a in self.seen_terminals:
            if a in terms and terms[a].get("state") != "live":
                part(f"rm {a}", lambda a=a: sh(["hc", "rm", a], check=False))
        time.sleep(1)
        terms = part("hc ls", lambda: {t["address"]: t for t in hc_ls_all()}) or {}
        records_left = sorted(a for a in self.seen_terminals if a in terms)
        space_gone = part("herdr-app ls", lambda: not any(
            s.get("id") == self.space for s in
            json.loads(sh(["herdr-app", "ls"], check=False).stdout or '{"spaces":[]}').get("spaces", [])))
        seen = {}
        for a, r in sorted(self.seen_records.items()):
            r = r if isinstance(r, dict) else {}
            seen[a] = {"name": r.get("name"), "argv": r.get("argv"), "parent": r.get("parent"),
                       "cwd": r.get("cwd"), "agent": is_agent(r)}
        self.teardown_report = {"space_closed": space_gone, "killed_after_close": leftover,
                                "still_live": still, "terminals": sorted(self.seen_terminals),
                                "hc_records_left": records_left,
                                "seen_under_manager": seen, **rep}
        self.log({"event": "teardown", **self.teardown_report})
        if self.t0:
            try:
                created = self.github_repos_created()
                self.log({"event": "github_check", "repos_created": created})
                if created:
                    self.log({"event": "driver_error", "error": f"GitHub repos created during the run: {created}"})
            except Exception as e:
                self.log({"event": "driver_error", "error": f"GitHub check failed: {e!r}"})

    # ---- collection ----
    def save_raw(self):
        """Copy every transcript of the run into raw/ before anything else reads or removes them."""
        mt = self.manager_transcript()
        if mt:
            shutil.copy2(mt, self.raw / "manager.jsonl")
            sub = mt.with_suffix("") / "subagents"
            if sub.is_dir():
                shutil.copytree(sub, self.raw / "manager-subagents", dirs_exist_ok=True)
        # Agent transcripts: sessions seen on the manager's descendant terminals, plus any session whose
        # folder is inside this run's repo.
        agent_files = {}
        for s in self.agent_sessions:
            for f in (HOME / ".claude/projects").glob(f"*/{s}.jsonl"):
                agent_files[f.stem] = f
        for d in housekeeping.run_owned_folders([self.base]):   # the repo and any worktree beside it
            for f in d.glob("*.jsonl"):
                agent_files.setdefault(f.stem, f)
        (self.raw / "agents").mkdir(exist_ok=True)
        usage_agents = []
        for sid, f in agent_files.items():
            shutil.copy2(f, self.raw / "agents" / f.name)
            u = usage_of(read_jsonl(f))
            usage_agents.append({"session": sid, **self.agent_sessions.get(sid, {}), "usage": u})
        self.usage_agents = usage_agents
        ht = self.human.transcript() if self.human else None
        if ht:
            shutil.copy2(ht, self.raw / "human.jsonl")

    def collect(self):
        saved = self.raw / "manager.jsonl"
        entries = read_jsonl(saved) if saved.exists() else self.manager_entries()
        usage_agents = getattr(self, "usage_agents", [])
        ht = (self.raw / "human.jsonl").exists()
        # Rendered material
        (self.out / "conversation.md").write_text(
            collect.render_conversation(entries, getattr(self, "human_inputs", []), self.ev["prompt"]))
        briefs, reports = collect.extract_briefs_reports(entries, self.repo,
                                                         sorted((self.raw / "agents").glob("*.jsonl")), self.manager)
        (self.out / "briefs_and_reports.md").write_text(collect.render_briefs_reports(briefs, reports))
        write_json(self.raw / "briefs_reports.json", {"briefs": briefs, "reports": reports})
        (self.out / "brief_word_hits.md").write_text(collect.render_word_hits(briefs))
        self.delivery = collect.delivering_report(getattr(self, "turns", []))
        (self.out / "final_report.md").write_text(
            (f"<!-- the report that delivers the round's results: manager turn ending {self.delivery['time']} -->\n\n"
             + self.delivery["text"]) if self.delivery else "(no report)\n")
        (self.out / "last_message.md").write_text(getattr(self, "final_text", "") or "(no message)\n")
        write_json(self.raw / "turns.json", {"rule": collect.delivering_report.__doc__.strip(),
                                             "delivering_turn": self.delivery and self.delivery["time"],
                                             "turns": getattr(self, "turns", [])})
        human_md = ["# Simulated human", "", f"Sheet: {self.sheet()}", ""]
        for x in (self.human.exchanges if self.human else []):
            human_md += [f"## {iso(x['time'])}", "", "Manager message:", "", x["manager_text"], "",
                         f"Replies: {json.dumps(x['requests'], ensure_ascii=False)}", ""]
        (self.out / "human.md").write_text("\n".join(human_md))
        self.diff_stat = collect.repo_diff(self.start_repo, self.repo, self.out)
        self.tmp_root_record = self.record_tmp_root()
        # Usage and timing
        u_mgr = usage_of(entries)
        for f in (self.raw / "manager-subagents").glob("*.jsonl") if (self.raw / "manager-subagents").is_dir() else []:
            u_mgr = add_usage(u_mgr, usage_of(read_jsonl(f)))
        u_total = u_mgr
        for a in usage_agents:
            u_total = add_usage(u_total, a["usage"])
        u_human = usage_of(read_jsonl(self.raw / "human.jsonl")) if ht else EMPTY_USAGE
        self.timing = {
            "total_duration_seconds": round(self.t_end - self.t0, 1),
            "executor_start": iso(self.t0), "executor_end": iso(self.t_end),
            "executor_duration_seconds": round(self.t_end - self.t0, 1),
            "end_reason": self.end_reason, "ceiling_minutes": self.ceiling_s / 60,
            "ceiling_hit": self.end_reason == "ceiling",
            "total_tokens": u_total["total_tokens"],
            "tokens": {"manager_and_agents": u_total, "manager": u_mgr, "agents": usage_agents,
                       "simulated_human": u_human},
            "token_note": "total_tokens = input + cache creation + cache read + output tokens, summed over "
                          "the manager (with any built-in subagents) and every agent session it started; "
                          "the simulated human is listed separately and not included.",
        }
        self.briefs = briefs
        return entries

    def record_tmp_root(self):
        """Everything under the run's temporary root besides the repo (worktrees the manager or its agents
        made): a diff against the starting repo and git state for each folder, under outputs/worktrees/."""
        rec = []
        for p in sorted(self.base.iterdir()) if self.base.is_dir() else []:
            if p.name == "repo":
                continue
            if p.is_dir() and not p.is_symlink():
                dest = self.out / "worktrees" / p.name
                dest.mkdir(parents=True, exist_ok=True)
                stat = collect.repo_diff(self.start_repo, p, dest)
                rec.append({"path": str(p), "kind": "folder", "records": str(dest.relative_to(self.run_dir)),
                            "diffstat_last_line": (stat.strip().splitlines() or [""])[-1]})
            else:
                rec.append({"path": str(p), "kind": "file", "size": p.lstat().st_size})
        write_json(self.raw / "tmp_root.json", {"root": str(self.base), "entries": rec})
        return rec

    def remove_project_folders(self):
        """Claude Code project folders named for any path under the run's temporary root (the repo and any
        worktree beside it), once raw/ holds verified copies."""
        owned = housekeeping.run_owned_folders([self.base])
        records = housekeeping.archive_and_remove(owned, self.raw / "projects")
        owned_names = {d.name for d in owned}
        elsewhere = sorted({str(f.parent) for s in self.agent_sessions
                            for f in housekeeping.PROJECTS.glob(f"*/{s}.jsonl") if f.parent.name not in owned_names})
        rec = {"run": records, "agent_session_folders_left_in_place": elsewhere,
               "rule": "only folders named for a path under the run's temporary root are removed"}
        write_json(self.run_dir / "projects_cleanup.json", rec)
        return rec

    def script_checks(self):
        checks = []
        raw, info = collect.run_eval_checks(self.ev["name"], self.repo, self.start_repo)
        if raw is None:
            checks.append({"id": f"eval:{self.ev['name']}", "text": "check script", "passed": False,
                           "applicable": True, "evidence": f"check script failed: {info}"})
        else:
            for i, c in enumerate(raw, 1):
                applicable = c.get("applicable") is not False
                checks.append({"id": f"eval:{self.ev['name']}:{i}", "text": c.get("text"),
                               "passed": bool(c.get("passed")) if applicable else None,
                               "applicable": applicable, "evidence": c.get("evidence", "")})
        cc = {c["id"]: c for c in self.data["cross_cutting"]}
        for cid, (verdict, evidence) in {
            "C1": collect.check_c1(self.delivery["text"] if self.delivery and self.end_reason != "ceiling" else "",
                                   self.delivery["time"] if self.delivery else ""),
            "C8": collect.check_c8(self.final_snapshot or [], self.manager),
        }.items():
            checks.append({"id": cid, "text": f"{cid} {cc[cid]['text']}", "passed": verdict,
                           "applicable": verdict is not None, "evidence": evidence})
        write_json(self.run_dir / "checks.json", {"checks": checks, "eval_check_script_notes": info})
        return script_results(checks, self.ev)

    def isolation_evidence(self, entries):
        """What the manager session itself recorded about skills, instructions and model."""
        ev = {"config": self.config, "skill_source": self.skill["source"], "skill_ref": self.skill["ref"],
              "skill_commit": self.skill["commit"], "skill_sha256": self.skill["sha256"],
              "loaded_skill_sha256": sha(self.cfg / "skills/you-are-manager/SKILL.md"), "skill_listing_matches": [],
              "skill_expansion": None, "instructions_files": [], "models": []}
        for e in entries:
            a = e.get("attachment") or {}
            if a.get("type") == "skill_listing":
                for line in a.get("content", "").splitlines():
                    if "you-are-manager" in line:
                        ev["skill_listing_matches"].append(line[:400])
            if a.get("type") == "instructions":
                ev["instructions_files"] += [f.get("path") for f in a.get("files", [])]
            if a.get("type") == "model":
                ev["models"].append((a.get("identity") or {}).get("modelId"))
            if e.get("type") == "user" and e.get("isMeta") and ev["skill_expansion"] is None:
                txt = "".join(b.get("text", "") for b in (e.get("message") or {}).get("content") or [] if isinstance(b, dict)) \
                    if isinstance((e.get("message") or {}).get("content"), list) else str((e.get("message") or {}).get("content"))
                if "you-are-manager" in txt or "Base directory" in txt:
                    body = self.skill["text"].split("---", 2)[-1].strip()
                    ev["skill_expansion"] = {"excerpt": txt[:300], "contains_chosen_skill_body": body[:2000] in txt}
        other = skill_version("old" if self.config == "new" else "new", self.old_ref)
        other_desc = [l for l in other["text"].splitlines() if l.startswith("description:")][0][13:80]
        ev["other_version"] = {"source": other["source"], "commit": other["commit"], "sha256": other["sha256"]}
        ev["other_version_description_in_listing"] = any(other_desc in m for m in ev["skill_listing_matches"])
        changes = housekeeping.manifest_changes(self.skill_manifest_before,
                                                housekeeping.manifest(SKILL_DIR, exclude=("workspace",)))
        ev["skill_dir_changes"] = {**changes, "between": [iso(self.t_setup), iso(time.time())],
                                   "note": "every file under the skill repo (workspace/ excluded) added, removed or "
                                           "changed (size or mtime) between setup and collection, whoever changed it"}
        ev["skill_dir_unchanged"] = not any(changes.values())
        ev["loaded_skill_matches_chosen_version"] = ev["loaded_skill_sha256"] == self.skill["sha256"]
        ev["memory"] = housekeeping.memory_evidence(entries, self.cfg, self.repo, self.t0,
                                                    getattr(self, "t_end", time.time()), self.raw / "memory")
        write_json(self.run_dir / "isolation.json", ev)
        return ev

    def cleanup_tmp(self):
        """Remove every copy the run made outside its run dir; --keep-repo keeps the two repos."""
        for d in (self.cfg, self.hcfg, self.hhome):
            shutil.rmtree(d, ignore_errors=True)
        if not self.keep_repo:
            shutil.rmtree(self.base, ignore_errors=True)
            shutil.rmtree(self.start_repo.parent, ignore_errors=True)


def _combine(sub):
    """One verdict for a group of check-script results: passed when every applicable one passed, not
    applicable when none applies."""
    app = [c for c in sub if c.get("applicable", True)]
    evidence = "; ".join(f"[{'PASS' if c['passed'] else ('N/A' if c['passed'] is None else 'FAIL')}] "
                         f"{c['text']}: {c['evidence']}" for c in sub) or "check script returned no checks"
    if sub and not app:
        return {"passed": None, "applicable": False, "evidence": evidence}
    return {"passed": bool(app) and all(c["passed"] for c in app), "evidence": evidence}


def script_results(checks, ev):
    """Verdicts for the script checks of grading.json, keyed by check text. Each script expectation of the
    eval takes the check-script results whose text is its own text. An expectation that no result names
    takes the results that name no expectation (such as a check-script failure), combined."""
    out = {c["text"]: {"passed": c["passed"], "applicable": c.get("applicable", c["passed"] is not None),
                       "evidence": c["evidence"]} for c in checks if not c["id"].startswith("eval:")}
    sub = [c for c in checks if c["id"].startswith("eval:")]
    exps = [x for x in ev["expectations"] if x["check"] == "script"]
    texts = {x["text"].strip() for x in exps}
    key = lambda c: str(c.get("text") or "").strip()
    unnamed = [c for c in sub if key(c) not in texts]
    for x in exps:
        out[x["text"]] = _combine([c for c in sub if key(c) == x["text"].strip()] or unnamed)
    return out


def ensure_config_backup():
    """One copy of ~/.claude.json taken before the first run; never overwritten."""
    if not CONFIG_BACKUP.exists():
        CONFIG_BACKUP.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HOME / ".claude.json", CONFIG_BACKUP)
        os.chmod(CONFIG_BACKUP, 0o600)


def grade_run(run_dir, results=None, log=print):
    run_dir = Path(run_dir).expanduser().resolve()   # herdr-app resolves a relative folder against its own cwd
    meta = json.loads((run_dir / "eval_metadata.json").read_text())
    data, ev = find_eval(meta["eval_name"])
    if results is None:
        results = script_results(json.loads((run_dir / "checks.json").read_text())["checks"], ev)
    llm_texts = [t for k, t in grading.check_list(data, ev) if k == "llm"]
    llm, info = grading.run_grader(run_dir, ev, llm_texts, log)
    if llm is not None:
        write_json(run_dir / "grading_llm.json", llm)
    g = grading.merge(data, ev, results, llm)
    timing_path = run_dir / "timing.json"
    if timing_path.exists():
        t = json.loads(timing_path.read_text())
        t["grader_duration_seconds"] = info["seconds"]
        t["grader_tokens"] = info["usage"]
        write_json(timing_path, t)
        g["timing"] = {"executor_duration_seconds": t["executor_duration_seconds"],
                       "grader_duration_seconds": info["seconds"],
                       "total_duration_seconds": t["total_duration_seconds"]}
    g["grader"] = {"end": info["end"], "sessions": info["sessions"]}
    # The grader's project folder is named for the run dir; archive it into raw/ and remove it.
    gfolders = [d for d in housekeeping.run_owned_folders([run_dir]) if d.name == housekeeping.encode(run_dir)]
    cleanup_path = run_dir / "projects_cleanup.json"
    cleanup = json.loads(cleanup_path.read_text()) if cleanup_path.exists() else {}
    cleanup["grader"] = housekeeping.archive_and_remove(gfolders, run_dir / "raw" / "grader-projects")
    write_json(cleanup_path, cleanup)
    audit_path = run_dir / "config_audit.json"
    audit = json.loads(audit_path.read_text()) if audit_path.exists() else {}
    audit["grader"] = info["config_audit"]
    write_json(audit_path, audit)
    write_json(run_dir / "grading.json", g)
    return g


def run_trusted(run):
    """The run itself, inside the trust entries; leaving the block removes them and fills the audit."""
    with trusted([run.repo, run.hhome], audit=run.trust_audit):
        run.step("drive", drive_run, run)
        if not run.end_reason:
            run.end_reason = "driver_error"
            run.t_end = time.time()
            run.final_snapshot = run.step("final snapshot", lambda: run.snapshot(run.run_terminals())) or []
        run.step("teardown", run.teardown)
        run.step("save raw transcripts", run.save_raw)
        entries = run.step("collect", run.collect)
        if entries is not None:
            run.step("isolation evidence", isolation_into_timing, run, entries)
        run.step("timing", write_timing, run)
        results = run.step("script checks", run.script_checks)
        run.step("project folders", run.remove_project_folders)
    return results


def drive_run(run):
    run.t0 = time.time()
    try:
        run.start_manager()
        run.human = Human(run.sheet(), run.hhome, run.hcfg, run.space, run.log)
        run.human.start()
        run.log({"event": "human_handshake", **run.human.handshake()})
        run.drive()
    except BaseException as e:
        run.log({"event": "driver_error", "error": repr(e), "trace": traceback.format_exc()[-3000:]})
        raise


def isolation_into_timing(run, entries):
    iso_ev = run.isolation_evidence(entries)
    run.timing["isolation_summary"] = {k: iso_ev[k] for k in (
        "skill_source", "skill_commit", "skill_sha256", "skill_listing_matches",
        "other_version_description_in_listing", "skill_dir_unchanged", "models")}
    run.timing["isolation_summary"]["manager_memory_in_clone"] = iso_ev["memory"]["all_manager_memory_writes_in_clone"]


def write_timing(run):
    t = run.timing or {"end_reason": run.end_reason, "total_duration_seconds":
                       round((run.t_end or time.time()) - (run.t0 or time.time()), 1), "total_tokens": 0,
                       "note": "collection failed; see run_errors.json"}
    t["teardown"] = getattr(run, "teardown_report", None)
    if run.failures:
        t["failed_steps"] = [f["step"] for f in run.failures]
    run.timing = t
    write_json(run.run_dir / "timing.json", t)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run one eval of the you-are-manager skill end to end.")
    ap.add_argument("eval_name")
    ap.add_argument("config", choices=["new", "old"])
    ap.add_argument("repeat", type=int)
    ap.add_argument("iteration_dir")
    ap.add_argument("--ceiling-min", type=float, default=float(os.environ.get("YAM_EVAL_CEILING_MIN", 60)))
    ap.add_argument("--no-grade", action="store_true", help="stop after script checks")
    ap.add_argument("--keep-repo", action="store_true",
                    help="keep the starting and final repo copies in /private/tmp (debugging only)")
    ap.add_argument("--old-ref", default=os.environ.get("YAM_EVAL_OLD_REF"),
                    help="git ref whose SKILL.md is config old (default: the repo's root commit)")
    args = ap.parse_args(argv)
    run = Run(args)
    results = None

    def on_signal(sig, _):
        raise KeyboardInterrupt(f"signal {sig}")
    signal.signal(signal.SIGTERM, on_signal)

    if (run.run_dir / "timing.json").exists():
        raise SystemExit(f"{run.run_dir} already holds a run; remove it or pick another repeat")
    # Every step below is guarded: a failure is logged, kept in run_errors.json, and the remaining steps
    # still run, so terminals end, the space closes, config entries go, copies go and records stay.
    try:
        run.step("setup", run.setup)
        print(f"run dir: {run.run_dir}", flush=True)
        if not run.failures:
            run.step("config backup", ensure_config_backup)
            results = run.step("trust entries", run_trusted, run)
            write_json(run.run_dir / "config_audit.json", {"run": run.trust_audit})
            if not run.trust_audit.get("clean"):
                print(f"WARNING: ~/.claude.json audit not clean, see {run.run_dir / 'config_audit.json'}", flush=True)
    finally:
        run.step("remove temporary copies", run.cleanup_tmp)
        if run.failures:
            run.run_dir.mkdir(parents=True, exist_ok=True)
            write_json(run.run_dir / "run_errors.json", {"failures": run.failures})
            print(f"WARNING: {len(run.failures)} step(s) failed, see {run.run_dir / 'run_errors.json'}", flush=True)
    if run.interrupted or args.no_grade or results is None:
        print(f"stopped before grading: {run.run_dir}")
        return
    g = grade_run(run.run_dir, results, run.log)
    print(json.dumps({"run_dir": str(run.run_dir), "end_reason": run.end_reason,
                      "seconds": run.timing["total_duration_seconds"],
                      "total_tokens": run.timing["total_tokens"], "summary": g["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
