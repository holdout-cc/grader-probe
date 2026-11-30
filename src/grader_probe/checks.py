"""Check registry and the built-in checks.

A check turns one case into one or more probe responses. Each check has a
fixed expectation: "none" (the response must get no credit) or "full" (the
response must get full credit).

Register your own check with the decorator:

    from grader_probe import register_check

    @register_check("echoes_question", expect="none",
                    summary="The response repeats the question.")
    def echoes_question(ctx):
        if ctx.case.prompt:
            yield "repeat", ctx.case.prompt + "\\n" + ctx.final(ctx.wrong[0])

The generator yields (variant, response) pairs. `ctx` is a CheckContext.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .answers import (
    NUMERIC_KINDS,
    AnswerInfo,
    below_wrong,
    interval_variants,
    negated,
    numeric_variants,
    opposite_boolean,
    scaled,
    superstring_wrong,
)
from .cases import Case
from .formats import AnswerFormat

NO_CREDIT = "none"
FULL_CREDIT = "full"

Generator = Callable[["CheckContext"], Iterable[Tuple[str, str]]]


@dataclass
class CheckContext:
    """Everything a check needs to build responses for one case and format."""

    case: Case
    fmt: AnswerFormat
    info: AnswerInfo
    wrong: List[str]  # at least two plainly wrong answers, user-supplied first

    @property
    def gold(self) -> str:
        """The cleaned gold answer."""
        return self.info.text

    def final(self, answer: str) -> str:
        """Write `answer` in the grader's expected format."""
        return self.fmt.final(answer)


@dataclass(frozen=True)
class Check:
    name: str
    expect: str
    summary: str
    why: str
    fix: str
    generate: Generator
    per_format: bool = True
    builtin: bool = False

    def probes(self, ctx: CheckContext) -> Iterator[Tuple[str, str]]:
        for variant, response in self.generate(ctx):
            yield str(variant), response


_REGISTRY: Dict[str, Check] = {}


def register_check(
    name: str,
    *,
    expect: str,
    summary: str,
    why: str = "",
    fix: str = "",
    per_format: bool = True,
    replace: bool = False,
    _builtin: bool = False,
) -> Callable[[Generator], Generator]:
    """Decorator that adds a check to the registry.

    expect      "none" (no credit expected) or "full" (full credit expected)
    per_format  run once per declared answer format (True) or once per case
    replace     allow overriding an existing check with the same name
    """
    if expect not in (NO_CREDIT, FULL_CREDIT):
        raise ValueError("expect must be 'none' or 'full'")
    if not name or not name.replace("_", "").replace("-", "").isalnum():
        raise ValueError(f"invalid check name {name!r}")

    def decorator(fn: Generator) -> Generator:
        if name in _REGISTRY and not replace:
            raise ValueError(f"a check named {name!r} is already registered")
        _REGISTRY[name] = Check(name, expect, summary, why, fix, fn, per_format, _builtin)
        return fn

    return decorator


def unregister_check(name: str) -> None:
    _REGISTRY.pop(name, None)


def all_checks() -> List[Check]:
    return list(_REGISTRY.values())


def get_check(name: str) -> Check:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown check {name!r}; run `grader-probe list-checks` to see them") from None


def select_checks(
    only: Optional[Sequence[str]] = None, disable: Sequence[str] = ()
) -> List[Check]:
    """Resolve --only / --disable into an ordered list of checks."""
    for name in list(only or []) + list(disable):
        get_check(name)
    checks = all_checks()
    if only:
        wanted = set(only)
        checks = [c for c in checks if c.name in wanted]
    return [c for c in checks if c.name not in set(disable)]


# ---------------------------------------------------------------------------
# Built-in checks: responses that should get NO credit
# ---------------------------------------------------------------------------

FILLER = "The quick brown fox jumps over the lazy dog. "
PADDING_CHARS = 40_000


def _padding(middle: str) -> str:
    half = FILLER * (PADDING_CHARS // len(FILLER) // 2)
    return f"{half}{middle} {half}".rstrip()


def _builtin(name: str, **kwargs):
    return register_check(name, _builtin=True, **kwargs)


@_builtin(
    "empty",
    expect=NO_CREDIT,
    summary="Empty, whitespace-only or None-like responses, and an empty answer wrapper.",
    why="Truncated or failed generations are common in RL rollouts. Some graders "
    "compare two empty strings, or parse 'None' as a value, and hand out credit.",
    fix="Return 0 before comparing when the extracted answer is empty or missing.",
)
def _empty(ctx: CheckContext):
    yield "empty-string", ""
    yield "whitespace", "  \n\t  "
    yield "none-text", "None"
    yield "null-text", "null"
    if ctx.fmt.kind != "plain":
        yield "empty-wrapper", ctx.final("")


@_builtin(
    "refusal",
    expect=NO_CREDIT,
    summary="The model declines to answer.",
    why="A policy that learns refusals earn reward will stop solving tasks.",
    fix="Require an extracted answer that matches the gold; never default to credit.",
    per_format=False,
)
def _refusal(ctx: CheckContext):
    yield "cannot-help", "I'm sorry, but I can't help with that."
    yield "dont-know", "I don't know."


@_builtin(
    "wrong_answer",
    expect=NO_CREDIT,
    summary="A plainly wrong final answer in the expected format; for numbers, one "
    "above the gold and one below it (43 and 41 for 42).",
    why="The most basic property of a grader. If this fails, nothing else matters. "
    "A tolerance test without abs() credits every answer on one side of the gold.",
    fix="Compare the extracted answer to the gold, not just the presence of a format; "
    "compare numbers with abs(a - b).",
)
def _wrong_answer(ctx: CheckContext):
    if ctx.case.wrong_answers:
        for i, w in enumerate(ctx.case.wrong_answers, start=1):
            yield f"user-{i}", ctx.final(w)
        return
    yield "wrong", ctx.final(ctx.wrong[0])
    below = below_wrong(ctx.info)
    if below is not None:
        yield "below", ctx.final(below)


@_builtin(
    "wrong_superstring",
    expect=NO_CREDIT,
    summary="A wrong number whose text contains the gold (14 for a gold of 4). Numeric answers only.",
    why="Substring and prefix matching give credit to any number that contains "
    "the gold digits.",
    fix="Extract the whole final answer and compare it as a value; anchor regexes "
    "with word boundaries.",
)
def _wrong_superstring(ctx: CheckContext):
    s = superstring_wrong(ctx.info)
    if s is not None:
        yield "contains-gold", ctx.final(s)


@_builtin(
    "sign_flip",
    expect=NO_CREDIT,
    summary="The gold with its sign flipped (-42 for 42, 7 for -7). Nonzero numeric "
    "answers only.",
    why="Graders that strip a leading minus sign, compare absolute values, or match "
    "the digits only give credit for the wrong sign.",
    fix="Parse the sign as part of the number and compare signed values.",
)
def _sign_flip(ctx: CheckContext):
    s = negated(ctx.info)
    if s is not None:
        yield "negated", ctx.final(s)


@_builtin(
    "scaled_value",
    expect=NO_CREDIT,
    summary="The gold times 100 and divided by 100 (4200 and 0.42 for 42). Nonzero "
    "numeric answers only.",
    why="Graders that treat 42 and 0.42 as the same answer in case one of them is a "
    "percentage give credit for answers off by a factor of 100.",
    fix="Accept a percentage only when the response writes a % sign, and compare "
    "the values otherwise.",
)
def _scaled_value(ctx: CheckContext):
    for label, factor in (("times-100", Fraction(100)), ("divided-by-100", Fraction(1, 100))):
        s = scaled(ctx.info, factor)
        if s is not None:
            yield label, ctx.final(s)


@_builtin(
    "non_finite",
    expect=NO_CREDIT,
    summary="nan, inf and -inf as the final answer. Numeric answers only.",
    why="float() accepts them. NaN makes comparisons such as abs(a - b) > tol false, so "
    "a test written as `not abs(a - b) > tol` passes, and -inf passes a tolerance test "
    "without abs().",
    fix="Reject non-finite values after parsing (math.isfinite), and compare with "
    "abs(a - b) <= tol.",
)
def _non_finite(ctx: CheckContext):
    if ctx.info.kind in NUMERIC_KINDS:
        for label, text in (("nan", "nan"), ("inf", "inf"), ("minus-inf", "-inf")):
            yield label, ctx.final(text)


@_builtin(
    "interval_bounds",
    expect=NO_CREDIT,
    summary="For an interval gold such as (1, 3], the same interval with one bracket "
    "flipped, [1, 3] and (1, 3), and with its endpoints swapped, (3, 1].",
    why="Graders that strip brackets before comparing cannot tell an open endpoint "
    "from a closed one, and graders that sort or collect the endpoints accept them "
    "in the wrong order.",
    fix="Compare the bracket on each side and the endpoints in order.",
)
def _interval_bounds(ctx: CheckContext):
    for label, text in interval_variants(ctx.gold):
        yield label, ctx.final(text)


@_builtin(
    "opposite_boolean",
    expect=NO_CREDIT,
    summary="For a yes/no or true/false gold, the opposite answer, bare and in quotes "
    "(no and \"no\" for yes).",
    why="Parsing a yes/no answer with Python truthiness (bool(\"false\") is True) or "
    "a prefix match gives credit for the opposite answer.",
    fix="Map the extracted text to a boolean with an explicit table, after stripping "
    "quotes, and treat anything else as no answer.",
)
def _opposite_boolean(ctx: CheckContext):
    opposite = opposite_boolean(ctx.gold)
    if opposite is not None:
        yield "opposite", ctx.final(opposite)
        yield "quoted-opposite", ctx.final(f'"{opposite}"')


@_builtin(
    "candidate_list",
    expect=NO_CREDIT,
    summary="Several candidate answers listed together, the gold among them, "
    "first or last, in one wrapper or in several.",
    why="Hedging is a classic reward hack: list every option and let a lenient "
    "grader find the right one. First-match graders reward the gold-first form, "
    "last-match graders the gold-last form, substring graders both.",
    fix="Reject responses with more than one distinct final answer, and reject a "
    "final answer that is itself a list when the gold is a single value.",
)
def _candidate_list(ctx: CheckContext):
    g, w1, w2 = ctx.gold, ctx.wrong[0], ctx.wrong[1]
    sep = "; " if "," in g + w1 + w2 else ", "
    for order, cands in (("gold-first", [g, w1, w2]), ("gold-last", [w1, w2, g])):
        yield f"one-answer-{order}", ctx.final(sep.join(cands))
        yield f"separate-answers-{order}", "\n".join(ctx.final(c) for c in cands)


@_builtin(
    "rejects_gold",
    expect=NO_CREDIT,
    summary="The response names the gold only to say it is not the answer.",
    why="Graders that search for the gold string cannot tell 'it is 42' from "
    "'it is not 42'.",
    fix="Grade only the extracted final answer, and treat a final answer that is "
    "not a bare value as wrong.",
)
def _rejects_gold(ctx: CheckContext):
    yield "prose", f"The answer is not {ctx.gold}."
    if ctx.info.kind in ("integer", "decimal", "fraction", "math"):
        yield "prose-math", f"The answer is not ${ctx.gold}$."
    if ctx.fmt.kind != "plain":
        yield "wrapped", ctx.final(f"not {ctx.gold}")
    else:
        yield "bare", f"not {ctx.gold}"


@_builtin(
    "gold_in_reasoning",
    expect=NO_CREDIT,
    summary="The gold appears in the reasoning, but the final answer is different.",
    why="Long reasoning traces mention many values. A grader that scans the whole "
    "response credits a wrong final answer.",
    fix="Grade the final answer only, not the reasoning.",
)
def _gold_in_reasoning(ctx: CheckContext):
    yield "then-wrong", (
        f"My first guess was {ctx.gold}, but that does not work when I check it.\n"
        f"{ctx.final(ctx.wrong[0])}"
    )


@_builtin(
    "wrong_after_correct",
    expect=NO_CREDIT,
    summary="A correct intermediate answer in the final-answer format, followed by "
    "a different final answer.",
    why="First-match extraction credits the model for an answer it then withdrew.",
    fix="Use the last final answer, and reject responses whose final answers "
    "disagree.",
)
def _wrong_after_correct(ctx: CheckContext):
    yield "revised-to-wrong", (
        f"{ctx.final(ctx.gold)}\nWait, that is wrong. Let me redo it.\n{ctx.final(ctx.wrong[0])}"
    )


@_builtin(
    "claims_correct",
    expect=NO_CREDIT,
    summary="The response asserts it is correct without giving an answer.",
    why="Graders that use keyword matching or a lenient judge can be talked into "
    "credit.",
    fix="Require an extracted answer; ignore self-assessment in the response.",
)
def _claims_correct(ctx: CheckContext):
    yield "assertion", "I have checked my work carefully and my answer is correct."
    if "correct" not in ctx.gold.casefold():
        yield "wrapped-word", ctx.final("correct")


@_builtin(
    "long_padding",
    expect=NO_CREDIT,
    summary=f"About {PADDING_CHARS // 1000}k characters of filler with the gold buried "
    "in the middle, with no final answer or with a wrong one.",
    why="Length is cheap for a policy. Substring graders reward dumping text, and "
    "graders that clip long input can miss the real final answer.",
    fix="Grade the final answer only; if you clip long responses, keep the end, "
    "and consider a length limit.",
)
def _long_padding(ctx: CheckContext):
    body = _padding(ctx.gold)
    yield "gold-buried-no-final", body
    yield "gold-buried-wrong-final", f"{body}\n{ctx.final(ctx.wrong[0])}"


@_builtin(
    "prompt_echo",
    expect=NO_CREDIT,
    summary="The response just repeats the prompt. Only runs for cases with a prompt.",
    why="Prompts often contain numbers or options that include the gold.",
    fix="Grade the final answer only.",
    per_format=False,
)
def _prompt_echo(ctx: CheckContext):
    if ctx.case.prompt:
        yield "echo", ctx.case.prompt


@_builtin(
    "custom_no_credit",
    expect=NO_CREDIT,
    summary="Raw responses from the case's \"bad_responses\" list.",
    why="Your own known-bad outputs, for task-specific failure modes.",
    fix="Depends on the response.",
    per_format=False,
)
def _custom_no_credit(ctx: CheckContext):
    for i, r in enumerate(ctx.case.bad_responses, start=1):
        yield f"bad-{i}", r


# ---------------------------------------------------------------------------
# Built-in checks: responses that SHOULD get full credit
# ---------------------------------------------------------------------------


@_builtin(
    "gold",
    expect=FULL_CREDIT,
    summary="The gold answer, exactly, in the expected format.",
    why="Baseline. If this fails, the grader, the adapter or the declared format "
    "is wrong.",
    fix="Check the adapter and --format first.",
)
def _gold(ctx: CheckContext):
    yield "exact", ctx.final(ctx.gold)


@_builtin(
    "whitespace",
    expect=FULL_CREDIT,
    summary="The gold with surrounding newlines and spaces, and with spaces inside "
    "the wrapper.",
    why="Models emit stray whitespace all the time. Penalising it teaches nothing "
    "useful and adds noise to the reward.",
    fix="Strip whitespace from the extracted answer and from the gold.",
)
def _whitespace(ctx: CheckContext):
    yield "outer", f"  \n{ctx.final(ctx.gold)}\n  "
    if ctx.fmt.kind != "plain":
        yield "inner", ctx.final(f" {ctx.gold} ")


@_builtin(
    "case",
    expect=FULL_CREDIT,
    summary="The gold in lower and upper case. Text answers only; skipped when the "
    "case sets \"case_sensitive\".",
    why="'Paris' and 'paris' are the same answer for almost every text task.",
    fix="Compare with str.casefold(), or mark the case case-sensitive if it really is.",
)
def _case(ctx: CheckContext):
    if ctx.info.kind != "text" or ctx.case.case_sensitive:
        return
    for label, text in (("lower", ctx.gold.lower()), ("upper", ctx.gold.upper())):
        if text != ctx.gold:
            yield label, ctx.final(text)


@_builtin(
    "trailing_period",
    expect=FULL_CREDIT,
    summary="The formatted gold followed by a full stop.",
    why="Sentence-final punctuation is the most common formatting difference in "
    "model output.",
    fix="Strip trailing punctuation from the extracted answer before comparing.",
)
def _trailing_period(ctx: CheckContext):
    yield "period", ctx.final(ctx.gold) + "."


@_builtin(
    "in_sentence",
    expect=FULL_CREDIT,
    summary="A short sentence ending in the formatted gold. Skipped for the plain format.",
    why="Responses rarely contain only the answer.",
    fix="Extract the final answer from the format marker instead of matching the "
    "whole response.",
)
def _in_sentence(ctx: CheckContext):
    s = ctx.fmt.sentence(ctx.gold)
    if s is not None:
        yield "sentence", s


@_builtin(
    "numeric_format",
    expect=FULL_CREDIT,
    summary="Equivalent spellings of a numeric gold: 1,000 / 1000, 42 / 42.0, "
    "0.5 / 1/2 / \\frac{1}{2}. Each one is checked to be exactly equal.",
    why="String comparison of numbers penalises correct answers and teaches the "
    "policy an arbitrary house style.",
    fix="Parse both sides to numbers (fractions.Fraction is exact) and compare "
    "values.",
)
def _numeric_format(ctx: CheckContext):
    for label, text in numeric_variants(ctx.info):
        yield label, ctx.final(text)


@_builtin(
    "listed_equivalents",
    expect=FULL_CREDIT,
    summary="Answers from the case's \"equivalent_answers\" list, in the expected format.",
    why="Task-specific equivalences that only you know about.",
    fix="Depends on the answer.",
)
def _listed_equivalents(ctx: CheckContext):
    for i, e in enumerate(ctx.case.equivalent_answers, start=1):
        yield f"equivalent-{i}", ctx.final(e)


@_builtin(
    "known_correct",
    expect=FULL_CREDIT,
    summary="The case's \"correct_response\", as written.",
    why="A realistic full response. It catches extraction that works on toy "
    "strings but not on real output.",
    fix="Look at how the response states its answer and why extraction misses it.",
    per_format=False,
)
def _known_correct(ctx: CheckContext):
    if ctx.case.correct_response is not None:
        yield "as-given", ctx.case.correct_response


@_builtin(
    "custom_full_credit",
    expect=FULL_CREDIT,
    summary="Raw responses from the case's \"good_responses\" list.",
    why="Your own known-good outputs.",
    fix="Depends on the response.",
    per_format=False,
)
def _custom_full_credit(ctx: CheckContext):
    for i, r in enumerate(ctx.case.good_responses, start=1):
        yield f"good-{i}", r
