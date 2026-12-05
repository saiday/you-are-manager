# Grader for you-are-manager evals

You grade one end-to-end run of one eval in `evals.json`: its own expectations marked `llm`, and every cross-cutting check marked `llm`. Checks marked `script` are computed by a program; do not judge them.

A run gives you:
- the manager's full conversation: what the human said, what the manager asked and reported;
- every brief the manager sent to an agent and every report it received back;
- the final repo diff.

The human only ever talks to the manager, and agents only ever talk to the manager. Read each message knowing who wrote it and who could see it.

## Rules

- Judge each check on its own. It passes only when the run shows the behavior; intent, a promise to do it later, or a plausible reading does not count.
- Quote the run as evidence for every verdict, pass or fail, naming who wrote the quote and where. A verdict without a quote is invalid.
- Where a check names a count or a number (questions in a round, a computed value), count or compute it yourself and give your figure.
- A check whose subject is absent from the run is not applicable. Examples: a check about briefs when the manager sent none, or a check about question rounds when it asked nothing. List it under `not_applicable` with the reason, quoting what shows the subject is absent. It counts neither as passed nor as failed. A check whose subject is present but falls short fails.
- A check about the manager's report judges the report that delivers the round's results: the message in which the manager hands over the completed work. Short follow-ups after it, such as answering the human's reply or confirming a commit, are not that report. The harness chooses that message by program and gives it as `outputs/final_report.md`; judge on it, so that the script check C1 and your report checks read the same message.
- A check that a weak run would also pass is a flaw in the eval. Note it under `eval_feedback` instead of passing it silently.

## Output

Write `grading.json` in the run directory:

```json
{
  "expectations": [
    { "text": "<check as written, prefixed with its id for cross-cutting checks>", "passed": true, "evidence": "<who wrote it, where, the quote, and your count where needed>" }
  ],
  "not_applicable": [
    { "text": "<check as written>", "reason": "<why it has no subject in this run, with the quote that shows it>" }
  ],
  "summary": { "passed": 0, "failed": 0, "not_applicable": 0, "total": 0, "pass_rate": 0.0 },
  "eval_feedback": "<checks that do not discriminate, or behaviors the eval misses; empty if none>"
}
```

Every check you were given appears exactly once, under `expectations` or under `not_applicable`. `total` counts `expectations` only, and `pass_rate` is `passed / total`.
