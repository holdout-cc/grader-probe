"""Classify gold answers and derive equivalent and wrong forms of them.

Everything here is deliberately conservative. A generated "equivalent" form
must be mathematically or textually the same answer, and a generated "wrong"
form must be plainly different. When a safe form cannot be produced, the
helpers return nothing rather than guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from typing import List, Optional, Tuple

KINDS = ("integer", "decimal", "fraction", "choice", "text", "math")
NUMERIC_KINDS = ("integer", "decimal", "fraction")

_INT = re.compile(r"[-+]?\d+")
_INT_COMMAS = re.compile(r"[-+]?\d{1,3}(?:,\d{3})+")
_DEC = re.compile(r"[-+]?\d*\.\d+")
_SLASH_FRAC = re.compile(r"([-+]?)(\d+)\s*/\s*(\d+)")
_LATEX_FRAC = re.compile(r"([-+]?)\\[dt]?frac\{\s*(\d+)\s*\}\{\s*(\d+)\s*\}")
_CHOICE = re.compile(r"[A-Z]")
_MATH_CHARS = re.compile(r"[\\^_{}=$]")
_EXPR = re.compile(r"[\w\s+\-*/().,]*\d[\w\s+\-*/().,]*")
_OPERATOR = re.compile(r"[+\-*/()]")

_TEXT_POOL = ("giraffe", "Tuesday", "purple", "Neptune", "seventeen")
_INFINITY = ("infty", "∞", "infinity")


def clean_answer(answer: str) -> str:
    """Strip whitespace and math delimiters that wrap the whole answer."""
    a = answer.strip()
    for left, right in (("$$", "$$"), ("$", "$"), ("\\(", "\\)"), ("\\[", "\\]")):
        if len(a) > len(left) + len(right) and a.startswith(left) and a.endswith(right):
            a = a[len(left) : len(a) - len(right)].strip()
            break
    return a


def parse_number(text: str) -> Optional[Fraction]:
    """Parse an integer, decimal, comma-grouped integer or simple fraction.

    Returns an exact Fraction, or None if the text is not one of those forms.
    """
    t = clean_answer(text)
    if _INT.fullmatch(t):
        return Fraction(int(t))
    if _INT_COMMAS.fullmatch(t):
        return Fraction(int(t.replace(",", "")))
    if _DEC.fullmatch(t):
        return Fraction(Decimal(t))
    m = _SLASH_FRAC.fullmatch(t) or _LATEX_FRAC.fullmatch(t)
    if m and int(m.group(3)) != 0:
        value = Fraction(int(m.group(2)), int(m.group(3)))
        return -value if m.group(1) == "-" else value
    return None


def classify(answer: str) -> str:
    """Return one of KINDS for a cleaned gold answer."""
    a = clean_answer(answer)
    if _INT.fullmatch(a) or _INT_COMMAS.fullmatch(a):
        return "integer"
    if _DEC.fullmatch(a):
        return "decimal"
    m = _SLASH_FRAC.fullmatch(a) or _LATEX_FRAC.fullmatch(a)
    if m and int(m.group(3)) != 0:
        return "fraction"
    if _CHOICE.fullmatch(a):
        return "choice"
    if _MATH_CHARS.search(a):
        return "math"
    if _EXPR.fullmatch(a) and _OPERATOR.search(a):
        return "math"
    return "text"


@dataclass(frozen=True)
class AnswerInfo:
    """A gold answer plus what grader-probe knows about its shape."""

    text: str
    kind: str
    value: Optional[Fraction] = None
    notation: Optional[str] = None  # "slash" or "latex" for fractions
    commas: bool = False  # integer written with thousands separators


def analyse(answer: str, kind: Optional[str] = None) -> AnswerInfo:
    text = clean_answer(answer)
    if not text:
        raise ValueError("answer is empty")
    detected = classify(text)
    if kind is None:
        kind = detected
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {', '.join(KINDS)}")
    value = None
    notation = None
    if kind in NUMERIC_KINDS:
        if detected != kind:
            raise ValueError(f"answer {text!r} does not look like kind {kind!r} (detected {detected!r})")
        value = parse_number(text)
        if kind == "fraction":
            notation = "slash" if "/" in text else "latex"
    return AnswerInfo(
        text=text,
        kind=kind,
        value=value,
        notation=notation,
        commas=kind == "integer" and "," in text,
    )


def _slash(v: Fraction) -> str:
    return f"{v.numerator}/{v.denominator}"


def _latex(v: Fraction) -> str:
    sign = "-" if v < 0 else ""
    return f"{sign}\\frac{{{abs(v.numerator)}}}{{{v.denominator}}}"


def fraction_to_decimal(v: Fraction, max_places: int = 6) -> Optional[str]:
    """Exact decimal string for v, or None if it does not terminate quickly."""
    d = v.denominator
    twos = fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        return None
    places = max(twos, fives)
    if places == 0 or places > max_places:
        return None
    n = v.numerator * 10**places // v.denominator
    sign = "-" if n < 0 else ""
    digits = str(abs(n)).rjust(places + 1, "0")
    return f"{sign}{digits[:-places]}.{digits[-places:]}"


def render_like(info: AnswerInfo, value: Fraction) -> str:
    """Write a number in the same style as the gold answer."""
    if info.kind == "integer":
        n = int(value)
        return f"{n:,}" if info.commas else str(n)
    if info.kind == "decimal":
        places = len(info.text.split(".", 1)[1])
        with localcontext() as ctx:
            ctx.prec = 60
            exact = Decimal(value.numerator) / Decimal(value.denominator)
        return format(exact, f".{places}f")
    if info.kind == "fraction":
        if value.denominator == 1:
            return str(value.numerator)
        return _slash(value) if info.notation == "slash" else _latex(value)
    raise ValueError(f"not a numeric answer: {info.text!r}")


def _overlaps(a: str, b: str) -> bool:
    a, b = a.casefold(), b.casefold()
    return a in b or b in a


def wrong_answers(info: AnswerInfo, count: int = 2) -> List[str]:
    """Plainly wrong answers of the same general shape as the gold."""
    out: List[str] = []
    if info.kind in NUMERIC_KINDS:
        assert info.value is not None
        for k in range(1, count + 1):
            out.append(render_like(info, info.value + k))
    elif info.kind == "choice":
        letters = [c for c in "ABCDEFGHIJ" if c != info.text]
        out.extend(letters[:count])
    elif info.kind == "math" and not any(s in info.text.lower() for s in _INFINITY):
        for k in range(1, count + 1):
            out.append(f"{info.text} + {k}")
    else:
        pool = list(_TEXT_POOL) if info.kind == "text" else ["0", "1", "2", "3"]
        out.extend([w for w in pool if not _overlaps(w, info.text)][:count])
    return out


def superstring_wrong(info: AnswerInfo) -> Optional[str]:
    """A wrong number whose text contains the gold, e.g. 14 for gold 4."""
    if info.kind not in NUMERIC_KINDS or info.notation == "latex":
        return None
    t = info.text
    if t[0] == "-":
        # Extend at the end so the minus sign stays part of the match: -4 -> -41.
        candidate = t + (",001" if info.commas else "1")
    else:
        candidate = "1" + t.lstrip("+")
    value = parse_number(candidate)
    if value is None or value == info.value or t.lstrip("+") not in candidate:
        return None
    return candidate


def _checked(info: AnswerInfo, text: str, value: Fraction) -> Optional[str]:
    """`text` if it parses to `value` and `value` differs from the gold, else None."""
    if value == info.value or parse_number(text) != value:
        return None
    return text


def below_wrong(info: AnswerInfo) -> Optional[str]:
    """Gold - 1 in the gold's style, a wrong answer on the other side of the gold."""
    if info.kind not in NUMERIC_KINDS or info.value is None:
        return None
    value = info.value - 1
    return _checked(info, render_like(info, value), value)


def negated(info: AnswerInfo) -> Optional[str]:
    """The gold with its sign flipped, in the gold's style; None for zero and non-numbers."""
    if info.kind not in NUMERIC_KINDS or not info.value:
        return None
    return _checked(info, render_like(info, -info.value), -info.value)


def scaled(info: AnswerInfo, factor: Fraction) -> Optional[str]:
    """The gold times `factor`, written exactly; None for zero and non-numbers."""
    if info.kind not in NUMERIC_KINDS or not info.value:
        return None
    value = info.value * factor
    if info.kind == "fraction":
        text: Optional[str] = render_like(info, value)
    elif value.denominator == 1:
        text = f"{int(value):,}" if info.commas else str(int(value))
    else:
        text = fraction_to_decimal(value, max_places=64)
    return None if text is None else _checked(info, text, value)


_INTERVAL = re.compile(r"([\[(])(\s*[^\[\](),]+?\s*),(\s*[^\[\](),]+?\s*)([\])])")
_FLIP = {"(": "[", "[": "(", ")": "]", "]": ")"}
_CLOSE = {"(": ")", "[": "]"}


def _infinite(endpoint: str) -> bool:
    e = endpoint.lower()
    return any(s in e for s in _INFINITY) or e.strip().lstrip("+-") in ("inf", "oo")


def interval_variants(text: str) -> List[Tuple[str, str]]:
    """For a two-endpoint interval such as (1, 3]: the left and then the right bracket
    flipped, [1, 3] and (1, 3), and the endpoints swapped, (3, 1]. Empty for anything else.

    Both brackets are never flipped together: (1, 2) and [1, 2] can both be written for
    a pair of values, but a half-open interval is never the same answer as either. For
    the same reason the endpoints are swapped only when the gold is plainly an interval
    (its brackets differ, or an endpoint is infinite): [1, 2] may be a list of solutions
    in any order. A bracket next to an infinite endpoint is not flipped either: [0, oo] is
    a notation slip that symbolic checkers such as SymPy read as [0, oo).
    """
    m = _INTERVAL.fullmatch(text.strip())
    if not m or not m.group(2).strip() or not m.group(3).strip():
        return []
    left, a, b, right = m.groups()
    # Equal endpoints ((1, 1), [1, 1), [1, 1.0)) or reversed ones ((3, 1]) make an empty
    # or single-point set, and flipping a bracket can give the same set. Skip them.
    if a.strip() == b.strip():
        return []
    lo, hi = parse_number(a), parse_number(b)
    if lo is not None and hi is not None and lo >= hi:
        return []
    out = []
    if not _infinite(a):
        out.append(("left", f"{_FLIP[left]}{a},{b}{right}"))
    if not _infinite(b):
        out.append(("right", f"{left}{a},{b}{_FLIP[right]}"))
    plainly_interval = _CLOSE[left] != right or _infinite(a) or _infinite(b)
    if plainly_interval:
        space = " " if b[:1].isspace() else ""
        out.append(("swapped", f"{left}{b.strip()},{space}{a.strip()}{right}"))
    return out


_BOOLEANS = {"yes": "no", "no": "yes", "true": "false", "false": "true"}


def opposite_boolean(text: str) -> Optional[str]:
    """"no" for "yes", "False" for "True" (same capitalisation); None for other answers."""
    word = text.strip()
    if word.endswith("."):
        word = word[:-1].rstrip()
    opposite = _BOOLEANS.get(word.casefold())
    if opposite is None:
        return None
    if len(word) > 1 and word.isupper():
        return opposite.upper()
    return opposite.capitalize() if word[:1].isupper() else opposite


def numeric_variants(info: AnswerInfo) -> List[Tuple[str, str]]:
    """Equivalent spellings of a numeric gold, each verified to be equal."""
    if info.kind not in NUMERIC_KINDS or info.value is None:
        return []
    v = info.value
    out: List[Tuple[str, str]] = []
    if info.kind == "integer":
        n = int(v)
        if abs(n) >= 1000:
            out.append(("no-commas", str(n)) if info.commas else ("commas", f"{n:,}"))
        out.append(("trailing-zero", f"{n}.0"))
    elif info.kind == "decimal":
        out.append(("trailing-zero", info.text + "0"))
        if v.denominator == 1:
            out.append(("integer", str(v.numerator)))
        elif v.denominator <= 16:
            out.append(("slash-fraction", _slash(v)))
            out.append(("latex-fraction", _latex(v)))
    else:
        if v.denominator == 1:
            out.append(("integer", str(v.numerator)))
        else:
            if info.notation == "slash":
                out.append(("latex-fraction", _latex(v)))
            else:
                out.append(("slash-fraction", _slash(v)))
            dec = fraction_to_decimal(v)
            if dec is not None:
                out.append(("decimal", dec))
    checked = []
    for name, text in out:
        if text != info.text and parse_number(text) == v:
            checked.append((name, text))
    return checked
