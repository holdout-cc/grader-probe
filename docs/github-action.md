# GitHub Action

The repository is also a composite GitHub Action. It sets up Python,
installs grader-probe and your project, runs `grader-probe check`, writes the
Markdown report to the job's step summary and fails the step according to
`fail-on`. It uploads nothing unless you add an upload step.

```yaml
- uses: actions/checkout@v4
- uses: holdout-cc/grader-probe@main   # @v0 once the first release is out
  with:
    grader: my_project/rewards.py:accuracy_reward
    cases: tests/grader_cases.jsonl
    format: boxed
```

A complete workflow is in
[examples/github-workflow.yml](../examples/github-workflow.yml).

## Inputs

| input | default | meaning |
| --- | --- | --- |
| `grader` | required | grader to test: `MODULE:FUNC` or `PATH.py:FUNC`, relative to `working-directory` |
| `cases` | required | cases file (`.jsonl`, or a `.json` list) |
| `format` | `plain` | answer format(s), separated by commas or newlines: `boxed`, `tag:answer, hash`, ... |
| `adapter` | `pair` | `pair`, `gold-first`, `trl`, `trl-text`, `verl`, `verifiers`, `verifiers-chat` or `MODULE:FUNC` |
| `show` | `flags` | rows printed to the job log: `all` or `flags`. The step summary lists flagged rows only |
| `fail-on` | `flags` | `flags` (any flag or grader error), `false-credit` (false credit or grader errors), `errors` (grader errors only) or `never` |
| `args` | | extra arguments for `grader-probe check`, e.g. `--disable long_padding --timeout 30` |
| `python-version` | `3.12` | Python to set up with `actions/setup-python`; empty to use the Python already on `PATH` (and the packages installed in it) |
| `install` | | extra `pip install` arguments for your project and the grader's dependencies, e.g. `-e .` or `-r requirements.txt` |
| `version` | | grader-probe to install. Empty installs the action's own checkout; a release number such as `0.2.0` installs that release from PyPI; anything else (`main`, a commit SHA, or a release tag such as `v0.2.0` once there is one) installs that git ref |
| `working-directory` | `.` | directory to run in |

The reports are written to `$RUNNER_TEMP`; do not pass `--json`,
`--markdown` or `--junit` in `args`.

With `python-version: ""`, packages are installed into whatever Python is on
`PATH`. On a runner's system Python that can fail with "externally managed
environment"; set up Python first (with `actions/setup-python` or a virtual
environment) or keep the default.

## Outputs

| output | meaning |
| --- | --- |
| `exit-code` | `0` pass, `1` fail under `fail-on`, `2` could not run: an invalid input, a grader, adapter or cases file that could not be loaded, or a failed install step (bad `install` quoting, or `pip install` failing). On `2` every other output is empty, and the step summary says why |
| `probes` | number of probes run |
| `flagged` | false credit plus false rejection |
| `false-credit` | wrong responses the grader rewarded |
| `false-rejection` | correct responses the grader penalised |
| `errors` | probes where the grader raised or returned a non-number |
| `json-report`, `markdown-report`, `junit-report` | paths of the reports, for an upload or a test-report step |

For example, to keep the reports as a build artifact:

```yaml
- uses: holdout-cc/grader-probe@main   # @v0 once the first release is out
  id: probe
  with:
    grader: rewards.py:score
    cases: grader_cases.jsonl
- uses: actions/upload-artifact@v4
  if: always() && steps.probe.outputs.json-report != ''
  with:
    name: grader-probe-report
    path: ${{ steps.probe.outputs.json-report }}
```

`junit-report` can be passed to any test-report action that reads JUnit XML.
Each probe is a test case, flags are failures and grader exceptions are
errors.

## Adopting it on a grader with known problems

Start with `fail-on: never` to see the report without failing the build, or
`fail-on: errors` to fail only when the grader crashes. Turn off checks that
do not apply with `args: --disable case,long_padding`, then move to
`fail-on: flags` once the report is clean.

## Versions

There is no release yet, so the examples here use `@main`, which follows
the default branch. Pin a commit SHA for fully reproducible runs.

The first release will add two kinds of tag: release tags such as `v0.2.0`,
and a moving `v0` tag that points at the latest 0.x release, so you get fixes
without editing the workflow. Once they exist, use `@v0`, or a release tag or
commit SHA to pin. By default the action installs grader-probe from its own
checkout, so the version you pin is the version that runs, whether or not it
is on PyPI.

Maintainers: see [releasing.md](releasing.md) for moving the `v0` tag.

## Running the same check locally

The action runs this command, so you can reproduce a CI result with:

    grader-probe check my_project/rewards.py:accuracy_reward --cases tests/grader_cases.jsonl \
        --format boxed --show flags --markdown report.md --junit report.xml
