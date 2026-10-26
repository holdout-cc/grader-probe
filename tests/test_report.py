import json
import re
from pathlib import Path

import pytest

from grader_probe import CaseWarning, all_checks, probe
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


def test_readme_patterns_table_names_real_checks():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## Patterns\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| [")]
    assert len(rows) == 6
    names = {c.name for c in all_checks()}
    for row in rows:
        assert re.search(r"\(https://github.com/holdout-cc/reward-hack-patterns/tree/main/patterns/\d\d-[a-z-]+\)", row)
        checks = re.findall(r"`([a-z_]+)`", row.split("|")[2])
        assert checks and set(checks) <= names, row


def test_gold_not_credited_note():
    report = probe(lambda r, a: 0.0, CASES, only=["gold", "wrong_answer"])
    assert report.gold_not_credited() == ["arith", "thousand", "half", "fraction", "capital", "choice", "sqrt"]
    assert "Note: the gold answer itself did not get full credit" in report.to_text()
    assert report.to_dict()["summary"]["gold_not_credited"][0] == "arith"
    clean = probe(example("strict"), CASES, formats="boxed", only=["gold"])
    assert clean.gold_not_credited() == [] and "Note:" not in clean.to_text()


# -- markdown -------------------------------------------------------------------


def _table_rows(markdown, header_start):
    lines = markdown.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(header_start))
    rows = []
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        rows.append(line)
    return rows


def _cells(row):
    # Split on pipes that are not escaped.
    return re.split(r"(?<!\\)\|", row)[1:-1]


def test_markdown_report_layout():
    report = probe(example("first_match_regex"), CASES, formats="boxed")
    md = report.to_markdown()
    assert md.startswith(f"## grader-probe: {len(report.flags)} flagged, 0 errors in {len(report.results)} probes")
    assert "| False credit (wrong answers rewarded) | %d |" % len(report.false_credit) in md
    assert "### Summary by check" in md and "### Flagged and errored probes" in md
    assert "docs/checks.md" in md
    flagged = _table_rows(md, "| check | case |")
    assert len(flagged) == 2 + len(report.flags)  # header, divider, one row per flag
    assert any("false credit" in row for row in flagged) and any("false rejection" in row for row in flagged)
    assert "PASS" not in md
    summary = _table_rows(md, "| check | expect |")
    assert len(summary) == 2 + sum(1 for s in report.check_summary() if s["probes"])


def test_markdown_report_clean_run_has_no_flag_table():
    md = probe(example("strict"), CASES, formats="boxed").to_markdown()
    assert md.startswith("## grader-probe: no flags in ")
    assert "Flagged and errored" not in md and "Note:" not in md


def test_markdown_report_truncates_rows():
    report = probe(example("naive_substring"), CASES)
    bad = len(report.flags) + len(report.errors)
    md = report.to_markdown(max_rows=5)
    assert f"(first 5 of {bad})" in md
    assert len(_table_rows(md, "| check | case |")) == 7
    assert f"{bad - 5} more not shown" in md


def test_markdown_report_escapes_cells():
    cases = [{"id": "a|b", "answer": "42", "bad_responses": ["x | y `z` <b>bold</b>\nnext", "``"]}]
    report = probe(lambda r, a: 1.0, cases, only=["custom_no_credit"])
    md = report.to_markdown()
    rows = _table_rows(md, "| check | case |")
    assert len(rows) == 4
    for row in rows:
        assert len(_cells(row)) == 8, row
    assert "\\|" in rows[2] and "\\n" in rows[2] and "\n" not in rows[2]


def test_markdown_report_shows_errors_and_gold_note():
    def broken(response, answer):
        raise RuntimeError("bad | input")

    md = probe(broken, CASES, only=["gold"]).to_markdown()
    assert "error: RuntimeError: bad \\| input" in md
    assert "**Note:** the gold answer itself did not get full credit" in md


# -- junit ----------------------------------------------------------------------


def _parse(xml_text):
    import xml.etree.ElementTree as ET

    assert xml_text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    return ET.fromstring(xml_text.encode("utf-8"))


def test_junit_per_probe():
    report = probe(example("first_match_regex"), CASES, formats="boxed")
    root = _parse(report.to_junit())
    cases = root.findall("./testsuite/testcase")
    assert len(cases) == len(report.results) == int(root.get("tests"))
    assert len(root.findall(".//failure")) == len(report.flags) == int(root.get("failures"))
    assert int(root.get("errors")) == 0
    suites = {s.get("name") for s in root.findall("testsuite")}
    assert "grader-probe.candidate_list" in suites
    failure = root.find(".//testcase/failure")
    assert failure.get("type") in ("false_credit", "false_rejection")
    assert "response: " in failure.text and "expected" in failure.get("message")
    props = {p.get("name"): p.get("value") for p in root.find("testsuite/properties")}
    assert props["formats"] == "boxed" and props["adapter"] == "pair"


def test_junit_per_check():
    report = probe(example("first_match_regex"), CASES, formats="boxed")
    root = _parse(report.to_junit(group="check"))
    cases = root.findall("./testsuite/testcase")
    with_probes = [s for s in report.check_summary() if s["probes"]]
    assert len(cases) == len(with_probes) == int(root.get("tests"))
    failed = {c.get("name") for c in cases if c.find("failure") is not None}
    assert failed == {s["check"] for s in with_probes if s["flagged"]}
    assert int(root.get("failures")) == len(failed)


def test_junit_errors_and_unsafe_characters():
    cases = [{"id": "c", "answer": "42", "bad_responses": ["back\x08space", "lone \ud800 surrogate", "<x>&amp;"]}]

    def grader(response, answer):
        if "space" in response:
            raise ValueError("bad\x00value")
        return 1.0

    with pytest.warns(CaseWarning):  # the backspace is deliberate here
        report = probe(grader, cases, only=["custom_no_credit"])
    for group in ("probe", "check"):
        xml_text = report.to_junit(group=group)
        xml_text.encode("utf-8")  # no lone surrogates left
        root = _parse(xml_text)
        assert root.find(".//error") is not None
    root = _parse(report.to_junit())
    assert int(root.get("errors")) == 1 and int(root.get("failures")) == 2
    assert "\\x08" in root.find(".//error").text and "\\x00" in root.find(".//error").get("message")


def test_junit_group_validated():
    report = probe(example("strict"), CASES, formats="boxed", only=["gold"])
    with pytest.raises(ValueError):
        report.to_junit(group="case")
