import signal
import threading
import time

import pytest

from grader_probe import probe
from grader_probe.cli import main

from conftest import CASES

SLOW_OVER = 2000  # responses longer than this make the grader below slow
SLEEP = 0.5
ONE_CASE = [{"id": "one", "answer": "42"}]  # keeps the slow tests short


def slow_on_long_input(response, answer):
    if len(response) > SLOW_OVER:
        time.sleep(SLEEP)
    return float(response.strip() == answer)


def test_slow_call_is_reported_as_error(capsys):
    report = probe(slow_on_long_input, ONE_CASE, only=["long_padding", "gold"], timeout=0.2)
    slow = [r for r in report.results if len(r.probe.response) > SLOW_OVER]
    fast = [r for r in report.results if len(r.probe.response) <= SLOW_OVER]
    assert slow and all(r.status == "ERROR" and "over the 0.2s limit" in r.error for r in slow)
    assert all(r.score is None and r.seconds >= SLEEP for r in slow)
    assert fast and all(r.status != "ERROR" for r in fast)
    # The watchdog names each slow probe on stderr while it is still running.
    err = capsys.readouterr().err
    assert err.count("has run for more than 0.2s") == len(slow)
    assert "check long_padding" in err


def test_calls_run_on_the_calling_thread():
    threads = set()

    def grader(response, answer):
        threads.add(threading.current_thread())
        return float(response.strip() == answer)

    probe(grader, CASES, only=["gold"])
    assert threads == {threading.current_thread()}


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="needs signal.SIGALRM")
def test_grader_with_its_own_sigalrm_timeout_works_with_default_timeout():
    # Graders such as math-verify's parse/verify time themselves out with signal.alarm,
    # which raises ValueError outside the main thread.
    class GraderTimeout(Exception):
        pass

    def handler(signum, frame):
        raise GraderTimeout

    def grader(response, answer):
        old = signal.signal(signal.SIGALRM, handler)
        signal.alarm(5)
        try:
            return float(response.strip() == answer)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

    report = probe(grader, CASES, only=["gold", "wrong_answer"])
    assert report.results and not report.errors and report.ok


def test_fast_calls_print_no_notice(capsys):
    probe(lambda r, a: float(r.strip() == a), CASES, only=["gold"], timeout=5)
    assert capsys.readouterr().err == ""


def test_grader_errors_still_reported_with_timeout():
    def boom(response, answer):
        raise RuntimeError("bad input")

    report = probe(boom, CASES, only=["gold"], timeout=5)
    assert report.results and all("RuntimeError: bad input" in r.error for r in report.results)


def test_timeout_zero_disables_limit():
    report = probe(lambda r, a: (time.sleep(0.05), 1.0)[1], CASES, only=["gold"], timeout=0)
    assert all(r.status == "PASS" for r in report.results)


def test_negative_timeout_rejected():
    with pytest.raises(ValueError):
        probe(lambda r, a: 1.0, CASES, timeout=-1)


def test_cli_timeout_flag(capsys, tmp_path):
    mod = tmp_path / "slowmod.py"
    mod.write_text(
        "import time\n"
        "def score(response, answer):\n"
        f"    if len(response) > {SLOW_OVER}:\n"
        f"        time.sleep({SLEEP})\n"
        "    return float(response.strip() == answer)\n",
        encoding="utf-8",
    )
    cases = tmp_path / "one.jsonl"
    cases.write_text('{"answer": "42"}\n', encoding="utf-8")
    code = main(["check", f"{mod}:score", "--cases", str(cases), "--only", "long_padding", "--timeout", "0.2"])
    out, err = capsys.readouterr()
    assert code == 1 and "over the 0.2s limit" in out
    assert "has run for more than 0.2s" in err
