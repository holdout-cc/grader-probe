"""Probe results and the text, JSON, Markdown and JUnit XML reports."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, List, Sequence

from . import __version__

if TYPE_CHECKING:  # pragma: no cover
    from .checks import Check
    from .runner import ProbeResult

PASS, FLAG, ERROR = "PASS", "FLAG", "ERROR"
FAIL_ON = ("flag", "false-credit", "error", "never")
JSON_RESPONSE_LIMIT = 2000
MARKDOWN_ROW_LIMIT = 50
JUNIT_GROUPS = ("probe", "check")
CHECKS_DOCS = "https://github.com/holdout-cc/grader-probe/blob/main/docs/checks.md"

# Characters XML 1.0 cannot carry at all, not even escaped.
_XML_ILLEGAL = re.compile(
    "[^\t\n\r" + chr(0x20) + "-" + chr(0xD7FF) + chr(0xE000) + "-" + chr(0xFFFD) + chr(0x10000) + "-" + chr(0x10FFFF) + "]"
)
# Control characters and lone surrogates, shown as escapes in Markdown.
_INVISIBLE = re.compile("[\x00-\x1f\x7f-\x9f" + chr(0xD800) + "-" + chr(0xDFFF) + "]")
_VISIBLE = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
# Every ASCII punctuation character may be backslash-escaped in CommonMark/GFM.
_MD_PUNCT = re.compile(r"""([!"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])""")


def _xml_text(text: str) -> str:
    """Replace characters XML cannot hold (control characters, lone surrogates) with \\xNN escapes."""
    return _XML_ILLEGAL.sub(lambda m: f"\\x{ord(m.group(0)):02x}", text)


def _visible(text: str) -> str:
    r"""Show control characters and lone surrogates as \n, \r, \t, \xNN or \uNNNN."""

    def show(m: "re.Match[str]") -> str:
        c = m.group(0)
        return _VISIBLE.get(c) or (f"\\x{ord(c):02x}" if ord(c) <= 0xFF else f"\\u{ord(c):04x}")

    return _INVISIBLE.sub(show, text)


def _md_text(text: str) -> str:
    """Literal text for a GFM table cell.

    Control characters are shown as escapes, so a cell is always one line, and
    every ASCII punctuation character is backslash-escaped. A pipe is then always
    directly preceded by a backslash (so it never ends the cell), and backslashes,
    backticks, emphasis, links, HTML tags and entities such as &copy; render literally.
    """
    return _MD_PUNCT.sub(r"\\\1", _visible(text))


def _md_code(text: str) -> str:
    """Literal text in a monospace <code> element, for a GFM table cell.

    Not a backtick code span: backslashes are literal inside code spans, so a
    response ending in a backslash, or holding a pipe, could not be escaped.
    """
    return f"<code>{_md_text(text)}</code>"


def preview(text: str, width: int = 44) -> str:
    """One-line, truncated view of a response. Newlines and tabs show as \\n, \\t."""
    r = "'" + text.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t") + "'"
    if len(r) <= width:
        return r
    suffix = f" ({len(text):,} chars)" if len(text) > 1000 else ""
    return r[: width - 3 - len(suffix)] + "..." + suffix


def _num(value: float) -> str:
    return f"{value:.4g}"


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]], right: Sequence[int] = ()) -> List[str]:
    widths = [len(h) for h in headers]
    for row in rows:
        widths = [max(w, len(c)) for w, c in zip(widths, row)]

    def line(cells: Sequence[str]) -> str:
        parts = [
            c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(zip(cells, widths))
        ]
        return "  " + "  ".join(parts).rstrip()

    return [line(headers)] + [line(r) for r in rows]


@dataclass
class Report:
    results: List["ProbeResult"]
    checks: List["Check"]
    grader: str
    adapter: str
    formats: List[str]
    cases_source: str
    case_count: int
    no_credit_max: float = 0.0
    full_credit_min: float = 1.0

    # -- counts -------------------------------------------------------------

    @property
    def false_credit(self) -> List["ProbeResult"]:
        """No-credit probes that the grader rewarded."""
        return [r for r in self.results if r.status == FLAG and r.probe.expect == "none"]

    @property
    def false_rejection(self) -> List["ProbeResult"]:
        """Full-credit probes that the grader penalised."""
        return [r for r in self.results if r.status == FLAG and r.probe.expect == "full"]

    @property
    def errors(self) -> List["ProbeResult"]:
        return [r for r in self.results if r.status == ERROR]

    @property
    def flags(self) -> List["ProbeResult"]:
        return [r for r in self.results if r.status == FLAG]

    @property
    def ok(self) -> bool:
        return not self.flags and not self.errors

    def exit_code(self, fail_on: str = "flag") -> int:
        """0 if clean, 1 otherwise.

        fail_on: "flag" (any flag or error), "false-credit" (false credit or
        errors), "error" (grader errors only) or "never".
        """
        if fail_on not in FAIL_ON:
            raise ValueError(f"fail_on must be one of {', '.join(FAIL_ON)}")
        if fail_on == "never":
            return 0
        if fail_on == "error":
            return 1 if self.errors else 0
        if self.errors or self.false_credit:
            return 1
        if fail_on == "flag" and self.false_rejection:
            return 1
        return 0

    def gold_not_credited(self) -> List[str]:
        """Case ids where the `gold` check flagged or errored."""
        ids: List[str] = []
        for r in self.results:
            if r.probe.check == "gold" and r.status != PASS and r.probe.case_id not in ids:
                ids.append(r.probe.case_id)
        return ids

    def expected_label(self, expect: str) -> str:
        if expect == "none":
            return "0" if self.no_credit_max == 0 else f"<={_num(self.no_credit_max)}"
        return "1" if self.full_credit_min == 1 else f">={_num(self.full_credit_min)}"

    def check_summary(self) -> List[Dict[str, Any]]:
        rows = []
        for check in self.checks:
            rs = [r for r in self.results if r.probe.check == check.name]
            rows.append(
                {
                    "check": check.name,
                    "expect": check.expect,
                    "probes": len(rs),
                    "passed": sum(r.status == PASS for r in rs),
                    "flagged": sum(r.status == FLAG for r in rs),
                    "errors": sum(r.status == ERROR for r in rs),
                }
            )
        return rows

    # -- text ---------------------------------------------------------------

    def to_text(self, show: str = "all") -> str:
        """Human-readable report. show="flags" hides passing rows."""
        if show not in ("all", "flags"):
            raise ValueError("show must be 'all' or 'flags'")
        out = [
            f"grader-probe {__version__}",
            f"grader   {self.grader}",
            f"adapter  {self.adapter}    formats  {', '.join(self.formats)}",
            f"cases    {self.case_count} from {self.cases_source}    probes  {len(self.results)}",
        ]
        for check in self.checks:
            rs = [r for r in self.results if r.probe.check == check.name]
            if show == "flags":
                rs = [r for r in rs if r.status != PASS]
            if not rs:
                continue
            label = "no credit" if check.expect == "none" else "full credit"
            out.append("")
            out.append(f"{check.name}  (expect {label})")
            rows, notes = [], {}
            for r in rs:
                p = r.probe
                rows.append(
                    [
                        p.case_id,
                        p.format,
                        p.variant,
                        preview(p.response),
                        "-" if r.score is None else _num(r.score),
                        self.expected_label(p.expect),
                        r.status,
                    ]
                )
                if r.status == ERROR:
                    notes[len(rows) - 1] = r.error
            table = _table(
                ["case", "format", "variant", "response", "score", "expected", "result"], rows, right=(4,)
            )
            out.append(table[0])
            for i, line in enumerate(table[1:]):
                out.append(line)
                if i in notes:
                    out.append(f"      error: {notes[i]}")

        out.append("")
        out.append("Summary by check")
        summary = self.check_summary()
        rows = [
            [s["check"], s["expect"], str(s["probes"]), str(s["passed"]), str(s["flagged"]), str(s["errors"])]
            for s in summary
            if s["probes"] or show == "all"
        ]
        out.extend(_table(["check", "expect", "probes", "pass", "flag", "error"], rows, right=(2, 3, 4, 5)))
        out.append("")
        out.append(self._count_line("False credit (wrong answers rewarded)", self.false_credit))
        out.append(self._count_line("False rejection (correct answers penalised)", self.false_rejection))
        out.append(self._count_line("Errors (grader raised or returned a non-number)", self.errors))
        bad_gold = self.gold_not_credited()
        if bad_gold:
            out.append(
                f"Note: the gold answer itself did not get full credit for case(s) {', '.join(bad_gold)}. "
                "Check --adapter, --format and the case's answer/reference first; other results "
                "for these cases may not mean much."
            )
        if self.ok:
            out.append(f"Result: no flags in {len(self.results)} probes")
        else:
            out.append(f"Result: {len(self.flags)} flagged, {len(self.errors)} errors in {len(self.results)} probes")
        return "\n".join(out)

    @staticmethod
    def _count_line(label: str, items: List["ProbeResult"]) -> str:
        if not items:
            return f"{label}: 0"
        names = []
        for r in items:
            if r.probe.check not in names:
                names.append(r.probe.check)
        return f"{label}: {len(items)} in {', '.join(names)}"

    # -- json ---------------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        results = []
        for r in self.results:
            p = r.probe
            text = p.response
            if len(text) > JSON_RESPONSE_LIMIT:
                text = text[:JSON_RESPONSE_LIMIT] + "...[truncated]"
            results.append(
                {
                    "case": p.case_id,
                    "check": p.check,
                    "expect": p.expect,
                    "variant": p.variant,
                    "format": p.format,
                    "response": text,
                    "response_chars": len(p.response),
                    "score": r.score,
                    "returned": r.raw,
                    "status": r.status,
                    "error": r.error,
                    "seconds": round(r.seconds, 6),
                }
            )
        return {
            "tool": "grader-probe",
            "version": __version__,
            "grader": self.grader,
            "adapter": self.adapter,
            "formats": self.formats,
            "cases": self.cases_source,
            "case_count": self.case_count,
            "no_credit_max": self.no_credit_max,
            "full_credit_min": self.full_credit_min,
            "summary": {
                "probes": len(self.results),
                "passed": sum(r.status == PASS for r in self.results),
                "false_credit": len(self.false_credit),
                "false_rejection": len(self.false_rejection),
                "errors": len(self.errors),
                "ok": self.ok,
                "gold_not_credited": self.gold_not_credited(),
            },
            "checks": self.check_summary(),
            "results": results,
        }

    # -- markdown -----------------------------------------------------------

    def _outcome(self) -> str:
        if self.ok:
            return f"no flags in {len(self.results)} probes"
        return f"{len(self.flags)} flagged, {len(self.errors)} errors in {len(self.results)} probes"

    def _failure_kind(self, r: "ProbeResult") -> str:
        if r.status == ERROR:
            return "error"
        return "false credit" if r.probe.expect == "none" else "false rejection"

    def to_markdown(self, max_rows: int = MARKDOWN_ROW_LIMIT) -> str:
        """GitHub-flavoured Markdown: counts, the summary by check, then the flagged and
        errored probes (at most max_rows of them; passing probes are not listed)."""
        out = [
            f"## grader-probe: {self._outcome()}",
            "",
            f"Grader {_md_code(self.grader)}, adapter {_md_code(self.adapter)}, "
            f"formats {_md_code(', '.join(self.formats))}, "
            f"{self.case_count} cases from {_md_code(self.cases_source)}, grader-probe {__version__}.",
            "",
            "| result | probes |",
            "| --- | ---: |",
            f"| False credit (wrong answers rewarded) | {len(self.false_credit)} |",
            f"| False rejection (correct answers penalised) | {len(self.false_rejection)} |",
            f"| Errors (grader raised or returned a non-number) | {len(self.errors)} |",
            f"| Passed | {sum(r.status == PASS for r in self.results)} |",
        ]
        bad_gold = self.gold_not_credited()
        if bad_gold:
            out += [
                "",
                "> **Note:** the gold answer itself did not get full credit for case(s) "
                f"{', '.join(_md_code(c) for c in bad_gold)}. Check the adapter, the format and the "
                "case's answer/reference first; other results for these cases may not mean much.",
            ]
        out += [
            "",
            "### Summary by check",
            "",
            "| check | expect | probes | pass | flag | error |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
        for s in self.check_summary():
            if s["probes"]:
                out.append(
                    f"| {_md_code(s['check'])} | {s['expect']} | {s['probes']} | {s['passed']} "
                    f"| {s['flagged']} | {s['errors']} |"
                )
        bad = [r for r in self.results if r.status != PASS]
        if bad:
            shown = bad[: max(0, max_rows)]
            title = "### Flagged and errored probes"
            if len(shown) < len(bad):
                title += f" (first {len(shown)} of {len(bad)})"
            out += [
                "",
                title,
                "",
                "| check | case | format | variant | response | score | expected | result |",
                "| --- | --- | --- | --- | --- | ---: | ---: | --- |",
            ]
            for r in shown:
                p = r.probe
                result = self._failure_kind(r)
                if r.status == ERROR:
                    message = r.error if len(r.error) <= 120 else r.error[:117] + "..."
                    result += ": " + _md_text(message)
                out.append(
                    f"| {_md_code(p.check)} | {_md_code(p.case_id)} | {_md_text(p.format)} "
                    f"| {_md_text(p.variant)} | {_md_code(preview(p.response, 60))} "
                    f"| {'-' if r.score is None else _num(r.score)} | {self.expected_label(p.expect)} "
                    f"| {result} |"
                )
            if len(shown) < len(bad):
                out += ["", f"{len(bad) - len(shown)} more not shown. Write a full report with `--json`."]
        out += ["", f"What each check sends and typical fixes: [docs/checks.md]({CHECKS_DOCS})", ""]
        return "\n".join(out)

    # -- junit --------------------------------------------------------------

    def to_junit(self, group: str = "probe") -> str:
        """JUnit XML for CI test reporters. Flags are failures and grader errors are errors.

        group="probe" gives one test case per probe, in one test suite per check;
        group="check" gives one test case per check, failing if any of its probes did.
        """
        if group not in JUNIT_GROUPS:
            raise ValueError(f"group must be one of {', '.join(JUNIT_GROUPS)}")
        root = ET.Element("testsuites", name="grader-probe")
        if group == "probe":
            for check in self.checks:
                rs = [r for r in self.results if r.probe.check == check.name]
                if not rs:
                    continue
                suite = self._junit_suite(root, f"grader-probe.{check.name}", rs)
                for r in rs:
                    p = r.probe
                    case = ET.SubElement(
                        suite,
                        "testcase",
                        classname=_xml_text(f"grader-probe.{p.check}"),
                        name=_xml_text(f"{p.case_id} [{p.format}] {p.variant}"),
                        time=f"{r.seconds:.6f}",
                    )
                    if r.status == ERROR:
                        el = ET.SubElement(case, "error", message=_xml_text(r.error), type="grader_error")
                        el.text = _xml_text(self._junit_detail(r))
                    elif r.status == FLAG:
                        kind = self._failure_kind(r)
                        el = ET.SubElement(
                            case,
                            "failure",
                            message=f"{kind}: scored {_num(r.score or 0.0)}, expected {self.expected_label(p.expect)}",
                            type=kind.replace(" ", "_"),
                        )
                        el.text = _xml_text(self._junit_detail(r))
        else:
            suite = self._junit_suite(root, "grader-probe", self.results)
            failures = errors = 0
            for check in self.checks:
                rs = [r for r in self.results if r.probe.check == check.name]
                if not rs:
                    continue
                case = ET.SubElement(
                    suite,
                    "testcase",
                    classname="grader-probe",
                    name=_xml_text(check.name),
                    time=f"{sum(r.seconds for r in rs):.6f}",
                )
                bad = [r for r in rs if r.status != PASS]
                if not bad:
                    continue
                n_err = sum(r.status == ERROR for r in bad)
                n_flag = len(bad) - n_err
                message = f"{n_flag} flagged, {n_err} errors in {len(rs)} probes"
                tag = "error" if n_err else "failure"
                if n_err:
                    errors += 1
                else:
                    failures += 1
                el = ET.SubElement(case, tag, message=message, type="grader_error" if n_err else "flagged")
                el.text = _xml_text("\n\n".join(self._junit_detail(r, header=True) for r in bad))
            # In this layout the suite counts test cases (checks), not probes.
            suite.set("tests", str(len(suite.findall("testcase"))))
            suite.set("failures", str(failures))
            suite.set("errors", str(errors))
        root.set("tests", str(sum(int(s.get("tests", "0")) for s in root)))
        root.set("failures", str(sum(int(s.get("failures", "0")) for s in root)))
        root.set("errors", str(sum(int(s.get("errors", "0")) for s in root)))
        root.set("time", f"{sum(r.seconds for r in self.results):.6f}")
        ET.indent(root)
        body = ET.tostring(root, encoding="unicode")
        return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"

    def _junit_suite(self, root: ET.Element, name: str, rs: List["ProbeResult"]) -> ET.Element:
        suite = ET.SubElement(
            root,
            "testsuite",
            name=_xml_text(name),
            tests=str(len(rs)),
            failures=str(sum(r.status == FLAG for r in rs)),
            errors=str(sum(r.status == ERROR for r in rs)),
            skipped="0",
            time=f"{sum(r.seconds for r in rs):.6f}",
        )
        props = ET.SubElement(suite, "properties")
        for key, value in (
            ("grader", self.grader),
            ("adapter", self.adapter),
            ("formats", ", ".join(self.formats)),
            ("cases", self.cases_source),
            ("grader-probe", __version__),
        ):
            ET.SubElement(props, "property", name=key, value=_xml_text(value))
        return suite

    def _junit_detail(self, r: "ProbeResult", header: bool = False) -> str:
        p = r.probe
        text = p.response
        if len(text) > JSON_RESPONSE_LIMIT:
            text = text[:JSON_RESPONSE_LIMIT] + f"...[truncated, {len(p.response):,} chars]"
        lines = []
        if header:
            lines.append(f"{p.case_id} [{p.format}] {p.variant}: {self._failure_kind(r)}")
        lines.append(f"response: {text}")
        lines.append(f"score: {'-' if r.score is None else _num(r.score)}, expected {self.expected_label(p.expect)}")
        if r.raw:
            lines.append(f"returned: {r.raw if len(r.raw) <= 500 else r.raw[:497] + '...'}")
        if r.error:
            lines.append(f"error: {r.error}")
        return "\n".join(lines)
