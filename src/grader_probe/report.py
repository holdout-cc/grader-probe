"""Probe results, the text report and the JSON report."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, List, Sequence

from . import __version__

if TYPE_CHECKING:  # pragma: no cover
    from .checks import Check
    from .runner import ProbeResult

PASS, FLAG, ERROR = "PASS", "FLAG", "ERROR"
FAIL_ON = ("flag", "false-credit", "never")
JSON_RESPONSE_LIMIT = 2000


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
        """0 if clean, 1 otherwise. fail_on: flag, false-credit or never."""
        if fail_on not in FAIL_ON:
            raise ValueError(f"fail_on must be one of {', '.join(FAIL_ON)}")
        if fail_on == "never":
            return 0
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
