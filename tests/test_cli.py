import json
import subprocess
import sys

import pytest

from grader_probe import __version__, unregister_check
from grader_probe.cli import main

from conftest import CASES, EXAMPLES, ROOT


def run(capsys, *args):
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_check_strict_exits_zero(capsys, tmp_path):
    report = tmp_path / "r.json"
    code, out, _ = run(
        capsys, "check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES),
        "--format", "boxed", "--json", str(report),
    )
    assert code == 0
    assert "Result: no flags" in out and "Exit code: 0" in out
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["summary"]["ok"] is True and data["exit_code"] == 0
    assert data["summary"]["probes"] == len(data["results"]) > 100
    long = [r for r in data["results"] if r["check"] == "long_padding"]
    assert long[0]["response_chars"] > 30_000 and long[0]["response"].endswith("[truncated]")


def test_check_naive_exits_one(capsys):
    code, out, _ = run(capsys, "check", f"{EXAMPLES / 'naive_substring.py'}:score", "--cases", str(CASES), "--show", "flags")
    assert code == 1
    assert "FLAG" in out and "PASS" not in out.split("Summary by check")[0]
    assert "False credit (wrong answers rewarded):" in out


def test_fail_on_options(capsys):
    target = f"{EXAMPLES / 'first_match_regex.py'}:score"
    # Only false rejection: the gold-format checks alone.
    args = ["check", target, "--cases", str(CASES), "--format", "boxed", "--only", "numeric_format,case"]
    assert run(capsys, *args)[0] == 1
    assert run(capsys, *args, "--fail-on", "false-credit")[0] == 0
    assert run(capsys, *args, "--fail-on", "error")[0] == 0
    assert run(capsys, *args, "--fail-on", "never")[0] == 0
    # False credit fails false-credit but not error.
    naive = ["check", f"{EXAMPLES / 'naive_substring.py'}:score", "--cases", str(CASES)]
    assert run(capsys, *naive, "--fail-on", "false-credit")[0] == 1
    assert run(capsys, *naive, "--fail-on", "error")[0] == 0


def test_module_target_from_cwd(capsys, monkeypatch):
    monkeypatch.chdir(EXAMPLES)
    code, out, _ = run(capsys, "check", "strict:score", "--cases", "cases.jsonl", "--format", "boxed", "--only", "gold")
    assert code == 0 and "grader   strict:score" in out


def test_custom_adapter_and_plugin(capsys, tmp_path, monkeypatch):
    (tmp_path / "mygrader.py").write_text(
        "class Grader:\n"
        "    def check(self, text, gold):\n"
        "        return {'reward': float(text.strip() == '\\\\boxed{' + gold + '}')}\n"
        "GRADER = Grader()\n"
        "def adapter(grader, response, case):\n"
        "    return grader(response, case.answer)['reward']\n",
        encoding="utf-8",
    )
    (tmp_path / "myplugin.py").write_text(
        "from grader_probe import register_check\n"
        "@register_check('plugin_double', expect='none', summary='Two boxed answers.')\n"
        "def gen(ctx):\n"
        "    yield 'double', ctx.final(ctx.gold) + ctx.final(ctx.wrong[0])\n",
        encoding="utf-8",
    )
    (tmp_path / "c.jsonl").write_text('{"answer": "42"}\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    try:
        code, out, _ = run(
            capsys, "check", "mygrader:GRADER.check", "--adapter", "mygrader:adapter",
            "--plugin", "myplugin", "--cases", "c.jsonl", "--format", "boxed",
            "--only", "gold,plugin_double",
        )
        assert code == 0, out
        assert "plugin_double" in out and "adapter  mygrader:adapter" in out
        code, out, _ = run(capsys, "list-checks", "--plugin", "myplugin")
        assert "plugin_double" in out
    finally:
        unregister_check("plugin_double")
        for name in ("mygrader", "myplugin"):
            sys.modules.pop(name, None)


@pytest.mark.parametrize(
    "args, message",
    [
        (["check", "nomodule_xyz:score", "--cases", str(CASES)], "importing nomodule_xyz failed"),
        (["check", f"{EXAMPLES / 'strict.py'}:nope", "--cases", str(CASES)], "has no attribute"),
        (["check", "justaname", "--cases", str(CASES)], "expected MODULE:NAME"),
        (["check", f"{EXAMPLES / 'strict.py'}:score", "--cases", "missing.jsonl"], "cannot read"),
        (["check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES), "--only", "nope"], "unknown check"),
        (["check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES), "--format", "latex"], "unknown format"),
        (["check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES), "--adapter", "weird"], "unknown adapter"),
        (["check", f"{EXAMPLES / 'strict.py'}:BOXED_X", "--cases", str(CASES)], "has no attribute"),
        (["check", f"{EXAMPLES / 'strict.py'}:WORDS", "--cases", str(CASES)], "not callable"),
    ],
)
def test_usage_errors_exit_two(capsys, args, message):
    code, out, err = run(capsys, *args)
    assert code == 2
    assert message in err


def test_list_checks(capsys):
    code, out, _ = run(capsys, "list-checks")
    assert code == 0
    assert "Should get NO credit" in out and "candidate_list" in out and "numeric_format" in out


def test_python_dash_m_entry_point():
    proc = subprocess.run(
        [sys.executable, "-m", "grader_probe", "--version"],
        capture_output=True, text=True, cwd=ROOT, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert proc.returncode == 0 and f"grader-probe {__version__}" in proc.stdout


def test_control_character_warning_goes_to_stderr(capsys, tmp_path):
    cases = tmp_path / "c.jsonl"
    cases.write_text('{"id": "arith", "answer": "42", "correct_response": "\\boxed{42}"}\n', encoding="utf-8")
    code, out, err = run(
        capsys, "check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(cases),
        "--format", "boxed", "--only", "gold",
    )
    assert code == 0 and "Result: no flags" in out
    assert "grader-probe: warning:" in err
    assert "case 1 (line 1), id 'arith'" in err and "did you mean \\\\boxed?" in err
    assert "grader-probe: warning" not in out


def _strict_json(text):
    def reject(constant):
        raise AssertionError(f"non-standard JSON constant {constant}")

    return json.loads(text, parse_constant=reject)


def test_non_finite_scores_are_errors_and_json_stays_standard(capsys, tmp_path):
    (tmp_path / "infgrader.py").write_text(
        "def score(response, answer):\n"
        "    return float('inf') if response.strip() == answer else float('-inf')\n",
        encoding="utf-8",
    )
    report = tmp_path / "r.json"
    code, out, _ = run(
        capsys, "check", f"{tmp_path / 'infgrader.py'}:score", "--cases", str(CASES),
        "--only", "gold,wrong_answer", "--json", str(report),
    )
    assert code == 1 and "PASS" not in out.split("Summary by check")[0]
    data = _strict_json(report.read_text(encoding="utf-8"))
    assert data["summary"]["ok"] is False
    assert data["results"] and all(r["status"] == "ERROR" and r["score"] is None for r in data["results"])
    assert all("finite" in r["error"] for r in data["results"])


@pytest.mark.parametrize(
    "flag, value",
    [("--no-credit-max", "nan"), ("--no-credit-max", "-inf"), ("--full-credit-min", "inf"), ("--timeout", "inf"), ("--timeout", "nan")],
)
def test_non_finite_options_are_usage_errors(capsys, flag, value):
    code, out, err = run(
        capsys, "check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES), "--only", "gold", f"{flag}={value}",
    )
    assert code == 2 and "finite" in err and out == ""


def test_markdown_and_junit_files(capsys, tmp_path):
    md, junit = tmp_path / "r.md", tmp_path / "r.xml"
    code, out, _ = run(
        capsys, "check", f"{EXAMPLES / 'naive_substring.py'}:score", "--cases", str(CASES),
        "--markdown", str(md), "--junit", str(junit), "--junit-group", "check",
    )
    assert code == 1
    assert md.read_text(encoding="utf-8").startswith("## grader-probe: ")
    import xml.etree.ElementTree as ET

    root = ET.parse(str(junit)).getroot()
    assert root.tag == "testsuites" and int(root.get("failures")) > 0


def test_markdown_appends_to_github_step_summary(capsys, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    summary.write_text("# earlier step\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    code, _, _ = run(
        capsys, "check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES), "--format", "boxed",
        "--markdown", str(summary),
    )
    text = summary.read_text(encoding="utf-8")
    assert code == 0 and text.startswith("# earlier step\n## grader-probe: no flags")
    other = tmp_path / "other.md"
    other.write_text("old\n", encoding="utf-8")
    run(capsys, "check", f"{EXAMPLES / 'strict.py'}:score", "--cases", str(CASES), "--format", "boxed", "--markdown", str(other))
    assert not other.read_text(encoding="utf-8").startswith("old")
