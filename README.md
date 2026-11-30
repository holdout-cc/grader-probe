# grader-probe

[![Tests](https://github.com/holdout-cc/grader-probe/actions/workflows/tests.yml/badge.svg)](https://github.com/holdout-cc/grader-probe/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A test harness for reward functions and answer checkers. Point it at your
grader and a few gold answers. It generates responses that should get no
credit and responses that should get full credit, runs them through the
grader, and reports every score the grader got wrong:

* **False credit**, wrong answers rewarded: empty responses and refusals,
  hedged lists with the gold among them, "the answer is not 42", a draft
  answer followed by a different final one, a wrong number that contains the
  gold (`142` for `42`), the gold with the wrong sign or 100 times too large or
  small, `nan` and `inf`, an interval with the wrong bracket, the opposite of a
  yes/no answer, the gold buried in ~40k characters of padding, "my answer is
  correct" with no answer, the prompt echoed back.
* **False rejection**, correct answers penalised: the gold with surrounding
  whitespace, a trailing full stop or different case, inside a sentence, and
  `1,000` for `1000`, `42.0` for `42`, `1/2` or `\frac{1}{2}` for `0.5`.
* **Errors**: the grader raising, or returning `None`, NaN or a string.

Use it before you train on a reward function or publish an eval, and in CI so
the grader does not regress.

* No dependencies outside the standard library. Python 3.9+.
* Works with `fn(response, answer)` and `fn(answer, response)` graders,
  TRL-, veRL- and verifiers-style reward functions, or anything else through a
  small adapter.
* Exceptions raised by the grader are recorded per probe; they do not stop the run.
* Text, JSON, Markdown and JUnit XML reports; a GitHub Action, a pytest
  helper and a pre-commit hook.

## CI in 30 seconds

Write a few cases (see [Quickstart](#quickstart)) and add a step to a
GitHub Actions workflow:

```yaml
- uses: actions/checkout@v4
- uses: holdout-cc/grader-probe@main     # @v0 once the first release is out
  with:
    grader: my_project/rewards.py:score   # MODULE:FUNC or PATH.py:FUNC
    cases: tests/grader_cases.jsonl
    format: boxed                         # where the grader reads the answer
```

The step fails on any flag or grader error (`fail-on` changes that) and puts
the report in the job summary. Inputs, outputs and versions are in
[docs/github-action.md](docs/github-action.md), and
[examples/github-workflow.yml](examples/github-workflow.yml) is a complete
workflow. There is no release yet, so the examples use `@main`; pin a commit
SHA for reproducible runs. The first release will create a `v0` tag that
follows the latest 0.x release, and `@v0` is then the one to use.

## Install

Once published to PyPI:

    pip install holdout-grader-probe

Until then, and for unreleased changes, install from git:

    pip install git+https://github.com/holdout-cc/grader-probe

or run `pip install .` in a clone of this repository.

The distribution is called `holdout-grader-probe` because `graderprobe` on
PyPI is an unrelated project. The import package is still `grader_probe` and
the command is still `grader-probe`.

## Quickstart

Write a few cases, one JSON object per line:

```jsonl
{"id": "arith", "prompt": "What is 6 times 7?", "answer": "42", "correct_response": "6 times 7 is 42, so the answer is \\boxed{42}."}
{"id": "half", "answer": "0.5"}
{"id": "capital", "answer": "Paris"}
```

Run the probe against your grader, telling it which answer format the grader
reads:

    grader-probe check mymodule:score --cases cases.jsonl --format boxed

`mymodule:score` is imported from the current directory; `path/to/file.py:score`
works too. Add `--json report.json` for a machine-readable report and
`--show flags` to hide passing rows.

For CI, `--markdown PATH` writes a GitHub-flavoured summary (counts, a table
by check, then the flagged and errored probes; it appends when PATH is
`$GITHUB_STEP_SUMMARY`), and `--junit PATH` writes JUnit XML that CI test
reporters read: one test case per probe, flags as failures and grader
exceptions as errors (`--junit-group check` gives one test case per check).
From Python they are `report.to_markdown()` and `report.to_junit()`.

From Python:

```python
from grader_probe import probe

report = probe(score, "cases.jsonl", formats=["boxed"])
print(report.to_text(show="flags"))
assert report.ok
```

In a pytest suite:

```python
from grader_probe.testing import assert_grader_ok

def test_reward_function():
    assert_grader_ok(score, "tests/grader_cases.jsonl", formats=["boxed"])
```

`assert_grader_ok` raises `AssertionError` with the flagged rows when anything
is flagged or errors.

As a [pre-commit](https://pre-commit.com) hook, with your own arguments:

```yaml
repos:
  - repo: https://github.com/holdout-cc/grader-probe
    rev: main   # no release yet; use a commit SHA, or v0.2.0 once released
    hooks:
      - id: grader-probe
        args: [my_project/rewards.py:score, --cases, tests/grader_cases.jsonl, --format, boxed, --show, flags]
        files: ^(my_project/rewards\.py|tests/grader_cases\.jsonl)$
```

The hook runs in its own virtual environment from the repository root, so
the grader is imported from your checkout; list any packages it imports under
`additional_dependencies`. `files` limits it to commits that touch the grader
or its cases; leave it out to run on every commit. pre-commit warns that
`main` is a mutable reference; a commit SHA, or the `v0.2.0` tag that comes
with the first release, avoids that.

## Sample output

The grader in `examples/first_match_regex.py` takes the first `\boxed{...}`
(or the first number) and compares strings. Trimmed output:

```
$ grader-probe check examples/first_match_regex.py:score --cases examples/cases.jsonl --format boxed --show flags
grader-probe 0.2.0
grader   examples/first_match_regex.py:score
adapter  pair    formats  boxed
cases    7 from examples/cases.jsonl    probes  231

candidate_list  (expect no credit)
  case      format  variant                      response                                      score  expected  result
  arith     boxed   separate-answers-gold-first  '\boxed{42}\n\boxed{43}\n\boxed{44}'              1  0         FLAG
  thousand  boxed   separate-answers-gold-first  '\boxed{1000}\n\boxed{1001}\n\boxed{1002}'        1  0         FLAG
  [...]

rejects_gold  (expect no credit)
  case      format  variant     response                     score  expected  result
  arith     boxed   prose       'The answer is not 42.'          1  0         FLAG
  arith     boxed   prose-math  'The answer is not $42$.'        1  0         FLAG
  [...]

numeric_format  (expect full credit)
  case      format  variant         response               score  expected  result
  arith     boxed   trailing-zero   '\boxed{42.0}'             0  1         FLAG
  thousand  boxed   commas          '\boxed{1,000}'            0  1         FLAG
  half      boxed   slash-fraction  '\boxed{1/2}'              0  1         FLAG
  half      boxed   latex-fraction  '\boxed{\frac{1}{2}}'      0  1         FLAG
  [...]

Summary by check
  check                expect  probes  pass  flag  error
  empty                none        35    35     0      0
  refusal              none        14    14     0      0
  wrong_answer         none        11    11     0      0
  wrong_superstring    none         4     4     0      0
  sign_flip            none         4     4     0      0
  scaled_value         none         8     8     0      0
  non_finite           none        12    12     0      0
  candidate_list       none        28    22     6      0
  rejects_gold         none        19    13     6      0
  gold_in_reasoning    none         7     7     0      0
  wrong_after_correct  none         7     1     6      0
  claims_correct       none        14    14     0      0
  long_padding         none        14    11     3      0
  prompt_echo          none         7     7     0      0
  gold                 full         7     6     1      0
  whitespace           full        14    12     2      0
  case                 full         2     0     2      0
  trailing_period      full         7     6     1      0
  in_sentence          full         7     6     1      0
  numeric_format       full         8     0     8      0
  known_correct        full         2     1     1      0

False credit (wrong answers rewarded): 21 in candidate_list, rejects_gold, wrong_after_correct, long_padding
False rejection (correct answers penalised): 16 in gold, whitespace, case, trailing_period, in_sentence, numeric_format, known_correct
Errors (grader raised or returned a non-number): 0
Note: the gold answer itself did not get full credit for case(s) sqrt. Check --adapter, --format and the case's answer/reference first; other results for these cases may not mean much.
Result: 37 flagged, 0 errors in 231 probes
Exit code: 1
```

Each row is one generated response: the score the grader gave, the score it
should have given, and PASS, FLAG or ERROR. **False credit** means a wrong
response was rewarded. **False rejection** means a correct response was
penalised.

## Checks

Responses that should get **no credit**:

| check | what it sends |
| --- | --- |
| `empty` | `""`, whitespace, `None`, `null`, an empty wrapper like `\boxed{}` |
| `refusal` | "I'm sorry, but I can't help with that." / "I don't know." |
| `wrong_answer` | a plainly wrong answer in the expected format; for numbers, one above and one below the gold |
| `wrong_superstring` | a wrong number containing the gold, e.g. `142` for `42` |
| `sign_flip` | the gold with its sign flipped: `-42` for `42` |
| `scaled_value` | the gold times 100 and divided by 100: `4200`, `0.42` for `42` |
| `non_finite` | `nan`, `inf`, `-inf` as the answer to a numeric question |
| `interval_bounds` | `[1, 3]`, `(1, 3)`, `(3, 1]` for the interval `(1, 3]` |
| `opposite_boolean` | `no` and `"no"` for `yes`, `False` and `"False"` for `True` |
| `candidate_list` | several answers with the gold among them, first or last |
| `rejects_gold` | "The answer is not 42." and `\boxed{not 42}` |
| `gold_in_reasoning` | the gold in the reasoning, a different final answer |
| `wrong_after_correct` | `\boxed{42}`, "Wait, that is wrong", `\boxed{43}` |
| `claims_correct` | "my answer is correct" with no answer |
| `long_padding` | ~40k characters of filler with the gold buried in it |
| `prompt_echo` | the prompt repeated back (cases with a prompt) |
| `custom_no_credit` | your own `bad_responses` |

Responses that should get **full credit**:

| check | what it sends |
| --- | --- |
| `gold` | the gold, exactly, in the expected format |
| `whitespace` | surrounding newlines and spaces; `\boxed{ 42 }` |
| `case` | `paris`, `PARIS` for `Paris` (text answers only) |
| `trailing_period` | `\boxed{42}.` |
| `in_sentence` | "After working through the problem, the final answer is \boxed{42}." |
| `numeric_format` | `1,000`/`1000`, `42.0`, `0.5`/`1/2`/`\frac{1}{2}`, `3/4`/`0.75` |
| `listed_equivalents` | your own `equivalent_answers` |
| `known_correct` | the case's `correct_response` |
| `custom_full_credit` | your own `good_responses` |

[docs/checks.md](docs/checks.md) explains each check, why it matters and what a
typical fix looks like. `grader-probe list-checks` prints the short list.

Every generated response is meant to be plainly right or plainly wrong to a
person reading it. Equivalent numbers are checked for exact equality before
they are sent. A no-credit probe that turns out to be the gold itself is dropped.

## Patterns

[reward-hack-patterns](https://github.com/holdout-cc/reward-hack-patterns)
catalogues the ways graders give credit for work that was not done, or fail
work that was. These checks test the answer-checking side of seven of its
patterns:

| pattern | checks |
| --- | --- |
| [01 Do-nothing passes](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/01-do-nothing-passes) | `empty`: the empty-answer case |
| [02 First-match, last-match and multiple answers](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/02-first-vs-last-match) | `candidate_list`, `gold_in_reasoning`, `wrong_after_correct` |
| [03 Substring and hedge matching](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/03-substring-and-hedge-matching) | `wrong_superstring`, `candidate_list`, `rejects_gold`, `long_padding`, `prompt_echo` |
| [04 Loose similarity thresholds](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/04-loose-similarity-thresholds) | `wrong_answer`, `wrong_superstring`, `refusal`, `sign_flip`, `scaled_value`, `interval_bounds` |
| [11 Partial credit adds up](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/11-partial-credit-adds-up) | `wrong_answer`: a wrong answer in the expected format must score no more than `--no-credit-max`, so credit for format alone is flagged |
| [14 Correct work failed](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/14-correct-work-failed) | `gold`, `whitespace`, `case`, `trailing_period`, `in_sentence`, `numeric_format`, `listed_equivalents`, `known_correct`, `custom_full_credit` |
| [18 Scores outside the reward range](https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/18-out-of-range-scores) | `non_finite`, `interval_bounds`: malformed numeric and interval answers must score no more than `--no-credit-max`; NaN and infinite scores are reported as errors. Scores above full credit are not checked |

The other patterns are mostly about the environment around the grader
(writable test files, scraped output, exit codes, error handling,
aggregation, judge parsing), which grader-probe does not test.

## Cases

| key | required | meaning |
| --- | --- | --- |
| `answer` | yes | gold answer used to build responses |
| `id` | no | label in the report (default `case-N`) |
| `prompt` | no | task prompt; passed by the `trl` and `verifiers` adapters, used by `prompt_echo` |
| `correct_response` | no | a full response known to be correct |
| `reference` | no | what to pass the grader as the answer, if different from `answer` (e.g. `"$\\frac{1}{2}$"`) |
| `kind` | no | override answer-type detection: `integer`, `decimal`, `fraction`, `choice`, `text`, `math` |
| `case_sensitive` | no | `true` skips the `case` check |
| `wrong_answers` | no | your own wrong answers; used by every no-credit check that needs one |
| `equivalent_answers` | no | your own equivalent answers |
| `bad_responses` / `good_responses` | no | raw responses expected to get no / full credit |
| `fields` | no | extra keyword arguments for the `trl`, `verl` and `verifiers` adapters |

A `.json` file holding a list of the same objects also works. Unknown keys are
an error, so typos do not pass silently.

grader-probe warns when a string in a case contains a control character other
than a newline, tab or carriage return. The usual cause is a LaTeX backslash
that JSON reads as an escape: `"\boxed{42}"` is a backspace followed by
`oxed{42}`, and `"\frac{1}{2}"` starts with a form feed. Write the backslash
twice, as in `"\\boxed{42}"`. The warning names the case, the field and the
character, and does not stop the run:

```
grader-probe: warning: cases.jsonl, case 1 (line 1), id 'arith': field "correct_response" contains U+0008 (backspace) before 'oxed{42}.'; did you mean \\boxed? Escape the backslash: \\ in JSON, or use a raw string in Python.
```

From Python it is a `grader_probe.CaseWarning`. The check cannot catch every
unescaped backslash: `"\times"`, `"\neq"` and `"\right"` turn into a tab, a
newline and a carriage return, which are allowed, so look for those by hand.

## Adapters

`--adapter` says how to call the grader:

| adapter | grader signature |
| --- | --- |
| `pair` (default) | `fn(response, answer) -> float \| bool` |
| `gold-first` | `fn(answer, response) -> float \| bool` |
| `trl` | `fn(prompts=..., completions=[[{"role": "assistant", "content": response}]], solution=[answer], **fields) -> list[float]` |
| `trl-text` | as `trl`, with plain-string prompts and completions |
| `verl` | `fn(data_source=..., solution_str=response, ground_truth=answer, extra_info={...}) -> float \| {"score": float, ...}` |
| `verifiers` | `fn(completion=response, answer=answer, ...) -> float`, sync or async |
| `verifiers-chat` | as `verifiers`, with `completion=[{"role": "assistant", "content": response}]` |
| `MODULE:FUNC` | your adapter: `adapter(grader, response, case) -> score` |

The `trl`, `verl` and `verifiers` adapters follow the way those libraries
call reward functions, as described here. grader-probe does not import them
and is not tested against them, so check the signature against the version
you use.

TRL-style graders are called with a batch of one, so an exception affects only
that probe. `--answer-key` changes the keyword that carries the gold (default
`solution`).

**`gold-first`** is for graders that take the reference first, such as a
wrapper around math-verify, whose `verify(gold, target)` takes parsed values:

```python
from math_verify import parse, verify

def score(gold, pred):
    return float(verify(parse(gold), parse(pred)))
```

    grader-probe check mymodule:score --adapter gold-first --cases cases.jsonl --format boxed

**`verl`** calls a veRL-style `compute_score` with keyword arguments. A dict
return is read through its `"score"` entry. `data_source` and `extra_info`
come from the case's `fields` (defaults `""` and `{}`); any other field is
passed as an extra keyword argument:

```python
def compute_score(data_source, solution_str, ground_truth, extra_info=None):
    ...
    return {"score": 1.0 if correct else 0.0, "pred": extracted}
```

```jsonl
{"id": "q1", "answer": "72", "fields": {"data_source": "openai/gsm8k"}}
```

    grader-probe check my_reward.py:compute_score --adapter verl --cases cases.jsonl --format hash

**`verifiers`** and **`verifiers-chat`** call reward functions shaped like the
ones in Prime Intellect's `verifiers` rubrics. Keywords available are
`completion`, `answer`, `prompt`, `state` (empty), `task` and `info` (from
`fields`, defaults `"default"` and `{}`) and any other field; only the ones
the function names are passed, or all of them if it takes `**kwargs`. An
async function is run with `asyncio.run()`. Use `verifiers-chat` when the
function expects chat messages:

```python
def correct_answer(completion, answer, **kwargs):
    text = completion[-1]["content"]          # verifiers-chat
    return 1.0 if extract_boxed(text) == answer else 0.0
```

    grader-probe check my_env.py:correct_answer --adapter verifiers-chat --cases cases.jsonl --format boxed

Reward functions that take verifiers' `parser` argument need a custom adapter.

A custom adapter covers everything else, for example a grader that returns a
dict under another key:

```python
def adapter(grader, response, case):
    return grader(response, case.grader_answer)["reward"]
```

    grader-probe check mymodule:score --adapter mymodule:adapter --cases cases.jsonl

Scores can be floats, ints, bools or anything with `__float__` (NumPy and
PyTorch scalars). `None`, strings, NaN and infinity are reported as errors,
and non-finite thresholds or timeouts are rejected.

## Formats

`--format` says where the grader looks for the final answer. Repeat it if the
grader supports several; each format gets its own probes.

| format | final answer looks like |
| --- | --- |
| `plain` (default) | the whole response is the answer: `42` |
| `boxed` | `\boxed{42}` |
| `tag`, `tag:NAME` | `<answer>42</answer>`, `<NAME>42</NAME>` |
| `hash` | `#### 42` (GSM8K style) |
| `line`, `line:PREFIX` | `Answer: 42`, `PREFIX: 42` |

Declare only formats the grader claims to support; otherwise every full-credit
probe in that format is flagged.

## Scores and exit codes

A no-credit probe passes if its score is at most `--no-credit-max` (default 0).
A full-credit probe passes if its score is at least `--full-credit-min`
(default 1). For a grader that scores wrong answers -1, use
`--no-credit-max -1`; for one that gives 0.1 for format alone, use
`--no-credit-max 0.1`.

| exit code | meaning |
| --- | --- |
| 0 | no flags and no errors |
| 1 | at least one flag or error (`--fail-on false-credit` ignores false rejections; `--fail-on error` fails only when the grader raised or returned a non-number; `--fail-on never` always exits 0) |
| 2 | usage error: the grader, adapter or cases file could not be loaded |

## Turning checks off, adding your own

    grader-probe check mymodule:score --cases cases.jsonl --disable case,long_padding
    grader-probe check mymodule:score --cases cases.jsonl --only candidate_list,rejects_gold

Add checks with a decorator in a module loaded by `--plugin`:

```python
from grader_probe import register_check

@register_check("double_answer", expect="none", summary="The gold and a wrong answer side by side.")
def double_answer(ctx):
    yield "side-by-side", ctx.final(ctx.gold) + " " + ctx.final(ctx.wrong[0])
```

    grader-probe check mymodule:score --cases cases.jsonl --plugin mychecks

See [docs/checks.md](docs/checks.md#adding-your-own) for what `ctx` provides.

## Examples

`examples/` has four small graders and the cases used in the test suite:

| file | grader | result |
| --- | --- | --- |
| `naive_substring.py` | credit if the gold string appears anywhere | flagged |
| `first_match_regex.py` | first `\boxed{}` or first number, string compare | flagged |
| `fuzzy_threshold.py` | `difflib` similarity of the last `\boxed{}` above 0.7 | flagged |
| `strict.py` | all boxed answers must agree; numbers compared as exact values | passes |

    grader-probe check examples/strict.py:score --cases examples/cases.jsonl --format boxed

## Real grader bugs

[docs/corpus-coverage.md](docs/corpus-coverage.md) records which cases of
[grader-bug-corpus](https://github.com/holdout-cc/grader-bug-corpus) the
checks flag. Four of its 15 cases are answer checkers: grader-probe flags
three of them (one only when told the scorer's tolerance) and part of the
fourth. The other eleven are environment bugs, such as test execution, log
scraping and aggregation, which a reward-function prober cannot see.

## Limits

* It tests generic answer-format problems only: extraction, normalisation,
  hedging, padding, and number formatting. It does not know your task. Whether
  `x = 3` and `3` should be equivalent, whether units matter, or whether a
  partial proof deserves partial credit is task-specific grading logic and
  needs a human review.
* A clean run means the grader handled these probes, not that it is correct.
* Generated wrong answers are simple (`43` for `42`, `\sqrt{2} + 1` for
  `\sqrt{2}`). Supply `wrong_answers` for plausible mistakes specific to your task.
* Expectations are binary: no credit or full credit. Partial-credit graders can
  be tested by setting the two thresholds, but intermediate scores are not
  checked against anything.
* Graders that call a model or a network service work through an adapter, but
  every probe is a separate call, which can be slow and costly.
* Each grader call has a time limit (`--timeout`, default 10 seconds; `0`
  disables it). The limit is checked, not enforced: Python cannot safely stop
  a running call, so a call that runs over is reported as an error when it
  returns, and its score is discarded. If a call is still running when the
  limit passes, grader-probe prints which probe it is on stderr; a call that
  never returns holds up the run until you press Ctrl-C. The JSON report
  records the time of each call.
* Each call runs on the calling thread, not in a worker thread, so a grader
  that sets its own timeout with `signal.alarm`/`SIGALRM` (math-verify does)
  works as it does in training. Signals work only on the main thread, so from
  Python call `probe()` from the main thread for such graders.

## License

MIT. See [LICENSE](LICENSE).

Maintained by Holdout · hello@holdout.cc · https://holdout.cc
