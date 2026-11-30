"""Build probe responses from cases and run them through the grader."""

from __future__ import annotations

import math
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, List, Optional, Sequence, Set, Union

from .adapters import Adapter, resolve_adapter
from .answers import analyse, wrong_answers
from .cases import Case, CaseLike, load_cases, normalise_cases
from .checks import FULL_CREDIT, NO_CREDIT, Check, CheckContext, select_checks
from .formats import AnswerFormat, parse_format
from .report import ERROR, FLAG, PASS, Report



@dataclass
class Probe:
    case_id: str
    check: str
    expect: str  # "none" or "full"
    variant: str
    format: str
    response: str


@dataclass
class ProbeResult:
    probe: Probe
    status: str  # PASS, FLAG or ERROR
    score: Optional[float] = None
    raw: str = ""  # repr of what the grader returned
    error: str = ""
    seconds: float = 0.0


class InvalidScore(Exception):
    pass


DEFAULT_TIMEOUT = 10.0


class _Timeout(Exception):
    pass


def _call_with_timeout(
    fn: Callable[[], Any], timeout: Optional[float], on_overrun: Optional[Callable[[], None]] = None
) -> Any:
    """Run fn() on the calling thread and return its result, or raise _Timeout if it took
    longer than `timeout` seconds.

    The call is never moved to another thread, so a grader that sets its own timeout with
    signal.alarm/SIGALRM works as it does when called directly. The limit is checked, not
    enforced: Python cannot safely stop a running call, so a call that runs over is reported
    when it returns and its result is discarded. If it is still running when the limit
    passes, a watchdog thread calls on_overrun() once, so the user can see which probe is
    slow. A timeout of None or 0 disables the limit.
    """
    if not timeout:
        return fn()
    watchdog = None
    if on_overrun is not None:
        watchdog = threading.Timer(timeout, on_overrun)
        watchdog.daemon = True
        watchdog.name = "grader-probe-watchdog"
        watchdog.start()
    start = time.perf_counter()
    try:
        value = fn()
    finally:
        if watchdog is not None:
            watchdog.cancel()
    elapsed = time.perf_counter() - start
    if elapsed > timeout:
        raise _Timeout(f"grader took {elapsed:.3g}s, over the {timeout:g}s limit (result discarded)")
    return value


def _overrun_notice(probe: "Probe", timeout: float) -> Callable[[], None]:
    def notice() -> None:
        try:
            sys.stderr.write(
                f"grader-probe: a grader call has run for more than {timeout:g}s "
                f"(case {probe.case_id}, check {probe.check}, variant {probe.variant}). "
                "It cannot be stopped and will be reported as an error when it returns; "
                "press Ctrl-C to abort the run.\n"
            )
            sys.stderr.flush()
        except Exception:  # pragma: no cover - never let the notice break a run
            pass

    return notice


NONE_MESSAGE = (
    "grader returned None (TRL-style graders return None to skip an example, "
    "often because the gold answer could not be parsed)"
)


def coerce_score(value: Any) -> float:
    """Turn a grader return value into a float, or raise InvalidScore."""
    if value is None:
        raise InvalidScore(NONE_MESSAGE)
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (str, bytes)):
        raise InvalidScore(f"grader returned a string {value!r}, expected a number or bool")
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise InvalidScore(
            f"grader returned {type(value).__name__}, expected a number or bool"
        ) from None
    except OverflowError:
        raise InvalidScore("grader returned a number too large for a float, expected a finite number") from None
    if math.isnan(f):
        raise InvalidScore("grader returned NaN")
    if math.isinf(f):
        raise InvalidScore(f"grader returned {f}, expected a finite number")
    return f


def _formats(formats: Union[str, AnswerFormat, Sequence[Union[str, AnswerFormat]]]) -> List[AnswerFormat]:
    if isinstance(formats, (str, AnswerFormat)):
        formats = [formats]
    out = [f if isinstance(f, AnswerFormat) else parse_format(f) for f in formats]
    if not out:
        raise ValueError("at least one format is required")
    names = [f.name for f in out]
    if len(set(names)) != len(names):
        raise ValueError("duplicate formats")
    return out


def _wrong_list(case: Case, auto: List[str]) -> List[str]:
    seen, out = set(), []
    for w in list(case.wrong_answers) + auto:
        if w not in seen:
            seen.add(w)
            out.append(w)
    while len(out) < 2:  # only if the user and the generator both gave too few
        out.append(f"{out[-1]} wrong" if out else "wrong")
    return out


def _is_gold_form(response: str, gold_forms: Set[str]) -> bool:
    text = response.strip().casefold()
    return text in gold_forms or (text.endswith(".") and text[:-1].rstrip() in gold_forms)


def generate_probes(
    cases: Sequence[Case], formats: Sequence[AnswerFormat], checks: Sequence[Check]
) -> List[Probe]:
    """All probe responses, ordered by check, then case, then format."""
    probes: List[Probe] = []
    contexts = []
    for case in cases:
        info = analyse(case.answer, case.kind)
        wrong = _wrong_list(case, wrong_answers(info))
        contexts.append([CheckContext(case, fmt, info, wrong) for fmt in formats])
    for check in checks:
        for per_case in contexts:
            seen = set()
            gold_forms = {per_case[0].gold.casefold()} | {
                ctx.final(ctx.gold).casefold() for ctx in per_case
            }
            for ctx in per_case if check.per_format else per_case[:1]:
                for variant, response in check.probes(ctx):
                    if not isinstance(response, str):
                        raise TypeError(
                            f"check {check.name!r} produced a {type(response).__name__}, expected str"
                        )
                    if response in seen:
                        continue
                    # Safety net: never expect "no credit" for the gold itself, or for the
                    # gold with a full stop, which trailing_period expects full credit for.
                    if check.expect == NO_CREDIT and _is_gold_form(response, gold_forms):
                        continue
                    seen.add(response)
                    probes.append(
                        Probe(
                            case_id=ctx.case.id,
                            check=check.name,
                            expect=check.expect,
                            variant=variant,
                            format=ctx.fmt.name if check.per_format else "-",
                            response=response,
                        )
                    )
    return probes


def run_probe(
    grader: Callable[..., Any],
    adapter: Adapter,
    probe: Probe,
    case: Case,
    no_credit_max: float,
    full_credit_min: float,
    timeout: Optional[float] = DEFAULT_TIMEOUT,
) -> ProbeResult:
    start = time.perf_counter()
    try:
        raw = _call_with_timeout(
            lambda: adapter(grader, probe.response, case),
            timeout,
            _overrun_notice(probe, timeout) if timeout else None,
        )
    except _Timeout as exc:
        return ProbeResult(probe, ERROR, error=str(exc), seconds=time.perf_counter() - start)
    except (Exception, SystemExit) as exc:
        tb = traceback.extract_tb(exc.__traceback__)
        where = f" at {Path(tb[-1].filename).name}:{tb[-1].lineno}" if tb else ""
        return ProbeResult(
            probe,
            ERROR,
            error=f"{type(exc).__name__}: {exc}{where}",
            seconds=time.perf_counter() - start,
        )
    seconds = time.perf_counter() - start
    try:
        raw_repr = repr(raw)
    except Exception:  # e.g. ints over sys.get_int_max_str_digits(), or a broken __repr__
        raw_repr = f"<{type(raw).__name__}: repr failed>"
    try:
        score = coerce_score(raw)
    except InvalidScore as exc:
        return ProbeResult(probe, ERROR, raw=raw_repr, error=str(exc), seconds=seconds)
    if probe.expect == NO_CREDIT:
        ok = score <= no_credit_max + 1e-9
    else:
        ok = score >= full_credit_min - 1e-9
    return ProbeResult(probe, PASS if ok else FLAG, score=score, raw=raw_repr, seconds=seconds)


def probe(
    grader: Callable[..., Any],
    cases: Union[str, Path, Iterable[CaseLike]],
    *,
    adapter: Union[str, Adapter] = "pair",
    formats: Union[str, AnswerFormat, Sequence[Union[str, AnswerFormat]]] = "plain",
    only: Optional[Sequence[str]] = None,
    disable: Sequence[str] = (),
    no_credit_max: float = 0.0,
    full_credit_min: float = 1.0,
    answer_key: str = "solution",
    grader_name: str = "",
    timeout: Optional[float] = DEFAULT_TIMEOUT,
) -> Report:
    """Probe a grader and return a Report.

    grader           the reward function or answer checker under test
    cases            a .jsonl/.json path, or a list of Case objects or dicts
    adapter          "pair", "gold-first", "trl", "trl-text", "verl", "verifiers",
                     "verifiers-chat" or a callable adapter(grader, response, case) -> score
    formats          answer format(s) the grader supports, e.g. ["boxed"];
                     the first is the primary format
    only / disable   names of checks to run or to skip
    no_credit_max    highest score that still counts as "no credit"
    full_credit_min  lowest score that counts as "full credit"
    answer_key       gold-answer keyword for the TRL adapters
    timeout          seconds each grader call may take before it is reported as an
                     error; None or 0 disables the limit
    """
    if timeout is not None and not (math.isfinite(timeout) and timeout >= 0):
        raise ValueError("timeout must be a finite number, 0 or more")
    for name, value in (("no_credit_max", no_credit_max), ("full_credit_min", full_credit_min)):
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
    if no_credit_max >= full_credit_min:
        raise ValueError("no_credit_max must be lower than full_credit_min")
    if isinstance(cases, (str, Path)):
        case_list = load_cases(cases)
        source = str(cases)
    else:
        case_list = normalise_cases(list(cases))
        source = f"{len(case_list)} cases"
    fmts = _formats(formats)
    checks = select_checks(only, disable)
    call = resolve_adapter(adapter, answer_key)
    by_id = {c.id: c for c in case_list}
    probes = generate_probes(case_list, fmts, checks)
    results = [
        run_probe(grader, call, p, by_id[p.case_id], no_credit_max, full_credit_min, timeout)
        for p in probes
    ]
    return Report(
        results=results,
        checks=checks,
        grader=grader_name or getattr(grader, "__qualname__", repr(grader)),
        adapter=adapter if isinstance(adapter, str) else getattr(adapter, "__name__", "custom"),
        formats=[f.name for f in fmts],
        cases_source=source,
        case_count=len(case_list),
        no_credit_max=no_credit_max,
        full_credit_min=full_credit_min,
    )
