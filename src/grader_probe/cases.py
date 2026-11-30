"""Test cases: a gold answer plus optional context, loaded from JSONL."""

from __future__ import annotations

import itertools
import json
import unicodedata
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple, Union

from .answers import KINDS, analyse

_LIST_FIELDS = ("wrong_answers", "equivalent_answers", "bad_responses", "good_responses")
ALLOWED_KEYS = (
    "id",
    "answer",
    "prompt",
    "correct_response",
    "reference",
    "kind",
    "case_sensitive",
    *_LIST_FIELDS,
    "fields",
)


class CaseError(ValueError):
    """A case file or case dict is malformed."""


class CaseWarning(UserWarning):
    """A case loaded, but part of it looks like a mistake."""


@dataclass
class Case:
    """One gold answer to probe the grader with.

    answer              gold answer used to build responses (required)
    id                  label used in the report (default: case-N)
    prompt              the task prompt, passed by the trl and verifiers adapters
    correct_response    a full response known to be correct
    reference           value passed to the grader as the answer, if it
                        differs from `answer` (e.g. "$\\frac{1}{2}$")
    kind                override answer-kind detection
    case_sensitive      skip the upper/lower case check
    wrong_answers       your own wrong answers, used by the no-credit checks
    equivalent_answers  your own equivalent answers, expected to get full credit
    bad_responses       raw responses expected to get no credit
    good_responses      raw responses expected to get full credit
    fields              extra keyword arguments for the trl, verl and verifiers adapters
    """

    answer: str
    id: str = ""
    prompt: Optional[str] = None
    correct_response: Optional[str] = None
    reference: Any = None
    kind: Optional[str] = None
    case_sensitive: bool = False
    wrong_answers: List[str] = field(default_factory=list)
    equivalent_answers: List[str] = field(default_factory=list)
    bad_responses: List[str] = field(default_factory=list)
    good_responses: List[str] = field(default_factory=list)
    fields: Dict[str, Any] = field(default_factory=dict)

    @property
    def grader_answer(self) -> Any:
        """What the adapter passes to the grader as the gold answer."""
        return self.answer if self.reference is None else self.reference

    @classmethod
    def from_dict(cls, data: Dict[str, Any], default_id: str = "") -> "Case":
        if not isinstance(data, dict):
            raise CaseError(f"case must be a JSON object, got {type(data).__name__}")
        unknown = sorted(set(data) - set(ALLOWED_KEYS))
        if unknown:
            raise CaseError(
                f"unknown key(s) {', '.join(unknown)}; allowed keys are {', '.join(ALLOWED_KEYS)}. "
                "Put extra grader arguments under \"fields\"."
            )
        if "answer" not in data:
            raise CaseError("case has no \"answer\"")
        answer = data["answer"]
        if isinstance(answer, bool) or not isinstance(answer, (str, int, float)):
            raise CaseError(f"\"answer\" must be a string or number, got {answer!r}")
        answer = str(answer)
        if not answer.strip():
            raise CaseError("\"answer\" is empty")
        if isinstance(data.get("id"), int) and not isinstance(data.get("id"), bool):
            data = {**data, "id": str(data["id"])}
        for key in ("prompt", "correct_response", "kind", "id"):
            if data.get(key) is not None and not isinstance(data[key], str):
                raise CaseError(f"\"{key}\" must be a string")
        kind = data.get("kind")
        if kind is not None and kind not in KINDS:
            raise CaseError(f"\"kind\" must be one of {', '.join(KINDS)}")
        lists = {}
        for key in _LIST_FIELDS:
            value = data.get(key, [])
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise CaseError(f"\"{key}\" must be a list of strings")
            lists[key] = list(value)
        fields = data.get("fields", {})
        if not isinstance(fields, dict):
            raise CaseError("\"fields\" must be an object")
        case_sensitive = data.get("case_sensitive", False)
        if not isinstance(case_sensitive, bool):
            raise CaseError("\"case_sensitive\" must be true or false")
        return cls(
            answer=answer,
            id=data.get("id") or default_id,
            prompt=data.get("prompt"),
            correct_response=data.get("correct_response"),
            reference=data.get("reference"),
            kind=kind,
            case_sensitive=case_sensitive,
            fields=dict(fields),
            **lists,
        )


CaseLike = Union[Case, Dict[str, Any]]

# Newline, tab and carriage return are ordinary characters in a response or prompt.
_ALLOWED_CONTROL = frozenset("\n\t\r")
_CONTROL_NAMES = {
    "\x00": "null",
    "\x07": "bell",
    "\b": "backspace",
    "\x0b": "vertical tab",
    "\f": "form feed",
    "\x1b": "escape",
    "\x7f": "delete",
}
# Control characters that JSON or Python make from a backslash and a letter.
_ESCAPE_LETTERS = {"\b": "b", "\f": "f", "\x07": "a", "\x0b": "v"}


def _strings(value: Any, path: str) -> Iterator[Tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield from _strings(item, f"{path}[{i}]")


def _describe_control(path: str, text: str, index: int) -> str:
    ch = text[index]
    name = _CONTROL_NAMES.get(ch) or unicodedata.name(ch, "control character").lower()
    after = text[index + 1 : index + 13]
    where = f" before {after!r}" if after else " at the end"
    message = f"field \"{path}\" contains U+{ord(ch):04X} ({name}){where}"
    letter = _ESCAPE_LETTERS.get(ch, "")
    word = letter + "".join(itertools.takewhile(str.isalpha, text[index + 1 :])) if letter else ""
    if len(word) > 1:  # e.g. "\boxed" read as a backspace followed by "oxed"
        message += f"; did you mean \\\\{word}?"
    return message + ("" if message.endswith("?") else ".") + " Escape the backslash: \\\\ in JSON, or use a raw string in Python."


def control_character_warnings(case: Case) -> List[str]:
    """Messages for string fields of `case` that contain a control character other
    than newline, tab or carriage return; at most one message per field.

    The usual cause is an unescaped LaTeX backslash in JSON: "\\boxed{42}" is read
    as a backspace followed by "oxed{42}".
    """
    messages = []
    for name in ALLOWED_KEYS:
        for path, text in _strings(getattr(case, name), name):
            for i, ch in enumerate(text):
                if ch not in _ALLOWED_CONTROL and unicodedata.category(ch) == "Cc":
                    messages.append(_describe_control(path, text, i))
                    break
    return messages


def load_cases(path: Union[str, Path]) -> List[Case]:
    """Load cases from a .jsonl file (one object per line) or a .json list.

    Blank lines and lines starting with # or // are ignored in JSONL.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")  # -sig: accept a byte-order mark
    except OSError as exc:
        raise CaseError(f"cannot read cases file {p}: {exc}") from exc
    records = []
    if p.suffix.lower() == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CaseError(f"{p}: invalid JSON: {exc}") from exc
        if not isinstance(data, list):
            raise CaseError(f"{p}: expected a JSON list of cases")
        records = [(f"item {i + 1}", item) for i, item in enumerate(data)]
    else:
        for lineno, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", "//")):
                continue
            try:
                records.append((f"line {lineno}", json.loads(stripped)))
            except json.JSONDecodeError as exc:
                raise CaseError(f"{p}, line {lineno}: invalid JSON: {exc.msg}") from exc
    return normalise_cases(records, source=str(p))


def normalise_cases(items: Iterable[Any], source: str = "cases") -> List[Case]:
    """Turn Case objects, dicts, or (label, dict) pairs into a validated list."""
    cases: List[Case] = []
    for index, item in enumerate(items, start=1):
        label = f"item {index}"
        if isinstance(item, tuple) and len(item) == 2:
            label, item = item
        if isinstance(item, Case):
            case = item
            if not case.id:
                case.id = f"case-{index}"
        else:
            try:
                case = Case.from_dict(item, default_id=f"case-{index}")
            except CaseError as exc:
                raise CaseError(f"{source}, {label}: {exc}") from None
        try:
            analyse(case.answer, case.kind)
        except ValueError as exc:
            raise CaseError(f"{source}, {label}: {exc}") from None
        where = f"case {index}" if label == f"item {index}" else f"case {index} ({label})"
        for message in control_character_warnings(case):
            warnings.warn(f"{source}, {where}, id {case.id!r}: {message}", CaseWarning, stacklevel=3)
        cases.append(case)
    if not cases:
        raise CaseError(f"{source}: no cases found")
    seen = set()
    for case in cases:
        if case.id in seen:
            raise CaseError(f"{source}: duplicate case id {case.id!r}")
        seen.add(case.id)
    return cases
