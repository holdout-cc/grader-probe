import time

import pytest

from grader_probe import probe
from grader_probe.cli import main

from conftest import CASES

SLOW_OVER = 2000  # responses longer than this make the grader below hang


def slow_on_long_input(response, answer):
    if len(response) > SLOW_OVER:
        time.sleep(30)
    return float(response.strip() == answer)


def test_slow_call_is_reported_as_error():
    start = time.perf_counter()
    report = probe(slow_on_long_input, CASES, only=["long_padding", "gold"], timeout=0.2)
    elapsed = time.perf_counter() - start
    slow = [r for r in report.results if len(r.probe.response) > SLOW_OVER]
    fast = [r for r in report.results if len(r.probe.response) <= SLOW_OVER]
    assert slow and all(r.status == "ERROR" and "did not return within 0.2s" in r.error for r in slow)
    assert fast and all(r.status != "ERROR" for r in fast)
    assert elapsed < 0.2 * len(slow) + 10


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
        "        time.sleep(30)\n"
        "    return float(response.strip() == answer)\n",
        encoding="utf-8",
    )
    code = main(["check", f"{mod}:score", "--cases", str(CASES), "--only", "long_padding", "--timeout", "0.2"])
    out, _ = capsys.readouterr()
    assert code == 1 and "did not return within 0.2s" in out
