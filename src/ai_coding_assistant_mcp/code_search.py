"""Repo-wide code search built on top of GitHubClient."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from ai_coding_assistant_mcp.github_client import (
    DEFAULT_MAX_FILE_BYTES,
    GitHubClient,
    GitHubValidationError,
)

SKIP_DIRECTORIES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".eggs",
        "node_modules",
        "dist",
        "build",
        ".idea",
        ".vscode",
    }
)

ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".pyi",
        ".md",
        ".txt",
        ".toml",
        ".json",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".html",
        ".css",
        ".sql",
        ".sh",
        ".ps1",
    }
)

ALLOWED_FILENAMES: frozenset[str] = frozenset(
    {
        "Dockerfile",
        "Makefile",
        ".gitignore",
        ".env.example",
    }
)

DEFAULT_MAX_FILES_SCANNED = 100
MAX_LINE_PREVIEW_CHARS = 300


def _should_search_path(
    path: str,
    *,
    extensions: frozenset[str],
    skip_dirs: frozenset[str],
) -> bool:
    """Return True if a repository POSIX path should be included in code search."""
    posix_path = PurePosixPath(path)
    parent_parts = posix_path.parts[:-1]
    if any(part in skip_dirs for part in parent_parts):
        return False

    if posix_path.name in ALLOWED_FILENAMES:
        return True

    return posix_path.suffix.lower() in extensions


def _search_text(
    path: str,
    content: str,
    query: str,
    *,
    case_sensitive: bool,
    remaining: int,
) -> list[dict[str, Any]]:
    """Search lines of a single file's content and return match dicts."""
    needle = query if case_sensitive else query.lower()
    matches: list[dict[str, Any]] = []

    for line_number, line in enumerate(content.splitlines(), start=1):
        haystack = line if case_sensitive else line.lower()
        if needle in haystack:
            preview = line.rstrip("\r\n")
            if len(preview) > MAX_LINE_PREVIEW_CHARS:
                preview = preview[:MAX_LINE_PREVIEW_CHARS] + "..."
            matches.append(
                {
                    "path": path,
                    "line_number": line_number,
                    "line": preview,
                }
            )
            if len(matches) >= remaining:
                break

    return matches


async def search_code_in_repo(
    client: GitHubClient,
    owner: str,
    repo: str,
    query: str,
    *,
    case_sensitive: bool = False,
    max_results: int = 50,
    ref: str | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_files: int = DEFAULT_MAX_FILES_SCANNED,
    extensions: frozenset[str] = ALLOWED_EXTENSIONS,
) -> list[dict[str, Any]]:
    """Search for ``query`` across source files in a GitHub repository.

    Skips generated/irrelevant directories (e.g. ``.venv``, ``__pycache__``),
    filters to supported text/code files, respects size/result bounds, and
    returns matches as ``{"path", "line_number", "line"}`` dicts.
    """
    cleaned_query = query.strip()
    if not cleaned_query:
        raise GitHubValidationError("query must not be empty.")
    if isinstance(max_results, bool) or max_results < 1:
        raise GitHubValidationError("max_results must be a positive integer.")
    if isinstance(max_files, bool) or max_files < 1:
        raise GitHubValidationError("max_files must be a positive integer.")
    if isinstance(max_file_bytes, bool) or max_file_bytes < 1:
        raise GitHubValidationError("max_file_bytes must be a positive integer.")

    tree_ref = ref.strip() if ref and ref.strip() else "HEAD"
    tree = await client.get_tree(owner, repo, ref=tree_ref, recursive=True)

    candidate_paths: list[str] = []
    for item in tree.get("tree", []):
        if item.get("type") != "blob":
            continue
        path = str(item.get("path") or "")
        if not path:
            continue
        size = int(item.get("size") or 0)
        if size > max_file_bytes:
            continue
        if not _should_search_path(path, extensions=extensions, skip_dirs=SKIP_DIRECTORIES):
            continue
        candidate_paths.append(path)
        if len(candidate_paths) >= max_files:
            break

    matches: list[dict[str, Any]] = []
    for path in candidate_paths:
        remaining = max_results - len(matches)
        if remaining <= 0:
            break

        try:
            file_data = await client.get_file_content(
                owner,
                repo,
                path,
                ref=ref,
                max_bytes=max_file_bytes,
            )
        except GitHubValidationError:
            # Skip binary, oversized, or non-UTF-8 files without failing the whole search.
            continue

        matches.extend(
            _search_text(
                file_data["path"],
                file_data["content"],
                cleaned_query,
                case_sensitive=case_sensitive,
                remaining=remaining,
            )
        )

    return matches


def format_search_results(query: str, matches: list[dict[str, Any]]) -> str:
    """Format code search matches for terminal or MCP tool text output."""
    if not matches:
        return f"Search: {query}\n\nNo matches found."

    blocks = [f"{match['path']}:{match['line_number']}\n{match['line']}" for match in matches]
    return f"Search: {query}\n\n" + "\n\n".join(blocks)
