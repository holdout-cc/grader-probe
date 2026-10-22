"""Example of a careful grader for \\boxed{} answers.

Rules:
  * the answer must be in \\boxed{...} (nested braces are handled);
  * if the response has several boxed answers, they must all agree;
  * numbers are compared as exact values (1,000 = 1000, 0.5 = 1/2 = \\frac{1}{2});
  * plain-word answers are compared without regard to case;
  * other answers are compared as strings after removing spaces, \\text{},
    $ signs and a trailing full stop.

Run: grader-probe check examples/strict.py:score --cases examples/cases.jsonl --format boxed
"""

import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import List, Optional

WORDS = re.compile(r"[A-Za-z][A-Za-z .'-]*")
THOUSANDS = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?")
PLAIN_NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)")
SLASH = re.compile(r"(-?\d+)/(\d+)")
FRAC = re.compile(r"(-?)\\[dt]?frac\{(\d+)\}\{(\d+)\}")
TEXT_CMD = re.compile(r"\\(?:text|textbf|mathrm|mbox)\{([^{}]*)\}")


def boxed_answers(response: str) -> List[str]:
    """Contents of every \\boxed{...}, with balanced braces."""
    out = []
    start = 0
    while True:
        i = response.find("\\boxed{", start)
        if i < 0:
            return out
        j = i + len("\\boxed{")
        depth = 1
        k = j
        while k < len(response) and depth:
            if response[k] == "{":
                depth += 1
            elif response[k] == "}":
                depth -= 1
            k += 1
        if depth:  # unbalanced: ignore the rest
            return out
        out.append(response[j : k - 1])
        start = k


def normalise(text: str) -> str:
    t = TEXT_CMD.sub(r"\1", text)
    t = t.replace("$", "").replace("\\left", "").replace("\\right", "")
    t = t.replace("\\!", "").replace("\\,", "").replace("\\ ", " ")
    t = t.strip().rstrip(".").strip()
    return t


def to_number(text: str) -> Optional[Fraction]:
    t = text.replace(" ", "")
    try:
        if THOUSANDS.fullmatch(t):
            return Fraction(Decimal(t.replace(",", "")))
        if PLAIN_NUMBER.fullmatch(t):
            return Fraction(Decimal(t))
    except InvalidOperation:
        return None
    m = SLASH.fullmatch(t)
    if m and int(m.group(2)) != 0:
        return Fraction(int(m.group(1)), int(m.group(2)))
    m = FRAC.fullmatch(t)
    if m and int(m.group(3)) != 0:
        value = Fraction(int(m.group(2)), int(m.group(3)))
        return -value if m.group(1) else value
    return None


def canonical(text: str) -> str:
    t = normalise(text)
    number = to_number(t)
    if number is not None:
        return f"num:{number}"
    if WORDS.fullmatch(t):
        return "word:" + " ".join(t.casefold().split())
    return "expr:" + "".join(t.split())


def score(response: str, answer: str) -> float:
    boxes = boxed_answers(response)
    if not boxes:
        return 0.0
    finals = {canonical(b) for b in boxes}
    if len(finals) != 1:  # several different final answers: no credit
        return 0.0
    predicted = boxes[-1]
    if not normalise(predicted):
        return 0.0
    return 1.0 if canonical(predicted) == canonical(answer) else 0.0
