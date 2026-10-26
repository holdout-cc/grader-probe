"""The pre-commit hook definition in .pre-commit-hooks.yaml."""

import re
import shlex

from grader_probe.cli import build_parser

from conftest import ROOT

HOOKS = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")


def _field(name):
    m = re.search(rf"^  {name}: (.+)$", HOOKS, flags=re.M)
    assert m, name
    return m.group(1).strip()


def test_hook_definition():
    assert HOOKS.startswith("- id: grader-probe\n")
    assert _field("language") == "python"
    assert _field("pass_filenames") == "false"
    entry = shlex.split(_field("entry"))
    assert entry == ["grader-probe", "check"]
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'grader-probe = "grader_probe.cli:main"' in pyproject


def test_readme_hook_args_parse():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    m = re.search(r"- id: grader-probe\n\s+args: \[(.+)\]", readme)
    assert m, "README has no pre-commit snippet"
    args = [a.strip() for a in m.group(1).split(",")]
    parsed = build_parser().parse_args(["check", *args])
    assert parsed.cases and parsed.target
