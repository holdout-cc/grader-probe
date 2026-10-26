"""Steps of the grader-probe GitHub Action (see action.yml at the repository root).

    python action/run.py install   install the user's project and grader-probe
    python action/run.py check     run grader-probe, write the step summary and outputs

Inputs arrive as GP_* environment variables, never interpolated into a shell
command. Standard library only, so it runs on whatever Python the job has.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

DISTRIBUTION = "holdout-grader-probe"
REPOSITORY = "https://github.com/holdout-cc/grader-probe"
FAIL_ON = {
    "flags": "flag",
    "flag": "flag",
    "false-credit": "false-credit",
    "errors": "error",
    "error": "error",
    "never": "never",
}
SHOW = ("all", "flags")
USAGE_ERROR = 2
_RELEASE = re.compile(r"\d+(\.\d+)+((a|b|rc)\d+)?(\.post\d+)?(\.dev\d+)?")


OUTPUTS = (
    "exit-code", "probes", "flagged", "false-credit", "false-rejection", "errors",
    "json-report", "markdown-report", "junit-report",
)


class InputError(Exception):
    pass


def split_args(name: str, value: str) -> List[str]:
    """Split a shell-quoted input such as args or install, as an input error if malformed."""
    try:
        return shlex.split(value)
    except ValueError as exc:
        raise InputError(f"could not parse the {name} input ({exc}): {value}") from None


def split_formats(value: str) -> List[str]:
    """Formats separated by commas or newlines: "boxed, tag:answer" -> ["boxed", "tag:answer"]."""
    return [f.strip() for f in re.split(r"[,\n]", value) if f.strip()]


def fail_on(value: str) -> str:
    key = value.strip().lower() or "flags"
    if key not in FAIL_ON:
        raise InputError(f"fail-on must be one of flags, false-credit, errors, never; got {value!r}")
    return FAIL_ON[key]


def package_spec(version: str, action_path: str) -> str:
    """What to pip-install for grader-probe: the action's own checkout (empty version), a
    PyPI release (a bare version number such as 0.2.0) or a git ref (v0.2.0, main, a SHA)."""
    version = version.strip()
    if not version:
        return action_path
    if _RELEASE.fullmatch(version):
        return f"{DISTRIBUTION}=={version}"
    if not re.fullmatch(r"[\w./-]+", version):
        raise InputError(f"version must be a release number or a git ref, got {version!r}")
    return f"git+{REPOSITORY}@{version}"


def install_commands(env: Mapping[str, str], python: str = sys.executable) -> List[List[str]]:
    pip = [python, "-m", "pip", "install", "--disable-pip-version-check"]
    commands = []
    extra = env.get("GP_INSTALL", "").strip()
    if extra:
        commands.append(pip + split_args("install", extra))
    action_path = env.get("GP_ACTION_PATH") or str(Path(__file__).resolve().parent.parent)
    commands.append(pip + [package_spec(env.get("GP_VERSION", ""), action_path)])
    commands.append([python, "-m", "grader_probe", "--version"])
    return commands


def check_command(env: Mapping[str, str], report_dir: Path, python: str = sys.executable) -> List[str]:
    grader = env.get("GP_GRADER", "").strip()
    cases = env.get("GP_CASES", "").strip()
    if not grader:
        raise InputError("the grader input is required, e.g. grader: mymodule:score")
    if not cases:
        raise InputError("the cases input is required, e.g. cases: tests/grader_cases.jsonl")
    show = env.get("GP_SHOW", "").strip() or "flags"
    if show not in SHOW:
        raise InputError(f"show must be all or flags, got {show!r}")
    cmd = [python, "-m", "grader_probe", "check", grader, "--cases", cases]
    for fmt in split_formats(env.get("GP_FORMAT", "")) or ["plain"]:
        cmd += ["--format", fmt]
    cmd += ["--adapter", env.get("GP_ADAPTER", "").strip() or "pair"]
    cmd += ["--show", show, "--fail-on", fail_on(env.get("GP_FAIL_ON", ""))]
    cmd += [
        "--json", str(report_dir / "report.json"),
        "--markdown", str(report_dir / "report.md"),
        "--junit", str(report_dir / "report.xml"),
    ]
    cmd += split_args("args", env.get("GP_ARGS", ""))
    return cmd


def _fence(text: str) -> str:
    longest = max((len(r) for r in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text.rstrip()}\n{fence}"


def _append(path: Optional[str], text: str) -> None:
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def _set_outputs(path: Optional[str], values: Dict[str, str]) -> None:
    """Write every output, empty unless given, so later steps never see a missing value."""
    _append(path, "".join(f"{k}={values.get(k, '')}\n" for k in OUTPUTS))


def _could_not_run(env: Mapping[str, str], message: str, set_outputs: bool = True) -> int:
    """Report an error that stopped the run: annotation, summary and (unless already set) exit-code=2."""
    if set_outputs:
        _set_outputs(env.get("GITHUB_OUTPUT"), {"exit-code": str(USAGE_ERROR)})
    _append(env.get("GITHUB_STEP_SUMMARY"), f"## grader-probe: could not run\n\n{_fence(message)}\n\n")
    lines = message.strip().splitlines() or [message]
    _annotation("error", lines[-1])
    return USAGE_ERROR


def _annotation(level: str, message: str) -> None:
    message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level} title=grader-probe::{message}")


def run_check(env: Mapping[str, str]) -> int:
    summary = env.get("GITHUB_STEP_SUMMARY")
    try:
        check_command(env, Path("."))  # validate the inputs before creating anything
        report_dir = Path(tempfile.mkdtemp(prefix="grader-probe-", dir=env.get("RUNNER_TEMP") or None))
        cmd = check_command(env, report_dir)
    except InputError as exc:
        return _could_not_run(env, str(exc))
    print("+ grader-probe " + " ".join(shlex.quote(c) for c in cmd[3:]), flush=True)
    child_env = dict(os.environ)
    child_env["PYTHONIOENCODING"] = "utf-8"
    # stdout (the text report) goes straight to the log; stderr is echoed and kept for the summary.
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", env=child_env)
    assert proc.stderr is not None
    stderr_lines = []
    for line in proc.stderr:
        sys.stderr.write(line)
        sys.stderr.flush()
        stderr_lines.append(line)
    code = proc.wait()
    stderr = "".join(stderr_lines)

    paths = {name: report_dir / f"report.{ext}" for name, ext in (("json", "json"), ("markdown", "md"), ("junit", "xml"))}
    outputs = {"exit-code": str(code)}
    data = None
    if paths["json"].is_file():
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        s = data["summary"]
        outputs.update(
            {
                "probes": str(s["probes"]),
                "flagged": str(s["false_credit"] + s["false_rejection"]),
                "false-credit": str(s["false_credit"]),
                "false-rejection": str(s["false_rejection"]),
                "errors": str(s["errors"]),
            }
        )
    for name, path in paths.items():
        outputs[f"{name}-report"] = str(path) if path.is_file() else ""
    _set_outputs(env.get("GITHUB_OUTPUT"), outputs)

    if data is None or not paths["markdown"].is_file():
        _could_not_run(env, stderr.strip() or f"grader-probe exited with code {code}", set_outputs=False)
        return code or USAGE_ERROR
    verdict = "this step fails" if code else "this step passes"
    _append(
        summary,
        paths["markdown"].read_text(encoding="utf-8")
        + f"\nWith `fail-on: {env.get('GP_FAIL_ON', '').strip() or 'flags'}`, {verdict}.\n\n",
    )
    s = data["summary"]
    line = (
        f"{s['false_credit']} false credit, {s['false_rejection']} false rejection, "
        f"{s['errors']} errors in {s['probes']} probes"
    )
    _annotation("error" if code else ("warning" if not s["ok"] else "notice"), line)
    return code


def run_install(env: Mapping[str, str]) -> int:
    """Install step. On failure it sets the outputs itself (exit-code=2, the rest
    empty), because the check step that normally sets them will not run."""
    try:
        commands = install_commands(env)
    except InputError as exc:
        return _could_not_run(env, str(exc))
    for cmd in commands:
        print("+ python " + " ".join(shlex.quote(c) for c in cmd[1:]), flush=True)
        code = subprocess.call(cmd)
        if code:
            shown = "python " + " ".join(shlex.quote(c) for c in cmd[1:])
            return _could_not_run(env, f"installing failed with exit code {code}: {shown}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["install"]:
        return run_install(os.environ)
    if args == ["check"]:
        return run_check(os.environ)
    print("usage: run.py install|check", file=sys.stderr)
    return USAGE_ERROR


if __name__ == "__main__":
    sys.exit(main())
