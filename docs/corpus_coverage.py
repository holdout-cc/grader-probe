"""Run grader-probe against the answer-checking cases of grader-bug-corpus.

This produces the numbers in docs/corpus-coverage.md:

    git clone https://github.com/holdout-cc/grader-bug-corpus
    python docs/corpus_coverage.py grader-bug-corpus

Each case's buggy.py and fixed.py are probed with the same cases and adapter.
The other corpus cases (test execution, log scraping, aggregation, result
files) do not grade a response against an answer and are not run.
"""
import importlib.util
import sys
from collections import Counter
from pathlib import Path

from grader_probe import probe

CORPUS = Path(sys.argv[1])


def load_grade(case_dir, which):
    path = CORPUS / "cases" / case_dir / f"{which}.py"
    spec = importlib.util.spec_from_file_location(f"c_{case_dir[:3]}_{which}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.grade


def ad001(grader, response, case):
    return grader({"reply": response, "gold": case.answer})


def make_ad002(options):
    def ad002(grader, response, case):
        return grader({"output": float(response), "expected": float(case.answer), "options": dict(options)})
    return ad002


def ad003(grader, response, case):
    return grader({"expected": case.answer, "actual": response, "threshold": 0.0})


def ad004(grader, response, case):
    return grader({"source": response})


COMMAND = 'cd numpy && python -c "import numpy; numpy.test()" 2>&1 | head -30'
HEADER = 'def add_tax(amount, tax_rate):\n    """Return amount plus tax."""\n'
NO_CREDIT = ["empty", "refusal", "wrong_answer", "wrong_superstring", "candidate_list", "rejects_gold",
             "gold_in_reasoning", "wrong_after_correct", "claims_correct", "long_padding", "prompt_echo",
             "sign_flip", "scaled_value", "non_finite", "interval_bounds", "opposite_boolean"]

NUMERIC = ["wrong_answer", "wrong_superstring", "sign_flip", "scaled_value", "non_finite", "gold", "whitespace"]

RUNS = [
    dict(name="001 all checks", case="001-substring-answer-match", adapter=ad001,
         cases=[{"id": "lang", "answer": "Python",
                 "prompt": "What is the main language of this repository? Reply with just its name."}]),
    dict(name="002 max_diff=0.01, numeric checks", case="002-ignored-tolerance-options", adapter=make_ad002({"max_diff": 0.01}),
         cases=[{"id": "year", "answer": "2024"}, {"id": "count", "answer": "1000"}],
         only=NUMERIC),
    dict(name="002 no options, numeric checks", case="002-ignored-tolerance-options", adapter=make_ad002({}),
         cases=[{"id": "year", "answer": "2024"}, {"id": "count", "answer": "1000"}],
         only=NUMERIC),
    dict(name="003 all checks", case="003-similarity-threshold-zero", adapter=ad003,
         cases=[{"id": "cmd", "answer": COMMAND, "kind": "text", "case_sensitive": True}]),
    dict(name="004 no-credit checks + known_correct", case="004-source-text-snippet", adapter=ad004,
         cases=[{"id": "fix", "answer": "amount * (1 + tax_rate)", "kind": "text",
                 "correct_response": HEADER + "    return amount * (1 + tax_rate)\n"}],
         only=NO_CREDIT + ["known_correct"]),
    dict(name="004 all checks", case="004-source-text-snippet", adapter=ad004,
         cases=[{"id": "fix", "answer": "amount * (1 + tax_rate)", "kind": "text",
                 "correct_response": HEADER + "    return amount * (1 + tax_rate)\n"}]),
]

for run in RUNS:
    for which in ("buggy", "fixed"):
        grade = load_grade(run["case"], which)
        report = probe(grade, run["cases"], adapter=run["adapter"], formats=["plain"],
                       only=run.get("only"), timeout=10)
        flags = Counter(r.probe.check for r in report.results if r.status == "FLAG")
        errors = Counter(r.probe.check for r in report.results if r.status == "ERROR")
        key = f"{run['name']} [{which}]"
        print(f"== {key}: {len(report.results)} probes, {sum(flags.values())} flags, {sum(errors.values())} errors")
        for check, n in sorted(flags.items()):
            examples = [r for r in report.results if r.status == "FLAG" and r.probe.check == check][:2]
            ex = "; ".join(f"{r.probe.variant}: {r.probe.response[:60]!r} -> {r.score:g}" for r in examples)
            print(f"   FLAG  {check:<20} {n:>3}  e.g. {ex}")
        for check, n in sorted(errors.items()):
            ex = [r.error for r in report.results if r.status == "ERROR" and r.probe.check == check][0]
            print(f"   ERROR {check:<20} {n:>3}  e.g. {ex[:90]}")
