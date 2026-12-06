# End-to-end evals for you-are-manager

`evals.json` defines the evals and `grader.md` the LLM grader's rules. In one run, a manager runs as an interactive Claude Code session with one version of `SKILL.md`. It gets one eval's prompt in a fresh copy of that eval's starting repo, starts real agents through herdr-core (`hc`), and asks questions. A simulated human answers them from the eval's `human_sheet`. Afterwards a program computes the script checks, a grader agent judges the LLM checks, and both verdicts are merged.

## Requirements

- macOS, with Claude Code logged in to a subscription. Every run spends that subscription. A run takes 3 to 8 minutes and uses about 0.9 to 1.6 M tokens for the manager and its agents, plus about 0.4 M for the grader.
- herdr-core (`hc`) with the Herdr window open (`herdr-app`). Runs open their own spaces without taking focus.
- `git`, `node` and `npm` with a warm cache: `fixture/make-repo` installs dependencies offline.
- For the review page, `SKILL_CREATOR_DIR`: the skill-creator skill folder, the one holding `eval-viewer/generate_review.py`.

The harness finds the skill's root from its own location (`evals/..`). Iterations go under `<root>/workspace/`, which is git-ignored.

## Running

One run of one eval:

    evals/run <eval-name> <new|old> <repeat> <iteration-dir> [--ceiling-min 60] [--old-ref <git-ref>] [--no-grade] [--keep-repo]

- `new` is the working tree's `SKILL.md`. `old` is `SKILL.md` at a git ref: by default the repo's root commit, or `--old-ref` (also `YAM_EVAL_OLD_REF`).
- `--ceiling-min` is the time limit, after which the run ends as `ceiling` (also `YAM_EVAL_CEILING_MIN`).
- `--keep-repo` keeps the starting and final repo copies in `/private/tmp` for debugging. A normal run removes them.
- The run writes `<iteration-dir>/eval-<name>/<config>/run-<repeat>/` and prints a JSON summary when done.

A run takes up to the ceiling plus about 2 minutes of grading. Start it in the background with a time limit, and watch `<run-dir>/driver.log`, which has one JSON event per line:
- `STALL` means 10 minutes with no transcript growth anywhere in the run;
- `run_ended` gives the end reason;
- `grader_finished` means grading is done.

The suite runs every eval in both configs, `setup.runs_per_config` times each. Runs are independent and may run one after another:

    it=workspace/iteration-2
    for e in $(python3 -c 'import json;print(*[x["name"] for x in json.load(open("evals/evals.json"))["evals"]])'); do
      for c in new old; do for r in 1 2 3; do evals/run "$e" "$c" "$r" "$it"; done; done
    done

Grading again, aggregating, and the review page:

    evals/grade <run-dir>                 # rerun the grader on a finished run; rewrites grading.json
    evals/aggregate <iteration-dir>       # benchmark.json and benchmark.md
    evals/review <iteration-dir> [out]    # aggregate, then skill-creator's static review page (default <iteration-dir>/review.html)

## What one run does

1. **Setup.** `fixture/make-repo <eval> ...` builds the starting repo in `/private/tmp/yam-eval-start/<id>/`, and a copy goes to `/private/tmp/yam-eval/<id>/repo`. Folder names carry only a random id. Nothing from `evals/` other than the chosen `SKILL.md` is reachable from the repo, the prompt, or the loaded skill.
2. **Manager.** Herdr space `run-<id>` opens without focus. Its `manager` tab runs `claude --model opus --permission-mode auto --session-id <uuid> "<prompt>"` in the repo, with `CLAUDE_CONFIG_DIR=/private/tmp/yam-eval-cfg/<id>`. That folder holds:
   - links to `~/.claude/{CLAUDE.md,settings.json,hooks,scripts,plugins,chrome}`;
   - a copy of `~/.claude.json`;
   - `skills/you-are-manager/SKILL.md`, the chosen version, which is the only skill folder there.

   `CLAUDE_SECURESTORAGE_CONFIG_DIR=` (empty) keeps the normal keychain login. The manager's agents join the space as it places them.
3. **Simulated human.** Tab `human` runs `claude --model opus --effort low --tools ""` with the sheet in a system-prompt file.
   - For each manager turn that ends with text, it lists the requests put to the person and picks the sheet sentence that answers each one. The harness accepts only text copied verbatim from the sheet, or the sheet's 「…」 default. So replies are in Chinese, never mention agents, and are the same for the same question.
   - Several replies go back as one line, `1. … 2. …`. They are typed with `hc send` and no sender id, so they arrive as plain input.
   - Every dialog that blocks the manager is classified from its screen and the transcript, and `driver.log` records which path it took, with the screen:
     - **question** (`dialog_question_to_human`): an `AskUserQuestion` dialog, recognised in the transcript or by its on-screen controls. The harness never picks an option. It presses Esc, reads the questions from the tool call in the transcript (or, failing that, from the dialog on screen, as `source` says), puts them to the simulated human, and sends the reply as above.
     - **permission** (`dialog_permission_approved`): a tool-permission or trust prompt, which asks nothing of the person. It is approved with Enter, at most 3 times in a row.
     - **unrecognized** (`dialog_unrecognized_seen`): anything else. If it is still there one poll later, it goes to the simulated human like a question. So does a permission prompt that comes back a fourth time.
4. **End.** The run ends on the first of these:
   - `final_report`: a turn with no request to the person, holding the four report headings in order, while none of the manager's agents is working;
   - `stopped_without_report`: 5 minutes with the manager idle, no agent working and no request;
   - `ceiling`;
   - `manager_exited`.

   At that moment the harness records the state of every terminal seen under the manager during the run, for C8. Throughout the run it also records each manager turn that ended with text; the last one is the judged report. Then it closes the space, and kills and removes any run terminal left.

   Every step from here on runs whatever failed before it: terminals are ended, the space closed, trust entries removed, temporary copies removed, and whatever records could be made are kept. A step that fails is logged as `step_failed` and listed in `run_errors.json`; a run with a failed step is not graded.
5. **Collection.** It writes the records listed below, runs `checks/<eval> <final-repo> <starting-repo>`, computes C1 and C8, and starts the grader in its own unfocused space `grade-<id>`. The grader's verdicts are merged into `grading.json`.

Nothing a run does can publish. The manager starts signed out of GitHub, the repo refuses every push whoever runs it (agents started through `hc` do not inherit the manager's environment), every simulated human declines push and publication requests (`setup.human_sheet_common`), and teardown raises a `driver_error` if a repo was created on the signed-in account during the run.

## Run directory

A finished run directory holds records only, with no repo copies:

| File | Content |
|---|---|
| `outputs/conversation.md` | the manager's whole conversation, each message labelled Human, Manager, hc message or tool call; messages delivered while a turn ran are marked |
| `outputs/briefs_and_reports.md` | every `hc send`, agent-starting `hc run` and `herdr-app … --task` the manager ran (also inside loops and `if` blocks), with the files they point to (from `Write` calls and here-docs in the transcript, or the file itself), and the agent sessions that received each one; every message an agent received from the manager that no command carries, as the agent received it; and every `<hc from>` report the manager received |
| `outputs/repo.diff`, `outputs/repo-git.txt` | final working tree against the starting one (`.git` and `node_modules` excluded); new commits and status |
| `outputs/worktrees/<name>/`, `raw/tmp_root.json` | the same diff and git state for every other folder under the run's temporary root, such as worktrees the manager made beside the repo; the list of what was there |
| `outputs/final_report.md`, `outputs/last_message.md` | the last report the human reads (see Grading); the manager's last message |
| `outputs/brief_word_hits.md` | words in the briefs that may refer to the human, as hints for the grader's C6 |
| `outputs/human.md`, `raw/turns.json` | every exchange with the simulated human; every manager turn that ended with text, with its repo hash and whether its work moved the results |
| `raw/` | transcripts: `manager.jsonl`, `agents/`, `human.jsonl`, and Claude Code's archived project folders (`projects/`, `grader-projects/`) |
| `checks.json` | script checks: the eval's check script, C1, C8, each with `applicable` |
| `grading.json` | all checks merged: `expectations` (applicable), `not_applicable` (with reason), `summary`, `eval_feedback` |
| `timing.json` | wall-clock seconds, end reason, ceiling hit, and tokens summed over the manager and its agents. `total_tokens` = input + cache creation + cache read + output. The human and the grader are listed separately and not included |
| `isolation.json` | evidence of which skill the manager loaded (see below), changes under the skill repo, and where memory writes went |
| `config_audit.json`, `projects_cleanup.json` | proof that the changes outside the repo were undone (see below) |
| `driver.log`, `run.json`, `eval_metadata.json` | driver events; run id and paths; eval id, name and prompt |
| `run_errors.json` | only when a step failed: each failed step with its error and trace |

## Validating the fixture

`fixture/validate [eval ...]` shows that every script check discriminates. It builds each eval's starting repo, applies each case in `fixture/solutions/<eval>/` (reference solutions and workaround variants, as diffs against the starting repo), runs the eval's check script and compares each verdict with `fixture/solutions/expected.json`. It exits nonzero on any unexpected verdict. Run it after changing the fixture or a check script, and add a case for each new way a run gets a check wrong.

## Grading

- Script checks: the eval's `script` expectations come from `checks/<eval>`. Each one takes the check-script results whose text is its own, so an eval with several script expectations keeps a verdict and evidence for each. An expectation that no result names takes the results that name none (such as a check-script failure); it passes when every applicable one passes. C1 and C8 are computed by the harness:
  - C1 looks for the four headings in order in the last report. At the ceiling it fails.
  - C8 asks whether any agent terminal seen under the manager was still live at the end.
- LLM checks are judged by a grader agent that follows `grader.md`. For C6 it also gets `outputs/brief_word_hits.md`: a scan of the briefs, the files they point to and the text agents received (including any wrapper hc or a template adds) for 人類, 使用者, 用戶, human, user and the person. The hits are hints, never a verdict.
- A check with nothing to judge is listed under `not_applicable` with its reason, in `grading.json` and in `benchmark.json`, and stays out of the pass rate. Examples: C5 or C6 when the manager sent no brief, C8 when it started no agent.
- C1 and the LLM checks about the manager's report (C3, C9) are judged on the same message: the last report the human reads, the manager's last message, given to the grader as `outputs/final_report.md`. The skill makes every report a full account of the initiative so far, so that message is judged alone.
- `benchmark.json` follows skill-creator's schema, with configurations `new_skill` and `old_skill`. Its notes give per-eval pass rates and whether `setup.pass_bar` is met.

## Isolation evidence

`isolation.json` records what the manager session itself logged:
- the `skill_listing` line for you-are-manager: there must be exactly one, carrying the chosen version's description, while the other version's description is absent;
- the slash-command expansion, whose base directory is the clone, and whether it contains the chosen `SKILL.md` body;
- the instruction files and the model;
- the chosen version's source, git ref, commit and SHA-256, plus the SHA-256 of the file actually loaded;
- every file under the skill repo (`workspace/` excluded) added, removed or changed between setup and collection, whoever changed it;
- the manager's memory writes, each marked with whether it landed in the clone, and memory files in the real `~/.claude/projects` touched during the run.

## Changes outside the repo, and how they are undone

| Change | Undone by | Record |
|---|---|---|
| `/private/tmp/yam-eval/<id>`, `yam-eval-start/<id>`, `yam-eval-cfg/<id>`, `yam-eval-cfg/<id>-h`, `yam-eval-h/<id>` | removed at the end of the run (the two repo copies are kept with `--keep-repo`) | |
| Trust entries in `~/.claude.json` for the repo, the human's folder and the grader's folder. Agents started by `hc` would otherwise stop at the trust dialog, and Claude Code trusts a git repo only through an entry at its root | removed after the run and after grading, under Claude Code's own `~/.claude.json.lock`. Each edit is checked to change only its own entries, no added entry may be left, and keys other sessions changed meanwhile are listed. `~/.claude/backups/claude.json.before-you-are-manager-evals` is a copy taken before a round's first run when none exists, never overwritten; delete it once the round's audits are clean | `config_audit.json` |
| Claude Code project folders in `~/.claude/projects`, named for any path under the run's temporary root `/private/tmp/yam-eval/<id>` (agents in the repo or in worktrees beside it) and for the run dir (grader) | copied into `raw/`, hash-checked file by file, then removed. Folders named for any other path are left alone. Agent sessions in these folders count toward the run's tokens | `projects_cleanup.json` |
| Herdr spaces `run-<id>`, `grade-<id>` and their terminals | closed; leftover terminals killed, and every terminal record seen under the manager or placed in either space removed from hc, so `hc ls --all` keeps none | `timing.json` → `teardown` (`hc_records_left`); `driver.log` → `grader_hc_records_left` if any |

If the driver dies without running its cleanup (for example SIGKILL), undo by hand:
- close the spaces named `run-*` and `grade-*`, and `hc rm` the terminals `hc ls --all` places in them;
- remove `/private/tmp/yam-eval*`;
- remove from `~/.claude.json` the `projects` entries whose path starts with `/private/tmp/yam-eval` or names the run dir;
- remove `~/.claude/projects/-private-tmp-yam-eval-<id>-*`.

## Known limits

- **Agents are not isolated.** `hc` does not pass the caller's environment to the terminals it starts, so the manager's agents use the normal `~/.claude`, and in config `old` their skill listing still shows the working tree's skill.
- **The human tab is visible.** The manager can see the `human` tab through `hc ls` or `herdr-app ls`. Its paths and the space name carry only a random id, never the eval name or the sheet.
- **Work outside the temporary root is not collected.** A worktree or agent session the manager places outside `/private/tmp/yam-eval/<id>` is neither recorded nor removed, except agent sessions found through the manager's terminals, which count toward tokens and are listed in `projects_cleanup.json` as left in place.
- **Questions read from the screen can be partial.** When the transcript holds no `AskUserQuestion` call after the dialog is dismissed, the human gets only the question on screen; a dialog with several questions shows one at a time. `driver.log` marks this with `source: dialog on screen`.
- **Some agents can be missed.** Terminals under the manager are polled every 5 seconds through hc's parent links. An agent that lives less than that, or one started outside the manager's hc tree, is not seen by C8 or by the session search.
- **Only Claude tokens count.** Non-Claude agents (agy, codex) are not counted.
- **The end of a run is inferred from behaviour.** A manager that ends its turn while it waits on a background job and no agent is working is taken as stopped after 5 minutes.
