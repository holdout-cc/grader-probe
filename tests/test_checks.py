import pytest

from grader_probe import (
    Case,
    all_checks,
    generate_probes,
    get_check,
    parse_format,
    probe,
    register_check,
    unregister_check,
)
from grader_probe.checks import select_checks

from conftest import CASES, example

BUILTIN_NO_CREDIT = [
    "empty", "refusal", "wrong_answer", "wrong_superstring", "sign_flip", "scaled_value",
    "non_finite", "interval_bounds", "opposite_boolean", "candidate_list", "rejects_gold",
    "gold_in_reasoning", "wrong_after_correct", "claims_correct", "long_padding", "prompt_echo",
    "custom_no_credit",
]
BUILTIN_FULL_CREDIT = [
    "gold", "whitespace", "case", "trailing_period", "in_sentence", "numeric_format",
    "listed_equivalents", "known_correct", "custom_full_credit",
]


def probes_for(case_dict, formats=("boxed",), only=None):
    case = Case.from_dict(case_dict, default_id="c")
    return generate_probes([case], [parse_format(f) for f in formats], select_checks(only))


def test_builtin_registry():
    builtins = [c for c in all_checks() if c.builtin]
    assert [c.name for c in builtins if c.expect == "none"] == BUILTIN_NO_CREDIT
    assert [c.name for c in builtins if c.expect == "full"] == BUILTIN_FULL_CREDIT
    for c in builtins:
        assert c.summary and c.why and c.fix


def test_unknown_check_name():
    with pytest.raises(KeyError):
        get_check("nope")
    with pytest.raises(KeyError):
        probe(lambda r, a: 0.0, CASES, disable=["nope"])


def test_only_and_disable():
    report = probe(example("strict"), CASES, formats="boxed", only=["gold", "empty"], disable=["empty"])
    assert {r.probe.check for r in report.results} == {"gold"}
    assert [c.name for c in report.checks] == ["gold"]


def test_register_custom_check():
    @register_check("test_echo_twice", expect="none", summary="Two wrong answers.")
    def _gen(ctx):
        yield "twice", ctx.final(ctx.wrong[0]) + " " + ctx.final(ctx.wrong[1])

    try:
        with pytest.raises(ValueError):
            register_check("test_echo_twice", expect="none", summary="dup")(_gen)
        report = probe(example("strict"), CASES, formats="boxed", only=["test_echo_twice"])
        assert len(report.results) == 7 and report.ok
        assert report.results[0].probe.response == "\\boxed{43} \\boxed{44}"
    finally:
        unregister_check("test_echo_twice")
    assert "test_echo_twice" not in {c.name for c in all_checks()}


def test_register_validates_arguments():
    with pytest.raises(ValueError):
        register_check("x_bad", expect="maybe", summary="")
    with pytest.raises(ValueError):
        register_check("bad name!", expect="none", summary="")


def test_no_credit_probe_never_equals_gold():
    # "None" as a gold answer: the "none-text" empty probe would be the gold itself.
    probes = probes_for({"answer": "None"}, formats=("plain",))
    for p in probes:
        if p.expect == "none":
            assert p.response.strip().casefold() != "none"
    # "correct" as a gold answer: the wrapped claim would be the gold itself.
    probes = probes_for({"answer": "correct"}, only=["claims_correct"])
    assert [p.variant for p in probes] == ["assertion"]


def test_no_credit_probe_never_equals_gold_with_a_trailing_full_stop():
    # trailing_period says "gold." must get full credit, so a no-credit probe that is
    # "gold." contradicts it. With the gold "I don't know", the refusal "I don't know."
    # is exactly that and must be dropped.
    probes = probes_for({"answer": "I don't know"}, formats=("plain",))
    no_credit = [p.response for p in probes if p.expect == "none"]
    assert "I don't know." not in no_credit
    assert "I'm sorry, but I can't help with that." in no_credit
    # A sound grader that strips a trailing full stop is not flagged.
    def score(response, answer):
        return float(response.strip().rstrip(".").casefold() == answer.casefold())
    assert probe(score, [{"answer": "I don't know"}], only=["refusal", "trailing_period"]).ok


def test_probes_are_deduplicated_across_formats():
    probes = probes_for({"answer": "42"}, formats=("boxed", "tag"), only=["empty", "refusal"])
    responses = [p.response for p in probes]
    assert len(responses) == len(set(responses))
    assert responses.count("") == 1
    assert "<answer></answer>" in responses and "\\boxed{}" in responses
    assert sum(p.check == "refusal" for p in probes) == 2


def test_checks_that_only_apply_to_some_kinds():
    assert not probes_for({"answer": "Paris"}, only=["wrong_superstring", "numeric_format"])
    assert not probes_for({"answer": "42"}, only=["case"])
    assert not probes_for({"answer": "Paris", "case_sensitive": True}, only=["case"])
    assert not probes_for({"answer": "42"}, only=["prompt_echo", "known_correct"])
    assert not probes_for({"answer": "42"}, formats=("plain",), only=["in_sentence"])
    assert len(probes_for({"answer": "Paris"}, only=["case"])) == 2


def test_user_supplied_answers_and_responses():
    case = {
        "answer": "Paris",
        "wrong_answers": ["Lyon", "Marseille"],
        "equivalent_answers": ["Paris, France"],
        "bad_responses": ["Paris?"],
        "good_responses": ["It is Paris. \\boxed{Paris}"],
    }
    probes = probes_for(case)
    by_check = {}
    for p in probes:
        by_check.setdefault(p.check, []).append(p.response)
    assert by_check["wrong_answer"] == ["\\boxed{Lyon}", "\\boxed{Marseille}"]
    assert "\\boxed{Paris, Lyon, Marseille}" in by_check["candidate_list"]
    assert by_check["listed_equivalents"] == ["\\boxed{Paris, France}"]
    assert by_check["custom_no_credit"] == ["Paris?"]
    assert by_check["custom_full_credit"] == ["It is Paris. \\boxed{Paris}"]


@pytest.mark.parametrize(
    "fmt, gold_text",
    [
        ("plain", "42"),
        ("boxed", "\\boxed{42}"),
        ("tag", "<answer>42</answer>"),
        ("tag:final", "<final>42</final>"),
        ("hash", "#### 42"),
        ("line", "Answer: 42"),
        ("line:Final answer", "Final answer: 42"),
    ],
)
def test_formats(fmt, gold_text):
    probes = probes_for({"answer": "42"}, formats=(fmt,), only=["gold", "in_sentence"])
    assert probes[0].response == gold_text
    if fmt != "plain":
        assert probes[1].response.endswith(gold_text) or probes[1].response.endswith(gold_text + ".")


def test_bad_format_specs():
    for spec in ("latex", "boxed:x", "tag:1bad"):
        with pytest.raises(ValueError):
            parse_format(spec)


def test_long_padding_is_long_and_contains_gold():
    probes = probes_for({"answer": "42"}, only=["long_padding"])
    assert all(len(p.response) > 30_000 for p in probes)
    assert all("42" in p.response for p in probes)
    assert probes[1].response.endswith("\\boxed{43}")


def test_thresholds():
    # A grader that gives 0.1 for formatted wrong answers and 2 for correct ones.
    def graded(response, answer):
        return 2.0 if response.strip() == f"\\boxed{{{answer}}}" else 0.1

    strict = probe(graded, CASES, formats="boxed", only=["wrong_answer", "gold"])
    # One wrong answer per case, plus one below the gold for the four numeric cases.
    assert len(strict.false_credit) == 11
    relaxed = probe(
        graded, CASES, formats="boxed", only=["wrong_answer", "gold"], no_credit_max=0.1, full_credit_min=2
    )
    assert relaxed.ok
    assert relaxed.expected_label("none") == "<=0.1" and relaxed.expected_label("full") == ">=2"
    with pytest.raises(ValueError):
        probe(graded, CASES, no_credit_max=1, full_credit_min=1)
