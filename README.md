# Octox Labs CLI

[![PyPI](https://img.shields.io/pypi/v/octoxlabs-cli)](https://pypi.org/project/octoxlabs-cli/)
[![Python](https://img.shields.io/pypi/pyversions/octoxlabs-cli)](https://pypi.org/project/octoxlabs-cli/)
[![CI](https://github.com/octoxlabs/octoxlabs-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/octoxlabs/octoxlabs-cli/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

`octoxlabs` works with the [Octox Labs](https://www.octoxlabs.com) Cyber Asset Attack Surface Management platform from
the command line. It is built for people at a terminal and for scripts and AI agents alike: results go to standard
output as tables or JSON, messages go to standard error, and every kind of failure has its own exit code.

The CLI is built on the [Octox Labs Python SDK](https://github.com/octoxlabs/py-octoxlabs). It installs two commands
that do the same thing: `octoxlabs`, and `octox` for short.

> [!NOTE]
> The CLI is in early development: this release checks the connection to an instance. Commands for the inventories
> and the other resources come next.

## Installation

Python 3.11 or newer is required. [pipx](https://pipx.pypa.io) installs the CLI in an environment of its own:

```shell
pipx install octoxlabs-cli
```

Or, with pip:

```shell
pip install octoxlabs-cli
```

Until the first stable release, add `--pre` to `pip install`, or `--pip-args=--pre` to `pipx install`.

### Upgrading

```shell
octoxlabs upgrade            # asks, then upgrades the way the CLI was installed
octoxlabs upgrade --check    # only says whether a new version is out, and the command that installs it
```

`upgrade` runs `pipx upgrade`, `uv tool upgrade`, or the pip of the CLI's virtual environment, depending on how the
CLI was installed. It does not change an installation in the system's Python or on Windows, where the running
program cannot be replaced; it shows the command to run instead. Pass `--yes` to upgrade without the question, as
a script must.

Once a day at most, the CLI asks PyPI whether a new version is out, and mentions it on standard error when a
command ends. It does so only at a terminal: never when its output goes to a pipe or a file, and never in CI. Set
`OCTOXLABS_NO_UPDATE_CHECK=true` to turn it off, for instance on a machine without Internet access.

## Authentication

The CLI authenticates with an API token. Every user creates their own, and the token sees what its user is allowed
to see:

1. In Octox Labs, click your avatar at the top right and open **Account Settings**.
2. Under **My API Token**, set the token's lifetime in days and click **Generate**.
3. Copy the new token, shown below the button, and store it somewhere safe. It is shown only once.

To give the CLI different permissions than your own, create a user for it under **Settings → Users** and generate the
token as that user. An **Auditor** can only read, an **Admin** can do everything, and a **Normal** user can do what
their groups allow.

Then point the CLI at your instance:

```shell
export OCTOXLABS_URL=https://octox.example.com
export OCTOXLABS_TOKEN=<your API token>
octoxlabs ping
```

```text
Connected to https://octox.example.com/api in 85 ms
```

`OCTOXLABS_URL` is the address you open in the browser.

## Configuration

Settings come from command-line options first, then from environment variables.

| Environment variable       | Option                              | Meaning                                                      |
|----------------------------|-------------------------------------|--------------------------------------------------------------|
| `OCTOXLABS_URL`            | `--url`                             | The address of the instance. Required.                       |
| `OCTOXLABS_TOKEN`          |                                     | The API token. Required.                                     |
| `OCTOXLABS_VERIFY_SSL`     | `--verify-ssl` / `--no-verify-ssl`  | Verify the server's TLS certificate. Default: `true`.        |
| `OCTOXLABS_NO_TOKEN_CACHE` | `--no-token-cache`                  | Exchange the API token on every run. Default: `false`.       |
| `OCTOXLABS_OUTPUT`         | `--output`, `-o`                    | The output format: `table`, `json` or `jsonl`.               |
| `OCTOXLABS_TIMEOUT`        | `--timeout`                         | Seconds to wait for the server. Default: 10 to connect, 60 for an answer. |
| `OCTOXLABS_DEBUG`          | `--debug`                           | Log HTTP requests to standard error. Default: `false`.       |
| `OCTOXLABS_NO_UPDATE_CHECK` |                                    | Do not look for new versions on PyPI. Default: `false`.      |

The token has no option on purpose: command-line arguments end up in the shell history and in process listings.

Options that apply to every command come before the command, and the others after it:

```shell
octoxlabs --url https://octox.example.com ping --output json
```

### TLS and proxies

For an instance whose certificate is signed by an internal certificate authority, point `REQUESTS_CA_BUNDLE` at the
CA's certificate bundle. Set `OCTOXLABS_VERIFY_SSL=false` only for an instance you trust on a network you trust.

The CLI uses the proxy in `HTTPS_PROXY`, and skips it for the hosts in `NO_PROXY`.

### Timeouts

`--timeout` sets how long the CLI waits for the server to accept a connection, and then for each answer. A failed
connection is tried three times in all, so a server that cannot be reached fails after about three timeouts. A
short timeout makes scripts and agents fail fast; a long one suits slow operations, such as testing a connection.

## Output

| Format  | What it writes                                                                    |
|---------|-----------------------------------------------------------------------------------|
| `table` | Tables and sentences for people.                                                  |
| `json`  | One JSON document.                                                                |
| `jsonl` | JSON Lines: one record per line, written as records arrive, for large exports.    |

Without `--output`, the CLI writes tables when standard output is a terminal and JSON when it is piped or read by a
program. Only results go to standard output; messages, warnings and errors go to standard error, so the output can
always be parsed.

```shell
octoxlabs ping -o json
```

```json
{
  "ok": true,
  "url": "https://octox.example.com/api",
  "elapsed_ms": 85
}
```

## Exit codes

Scripts and agents can tell failures apart by the exit code; the message on standard error says what went wrong and
usually how to fix it.

| Code | Meaning                                                                  |
|------|--------------------------------------------------------------------------|
| 0    | Success                                                                  |
| 1    | An error without a more specific code                                    |
| 2    | Invalid usage: an unknown command or option, or a missing argument       |
| 3    | Configuration: the URL or the token is missing or invalid                |
| 4    | Connection: the server could not be reached, or its certificate was not trusted |
| 5    | Authentication: the server refused the API token                         |
| 6    | Permission denied: the token's user lacks the permission, or the action needs a browser session |
| 7    | Not found                                                                |
| 8    | Bad request: the server rejected the input, such as an invalid query     |
| 9    | Rate limited: retry later                                                |
| 10   | Server error                                                             |
| 130  | Interrupted with Ctrl-C                                                  |

```text
$ octoxlabs ping
Error: 403: The API token was refused: Invalid token.
Hint: Check OCTOXLABS_TOKEN. Tokens expire after the lifetime chosen when they were generated; generate a new one under Account Settings → My API Token.
$ echo $?
5
```

## Token cache

The CLI exchanges the API token for an access token that lasts a few minutes, and the server limits how often a token
can be exchanged. So that commands run in a row do not hit that limit, the CLI keeps the access token until it
expires, in `$XDG_CACHE_HOME/octoxlabs/tokens/` (by default `~/.cache/octoxlabs/tokens/`; on Windows,
`%LOCALAPPDATA%\octoxlabs\cache\tokens\`).

- Each instance and API token pair has one file, named after a hash: neither the URL nor the token can be read from
  the name.
- A file holds the access token and its expiry, never the API token.
- The directory is readable by its owner only, and so are the files; the CLI ignores a file that others can read.
- Expired tokens are removed. Deleting the directory is always safe.

Set `OCTOXLABS_NO_TOKEN_CACHE=true`, or pass `--no-token-cache`, to exchange the API token on every run instead.

## Shell completion

```shell
octoxlabs --install-completion
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Please report vulnerabilities privately, as described in
[SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
