"""Example of a BROKEN grader: takes the first \\boxed{...}, else the first number.

Run: grader-probe check examples/first_match_regex.py:score --cases examples/cases.jsonl --format boxed
"""

import re

BOXED = re.compile(r"\\boxed\{([^}]*)\}")
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def score(response: str, answer: str) -> float:
    m = BOXED.search(response) or NUMBER.search(response)
    if m is None:
        return 0.0
    extracted = m.group(1) if m.re is BOXED else m.group(0)
    return 1.0 if extracted.strip() == answer.strip() else 0.0
