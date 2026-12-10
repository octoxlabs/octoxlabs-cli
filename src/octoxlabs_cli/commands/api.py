"""``octoxlabs api``: send a request to any endpoint, for the ones no command covers yet.

Authentication, renewing the access token, ``--dev`` and the exit codes work as for every other command, so a new
endpoint can be tried, or scripted, before the CLI has a command for it.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Annotated, Any, Final
from urllib.parse import parse_qsl, urlsplit

import requests
import typer
from octoxlabs import OctoxLabs

from octoxlabs_cli.commands._options import OutputOption
from octoxlabs_cli.errors import CLIError, ExitCode
from octoxlabs_cli.output import Output, OutputFormat
from octoxlabs_cli.state import get_state

METHODS: Final = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
PAGE_SIZE: Final = 500
CHUNK: Final = 65536

EPILOG = """[bold]Examples[/bold]

  octoxlabs api /discoveries/last
  octoxlabs api /adapters/connections -f enabled=false --paginate -o jsonl
  octoxlabs api POST /discoveries/discoveries -F adapterized_connections='[12]'
  octoxlabs api PATCH /queries/queries/abc -f name="Linux servers"
  octoxlabs api POST /export-import/export -f export_type=queries -O queries.json
  octoxlabs --dev api /api/me

PATH is the endpoint below the API's base URL, as the web interface calls it: without /api, which the CLI adds
(except in developer mode, where the server has none). The server's own paths that start with /api, such as /api/me,
keep it.

-f sends a value as text; -F reads it as JSON when it is JSON (true, 12, null, [1, 2]) and as text otherwise, and
@FILE reads it from a file (@- from standard input). For GET, fields are query parameters; for the other methods,
they are the JSON body.

The result is written as the server sent it: JSON, pretty-printed, or with -O the response saved to a file.
"""


def api(
    ctx: typer.Context,
    arguments: Annotated[
        list[str],
        typer.Argument(metavar="[METHOD] PATH", help="The HTTP method, GET by default, and the endpoint's path."),
    ],
    raw_fields: Annotated[
        list[str] | None,
        typer.Option("--raw-field", "-f", metavar="KEY=VALUE", show_default=False, help="A field, as text."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        typer.Option(
            "--field",
            "-F",
            metavar="KEY=VALUE",
            show_default=False,
            help="A field, read as JSON when it is JSON; @FILE reads the value from a file.",
        ),
    ] = None,
    input_file: Annotated[
        str | None,
        typer.Option(
            "--input",
            metavar="FILE",
            show_default=False,
            help="Send this JSON file as the request body; - reads it from standard input.",
        ),
    ] = None,
    paginate: Annotated[
        bool,
        typer.Option(
            "--paginate", help="For a GET of a list: fetch every page and write all of their results as one list."
        ),
    ] = False,
    save: Annotated[
        Path | None,
        typer.Option("--save", "-O", metavar="FILE", show_default=False, help="Save the response's body to FILE."),
    ] = None,
    output: OutputOption = None,
) -> None:
    """Send a request to any endpoint of the API and write the response."""
    method, path = _method_and_path(arguments)
    out = Output.choose(output)
    values = _fields(raw_fields or [], fields or [])
    if method == "GET" and input_file is not None:
        raise typer.BadParameter("a GET has no body; give its parameters as fields", param_hint="--input")
    if values and input_file is not None:
        raise typer.BadParameter("give the body as fields or as a file, not both", param_hint="--input")
    split = urlsplit(path)
    params: dict[str, Any] = dict(parse_qsl(split.query))
    path = split.path
    body: Any = None
    if input_file is not None:
        body = _read_json(input_file)
    elif method == "GET":
        params.update(values)
    elif values:
        body = values
    if paginate and method != "GET":
        raise typer.BadParameter("only a GET of a list has pages", param_hint="--paginate")
    if paginate and save is not None:
        raise typer.BadParameter("--paginate writes the results; save them with a shell redirect", param_hint="-O")

    client = get_state(ctx).client
    if paginate:
        _paginate(out, client, path, params)
        return
    with client.stream(method, path, params=params, json=body) as response:
        if save is not None:
            _save(response, save)
            out.message(f"Saved the response to {save}")
            return
        _write(out, response)


def _method_and_path(arguments: list[str]) -> tuple[str, str]:
    if len(arguments) == 1:
        method, path = "GET", arguments[0]
    elif len(arguments) == 2:
        method, path = arguments[0].upper(), arguments[1]
        if method not in METHODS:
            raise typer.BadParameter(f"unknown method {arguments[0]}; use {', '.join(METHODS)}", param_hint="METHOD")
    else:
        raise typer.BadParameter("give a path, or a method and a path", param_hint="[METHOD] PATH")
    if not path.startswith("/"):
        raise typer.BadParameter(f"the path starts with /, such as /{path}", param_hint="PATH")
    return method, path


def _fields(raw: list[str], typed: list[str]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for option, items, parse in (("-f", raw, False), ("-F", typed, True)):
        for item in items:
            key, separator, value = item.partition("=")
            if not separator or not key:
                raise typer.BadParameter(f"{item!r} is not KEY=VALUE", param_hint=option)
            values[key] = _typed(value) if parse else value
    return values


def _typed(value: str) -> Any:
    if value.startswith("@"):
        name = value[1:]
        return sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    try:
        return json.loads(value)
    except ValueError:
        return value


def _read_json(name: str) -> Any:
    text = sys.stdin.read() if name == "-" else Path(name).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except ValueError as error:
        raise typer.BadParameter(f"the file is not JSON: {error}", param_hint="--input") from None


def _is_json(response: requests.Response) -> bool:
    content_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    return content_type == "application/json" or content_type.endswith("+json")


def _write(out: Output, response: requests.Response) -> None:
    if not _is_json(response):
        stream = sys.stdout.buffer
        for chunk in response.iter_content(CHUNK):
            stream.write(chunk)
        stream.flush()
        return
    if not response.content:
        return
    data = response.json()
    if out.format is OutputFormat.JSONL:
        _write_lines(out, data if isinstance(data, list) else [data])
    else:
        _write_json(out, data)


def _write_json(out: Output, data: Any) -> None:
    out.stdout.write(json.dumps(data, indent=2, ensure_ascii=False))
    out.stdout.write("\n")


def _write_lines(out: Output, items: Iterable[Any]) -> None:
    for item in items:
        out.stdout.write(json.dumps(item, ensure_ascii=False))
        out.stdout.write("\n")


def _save(response: requests.Response, path: Path) -> None:
    with path.open("wb") as file:
        for chunk in response.iter_content(CHUNK):
            file.write(chunk)


def _paginate(out: Output, client: OctoxLabs, path: str, params: dict[str, Any]) -> None:
    size = params.pop("size", PAGE_SIZE)
    first = int(params.pop("page", 1))

    def results() -> Iterator[Any]:
        page = first
        while True:
            data = client.request("GET", path, params={**params, "page": page, "size": size})
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise CLIError(
                    f"GET {path} does not return pages of results",
                    exit_code=ExitCode.USAGE,
                    hint="Leave --paginate out for endpoints that are not lists.",
                )
            yield from data["results"]
            count = data.get("count")
            more = data.get("next") if "next" in data else isinstance(count, int) and page * int(size) < count
            if not data["results"] or not more:
                return
            page += 1

    if out.format is OutputFormat.JSONL:
        _write_lines(out, results())
    else:
        _write_json(out, list(results()))
