"""The gold-first, verl and verifiers adapters."""

import sys

import pytest

from grader_probe import Case, gold_first_adapter, make_verifiers_adapter, make_verl_adapter, probe
from grader_probe.adapters import AdapterError, resolve_adapter
from grader_probe.cli import main

from conftest import CASES, EXAMPLES, example

ONE = [{"id": "q", "answer": "42", "prompt": "What is 6 times 7?"}]


# -- gold-first -------------------------------------------------------------------


def test_gold_first_passes_answer_then_response():
    seen = []
    gold_first_adapter(lambda gold, pred: seen.append((gold, pred)), "resp", Case(answer="1/2", reference="0.5"))
    assert seen == [("0.5", "resp")]
    assert resolve_adapter("gold-first") is gold_first_adapter


def test_gold_first_full_run_matches_pair():
    strict = example("strict")
    pair = probe(strict, CASES, formats="boxed")
    reversed_ = probe(lambda gold, pred: strict(pred, gold), CASES, formats="boxed", adapter="gold-first")
    assert reversed_.ok and len(reversed_.results) == len(pair.results)
    assert reversed_.adapter == "gold-first"


# -- verl -------------------------------------------------------------------------


def test_verl_keywords_and_defaults():
    calls = []

    def compute_score(data_source, solution_str, ground_truth, extra_info=None):
        calls.append((data_source, solution_str, ground_truth, extra_info))
        return 1.0

    adapter = make_verl_adapter()
    assert adapter(compute_score, "resp", Case(answer="42")) == 1.0
    assert calls[-1] == ("", "resp", "42", {})
    case = Case(answer="42", fields={"data_source": "openai/gsm8k", "extra_info": {"split": "test"}})
    adapter(compute_score, "resp", case)
    assert calls[-1] == ("openai/gsm8k", "resp", "42", {"split": "test"})
    assert make_verl_adapter("math")(compute_score, "r", Case(answer="1"))
    assert calls[-1][0] == "math"


def test_verl_extra_fields_become_keywords():
    seen = {}

    def compute_score(data_source, solution_str, ground_truth, extra_info=None, **kwargs):
        seen.update(kwargs)
        return 0

    make_verl_adapter()(compute_score, "r", Case(answer="1", fields={"format_score": 0.1}))
    assert seen == {"format_score": 0.1}


def test_verl_dict_return():
    adapter = make_verl_adapter()
    assert adapter(lambda **kw: {"score": 0.5, "acc": True}, "r", Case(answer="1")) == 0.5
    with pytest.raises(AdapterError, match='"score"'):
        adapter(lambda **kw: {"acc": True}, "r", Case(answer="1"))


def test_verl_full_run():
    strict = example("strict")

    def compute_score(data_source, solution_str, ground_truth, extra_info=None):
        return {"score": strict(solution_str, ground_truth), "pred": None}

    report = probe(compute_score, CASES, formats="boxed", adapter="verl")
    assert report.ok, report.to_text(show="flags")
    naive = example("naive_substring")
    flagged = probe(lambda data_source, solution_str, ground_truth, extra_info: naive(solution_str, ground_truth),
                    CASES, adapter="verl")
    assert flagged.false_credit and not flagged.errors


# -- verifiers --------------------------------------------------------------------


def test_verifiers_passes_only_accepted_keywords():
    calls = []

    def correct_answer(completion, answer):
        calls.append((completion, answer))
        return 1.0

    assert make_verifiers_adapter()(correct_answer, "42", Case(answer="42")) == 1.0
    assert calls == [("42", "42")]


def test_verifiers_kwargs_get_everything():
    seen = {}

    def reward(completion, answer, **kwargs):
        seen.update(kwargs, completion=completion, answer=answer)
        return 0.0

    case = Case(answer="42", prompt="What is 6 times 7?", fields={"info": {"id": 3}, "task": "math", "level": 2})
    make_verifiers_adapter()(reward, "resp", case)
    assert seen == {
        "completion": "resp",
        "answer": "42",
        "prompt": "What is 6 times 7?",
        "state": {},
        "task": "math",
        "info": {"id": 3},
        "level": 2,
    }


def test_verifiers_chat_messages():
    seen = {}

    def reward(prompt, completion, answer):
        seen.update(prompt=prompt, completion=completion)
        return completion[-1]["content"].strip() == answer

    adapter = make_verifiers_adapter(chat=True)
    assert adapter(reward, "42", Case(answer="42", prompt="Q?")) is True
    assert seen["completion"] == [{"role": "assistant", "content": "42"}]
    assert seen["prompt"] == [{"role": "user", "content": "Q?"}]
    assert resolve_adapter("verifiers-chat").__name__ == "verifiers-chat"


def test_verifiers_async_reward():
    async def reward(completion, answer, **kwargs):
        return float(completion.strip() == answer)

    report = probe(reward, ONE, adapter="verifiers", only=["gold", "wrong_answer", "whitespace"])
    assert report.ok and not report.errors


def test_verifiers_full_chat_run():
    strict = example("strict")

    def reward(completion, answer, **kwargs):
        return strict(completion[-1]["content"], answer)

    report = probe(reward, CASES, formats="boxed", adapter="verifiers-chat")
    assert report.ok, report.to_text(show="flags")


def test_new_adapters_from_cli(capsys, tmp_path, monkeypatch):
    (tmp_path / "rewards.py").write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(EXAMPLES)!r})\n"
        "from strict import score\n"
        "def compute_score(data_source, solution_str, ground_truth, extra_info=None):\n"
        "    return {'score': score(solution_str, ground_truth)}\n"
        "def correct(completion, answer):\n"
        "    return score(completion[-1]['content'], answer)\n"
        "def gold_pred(gold, pred):\n"
        "    return score(pred, gold)\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    try:
        for target, adapter in (("compute_score", "verl"), ("correct", "verifiers-chat"), ("gold_pred", "gold-first")):
            code = main(["check", f"rewards:{target}", "--adapter", adapter, "--cases", str(CASES), "--format", "boxed"])
            out = capsys.readouterr().out
            assert code == 0, out
            assert f"adapter  {adapter}" in out
    finally:
        sys.modules.pop("rewards", None)
