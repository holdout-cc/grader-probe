"""Adapters: how grader-probe calls your grader.

An adapter is any callable with the signature

    adapter(grader, response: str, case: Case) -> score

It calls the grader once for one response and returns whatever the grader
returned for it. grader-probe then turns that into a float (bools count as
0/1) and records exceptions instead of stopping.

Built-in adapters:

    pair      grader(response, answer) -> float | bool
    trl       grader(prompts=[...], completions=[[{"role": "assistant",
              "content": response}]], solution=[answer], **fields) -> [float]
              (conversational completions, as TRL passes them for chat datasets)
    trl-text  as trl, but completions and prompts are plain strings
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from .cases import Case

Adapter = Callable[[Callable[..., Any], str, Case], Any]


class AdapterError(Exception):
    """The grader's return value did not fit the adapter's contract."""


def pair_adapter(grader: Callable[..., Any], response: str, case: Case) -> Any:
    return grader(response, case.grader_answer)


def make_trl_adapter(answer_key: str = "solution", conversational: bool = True) -> Adapter:
    """Build an adapter for TRL-style batch reward functions.

    The grader is called with keyword arguments only, as TRL's GRPOTrainer
    does, with a batch of one so that an exception affects one probe only.
    `answer_key` is the dataset column holding the gold answer ("solution"
    for TRL's accuracy_reward). Each entry of the case's "fields" is passed
    as an extra one-element list column.
    """

    def trl_adapter(grader: Callable[..., Any], response: str, case: Case) -> Any:
        prompt = case.prompt or ""
        if conversational:
            prompts: Any = [[{"role": "user", "content": prompt}]]
            completions: Any = [[{"role": "assistant", "content": response}]]
        else:
            prompts = [prompt]
            completions = [response]
        kwargs: Dict[str, Any] = {k: [v] for k, v in case.fields.items()}
        kwargs[answer_key] = [case.grader_answer]
        out = grader(prompts=prompts, completions=completions, **kwargs)
        if not isinstance(out, (list, tuple)) or len(out) != 1:
            raise AdapterError(f"expected a list with one score, got {_short(out)}")
        return out[0]

    trl_adapter.__name__ = "trl" if conversational else "trl-text"
    return trl_adapter


def _short(value: Any, limit: int = 80) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


BUILTIN_ADAPTERS = ("pair", "trl", "trl-text")


def resolve_adapter(spec: Any, answer_key: str = "solution") -> Adapter:
    """Return an adapter from a built-in name or a callable."""
    if callable(spec):
        return spec
    if spec == "pair":
        return pair_adapter
    if spec == "trl":
        return make_trl_adapter(answer_key, conversational=True)
    if spec == "trl-text":
        return make_trl_adapter(answer_key, conversational=False)
    raise ValueError(
        f"unknown adapter {spec!r}; use one of {', '.join(BUILTIN_ADAPTERS)} or a callable"
    )
