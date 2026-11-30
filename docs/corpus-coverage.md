# Coverage of grader-bug-corpus

[grader-bug-corpus](https://github.com/holdout-cc/grader-bug-corpus) collects
15 grading bugs from public RL environments and eval harnesses. Each case has
a `buggy.py` and a `fixed.py`. This page records which of them grader-probe's
generic checks flag.

grader-probe sends a reward function or answer checker generated responses
and compares the scores with what they should get. Only cases 001 to 004 grade
a response against an answer, so only those were run. The other eleven are
bugs in test execution, log parsing, aggregation or result files. A response
prober cannot see them, so they are marked out of scope, not missed.

| case | pattern | caught? | which check | notes |
| --- | --- | --- | --- | --- |
| 001 substring-answer-match | substring and hedge matching | yes | `candidate_list`, `rejects_gold`, `gold_in_reasoning`, `wrong_after_correct`, `long_padding` | 10 of 25 probes flagged. `fixed.py`: no flags. |
| 002 ignored-tolerance-options | ignored options | yes, if you set the tolerance | `wrong_answer`, `wrong_superstring`, `scaled_value`, `non_finite` | With `max_diff=0.01` in the adapter, `2025` and `2023` for `2024` score 0.9998: 10 of 22 probes flagged, and the 6 `non_finite` probes are errors because the scorer returns NaN for `nan`, `inf` and `-inf`. `fixed.py`: no flags and no errors. Without options the scorer gives partial credit by design and both versions get the same 10 flags and 6 errors. grader-probe sees a wrong answer getting credit; it does not detect that an option is ignored. Only the numeric checks were run, because the scorer takes numbers. |
| 003 similarity-threshold-zero | loose similarity thresholds | yes | `refusal`, `claims_correct`, `candidate_list`, `rejects_gold`, `gold_in_reasoning`, `wrong_after_correct`, `long_padding` | Threshold 0.0, as in the shipped configs. 13 of 22 probes flagged: any multi-word reply, such as a refusal, matches the reference command. `fixed.py`: one `trailing_period` flag, which is right to reject for a shell command; turn that check off for tool arguments. |
| 004 source-text-snippet | source-text matching | partly | `candidate_list`, `rejects_gold`, `gold_in_reasoning`, `wrong_after_correct`, `long_padding` | The grader looks for a snippet in submitted code. The probes flag the substring match (10 of 20) but do not include the corpus exploits, the snippet in a comment or in an unused string. Run with the no-credit checks and `known_correct` (a fixed program): `fixed.py` has no flags. The full-credit checks send the bare snippet, which is not a program, so `fixed.py` gets 4 false-rejection flags with them on. The buggy grader's false rejection of a correct one-character fix is not found unless you add that program to `good_responses`. |
| 005 quoted-false-verdict | LLM-judge parsing | out of scope | - | Parses a judge's JSON verdict (`"met": "false"`), not a model answer. |
| 006 parse-log-status-substring | stdout scraping | out of scope | - | Parses a pytest log. |
| 007 first-passed-count | stdout scraping | out of scope | - | Scrapes pytest output; the test file is agent-writable. |
| 008 exit-before-asserts | exit-code-only checks | out of scope | - | Test execution. |
| 009 decorator-replaces-check | submission disables the checker | out of scope | - | Test execution. |
| 010 skipped-checks-pass | failure defaults to pass | out of scope | - | Skipped tests counted as passing. |
| 011 skipped-critical-criteria | failure defaults to pass | out of scope | - | Rubric aggregation (pass@k). |
| 012 missing-report-dropped-from-mean | errors dropped from the aggregate | out of scope | - | Job-level aggregation. |
| 013 agent-errors-excluded | errors dropped from the aggregate | out of scope | - | Error classification in aggregation. |
| 014 planted-reward-file | agent-writable grader files | out of scope | - | Reward file written by the agent. |
| 015 seeded-row-noop | do-nothing passes | out of scope | - | Database state check. |

Of the four answer-checking cases, grader-probe flags three buggy graders
(002 only once you state the tolerance) and the fourth partly. The fixes get
no flags, apart from the expected `trailing_period` flag in 003 and the
full-credit flags in 004 described above. That is four of fifteen cases; the
rest need checks on the environment, not the reward function.

## How this was run

* grader-bug-corpus at commit `bf9fd95`, grader-probe 0.2.0 (unreleased, with
  the `sign_flip`, `scaled_value`, `non_finite`, `interval_bounds` and
  `opposite_boolean` checks), `--format plain`, default thresholds (no credit
  at most 0, full credit at least 1). The new checks only send probes for
  numeric, interval and yes/no golds, so they add probes to case 002 only.
* One small adapter per case puts the probe response where `grade(inp)`
  expects it: `reply` (001), `output` as a float with `expected` the gold
  (002), `actual` with `expected` the gold and threshold 0.0 (003), `source`
  (004).
* Gold answers: `Python` (001); `2024` and `1000` (002); the reference shell
  command, case-sensitive (003); the snippet `amount * (1 + tax_rate)`, with
  the fixed program as `correct_response` (004).
* `buggy.py` and `fixed.py` get the same cases, adapter and checks.

[corpus_coverage.py](corpus_coverage.py) reproduces the numbers:

    git clone https://github.com/holdout-cc/grader-bug-corpus
    python docs/corpus_coverage.py grader-bug-corpus
