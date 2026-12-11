from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import responses
from responses import matchers

from octoxlabs_cli import prompts
from octoxlabs_cli.errors import ExitCode
from tests.conftest import BASE_URL, run

pytestmark = pytest.mark.usefixtures("configured")

ACTIVITIES_URL = f"{BASE_URL}/activities/activities"
VERBS_URL = f"{BASE_URL}/activities/verbs"
SYSTEM_URL = f"{BASE_URL}/activities/system"
LOGS_URL = f"{BASE_URL}/discoveries/download"
USERS_URL = f"{BASE_URL}/users/users"


def activity(**fields: Any) -> dict[str, Any]:
    return {
        "id": 884,
        "verb": 2,
        "level": 3,
        "activity_verb": "removed",
        "ip_address": "10.0.0.5",
        "user_agent": "octoxlabs-cli/1.0",
        "request_path": "/connectors/connectors/2",
        "text": "admin removed dmz connector",
        "timestamp": "2026-12-10T17:06:45+03:00",
        **fields,
    }


LOG = {
    "adapter_name": "discovery",
    "discovery_id": 158,
    "log_date": "2026-12-10T14:00:00+00:00",
    "log_level": "WARNING",
    "message": "Slow answer.",
}
USER = {"id": 7, "username": "jdoe", "email": "", "first_name": "", "last_name": "", "role": "normal"}


@pytest.mark.usefixtures("token_exchange")
def test_list_activities(mocked: responses.RequestsMock) -> None:
    mocked.get(USERS_URL, json={"count": 1, "results": [USER]})
    mocked.get(f"{USERS_URL}/3", json=USER | {"id": 3, "username": "ada"})
    mocked.get(
        VERBS_URL,
        json=[{"verb_id": 4, "verb_name": "logged in successfully"}, {"verb_id": 5, "verb_name": "logged in x"}],
        match=[matchers.query_string_matcher("search=logged+in+successfully")],
    )
    mocked.get(
        ACTIVITIES_URL,
        json={"count": 1, "results": [activity()]},
        match=[matchers.query_string_matcher("user__in=7%2C3&level=4&verb=4&search=dmz&page=1&size=20")],
    )

    result = run(
        "activities", "list", "--user", "jdoe", "-u", "3", "--level", "error", "--verb", "logged in successfully",
        "-s", "dmz",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "id": 884,
            "timestamp": "2026-12-10T17:06:45+03:00",
            "level": "warning",
            "verb": "removed",
            "verb_id": 2,
            "text": "admin removed dmz connector",
            "ip_address": "10.0.0.5",
            "user_agent": "octoxlabs-cli/1.0",
            "request_path": "/connectors/connectors/2",
        }
    ]


@pytest.mark.usefixtures("token_exchange")
def test_anonymous_activities_of_a_verb_id(mocked: responses.RequestsMock) -> None:
    mocked.get(
        ACTIVITIES_URL,
        json={"count": 0, "results": []},
        match=[matchers.query_string_matcher("user__isnull=true&verb=5&page=1&size=20")],
    )

    assert run("activities", "list", "--anonymous", "--verb", "5").exit_code == 0


@pytest.mark.usefixtures("token_exchange")
@pytest.mark.parametrize(
    ("verbs", "message", "code"),
    [
        ([], "No kind of activity is called nope", ExitCode.NOT_FOUND),
        (
            [{"verb_id": 4, "verb_name": "logged in successfully"}, {"verb_id": 5, "verb_name": "logged in no"}],
            "2 kinds of activity match nope: 'logged in successfully', 'logged in no'",
            ExitCode.USAGE,
        ),
    ],
)
def test_a_verb_that_names_none_or_many(
    mocked: responses.RequestsMock, verbs: list[dict[str, Any]], message: str, code: ExitCode
) -> None:
    mocked.get(VERBS_URL, json=verbs)

    result = run("activities", "list", "--verb", "nope")

    assert result.exit_code == code
    assert message in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_a_verb_that_matches_one(mocked: responses.RequestsMock) -> None:
    mocked.get(VERBS_URL, json=[{"verb_id": 20, "verb_name": "OTP enabled"}])
    mocked.get(
        ACTIVITIES_URL,
        json={"count": 0, "results": []},
        match=[matchers.query_string_matcher("verb=20&page=1&size=20")],
    )

    assert run("activities", "list", "--verb", "otp en").exit_code == 0


def test_users_and_anonymous_together(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLUMNS", "200")

    result = run("activities", "list", "--user", "a", "--anonymous")

    assert result.exit_code == ExitCode.USAGE
    assert "give --user or --anonymous, not both" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_get_activity_and_verbs(mocked: responses.RequestsMock) -> None:
    mocked.get(f"{ACTIVITIES_URL}/884", json=activity(data={"name": "dmz"}))
    mocked.get(VERBS_URL, json=[{"verb_id": 20, "verb_name": "OTP enabled"}])

    assert json.loads(run("activities", "get", "884").stdout)["data"] == {"name": "dmz"}
    assert json.loads(run("activities", "verbs").stdout) == [{"id": 20, "name": "OTP enabled"}]


@pytest.mark.usefixtures("token_exchange")
def test_system_logs(mocked: responses.RequestsMock) -> None:
    mocked.get(
        SYSTEM_URL,
        json={"count": 1, "results": [LOG]},
        match=[
            matchers.query_string_matcher(
                "level=WARNING&adapter_slug=aws-eks&module=fetch&discovery_id=158&text=slow&page=1&size=20"
            )
        ],
    )

    result = run(
        "activities", "system", "list", "--level", "warning", "--adapter", "aws-eks", "--module", "fetch", "-d", "158",
        "-s", "slow",
    )  # fmt: skip

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "date": "2026-12-10T14:00:00+00:00",
            "level": "WARNING",
            "source": "discovery",
            "discovery_id": 158,
            "module": None,
            "message": "Slow answer.",
        }
    ]


@pytest.mark.usefixtures("token_exchange")
def test_clear_system_logs_asks_first(mocked: responses.RequestsMock) -> None:
    mocked.get(SYSTEM_URL, json={"count": 12, "results": []})

    result = run("activities", "system", "clear", "--level", "debug")

    assert result.exit_code == ExitCode.USAGE
    assert "Clearing system logs needs a confirmation" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_clear_system_logs(mocked: responses.RequestsMock) -> None:
    mocked.get(
        SYSTEM_URL,
        json={"count": 12, "results": []},
        match=[matchers.query_string_matcher("level=DEBUG&discovery_id=120&page=1&size=1")],
    )
    mocked.delete(SYSTEM_URL, status=204, match=[matchers.query_string_matcher("level=DEBUG&discovery_id=120")])

    result = run("activities", "system", "clear", "--level", "debug", "-d", "120", "--yes", "-o", "table")

    assert (result.exit_code, result.stdout) == (0, "Clearing 12 system logs\n")


@pytest.mark.usefixtures("token_exchange")
def test_clearing_every_system_log_says_so(mocked: responses.RequestsMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompts, "can_prompt", lambda: True)
    mocked.get(SYSTEM_URL, json={"count": 22100, "results": []})

    result = run("activities", "system", "clear", stdin="n\n")

    assert "Delete every system log, 22100 of them?" in result.stderr
    assert result.exit_code != 0


PROBE = "since=-&page=1&size=1"
RANGE_REFUSED = {"since": ["Use an ISO 8601 date or date-time."]}


@pytest.mark.usefixtures("token_exchange")
def test_activities_in_a_date_range(mocked: responses.RequestsMock) -> None:
    mocked.get(ACTIVITIES_URL, status=400, json=RANGE_REFUSED, match=[matchers.query_string_matcher(PROBE)])
    mocked.get(
        ACTIVITIES_URL,
        json={"count": 1, "results": [activity()]},
        match=[matchers.query_string_matcher("since=2026-12-01&until=2026-12-07&page=1&size=20")],
    )

    result = run("activities", "list", "--since", "2026-12-01", "--until", "2026-12-07")

    assert result.exit_code == 0, result.stderr
    assert [item["id"] for item in json.loads(result.stdout)] == [884]


def test_a_bad_bound_names_its_option() -> None:
    result = run("activities", "list", "--until", "last tuesday")

    assert result.exit_code == ExitCode.USAGE
    assert "--until" in result.stderr
    assert "an age (30m, 24h, 7d, 2w)" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_system_logs_since_a_time(mocked: responses.RequestsMock) -> None:
    mocked.get(SYSTEM_URL, status=400, json=RANGE_REFUSED, match=[matchers.query_string_matcher(PROBE)])
    mocked.get(
        SYSTEM_URL,
        json={"count": 1, "results": [LOG]},
        match=[matchers.query_string_matcher("since=2026-12-01T09%3A00%3A00%2B03%3A00&page=1&size=20")],
    )

    result = run("activities", "system", "list", "--since", "2026-12-01T09:00+03:00")

    assert result.exit_code == 0, result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_a_server_without_date_filters_is_named(mocked: responses.RequestsMock) -> None:
    mocked.get(SYSTEM_URL, json={"count": 1, "results": [LOG]}, match=[matchers.query_string_matcher(PROBE)])

    result = run("activities", "system", "list", "--since", "7d")

    assert result.exit_code == ExitCode.ERROR
    assert "cannot filter /activities/system by date" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_clear_system_logs_before_a_day(mocked: responses.RequestsMock) -> None:
    mocked.get(SYSTEM_URL, status=400, json=RANGE_REFUSED, match=[matchers.query_string_matcher(PROBE)])
    mocked.get(
        SYSTEM_URL,
        json={"count": 40, "results": []},
        match=[matchers.query_string_matcher("until=2026-11-30&page=1&size=1")],
    )
    mocked.delete(SYSTEM_URL, status=204, match=[matchers.query_string_matcher("until=2026-11-30")])

    result = run("activities", "system", "clear", "--until", "2026-11-30", "--yes")

    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout) == {"cleared": 40, "filters": {"until": "2026-11-30"}}


LOG_FILE = b"[2026-12-10: INFO ID/158] name=discovery module= message=Discovery started.\n"


@pytest.mark.usefixtures("token_exchange")
def test_download_logs(mocked: responses.RequestsMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    mocked.post(
        LOGS_URL,
        body=LOG_FILE,
        headers={"Content-Disposition": "attachment; filename=discovery-158-v6110.log"},
        match=[
            matchers.json_params_matcher(
                {"discovery_id": 158, "level": "ERROR", "adapter_slug": "aws-eks", "module": "m", "query_text": "t"}
            )
        ],
    )

    result = run("discoveries", "logs", "158", "--level", "error", "--source", "aws-eks", "--module", "m", "-s", "t")

    assert result.exit_code == 0, result.stderr
    assert (tmp_path / "discovery-158-v6110.log").read_bytes() == LOG_FILE
    assert "Saved the logs of discovery 158 to discovery-158-v6110.log" in result.stderr


@pytest.mark.usefixtures("token_exchange")
def test_download_logs_to_standard_output(mocked: responses.RequestsMock) -> None:
    mocked.post(LOGS_URL, body=LOG_FILE)

    result = run("discoveries", "logs", "158", "-O", "-")

    assert (result.exit_code, result.stdout_bytes) == (0, LOG_FILE)


@pytest.mark.usefixtures("token_exchange")
def test_download_logs_keeps_a_file_that_is_there(mocked: responses.RequestsMock, tmp_path: Path) -> None:
    target = tmp_path / "logs.txt"
    target.write_text("mine")
    mocked.post(LOGS_URL, body=LOG_FILE)
    mocked.post(LOGS_URL, body=LOG_FILE)

    kept = run("discoveries", "logs", "158", "-O", str(target))
    missing = run("discoveries", "logs", "158", "-O", str(tmp_path / "no" / "such" / "x.log"))

    assert kept.exit_code == ExitCode.USAGE
    assert "is there already" in kept.stderr
    assert target.read_text() == "mine"
    assert missing.exit_code == ExitCode.ERROR
    assert "Could not save the logs of discovery 158" in missing.stderr


def test_parse_moment() -> None:
    from datetime import date, datetime, timedelta, timezone

    from octoxlabs_cli.commands._options import parse_moment

    assert parse_moment(None) is None
    assert parse_moment("2026-12-01") == date(2026, 12, 1)
    aware = parse_moment("2026-12-01T09:00+03:00")
    assert aware == datetime(2026, 12, 1, 9, tzinfo=timezone(timedelta(hours=3)))
    naive = parse_moment("2026-12-01T09:00")
    assert isinstance(naive, datetime)
    assert naive.tzinfo is not None  # this computer's time zone
    age = parse_moment(" 2W ")
    assert isinstance(age, datetime)
    assert (
        timedelta(weeks=2) - timedelta(minutes=1) < datetime.now().astimezone() - age < timedelta(weeks=2, minutes=1)
    )
