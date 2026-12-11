from __future__ import annotations

import pytest

from octoxlabs_cli.query_fields import fields_in, missing_fields, suggestion

KNOWN = {"Hostname", "Category", "LastSeen", "OS.Type", "WindowsFeatures.Name", "WindowsFeatures.Version", "Adapters"}


@pytest.mark.parametrize(
    ("query", "fields"),
    [
        ("OS.Type = Windows Server", ["OS.Type"]),
        ("hostname ~ web AND (Category is EMPTY OR NOT LastSeen >= now-7d/d)", ["hostname", "Category", "LastSeen"]),
        (
            "{WindowsFeatures[Name ~ ASP.NET;; Version < 4.8.4813.0]}",
            ["WindowsFeatures.Name", "WindowsFeatures.Version"],
        ),
        ("Adapters IN [[aws-ec2, azure]] or Category=Server", ["Adapters", "Category"]),
        ("Hostname RE //a=b|c ~ d AND e = f//", ["Hostname"]),
        ("Hostname startswith ip-10 and Hostname endswith .local", ["Hostname"]),
        ("LastSeen last now-7d/d", ["LastSeen"]),
        ("Query is 68d3dcf0-d6fd AND Foo = 1", ["Foo"]),
        ("web-01", []),
        ("", []),
    ],
)
def test_the_fields_a_query_compares(query: str, fields: list[str]) -> None:
    assert fields_in(query) == fields


def test_missing_fields() -> None:
    query = (
        "hostname = a AND OS = b AND Specifics.aws-ec2.InstanceType = t3 AND {WindowsFeatures[Nope = 1]} AND Foo = 2"
    )

    assert missing_fields(query, KNOWN) == ["WindowsFeatures.Nope", "hostname", "Foo"]
    assert missing_fields("OS.Type = Windows AND Category is EMPTY", KNOWN) == []


def test_suggestion() -> None:
    assert suggestion("hostname", KNOWN) == "Hostname"
    assert suggestion("Foo", KNOWN) is None
