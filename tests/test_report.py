import json
import re
from pathlib import Path

from grader_probe import all_checks, probe
from grader_probe.report import preview

from conftest import CASES, example

ROOT = Path(__file__).resolve().parent.parent


def test_text_report_layout():
    report = probe(example("first_match_regex"), CASES, formats="boxed")
    text = report.to_text()
    assert "candidate_list  (expect no credit)" in text
    assert re.search(r"case\s+format\s+variant\s+response\s+score\s+expected\s+result", text)
    assert "Summary by check" in text
    assert "False credit (wrong answers rewarded): " in text
    assert "False rejection (correct answers penalised): " in text
    flags_only = report.to_text(show="flags")
    assert "PASS" not in flags_only.split("Summary by check")[0]
    assert len(flags_only) < len(text)


def test_error_rows_show_the_error():
    def broken(response, answer):
        return 1 / 0

    text = probe(broken, CASES, only=["gold"]).to_text()
    assert "ERROR" in text and "error: ZeroDivisionError: division by zero" in text
    assert "Errors (grader raised or returned a non-number): 7 in gold" in text


def test_json_round_trip():
    report = probe(example("naive_substring"), CASES)
    data = json.loads(json.dumps(report.to_dict()))
    s = data["summary"]
    assert s["false_credit"] == len(report.false_credit) > 0
    assert s["false_rejection"] == len(report.false_rejection) > 0
    assert s["passed"] + s["false_credit"] + s["false_rejection"] + s["errors"] == s["probes"]
    assert {c["check"] for c in data["checks"]} == {c.name for c in report.checks}
    row = data["results"][0]
    assert set(row) >= {"case", "check", "expect", "variant", "format", "response", "score", "status"}


def test_preview():
    assert preview("a\nb") == "'a\\nb'"
    assert preview("\\boxed{1}") == "'\\boxed{1}'"
    long = preview("x" * 5000)
    assert long.endswith("(5,000 chars)") and len(long) <= 44


def test_every_builtin_check_is_documented():
    docs = (ROOT / "docs" / "checks.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for check in all_checks():
        if check.builtin:
            assert f"### `{check.name}`" in docs, check.name
            assert f"`{check.name}`" in readme, check.name


def test_gold_not_credited_note():
    report = probe(lambda r, a: 0.0, CASES, only=["gold", "wrong_answer"])
    assert report.gold_not_credited() == ["arith", "thousand", "half", "fraction", "capital", "choice", "sqrt"]
    assert "Note: the gold answer itself did not get full credit" in report.to_text()
    assert report.to_dict()["summary"]["gold_not_credited"][0] == "arith"
    clean = probe(example("strict"), CASES, formats="boxed", only=["gold"])
    assert clean.gold_not_credited() == [] and "Note:" not in clean.to_text()
