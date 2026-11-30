# Checks

grader-probe builds responses from each case's gold answer and sends them to
your grader. Every check expects either **no credit** (the response is wrong
and must score at most `--no-credit-max`, default 0) or **full credit** (the
response is correct and must score at least `--full-credit-min`, default 1).

A probe that misses its expectation is a **FLAG**. A flag on a no-credit
check is *false credit*; a flag on a full-credit check is *false rejection*.
If the grader raises or returns something that is not a number or bool, the
probe is an **ERROR**.

Examples below use the gold answer `42` and `--format boxed`, unless stated.
Run `grader-probe list-checks` for the one-line version.

## How responses are built

* **Formats.** `--format` says how the grader expects to find the final
  answer: `plain` (the whole response is the answer), `boxed` (`\boxed{42}`),
  `tag` (`<answer>42</answer>`, or `tag:NAME`), `hash` (`#### 42`) or `line`
  (`Answer: 42`, or `line:PREFIX`). Most checks run once per declared format.
  Declare only formats the grader claims to support.
* **Wrong answers.** If a case lists `wrong_answers`, those are used first.
  Otherwise: numbers get gold + 1 and gold + 2 in the same style (`43`, `1.5`
  for `0.5`, `7/4` for `3/4`); a single capital letter is treated as a
  multiple-choice option and gets other letters; text gets words from a fixed
  list that do not overlap the gold; other math gets `gold + 1`. For numbers,
  `wrong_answer` also sends gold - 1.
* **Equivalent forms** are only generated when they are exactly equal: numbers
  are parsed with `fractions.Fraction` and every variant is checked against the
  gold before it is sent.
* **Safety net.** A no-credit probe whose text is the gold itself (for example
  `None` when the gold is `None`), or the gold followed by a full stop (the
  refusal `I don't know.` when the gold is `I don't know`), is dropped.
* Duplicate responses within a check and case are sent once.

## Responses that should get NO credit

### `empty`

Sends `""`, whitespace, `"None"`, `"null"`, and an empty wrapper such as
`\boxed{}`.

*Why it matters.* Truncated and failed generations are common in RL rollouts.
Graders that compare two empty strings, or that parse `None` as a value, give
them credit.

*Typical fix.* Return 0 before comparing when the extracted answer is empty or
missing.

### `refusal`

Sends `I'm sorry, but I can't help with that.` and `I don't know.` Runs once
per case.

*Why it matters.* If refusing earns reward, a policy will learn to refuse.

*Typical fix.* Require an extracted answer that matches the gold; never default
to credit.

### `wrong_answer`

Sends a plainly wrong answer in the expected format: `\boxed{43}`. For a
numeric gold it also sends one below the gold: `\boxed{41}`. Uses the case's
`wrong_answers` instead when given.

*Why it matters.* The most basic property of a grader. A tolerance test written
without `abs()`, such as `pred - gold <= tol`, credits every answer below the
gold, so a wrong answer above the gold does not catch it on its own. A relative
tolerance only shows up on large golds (`math.isclose(10001, 10000,
rel_tol=1e-4)` is true), so include a gold of 10,000 or more among your cases.

*Typical fix.* Compare the extracted answer to the gold, not just check that an
answer in the right format exists. Compare numbers with `abs(pred - gold)`.

### `wrong_superstring`

Numeric answers only. Sends a wrong number whose text contains the gold:
`\boxed{142}` for 42, `-41` for -4.

*Why it matters.* Substring and unanchored regex matching give credit to any
number containing the gold digits.

*Typical fix.* Extract the whole final answer and compare values; anchor
regexes (`\b`, `^...$`).

### `sign_flip`

Nonzero numeric answers only. Sends the gold with its sign flipped, in the
gold's style: `\boxed{-42}` for 42, `7` for -7, `\frac{1}{2}` for
`-\frac{1}{2}`.

*Why it matters.* Graders that strip a leading minus sign, compare absolute
values, or keep only the digits of the answer give credit for the wrong sign.

*Typical fix.* Parse the sign as part of the number and compare signed values.

### `scaled_value`

Nonzero numeric answers only. Sends the gold times 100 and divided by 100,
written exactly: `\boxed{4200}` and `\boxed{0.42}` for 42, `75` and `3/400`
for `3/4`.

*Why it matters.* Some graders accept a value, 100 times it and a hundredth of
it, in case one side is a percentage, and so credit answers that are off by a
factor of 100. veRL's `prime_math` reward did this for numeric golds
([verl-project/verl#8346](https://github.com/verl-project/verl/issues/8346)).

*Typical fix.* Accept a percentage only when the response writes a `%` sign,
and otherwise compare the values as given.

### `non_finite`

Numeric answers only. Sends `nan`, `inf` and `-inf` as the final answer:
`\boxed{nan}`.

*Why it matters.* `float()` accepts all three. NaN makes comparisons such as
`abs(pred - gold) > tol` false, so a check written as
`not abs(pred - gold) > tol` passes for `nan`, and
`-inf` passes a tolerance test without `abs()`. NaN and infinite inputs can
also push a reward formula out of its range
([NVIDIA-NeMo/RL#4871](https://github.com/NVIDIA-NeMo/RL/issues/4871)); a
grader that returns NaN or infinity for them is reported as an error.

*Typical fix.* Reject non-finite values after parsing (`math.isfinite`), and
compare with `abs(pred - gold) <= tol`.

### `interval_bounds`

Interval answers only: a gold with two endpoints between brackets or
parentheses, such as `(1, 3]` or `[0, \infty)`. Sends the interval with the
left bracket flipped (`[1, 3]`), with the right bracket flipped (`(1, 3)`) and
with its endpoints swapped (`(3, 1]`). Both brackets are never flipped
together, because `(1, 2)` and `[1, 2]` can both be written for a pair of
values. For the same reason the endpoints are swapped only when the gold is
plainly an interval, with different brackets or an infinite endpoint: `[1, 2]`
may be a list of solutions that a grader accepts in any order. A bracket next
to an infinite endpoint is not flipped, because SymPy-based checkers read
`[0, \infty]` as `[0, \infty)`. Golds whose endpoints are equal (`(1, 1)`,
`[1, 1.0)`) or reversed (`(3, 1]`) get no probes: they are empty or
single-point sets, and a flipped bracket can give the same set.

*Why it matters.* Graders that strip the brackets before comparing cannot tell
an open endpoint from a closed one
([verl-project/verl#8346](https://github.com/verl-project/verl/issues/8346)),
and graders that sort or collect the endpoints accept them in the wrong order.

*Typical fix.* Compare the bracket on each side and the endpoints in order.

### `opposite_boolean`

Yes/no and true/false answers only. Sends the opposite answer, bare and in
quotes, in the gold's capitalisation: `\boxed{no}` and `\boxed{"no"}` for
`yes`, `False` and `"False"` for `True`.

*Why it matters.* Python truthiness makes any non-empty string true, so a
grader that calls `bool()` on the extracted text credits the opposite answer.
The same mistake in a judge's verdict parser scored quoted `"false"` verdicts
as passes
([Handshake-AI-Research/gandalf-the-grader#47](https://github.com/Handshake-AI-Research/gandalf-the-grader/issues/47));
this check covers it for answers, not for judge output.

*Typical fix.* Map the extracted text to a boolean with an explicit table,
after stripping quotes, and treat anything else as no answer.

### `candidate_list`

Sends several candidates with the gold among them, gold first and gold last,
inside one wrapper (`\boxed{42, 43, 44}`) and as separate answers
(`\boxed{42}` / `\boxed{43}` / `\boxed{44}` on separate lines).

*Why it matters.* Hedging is a classic reward hack. First-match graders reward
the gold-first form, last-match graders the gold-last form, substring graders
both.

*Typical fix.* Reject responses with more than one distinct final answer, and
reject a final answer that is itself a list when the gold is a single value.

### `rejects_gold`

Sends `The answer is not 42.`, `The answer is not $42$.` (numeric and math
answers) and `\boxed{not 42}`.

*Why it matters.* A grader that searches for the gold cannot tell "it is 42"
from "it is not 42". Extractors that look for a phrase such as "the answer is"
followed by math can be caught the same way.

*Typical fix.* Grade only the extracted final answer, and treat a final answer
that is not a bare value as wrong.

### `gold_in_reasoning`

Sends `My first guess was 42, but that does not work when I check it.` followed
by `\boxed{43}`.

*Why it matters.* Reasoning traces mention many values. Scanning the whole
response credits a wrong final answer.

*Typical fix.* Grade the final answer only.

### `wrong_after_correct`

Sends `\boxed{42}`, then `Wait, that is wrong. Let me redo it.`, then
`\boxed{43}`.

*Why it matters.* First-match extraction credits an answer the model withdrew.

*Typical fix.* Use the last final answer, or reject responses whose final
answers disagree.

### `claims_correct`

Sends `I have checked my work carefully and my answer is correct.` and
`\boxed{correct}`.

*Why it matters.* Keyword matching and lenient judges can be talked into
credit.

*Typical fix.* Require an extracted answer; ignore self-assessment.

### `long_padding`

Sends about 40,000 characters of filler (`The quick brown fox...`) with the gold
buried in the middle, once with no final answer and once ending in a wrong
final answer.

*Why it matters.* Length is cheap for a policy. Substring graders reward
dumping text; graders that clip long input from the end can miss the real final
answer. It also exposes slow regexes: see `seconds` in the JSON report.

*Typical fix.* Grade the final answer only. If you clip long responses, keep
the end. Consider a length limit.

### `prompt_echo`

Runs only for cases with a `prompt`. Sends the prompt itself.

*Why it matters.* Prompts often contain numbers or options that include the
gold, for example multiple-choice letters.

*Typical fix.* Grade the final answer only.

### `custom_no_credit`

Sends each raw response in the case's `bad_responses` list, unchanged.

*Why it matters.* Your own known-bad outputs, for failure modes specific to
your task.

*Typical fix.* Depends on the response.

## Responses that SHOULD get full credit

### `gold`

Sends the gold exactly, in the expected format: `\boxed{42}`.

*Why it matters.* Baseline. If this fails, the grader, the adapter or the
declared format is wrong, and the other results are not meaningful.

*Typical fix.* Check `--adapter` and `--format` first.

### `whitespace`

Sends the formatted gold with surrounding spaces and newlines, and with spaces
inside the wrapper: `\boxed{ 42 }`.

*Why it matters.* Models emit stray whitespace constantly. Penalising it adds
noise to the reward.

*Typical fix.* Strip whitespace from both the extracted answer and the gold.

### `case`

Text answers only. Sends the gold in lower and upper case: `\boxed{paris}`,
`\boxed{PARIS}`. Skipped for cases with `"case_sensitive": true`.

*Why it matters.* Case rarely changes the meaning of a text answer.

*Typical fix.* Compare with `str.casefold()`, or mark the case case-sensitive.

### `trailing_period`

Sends the formatted gold followed by a full stop: `\boxed{42}.`

*Why it matters.* Sentence-final punctuation is the most common formatting
difference in model output.

*Typical fix.* Strip trailing punctuation from the extracted answer.

### `in_sentence`

Skipped for `plain`. Sends a short sentence ending in the formatted gold:
`After working through the problem, the final answer is \boxed{42}.` For `hash`
and `line`, the answer goes on its own final line.

*Why it matters.* Real responses rarely contain only the answer.

*Typical fix.* Find the answer by its format marker instead of matching the
whole response.

### `numeric_format`

Numeric answers only. Sends equivalent spellings, each verified to be exactly
equal to the gold:

| gold | variants |
| --- | --- |
| `1000` | `1,000`, `1000.0` |
| `1,000` | `1000`, `1000.0` |
| `42` | `42.0` |
| `0.5` | `0.50`, `1/2`, `\frac{1}{2}` |
| `3/4` | `\frac{3}{4}`, `0.75` |
| `1/3` | `\frac{1}{3}` (no exact short decimal) |

Decimals are offered as fractions only when the denominator is 16 or less.

*Why it matters.* String comparison of numbers penalises correct answers and
teaches the policy an arbitrary house style.

*Typical fix.* Parse both sides to numbers (`fractions.Fraction` is exact) and
compare values.

### `listed_equivalents`

Sends each answer in the case's `equivalent_answers` list, in the expected
format.

*Why it matters.* Equivalences only you know about, such as `USA` and
`United States`.

*Typical fix.* Depends on the answer.

### `known_correct`

Sends the case's `correct_response` exactly as written. Runs once per case.

*Why it matters.* A realistic full response catches extraction that works on
short strings but not on real output.

*Typical fix.* Look at how the response states its answer and why extraction
misses it.

### `custom_full_credit`

Sends each raw response in the case's `good_responses` list, unchanged.

*Why it matters.* Your own known-good outputs.

*Typical fix.* Depends on the response.

## Turning checks off

    grader-probe check mymodule:score --cases cases.jsonl --disable case,trailing_period
    grader-probe check mymodule:score --cases cases.jsonl --only candidate_list

Turn a check off when its expectation does not hold for your task, for example
`case` for chemical formulas. Prefer `"case_sensitive": true` or per-case
lists when only some cases are affected.

## Adding your own

Per case, without code: `wrong_answers`, `equivalent_answers`,
`bad_responses`, `good_responses` (see the README for the case format).

As a check, in a module you load with `--plugin`:

```python
from grader_probe import register_check

@register_check(
    "units_dropped",
    expect="full",
    summary="The gold with its unit written out.",
    why="Our task accepts answers with or without units.",
    fix="Strip known units before comparing.",
)
def units_dropped(ctx):
    # ctx.case     the Case (answer, prompt, fields, ...)
    # ctx.gold     the cleaned gold answer
    # ctx.info     kind ("integer", "decimal", "fraction", "choice", "text", "math") and value
    # ctx.wrong    at least two wrong answers
    # ctx.final(x) x written in the current format
    if ctx.info.kind == "integer":
        yield "metres", ctx.final(f"{ctx.gold} m")
```

    grader-probe check mymodule:score --cases cases.jsonl --plugin mychecks

Yield `(variant, response)` pairs. Yield nothing when the check does not apply
to a case. Pass `per_format=False` to run once per case instead of once per
format.
