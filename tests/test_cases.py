import json

import pytest

from grader_probe import Case, CaseError, CaseWarning, load_cases, probe
from grader_probe.cases import control_character_warnings, normalise_cases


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


def test_unescaped_backslash_warns_with_case_field_and_character(tmp_path):
    # In JSON, "\boxed" is a backspace followed by "oxed" and "\frac" starts with a form feed.
    p = write(
        tmp_path,
        "c.jsonl",
        '# comment\n'
        '{"id": "ok", "answer": "1", "correct_response": "\\\\boxed{1}"}\n'
        '{"id": "arith", "answer": "42", "correct_response": "So \\boxed{42}.", "wrong_answers": ["\\frac{1}{2}"]}\n',
    )
    with pytest.warns(CaseWarning) as record:
        cases = load_cases(p)
    assert cases[1].correct_response == "So \boxed{42}."
    messages = [str(w.message) for w in record if issubclass(w.category, CaseWarning)]
    assert len(messages) == 2
    first, second = messages
    assert "case 2 (line 3), id 'arith'" in first
    assert 'field "correct_response"' in first
    assert "U+0008 (backspace)" in first and "'oxed{42}.'" in first
    assert "did you mean \\\\boxed? Escape the backslash" in first
    assert 'field "wrong_answers[0]"' in second
    assert "U+000C (form feed)" in second and "did you mean \\\\frac?" in second


def test_control_characters_in_nested_fields_and_python_dicts():
    with pytest.warns(CaseWarning) as record:
        normalise_cases([{"answer": "1"}, {"answer": "2", "fields": {"meta": {"tags": ["x\x07"]}}}])
    (message,) = [str(w.message) for w in record]
    assert message.startswith("cases, case 2, id 'case-2':")
    assert 'field "fields.meta.tags[0]"' in message
    assert "U+0007 (bell) at the end" in message
    assert "did you mean" not in message  # no letters follow, so no guess
    assert "at the end. Escape the backslash" in message


def test_newline_tab_and_carriage_return_do_not_warn(tmp_path, recwarn):
    p = write(
        tmp_path,
        "c.jsonl",
        '{"answer": "42", "prompt": "line one\\nline two\\ttabbed\\r\\n", "correct_response": "\\\\boxed{42}"}\n',
    )
    load_cases(p)
    assert not [w for w in recwarn if issubclass(w.category, CaseWarning)]


def test_one_warning_per_field():
    case = Case(answer="1", prompt="\x01\x02\x03")
    messages = control_character_warnings(case)
    assert len(messages) == 1 and "U+0001" in messages[0]


@pytest.mark.parametrize("name, text", [
    ("c.jsonl", '{"id": "a", "answer": "42"}\n'),
    ("c.json", json.dumps([{"id": "a", "answer": "42"}])),
])
def test_cases_file_with_utf8_bom_loads(tmp_path, name, text):
    # Editors on Windows often save UTF-8 with a byte-order mark.
    p = tmp_path / name
    p.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    cases = load_cases(p)
    assert [c.id for c in cases] == ["a"] and cases[0].answer == "42"
