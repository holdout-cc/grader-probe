# Releasing

Releases are published to PyPI by
[.github/workflows/release.yml](../.github/workflows/release.yml) when a
GitHub release is published. It uses PyPI Trusted Publishing, so no API
token is stored in the repository.

## One-time setup

1. On pypi.org, add a trusted publisher for the project. Before the first
   upload the project does not exist yet, so add it as a *pending* publisher
   under Account settings → Publishing:

   | field | value |
   | --- | --- |
   | PyPI project name | `holdout-grader-probe` |
   | Owner | `holdout-cc` |
   | Repository name | `grader-probe` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

2. On GitHub, create an environment named `pypi` (Settings → Environments).
   Adding required reviewers there makes every upload wait for an approval.

## Each release

1. Set the version in `pyproject.toml` and `src/grader_probe/__init__.py`,
   and move the CHANGELOG entry from "unreleased" to the release date.
2. Tag and publish a GitHub release named `vX.Y.Z`. The workflow checks that
   the tag matches the version, runs the tests, builds the sdist and wheel,
   runs `twine check` and uploads them.
3. Move the Action's major tag so `holdout-cc/grader-probe@v0` users get the
   release:

       git tag -f v0 vX.Y.Z
       git push -f origin v0

To check a build locally:

    python -m pip install build twine
    python -m build
    python -m twine check --strict dist/*
