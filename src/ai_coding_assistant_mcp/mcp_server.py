"""MCP server exposing GitHub repository inspection and search tools."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar

from mcp.server.mcpserver import MCPServer

from ai_coding_assistant_mcp.code_search import (
    format_search_results,
    search_code_in_repo,
)
from ai_coding_assistant_mcp.debugging import (
    build_debug_prompt,
    extract_code_window,
    match_frame_to_repo_path,
    parse_traceback,
)
from ai_coding_assistant_mcp.github_client import (
    GitHubAPIError,
    GitHubClient,
    GitHubValidationError,
)
from ai_coding_assistant_mcp.safe_edits import SafeEditError, create_edit_proposal

mcp = MCPServer(
    "ai-coding-assistant",
    instructions=(
        "Use these tools to inspect GitHub repositories, read source files, "
        "and search code before answering questions about a repository."
    ),
)

_client_factory: Callable[[], GitHubClient] = GitHubClient
_request_github_token: ContextVar[str | None] = ContextVar("repox_github_token", default=None)


def _build_github_client() -> GitHubClient:
    """Return a request-scoped GitHubClient if a session token override is active."""
    override_token = _request_github_token.get()
    if override_token:
        return GitHubClient(token=override_token, load_env=False)
    return _client_factory()


def _format_controlled_error(action: str, exc: Exception) -> str:
    """Format validation or GitHub API errors without crashing the MCP server."""
    if isinstance(exc, GitHubAPIError) and exc.status_code is not None:
        return f"Error while {action} (HTTP {exc.status_code}): {exc}"
    return f"Error while {action}: {exc}"


@mcp.tool()
async def list_repo_files(owner: str, repo: str, path: str = "") -> str:
    """List files and directories inside a GitHub repository directory."""
    try:
        async with _build_github_client() as client:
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
        async with _build_github_client() as client:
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
        async with _build_github_client() as client:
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


@mcp.tool()
async def inspect_error(owner: str, repo: str, traceback_text: str) -> str:
    """Parse a Python traceback and fetch source code context windows from the repository."""
    parsed = parse_traceback(traceback_text)
    if not parsed["is_valid"]:
        return (
            "Could not parse a valid Python traceback from the supplied text. "
            "Please paste the full traceback including File/line frames and the final error line."
        )

    frames = parsed["frames"]
    error_header = (
        f"{parsed['error_type']}: {parsed['error_message']}"
        if parsed["error_type"] and parsed["error_message"]
        else (parsed["error_type"] or "Unknown error")
    )

    if not frames:
        return (
            f"Parsed error: {error_header}\n"
            "No traceback frames (File \"...\", line N) were found to fetch from the repository."
        )

    try:
        async with _build_github_client() as client:
            tree = await client.get_tree(owner, repo, ref="HEAD", recursive=True)
            repo_paths = [
                str(item.get("path") or "")
                for item in tree.get("tree", [])
                if item.get("type") == "blob" and item.get("path")
            ]

            sections: list[str] = [f"Error: {error_header}"]
            skipped_frames: list[str] = []
            seen_targets: set[tuple[str, int]] = set()
            file_cache: dict[str, str] = {}

            for frame in frames:
                frame_file = frame["file"]
                line_num = frame["line_number"]
                func_name = frame["function"]
                matched_path = match_frame_to_repo_path(frame_file, repo_paths)
                if matched_path is None:
                    skipped_frames.append(f"{frame_file}:{line_num} (not in repository or stdlib)")
                    continue

                if (matched_path, line_num) in seen_targets:
                    continue
                seen_targets.add((matched_path, line_num))

                if matched_path not in file_cache:
                    try:
                        file_data = await client.get_file_content(owner, repo, matched_path)
                        file_cache[matched_path] = file_data["content"]
                    except (GitHubValidationError, GitHubAPIError) as exc:
                        skipped_frames.append(f"{matched_path}:{line_num} ({exc})")
                        continue

                window = extract_code_window(file_cache[matched_path], line_num, radius=5)
                sections.append(
                    f"Frame: {matched_path}:{line_num} in {func_name}\n{window}"
                )

            if skipped_frames:
                sections.append(
                    "Skipped / Unmatched Frames:\n"
                    + "\n".join(f"- {item}" for item in skipped_frames)
                )

            return "\n\n".join(sections)
    except (GitHubValidationError, GitHubAPIError) as exc:
        return _format_controlled_error("inspecting traceback in repository", exc)


@mcp.tool()
async def propose_edit(
    owner: str,
    repo: str,
    path: str,
    proposed_content: str,
    summary: str = "",
) -> str:
    """Create a read-only edit proposal with a unified diff (never writes or opens a PR)."""
    try:
        async with _build_github_client() as client:
            proposal = await create_edit_proposal(
                client,
                owner,
                repo,
                path,
                proposed_content,
                summary=summary,
            )
    except (GitHubValidationError, GitHubAPIError, SafeEditError) as exc:
        return _format_controlled_error("proposing file edit", exc)

    return "\n".join(
        [
            f"Edit Proposal for {proposal.owner}/{proposal.repo}:{proposal.path}",
            f"- Base branch: {proposal.base_branch}",
            f"- Suggested branch: {proposal.branch_name}",
            f"- Commit message: {proposal.commit_message}",
            f"- Original SHA: {proposal.original_sha}",
            "- Status: Proposal only (NO changes written; explicit human approval required).",
            "",
            "```diff",
            proposal.diff,
            "```",
        ]
    )


@mcp.resource(
    "repo://{owner}/{repo}/overview",
    name="repo-overview",
    description="Short metadata summary for a GitHub repository.",
    mime_type="text/markdown",
)
async def get_repo_overview(owner: str, repo: str) -> str:
    """Return a concise overview of a GitHub repository's metadata and branches."""
    try:
        async with _build_github_client() as client:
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


@mcp.prompt(
    name="code_review_prompt",
    description="Reusable code-review instructions for a specific file in a GitHub repository.",
)
def code_review_prompt(owner: str, repo: str, path: str) -> str:
    """Return structured instructions for reviewing a file (use only when requested)."""
    return (
        f"Perform a thorough, evidence-based code review of `{path}` in `{owner}/{repo}`.\n"
        "Steps:\n"
        f"1. Call `read_repo_file` on `{owner}/{repo}` with path `{path}`.\n"
        "2. Check for correctness bugs, edge cases, input validation, and error handling.\n"
        "3. Report findings with exact line references from the file.\n"
        "4. If a fix is needed, propose a minimal change using `propose_edit` (do not apply without approval)."
    )


@mcp.prompt(
    name="debug_error_prompt",
    description="Reusable debugging instructions for diagnosing a Python traceback in a repository.",
)
def debug_error_prompt(owner: str, repo: str, traceback_text: str = "") -> str:
    """Return structured debugging instructions (use only when requested)."""
    if traceback_text.strip():
        return build_debug_prompt(traceback_text, owner, repo)
    return (
        f"Diagnose a Python error in `{owner}/{repo}`.\n"
        "Ask the user for the traceback if none was provided yet, then use `inspect_error` "
        "(and `read_repo_file` / `search_repo_code` if needed) to gather source evidence.\n"
        "Format your diagnosis into 5 sections:\n"
        "1. What the error says\n"
        "2. Likely cause\n"
        "3. Evidence from source code\n"
        "4. Minimal suggested fix (do not auto-apply)\n"
        "5. What still needs verification"
    )


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
