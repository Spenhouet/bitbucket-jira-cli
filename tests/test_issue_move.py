"""Tests for `bj issue move` (change issue type or parent via the bulk move API)."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from bitbucket_jira_cli._async import run
from bitbucket_jira_cli.api.jira import JiraClient
from bitbucket_jira_cli.commands import issue as issue_cmd
from bitbucket_jira_cli.main import app

runner = CliRunner()

ISSUE_TYPES = [
    {"id": "10001", "name": "Story", "subtask": False},
    {"id": "10002", "name": "Subtask", "subtask": True},
]

INFER = {
    "inferClassificationDefaults": True,
    "inferFieldDefaults": True,
    "inferStatusDefaults": True,
    "inferSubtaskTypeDefault": True,
}


class FakeJira:
    """Stand-in for JiraClient recording the bulk move request."""

    def __init__(self) -> None:
        self.moves: list[tuple[dict[str, Any], bool]] = []
        self.tasks: list[dict[str, Any]] = [{"status": "COMPLETE"}]

    async def __aenter__(self) -> "FakeJira":
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        return False

    async def get_issue(self, key: str, **_kwargs: Any) -> dict[str, Any]:
        return {"key": key, "fields": {"project": {"key": key.partition("-")[0]}}}

    async def get_project(self, key: str) -> dict[str, Any]:
        return {"key": key, "issueTypes": ISSUE_TYPES}

    async def bulk_move_issues(self, mapping: dict[str, Any], *, notify: bool = True) -> str:
        self.moves.append((mapping, notify))
        return "task-1"

    async def get_bulk_task(self, _task_id: str) -> dict[str, Any]:
        return self.tasks.pop(0)


@pytest.fixture
def fake_jira(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeJira:
    """Point the issue commands at a fake Jira and an empty config dir."""
    monkeypatch.setenv("BJ_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(issue_cmd, "_BULK_POLL_SECONDS", 0)
    client = FakeJira()
    monkeypatch.setattr(issue_cmd, "jira_client", lambda _config: client)
    return client


def test_move_to_subtask_targets_the_parent(fake_jira: FakeJira) -> None:
    """Moving under a parent puts the parent key into the target."""
    result = runner.invoke(
        app, ["issue", "move", "proj-2", "--type", "subtask", "--parent", "proj-1"]
    )
    assert result.exit_code == 0, result.output
    expected = {"PROJ,10002,PROJ-1": {"issueIdsOrKeys": ["PROJ-2"], **INFER}}
    assert fake_jira.moves == [(expected, True)]


def test_move_groups_issues_by_project(fake_jira: FakeJira) -> None:
    """Each issue keeps its project, so issues from two projects get two targets."""
    result = runner.invoke(app, ["issue", "move", "A-1", "A-2", "B-1", "--type", "Story"])
    assert result.exit_code == 0, result.output
    assert set(fake_jira.moves[0][0]) == {"A,10001", "B,10001"}


def test_move_without_notification(fake_jira: FakeJira) -> None:
    """--no-notify turns the bulk notification off."""
    result = runner.invoke(app, ["issue", "move", "PROJ-2", "--type", "Story", "--no-notify"])
    assert result.exit_code == 0, result.output
    assert fake_jira.moves[0][1] is False


def test_move_waits_for_the_task(fake_jira: FakeJira) -> None:
    """The command polls until the bulk task finishes."""
    fake_jira.tasks = [{"status": "ENQUEUED"}, {"status": "RUNNING"}, {"status": "COMPLETE"}]
    result = runner.invoke(app, ["issue", "move", "PROJ-2", "--type", "Story"])
    assert result.exit_code == 0, result.output
    assert fake_jira.tasks == []


def test_move_to_subtask_needs_a_parent(fake_jira: FakeJira) -> None:
    """A sub-task type without --parent fails before any move starts."""
    result = runner.invoke(app, ["issue", "move", "PROJ-2", "--type", "Subtask"])
    assert result.exit_code != 0
    assert fake_jira.moves == []


def test_move_unknown_type_fails(fake_jira: FakeJira) -> None:
    """An issue type the project doesn't have fails before any move starts."""
    result = runner.invoke(app, ["issue", "move", "PROJ-2", "--type", "Epic"])
    assert result.exit_code != 0
    assert fake_jira.moves == []


@pytest.mark.parametrize(
    "task",
    [
        {"status": "COMPLETE", "failedAccessibleIssues": {"10010": ["Not allowed"]}},
        {"status": "COMPLETE", "invalidOrInaccessibleIssueCount": 1},
        {"status": "FAILED"},
    ],
)
def test_move_reports_failures(fake_jira: FakeJira, task: dict[str, Any]) -> None:
    """A finished task that did not move every issue exits with an error."""
    fake_jira.tasks = [task]
    result = runner.invoke(app, ["issue", "move", "PROJ-2", "--type", "Story"])
    assert result.exit_code != 0


def test_bulk_move_request_body() -> None:
    """The client posts the mapping and notification flag and returns the task id."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"taskId": "10641"})

    async def _move() -> str:
        client = JiraClient("https://ex.atlassian.net/rest/api/3", "Basic dummy")
        client._client = httpx.AsyncClient(
            base_url="https://ex.atlassian.net/rest/api/3", transport=httpx.MockTransport(handler)
        )
        async with client:
            return await client.bulk_move_issues({"PROJ,10001": {"issueIdsOrKeys": ["PROJ-2"]}})

    assert run(_move()) == "10641"
    assert seen[0].url.path == "/rest/api/3/bulk/issues/move"
    assert json.loads(seen[0].content) == {
        "sendBulkNotification": True,
        "targetToSourcesMapping": {"PROJ,10001": {"issueIdsOrKeys": ["PROJ-2"]}},
    }
