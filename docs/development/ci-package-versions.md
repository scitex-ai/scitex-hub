# Package versions in CI

Pull requests test with fixed versions: `.github/ci/constraints.txt` names one
version for every package the Hub installs, for Python 3.11 to 3.13. A package
release therefore cannot turn a pull request red. The file is generated; do not
edit it by hand.

| You want to | Do |
|---|---|
| raise a floor or add a dependency in `pyproject.toml` | edit it, then `make ci-versions` |
| raise a version pinned in `Dockerfile.prod` | edit the pin, then `make ci-versions` |
| test with a newer version of another package | `make ci-versions RAISE="scitex-ui scitex-cards"` |
| raise everything that production does not pin | `make ci-versions RAISE=--all` |
| install the same versions locally | `UV_CONSTRAINT=.github/ci/constraints.txt uv pip install -e ".[all,dev]"` |

Commit the changed file with your change. The command needs `uv`. A version
published minutes ago can be missing from the runners' index cache for up to
ten minutes; rerun the job then.

Production keeps its own pins in `Dockerfile.prod`, and the command copies them:
what CI tests is what the image ships.
`tests/deployment/test_ci_versions_match_production.py` fails when the two
differ, or when `pyproject.toml` asks for more than the file offers. Exceptions
stand with their reason in `NOT_FOLLOWED` in `.github/ci/raise_constraints.py`.

## News in packages

`.github/workflows/newest-packages.yml` installs the newest versions once a
day, runs the full test matrix and the project-creation test on `develop`, and
keeps one issue, "The Hub's tests fail with the newest packages", with the
failing tests and the packages that differ. It closes the issue when the run is
green again. Start it by hand with `gh workflow run newest-packages.yml`.

## A new workflow

Every step that installs the Hub or one of our packages sets the file in its
`env`: `UV_CONSTRAINT` for `uv pip install`, `PIP_CONSTRAINT` for `pip install`.
`tests/config/test_ci_installs_fixed_versions.py` checks this.
