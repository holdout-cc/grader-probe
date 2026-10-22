import json

import pytest

from grader_probe import Case, CaseError, load_cases, probe
from grader_probe.cases import normalise_cases


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_load_jsonl_with_comments_and_blank_lines(tmp_path):
    p = write(
        tmp_path,
        "c.jsonl",
        '# a comment\n{"answer": "42"}\n\n// another\n{"id": "named", "answer": 7, "prompt": "p"}\n',
    )
    cases = load_cases(p)
    assert [c.id for c in cases] == ["case-1", "named"]
    assert cases[1].answer == "7" and cases[1].grader_answer == "7"


def test_load_json_list(tmp_path):
    p = write(tmp_path, "c.json", json.dumps([{"answer": "1"}, {"answer": "2"}]))
    assert len(load_cases(p)) == 2


@pytest.mark.parametrize(
    "line, message",
    [
        ("{bad json", "line 1: invalid JSON"),
        ('{"prompt": "x"}', 'no "answer"'),
        ('{"answer": ""}', "empty"),
        ('{"answer": true}', "string or number"),
        ('{"answer": "1", "correct_responce": "x"}', "unknown key(s) correct_responce"),
        ('{"answer": "1", "wrong_answers": "2"}', "list of strings"),
        ('{"answer": "1", "kind": "number"}', '"kind" must be one of'),
        ('{"answer": "Paris", "kind": "integer"}', "does not look like kind"),
        ('{"answer": "1", "fields": []}', '"fields" must be an object'),
        ('{"answer": "1", "case_sensitive": "yes"}', "true or false"),
    ],
)
def test_validation_errors(tmp_path, line, message):
    p = write(tmp_path, "c.jsonl", line + "\n")
    with pytest.raises(CaseError) as info:
        load_cases(p)
    assert message in str(info.value)
    assert "line 1" in str(info.value)


def test_duplicate_ids_and_empty_files(tmp_path):
    with pytest.raises(CaseError, match="duplicate"):
        normalise_cases([{"id": "a", "answer": "1"}, {"id": "a", "answer": "2"}])
    with pytest.raises(CaseError, match="no cases"):
        load_cases(write(tmp_path, "c.jsonl", "\n# nothing\n"))
    with pytest.raises(CaseError, match="cannot read"):
        load_cases(tmp_path / "missing.jsonl")


def test_case_objects_and_dicts_mix():
    cases = normalise_cases([Case(answer="1"), {"answer": "2"}])
    assert [c.id for c in cases] == ["case-1", "case-2"]


def test_probe_accepts_list_of_dicts():
    report = probe(lambda r, a: float(r.strip() == a), [{"answer": "5"}], only=["gold"])
    assert report.ok and report.cases_source == "1 cases"


def test_integer_ids_are_accepted():
    cases = normalise_cases([{"id": 7, "answer": "1"}])
    assert cases[0].id == "7"
