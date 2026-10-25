"""Command line interface.

    grader-probe check MODULE:FUNC --cases cases.jsonl [options]
    grader-probe list-checks
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import warnings
from pathlib import Path
from typing import List, Optional

from . import __version__
from .adapters import BUILTIN_ADAPTERS
from .cases import CaseError, CaseWarning
from .checks import all_checks
from .formats import FORMAT_KINDS
from .loader import LoadError, load_module, load_object
from .report import FAIL_ON, JUNIT_GROUPS
from .runner import probe

USAGE_ERROR = 2


def _split(values: Optional[List[str]]) -> List[str]:
    out: List[str] = []
    for v in values or []:
        out.extend(x.strip() for x in v.split(",") if x.strip())
    return out


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grader-probe",
        description="Test a reward function or answer checker for false credit and false rejection.",
    )
    parser.add_argument("--version", action="version", version=f"grader-probe {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser(
        "check",
        help="probe a grader with generated responses",
        description="Probe a grader with generated responses and report what it gets wrong.",
    )
    check.add_argument("target", help="grader to test: MODULE:FUNC or PATH.py:FUNC")
    check.add_argument("--cases", required=True, help="cases file (.jsonl, or a .json list)")
    check.add_argument(
        "--adapter",
        default="pair",
        help=f"how to call the grader: {', '.join(BUILTIN_ADAPTERS)}, or MODULE:FUNC for your own "
        "adapter(grader, response, case) (default: pair)",
    )
    check.add_argument(
        "--answer-key",
        default="solution",
        help="keyword that carries the gold answer for the trl adapters (default: solution)",
    )
    check.add_argument(
        "--format",
        action="append",
        dest="formats",
        metavar="FORMAT",
        help=f"answer format the grader supports; repeat for several. One of {', '.join(FORMAT_KINDS)}; "
        "tag:NAME and line:PREFIX change the tag or label (default: plain)",
    )
    check.add_argument("--only", action="append", metavar="CHECK", help="run only these checks (repeat or comma-separate)")
    check.add_argument("--disable", action="append", metavar="CHECK", help="skip these checks (repeat or comma-separate)")
    check.add_argument(
        "--plugin",
        action="append",
        metavar="MODULE",
        help="import a module (or .py file) that registers extra checks",
    )
    check.add_argument(
        "--no-credit-max",
        type=float,
        default=0.0,
        help="highest score that still counts as no credit (default: 0)",
    )
    check.add_argument(
        "--full-credit-min",
        type=float,
        default=1.0,
        help="lowest score that counts as full credit (default: 1)",
    )
    check.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="seconds each grader call may take before it is reported as an error; 0 disables (default: 10)",
    )
    check.add_argument("--json", metavar="PATH", help="also write a JSON report to PATH")
    check.add_argument(
        "--markdown",
        metavar="PATH",
        help="also write a Markdown report (summary and flagged probes) to PATH, e.g. $GITHUB_STEP_SUMMARY",
    )
    check.add_argument("--junit", metavar="PATH", help="also write a JUnit XML report to PATH")
    check.add_argument(
        "--junit-group",
        choices=JUNIT_GROUPS,
        default="probe",
        help="JUnit test case per probe or per check (default: probe)",
    )
    check.add_argument(
        "--show",
        choices=("all", "flags"),
        default="all",
        help="print every probe, or only flagged and errored ones (default: all)",
    )
    check.add_argument(
        "--fail-on",
        choices=FAIL_ON,
        default="flag",
        help="exit 1 on any flag or error (flag), only on false credit or errors "
        "(false-credit), only on grader errors (error), or never (default: flag)",
    )

    lc = sub.add_parser("list-checks", help="list available checks")
    lc.add_argument("--plugin", action="append", metavar="MODULE", help="import a module that registers extra checks")
    return parser


def _load_plugins(specs: Optional[List[str]]) -> None:
    for spec in specs or []:
        load_module(spec)


def cmd_list_checks(args: argparse.Namespace) -> int:
    _load_plugins(args.plugin)
    for expect, title in (("none", "Should get NO credit"), ("full", "Should get FULL credit")):
        print(title)
        for c in all_checks():
            if c.expect == expect:
                print(f"  {c.name:<20} {c.summary}")
        print()
    print("Details, reasons and typical fixes: https://github.com/holdout-cc/grader-probe/blob/main/docs/checks.md")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    _load_plugins(args.plugin)
    grader = load_object(args.target)
    if not callable(grader):
        raise LoadError(f"{args.target} is not callable")
    adapter = args.adapter
    if adapter not in BUILTIN_ADAPTERS:
        if ":" not in adapter:
            raise LoadError(
                f"unknown adapter {adapter!r}; use {', '.join(BUILTIN_ADAPTERS)} or MODULE:FUNC"
            )
        adapter = load_object(adapter)
        if not callable(adapter):
            raise LoadError(f"{args.adapter} is not callable")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", CaseWarning)
        report = probe(
            grader,
            args.cases,
            adapter=adapter,
            formats=args.formats or ["plain"],
            only=_split(args.only) or None,
            disable=_split(args.disable),
            no_credit_max=args.no_credit_max,
            full_credit_min=args.full_credit_min,
            answer_key=args.answer_key,
            grader_name=args.target,
            timeout=args.timeout,
        )
    for w in caught:
        if issubclass(w.category, CaseWarning):
            print(f"grader-probe: warning: {w.message}", file=sys.stderr)
        else:  # warnings raised by the grader itself: show them as usual
            warnings.showwarning(w.message, w.category, w.filename, w.lineno, w.file, w.line)
    report.adapter = args.adapter
    code = report.exit_code(args.fail_on)
    print(report.to_text(show=args.show))
    print(f"Exit code: {code}")
    if args.json:
        data = report.to_dict()
        data["exit_code"] = code
        Path(args.json).write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    if args.markdown:
        _write_markdown(args.markdown, report.to_markdown())
    if args.junit:
        Path(args.junit).write_text(report.to_junit(group=args.junit_group), encoding="utf-8")
    return code


def _write_markdown(path: str, text: str) -> None:
    """Write the Markdown report, appending if PATH is $GITHUB_STEP_SUMMARY, which other steps share."""
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    append = bool(summary) and Path(path).resolve() == Path(summary).resolve()
    with open(path, "a" if append else "w", encoding="utf-8") as f:
        f.write(text)


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:  # never crash on a response the console cannot encode
            stream.reconfigure(errors="backslashreplace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list-checks":
            return cmd_list_checks(args)
        return cmd_check(args)
    except (LoadError, CaseError, KeyError, ValueError) as exc:
        message = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"grader-probe: error: {message}", file=sys.stderr)
        return USAGE_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
