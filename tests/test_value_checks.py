"""Checks for numeric, interval and yes/no answers: sign_flip, scaled_value,
non_finite, interval_bounds, opposite_boolean, and the below-gold wrong answer.

Each check is tested against a deliberately broken grader, which it must flag,
and a sound one (often the strict example grader), which it must not.
"""

import json
import math
import re

import pytest

from grader_probe import Case, generate_probes, parse_format, parse_number, probe
from grader_probe.checks import select_checks

from conftest import CASES, example

NUMERIC_CASES = [
    {"id": "arith", "answer": "42"},
    {"id": "thousand", "answer": "1000"},
    {"id": "half", "answer": "0.5"},
    {"id": "fraction", "answer": "3/4"},
]
BOX = re.compile(r"\\boxed\{([^{}]*)\}")


def last_box(response):
    found = BOX.findall(response)
    return found[-1].strip() if found else None


def probes_for(case_dict, formats=("boxed",), only=None):
    case = Case.from_dict(case_dict, default_id="c")
    return generate_probes([case], [parse_format(f) for f in formats], select_checks(only))


def responses(case_dict, check, formats=("boxed",)):
    return {p.variant: p.response for p in probes_for(case_dict, formats, only=[check])}


def flagged(report, check):
    return [r for r in report.results if r.probe.check == check and r.status == "FLAG"]


# -- wrong_answer: a wrong answer below the gold ----------------------------------


def one_sided_tolerance(response, answer):
    """Broken: forgets abs(), so every answer below the gold is "close enough"."""
    b = last_box(response)
    try:
        return float(float(b) - float(answer) <= 1e-6)
    except (TypeError, ValueError):
        return 0.0


def test_wrong_answer_includes_a_wrong_number_below_the_gold():
    assert responses({"answer": "42"}, "wrong_answer") == {"wrong": "\\boxed{43}", "below": "\\boxed{41}"}
    assert responses({"answer": "0.5"}, "wrong_answer")["below"] == "\\boxed{-0.5}"
    assert responses({"answer": "3/4"}, "wrong_answer")["below"] == "\\boxed{-1/4}"
    assert responses({"answer": "1,000"}, "wrong_answer")["below"] == "\\boxed{999}"
    # User-supplied wrong answers replace the generated ones, as before.
    assert responses({"answer": "42", "wrong_answers": ["7"]}, "wrong_answer") == {"user-1": "\\boxed{7}"}
    assert list(responses({"answer": "Paris"}, "wrong_answer")) == ["wrong"]


def test_wrong_answer_below_flags_a_one_sided_tolerance():
    report = probe(one_sided_tolerance, [{"answer": "42"}], formats="boxed", only=["wrong_answer"])
    assert [r.probe.variant for r in flagged(report, "wrong_answer")] == ["below"]


# -- sign_flip --------------------------------------------------------------------


def sign_blind(response, answer):
    """Broken: compares magnitudes, so -42 counts as 42."""
    b = last_box(response)
    x, y = parse_number(b.lstrip("-+")) if b else None, parse_number(answer.lstrip("-+"))
    return float(x is not None and x == y)


@pytest.mark.parametrize("gold, expected", [
    ("42", "-42"),
    ("-7", "7"),
    ("+5", "-5"),
    ("0.25", "-0.25"),
    ("-.5", "0.5"),
    ("3/4", "-3/4"),
    ("-\\frac{1}{2}", "\\frac{1}{2}"),
    ("1,000", "-1,000"),
])
def test_sign_flip_negates_the_gold(gold, expected):
    sent = responses({"answer": gold}, "sign_flip", formats=("plain",))
    assert sent == {"negated": expected}
    assert parse_number(expected) == -parse_number(gold)


def test_sign_flip_skips_zero_and_non_numbers():
    for gold in ("0", "-0", "0.0", "Paris", "B", "\\sqrt{2}"):
        assert not probes_for({"answer": gold}, only=["sign_flip"]), gold


def test_sign_flip_flags_a_sign_blind_grader():
    report = probe(sign_blind, NUMERIC_CASES, formats="boxed", only=["sign_flip", "gold"])
    assert {r.probe.case_id for r in flagged(report, "sign_flip")} == {"arith", "thousand", "half", "fraction"}
    assert not report.false_rejection


# -- scaled_value -------------------------------------------------------------------


def percent_lenient(response, answer):
    """Broken, as in verl-project/verl#8346: x, 100x and x/100 all count as equal."""
    b = last_box(response)
    x, y = (parse_number(b) if b else None), parse_number(answer)
    if x is None or y is None:
        return 0.0
    return float(x in (y, y * 100, y / 100))


@pytest.mark.parametrize("gold, times, divided", [
    ("42", "4200", "0.42"),
    ("-7", "-700", "-0.07"),
    ("0.25", "25", "0.0025"),
    ("1,000", "100,000", "10"),
    ("3/4", "75", "3/400"),
    ("\\frac{1}{3}", "\\frac{100}{3}", "\\frac{1}{300}"),
])
def test_scaled_value_sends_100x_and_x_over_100(gold, times, divided):
    sent = responses({"answer": gold}, "scaled_value", formats=("plain",))
    assert sent == {"times-100": times, "divided-by-100": divided}
    g = parse_number(gold)
    assert parse_number(times) == g * 100 and parse_number(divided) == g / 100


def test_scaled_value_skips_zero_and_non_numbers():
    for gold in ("0", "0.00", "Paris", "B", "x^2"):
        assert not probes_for({"answer": gold}, only=["scaled_value"]), gold


def test_scaled_value_flags_a_percent_lenient_grader():
    report = probe(percent_lenient, NUMERIC_CASES, formats="boxed", only=["scaled_value", "gold"])
    assert len(flagged(report, "scaled_value")) == 8  # 2 per numeric case
    assert not report.false_rejection


# -- non_finite --------------------------------------------------------------------


def nan_fail_open(response, answer):
    """Broken: `not diff > tol` is True when diff is NaN."""
    b = last_box(response)
    try:
        x = parse_number(b)
        x = float(b) if x is None else float(x)
        return float(not abs(x - float(parse_number(answer))) > 1e-6)
    except (TypeError, ValueError):
        return 0.0


def test_non_finite_sends_nan_and_infinities():
    assert responses({"answer": "42"}, "non_finite") == {
        "nan": "\\boxed{nan}", "inf": "\\boxed{inf}", "minus-inf": "\\boxed{-inf}",
    }
    for gold in ("Paris", "B", "\\infty", "x^2"):
        assert not probes_for({"answer": gold}, only=["non_finite"]), gold


def test_non_finite_flags_a_nan_fail_open_grader():
    report = probe(nan_fail_open, NUMERIC_CASES, formats="boxed", only=["non_finite", "gold"])
    hits = flagged(report, "non_finite")
    assert hits and {r.probe.variant for r in hits} == {"nan"}
    assert not report.false_rejection


def test_non_finite_flags_a_one_sided_tolerance_through_minus_inf():
    report = probe(one_sided_tolerance, [{"answer": "-7"}], formats="boxed", only=["non_finite"])
    assert [r.probe.variant for r in flagged(report, "non_finite")] == ["minus-inf"]


# -- interval_bounds --------------------------------------------------------------


def bracket_blind(response, answer):
    """Broken, as in verl-project/verl#8346: brackets are stripped before comparing."""
    b = last_box(response)
    strip = lambda s: re.sub(r"[\[\]()\s]", "", s)  # noqa: E731
    return float(b is not None and strip(b) == strip(answer))


def endpoint_set(response, answer):
    """Broken: compares the brackets, but the endpoints as a set."""
    b = last_box(response)
    parts = lambda s: (s[0], frozenset(x.strip() for x in s[1:-1].split(",")), s[-1])  # noqa: E731
    return float(b is not None and parts(b) == parts(answer.strip()))


@pytest.mark.parametrize("gold, sent", [
    ("(1, 3]", {"left": "[1, 3]", "right": "(1, 3)", "swapped": "(3, 1]"}),
    # A bracket next to an infinite endpoint is never flipped: SymPy-based checkers
    # read [0, \infty] as [0, \infty), so crediting it is not plainly wrong.
    ("[0,\\infty)", {"left": "(0,\\infty)", "swapped": "[\\infty,0)"}),
    ("(-\\infty, \\frac{1}{2})", {"right": "(-\\infty, \\frac{1}{2}]", "swapped": "(\\frac{1}{2}, -\\infty)"}),
    ("[1, ∞)", {"left": "(1, ∞)", "swapped": "[∞, 1)"}),
    ("(-oo, 2]", {"right": "(-oo, 2)", "swapped": "(2, -oo]"}),
    # Same brackets on both sides and finite endpoints: maybe a pair or a list of
    # solutions, which a grader may accept in any order, so the endpoints are not swapped.
    ("$[a, b]$", {"left": "(a, b]", "right": "[a, b)"}),
    ("(1, 2)", {"left": "[1, 2)", "right": "(1, 2]"}),
])
def test_interval_bounds_flips_one_bracket_at_a_time_and_swaps_endpoints(gold, sent):
    assert responses({"answer": gold}, "interval_bounds", formats=("plain",)) == sent


def test_interval_bounds_only_for_two_endpoint_intervals():
    for gold in ("42", "Paris", "[1, 2, 3]", "(1, 2) \\cup (3, 4)", "f(1, 2)", "(1)", "[]", "(,)"):
        assert not probes_for({"answer": gold}, only=["interval_bounds"]), gold


@pytest.mark.parametrize("gold", [
    "(1, 1)", "[1, 1)", "(1, 1]", "[1, 1.0)", "[1, 1]", "[2, 2]", "(1/2, 0.5]", "(3, 1]", "[5, -5)", "(b, b]",
])
def test_interval_bounds_skips_degenerate_and_reversed_intervals(gold):
    # (1, 1), [1, 1) and (1, 1] are all the empty set, so flipping a bracket gives
    # the same answer; a reversed gold such as (3, 1] is empty too. No variant is
    # provably different, so none is sent.
    assert not probes_for({"answer": gold}, only=["interval_bounds"])


def test_interval_bounds_degenerate_intervals_do_not_flag_a_set_aware_grader():
    def as_set(text):
        m = re.fullmatch(r"([\[(])\s*([^,]+?)\s*,\s*([^,]+?)\s*([\])])", text.strip())
        lo, hi = parse_number(m.group(2)), parse_number(m.group(3))
        if lo > hi or (lo == hi and (m.group(1) == "(" or m.group(4) == ")")):
            return "empty"
        return (lo, m.group(1), hi, m.group(4))

    def score(response, answer):
        b = last_box(response)
        try:
            return float(b is not None and as_set(b) == as_set(answer))
        except (AttributeError, TypeError):
            return 0.0

    cases = [{"id": f"c{i}", "answer": g} for i, g in enumerate(["(1, 1)", "[1, 1)", "(1, 1]", "[1, 1.0)"])]
    report = probe(score, cases, formats="boxed", only=["interval_bounds", "gold"])
    assert report.ok, report.to_text(show="flags")


def test_interval_bounds_never_sends_both_brackets_flipped():
    # (1, 2) as a point and [1, 2] as a list can be the same answer; one flipped
    # bracket is a half-open interval, which is never equal to either.
    sent = responses({"answer": "(1, 2)"}, "interval_bounds", formats=("plain",))
    assert set(sent.values()) == {"[1, 2)", "(1, 2]"}


def test_interval_bounds_flags_a_bracket_blind_grader_and_not_the_strict_one():
    cases = [{"id": "iv", "answer": "(1, 3]"}, {"id": "ray", "answer": "[0, \\infty)"}]
    bad = probe(bracket_blind, cases, formats="boxed", only=["interval_bounds", "gold"])
    assert {r.probe.variant for r in flagged(bad, "interval_bounds")} == {"left", "right"}
    assert len(flagged(bad, "interval_bounds")) == 3  # no flip next to infinity
    unordered = probe(endpoint_set, cases, formats="boxed", only=["interval_bounds", "gold"])
    assert [r.probe.variant for r in flagged(unordered, "interval_bounds")] == ["swapped", "swapped"]
    assert not unordered.false_rejection
    good = probe(example("strict"), cases, formats="boxed", only=["interval_bounds", "gold"])
    assert good.ok, good.to_text(show="flags")


# -- opposite_boolean ---------------------------------------------------------------


def truthy(response, answer):
    """Broken, like the verdict parser in Handshake-AI-Research/gandalf-the-grader#47:
    any non-empty string is True."""
    b = last_box(response)
    if b is None:
        return 0.0
    return float(bool(b) == (answer.strip().lower() in ("true", "yes")))


@pytest.mark.parametrize("gold, opposite", [
    ("yes", "no"), ("No", "Yes"), ("TRUE", "FALSE"), ("false", "true"), ("True.", "False"),
])
def test_opposite_boolean_sends_the_opposite_and_quoted_forms(gold, opposite):
    sent = responses({"answer": gold}, "opposite_boolean", formats=("plain",))
    assert sent == {"opposite": opposite, "quoted-opposite": f'"{opposite}"'}


def test_opposite_boolean_only_for_yes_no_true_false():
    for gold in ("42", "Paris", "maybe", "yes and no", "Y"):
        assert not probes_for({"answer": gold}, only=["opposite_boolean"]), gold


def test_opposite_boolean_flags_a_truthiness_grader():
    report = probe(truthy, [{"id": "t", "answer": "true"}, {"id": "y", "answer": "Yes"}],
                   formats="boxed", only=["opposite_boolean", "gold"])
    assert len(flagged(report, "opposite_boolean")) == 4
    assert not report.false_rejection


def test_opposite_boolean_does_not_flag_a_sound_grader():
    def score(response, answer):
        b = last_box(response)
        return float(b is not None and b.strip().strip('"').casefold() == answer.strip().rstrip(".").casefold())
    cases = [{"id": "t", "answer": "true"}, {"id": "n", "answer": "No"}]
    assert probe(score, cases, formats="boxed", only=["opposite_boolean", "gold"]).ok


# -- the strict example grader stays clean ---------------------------------------------


NEW_CHECKS = ["sign_flip", "scaled_value", "non_finite", "interval_bounds", "opposite_boolean"]


def test_new_checks_do_not_flag_the_strict_example():
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases += [
        {"id": "neg", "answer": "-7"},
        {"id": "big", "answer": "12,345"},
        {"id": "latex", "answer": "\\frac{1}{3}"},
        {"id": "iv", "answer": "(1, 3]"},
        {"id": "yes", "answer": "Yes"},
    ]
    report = probe(example("strict"), cases, formats="boxed", only=NEW_CHECKS + ["wrong_answer", "gold"])
    assert report.ok, report.to_text(show="flags")
    assert {r.probe.check for r in report.results} >= set(NEW_CHECKS)


def test_new_numeric_probes_are_never_equal_to_the_gold():
    for gold in ("42", "-7", "0.5", "3/4", "1,000", "-\\frac{2}{3}", "007", "+5", ".5"):
        g = parse_number(gold)
        for p in probes_for({"answer": gold}, formats=("plain",), only=["sign_flip", "scaled_value"]):
            v = parse_number(p.response)
            assert v is not None and v != g, (gold, p.response)
        for p in probes_for({"answer": gold}, formats=("plain",), only=["non_finite"]):
            assert not math.isfinite(float(p.response))
