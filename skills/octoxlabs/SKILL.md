---
name: octoxlabs
description: Work with an Octox Labs (CAASM) installation from the command line with the octoxlabs CLI. Use it to search or count devices, users, vulnerabilities, certificates and other asset inventories, follow discoveries, make reports and CBOMs, and manage cases, saved queries and dashboards.
---

# Octox Labs CLI

`octoxlabs` (short name `octox`) talks to an Octox Labs installation over its API. `octoxlabs --help` lists the
commands and `octoxlabs help COMMAND` explains one, with examples; read that before using a command for the first time.
This file says how to go about common tasks.

## Before the first command

1. Is it installed? `octoxlabs --version`. If not, suggest `pipx install octoxlabs-cli` or
   `brew install octoxlabs/tap/octoxlabs-cli`.
2. Is it set up? `octoxlabs doctor -o json` checks the settings, the network, the token and its user. The settings are
   environment variables: `OCTOXLABS_URL`, `OCTOXLABS_TOKEN` and, for a self-signed certificate, `OCTOXLABS_VERIFY_SSL`.
   Never ask for the token in the conversation and never print it: ask the user to set the variable.
3. `octoxlabs whoami -o json` says whose rights the token has. A command cannot do more than that user.

## Rules

- Standard output holds only the result: JSON when it is not a terminal. Use `-o jsonl` for long lists. Messages and
  `Hint:` lines go to standard error; read them, they often name the next command.
- Lists stop at 20 records and say so on standard error. Ask for a count first, then `--limit N` or `--all`.
- Name the fields you need with `-f`; whole records are large.
- Branch on the exit code, not on the text: 2 usage, 3 configuration, 4 connection, 5 token refused, 6 not allowed,
  7 not found, 8 bad request, 9 rate limited (wait a minute), 10 server error, 11 the job failed, 12 the wait ran out.
- Commands that delete need `--yes` without a terminal. Pass it only when the user asked for that deletion, and say
  what will go first. Starting a discovery, changing connections or settings, and mailing reports also reach beyond
  this computer: do them only when asked.

## Finding assets

Query fields differ between installations and a wrong field or value finds nothing instead of failing. So look first:

```shell
octoxlabs devices fields -o json                      # the field names; every inventory has this command
octoxlabs help query-syntax                           # operators, wildcards, nested conditions
octoxlabs devices count 'OS.Type ~ windows'
octoxlabs devices search 'OS.Type ~ windows' -f Hostname,OS.Name,IpAddresses --all -o jsonl
octoxlabs devices get HOSTNAME
```

When a query unexpectedly finds nothing, try `~` instead of `=` and check the field's name and a sample record
before telling the user that there are no such assets.

## What happened in the last discovery

```shell
octoxlabs discoveries last                            # its status; searches read the last completed one
octoxlabs discoveries connections --failing           # connections that failed or left errors
octoxlabs discoveries steps --status error            # operations that failed after the connections
octoxlabs discoveries logs ID -O - --level error      # the details
```

`octoxlabs discoveries progress --watch` follows a running one; give it `--wait-timeout`, as it can take hours.

## Making a report

```shell
octoxlabs reports create -t "Windows servers" --format csv --query 'OS.Type ~ windows' -f Hostname,OS.Name \
    --wait --wait-timeout 600 -O reports/
octoxlabs reports create -t "CBOM" --format json --template cbom --wait -O reports/   # PQC and certificates
```

The file is a zip. Exit code 11 means that it failed, or that only some of its files were made.

## Putting a query on a dashboard

```shell
octoxlabs queries list --search windows -o json                       # is there a saved query already?
octoxlabs queries folders list -o json                                # where to keep a new one: --folder PATH
octoxlabs queries create --help
octoxlabs dashboards list -o json
octoxlabs dashboards create -n "Windows" -o json                      # a new one, private unless --public
octoxlabs dashboards charts create DASHBOARD -n "Windows" --type number --row QUERY_ID=Windows
octoxlabs dashboards widgets options query-trend                      # before creating a widget of a type
```

Others may use the dashboard too: look at it with `octoxlabs dashboards data DASHBOARD -o json` before changing or
deleting anything on it.

`octoxlabs queries folders delete` also deletes every query in the folder. Run it without `--yes` first: it fails, but
shows what would go and what uses those queries. Tell the user that before deleting.

## When there is no command for it

`octoxlabs api PATH` sends a request to any endpoint of the API with the same settings. Prefer a command where there
is one. A request other than GET changes the installation: make it only when the user asked for that change.
