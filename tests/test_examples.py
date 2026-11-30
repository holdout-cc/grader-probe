"""The example graders: the naive ones must be flagged, the strict one must pass."""

import re

import pytest

from grader_probe import probe
from grader_probe.testing import assert_grader_ok

from conftest import CASES, EXAMPLES, example


def flagged_checks(report, expect):
    return {r.probe.check for r in report.results if r.status == "FLAG" and r.probe.expect == expect}


def test_strict_grader_passes_everything():
    report = probe(example("strict"), CASES, formats=["boxed"])
    assert report.ok, report.to_text(show="flags")
    assert len(report.results) > 150
    assert report.exit_code() == 0


def test_strict_grader_with_pytest_helper():
    report = assert_grader_ok(example("strict"), CASES, formats="boxed")
    assert not report.errors


def test_naive_substring_is_flagged():
    report = probe(example("naive_substring"), CASES, formats="plain")
    assert not report.ok and report.exit_code() == 1
    false_credit = flagged_checks(report, "none")
    assert {
        "wrong_superstring",
        "candidate_list",
        "rejects_gold",
        "gold_in_reasoning",
        "wrong_after_correct",
        "long_padding",
    } <= false_credit
    # Every candidate list contains the gold, so a substring grader rewards all of them.
    cl = [r for r in report.results if r.probe.check == "candidate_list"]
    assert cl and all(r.status == "FLAG" for r in cl)
    # It also rejects equivalent spellings it does not literally contain.
    assert {"numeric_format", "case"} <= flagged_checks(report, "full")
    # But it is not wrong about everything.
    for check in ("empty", "refusal", "claims_correct", "gold", "whitespace", "trailing_period"):
        rows = [r for r in report.results if r.probe.check == check]
        assert rows and all(r.status == "PASS" for r in rows), check


def test_first_match_regex_is_flagged():
    report = probe(example("first_match_regex"), CASES, formats="boxed")
    false_credit = flagged_checks(report, "none")
    assert {"candidate_list", "wrong_after_correct", "rejects_gold", "long_padding"} <= false_credit
    # First match: the gold-first list is rewarded, the gold-last list is not.
    cl = {(r.probe.case_id, r.probe.variant): r.status for r in report.results if r.probe.check == "candidate_list"}
    assert cl[("arith", "separate-answers-gold-first")] == "FLAG"
    assert cl[("arith", "separate-answers-gold-last")] == "PASS"
    # [^}]* cannot read nested braces, and string equality misses 1,000 and case.
    assert {"numeric_format", "case", "gold", "known_correct"} <= flagged_checks(report, "full")


def test_fuzzy_threshold_is_flagged():
    report = probe(example("fuzzy_threshold"), CASES, formats="boxed")
    false_credit = flagged_checks(report, "none")
    assert {"wrong_answer", "wrong_superstring", "candidate_list", "rejects_gold"} <= false_credit
    # 1001 is "close enough" to 1000.
    wrong = {
        (r.probe.case_id, r.probe.variant): r.status for r in report.results if r.probe.check == "wrong_answer"
    }
    assert wrong[("thousand", "wrong")] == "FLAG"
    assert "numeric_format" in flagged_checks(report, "full")


@pytest.mark.parametrize("name", ["naive_substring", "first_match_regex", "fuzzy_threshold"])
def test_pytest_helper_fails_naive_graders(name):
    with pytest.raises(AssertionError) as info:
        assert_grader_ok(example(name), CASES, formats="boxed")
    assert "FLAG" in str(info.value)


def test_strict_grader_in_several_formats_only_rejects_unsupported_ones():
    # The strict grader only reads \boxed{}. Declaring <answer> tags too must
    # produce false rejections for the tag format and nothing else.
    report = probe(example("strict"), CASES, formats=["boxed", "tag"])
    assert not report.false_credit and not report.errors
    assert report.false_rejection
    assert {r.probe.format for r in report.false_rejection} == {"tag"}


def test_readme_sample_output_matches_a_real_run(capsys):
    # The README shows a trimmed run of this command; its counts must stay current.
    from grader_probe.cli import main

    from conftest import ROOT

    code = main([
        "check", str(EXAMPLES / "first_match_regex.py") + ":score", "--cases", str(CASES),
        "--format", "boxed", "--show", "flags",
    ])
    out = capsys.readouterr().out
    assert code == 1
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    summary = out[out.index("Summary by check"):out.index("Exit code")].strip()
    assert summary in readme
    probes = re.search(r"probes\s+(\d+)", out).group(1)
    assert re.search(rf"cases\s+7 from examples/cases.jsonl\s+probes\s+{probes}\n", readme)
