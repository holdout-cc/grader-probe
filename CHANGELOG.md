# Changelog

## 0.1.0 (2026-10-24)

First release. Standard library only, Python 3.9 to 3.13. The distribution is
`holdout-grader-probe`; the import package is `grader_probe` and the command is
`grader-probe`.

### Features

* **Checks.** Generated responses that should get no credit: `empty`,
  `refusal`, `wrong_answer`, `wrong_superstring`, `candidate_list`,
  `rejects_gold`, `gold_in_reasoning`, `wrong_after_correct`,
  `claims_correct`, `long_padding`, `prompt_echo` and `custom_no_credit`.
  Responses that should get full credit: `gold`, `whitespace`, `case`,
  `trailing_period`, `in_sentence`, `numeric_format`, `listed_equivalents`,
  `known_correct` and `custom_full_credit`. A no-credit probe that turns out
  to be the gold itself is dropped. See [docs/checks.md](docs/checks.md).
* **Answer formats.** `plain`, `boxed`, `tag`/`tag:NAME`, `hash` and
  `line`/`line:PREFIX`; several can be probed in one run.
* **Adapters.** `pair` for `fn(response, answer)`, `trl` and `trl-text` for
  TRL-style batch reward functions (called with a batch of one), and custom
  `adapter(grader, response, case)` functions. Scores can be floats, ints,
  bools or anything with `__float__`; `None`, strings, NaN and infinity are
  errors (as are numbers too large for a float), and non-finite thresholds or timeouts are rejected.
  Exceptions raised by the grader are recorded per probe and do not stop the
  run.
* **Cases.** JSONL or a JSON list, with optional prompt, reference, known
  correct response, answer kind, your own wrong and equivalent answers, and
  raw good and bad responses. Unknown keys are an error.
* **CLI.** `grader-probe check MODULE:FUNC --cases FILE` with `--format`,
  `--adapter`, `--answer-key`, `--only`, `--disable`, `--plugin`,
  `--no-credit-max`, `--full-credit-min`, `--timeout`, `--json`, `--show` and
  `--fail-on`, and `grader-probe list-checks`. Exit code 0 when clean, 1 on
  flags or errors, 2 on usage errors.
* **Python API and pytest helper.** `grader_probe.probe()` returns a `Report`
  with text and JSON output; `grader_probe.testing.assert_grader_ok()` fails a
  test with the flagged rows. Extra checks can be added with `register_check`.
* **Per-call time limit.** Each grader call is timed against a limit
  (`--timeout`, default 10 seconds, `0` disables). A call that runs over is
  reported as an error, a call still running at the limit is named on stderr,
  and the JSON report records the time of each call. Calls run on the calling
  thread, so graders that use `signal.alarm` for their own timeouts work.
* **Control-character warning.** Loading cases warns when a string field
  contains a control character other than a newline, tab or carriage return,
  naming the case, the field and the character. The usual cause is an
  unescaped backslash in JSON, where `"\boxed{42}"` becomes a backspace
  followed by `oxed{42}`. The CLI prints these warnings to stderr; from
  Python they are `grader_probe.CaseWarning`.

### Known limitations

* Not on PyPI yet; install from git or a clone.
* Only generic answer-format problems are tested: extraction, normalisation,
  hedging, padding and number formatting. Task-specific equivalence, units
  and partial credit need a human review. A clean run means the grader
  handled these probes, not that it is correct.
* Environment-level bugs, such as agent-writable tests, scraped test output,
  exit-code checks and aggregation, are out of scope. See
  [docs/corpus-coverage.md](docs/corpus-coverage.md).
* Generated wrong answers are simple; supply `wrong_answers` for plausible,
  task-specific mistakes.
* Expectations are binary. Partial-credit graders can be run by setting the
  two thresholds, but intermediate scores are not checked.
* The time limit is checked, not enforced. Python cannot safely stop a
  running call, so a call that never returns holds up the run until you press
  Ctrl-C; grader-probe prints which probe it is on.
* Each call runs on the calling thread, not in a worker thread, so a grader
  that sets its own timeout with `signal.alarm`/`SIGALRM` works as usual.
  Signals work only on the main thread, so from Python call `probe()` from the
  main thread for such graders.
* Every probe is a separate grader call, which can be slow and costly for
  graders that call a model or a network service.
* The control-character warning cannot catch backslashes that JSON turns
  into allowed characters: `"\times"`, `"\neq"` and `"\right"` become a tab, a
  newline and a carriage return.
