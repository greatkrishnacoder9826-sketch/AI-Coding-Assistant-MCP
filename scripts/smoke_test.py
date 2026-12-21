"""Live smoke test for GitHubClient against a real GitHub repository."""

from __future__ import annotations

import asyncio
import sys

from ai_coding_assistant_mcp.github_client import GitHubAPIError, GitHubClient

DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"


async def run_smoke_test(owner: str = DEFAULT_OWNER, repo: str = DEFAULT_REPO) -> int:
    """List root files in the target repo and print the first Python file found."""
    async with GitHubClient() as gh:
        print(f"Client: {gh!r}")
        entries = await gh.list_directory(owner, repo)
        print(f"\nRoot files in {owner}/{repo}:")
        for entry in entries:
            print(f"  - {entry['path']} ({entry['type']}, {entry['size']} bytes)")

        py_files = [
            entry
            for entry in entries
            if entry.get("type") == "file" and str(entry.get("name", "")).endswith(".py")
        ]
        if not py_files:
            print(f"\nNo .py files found in the root of {owner}/{repo}.")
            return 1

        target = py_files[0]["path"]
        file_data = await gh.get_file_content(owner, repo, target)
        print(f"\nContent of {file_data['path']} ({file_data['size']} bytes):")
        print("-" * 50)
        print(file_data["content"])
        print("-" * 50)
        return 0


def main() -> int:
    owner = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OWNER
    repo = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_REPO
    try:
        return asyncio.run(run_smoke_test(owner, repo))
    except GitHubAPIError as exc:
        print(f"GitHub API error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
