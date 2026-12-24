"""MCP server exposing GitHub repository inspection and search tools."""

from __future__ import annotations

from collections.abc import Callable

from mcp.server.mcpserver import MCPServer

from ai_coding_assistant_mcp.code_search import (
    format_search_results,
    search_code_in_repo,
)
from ai_coding_assistant_mcp.github_client import (
    GitHubAPIError,
    GitHubClient,
    GitHubValidationError,
)

mcp = MCPServer(
    "ai-coding-assistant",
    instructions=(
        "Use these tools to inspect GitHub repositories, read source files, "
        "and search code before answering questions about a repository."
    ),
)

_client_factory: Callable[[], GitHubClient] = GitHubClient


def _format_controlled_error(action: str, exc: Exception) -> str:
    """Format validation or GitHub API errors without crashing the MCP server."""
    if isinstance(exc, GitHubAPIError) and exc.status_code is not None:
        return f"Error while {action} (HTTP {exc.status_code}): {exc}"
    return f"Error while {action}: {exc}"


@mcp.tool()
async def list_repo_files(owner: str, repo: str, path: str = "") -> str:
    """List files and directories inside a GitHub repository directory."""
    try:
        async with _client_factory() as client:
            entries = await client.list_directory(owner, repo, path)
    except (GitHubValidationError, GitHubAPIError) as exc:
        return _format_controlled_error("listing repository files", exc)

    if not entries:
        location = path.strip("/") or "/"
        return f"No entries found in {owner}/{repo} at '{location}'."

    lines = [f"Entries in {owner}/{repo} ({path.strip('/') or '/'}):"]
    for entry in entries:
        entry_type = entry.get("type") or "unknown"
        entry_path = entry.get("path") or entry.get("name") or ""
        size = entry.get("size")
        size_note = f" ({size} bytes)" if entry_type == "file" and size is not None else ""
        lines.append(f"- [{entry_type}] {entry_path}{size_note}")
    return "\n".join(lines)


@mcp.tool()
async def read_repo_file(owner: str, repo: str, path: str) -> str:
    """Read and return the UTF-8 text content of a file in a GitHub repository."""
    try:
        async with _client_factory() as client:
            file_data = await client.get_file_content(owner, repo, path)
    except (GitHubValidationError, GitHubAPIError) as exc:
        return _format_controlled_error("reading repository file", exc)

    return (
        f"File: {file_data['path']} ({file_data['size']} bytes)\n"
        f"SHA: {file_data['sha']}\n\n"
        f"{file_data['content']}"
    )


@mcp.tool()
async def search_repo_code(
    owner: str,
    repo: str,
    query: str,
    case_sensitive: bool = False,
) -> str:
    """Search across source files in a GitHub repository and return matching lines."""
    try:
        async with _client_factory() as client:
            matches = await search_code_in_repo(
                client,
                owner,
                repo,
                query,
                case_sensitive=case_sensitive,
            )
    except (GitHubValidationError, GitHubAPIError) as exc:
        return _format_controlled_error("searching repository code", exc)

    return format_search_results(query, matches)


@mcp.resource(
    "repo://{owner}/{repo}/overview",
    name="repo-overview",
    description="Short metadata summary for a GitHub repository.",
    mime_type="text/markdown",
)
async def get_repo_overview(owner: str, repo: str) -> str:
    """Return a concise overview of a GitHub repository's metadata and branches."""
    try:
        async with _client_factory() as client:
            repo_data = await client.get_repo(owner, repo)
            branches = await client.list_branches(owner, repo, per_page=10)
    except (GitHubValidationError, GitHubAPIError) as exc:
        return _format_controlled_error("fetching repository overview", exc)

    branch_names = ", ".join(b.get("name", "") for b in branches if b.get("name")) or "none"
    visibility = "private" if repo_data.get("private") else "public"
    description = repo_data.get("description") or "No description provided."

    return "\n".join(
        [
            f"# {repo_data.get('full_name', f'{owner}/{repo}')}",
            f"- Description: {description}",
            f"- Visibility: {visibility}",
            f"- Default branch: {repo_data.get('default_branch', 'unknown')}",
            f"- Primary language: {repo_data.get('language') or 'N/A'}",
            f"- Stars: {repo_data.get('stargazers_count', 0)} | Forks: {repo_data.get('forks_count', 0)} | Open issues: {repo_data.get('open_issues_count', 0)}",
            f"- Branches (up to 10): {branch_names}",
            f"- URL: {repo_data.get('html_url', '')}",
        ]
    )


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
