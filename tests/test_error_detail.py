"""Tests for turning backend error responses into a readable message."""

from typing import Any

import httpx
import pytest

from bitbucket_jira_cli.api.base import BaseAsyncClient


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"error": {"message": "Repository not found"}}, "Repository not found"),
        ({"errorMessages": ["Issue does not exist"]}, "Issue does not exist"),
        ({"errors": {"summary": "Summary is required"}}, "summary: Summary is required"),
        (
            {"errors": [{"message": "Target type is invalid"}, {"message": "No permission"}]},
            "Target type is invalid; No permission",
        ),
        ({"errors": ["Plain message"]}, "Plain message"),
    ],
)
def test_error_detail_reads_the_message(body: dict[str, Any], expected: str) -> None:
    """Each known error body shape yields its message text."""
    response = httpx.Response(400, json=body)
    assert BaseAsyncClient._error_detail(response) == expected
