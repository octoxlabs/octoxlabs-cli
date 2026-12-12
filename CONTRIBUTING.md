# Contributing to octoxlabs-cli

Thanks for helping improve the CLI. Bug reports and pull requests are welcome on
[GitHub](https://github.com/octoxlabs/octoxlabs-cli).

## Development setup

The CLI supports Python 3.11 and newer; develop on the newest release.

```shell
git clone git@github.com:octoxlabs/octoxlabs-cli.git
cd octoxlabs-cli
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
pre-commit install
```

To work on the CLI and the [SDK](https://github.com/octoxlabs/py-octoxlabs) together, install a clone of the SDK into
the same environment with `pip install -e ../py-octoxlabs`.

## Checks

Every pull request runs the same checks as below, on Python 3.11 to 3.14:

```shell
ruff check .            # lint
ruff format .           # format
mypy                    # type check (strict)
pytest --cov            # tests; coverage must stay at or above 95%
```

Tests never reach a real server: HTTP is mocked with [responses](https://github.com/getsentry/responses).

## Design rules

These keep the CLI predictable for scripts and AI agents. A change that breaks one needs a good reason.

- Results go to standard output through `octoxlabs_cli.output`; messages, warnings and errors go to standard error.
- Every format a command supports carries the same data: tables may leave columns out, JSON may not.
- Failures end with an exit code from `octoxlabs_cli.errors.ExitCode`. A code never changes meaning.
- Commands read settings through the run's `State`, never from the environment directly, so that a configuration
  file can be added as one more source.
- Secrets have no command-line option, and never appear in output or logs.
- Every command has a docstring and examples in its `--help`.
- List commands take `--limit`, `--page` and `--all` from `octoxlabs_cli.listing`, fetch pages as they write records, and say
  on standard error when a list is cut short.
- Inventory commands are built by `octoxlabs_cli.commands.inventory.inventory_app` from the `InventorySpec`s in
  `octoxlabs_cli.inventories.SPECS`; a command every inventory has goes there, not into one inventory. Records are
  dynamic: JSON passes them on unchanged. Commands only one inventory has, such as the relations of devices, are
  added to that inventory's group.
- Commands that delete, or change what cannot be changed back, ask through `octoxlabs_cli.prompts.confirm`: at a
  terminal they ask, and without one they need `--yes`.
- Commands that wait for a job show progress only at a terminal, and end with exit code 11 when the job failed and 12
  when the wait timed out.

## Pull requests

1. Open an issue first for anything beyond a small fix, so the change can be discussed.
2. Keep a pull request to one change, with tests for it.
3. Add a line to the `Unreleased` section of [CHANGELOG.md](CHANGELOG.md) for anything users would notice.

## Releasing

Maintainers release from GitHub:

1. Set the version in `src/octoxlabs_cli/_version.py` and move the `Unreleased` changelog entries under it.
2. Merge to `main`.
3. Publish a GitHub release tagged `v<version>`, such as `v0.1.0`. The release workflow builds the package and
   publishes it to PyPI through Trusted Publishing, after a maintainer approves the `pypi` environment.
4. Homebrew follows about a day later: Homebrew takes a release only once it is a day old. The `autobump` workflow of
   [octoxlabs/homebrew-tap](https://github.com/octoxlabs/homebrew-tap), which runs every six hours, then opens a
   pull request that moves the formula to the new stable version, and publishes it once the tap's tests pass. If
   they fail, the pull request stays open and `autobump` fails: fix the formula there, then add the `pr-pull` label
   by hand.
