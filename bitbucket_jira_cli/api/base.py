"""Shared async client plumbing: request, error mapping, JSON helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any
from typing import BinaryIO

import httpx

from bitbucket_jira_cli.errors import ApiError

if TYPE_CHECKING:
    from types import TracebackType

DEFAULT_TIMEOUT = 30.0


class BaseAsyncClient:
    """Thin wrapper over ``httpx.AsyncClient`` with error mapping.

    Subclasses set ``backend`` (for error messages) and pass a base URL and
    default headers (including ``Authorization``).
    """

    backend = "api"

    def __init__(self, base_url: str, headers: dict[str, str]) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Accept": "application/json", **headers},
            timeout=DEFAULT_TIMEOUT,
            follow_redirects=True,
        )

    async def __aenter__(self) -> BaseAsyncClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _raise(self, response: httpx.Response) -> None:
        detail = self._error_detail(response)
        raise ApiError(self.backend, response.status_code, detail)

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text[:300] or response.reason_phrase
        # Bitbucket: {"error": {"message": ...}}; Jira: {"errorMessages": [...]}
        if isinstance(body, dict):
            if isinstance(body.get("error"), dict) and body["error"].get("message"):
                return str(body["error"]["message"])
            if body.get("errorMessages"):
                return "; ".join(body["errorMessages"])
            if body.get("errors"):
                return BaseAsyncClient._jira_errors(body["errors"])
        return response.text[:300] or response.reason_phrase

    @staticmethod
    def _jira_errors(errors: Any) -> str:
        """Join Jira's ``errors``: a field-to-message map, or a list of error objects.

        Most endpoints send ``{"field": "message"}``; the bulk APIs send
        ``[{"message": ...}, ...]``.
        """
        if isinstance(errors, dict):
            return "; ".join(f"{k}: {v}" for k, v in errors.items())
        if isinstance(errors, list):
            return "; ".join(
                str(e["message"]) if isinstance(e, dict) and e.get("message") else str(e)
                for e in errors
            )
        return str(errors)

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        content: bytes | str | None = None,
        data: dict[str, Any] | None = None,
        files: Any = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        response = await self._client.request(
            method,
            url,
            params=params,
            json=json,
            content=content,
            data=data,
            files=files,
            headers=headers,
        )
        if response.status_code >= httpx.codes.BAD_REQUEST:
            self._raise(response)
        return response

    async def get_json(self, url: str, *, params: dict[str, Any] | None = None) -> Any:
        response = await self.request("GET", url, params=params)
        return response.json()

    async def download(self, url: str, sink: BinaryIO) -> int:
        """Stream a binary response body into ``sink`` and return the byte count.

        Redirects are followed by the underlying client. httpx drops the
        ``Authorization`` header when a redirect leaves the original host, so a
        redirect to a separate media host does not receive the credentials.
        """
        written = 0
        async with self._client.stream("GET", url, headers={"Accept": "*/*"}) as response:
            if response.status_code >= httpx.codes.BAD_REQUEST:
                await response.aread()
                self._raise(response)
            async for chunk in response.aiter_bytes():
                sink.write(chunk)
                written += len(chunk)
        return written

    @staticmethod
    def raw_body(response: httpx.Response) -> Any:
        """Decode a `bj api` response: parsed JSON, or the raw bytes for anything else."""
        try:
            return response.json()
        except ValueError:
            return response.content
