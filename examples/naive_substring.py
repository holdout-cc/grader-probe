"""Example of a BROKEN grader: credit if the gold string appears anywhere.

Run: grader-probe check examples/naive_substring.py:score --cases examples/cases.jsonl
"""


def score(response: str, answer: str) -> float:
    return 1.0 if answer.strip() in response else 0.0
