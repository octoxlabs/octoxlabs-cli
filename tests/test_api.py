from __future__ import annotations

import json
from pathlib import Path

import pytest
import responses
from responses import matchers

from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, INSTANCE_URL, make_jwt, run

pytestmark = pytest.mark.usefixtures("configured")


@pytest.mark.usefixtures("token_exchange")
def test_get_writes_the_json(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json={"id": 9}, match=[matchers.query_string_matcher("a=1&b=x")])

    result = run("api", "/discoveries/last?a=1", "-f", "b=x")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"id": 9}


@pytest.mark.usefixtures("token_exchange")
def test_fields_are_the_body_of_other_methods(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    note = tmp_path / "note.txt"
    note.write_text("from a file")
    mocked.post(
        f"{BASE_URL}/x",
        json=[1, 2],
        match=[
            matchers.json_params_matcher(
                {"name": "n", "ids": [12], "on": True, "none": None, "text": "plain", "note": "from a file"}
            )
        ],
    )

    result = run(
        "api", "post", "/x", "-f", "name=n", "-F", "ids=[12]", "-F", "on=true", "-F", "none=null",
        "-F", "text=plain", "-F", f"note=@{note}",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [1, 2]


@pytest.mark.usefixtures("token_exchange")
def test_a_field_from_standard_input(mocked: responses.RequestsMock) -> None:
    mocked.patch(f"{BASE_URL}/x", json={}, match=[matchers.json_params_matcher({"text": "piped"})])

    result = run("api", "PATCH", "/x", "-F", "text=@-", stdin="piped")

    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_input_file_is_the_body(mocked: responses.RequestsMock) -> None:
    mocked.put(f"{BASE_URL}/x", status=204, match=[matchers.json_params_matcher({"a": [1]})])

    result = run("api", "PUT", "/x", "--input", "-", stdin='{"a": [1]}')

    assert result.exit_code == 0, result.stderr
    assert result.stdout == ""


@pytest.mark.usefixtures("token_exchange")
def test_jsonl_writes_one_item_a_line(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/list", json=[{"a": 1}, {"a": 2}])
    mocked.get(f"{BASE_URL}/one", json={"a": 3})

    assert run("api", "/list", "-o", "jsonl").stdout == '{"a": 1}\n{"a": 2}\n'
    assert run("api", "/one", "-o", "jsonl").stdout == '{"a": 3}\n'


@pytest.mark.usefixtures("token_exchange")
def test_paginate_fetches_every_page(mocked: responses.RequestsMock) -> None:
    url = f"{BASE_URL}/adapters/connections"
    mocked.get(
        url,
        json={"count": 3, "next": "x", "results": [{"id": 1}, {"id": 2}]},
        match=[matchers.query_string_matcher("enabled=true&page=1&size=2")],
    )
    mocked.get(
        url,
        json={"count": 3, "next": None, "results": [{"id": 3}]},
        match=[matchers.query_string_matcher("enabled=true&page=2&size=2")],
    )

    result = run("api", "/adapters/connections?size=2", "-f", "enabled=true", "--paginate")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [{"id": 1}, {"id": 2}, {"id": 3}]


@pytest.mark.usefixtures("token_exchange")
def test_paginate_by_count_without_next_links(mocked: responses.RequestsMock) -> None:
    url = f"{BASE_URL}/things"
    mocked.get(
        url,
        json={"count": 3, "results": [{"id": 1}, {"id": 2}]},
        match=[matchers.query_string_matcher("page=1&size=2")],
    )
    mocked.get(url, json={"count": 3, "results": [{"id": 3}]}, match=[matchers.query_string_matcher("page=2&size=2")])

    result = run("api", "/things", "-f", "size=2", "--paginate", "-o", "jsonl")

    assert result.stdout == '{"id": 1}\n{"id": 2}\n{"id": 3}\n'


@pytest.mark.usefixtures("token_exchange")
def test_paginate_of_something_that_is_not_a_list(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/discoveries/last", json={"id": 9})

    result = run("api", "/discoveries/last", "--paginate")

    assert result.exit_code == ExitCode.USAGE
    assert "does not return pages of results" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_a_file_is_written_as_it_comes(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/log", body=b"line 1\nline 2\n", content_type="text/plain")

    result = run("api", "/log")

    assert result.exit_code == 0, result.stderr
    assert result.stdout == "line 1\nline 2\n"


@pytest.mark.usefixtures("token_exchange")
def test_save_writes_the_body_to_a_file(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    mocked.post(f"{BASE_URL}/export", json={"results": []})
    target = tmp_path / "out.json"

    result = run("api", "POST", "/export", "-f", "export_type=queries", "-O", str(target))

    assert result.exit_code == 0, result.stderr
    assert json.loads(target.read_text()) == {"results": []}
    assert f"Saved the response to {target}" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_an_empty_json_body(mocked: responses.RequestsMock) -> None:
    mocked.delete(f"{BASE_URL}/x/1", status=204, content_type="application/json")

    result = run("api", "DELETE", "/x/1")

    assert (result.exit_code, result.stdout) == (0, "")


@pytest.mark.usefixtures("token_exchange")
def test_errors_end_with_their_exit_code(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{BASE_URL}/missing", status=404, json={"detail": "Not found."})

    result = run("api", "/missing")

    assert result.exit_code == ExitCode.NOT_FOUND
    assert "Not found." in result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["api"], "Missing argument"),
        (["api", "GET", "/a", "/b"], "give a path, or a method and a path"),
        (["api", "FETCH", "/a"], "unknown method FETCH"),
        (["api", "discoveries"], "the path starts with /"),
        (["api", "/a", "-f", "novalue"], "is not KEY=VALUE"),
        (["api", "/a", "--input", "-"], "a GET has no body"),
        (["api", "POST", "/a", "-f", "a=1", "--input", "-"], "as fields or as a file, not both"),
        (["api", "POST", "/a", "--paginate"], "only a GET of a list has pages"),
        (["api", "/a", "--paginate", "-O", "x"], "save them with a shell redirect"),
        (["api", "POST", "/a", "--input", "-"], "the file is not JSON"),
    ],
)
def test_usage_errors(args: list[str], message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")  # Typer boxes usage errors; a wide box keeps a message on one line.

    result = run(*args, stdin="not json")

    assert result.exit_code == ExitCode.USAGE
    assert message in result.stderr


def test_dev_mode_talks_to_the_development_server(
    mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOXLABS_DEV_URL", "http://localhost:8000")
    mocked.post("http://localhost:8000/api/token/token", json={"access": make_jwt()})
    mocked.get("http://localhost:8000/discoveries/last", json={"id": 1})

    result = run("--dev", "api", "/discoveries/last")

    assert result.exit_code == 0, result.stderr
    assert INSTANCE_URL not in result.stdout
