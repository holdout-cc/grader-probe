"""Helpers for running grader-probe inside a pytest suite.

    from grader_probe.testing import assert_grader_ok

    def test_reward_function():
        assert_grader_ok(my_reward, "tests/grader_cases.jsonl", formats=["boxed"])
"""

from __future__ import annotations

from typing import Any

from .report import Report
from .runner import probe


def assert_grader_ok(grader: Any, cases: Any, *, fail_on: str = "flag", **kwargs: Any) -> Report:
    """Probe `grader` and raise AssertionError with the flagged rows if it fails.

    Accepts the same keyword arguments as grader_probe.probe(). fail_on is
    "flag" (any flag or error fails), "false-credit" (only false credit or
    errors fail), "error" (only grader errors fail) or "never". Returns the Report so you can make further
    assertions on it.
    """
    report = probe(grader, cases, **kwargs)
    if report.exit_code(fail_on) != 0:
        raise AssertionError("grader-probe found problems:\n" + report.to_text(show="flags"))
    return report
