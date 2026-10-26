"""Version numbers and the release workflow."""

import re

import grader_probe

from conftest import ROOT


def test_versions_agree():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "(.+)"$', pyproject, flags=re.M).group(1)
    assert version == grader_probe.__version__
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## {re.escape(version)}\b", changelog, flags=re.M)


def test_release_workflow_uses_trusted_publishing():
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "release:\n    types: [published]" in wf
    assert "id-token: write" in wf
    assert "name: pypi" in wf
    assert "pypa/gh-action-pypi-publish@release/v1" in wf
    assert "password" not in wf and "secrets." not in wf  # no stored token
