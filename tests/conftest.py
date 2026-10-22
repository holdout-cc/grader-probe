from pathlib import Path

import pytest

from grader_probe.loader import load_object

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
CASES = EXAMPLES / "cases.jsonl"


def example(name: str):
    return load_object(f"{EXAMPLES / name}.py:score")


@pytest.fixture
def cases_path() -> Path:
    return CASES
