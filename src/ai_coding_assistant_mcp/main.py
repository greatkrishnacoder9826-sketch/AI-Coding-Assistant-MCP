"""Interactive CLI REPL for the MCP + Groq AI Coding Assistant."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.github_client import (
    GitHubAPIError,
    GitHubAuthError,
    GitHubClient,
    GitHubValidationError,
)
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError, LLMConfigError
from ai_coding_assistant_mcp.safe_edits import (
    SafeEditError,
    apply_edit_proposal,
    create_edit_proposal,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_REPO_SLUG = "Krishna19960/test-buggy-repo"


def parse_repo_slug(raw: str) -> tuple[str, str]:
    """Parse an ``owner/repo`` string into ``(owner, repo)``."""
    cleaned = raw.strip()
    parts = [p.strip() for p in cleaned.split("/") if p.strip()]
    if len(parts) != 2:
        raise ValueError(f"Expected 'owner/repo' format, got {raw!r}.")
    return parts[0], parts[1]


def validate_startup_config(*, load_env: bool = True) -> None:
    """Validate that required API credentials exist before starting the CLI."""
    if load_env:
        load_dotenv()

    groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
    if not groq_key:
        raise LLMConfigError(
            "GROQ_API_KEY is missing. Set GROQ_API_KEY in your environment or .env file."
        )

    github_token = (os.getenv("GITHUB_TOKEN") or "").strip()
    if not github_token:
        raise GitHubAuthError(
            "GITHUB_TOKEN is missing. Set GITHUB_TOKEN in your environment or .env file."
        )


def _format_help(owner: str, repo: str) -> str:
    return (
        f"\nActive repository: {owner}/{repo}\n"
        "Commands:\n"
        "  /fix <path> [task]  Propose a safe fix and review unified diff (y/n PR gate)\n"
        "  /propose <path>     Alias for /fix\n"
        "  /debug              Paste a multi-line Python traceback for 5-section diagnosis\n"
        "  /review <path>      Run an explicit MCP code-review prompt on a file\n"
        "  /refresh            Reload the repository overview context from MCP\n"
        "  /clear              Clear conversation history (keeps repo context)\n"
        "  /help               Show this help message\n"
        "  /exit               Exit the assistant\n"
    )


def _read_multiline_traceback(
    initial_text: str,
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> str:
    """Collect a multi-line Python traceback until an empty line or ``END``."""
    if initial_text and "\n" in initial_text:
        return initial_text.strip()

    lines: list[str] = [initial_text] if initial_text else []
    if not lines:
        output_fn("Paste Python traceback (finish with a blank line or 'END'):")
    else:
        output_fn("Continue traceback lines (finish with a blank line or 'END'):")

    while True:
        try:
            line = input_fn("... ")
        except EOFError:
            break
        stripped = line.strip()
        if stripped.upper() == "END":
            break
        if not stripped:
            if lines:
                break
            continue
        lines.append(line.rstrip("\r\n"))

    return "\n".join(lines).strip()


async def _handle_proposed_edits(
    agent: CodingAgent,
    github_client_factory: Callable[[], GitHubClient],
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
) -> None:
    """Trigger the CLI approval gate whenever the agent called ``propose_edit``."""
    proposals = [
        step
        for step in agent.tool_history
        if step.get("name") == "propose_edit"
        and not str(step.get("result", "")).startswith("Error")
    ]
    if not proposals:
        return

    latest_args = proposals[-1].get("arguments") or {}
    target_owner = str(latest_args.get("owner") or "").strip()
    target_repo = str(latest_args.get("repo") or "").strip()
    target_path = str(latest_args.get("path") or "").strip()
    proposed_content = latest_args.get("proposed_content")
    summary = str(latest_args.get("summary") or "").strip()

    if not (target_owner and target_repo and target_path and isinstance(proposed_content, str)):
        return

    try:
        async with github_client_factory() as gh_client:
            proposal = await create_edit_proposal(
                gh_client,
                target_owner,
                target_repo,
                target_path,
                proposed_content,
                summary=summary,
            )

            output_fn(f"\n=== Unified Diff Preview ({proposal.owner}/{proposal.repo}:{proposal.path}) ===")
            output_fn(proposal.diff)
            output_fn(f"Suggested branch: {proposal.branch_name} -> {proposal.base_branch}")
            output_fn("=" * 50)

            try:
                choice = input_fn("Apply this edit and open a PR? (y/n): ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                choice = "n"

            approved = choice in {"y", "yes"}
            if not approved:
                try:
                    await apply_edit_proposal(gh_client, proposal, approved=False)
                except SafeEditError as exc:
                    output_fn(f"Cancelled: {exc}")
                return

            result = await apply_edit_proposal(gh_client, proposal, approved=True)
            output_fn("\nPull Request created successfully!")
            output_fn(f"  Branch    : {result['branch']}")
            output_fn(f"  Commit SHA: {result['commit_sha']}")
            output_fn(f"  PR #{result['pr_number']}: {result['pr_url']}")
    except (GitHubValidationError, GitHubAPIError, SafeEditError) as exc:
        output_fn(f"\nSafe-edit aborted: {exc}")


async def run_repl_loop(
    agent: CodingAgent,
    owner: str,
    repo: str,
    *,
    github_client_factory: Callable[[], GitHubClient] = GitHubClient,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> int:
    """Run the interactive REPL loop using an initialized ``CodingAgent``."""
    try:
        overview = await agent.load_repo_context(owner, repo)
    except Exception as exc:
        overview = f"Warning: could not load repository overview ({exc})."

    output_fn(f"\nConnected to {owner}/{repo}.")
    output_fn("-" * 50)
    output_fn(overview)
    output_fn("-" * 50)
    output_fn(_format_help(owner, repo))

    while True:
        try:
            user_input = input_fn("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            output_fn("\nGoodbye!")
            break

        if not user_input:
            continue

        lowered = user_input.lower()
        if lowered in {"/exit", "/quit"}:
            output_fn("Goodbye!")
            break
        if lowered == "/help":
            output_fn(_format_help(owner, repo))
            continue
        if lowered == "/clear":
            agent.clear_history()
            output_fn("Conversation history cleared.")
            continue
        if lowered == "/refresh":
            try:
                overview = await agent.load_repo_context(owner, repo)
                output_fn("Repository overview refreshed:\n")
                output_fn(overview)
            except Exception as exc:
                output_fn(f"Error refreshing repository overview: {exc}")
            continue

        try:
            if lowered.startswith("/review"):
                target_path = user_input[len("/review") :].strip()
                if not target_path:
                    output_fn("Usage: /review <file_path>")
                    continue
                answer = await agent.ask_with_prompt(
                    "code_review_prompt",
                    {"owner": owner, "repo": repo, "path": target_path},
                )
            elif lowered.startswith("/debug"):
                inline_tb = user_input[len("/debug") :].strip()
                tb_text = _read_multiline_traceback(inline_tb, input_fn, output_fn)
                if not tb_text:
                    output_fn("Cancelled: empty traceback.")
                    continue
                answer = await agent.ask_with_prompt(
                    "debug_error_prompt",
                    {"owner": owner, "repo": repo, "traceback_text": tb_text},
                )
            elif lowered.startswith("/fix") or lowered.startswith("/propose"):
                cmd_len = len("/propose") if lowered.startswith("/propose") else len("/fix")
                rest = user_input[cmd_len:].strip()
                if not rest:
                    output_fn("Usage: /fix <file_path> [description of fix]")
                    continue
                parts = rest.split(maxsplit=1)
                target_path = parts[0]
                task_note = parts[1] if len(parts) > 1 else "fix any bugs found in the file"
                fix_prompt = (
                    f"Inspect `{target_path}` in `{owner}/{repo}` using `read_repo_file`, "
                    f"and call `propose_edit` with the updated file content to {task_note}. "
                    "Do not apply changes directly."
                )
                answer = await agent.ask(fix_prompt)
            else:
                answer = await agent.ask(user_input)
        except LLMClientError as exc:
            output_fn(f"\nAssistant Error: {exc}")
            continue
        except Exception as exc:
            output_fn(f"\nUnexpected error during request: {exc}")
            continue

        if agent.tool_history:
            called = " -> ".join(step["name"] for step in agent.tool_history)
            output_fn(f"\n[Tools used: {called}]")
        output_fn(f"\nAssistant>\n{answer}")

        await _handle_proposed_edits(
            agent,
            github_client_factory,
            input_fn,
            output_fn,
        )

    return 0


async def run_cli(
    repo_slug: str | None = None,
    *,
    load_env: bool = True,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
) -> int:
    """Validate credentials, connect to the MCP server over stdio, and launch the REPL."""
    validate_startup_config(load_env=load_env)
    llm = GroqLLMClient(load_env=False)

    if repo_slug is None:
        entered = input_fn(f"Target repo (owner/repo) [{DEFAULT_REPO_SLUG}]: ").strip()
        repo_slug = entered or DEFAULT_REPO_SLUG

    owner, repo = parse_repo_slug(repo_slug)

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "ai_coding_assistant_mcp.mcp_server"],
        cwd=PROJECT_ROOT,
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            agent = CodingAgent(session, llm, max_rounds=6, max_turns=6)
            return await run_repl_loop(
                agent,
                owner,
                repo,
                github_client_factory=GitHubClient,
                input_fn=input_fn,
                output_fn=output_fn,
            )


def main() -> int:
    repo_arg = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        return asyncio.run(run_cli(repo_arg))
    except (ValueError, LLMClientError, GitHubAPIError) as exc:
        print(f"Configuration / Startup Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
