# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `--timeout` and `OCTOXLABS_TIMEOUT`: how long to wait for the server.

### Changed

- A permission error says whether the user's role lacks the permission, or the action needs a browser session.

## [0.1.0.dev0] - 2026-12-08

This development release reserves the package name on PyPI.

### Added

- The `octoxlabs` command, and `octox` for short.
- `octoxlabs ping`: check that the instance can be reached and accepts the API token.
- Settings from `OCTOXLABS_URL`, `OCTOXLABS_TOKEN`, `OCTOXLABS_VERIFY_SSL`, `OCTOXLABS_NO_TOKEN_CACHE`,
  `OCTOXLABS_OUTPUT` and `OCTOXLABS_DEBUG`, and the matching options.
- Output as tables, JSON or JSON Lines; JSON by default when the output is not a terminal.
- A distinct exit code for each kind of failure, and a hint with every error.
- An on-disk cache of access tokens, so that commands run in a row stay under the server's limit on token exchanges.
- `--debug` to log HTTP requests to standard error.

[Unreleased]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.1.0.dev0...HEAD
[0.1.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/releases/tag/v0.1.0.dev0
