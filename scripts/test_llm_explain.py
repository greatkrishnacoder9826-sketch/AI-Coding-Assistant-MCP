"""Live test: read dummy.py from GitHub and explain it via GroqLLMClient."""

from __future__ import annotations

import asyncio
import sys

from ai_coding_assistant_mcp.github_client import GitHubAPIError, GitHubClient
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError

DEFAULT_OWNER = "Krishna19960"
DEFAULT_REPO = "test-buggy-repo"
DEFAULT_FILE = "dummy.py"
DEFAULT_QUESTION = "Explain what this code does, list any bugs, and identify inputs/outputs."


async def run_live_explain(
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
    file_path: str = DEFAULT_FILE,
    question: str = DEFAULT_QUESTION,
) -> int:
    """Fetch a file from GitHub and ask GroqLLMClient to explain it."""
    async with GitHubClient() as gh:
        file_data = await gh.get_file_content(owner, repo, file_path)

    print(f"Fetched {owner}/{repo}:{file_data['path']} ({file_data['size']} bytes)")
    print("-" * 50)
    print(file_data["content"])
    print("-" * 50)

    llm = GroqLLMClient()
    print(f"Using LLM: {llm!r}\n")

    explanation = llm.explain_code(
        file_data["path"],
        file_data["content"],
        question,
    )
    print("=== Groq Explanation ===")
    print(explanation)
    return 0


def main() -> int:
    try:
        return asyncio.run(run_live_explain())
    except (GitHubAPIError, LLMClientError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
