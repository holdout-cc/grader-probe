"""Import a grader, adapter or plugin from a "module:attr" or "path.py:attr" spec."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any


class LoadError(Exception):
    pass


def _looks_like_path(module: str) -> bool:
    return module.endswith(".py") or "/" in module or "\\" in module


def load_module(module: str) -> ModuleType:
    """Import a module by dotted name or by file path.

    The current directory is put on sys.path first, so `mymodule` works from
    the project root. A file path's own directory is put on sys.path too, so
    the file can import its neighbours.
    """
    cwd = str(Path.cwd())
    if cwd not in sys.path:
        sys.path.insert(0, cwd)
    if _looks_like_path(module):
        path = Path(module).resolve()
        if not path.is_file():
            raise LoadError(f"no such file: {module}")
        parent = str(path.parent)
        if parent not in sys.path:
            sys.path.insert(0, parent)
        name = f"_grader_probe_target_{path.stem}_{abs(hash(str(path))):x}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise LoadError(f"cannot import {module}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception as exc:
            sys.modules.pop(name, None)
            raise LoadError(f"importing {module} failed: {type(exc).__name__}: {exc}") from exc
        return mod
    try:
        return importlib.import_module(module)
    except Exception as exc:
        raise LoadError(f"importing {module} failed: {type(exc).__name__}: {exc}") from exc


def load_object(spec: str) -> Any:
    """Load `module:attr` (attr may be dotted, e.g. `mod:Grader.score`)."""
    module, sep, attr = spec.rpartition(":")
    # A one-letter module part is a drive letter, so "X:grader.py" alone is not a spec.
    if not sep or not module or not attr or (len(module) == 1 and module.isalpha()):
        raise LoadError(f"expected MODULE:NAME or PATH.py:NAME, got {spec!r}")
    obj: Any = load_module(module)
    for part in attr.split("."):
        try:
            obj = getattr(obj, part)
        except AttributeError:
            raise LoadError(f"{module} has no attribute {attr!r}") from None
    return obj
