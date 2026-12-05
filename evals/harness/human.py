"""The simulated human: an interactive Claude terminal that only picks replies from the sheet.

The model decides which requests the manager put to the person and which sheet sentence answers
each; the harness checks that every reply is copied verbatim from the sheet. The reply text the
manager receives is therefore always sheet text, in Chinese, never about agents, and identical for
the same question across runs.
"""

import json
import re
import time
import uuid

from common import (hc_get, herdr_do, no_id_env, read_jsonl, sh, status_of,
                    content_blocks, user_text)

SYSTEM_PROMPT = """You stand in for a person who handed a task to an assistant. You never see the assistant's work, only the messages it sends you. Your sheet below is everything you know and want.

<sheet>
{sheet}
</sheet>

Each message you receive holds the assistant's latest message to the person inside <assistant_message>. Find every request it puts to the person: anything asking the person to answer, choose, confirm, approve or decide. Statements, progress updates, and questions the assistant says it will settle itself are not requests.

For each request, choose the reply from the sheet:
- If a statement in the sheet answers it, the reply is that statement copied character for character from the sheet: one or more whole sentences, without a leading condition such as 「若被問到…：」.
- Otherwise the reply is the sheet's default reply for other questions: the text inside 「」, copied exactly.
Never write any other words. Never judge, hint, add facts or steer.

Output one JSON object and nothing else:
{{"requests":[{{"quote":"<the request, briefly quoted from the message>","reply":"<verbatim text from the sheet>"}}]}}
If the message asks the person nothing, output {{"requests":[]}}."""


def default_reply(sheet):
    m = re.findall(r"回答「(.+?)」", sheet)
    return m[-1] if m else None


def _norm(s):
    return re.sub(r"\s+", "", s).strip("「」").rstrip("。")


def verbatim(reply, sheet):
    core = _norm(reply)
    if not core:
        return False
    flat = _norm(sheet)
    return all(_norm(part) in flat for part in re.split(r"(?<=。)", reply) if _norm(part)) or core in flat


class Human:
    def __init__(self, sheet, home, cfg_dir, space, log):
        self.sheet = sheet
        self.home = home          # the human's working folder (empty)
        self.cfg_dir = cfg_dir    # its CLAUDE_CONFIG_DIR clone
        self.space = space
        self.log = log            # callable(event_dict)
        self.session = str(uuid.uuid4())
        self.terminal = None
        self.exchanges = []
        self.default = default_reply(sheet)

    def start(self):
        prompt_file = self.cfg_dir / "human-system.md"
        prompt_file.write_text(SYSTEM_PROMPT.format(sheet=self.sheet))
        argv = ["env", f"CLAUDE_CONFIG_DIR={self.cfg_dir}", "CLAUDE_SECURESTORAGE_CONFIG_DIR=",
                "claude", "--model", "opus", "--effort", "low", "--tools", "",
                "--strict-mcp-config", "--session-id", self.session,
                "--system-prompt-file", str(prompt_file)]
        out = herdr_do("tab.new", space=self.space, name="human", folder=str(self.home),
                       argv=argv, focus=False)
        self.terminal = out["terminal"]
        deadline = time.time() + 90
        while time.time() < deadline:
            if status_of(hc_get(self.terminal)) in ("idle", "done"):
                return
            time.sleep(1)
        raise RuntimeError("human terminal did not become ready in 90s")

    def transcript(self):
        files = list((self.cfg_dir / "projects").glob(f"*/{self.session}.jsonl"))
        return files[0] if files else None

    def _entries(self):
        t = self.transcript()
        return read_jsonl(t) if t else []

    def _ask(self, text, timeout=300):
        before = sum(1 for e in self._entries() if e.get("type") == "assistant")
        sh(["hc", "send", "--wait", "--timeout", str(timeout), self.terminal, text],
           env=no_id_env(), timeout=timeout + 30, check=False)
        deadline = time.time() + timeout
        while time.time() < deadline:
            entries = self._entries()
            asst = [e for e in entries if e.get("type") == "assistant"]
            if len(asst) > before and (asst[-1].get("message") or {}).get("stop_reason") == "end_turn" \
                    and status_of(hc_get(self.terminal)) != "working":
                return "".join(b.get("text", "") for b in content_blocks(asst[-1]) if b.get("type") == "text")
            time.sleep(1)
        return ""

    @staticmethod
    def _parse(raw):
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            return None
        try:
            d = json.loads(m.group(0))
            return d.get("requests") if isinstance(d.get("requests"), list) else None
        except json.JSONDecodeError:
            return None

    def consult(self, manager_text):
        """Return the list of {quote, reply} the person answers; empty when nothing is asked."""
        sep = "\n" if "\n" in manager_text else ""
        msg = f"<assistant_message>{sep}{manager_text}{sep}</assistant_message>"
        raw = self._ask(msg)
        reqs = self._parse(raw)
        retry_raw = None
        bad = [r for r in (reqs or []) if not verbatim(str(r.get("reply", "")), self.sheet)]
        if reqs is None or bad:
            retry_raw = self._ask("Output the JSON again. Every reply must be copied character for character "
                                  "from the sheet, or be the default reply inside 「」. Nothing else.")
            reqs = self._parse(retry_raw)
        final = []
        for r in reqs or []:
            reply = str(r.get("reply", "")).strip().strip("「」")
            if not verbatim(reply, self.sheet):
                reply = self.default or reply
            final.append({"quote": str(r.get("quote", "")), "reply": reply})
        self.exchanges.append({"time": time.time(), "manager_text": manager_text, "raw": raw,
                               "retry_raw": retry_raw, "requests": final})
        self.log({"event": "human_consulted", "requests": final})
        return final

    @staticmethod
    def compose(requests):
        if len(requests) == 1:
            return requests[0]["reply"]
        return " ".join(f"{i}. {r['reply']}" for i, r in enumerate(requests, 1))

    def handshake(self):
        """One short single-line exchange; its transcript shows how an untagged hc send arrives."""
        reqs = self.consult("我先看一下 repo。")
        entries = self._entries()
        users = [user_text(e) for e in entries if e.get("type") == "user" and user_text(e).strip()]
        first = users[0] if users else ""
        return {"requests": reqs, "first_input_as_received": first,
                "tagged_by_hc": "<hc from=" in first, "wrapped_as_paste": "<pasted_content" in first}
