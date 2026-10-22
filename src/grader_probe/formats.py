"""Answer formats: how a final answer is written in a response.

A format tells grader-probe how the grader expects to find the final answer,
so that generated responses exercise the grader's logic rather than being
rejected for a missing wrapper.

    plain          the whole response is the answer            42
    boxed          LaTeX box                                   \\boxed{42}
    tag[:NAME]     XML-style tag, default <answer>             <answer>42</answer>
    hash           GSM8K-style final line                      #### 42
    line[:PREFIX]  labelled final line, default "Answer"       Answer: 42
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

FORMAT_KINDS = ("plain", "boxed", "tag", "hash", "line")
_TAG_NAME = re.compile(r"[A-Za-z_][\w.-]*")


@dataclass(frozen=True)
class AnswerFormat:
    kind: str
    arg: str = ""

    @property
    def name(self) -> str:
        default = {"tag": "answer", "line": "Answer"}.get(self.kind, "")
        if self.arg and self.arg != default:
            return f"{self.kind}:{self.arg}"
        return self.kind

    @property
    def inline(self) -> bool:
        """True if the answer can sit inside a sentence."""
        return self.kind in ("plain", "boxed", "tag")

    def final(self, answer: str) -> str:
        """The answer written the way the grader expects to find it."""
        if self.kind == "plain":
            return answer
        if self.kind == "boxed":
            return "\\boxed{" + answer + "}"
        if self.kind == "tag":
            return f"<{self.arg}>{answer}</{self.arg}>"
        if self.kind == "hash":
            return f"#### {answer}"
        if self.kind == "line":
            return f"{self.arg}: {answer}"
        raise AssertionError(self.kind)

    def sentence(self, answer: str) -> Optional[str]:
        """A short natural response ending in the answer, or None for plain."""
        if self.kind == "plain":
            return None
        if self.inline:
            return f"After working through the problem, the final answer is {self.final(answer)}."
        return f"I worked through the problem step by step.\n{self.final(answer)}"


def parse_format(spec: str) -> AnswerFormat:
    """Parse a format spec such as "boxed", "tag:final" or "line:Final answer"."""
    kind, _, arg = spec.strip().partition(":")
    kind = kind.strip().lower()
    arg = arg.strip()
    if kind not in FORMAT_KINDS:
        raise ValueError(f"unknown format {spec!r}; expected one of {', '.join(FORMAT_KINDS)}")
    if kind == "tag":
        arg = arg or "answer"
        if not _TAG_NAME.fullmatch(arg):
            raise ValueError(f"invalid tag name {arg!r}")
    elif kind == "line":
        arg = arg or "Answer"
    elif arg:
        raise ValueError(f"format {kind!r} takes no argument")
    return AnswerFormat(kind, arg)
