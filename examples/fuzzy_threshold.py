"""Example of a BROKEN grader: fuzzy string match above a similarity threshold.

It takes the last \\boxed{...} (or the whole response if there is none) and
gives credit when it is "close enough" to the gold.

Run: grader-probe check examples/fuzzy_threshold.py:score --cases examples/cases.jsonl --format boxed
"""

import re
from difflib import SequenceMatcher

BOXED = re.compile(r"\\boxed\{([^}]*)\}")
THRESHOLD = 0.7


def score(response: str, answer: str) -> float:
    boxes = BOXED.findall(response)
    text = boxes[-1] if boxes else response
    ratio = SequenceMatcher(None, text.strip().lower(), answer.strip().lower()).ratio()
    return 1.0 if ratio >= THRESHOLD else 0.0
