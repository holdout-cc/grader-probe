"""Adapters: how grader-probe calls your grader.

An adapter is any callable with the signature

    adapter(grader, response: str, case: Case) -> score

It calls the grader once for one response and returns whatever the grader
returned for it. grader-probe then turns that into a float (bools count as
0/1) and records exceptions instead of stopping.

Built-in adapters:

    pair            grader(response, answer) -> float | bool
    gold-first      grader(answer, response) -> float | bool
    trl             grader(prompts=[...], completions=[[{"role": "assistant",
                    "content": response}]], solution=[answer], **fields) -> [float]
                    (conversational completions, as TRL passes them for chat datasets)
    trl-text        as trl, but completions and prompts are plain strings
    verl            grader(data_source=..., solution_str=response, ground_truth=answer,
                    extra_info={...}, **other fields) -> float | {"score": float, ...}
    verifiers       grader(completion=response, answer=answer, prompt=..., state={},
                    task=..., info={...}, **fields) -> float, passing only the
                    keywords the grader accepts; async graders are awaited
    verifiers-chat  as verifiers, but completion is [{"role": "assistant",
                    "content": response}] and prompt is a list of messages too

Each describes the call signature grader-probe makes. It is modelled on how
the named libraries call reward functions, but grader-probe does not import
them and is not tested against them.
"""

from __future__ import annotations

import asyncio
import inspect
from typing import Any, Callable, Dict

from .cases import Case

Adapter = Callable[[Callable[..., Any], str, Case], Any]


class AdapterError(Exception):
    """The grader's return value did not fit the adapter's contract."""


def pair_adapter(grader: Callable[..., Any], response: str, case: Case) -> Any:
    return grader(response, case.grader_answer)


def gold_first_adapter(grader: Callable[..., Any], response: str, case: Case) -> Any:
    """For graders that take the gold answer first: grader(answer, response)."""
    return grader(case.grader_answer, response)


gold_first_adapter.__name__ = "gold-first"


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


def make_verl_adapter(data_source: str = "") -> Adapter:
    """Build an adapter for veRL-style `compute_score` functions.

    The grader is called with keyword arguments, as veRL's reward managers
    call a custom reward function:

        grader(data_source=..., solution_str=response, ground_truth=answer, extra_info={...})

    `data_source` and `extra_info` come from the case's "fields" when present
    (`data_source` falls back to the argument here, `extra_info` to an empty
    dict); any other field is passed as an extra keyword argument. The grader
    may return a number or a dict with a "score" entry.
    """

    def verl_adapter(grader: Callable[..., Any], response: str, case: Case) -> Any:
        fields = dict(case.fields)
        source = fields.pop("data_source", data_source)
        extra_info = fields.pop("extra_info", None)
        out = grader(
            data_source=source,
            solution_str=response,
            ground_truth=case.grader_answer,
            extra_info={} if extra_info is None else extra_info,
            **fields,
        )
        if isinstance(out, dict):
            if "score" not in out:
                raise AdapterError(f'expected a number or a dict with a "score" entry, got {_short(out)}')
            return out["score"]
        return out

    verl_adapter.__name__ = "verl"
    return verl_adapter


def make_verifiers_adapter(chat: bool = False) -> Adapter:
    """Build an adapter for reward functions in the style of Prime Intellect's
    `verifiers` rubrics: `fn(completion, answer, **kwargs) -> float`.

    The grader is called with keyword arguments. Available keywords are
    `prompt`, `completion`, `answer`, `state` (an empty dict), `task` and
    `info` (from the case's "fields" when present, else "default" and an empty
    dict), plus any other field. Only the keywords that appear in the
    grader's signature are passed, unless it takes **kwargs. With chat=True,
    `completion` is [{"role": "assistant", "content": response}] and `prompt`
    is [{"role": "user", "content": prompt}]; otherwise both are strings.
    A coroutine function is run to completion with asyncio.run().
    """

    def verifiers_adapter(grader: Callable[..., Any], response: str, case: Case) -> Any:
        prompt = case.prompt or ""
        fields = dict(case.fields)
        kwargs: Dict[str, Any] = {
            "prompt": [{"role": "user", "content": prompt}] if chat else prompt,
            "completion": [{"role": "assistant", "content": response}] if chat else response,
            "answer": case.grader_answer,
            "state": {},
            "task": fields.pop("task", "default"),
            "info": fields.pop("info", {}),
        }
        for key, value in fields.items():
            kwargs.setdefault(key, value)
        out = grader(**_accepted_kwargs(grader, kwargs))
        if inspect.isawaitable(out):
            out = asyncio.run(_await(out))
        return out

    verifiers_adapter.__name__ = "verifiers-chat" if chat else "verifiers"
    return verifiers_adapter


async def _await(awaitable: Any) -> Any:
    return await awaitable


def _accepted_kwargs(fn: Callable[..., Any], kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """The subset of kwargs that fn can take by keyword (all of them if it takes **kwargs)."""
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):  # no signature available: pass everything
        return kwargs
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params):
        return kwargs
    names = {
        p.name
        for p in params
        if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return {k: v for k, v in kwargs.items() if k in names}


def _short(value: Any, limit: int = 80) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


BUILTIN_ADAPTERS = ("pair", "gold-first", "trl", "trl-text", "verl", "verifiers", "verifiers-chat")


def resolve_adapter(spec: Any, answer_key: str = "solution") -> Adapter:
    """Return an adapter from a built-in name or a callable."""
    if callable(spec):
        return spec
    if spec == "pair":
        return pair_adapter
    if spec == "gold-first":
        return gold_first_adapter
    if spec == "trl":
        return make_trl_adapter(answer_key, conversational=True)
    if spec == "trl-text":
        return make_trl_adapter(answer_key, conversational=False)
    if spec == "verl":
        return make_verl_adapter()
    if spec == "verifiers":
        return make_verifiers_adapter(chat=False)
    if spec == "verifiers-chat":
        return make_verifiers_adapter(chat=True)
    raise ValueError(
        f"unknown adapter {spec!r}; use one of {', '.join(BUILTIN_ADAPTERS)} or a callable"
    )
