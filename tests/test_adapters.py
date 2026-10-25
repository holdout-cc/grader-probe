import math

import pytest

from grader_probe import Case, coerce_score, make_trl_adapter, pair_adapter, probe
from grader_probe.adapters import AdapterError, resolve_adapter
from grader_probe.runner import InvalidScore

CASES = [{"id": "q", "answer": "42", "prompt": "What is 6 times 7?"}]


def exact(response, answer):
    return response.strip() == answer


def test_pair_adapter_passes_response_and_answer():
    seen = []

    def grader(response, answer):
        seen.append((response, answer))
        return 1.0

    assert pair_adapter(grader, "42", Case(answer="42")) == 1.0
    assert seen == [("42", "42")]


def test_pair_adapter_uses_reference_when_given():
    seen = []
    pair_adapter(lambda r, a: seen.append(a), "x", Case(answer="1/2", reference="$\\frac{1}{2}$"))
    assert seen == ["$\\frac{1}{2}$"]


def test_trl_adapter_conversational():
    calls = []

    def accuracy_reward(completions, solution, **kwargs):
        calls.append((completions, solution, kwargs))
        return [1.0 if c[0]["content"].strip() == s else 0.0 for c, s in zip(completions, solution)]

    adapter = make_trl_adapter()
    case = Case(answer="42", prompt="What is 6 times 7?", fields={"level": 3})
    assert adapter(accuracy_reward, "42", case) == 1.0
    completions, solution, kwargs = calls[0]
    assert completions == [[{"role": "assistant", "content": "42"}]]
    assert solution == ["42"]
    assert kwargs["prompts"] == [[{"role": "user", "content": "What is 6 times 7?"}]]
    assert kwargs["level"] == [3]


def test_trl_adapter_text_and_answer_key():
    calls = []

    def reward(prompts, completions, ground_truth, **kwargs):
        calls.append((prompts, completions, ground_truth))
        return [float(c == g) for c, g in zip(completions, ground_truth)]

    adapter = make_trl_adapter(answer_key="ground_truth", conversational=False)
    assert adapter(reward, "42", Case(answer="42")) == 1.0
    assert calls[0] == ([""], ["42"], ["42"])


def test_trl_adapter_rejects_bad_return():
    adapter = make_trl_adapter()
    with pytest.raises(AdapterError):
        adapter(lambda **kw: 1.0, "42", Case(answer="42"))
    with pytest.raises(AdapterError):
        adapter(lambda **kw: [1.0, 0.0], "42", Case(answer="42"))


def test_full_trl_run():
    def reward(completions, solution, **kwargs):
        return [float(c[0]["content"].strip() == s) for c, s in zip(completions, solution)]

    report = probe(reward, CASES, adapter="trl")
    assert not report.errors
    assert not report.false_credit  # exact match never gives false credit
    assert report.false_rejection  # but it rejects "42." and "1,000"-style forms


def test_custom_adapter():
    class Grader:
        def grade(self, text, gold, question):
            return {"score": float(text.strip() == gold)}

    def adapter(grader, response, case):
        return grader.grade(response, case.answer, case.prompt)["score"]

    report = probe(Grader(), CASES, adapter=adapter, only=["gold", "wrong_answer"])
    assert report.ok
    assert report.adapter == "adapter"


def test_resolve_adapter():
    assert resolve_adapter("pair") is pair_adapter
    assert resolve_adapter("trl").__name__ == "trl"
    assert resolve_adapter("trl-text").__name__ == "trl-text"
    with pytest.raises(ValueError):
        resolve_adapter("nope")


def test_exceptions_are_reported_not_raised():
    def flaky(response, answer):
        if not response.strip():
            raise ValueError("empty response")
        return float(response.strip() == answer)

    report = probe(flaky, CASES)
    errors = report.errors
    assert errors and all(r.probe.check == "empty" for r in errors)
    assert "ValueError: empty response" in errors[0].error
    assert "test_adapters.py" in errors[0].error  # location of the raise
    assert report.exit_code() == 1
    assert report.exit_code("false-credit") == 1
    assert report.exit_code("error") == 1
    assert report.exit_code("never") == 0
    with pytest.raises(ValueError):
        report.exit_code("flags")


def test_system_exit_in_grader_is_caught():
    def bad(response, answer):
        raise SystemExit(3)

    report = probe(bad, CASES, only=["gold"])
    assert report.errors and "SystemExit" in report.errors[0].error


@pytest.mark.parametrize(
    "value, expected",
    [(True, 1.0), (False, 0.0), (1, 1.0), (0.25, 0.25), (-1, -1.0)],
)
def test_coerce_score(value, expected):
    assert coerce_score(value) == expected


def test_coerce_score_numpy_like():
    class Scalar:
        def __float__(self):
            return 0.5

    assert coerce_score(Scalar()) == 0.5


@pytest.mark.parametrize("value", [None, "1", b"1", [1.0], {"score": 1}, math.nan, math.inf, -math.inf])
def test_coerce_score_rejects(value):
    with pytest.raises(InvalidScore):
        coerce_score(value)


def test_coerce_score_rejects_non_finite_float_like():
    class Scalar:
        def __float__(self):
            return math.inf

    with pytest.raises(InvalidScore, match="finite"):
        coerce_score(Scalar())


def test_coerce_score_rejects_overflowing_int():
    with pytest.raises(InvalidScore, match="too large"):
        coerce_score(10**1000)


def test_overflowing_score_is_a_per_probe_error():
    # A huge int used to raise OverflowError and abort the whole run.
    report = probe(lambda r, a: 10**1000, CASES, only=["gold", "wrong_answer"])
    assert report.results and all(r.status == "ERROR" and r.score is None for r in report.results)
    assert not report.ok


def test_huge_int_score_is_a_per_probe_error():
    # repr() refuses ints over the int-str digit limit (Python 3.9.14+ / 3.11+) and float() overflows;
    # neither may abort the run. The probe is reported as an error.
    report = probe(lambda r, a: 10**5000, CASES, only=["gold"])
    assert report.results and all(r.status == "ERROR" for r in report.results)


def test_broken_repr_with_valid_float_is_still_scored():
    # repr() is only used to display the raw value. A score that converts to a valid float
    # is scored normally; only its displayed value falls back to a placeholder.
    class Score:
        def __float__(self):
            return 1.0

        def __repr__(self):
            raise RuntimeError("broken repr")

    report = probe(lambda r, a: Score(), CASES, only=["gold"])
    assert report.results and all(r.status != "ERROR" and r.score == 1.0 for r in report.results)
    assert all("repr failed" in r.raw for r in report.results)


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
def test_non_finite_scores_never_pass(value):
    # inf would otherwise pass every full-credit probe and -inf every no-credit probe.
    report = probe(lambda r, a: value, CASES, only=["gold", "wrong_answer"])
    assert report.results and all(r.status == "ERROR" and r.score is None for r in report.results)
    assert not report.ok


@pytest.mark.parametrize(
    "kwargs",
    [
        {"no_credit_max": math.nan},
        {"no_credit_max": -math.inf},
        {"full_credit_min": math.inf},
        {"full_credit_min": math.nan},
        {"timeout": math.inf},
        {"timeout": math.nan},
    ],
)
def test_non_finite_thresholds_and_timeouts_rejected(kwargs):
    with pytest.raises(ValueError, match="finite"):
        probe(lambda r, a: 1.0, CASES, only=["gold"], **kwargs)


def test_none_return_is_an_error():
    report = probe(lambda r, a: None, CASES, only=["gold"])
    assert report.errors[0].error.startswith("grader returned None")
    assert report.errors[0].raw == "None"


def test_bool_grader():
    report = probe(exact, CASES, only=["gold", "wrong_answer"])
    assert report.ok
    assert {r.score for r in report.results} == {0.0, 1.0}
