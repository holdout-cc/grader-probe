"""The GitHub Action: action.yml and its helper script action/run.py."""

import importlib.util
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from conftest import CASES, EXAMPLES, ROOT

spec = importlib.util.spec_from_file_location("action_run", ROOT / "action" / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

ACTION_YML = (ROOT / "action.yml").read_text(encoding="utf-8")


def _outputs(path):
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if line)


@pytest.fixture
def gh_env(tmp_path, monkeypatch):
    """Environment of a composite action step, with grader_probe importable from src/."""
    summary = tmp_path / "summary.md"
    summary.write_text("", encoding="utf-8")
    output = tmp_path / "output.txt"
    output.write_text("", encoding="utf-8")
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    pythonpath = str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", pythonpath)
    env = {
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_OUTPUT": str(output),
        "RUNNER_TEMP": str(runner_temp),
        "GP_CASES": str(CASES),
        "GP_FORMAT": "",
        "GP_ADAPTER": "pair",
        "GP_SHOW": "flags",
        "GP_FAIL_ON": "flags",
        "GP_ARGS": "",
    }
    return env, summary, output


def test_split_formats():
    assert run.split_formats("boxed") == ["boxed"]
    assert run.split_formats("boxed, tag:answer\nline:Final answer\n") == ["boxed", "tag:answer", "line:Final answer"]
    assert run.split_formats("  ") == []


@pytest.mark.parametrize(
    "value, expected",
    [("flags", "flag"), ("flag", "flag"), ("", "flag"), ("errors", "error"), ("false-credit", "false-credit"), ("never", "never"), ("Never", "never")],
)
def test_fail_on(value, expected):
    assert run.fail_on(value) == expected


def test_fail_on_rejects_unknown():
    with pytest.raises(run.InputError):
        run.fail_on("sometimes")


@pytest.mark.parametrize(
    "version, expected",
    [
        ("", "/action"),
        ("0.2.0", "holdout-grader-probe==0.2.0"),
        ("0.3.0rc1", "holdout-grader-probe==0.3.0rc1"),
        ("v0.2.0", "git+https://github.com/holdout-cc/grader-probe@v0.2.0"),
        ("main", "git+https://github.com/holdout-cc/grader-probe@main"),
        ("f06c4b4", "git+https://github.com/holdout-cc/grader-probe@f06c4b4"),
    ],
)
def test_package_spec(version, expected):
    assert run.package_spec(version, "/action") == expected


def test_package_spec_rejects_odd_refs():
    with pytest.raises(run.InputError):
        run.package_spec("main; rm -rf /", "/action")


def test_install_commands():
    cmds = run.install_commands({"GP_INSTALL": "-e . -r 'req s.txt'", "GP_ACTION_PATH": "/a"}, python="py")
    assert cmds[0] == ["py", "-m", "pip", "install", "--disable-pip-version-check", "-e", ".", "-r", "req s.txt"]
    assert cmds[1][-1] == "/a"
    assert cmds[2] == ["py", "-m", "grader_probe", "--version"]
    assert len(run.install_commands({"GP_ACTION_PATH": "/a"}, python="py")) == 2


def test_check_command(tmp_path):
    env = {
        "GP_GRADER": "m:f", "GP_CASES": "c.jsonl", "GP_FORMAT": "boxed,hash", "GP_ADAPTER": "",
        "GP_SHOW": "", "GP_FAIL_ON": "errors", "GP_ARGS": "--disable long_padding --timeout 30",
    }
    cmd = run.check_command(env, tmp_path, python="py")
    assert cmd[:7] == ["py", "-m", "grader_probe", "check", "m:f", "--cases", "c.jsonl"]
    text = " ".join(cmd)
    assert "--format boxed --format hash --adapter pair --show flags --fail-on error" in text
    assert cmd[-4:] == ["--disable", "long_padding", "--timeout", "30"]
    for missing in ("GP_GRADER", "GP_CASES"):
        with pytest.raises(run.InputError, match="required"):
            run.check_command({**env, missing: " "}, tmp_path)
    with pytest.raises(run.InputError, match="show"):
        run.check_command({**env, "GP_SHOW": "some"}, tmp_path)


def test_strict_grader_passes(gh_env, capfd):
    env, summary, output = gh_env
    env.update(GP_GRADER=f"{EXAMPLES / 'strict.py'}:score", GP_FORMAT="boxed")
    assert run.run_check(env) == 0
    out = capfd.readouterr().out
    assert "Result: no flags" in out and "::notice title=grader-probe::0 false credit" in out
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("## grader-probe: no flags in ")
    assert "With `fail-on: flags`, this step passes." in text
    outs = _outputs(output)
    assert outs["exit-code"] == "0" and outs["flagged"] == "0" and int(outs["probes"]) > 100
    data = json.loads(open(outs["json-report"], encoding="utf-8").read())
    assert data["summary"]["ok"] is True
    assert outs["json-report"].startswith(env["RUNNER_TEMP"])


def test_vulnerable_grader_with_fail_on_never(gh_env, capfd):
    env, summary, output = gh_env
    env.update(GP_GRADER=f"{EXAMPLES / 'naive_substring.py'}:score", GP_FAIL_ON="never")
    assert run.run_check(env) == 0
    assert "::warning title=grader-probe::" in capfd.readouterr().out
    outs = _outputs(output)
    assert outs["exit-code"] == "0"
    assert int(outs["false-credit"]) > 0 and int(outs["flagged"]) == int(outs["false-credit"]) + int(outs["false-rejection"])
    text = summary.read_text(encoding="utf-8")
    assert "False credit (wrong answers rewarded)" in text and "### Flagged and errored probes" in text
    assert "With `fail-on: never`, this step passes." in text
    root = ET.parse(outs["junit-report"]).getroot()
    assert int(root.get("failures")) == int(outs["flagged"])


def test_vulnerable_grader_fails_the_step(gh_env, capfd):
    env, summary, output = gh_env
    env.update(GP_GRADER=f"{EXAMPLES / 'naive_substring.py'}:score")
    assert run.run_check(env) == 1
    assert "::error title=grader-probe::" in capfd.readouterr().out
    assert "this step fails" in summary.read_text(encoding="utf-8")
    assert _outputs(output)["exit-code"] == "1"


def test_summary_is_appended_not_replaced(gh_env, capfd):
    env, summary, _ = gh_env
    summary.write_text("# from an earlier step\n", encoding="utf-8")
    env.update(GP_GRADER=f"{EXAMPLES / 'strict.py'}:score", GP_FORMAT="boxed", GP_ARGS="--only gold")
    assert run.run_check(env) == 0
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("# from an earlier step\n## grader-probe: no flags in 7 probes")


def test_usage_error_is_reported_in_summary(gh_env, capfd):
    env, summary, output = gh_env
    env.update(GP_GRADER="no_such_module_xyz:score")
    assert run.run_check(env) == 2
    err = capfd.readouterr()
    assert "importing no_such_module_xyz failed" in err.err
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("## grader-probe: could not run") and "no_such_module_xyz" in text
    outs = _outputs(output)
    assert set(outs) == set(run.OUTPUTS)
    assert outs["exit-code"] == "2" and outs["json-report"] == "" and outs["probes"] == ""
    assert "Traceback" not in err.err


@pytest.mark.parametrize(
    "inputs, message",
    [
        ({"GP_GRADER": " "}, "the grader input is required"),
        ({"GP_CASES": ""}, "the cases input is required"),
        ({"GP_FAIL_ON": "sometimes"}, "fail-on must be one of"),
        ({"GP_SHOW": "most"}, "show must be all or flags"),
        ({"GP_ARGS": '--only "gold'}, "could not parse the args input (No closing quotation)"),
        ({"GP_ARGS": "--timeout 3 \\"}, "could not parse the args input (No escaped character)"),
    ],
)
def test_bad_input_sets_outputs_and_summary(gh_env, capfd, inputs, message):
    env, summary, output = gh_env
    env.update(GP_GRADER="m:f")
    env.update(inputs)
    assert run.run_check(env) == 2
    out, err = capfd.readouterr()
    assert "::error title=grader-probe::" in out and message in out
    assert "Traceback" not in err
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("## grader-probe: could not run") and message in text
    outs = _outputs(output)
    assert set(outs) == set(run.OUTPUTS)
    assert outs["exit-code"] == "2"
    assert outs["json-report"] == outs["markdown-report"] == outs["junit-report"] == ""
    assert not list((Path(env["RUNNER_TEMP"])).iterdir())  # nothing created


def _assert_could_not_run_outputs(output):
    outs = _outputs(output)
    assert set(outs) == set(run.OUTPUTS)
    assert outs["exit-code"] == "2"
    assert all(outs[name] == "" for name in run.OUTPUTS if name != "exit-code")


def test_bad_install_quoting_is_an_input_error(gh_env, capfd, monkeypatch):
    env, summary, output = gh_env
    env.update(GP_INSTALL="-e '.[test]")
    with pytest.raises(run.InputError, match="install input"):
        run.install_commands(env)
    monkeypatch.setattr(run.subprocess, "call", lambda cmd: pytest.fail("pip must not run"))
    assert run.run_install(env) == 2
    out, err = capfd.readouterr()
    assert "could not parse the install input" in out and "Traceback" not in err
    assert summary.read_text(encoding="utf-8").startswith("## grader-probe: could not run")
    _assert_could_not_run_outputs(output)


def test_failed_pip_install_sets_outputs(gh_env, capfd, monkeypatch):
    env, summary, output = gh_env
    env.update(GP_INSTALL="-r requirements.txt", GP_ACTION_PATH="/action")
    calls = []

    def call(cmd):
        calls.append(cmd)
        return 1

    monkeypatch.setattr(run.subprocess, "call", call)
    assert run.run_install(env) == 2
    assert len(calls) == 1  # stops at the first failure
    out, _ = capfd.readouterr()
    assert "installing failed with exit code 1" in out
    assert "requirements.txt" in summary.read_text(encoding="utf-8")
    _assert_could_not_run_outputs(output)


def test_successful_install_sets_no_outputs(gh_env, monkeypatch):
    env, _, output = gh_env
    monkeypatch.setattr(run.subprocess, "call", lambda cmd: 0)
    assert run.run_install({**env, "GP_ACTION_PATH": "/action"}) == 0
    assert output.read_text(encoding="utf-8") == ""  # the check step sets them


def test_action_exit_code_falls_back_to_install_step():
    assert "      id: install\n" in ACTION_YML
    assert "value: ${{ steps.check.outputs.exit-code || steps.install.outputs.exit-code }}" in ACTION_YML


@pytest.mark.parametrize("step, inputs", [("check", {"GP_ARGS": "--only 'gold"}), ("install", {"GP_INSTALL": '-r "x'})])
def test_script_exits_two_without_traceback(gh_env, step, inputs):
    env, summary, output = gh_env
    env = {**os.environ, **env, "GP_GRADER": "m:f", **inputs}
    proc = subprocess.run(
        [sys.executable, str(ROOT / "action" / "run.py"), step], env=env, capture_output=True, text=True
    )
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr and "could not parse" in proc.stdout
    assert "could not run" in summary.read_text(encoding="utf-8")


def test_main_usage():
    assert run.main(["bogus"]) == 2


# -- action.yml ---------------------------------------------------------------


def _inputs():
    block = ACTION_YML.split("\ninputs:\n", 1)[1].split("\noutputs:\n", 1)[0]
    return re.findall(r"^  ([a-z-]+):$", block, flags=re.M)


def test_action_inputs():
    inputs = _inputs()
    assert inputs == [
        "grader", "cases", "format", "adapter", "show", "fail-on", "args",
        "python-version", "install", "version", "working-directory",
    ]
    runs = ACTION_YML.split("\nruns:\n", 1)[1]
    for name in inputs:
        assert f"inputs.{name}" in runs, name
    # Inputs reach the script through env, never interpolated into the shell script itself.
    for script in re.findall(r"run: \|\n((?:        .*\n)+)", runs):
        assert "${{" not in script
    used = set(re.findall(r"GP_[A-Z_]+", (ROOT / "action" / "run.py").read_text(encoding="utf-8")))
    passed = set(re.findall(r"(GP_[A-Z_]+):", runs))
    assert used == passed


def test_action_outputs_match_script():
    outputs = re.findall(r"^  ([a-z-]+):\n    description:", ACTION_YML.split("\noutputs:\n", 1)[1], flags=re.M)
    for name in outputs:
        assert f"steps.check.outputs.{name}" in ACTION_YML
    script = (ROOT / "action" / "run.py").read_text(encoding="utf-8")
    for name in outputs:
        base = name.replace("-report", "")
        assert f'"{name}"' in script or f'"{base}"' in script, name


def _with_keys(workflow_text, uses):
    """Keys under `with:` of every step that uses `uses`."""
    keys = []
    for block in workflow_text.split("uses: " + uses)[1:]:
        lines = block.splitlines()[1:]
        if not lines or lines[0].strip() != "with:":
            continue
        indent = len(lines[0]) - len(lines[0].lstrip())
        for line in lines[1:]:
            if line.strip() and len(line) - len(line.lstrip()) <= indent:
                break
            m = re.match(r"\s+([a-z-]+):", line)
            if m and len(line) - len(line.lstrip()) == indent + 2:
                keys.append(m.group(1))
    return keys


def test_example_workflow_and_ci_use_real_inputs():
    inputs = set(_inputs())
    example = (ROOT / "examples" / "github-workflow.yml").read_text(encoding="utf-8")
    keys = _with_keys(example, "holdout-cc/grader-probe@main")
    assert {"grader", "cases"} <= set(keys) and set(keys) <= inputs
    ci = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    keys = _with_keys(ci, "./")
    assert keys.count("grader") == 4 and set(keys) <= inputs


def test_docs_list_every_input():
    docs = (ROOT / "docs" / "github-action.md").read_text(encoding="utf-8")
    for name in _inputs():
        assert f"| `{name}` |" in docs, name


# Refs that exist before the first release. docs/releasing.md says when to change them.
RELEASED_REFS = {"main"}


def test_copyable_examples_use_existing_refs():
    files = ["README.md", "docs/github-action.md", "examples/github-workflow.yml"]
    uses, revs = [], []
    for name in files:
        text = (ROOT / name).read_text(encoding="utf-8")
        uses += re.findall(r"uses: holdout-cc/grader-probe@(\S+)", text)
        revs += re.findall(r"^\s+rev: (\S+)", text, flags=re.M)
    assert len(uses) == 4 and len(revs) == 1
    assert set(uses) <= RELEASED_REFS and set(revs) <= RELEASED_REFS
