"""Jira Cloud REST API v3 async client.

Uses the current ``/search/jql`` endpoint (the old ``/search`` was removed).
Bodies (comments, descriptions) are ADF documents — see ``api.adf``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any
from typing import BinaryIO

import httpx

from bitbucket_jira_cli.api.base import DEFAULT_TIMEOUT
from bitbucket_jira_cli.api.base import BaseAsyncClient
from bitbucket_jira_cli.errors import ApiError

if TYPE_CHECKING:
    from pathlib import Path


async def fetch_cloud_id(site: str) -> str:
    """Resolve a site's cloudId from its public tenant_info endpoint.

    Needed to address a site through the api.atlassian.com/ex/jira/{cloudId}
    gateway (scoped-token mode). No authentication required.
    """
    backend = "Jira"
    url = site.rstrip("/") + "/_edge/tenant_info"
    async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT, follow_redirects=True) as client:
        response = await client.get(url)
    if response.status_code >= httpx.codes.BAD_REQUEST:
        msg = f"could not resolve cloudId from {url}"
        raise ApiError(backend, response.status_code, msg)
    cloud_id = response.json().get("cloudId")
    if not cloud_id:
        msg = "tenant_info returned no cloudId"
        raise ApiError(backend, response.status_code, msg)
    return str(cloud_id)


class JiraClient(BaseAsyncClient):
    backend = "Jira"

    def __init__(self, base_url: str, authorization: str) -> None:
        super().__init__(base_url, {"Authorization": authorization})

    # -- identity -----------------------------------------------------------
    async def myself(self) -> dict[str, Any]:
        return await self.get_json("/myself")

    async def get_project(self, key: str) -> dict[str, Any]:
        return await self.get_json(f"/project/{key}")

    # -- issues -------------------------------------------------------------
    async def get_issue(
        self, key: str, *, fields: list[str] | None = None, expand: list[str] | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if fields:
            params["fields"] = ",".join(fields)
        if expand:
            params["expand"] = ",".join(expand)
        return await self.get_json(f"/issue/{key}", params=params or None)

    async def get_editmeta(self, key: str) -> dict[str, Any]:
        data = await self.get_json(f"/issue/{key}/editmeta")
        return data.get("fields", {})

    async def search_assignable_users(
        self, query: str, *, issue_key: str, limit: int = 10
    ) -> list[dict[str, Any]]:
        return await self.get_json(
            "/user/assignable/search",
            params={"query": query, "issueKey": issue_key, "maxResults": limit},
        )

    async def create_issue(self, body: dict[str, Any]) -> dict[str, Any]:
        response = await self.request("POST", "/issue", json=body)
        return response.json()

    async def edit_issue(self, key: str, body: dict[str, Any]) -> None:
        await self.request("PUT", f"/issue/{key}", json=body)

    async def bulk_move_issues(
        self, target_to_sources: dict[str, dict[str, Any]], *, notify: bool = True
    ) -> str:
        """Start a bulk move (new project, issue type or parent) and return its task id.

        Each key of ``target_to_sources`` is ``"PROJECT,ISSUETYPE_ID"`` or
        ``"PROJECT,ISSUETYPE_ID,PARENT"``; turning notifications off needs admin rights.
        """
        body = {
            "sendBulkNotification": notify,
            "targetToSourcesMapping": target_to_sources,
        }
        response = await self.request("POST", "/bulk/issues/move", json=body)
        return str(response.json()["taskId"])

    async def get_bulk_task(self, task_id: str) -> dict[str, Any]:
        return await self.get_json(f"/bulk/queue/{task_id}")

    async def search(
        self, jql: str, *, fields: list[str] | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        token: str | None = None
        payload_fields = fields or [
            "summary",
            "status",
            "assignee",
            "issuetype",
            "priority",
            "updated",
        ]
        while True:
            body: dict[str, Any] = {
                "jql": jql,
                "maxResults": min(limit - len(issues), 100),
                "fields": payload_fields,
            }
            if token:
                body["nextPageToken"] = token
            response = await self.request("POST", "/search/jql", json=body)
            data = response.json()
            issues.extend(data.get("issues", []))
            token = data.get("nextPageToken")
            if not token or len(issues) >= limit:
                break
        return issues[:limit]

    # -- attachments --------------------------------------------------------
    async def list_attachments(self, key: str) -> list[dict[str, Any]]:
        issue = await self.get_issue(key, fields=["attachment"])
        return issue.get("fields", {}).get("attachment") or []

    async def download_attachment(self, attachment_id: str, sink: BinaryIO) -> int:
        """Write an attachment's content to ``sink``, following Jira's media redirect."""
        return await self.download(f"/attachment/content/{attachment_id}", sink)

    async def upload_attachment(self, key: str, path: Path) -> list[dict[str, Any]]:
        """Attach a local file to an issue and return the attachments Jira created.

        Jira reads the file from the ``file`` form field and rejects the upload
        without the ``X-Atlassian-Token`` header (XSRF protection).
        """
        with path.open("rb") as handle:
            response = await self.request(
                "POST",
                f"/issue/{key}/attachments",
                files={"file": (path.name, handle)},
                headers={"X-Atlassian-Token": "no-check"},
            )
        return response.json()

    # -- comments -----------------------------------------------------------
    async def add_comment(self, key: str, adf_body: dict[str, Any]) -> dict[str, Any]:
        response = await self.request("POST", f"/issue/{key}/comment", json={"body": adf_body})
        return response.json()

    async def list_comments(self, key: str) -> list[dict[str, Any]]:
        data = await self.get_json(f"/issue/{key}/comment")
        return data.get("comments", [])

    # -- transitions --------------------------------------------------------
    async def get_transitions(self, key: str) -> list[dict[str, Any]]:
        data = await self.get_json(f"/issue/{key}/transitions")
        return data.get("transitions", [])

    async def transition_issue(self, key: str, transition_id: str) -> None:
        await self.request(
            "POST", f"/issue/{key}/transitions", json={"transition": {"id": transition_id}}
        )

    # -- remote links (link a PR URL to an issue) ---------------------------
    async def create_remote_link(
        self, key: str, url: str, title: str, *, global_id: str | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"object": {"url": url, "title": title}}
        if global_id:
            body["globalId"] = global_id
        response = await self.request("POST", f"/issue/{key}/remotelink", json=body)
        return response.json()

    async def get_remote_links(self, key: str) -> list[dict[str, Any]]:
        return await self.get_json(f"/issue/{key}/remotelink")

    async def delete_remote_link(self, key: str, link_id: str) -> None:
        await self.request("DELETE", f"/issue/{key}/remotelink/{link_id}")

    # -- issue links (issue-to-issue relationships) -------------------------
    async def list_issue_link_types(self) -> list[dict[str, Any]]:
        data = await self.get_json("/issueLinkType")
        return data.get("issueLinkTypes", [])

    async def create_issue_link(self, type_name: str, inward_key: str, outward_key: str) -> None:
        """Link two issues: the link reads "inward_key <outward description> outward_key"."""
        body = {
            "type": {"name": type_name},
            "inwardIssue": {"key": inward_key},
            "outwardIssue": {"key": outward_key},
        }
        await self.request("POST", "/issueLink", json=body)

    async def delete_issue_link(self, link_id: str) -> None:
        await self.request("DELETE", f"/issueLink/{link_id}")

    async def delete_issue(self, key: str) -> None:
        await self.request("DELETE", f"/issue/{key}")

    # -- versions / releases ------------------------------------------------
    async def list_versions(self, project: str) -> list[dict[str, Any]]:
        return await self.get_json(f"/project/{project}/versions")

    async def get_version(self, version_id: str) -> dict[str, Any]:
        return await self.get_json(f"/version/{version_id}")

    async def create_version(self, body: dict[str, Any]) -> dict[str, Any]:
        response = await self.request("POST", "/version", json=body)
        return response.json()

    async def update_version(self, version_id: str, body: dict[str, Any]) -> dict[str, Any]:
        response = await self.request("PUT", f"/version/{version_id}", json=body)
        return response.json()

    async def delete_version(self, version_id: str) -> None:
        await self.request("DELETE", f"/version/{version_id}")

    # -- agile boards / sprints (project-planning analog) ------------------
    def _root(self) -> str:
        """Site root the REST base hangs off: the site host or the gateway prefix."""
        return str(self._client.base_url).rstrip("/").removesuffix("/rest/api/3")

    def _agile(self, path: str) -> str:
        """Absolute URL for the Jira Software agile API (sibling of /rest/api/3)."""
        return f"{self._root()}/rest/agile/1.0{path}"

    async def _agile_values(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Collect ``values`` across every page of an agile list endpoint."""
        values: list[dict[str, Any]] = []
        while True:
            data = await self.get_json(self._agile(path), params={**params, "startAt": len(values)})
            page = data.get("values", [])
            values.extend(page)
            if data.get("isLast", True) or not page:
                return values

    async def list_boards(self, *, project: str | None = None) -> list[dict[str, Any]]:
        params = {"projectKeyOrId": project} if project else {}
        return await self._agile_values("/board", params)

    async def list_sprints(
        self, board_id: int, *, state: str | None = None
    ) -> list[dict[str, Any]]:
        params = {"state": state} if state else {}
        return await self._agile_values(f"/board/{board_id}/sprint", params)

    async def get_board(self, board_id: int) -> dict[str, Any]:
        return await self.get_json(self._agile(f"/board/{board_id}"))

    async def get_board_configuration(self, board_id: int) -> dict[str, Any]:
        return await self.get_json(self._agile(f"/board/{board_id}/configuration"))

    async def list_board_issues(
        self,
        board_id: int,
        *,
        jql: str | None = None,
        fields: list[str] | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Issues on a board in board rank order, paged up to ``limit``."""
        params: dict[str, Any] = {}
        if jql:
            params["jql"] = jql
        if fields:
            params["fields"] = ",".join(fields)
        issues: list[dict[str, Any]] = []
        while len(issues) < limit:
            page_params = {
                **params,
                "startAt": len(issues),
                "maxResults": min(limit - len(issues), 100),
            }
            data = await self.get_json(self._agile(f"/board/{board_id}/issue"), params=page_params)
            page = data.get("issues", [])
            issues.extend(page)
            if not page or len(issues) >= data.get("total", 0):
                break
        return issues[:limit]

    # -- generic passthrough (bj api) --------------------------------------
    def _raw_url(self, path: str) -> str:
        """Resolve a `bj api` path against the configured Jira base.

        Short paths (``/myself``) stay relative to ``/rest/api/3``. Full REST paths
        as the Jira docs write them (``/rest/api/3/myself``, ``rest/agile/1.0/board``)
        go against the site root instead, so the prefix isn't doubled. That matters
        most in gateway mode, where the doubled path fails as a 401 "scope does not
        match" rather than a 404.
        """
        stripped = path.lstrip("/")
        if stripped.startswith("rest/"):
            return f"{self._root()}/{stripped}"
        return path

    async def raw(
        self, method: str, path: str, *, params: dict[str, Any] | None = None, json: Any = None
    ) -> Any:
        url = self._raw_url(path)
        response = await self.request(method, url, params=params, json=json)
        return self.raw_body(response)
