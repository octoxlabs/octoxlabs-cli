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

It covers discoveries, all 15 inventories with their columns, tags and notes, saved queries, cases, reports,
dashboards and the platform's settings. Every command describes itself with `--help` or `octoxlabs help COMMAND`.

## Installation

On macOS and Linux, with [Homebrew](https://brew.sh):

```shell
brew install octoxlabs/tap/octoxlabs-cli
```

Anywhere Python 3.11 or newer runs, [pipx](https://pipx.pypa.io) installs the CLI in an environment of its own:

```shell
pipx install octoxlabs-cli
```

Or, with pip:

```shell
pip install octoxlabs-cli
```

### Upgrading

```shell
octoxlabs upgrade            # asks, then upgrades the way the CLI was installed
octoxlabs upgrade --check    # only says whether a new version is out, and the command that installs it
```

`upgrade` runs `brew update && brew upgrade octoxlabs/tap/octoxlabs-cli`, `pipx upgrade`, `uv tool upgrade`, or the pip
of the CLI's virtual environment, depending on how the CLI was installed. It does not change an installation in the
system's Python or on Windows, where the running program cannot be replaced; it shows the command to run instead.
Pass `--yes` to upgrade without the question, as a script must.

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

To see which user the token acts as, with its role and groups:

```shell
octoxlabs whoami
```

### When it does not work

`octoxlabs doctor` checks each step between your machine and the instance, in order, and says how to fix the first
one that fails:

```shell
octoxlabs doctor
```

```text
✓  Configuration  https://octox.example.com (from OCTOXLABS_URL), token from OCTOXLABS_TOKEN, TLS verification on
✓  Network        octox.example.com (192.0.2.10), port 443, connected in 12 ms
✗  TLS            The certificate of octox.example.com is not trusted: unable to get local issuer certificate
                  Hint: Point REQUESTS_CA_BUNDLE at the CA bundle that signed it, or, for a server you trust, turn
                  verification off with OCTOXLABS_VERIFY_SSL=false.
-  API            skipped: TLS failed
-  API token      skipped: TLS failed
-  User           skipped: TLS failed
-  Server         skipped: TLS failed
-  Clock          skipped: the API did not answer, so the server's time is not known
✓  CLI            octoxlabs-cli 1.0.0, SDK 1.0.0, Python 3.13.1, installed with pipx; up to date
✓  Token cache    /home/ayse/.cache/octoxlabs/tokens, made on first use

✗ TLS failed: fix it, then run octoxlabs doctor again.
```

It checks the settings; that the host name resolves and the port accepts connections, through the proxy in
`HTTPS_PROXY` if there is one; the TLS certificate and when it expires; that the address serves the Octox Labs API
rather than a web page; the API token, exchanged afresh rather than read from the token cache; the user; the server's
version, and in developer mode its Elasticsearch; whether this machine's clock agrees with the server's; whether a new
version of the CLI is out; and the token cache. The token itself is never shown.

Warnings, such as a certificate that expires within 30 days, leave the exit code at 0; a failed step ends the command
with that step's exit code: 3 for the settings, 4 for the network or TLS, 5 for the token. With `-o json` each step
is an object with its `status`, `detail`, `hint` and the `data` it found. For a quick check in scripts,
`octoxlabs ping` is enough.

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
| `OCTOXLABS_DEV`            | `--dev` / `--no-dev`                | Developer mode: talk to a backend run locally. Default: `false`. |

The token has no option on purpose: command-line arguments end up in the shell history and in process listings.

Options that apply to every command come before the command, and the others after it:

```shell
octoxlabs --url https://octox.example.com ping --output json
```

### Developer mode

For working on the backend itself, developer mode talks to Django's development server, which serves the API without
the `/api` prefix the web server adds in front of it:

```shell
export OCTOXLABS_DEV=true                          # or --dev on each command
export OCTOXLABS_DEV_URL=http://localhost:8000     # the default
export OCTOXLABS_DEV_TOKEN=...                     # a token of the local backend; OCTOXLABS_TOKEN when unset
octoxlabs ping
```

In developer mode `OCTOXLABS_DEV_URL` and `OCTOXLABS_DEV_TOKEN` take the place of `OCTOXLABS_URL` and `OCTOXLABS_TOKEN`,
so the settings of a real instance can stay in the environment; `--no-dev` uses them for one command.

### TLS and proxies

For an instance whose certificate is signed by an internal certificate authority, point `REQUESTS_CA_BUNDLE` at the
CA's certificate bundle. Set `OCTOXLABS_VERIFY_SSL=false` only for an instance you trust on a network you trust.

The CLI uses the proxy in `HTTPS_PROXY`, and skips it for the hosts in `NO_PROXY`.

### Timeouts

`--timeout` sets how long the CLI waits for the server to accept a connection, and then for each answer. A failed
connection is tried three times in all, so a server that cannot be reached fails after about three timeouts. A
short timeout makes scripts and agents fail fast; a long one suits slow operations, such as testing a connection.

### Debugging

`--debug` (or `OCTOXLABS_DEBUG=true`) writes each request to standard error: its method, address, status and time,
and the bodies sent and received, with passwords, tokens, keys and other secrets replaced by `***`. When a backend
run with `DEBUG=True` answers with its HTML error page, the CLI shows the exception and where it was raised instead.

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

## Adapters and connections

An adapter is an integration, such as Active Directory or AWS; a connection is one configured account of it.

```shell
octoxlabs adapters list --configured              # adapters that have connections
octoxlabs adapters list --mapping OS.IsWindowsServer   # adapters that fill a field
octoxlabs adapters list --status error             # adapters whose connections failed
octoxlabs adapters get active-directory
octoxlabs adapters options active-directory      # the settings its connections take

octoxlabs connections list --adapter aws --failing
octoxlabs connections get 13                      # secrets that are set read as **********
octoxlabs connections create --adapter active-directory --name dc01 \
    --option dc_name=dc01.example.com --option user=svc_octox --secret password
octoxlabs connections update 13 --option page_size=500 --clear-option proxy
octoxlabs connections enable 13 14                # or --adapter aws, or --all
octoxlabs connections delete 13
```

Settings are checked against the adapter's options before anything is sent: an unknown name, a value of the wrong
type or a missing required setting ends with exit code 2 and names what the adapter takes. `--option NAME=VALUE`
takes lists comma-separated and booleans as `true` or `false`; `--option-file NAME=PATH` reads a setting from a file,
such as a keytab or a certificate; `--options-file FILE` takes them all as a JSON object, secrets included.
`--secret NAME` asks for a secret without showing it at a terminal, and reads it from standard input otherwise, so
that secrets stay out of the shell history.

`update` changes only what is given; the other settings keep their values. Changing a setting that names a host,
such as `host` or `url`, sends the connection's secrets there, so the CLI asks for its secrets again with it.

```shell
octoxlabs connections test 13                     # one connection, at once
octoxlabs connections test --adapter aws --wait   # many, in the background
octoxlabs connections test --all --wait -o json   # every enabled connection
octoxlabs connections test-job 3f2a... --wait     # a background test started earlier
```

Tests use the saved settings, and exit with code 11 when a connection fails.

### Connectors

Connectors are the services that run adapters. Each installation has its own; more can run near the sources, such as
in a network the server cannot reach.

```shell
octoxlabs connectors list
octoxlabs connectors create --name dmz --url https://connector.dmz.example.com --token-stdin
octoxlabs connectors update 2 --proxy http://proxy:3128 --proxy-username octox --proxy-password-stdin
octoxlabs connectors test 2
octoxlabs connectors delete 2
```

A connector's token is never shown, and it is read from standard input or a hidden prompt.

## Discoveries

A discovery fetches assets from the adapters' connections and builds the inventories from them.

```shell
octoxlabs discoveries list                        # the newest 20
octoxlabs discoveries list --status running,pending
octoxlabs discoveries list --full                 # only those of every connection
octoxlabs discoveries last                        # the most recent, running or ended
octoxlabs discoveries get 157

octoxlabs discoveries start                       # every enabled connection
octoxlabs discoveries start --adapter aws-ec2 --adapter wmi   # only these adapters
octoxlabs discoveries start -c 12 -c 15           # only these connections
octoxlabs discoveries start --wait                # and wait for it to finish
octoxlabs discoveries wait 158 --wait-timeout 3600
octoxlabs discoveries connections 158 --failing   # the connections that left errors
octoxlabs discoveries steps 158 --status error    # the operations after the connections, such as aggregations
octoxlabs discoveries progress --watch            # both stages of the most recent one, until it ends

octoxlabs discoveries logs 158                    # its logs, saved here under the server's name
octoxlabs discoveries logs 158 -O - --level error | less
```

A discovery started while another one runs waits with the `pending` status. `--wait` and `discoveries wait` check the
status every 10 seconds (`--interval`) until the discovery ends, then write it like `discoveries get` does. The exit
code says how it ended: 0 when it is `done`, 11 when it ended with an `error`, and 12 when `--wait-timeout` ran out
first; the discovery goes on running on the server either way. At a terminal, a progress line shows on standard
error while waiting.

## Inventories

Every inventory has the same commands: `search`, `count`, `get`, `fields`, `tags` and `notes`. The examples below use
devices; the others work the same way.

| Command           | Inventory          | A record's id, for `get`, `tags` and `notes` |
|-------------------|--------------------|-----------------------------------------------|
| `devices`         | Devices            | `Hostname`                                    |
| `users`           | Users              | `PrimaryKey`                                  |
| `applications`    | Applications       | `Id`                                          |
| `vulnerabilities` | Vulnerabilities    | `Id`, such as a CVE id                        |
| `certificates`    | Certificates       | `Name`                                        |
| `services`        | Cloud services     | `PrimaryKey`                                  |
| `source-codes`    | Source code        | `PrimaryKey`                                  |
| `ais`             | AI                 | `PrimaryKey`                                  |
| `domains`         | Domains            | `PrimaryKey`                                  |
| `licenses`        | Licenses           | `PrimaryKey`                                  |
| `policies`        | Policies           | `PrimaryKey`                                  |
| `webapps`         | Web applications   | `PrimaryKey`                                  |
| `data`            | Data               | `PrimaryKey`                                  |
| `cryptographies`  | PQC, also `pqc`    | `PrimaryKey`                                  |
| `products`        | Internal Products  | `PrimaryKey`                                  |

Searches read the inventory of the most recent completed discovery, or of another one with `--discovery ID`. Only a
discovery that ran every connection has an inventory: one started with `-c` updates the inventory before it. A query
is written in the Octox Labs query language, as in the web interface, and quoted as one argument.

```shell
octoxlabs devices search 'OS.Type = Windows'
octoxlabs devices search 'OS.Type = Windows' -f Hostname,IpAddresses --sort=-LastSeen --limit 100
octoxlabs devices search --all -o jsonl > devices.jsonl
octoxlabs devices search --query-id 68d3dcf0-d6fd   # with a saved query
octoxlabs devices count 'OS.Type = Windows'
octoxlabs devices get web-01                      # by hostname, with every field
octoxlabs devices fields                          # the fields a query and --field can use
```

The fields of a record depend on the adapters and the field map of the installation. JSON output passes records on
as the server sends them; tables flatten nested fields into columns such as `OS.Type`. A field given to `--field`
that no record has is named in a warning on standard error.

### Query syntax

| Query                      | Matches                                                         |
|----------------------------|-----------------------------------------------------------------|
| `OS.Type = Windows`        | The exact value; case matters                                   |
| `Hostname = web-*`         | A wildcard pattern                                              |
| `OS.Type ~ windows`        | Records whose field contains the text; case does not matter     |
| `Hostname startswith web`  | The start of the value; `endswith` matches its end              |
| `Adapters IN [[aws-ec2, azure]]` | Any of the values                                         |
| `Category is EMPTY`        | Records without the field; `is ANY` matches those with it       |
| `LastSeen >= now-7d/d`     | A range, with `>`, `>=`, `<` or `<=`; dates take date math      |
| `Hostname RE //web-[0-9]+//` | A regular expression                                          |
| `{WindowsFeatures[Name ~ ASP.NET;; Version < 4.8.4813.0]}` | One item of a list that matches every condition: see below |
| `(A OR B) AND NOT C`       | `AND`, `OR` and `NOT` in any case; `OR` binds loosest, so group with parentheses |
| `Query is 68d3dcf0-d6fd`   | The conditions of a saved query                                 |
| `web-01`                   | The text anywhere in a record                                   |

Some fields hold a list of items, such as a device's `WindowsFeatures` or `InstalledSoftware`. Braces make every
condition, separated by `;;`, hold for the same item. The query in the table finds Windows devices with an ASP.NET
feature older than 4.8.4813.0. Without braces, `WindowsFeatures.Name ~ ASP.NET AND WindowsFeatures.Version <
4.8.4813.0` also matches a device whose ASP.NET is current but some other feature is older. Version fields compare
as versions, so 4.8.10 comes after 4.8.9.

A misspelled field, or a value in the wrong case, finds no records rather than an error: use `~` when unsure of the
case, check field names with `octoxlabs devices fields`, and learn from saved queries with
`octoxlabs queries list --inventory devices`. `octoxlabs help query-syntax` and `octoxlabs devices search --help`
show this table too, and a query that finds nothing says so on standard error.

### Columns

A search without `--field` returns your columns: the fields the web interface shows you for the inventory. Each user
has their own, and these commands change those of the token's user.

```shell
octoxlabs devices columns get
octoxlabs devices columns set Hostname OS.Type IpAddresses LastSeen
octoxlabs devices columns add Category
octoxlabs devices columns remove IpAddresses
octoxlabs devices columns reset --yes      # back to the defaults
```

### Tags and notes

Every inventory has them; a record is named by its id from the table above.

```shell
octoxlabs devices tags add web-01 web-02 --tag prod      # creates the tag if devices has none
octoxlabs devices tags remove web-02 --tag prod
octoxlabs devices notes set web-01 "Decommission in Q1"  # replaces the note it has
octoxlabs devices notes get web-01
octoxlabs devices notes delete web-01

octoxlabs tags list --inventory devices
octoxlabs tags update 7 --name production --expires 2027-06-30
octoxlabs tags delete 7                                  # and takes it off every record
```

Records show tags and notes in their `Tags` and `Note` fields a few seconds later. A record that matches a saved
query with a tag keeps the tag after `tags remove`.

### Owners

A record's `Owner` and `OwnerGroup` fields hold the email of a user and of a team. Each discovery fills them from the
inventory's source fields, then from the owner rules of saved queries (the rule higher in the list wins), then from
owners picked by hand: a later step wins.

```shell
octoxlabs settings owners sources set devices --owner-field ManagedBy --team-field Department
octoxlabs queries owner set 68d3dcf0-d6fd --user ada --team SOC
octoxlabs settings owners rules list                     # in order
octoxlabs settings owners rules move 7 --first
octoxlabs devices owner set web-01 web-02 --user ada     # by hand, written at once
octoxlabs devices owner get web-01
octoxlabs devices owner remove web-01
octoxlabs settings owners apply                          # rewrite owners now, not at the next discovery
```

Users go by username, id or `me`, teams by name or id; `none` takes one off. The user and the team need an email
address.

### Device relations and merge recommendations

Only devices have them. A relation merges devices that are one machine but reach the inventory under several
hostnames; discoveries suggest such devices as merge recommendations. Relations take effect at the next discovery.

```shell
octoxlabs devices merge-recommendations list 'type = ip'
octoxlabs devices merge-recommendations merge LiQoVqIBfsNJ --primary web-01

octoxlabs devices relations create web-01 WEB01 --primary web-01 --note "Same server"
octoxlabs devices relations update 4 --add web-01.local
octoxlabs devices relations list --search web-01
octoxlabs devices relations delete 4
```

## Saved queries

Every inventory keeps its saved queries in one list. `--query-id` searches with the text of a saved query; a query
given as well narrows it down:

```shell
octoxlabs queries list --inventory devices          # or users, vulnerabilities, pqc, ...
octoxlabs devices search --query-id 68d3dcf0-d6fd
octoxlabs devices count --query-id 68d3dcf0-d6fd 'OS.Type = Windows'

octoxlabs queries create --name "Windows servers" --text "OS.Type = Windows AND Category = Server"
octoxlabs queries update 68d3dcf0-d6fd --text "OS.Type = Windows" --private
octoxlabs queries delete 68d3dcf0-d6fd
```

`queries list` leaves out the temporary queries the platform saves on its own; `--temporary` lists those instead.
Commands that delete ask first at a terminal; scripts and agents pass `--yes`.

Folders keep saved queries in order. Each holds the queries of one inventory, and is named by its path or its id:

```shell
octoxlabs queries folders list
octoxlabs queries folders create Security/EDR                    # in the folder Security, which must exist
octoxlabs queries create -n "No EDR" -t "NOT Adapters = crowdstrike" --folder Security/EDR
octoxlabs queries move 68d3dcf0-d6fd --folder Security/EDR       # or --root, out of its folder
octoxlabs queries list --folder Security/EDR
octoxlabs queries folders rename Security/EDR XDR
octoxlabs queries folders delete Security/XDR                    # with the folders and queries in it
```

## Cases

Cases track work on device and vulnerability records, assigned to a user, a team or both. A case is named by its key,
such as `OCM-12`:

```shell
octoxlabs cases list --mine --open
octoxlabs cases list --status todo,in_progress --priority high,critical --team SOC
octoxlabs cases get OCM-12
octoxlabs cases counts

octoxlabs cases create -t "Patch web servers" --team SOC --devices web-01,web-02 --priority high
octoxlabs cases create -t "Critical CVEs" --assignee me --vulnerabilities CVE-2024-3094,PT-12
octoxlabs cases create -t "Linux servers" --team SOC --query 'OS.Type = Linux' --per-target
octoxlabs cases create -t "From a saved query" --team SOC --query-id 68d3dcf0-d6fd --dry-run
octoxlabs devices search 'OS.Type = Windows' -f Hostname -o jsonl \
    | octoxlabs cases create -t "Windows" --team SOC --devices -

octoxlabs cases update OCM-12 --status in_progress --add-label prod --due 2027-01-31
octoxlabs cases split OCM-12 --assignee ali --item web-01 --item web-02
octoxlabs cases items list OCM-12 --open
octoxlabs cases items resolve OCM-12 web-01
octoxlabs cases comments add OCM-12 "Rebooted; waiting for the next discovery."
octoxlabs cases history OCM-12
```

- **Records:** a vulnerability case tracks the devices the vulnerabilities are on, one item per vulnerability and
  device. `--dry-run` counts what a selection tracks and creates nothing. `--devices -` and `--vulnerabilities -` read
  ids from standard input, one per line or as the JSON Lines a search writes.
- **Many cases:** `--per-target` opens a case per record and `--per-owner` a case per owner, assigned to that owner.
  Selections of more than 500 items or 20 cases are created in the background; `cases create` waits for them, and
  `--no-wait` prints the job id for `octoxlabs cases job ID --wait`.
- **Text:** descriptions and comments are plain text: blank lines separate paragraphs, and markup is shown as typed.
  `--html` sends HTML as it is (paragraphs, headings, lists, links, emphasis and code); `--description-file` and
  `--body-file` read the text from a file, or from standard input with `-`. Tables show the text; JSON keeps the HTML.
- **Clearing:** `--assignee none`, `--team none` and `--due none` clear a value.

Labels, teams and the rules that open cases after every discovery live under `cases`:

```shell
octoxlabs cases labels list
octoxlabs cases teams create SOC --lead ayse --member ali --member veli
octoxlabs cases teams update SOC --add-member can --remove-member veli
octoxlabs cases rules create "Critical CVEs" -q 68d3dcf0-d6fd -t "{query}: {count} devices" --team SOC
octoxlabs cases rules run 5
```

Changing labels and rules takes administrator rights.

## Reports

Reports are made in the background from saved queries, a query, dashboards or, for some templates, nothing; they
download as a zip of their files:

```shell
octoxlabs reports create -t "Linux servers" --format csv --query 'OS.Type = Linux' -f Hostname,IpAddresses --wait -O .
octoxlabs reports create -t "Weekly" --format pdf --query-id 68d3dcf0-d6fd --dashboard 3
octoxlabs reports wait 42 -O reports/
octoxlabs reports create -t "By OS" --format xlsx --template group_by --group-by OS.Type --query ''
octoxlabs reports download 42 -O - | unzip -p - '*.csv'
octoxlabs reports download 42 43 44 --wait -O reports/   # one zip of several reports
octoxlabs reports create -t "CBOM" --format json --template cbom --wait -O .   # -i pqc or -i certificates for one
octoxlabs reports create -t "Linux" --format csv --query 'OS.Type = Linux' --to soc@example.com --cc it@example.com

octoxlabs reports list --status failed
octoxlabs reports delete 42 43 --yes
```

`--wait` exits with 11 when the report fails or only some of its files were made (the ones made are still saved),
and with 12 when `--wait-timeout` passes. `octoxlabs reports create --help` lists the formats each template makes.
`--to` mails the report once it is made, through the platform's SMTP settings.

### Report schedules

A schedule makes a report again and again: weekly on some days, every few weeks on a day, or on the first of a
weekday each month, at a time in the server's time zone. It takes the report options of `reports create`, makes its
initial report at once, and each run copies it:

```shell
octoxlabs reports schedules create -t "Linux servers" --format csv --query 'OS.Type = Linux' \
    --weekly mon,thu --at 09:00 --to soc@example.com
octoxlabs reports schedules create -t "Fortnightly" --format pdf --dashboard 3 --every-weeks 2 --on mon --at 07:30
octoxlabs reports schedules create -t "Monthly CBOM" --format json --template cbom --monthly mon --at 06:00

octoxlabs reports schedules list
octoxlabs reports schedules update 3 --weekly weekdays --at 07:00
octoxlabs reports schedules disable 3                # or enable
octoxlabs reports schedules runs 3 --limit 1         # its newest report
octoxlabs reports schedules delete 3
```

What the runs make is the initial report's; change it in the web interface.

## Dashboards

`dashboards data` writes the data of a dashboard's charts and widgets as JSON, to draw them elsewhere. Charts and
widgets are written as the server returns them, since what their data holds depends on their type:

```shell
octoxlabs dashboards list
octoxlabs dashboards data 2                    # charts with their rows and counts, widgets with their widget_data
octoxlabs dashboards data 2 --discovery 150    # as saved when discovery 150 finished
octoxlabs dashboards data 2 | jq '.charts[] | {name, rows: [.rows[] | {label, count}]}'
```

As a table, `dashboards data` shows one line per chart and widget, with their ids.

A new dashboard is private: only you and administrators see it. `--public` shows it to every user, and administrators
can share it with groups instead:

```shell
octoxlabs dashboards create -n "EDR coverage"
octoxlabs dashboards create -n "SOC" -d "For the morning meeting" --group SOC
octoxlabs dashboards update 2 --public                         # or --private, --name, --description
octoxlabs dashboards update 2 --add-group SOC --remove-group Interns
octoxlabs dashboards delete 2                                  # with its charts and widgets; asks first
```

`charts` and `widgets` put them on a dashboard, change and delete them. A chart shows either rows, each the count of a
saved query, or the values of a field; each type of widget takes options of its own:

```shell
octoxlabs dashboards charts create 2 -n "Coverage" --type bar --row 68d3dcf0-d6fd=EDR --row a81be2c4-11aa=Antivirus
octoxlabs dashboards charts create 2 -n "By OS" --type doughnut --group-by OS.Type
octoxlabs dashboards charts update 12 --add-row 77c0de12-9b1f=Encryption     # the other rows stay
octoxlabs dashboards charts delete 12 --yes

octoxlabs dashboards widgets options query-trend                             # what this type takes
octoxlabs dashboards widgets create 2 query-trend --title "EDR trend" --option benchmark_query=68d3dcf0-d6fd \
    --option target=90 --option query_type=1
octoxlabs dashboards widgets update 7 --option target=95                     # the other options stay
```

The server finds a free place for a new chart or widget. Charts and widgets on an inventory's page cannot be changed.

## Activities and system logs

```shell
octoxlabs activities list --user admin --level error
octoxlabs activities list --verb "logged in unsuccessfully" --all -o jsonl
octoxlabs activities list --anonymous            # not signed in, or users since deleted
octoxlabs activities verbs                       # the kinds of activity, for --verb
octoxlabs activities get 884                     # with the record it was about
octoxlabs activities list --since 24h            # or --since 2026-12-01 --until 2026-12-07

octoxlabs activities system list --discovery 158 --level warning
octoxlabs activities system list --source aws-eks --text "timed out"
octoxlabs activities system clear --level debug  # asks first; --yes in scripts
octoxlabs activities system clear --until 2026-11-30 --yes
```

`--since` and `--until` take a date (`2026-12-01`), a time (`2026-12-01T09:00`, `2026-12-01T09:00+03:00`) or an age
counted back from now (`30m`, `24h`, `7d`, `2w`). A date covers the whole day, in the server's time zone; a time
without an offset is in your computer's. `--source` takes an adapter's slug, or a part of the platform, such as
`discovery`. The whole log of a discovery
downloads as a file with `octoxlabs discoveries logs ID`.

## Export and import

`octoxlabs export` saves records of a kind as a JSON file, the same file the web interface's Export/Import writes,
and `octoxlabs import` creates them on another installation:

```shell
octoxlabs export queries                              # every saved query, to queries-<date>-<id>.json
octoxlabs export dashboards --id 3 --id 7 -O dashboards.json
octoxlabs import dashboards.json --preview            # what it would do; imports nothing
octoxlabs import dashboards.json --wait
octoxlabs import --status 1a2b3c --wait               # an import started earlier
```

Kinds: `dashboards`, `queries`, `workflows`, `profiles`, `policies`, `report-schedules`, `tags`, `notes`, `groups`
and `users`. Dashboards and queries bring the saved queries they use. A saved query whose id is on the installation
already is replaced with the file's version, so `import` asks first; without a terminal it needs `--yes`. The
records are created in the background: with `--wait`, the command ends with exit code 11 when the import failed or
left records out, and the `errors` field says why. Users imported with an API token are created inactive, so that
they cannot sign in until an administrator activates them; the command warns how many. Files up to 50 MB are taken; those over 4 MB go up in parts.

## Calling the API directly

`octoxlabs api` sends a request to any endpoint, for what the commands do not cover yet. It signs in like the other
commands, writes the response, and ends with the same exit codes:

```shell
octoxlabs api /discoveries/last
octoxlabs api /adapters/connections -f enabled=true --paginate -o jsonl
octoxlabs api POST /reports/reports --input report.json
octoxlabs api PATCH /adapters/connections/13 -F enabled=false
octoxlabs api POST /discoveries/download -F discovery_id=158 -O discovery-158.log
```

Paths are written without `/api`, so the same command works in developer mode. `-f key=value` adds a string, and
`-F key=value` a JSON value (`-F ids=[1,2]`, `-F on=true`), or a file's text with `@FILE`. Fields are query
parameters of a `GET`, and the JSON body of other methods; `--input` gives a body from a file, or `-` for standard
input. `--paginate` follows the pages of a list and writes every result.

## Companies

On an installation that serves several companies, such as a partner's that runs one for each customer, the
companies, the domains they are served on and their admins can be listed, and domains added, renamed, moved and
removed:

```shell
octoxlabs companies list
octoxlabs companies get acme                  # by id or exact name, with its domains and admins
octoxlabs companies domains list --company acme
octoxlabs companies domains add acme.example.com --company acme
octoxlabs companies domains update acme.local --rename acme.lan
octoxlabs companies domains update 12 --company globex      # move it
octoxlabs companies domains delete acme.lan                  # asks first; --yes in scripts
octoxlabs companies admins list --company acme
```

Run these against the main host, the address you sign in to before you switch company: a company's own address does
not serve them, and the commands say so when `OCTOXLABS_URL` points at one.

Making a domain primary, renaming or moving a primary domain, and adding or removing company admins are left to the
web interface: switching to a company sends the browser to its primary domain with a sign-in token, so an API token
may not choose that address. The main host's own domains, and the one the CLI connects to, cannot be renamed, moved
or removed either.

## Settings

`octoxlabs settings` manages the platform's users, the groups that grant normal users their permissions and adapters,
and the permissions groups can grant. Users are named by id or username, groups by id or name, adapters by slug or
name, and permissions as `app.codename`:

```shell
octoxlabs settings users list --role normal
octoxlabs settings users create jdoe --email jdoe@example.com --first-name John --last-name Doe --group SOC
printf '%s' "$PASSWORD" | octoxlabs settings users create asmith ... --password-stdin
octoxlabs settings users create bsmith ... --ldap
octoxlabs settings users update jdoe --add-group Analysts --remove-group SOC
octoxlabs settings users update jdoe --deactivate

octoxlabs settings groups get SOC
octoxlabs settings groups create Analysts --permission users.view_devices --permission cases.view_case
octoxlabs settings groups update Analysts --add-user jdoe --add-adapter aws-ec2
octoxlabs settings permissions list --search device
```

A user created without `--password-stdin` or `--ldap` gets a random password, shown once in the result. An API token
creates users inactive: an administrator activates them in the web interface. Making administrators, activating
users, and changing the username, email or password a user signs in with are done there too.

The other settings:

```shell
octoxlabs settings system get                  # version, load, disk, Elasticsearch state
octoxlabs settings license get
octoxlabs settings license apply --file octox.license

octoxlabs settings schedules list
octoxlabs settings schedules create --at 04:00 --days weekdays
octoxlabs settings schedules update 2 --every 6h --enable

octoxlabs settings advanced update log_keep_days=30 mandatory_otp=true
octoxlabs settings ldap get                    # read-only

printf '%s' "$SMTP_PASSWORD" | octoxlabs settings smtp update --host mail.example.com --port 587 --tls \
    --username octox --password-stdin
octoxlabs settings smtp test --to soc@example.com
octoxlabs settings syslog update --host logs.example.com --protocol tcp
octoxlabs settings syslog test

printf '%s' "$AVM_TOKEN" | octoxlabs settings avm update --token-stdin --enable
octoxlabs settings avm update --enrichment-query 5f0c2a1e-vulns   # enrich only what this query matches
octoxlabs settings avm test
```

Schedule times are in the server's time zone; a discovery runs every 15 or 30 minutes, or every 1 to 11 hours.
`advanced update` takes the fields `advanced get` shows. The SMTP password is read only from standard input and never
shown; the stored one is kept unless a new one is given, so give it again when moving to another mail server. The
license key and text, the AVM token and the AVM proxy password are never shown.

## Lists

List commands show the first 20 records. `--limit N` shows up to N, `--page P` shows the P-th page of `--limit`
records, and `--all` shows every one; records are fetched page by page as they are written, so `--all -o jsonl`
streams any number of them. A line on standard error says where the records shown sit among all of them:

```text
$ octoxlabs discoveries list -o json > discoveries.json
Showing 20 of 141 discoveries. Use --page 2, --limit N or --all to see more.
$ octoxlabs discoveries list --page 2 -o json > discoveries.json
Showing 21-40 of 141 discoveries. Use --page 3 to see more.
```

`--page` reaches the first 10,000 records of an inventory search; `--all` reads any number of them.

## AI agents

[skills/octoxlabs/SKILL.md](skills/octoxlabs/SKILL.md) teaches Claude Code and other agents that read skills how to
work with the CLI. For Claude Code, copy its folder to your skills:

```shell
git clone --depth 1 https://github.com/octoxlabs/octoxlabs-cli.git
mkdir -p ~/.claude/skills && cp -R octoxlabs-cli/skills/octoxlabs ~/.claude/skills/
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
| 11   | Job failed: a job the command waited for, such as a discovery, a case creation or a report, ended with an error |
| 12   | Wait timed out: the job did not finish in time, and goes on running      |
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
