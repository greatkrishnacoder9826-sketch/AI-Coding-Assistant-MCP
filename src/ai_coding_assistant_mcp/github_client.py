"""Async GitHub REST API client for the AI Coding Assistant MCP project."""

from __future__ import annotations

import base64
import binascii
import os
from typing import Any
from urllib.parse import quote

import httpx
from dotenv import load_dotenv

DEFAULT_BASE_URL = "https://api.github.com"
DEFAULT_API_VERSION = "2022-11-28"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_FILE_BYTES = 1_000_000


class GitHubValidationError(ValueError):
    """Raised when caller-supplied arguments fail validation."""


class GitHubAPIError(Exception):
    """Base exception for GitHub REST API failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.details = details


class GitHubAuthError(GitHubAPIError):
    """Raised when authentication is missing, invalid, or lacks permissions."""


class GitHubNotFoundError(GitHubAPIError):
    """Raised when the requested GitHub resource does not exist."""


class GitHubRateLimitError(GitHubAPIError):
    """Raised when the GitHub API rate limit is exceeded."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        reset_at: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message, status_code=status_code, details=details)
        self.reset_at = reset_at


def _validate_identifier(value: str, field_name: str) -> str:
    """Validate a GitHub owner or repository name."""
    cleaned = value.strip()
    if not cleaned:
        raise GitHubValidationError(f"{field_name} must not be empty.")
    if any(ch in cleaned for ch in ("/", "\\", "\n", "\r", "\0")) or cleaned in {".", ".."}:
        raise GitHubValidationError(f"Invalid {field_name}: {value!r}")
    return cleaned


def _normalize_repo_path(path: str) -> str:
    """Normalize and validate an in-repository POSIX path."""
    cleaned = path.strip().strip("/")
    if not cleaned:
        return ""
    parts = cleaned.split("/")
    if any(part in {"", ".", ".."} or "\\" in part or "\0" in part for part in parts):
        raise GitHubValidationError(f"Invalid repository path: {path!r}")
    return "/".join(parts)


def _encode_path_segments(path: str) -> str:
    """URL-encode each segment of a normalized repository path."""
    if not path:
        return ""
    return "/".join(quote(segment, safe="") for segment in path.split("/"))


def _validate_branch_name(branch: str, field_name: str = "branch") -> str:
    """Validate a Git branch name."""
    cleaned = branch.strip()
    if not cleaned:
        raise GitHubValidationError(f"{field_name} must not be empty.")
    if (
        cleaned.startswith("/")
        or cleaned.endswith("/")
        or "//" in cleaned
        or ".." in cleaned
        or any(ch.isspace() or ch in ("\\", "\0", "~", "^", ":", "?", "*", "[") for ch in cleaned)
    ):
        raise GitHubValidationError(f"Invalid {field_name}: {branch!r}")
    return cleaned


def _validate_positive_int(value: int, field_name: str) -> int:
    """Ensure integer IDs and pagination parameters are positive."""
    if isinstance(value, bool) or value < 1:
        raise GitHubValidationError(f"{field_name} must be a positive integer.")
    return value


class GitHubClient:
    """Async GitHub REST API v3 client backed by ``httpx.AsyncClient``."""

    def __init__(
        self,
        token: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        load_env: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Initialize the client.

        If ``token`` is omitted, reads ``GITHUB_TOKEN`` from the environment
        (loading ``.env`` first when ``load_env`` is true).
        """
        if token is None and load_env:
            load_dotenv()
        resolved_token = token if token is not None else os.getenv("GITHUB_TOKEN")
        self._token = resolved_token.strip() if resolved_token and resolved_token.strip() else None
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def __repr__(self) -> str:
        auth_state = "authenticated" if self._token else "unauthenticated"
        return f"GitHubClient(base_url={self._base_url!r}, auth={auth_state!r})"

    async def __aenter__(self) -> GitHubClient:
        await self._ensure_client()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTP client if open."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": DEFAULT_API_VERSION,
                "User-Agent": "ai-coding-assistant-mcp",
            }
            if self._token:
                headers["Authorization"] = f"Bearer {self._token}"

            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers=headers,
                timeout=self._timeout,
                transport=self._transport,
            )
        return self._client

    def _require_token(self, action: str) -> None:
        if not self._token:
            raise GitHubAuthError(
                f"GITHUB_TOKEN is required to {action}. Set GITHUB_TOKEN in your environment or .env file."
            )

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        require_auth: bool = False,
        action_description: str = "perform this operation",
    ) -> Any:
        if require_auth:
            self._require_token(action_description)

        client = await self._ensure_client()
        try:
            response = await client.request(method, endpoint, params=params, json=json_body)
        except httpx.TimeoutException as exc:
            raise GitHubAPIError(f"GitHub API request timed out: {method} {endpoint}") from exc
        except httpx.HTTPError as exc:
            raise GitHubAPIError(f"GitHub API transport error: {exc}") from exc

        if response.is_success:
            if response.status_code == 204 or not response.content:
                return None
            return response.json()

        raise self._map_error_response(response)

    def _map_error_response(self, response: httpx.Response) -> GitHubAPIError:
        status = response.status_code
        try:
            payload = response.json()
        except ValueError:
            payload = response.text

        if isinstance(payload, dict):
            api_message = str(payload.get("message") or response.reason_phrase or "GitHub API error")
        else:
            api_message = str(payload or response.reason_phrase or "GitHub API error")

        remaining = response.headers.get("X-RateLimit-Remaining")
        reset_at = response.headers.get("X-RateLimit-Reset")

        if status == 401:
            return GitHubAuthError(
                f"GitHub authentication failed: {api_message}",
                status_code=status,
                details=payload,
            )
        if status == 429 or (status == 403 and (remaining == "0" or "rate limit" in api_message.lower())):
            return GitHubRateLimitError(
                f"GitHub API rate limit exceeded: {api_message}",
                status_code=status,
                reset_at=reset_at,
                details=payload,
            )
        if status == 403:
            return GitHubAuthError(
                f"GitHub access forbidden: {api_message}",
                status_code=status,
                details=payload,
            )
        if status == 404:
            return GitHubNotFoundError(
                f"GitHub resource not found: {api_message}",
                status_code=status,
                details=payload,
            )
        return GitHubAPIError(
            f"GitHub API error ({status}): {api_message}",
            status_code=status,
            details=payload,
        )

    # ------------------------------------------------------------------
    # Authentication & Repository Metadata
    # ------------------------------------------------------------------

    async def get_authenticated_user(self) -> dict[str, Any]:
        """Return the currently authenticated GitHub user's profile."""
        return await self._request(
            "GET",
            "/user",
            require_auth=True,
            action_description="fetch the authenticated user",
        )

    async def get_repo(self, owner: str, repo: str) -> dict[str, Any]:
        """Fetch repository metadata."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        return await self._request("GET", f"/repos/{owner_clean}/{repo_clean}")

    async def list_branches(
        self,
        owner: str,
        repo: str,
        *,
        per_page: int = 30,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """List branches in a repository."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        params = {
            "per_page": min(_validate_positive_int(per_page, "per_page"), 100),
            "page": _validate_positive_int(page, "page"),
        }
        return await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/branches",
            params=params,
        )

    # ------------------------------------------------------------------
    # Directory Trees & File Contents
    # ------------------------------------------------------------------

    async def list_directory(
        self,
        owner: str,
        repo: str,
        path: str = "",
        *,
        ref: str | None = None,
    ) -> list[dict[str, Any]]:
        """List entries at a repository directory path."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        norm_path = _normalize_repo_path(path)
        encoded_path = _encode_path_segments(norm_path)
        endpoint = f"/repos/{owner_clean}/{repo_clean}/contents"
        if encoded_path:
            endpoint = f"{endpoint}/{encoded_path}"

        params = {"ref": ref.strip()} if ref and ref.strip() else None
        data = await self._request("GET", endpoint, params=params)
        items = data if isinstance(data, list) else [data]
        return [
            {
                "name": item.get("name"),
                "path": item.get("path"),
                "type": item.get("type"),
                "size": item.get("size"),
                "sha": item.get("sha"),
                "html_url": item.get("html_url"),
            }
            for item in items
        ]

    async def get_tree(
        self,
        owner: str,
        repo: str,
        *,
        ref: str = "HEAD",
        recursive: bool = True,
    ) -> dict[str, Any]:
        """Fetch a Git tree (file/directory hierarchy) for a branch, tag, or SHA."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        ref_clean = ref.strip()
        if not ref_clean:
            raise GitHubValidationError("ref must not be empty.")
        params = {"recursive": "1"} if recursive else None
        return await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/git/trees/{quote(ref_clean, safe='')}",
            params=params,
        )

    async def get_file_content(
        self,
        owner: str,
        repo: str,
        path: str,
        *,
        ref: str | None = None,
        max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    ) -> dict[str, Any]:
        """Read and UTF-8 decode a source file from a repository."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        norm_path = _normalize_repo_path(path)
        if not norm_path:
            raise GitHubValidationError("path must point to a file, not the repository root.")
        max_bytes = _validate_positive_int(max_bytes, "max_bytes")

        encoded_path = _encode_path_segments(norm_path)
        params = {"ref": ref.strip()} if ref and ref.strip() else None
        data = await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/contents/{encoded_path}",
            params=params,
        )

        if isinstance(data, list) or data.get("type") != "file":
            raise GitHubValidationError(f"Path {norm_path!r} is not a file.")

        reported_size = int(data.get("size") or 0)
        if reported_size > max_bytes:
            raise GitHubValidationError(
                f"File {norm_path!r} ({reported_size} bytes) exceeds max_bytes ({max_bytes})."
            )

        encoding = data.get("encoding")
        raw_content = data.get("content")
        if encoding != "base64" or raw_content is None:
            raise GitHubAPIError(
                f"Unsupported file content encoding {encoding!r} for {norm_path!r}."
            )

        try:
            raw_bytes = base64.b64decode(raw_content, validate=False)
        except (binascii.Error, ValueError) as exc:
            raise GitHubAPIError(f"Failed to base64-decode {norm_path!r}.") from exc

        if len(raw_bytes) > max_bytes:
            raise GitHubValidationError(
                f"Decoded file {norm_path!r} ({len(raw_bytes)} bytes) exceeds max_bytes ({max_bytes})."
            )

        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise GitHubValidationError(f"File {norm_path!r} is not valid UTF-8 text.") from exc

        return {
            "name": data.get("name"),
            "path": data.get("path"),
            "size": len(raw_bytes),
            "sha": data.get("sha"),
            "html_url": data.get("html_url"),
            "content": text,
        }

    # ------------------------------------------------------------------
    # Issues (Read & Create)
    # ------------------------------------------------------------------

    async def list_issues(
        self,
        owner: str,
        repo: str,
        *,
        state: str = "open",
        labels: list[str] | None = None,
        include_pull_requests: bool = False,
        per_page: int = 30,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """List issues in a repository (excluding PRs by default)."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        if state not in {"open", "closed", "all"}:
            raise GitHubValidationError("state must be 'open', 'closed', or 'all'.")

        params: dict[str, Any] = {
            "state": state,
            "per_page": min(_validate_positive_int(per_page, "per_page"), 100),
            "page": _validate_positive_int(page, "page"),
        }
        if labels:
            params["labels"] = ",".join(label.strip() for label in labels if label.strip())

        items = await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/issues",
            params=params,
        )
        if include_pull_requests:
            return items
        return [item for item in items if "pull_request" not in item]

    async def get_issue(self, owner: str, repo: str, issue_number: int) -> dict[str, Any]:
        """Fetch a single issue by number."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        number = _validate_positive_int(issue_number, "issue_number")
        return await self._request("GET", f"/repos/{owner_clean}/{repo_clean}/issues/{number}")

    async def create_issue(
        self,
        owner: str,
        repo: str,
        title: str,
        *,
        body: str | None = None,
        labels: list[str] | None = None,
        assignees: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create a new issue in a repository (requires authentication)."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        title_clean = title.strip()
        if not title_clean:
            raise GitHubValidationError("title must not be empty.")

        payload: dict[str, Any] = {"title": title_clean}
        if body is not None:
            payload["body"] = body
        if labels:
            payload["labels"] = labels
        if assignees:
            payload["assignees"] = assignees

        return await self._request(
            "POST",
            f"/repos/{owner_clean}/{repo_clean}/issues",
            json_body=payload,
            require_auth=True,
            action_description="create an issue",
        )

    async def add_issue_comment(
        self,
        owner: str,
        repo: str,
        issue_number: int,
        body: str,
    ) -> dict[str, Any]:
        """Post a comment on an issue or pull request (requires authentication)."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        number = _validate_positive_int(issue_number, "issue_number")
        body_clean = body.strip()
        if not body_clean:
            raise GitHubValidationError("body must not be empty.")

        return await self._request(
            "POST",
            f"/repos/{owner_clean}/{repo_clean}/issues/{number}/comments",
            json_body={"body": body_clean},
            require_auth=True,
            action_description="comment on an issue",
        )

    # ------------------------------------------------------------------
    # Pull Requests (Read & Create)
    # ------------------------------------------------------------------

    async def list_pull_requests(
        self,
        owner: str,
        repo: str,
        *,
        state: str = "open",
        head: str | None = None,
        base: str | None = None,
        per_page: int = 30,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """List pull requests in a repository."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        if state not in {"open", "closed", "all"}:
            raise GitHubValidationError("state must be 'open', 'closed', or 'all'.")

        params: dict[str, Any] = {
            "state": state,
            "per_page": min(_validate_positive_int(per_page, "per_page"), 100),
            "page": _validate_positive_int(page, "page"),
        }
        if head and head.strip():
            params["head"] = head.strip()
        if base and base.strip():
            params["base"] = base.strip()

        return await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/pulls",
            params=params,
        )

    async def get_pull_request(self, owner: str, repo: str, pull_number: int) -> dict[str, Any]:
        """Fetch a single pull request by number."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        number = _validate_positive_int(pull_number, "pull_number")
        return await self._request("GET", f"/repos/{owner_clean}/{repo_clean}/pulls/{number}")

    async def get_pull_request_files(
        self,
        owner: str,
        repo: str,
        pull_number: int,
        *,
        per_page: int = 100,
        page: int = 1,
    ) -> list[dict[str, Any]]:
        """List files changed in a pull request."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        number = _validate_positive_int(pull_number, "pull_number")
        params = {
            "per_page": min(_validate_positive_int(per_page, "per_page"), 100),
            "page": _validate_positive_int(page, "page"),
        }
        return await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/pulls/{number}/files",
            params=params,
        )

    async def create_pull_request(
        self,
        owner: str,
        repo: str,
        title: str,
        head: str,
        base: str,
        *,
        body: str | None = None,
        draft: bool = False,
    ) -> dict[str, Any]:
        """Create a pull request (requires authentication)."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        title_clean = title.strip()
        head_clean = head.strip()
        base_clean = base.strip()
        if not title_clean:
            raise GitHubValidationError("title must not be empty.")
        if not head_clean or not base_clean:
            raise GitHubValidationError("Both head and base branches are required.")

        payload: dict[str, Any] = {
            "title": title_clean,
            "head": head_clean,
            "base": base_clean,
            "draft": draft,
        }
        if body is not None:
            payload["body"] = body

        return await self._request(
            "POST",
            f"/repos/{owner_clean}/{repo_clean}/pulls",
            json_body=payload,
            require_auth=True,
            action_description="create a pull request",
        )

    # ------------------------------------------------------------------
    # Branches & File Writes (Authenticated)
    # ------------------------------------------------------------------

    async def create_branch(
        self,
        owner: str,
        repo: str,
        new_branch: str,
        base_branch: str = "main",
    ) -> dict[str, Any]:
        """Create ``new_branch`` pointing to the head commit of ``base_branch``."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        new_clean = _validate_branch_name(new_branch, "new_branch")
        base_clean = _validate_branch_name(base_branch, "base_branch")

        encoded_base = "/".join(quote(part, safe="") for part in base_clean.split("/"))
        ref_data = await self._request(
            "GET",
            f"/repos/{owner_clean}/{repo_clean}/git/ref/heads/{encoded_base}",
        )
        base_sha = (ref_data.get("object") or {}).get("sha")
        if not base_sha:
            raise GitHubAPIError(
                f"Could not resolve commit SHA for base branch {base_clean!r}."
            )

        return await self._request(
            "POST",
            f"/repos/{owner_clean}/{repo_clean}/git/refs",
            json_body={
                "ref": f"refs/heads/{new_clean}",
                "sha": base_sha,
            },
            require_auth=True,
            action_description="create a branch",
        )

    async def update_file_content(
        self,
        owner: str,
        repo: str,
        path: str,
        new_content: str,
        message: str,
        branch: str,
        sha: str,
    ) -> dict[str, Any]:
        """Commit updated UTF-8 file content to ``branch`` using the expected ``sha``."""
        owner_clean = _validate_identifier(owner, "owner")
        repo_clean = _validate_identifier(repo, "repo")
        norm_path = _normalize_repo_path(path)
        if not norm_path:
            raise GitHubValidationError("path must point to a file, not the repository root.")
        message_clean = message.strip()
        if not message_clean:
            raise GitHubValidationError("commit message must not be empty.")
        branch_clean = _validate_branch_name(branch, "branch")
        sha_clean = sha.strip()
        if not sha_clean:
            raise GitHubValidationError("sha must not be empty.")

        encoded_path = _encode_path_segments(norm_path)
        encoded_content = base64.b64encode(new_content.encode("utf-8")).decode("ascii")

        return await self._request(
            "PUT",
            f"/repos/{owner_clean}/{repo_clean}/contents/{encoded_path}",
            json_body={
                "message": message_clean,
                "content": encoded_content,
                "sha": sha_clean,
                "branch": branch_clean,
            },
            require_auth=True,
            action_description="update a repository file",
        )
