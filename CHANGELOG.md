# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.3.0] - 2026-12-31

### Added

- `dashboards create|update|delete`. A new dashboard is private unless `--public` is given; administrators can share
  it with groups (`--group`, and `--add-group` and `--remove-group` on `update`). `delete` asks first, and says who
  else sees the dashboard.

## [1.2.0] - 2026-12-31

### Added

- `queries folders list|create|rename|delete`: the folders of saved queries, named by path (`Security/EDR`) or id.
  Deleting a folder deletes the folders and queries in it, so `delete` first shows what would go and what uses it.
- `queries move ID... --folder FOLDER` puts queries in a folder; `--root` takes them out.
- `queries create --folder` and `queries list --folder`.

### Changed

- Requires the octoxlabs SDK 1.3.

## [1.1.0] - 2026-12-31

### Added

- `dashboards charts get|create|update|delete`: charts of saved queries (`--row QUERY_ID=LABEL`) or of a field's values
  (`--group-by FIELD`). `update` changes only what is given; `--add-row` and `--remove-row` keep the other rows.
- `dashboards widgets get|create|update|delete`, and `dashboards widgets options TYPE`, the options a type of widget
  takes. `--option NAME=VALUE` changes one option and keeps the others.
- `discoveries steps`: the operations a discovery runs after it fetched its connections, by status, with their
  duration and time in the queue.
- `discoveries progress`: a discovery's connections and operations together; `--watch` follows them until it ends.
- `products`: the Internal Products inventory, with the commands every inventory has.
- `skills/octoxlabs/SKILL.md`: workflows of the CLI for Claude Code and other agents.
- `reports create` and `reports schedules create` choose the inventories of a CBOM: `--template cbom` takes `-i pqc`,
  `-i certificates` or both. Without `-i` the report holds both. Another inventory is a usage error.

### Changed

- `--template cbom -i pqc` leaves the certificates out. Before, `-i` did not limit a CBOM, which held the certificates
  too; leave `-i` out to keep them. A server from before this choice still puts both in.
- Requires the octoxlabs SDK 1.2.
- `upgrade` tells a Homebrew installation behind PyPI that the formula follows each release about a day later:
  Homebrew takes a release only once it is a day old.

## [1.0.2] - 2026-12-12

### Fixed

- `whoami` and `doctor` show the company's name. They showed its schema, the tenant's internal name, which is `public`
  for the root company. In `-o json`, `company` is the name and `company_schema` the schema. A server that does not
  return the name yet leaves the company out of the table, and `company` is `null`.

### Changed

- Requires the octoxlabs SDK 1.1, for the company's name.

## [1.0.1] - 2026-12-12

### Fixed

- `octoxlabs upgrade` names the Homebrew formula in full, `brew upgrade octoxlabs/tap/octoxlabs-cli`. Homebrew 7
  refuses to load a formula from a tap it does not trust when given its short name, as it did for an installation
  made before Homebrew 7; given the full name, it trusts that formula and upgrades it.

## [1.0.0] - 2026-12-12

The first stable release. From this version the commands, their options, the exit codes and the fields of `-o json`
follow Semantic Versioning: a breaking change waits for version 2. The sections below list what came before it.

### Added

- Homebrew: `brew install octoxlabs/tap/octoxlabs-cli` on macOS and Linux. `octoxlabs upgrade` recognises a Homebrew
  installation and runs `brew update && brew upgrade octoxlabs-cli`; `doctor` reports it as installed with Homebrew.

### Changed

- Requires the octoxlabs SDK 1.0, its first stable release.

## [0.12.0.dev0] - 2026-12-12

### Added

- `octoxlabs doctor`: checks each step between this machine and the instance, in order: the settings, DNS and the port
  (through a proxy, if one is set), the TLS certificate and its expiry, that the address serves the API rather than a
  web page, the API token, the user, the server's version (and in developer mode its Elasticsearch), the clock, the
  CLI's version and the token cache. It says how to fix the first step that fails, skips the steps that need it, and
  exits with that step's code. `-o json` gives each step's status, detail, hint and data.
- A query that finds nothing now says why when it can: it names the fields the inventory does not have, with the field
  that differs only in case (`hostname` → `Hostname`), or says that every field exists and the values matched
  nothing. Fields under `Specifics` are never reported missing: they hold each adapter's own data. The check reads
  the inventory's fields once, only when nothing was found.
- `octoxlabs help query-syntax` explains which adapters fill a field (`adapters list --mapping FIELD`), that a
  connection setting can turn a field on, and how to query `Specifics.ADAPTER.FIELD`.
- `discoveries connections [ID]`: how each connection fared in a discovery, the most recent by default: a row per
  connection and inventory, with its status, duration, time in the queue and the error it logged. `--failing` keeps
  the connections that failed and those that succeeded with an error logged, as when one of their hosts does not
  answer. A discovery that ends done after `--wait` warns about such connections; one that ends with an error points
  to them.
- `discoveries start --adapter ADAPTER`: a discovery of only some adapters, by slug, name or id, such as
  `--adapter aws-ec2 --adapter azure --adapter wmi`. It fetches their enabled connections, names them on standard
  error first, and fails when an adapter has none. The help explains full discoveries and those of some connections.
- Options that take ids or adapters also take several separated by commas, as `--field` does:
  `discoveries start -c 12,15 --adapter aws-ec2,wmi`, `queries create --tag 3,5`, `reports create --query-id` and
  `--dashboard`, and `export --id`.
- `octoxlabs help [COMMAND]...`: the help of the CLI or of a command, the same as `--help` after it, and
  `octoxlabs help query-syntax`: the query language of inventory searches.
- The help of every inventory's `search` explains the query language: its operators and nested queries, with
  examples, and that a misspelled field or a value in the wrong case finds nothing rather than failing. Every
  command that takes a query points to `octoxlabs help query-syntax`.
- A search or count whose query finds nothing says so on standard error, with where to check the syntax and the
  field names. Its result on standard output does not change.
- Help written to a pipe or a file, as agents read it, is 120 columns wide rather than 80, so its tables stay whole.
- `octoxlabs --help` has a "Scripts and agents" section: where to start, where results and messages go, how lists
  page, `--yes`, and where the query syntax and the field names are.
- `adapters list --mapping [INVENTORY:]FIELD` and `--status ok|warning|error|not-configured`, the filters of the web
  interface's adapters screen: only adapters that fill every field given, or that are in a state. JSON lists each
  adapter's mappings.

### Changed

- The help lists `doctor`, `ping`, `whoami` and `upgrade` under a Setup heading of their own.
- Discoveries show whether they were a full discovery, as the web interface does, instead of whether they fetched
  selected connections, and how long they took (for a running one, so far). In JSON, `is_adapterized` becomes
  `full_discovery`, and `duration` and `duration_seconds` are new.

## [0.11.0.dev0] - 2026-12-11

### Added

- `octoxlabs companies domains add|update|delete`: serve a company on another domain name, rename a domain, move it
  to another company, and remove it. A primary domain is left to the web interface.
- `octoxlabs companies admins list`, and the admins in `companies get`.
- `--since` and `--until` on `activities list` and `activities system list|clear`: a date, a time or an age such as
  `24h` or `7d`. On a server that cannot filter by date the command stops instead of listing, or clearing, every
  date.
- `octoxlabs import` warns how many users it created inactive: users imported with an API token cannot sign in until
  an administrator activates them.

## [0.10.0.dev0] - 2026-12-10

### Added

- `octoxlabs adapters list|get|options`: the integrations, whether they have connections, and the settings their
  connections take.
- `octoxlabs connections list|get|create|update|enable|disable|test|test-job|delete`. Settings are checked against
  the adapter's options before they are sent; secrets are read from a hidden prompt or standard input, files with
  `--option-file`. `update` changes only what is given, and asks for the secrets again when a host setting changes.
  Many connections are tested in the background, with `--wait` to wait for them.
- `octoxlabs connectors list|get|create|update|test|delete`, without ever showing a connector's token.
- `octoxlabs activities list|get|verbs`: what users did, by user, level, kind or words, and
  `octoxlabs activities system list|clear`: the platform's system logs, by level, source, module, discovery or text.
- `octoxlabs discoveries logs ID`: a discovery's logs as a file, or on standard output with `-O -`.
- `octoxlabs reports schedules create|update|enable|disable|delete|runs`: schedule a report weekly, every few weeks
  or monthly, change when it runs, and list what it made.
- `octoxlabs reports create --to --cc --subject --body`: mail the report once it is made.
- `octoxlabs reports download ID...`: several reports download as one zip; `--wait` waits for them first.
- `octoxlabs settings avm get|update|test`: the AVM service that enriches vulnerabilities; the token is never shown.
- Asset owners: `octoxlabs settings owners sources|rules|apply`, `octoxlabs queries owner get|set|remove`, and
  `octoxlabs devices owner get|set|remove` to pick a device's owner and team by hand.
- `octoxlabs export KIND` and `octoxlabs import FILE`: move dashboards, queries, workflows, profiles, policies,
  report schedules, tags, notes, groups or users between installations as JSON files. `import --preview` shows what
  a file holds and which saved queries it would replace; replacing them asks first.
- `octoxlabs companies list|get` and `octoxlabs companies domains list`: the companies of a multi-tenant
  installation and their domains. They run against the main host, and say so when given a company's address.
- `octoxlabs api [METHOD] PATH`: a request to any endpoint, with fields, a body from a file, `--paginate` and `-O`.
- Developer mode, `--dev` or `OCTOXLABS_DEV=true`: talks to a backend run locally, at `OCTOXLABS_DEV_URL`
  (`http://localhost:8000` by default) with `OCTOXLABS_DEV_TOKEN`, without the `/api` prefix.
- `--debug` also shows the bodies sent and received, with secrets hidden, and sums up a Django debug error page.

### Fixed

- A file the CLI cannot read or write, such as a `--description-file` that is not there or an `-O` path in a folder
  that is missing or read-only, ends the command with an error message and exit code 1 instead of a traceback.

## [0.9.0.dev0] - 2026-12-09

### Added

- `octoxlabs dashboards list|get|data`: the dashboards you can see, and the data of their charts and widgets as
  JSON, now or as saved for a discovery with `--discovery`.

## [0.8.0.dev0] - 2026-12-09

### Added

- `octoxlabs <inventory> columns reset`: sets your columns back to the defaults. Before the platform resets
  other inventories' columns, only `devices columns reset` works; the others say so and change nothing.

## [0.7.0.dev0] - 2026-12-09

### Added

- `octoxlabs <inventory> columns get|set|add|remove`: the columns you show for an inventory, which a search without
  `--field` returns.
- `octoxlabs cases`: list, count, show, create, update, delete and split cases, with their items, comments and history.
  Cases are created for devices, vulnerabilities, a query or a saved query; `--dry-run` counts what they would track,
  and background creations are waited for. Text is plain unless `--html`, and can come from a file or standard input.
- `octoxlabs cases labels`, `cases teams` and `cases rules`.
- `octoxlabs reports`: list, show, create, wait for, download and delete reports; `--wait -O PATH` saves a report
  once it is made, and `-O -` writes it to standard output. `octoxlabs reports schedules list|get`.

### Changed

- Errors of nested fields name the field, such as `items: CSV and Excel reports must have at least one query.`

## [0.6.0.dev0] - 2026-12-09

### Added

- `octoxlabs settings system get` and `settings license get|apply`: the server's state, and its license.
- `octoxlabs settings schedules`: list, create, change and delete when full discoveries run, with times of day,
  intervals and day names such as `weekdays`.
- `octoxlabs settings advanced get|update`: the advanced configuration, changed as `FIELD=VALUE`.
- `octoxlabs settings ldap get`, and `settings smtp|syslog get|update|test`. `smtp update` warns when the host
  changes but the stored password stays.

## [0.5.0.dev0] - 2026-12-09

### Added

- `octoxlabs settings users`: list, create, change and delete the users who sign in to the platform. A new user
  gets the password read by `--password-stdin`, signs in through LDAP with `--ldap`, or gets a random password,
  shown once.
- `octoxlabs settings groups`: list, create, change and delete groups, with their members, permissions and
  adapters.
- `octoxlabs settings permissions list`: the permissions groups can grant.

### Changed

- Errors name the fields a request was refused for, such as `password: This password is too short.`

### Fixed

- `octoxlabs upgrade` runs pip without its cache. Right after a release, pip could read an old copy of the
  package index from its cache and stay on the installed version.

## [0.4.0.dev0] - 2026-12-08

### Added

- `devices relations`: `list`, `get`, `create`, `update` and `delete` the relations that merge devices into one.
- `devices merge-recommendations`: `list` the devices discoveries suggest merging, and `merge` them.

### Changed

- Needs `octoxlabs` 1.0.0rc4 or later, for device relations and merge recommendations.

## [0.3.0.dev0] - 2026-12-08

### Added

- Every inventory: `users`, `applications`, `vulnerabilities`, `certificates`, `services`, `source-codes`, `ais`,
  `domains`, `licenses`, `policies`, `webapps`, `data` and `cryptographies` (also `pqc`), with the same commands as
  `devices`.
- `-v`, a short form of `--version`.
- `tags add` and `remove`, and `notes get`, `set` and `delete`, in every inventory: tags and notes of records.
- `octoxlabs tags`: `list`, `get`, `create`, `update` and `delete` tags.
- `octoxlabs queries`: `list`, `get`, `create`, `update` and `delete` saved queries.
- `--query-id` for `search` and `count`: search with a saved query.
- `--page` for lists: the P-th page of `--limit` records. Inventory searches page through their first 10,000 records;
  `--all`, and a larger `--limit`, read beyond them with a scroll.
- `pqc`, the web interface's name for the cryptography inventory, wherever an inventory is named.
- `discoveries list --full` and `--selected`: only discoveries of every connection, or only those of selected ones.

### Changed

- Needs `octoxlabs` 1.0.0rc3 or later, for tags and notes.

### Fixed

- `octoxlabs upgrade` checks the version installed after the upgrade, and fails when it did not change, as when
  pip runs before PyPI's index lists a new release.
- `--discovery` with a discovery that has no inventory, such as one of selected connections, says which discoveries
  can be read.

## [0.2.0.dev0] - 2026-12-08

### Added

- `octoxlabs whoami`: the user the API token acts as, with its role, groups and permissions.
- `octoxlabs devices`: `search`, `count`, `get` and `fields`, for the device inventory.
- `--timeout` and `OCTOXLABS_TIMEOUT`: how long to wait for the server.
- `octoxlabs upgrade`: upgrade the CLI the way it was installed, or only look for a new version with `--check`.
- A notice at the end of a command when a new version is out, at a terminal only, checked at most once a day.
  `OCTOXLABS_NO_UPDATE_CHECK=true` turns it off.
- `octoxlabs discoveries`: `list`, `get`, `last`, `start` and `wait`. `start --wait` and `wait` follow a discovery to
  its end, with a progress line at a terminal.
- `--limit` and `--all` for lists; a list cut short says on standard error how many records there are in all.
- Exit codes 11, for a job that ended with an error, and 12, for a wait that timed out.

### Changed

- A permission error says whether the user's role lacks the permission, or the action needs a browser session.
- Tables show times in the local time zone, without the offset; JSON keeps the full timestamp.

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

[Unreleased]: https://github.com/octoxlabs/octoxlabs-cli/compare/v1.3.0...HEAD
[1.3.0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v1.0.2...v1.1.0
[1.0.2]: https://github.com/octoxlabs/octoxlabs-cli/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/octoxlabs/octoxlabs-cli/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.12.0.dev0...v1.0.0
[0.12.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.11.0.dev0...v0.12.0.dev0
[0.11.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.10.0.dev0...v0.11.0.dev0
[0.10.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.9.0.dev0...v0.10.0.dev0
[0.9.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.8.0.dev0...v0.9.0.dev0
[0.8.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.7.0.dev0...v0.8.0.dev0
[0.7.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.6.0.dev0...v0.7.0.dev0
[0.6.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.5.0.dev0...v0.6.0.dev0
[0.5.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.4.0.dev0...v0.5.0.dev0
[0.4.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.3.0.dev0...v0.4.0.dev0
[0.3.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.2.0.dev0...v0.3.0.dev0
[0.2.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/compare/v0.1.0.dev0...v0.2.0.dev0
[0.1.0.dev0]: https://github.com/octoxlabs/octoxlabs-cli/releases/tag/v0.1.0.dev0
