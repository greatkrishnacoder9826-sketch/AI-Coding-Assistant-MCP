"""Starlette web backend serving the RepoX glassmorphic UI and MCP/Groq API."""

from __future__ import annotations

import hmac
import os
import uuid
from collections import OrderedDict
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import uvicorn
from dotenv import load_dotenv
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ai_coding_assistant_mcp import mcp_server
from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.github_client import (
    GitHubAPIError,
    GitHubClient,
    GitHubValidationError,
)
from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMClientError
from ai_coding_assistant_mcp.safe_edits import (
    EditProposal,
    SafeEditError,
    apply_edit_proposal,
    create_edit_proposal,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MAX_SESSIONS = 100


class InProcessMCPSession:
    """Adapter exposing the MCPServer tools, resources, and prompts to CodingAgent."""

    def __init__(self, server: Any) -> None:
        self._server = server

    async def list_tools(self) -> Any:
        tools = await self._server.list_tools()
        return SimpleNamespace(tools=tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        return await self._server.call_tool(name, arguments)

    async def read_resource(self, uri: str) -> Any:
        contents = await self._server.read_resource(uri)
        return SimpleNamespace(contents=list(contents))

    async def get_prompt(
        self,
        name: str,
        arguments: dict[str, str] | None = None,
    ) -> Any:
        return await self._server.get_prompt(name, arguments)


class UserSession:
    """Isolated per-visitor state (repo context, chat memory, proposals, optional BYO keys)."""

    def __init__(
        self,
        session_id: str,
        mcp_session: InProcessMCPSession,
        *,
        llm_factory: Callable[[], GroqLLMClient],
        github_factory: Callable[[], GitHubClient],
    ) -> None:
        self.session_id = session_id
        self.mcp_session = mcp_session
        self.default_llm_factory = llm_factory
        self.default_github_factory = github_factory
        self.agent: CodingAgent | None = None
        self.active_owner: str | None = None
        self.active_repo: str | None = None
        self.pending_proposals: dict[str, EditProposal] = {}
        self.github_token: str | None = None
        self.groq_api_key: str | None = None

    def make_github_client(self) -> GitHubClient:
        if self.github_token:
            return GitHubClient(token=self.github_token, load_env=False)
        return self.default_github_factory()

    def ensure_agent(self) -> CodingAgent:
        if self.agent is None:
            llm = (
                GroqLLMClient(api_key=self.groq_api_key, load_env=False)
                if self.groq_api_key
                else self.default_llm_factory()
            )
            self.agent = CodingAgent(self.mcp_session, llm, max_rounds=6, max_turns=6)
        return self.agent

    def update_keys(
        self,
        *,
        github_token: str | None = None,
        groq_api_key: str | None = None,
    ) -> None:
        if github_token is not None:
            cleaned_gh = github_token.strip()
            self.github_token = cleaned_gh or None
        if groq_api_key is not None:
            cleaned_groq = groq_api_key.strip()
            if cleaned_groq != (self.groq_api_key or ""):
                self.groq_api_key = cleaned_groq or None
                # Recreate agent on next request so the new Groq key takes effect cleanly.
                self.agent = None

    @contextmanager
    def scoped_mcp_github_token(self) -> Iterator[None]:
        token_ctx = mcp_server._request_github_token.set(self.github_token)
        try:
            yield
        finally:
            mcp_server._request_github_token.reset(token_ctx)


class RepoXState:
    """Manages bounded, isolated ``UserSession`` instances across concurrent visitors."""

    def __init__(
        self,
        *,
        llm_factory: Callable[[], GroqLLMClient] = GroqLLMClient,
        github_factory: Callable[[], GitHubClient] = GitHubClient,
        server: Any = mcp_server.mcp,
        max_sessions: int = MAX_SESSIONS,
    ) -> None:
        self.llm_factory = llm_factory
        self.github_factory = github_factory
        self.mcp_session = InProcessMCPSession(server)
        self.max_sessions = max_sessions
        self.sessions: OrderedDict[str, UserSession] = OrderedDict()

    def get_session(self, request: Request) -> UserSession:
        raw_id = (request.headers.get("X-RepoX-Session") or "").strip()
        session_id = raw_id[:64] if raw_id else "default"

        if session_id in self.sessions:
            self.sessions.move_to_end(session_id)
            return self.sessions[session_id]

        user_session = UserSession(
            session_id,
            self.mcp_session,
            llm_factory=self.llm_factory,
            github_factory=self.github_factory,
        )
        self.sessions[session_id] = user_session
        while len(self.sessions) > self.max_sessions:
            self.sessions.popitem(last=False)
        return user_session


def _parse_repo_input(data: dict[str, Any]) -> tuple[str, str]:
    slug = str(data.get("repo_slug") or "").strip()
    if slug:
        parts = [p.strip() for p in slug.split("/") if p.strip()]
        if len(parts) != 2:
            raise ValueError("Repository must be in 'owner/repo' format.")
        return parts[0], parts[1]

    owner = str(data.get("owner") or "").strip()
    repo = str(data.get("repo") or "").strip()
    if not owner or not repo:
        raise ValueError("Both 'owner' and 'repo' are required.")
    return owner, repo


def _proposal_to_dict(proposal_id: str, proposal: EditProposal) -> dict[str, Any]:
    return {
        "proposal_id": proposal_id,
        "owner": proposal.owner,
        "repo": proposal.repo,
        "path": proposal.path,
        "original_sha": proposal.original_sha,
        "branch_name": proposal.branch_name,
        "base_branch": proposal.base_branch,
        "commit_message": proposal.commit_message,
        "summary": proposal.summary,
        "diff": proposal.diff,
        "original_content": proposal.original_content,
        "proposed_content": proposal.proposed_content,
    }


def create_app(
    *,
    llm_factory: Callable[[], GroqLLMClient] = GroqLLMClient,
    github_factory: Callable[[], GitHubClient] = GitHubClient,
    load_env: bool = True,
) -> Starlette:
    """Create the Starlette ASGI application for RepoX."""
    if load_env:
        load_dotenv()

    state = RepoXState(llm_factory=llm_factory, github_factory=github_factory)

    async def index(_: Request) -> Response:
        return FileResponse(STATIC_DIR / "index.html")

    async def health(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        has_server_groq = bool((os.getenv("GROQ_API_KEY") or "").strip())
        has_server_github = bool((os.getenv("GITHUB_TOKEN") or "").strip())
        passcode_required = bool((os.getenv("REPOX_PR_PASSCODE") or "").strip()) and not bool(
            user_session.github_token
        )
        return JSONResponse(
            {
                "brand": "RepoX",
                "status": "ok",
                "groq_configured": has_server_groq or bool(user_session.groq_api_key),
                "github_configured": has_server_github or bool(user_session.github_token),
                "using_custom_github": bool(user_session.github_token),
                "using_custom_groq": bool(user_session.groq_api_key),
                "passcode_required": passcode_required,
                "active_repo": (
                    f"{user_session.active_owner}/{user_session.active_repo}"
                    if user_session.active_owner and user_session.active_repo
                    else None
                ),
            }
        )

    async def set_session_keys(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

        if not isinstance(body, dict):
            return JSONResponse({"error": "Request body must be a JSON object."}, status_code=400)

        github_token = body.get("github_token") if "github_token" in body else None
        groq_api_key = body.get("groq_api_key") if "groq_api_key" in body else None
        user_session.update_keys(
            github_token=str(github_token) if github_token is not None else None,
            groq_api_key=str(groq_api_key) if groq_api_key is not None else None,
        )
        return JSONResponse(
            {
                "updated": True,
                "using_custom_github": bool(user_session.github_token),
                "using_custom_groq": bool(user_session.groq_api_key),
            }
        )

    async def connect_repo(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        try:
            body = await request.json()
            owner, repo = _parse_repo_input(body)
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        try:
            async with user_session.make_github_client() as client:
                repo_info = await client.get_repo(owner, repo)
                branches = await client.list_branches(owner, repo, per_page=10)
                entries = await client.list_directory(owner, repo, "")
        except (GitHubValidationError, GitHubAPIError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        user_session.active_owner = owner
        user_session.active_repo = repo

        overview_lines = [
            f"# {repo_info.get('full_name', f'{owner}/{repo}')}",
            f"- Description: {repo_info.get('description') or 'No description provided.'}",
            f"- Visibility: {'private' if repo_info.get('private') else 'public'}",
            f"- Default branch: {repo_info.get('default_branch', 'main')}",
            f"- Primary language: {repo_info.get('language') or 'N/A'}",
            f"- Stars: {repo_info.get('stargazers_count', 0)} | Forks: {repo_info.get('forks_count', 0)} | Open issues: {repo_info.get('open_issues_count', 0)}",
        ]
        overview_text = "\n".join(overview_lines)

        if user_session.agent is not None:
            user_session.agent.active_repo = (owner, repo)
            user_session.agent.repo_context = overview_text

        return JSONResponse(
            {
                "owner": owner,
                "repo": repo,
                "full_name": repo_info.get("full_name", f"{owner}/{repo}"),
                "description": repo_info.get("description") or "No description provided.",
                "default_branch": repo_info.get("default_branch", "main"),
                "language": repo_info.get("language") or "N/A",
                "private": bool(repo_info.get("private")),
                "stars": repo_info.get("stargazers_count", 0),
                "open_issues": repo_info.get("open_issues_count", 0),
                "html_url": repo_info.get("html_url", ""),
                "branches": [b.get("name") for b in branches if b.get("name")],
                "entries": entries,
                "overview": overview_text,
            }
        )

    async def list_files(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        owner = request.query_params.get("owner") or user_session.active_owner or ""
        repo = request.query_params.get("repo") or user_session.active_repo or ""
        path = request.query_params.get("path", "")
        if not owner or not repo:
            return JSONResponse({"error": "Connect a repository first."}, status_code=400)

        try:
            async with user_session.make_github_client() as client:
                entries = await client.list_directory(owner, repo, path)
            return JSONResponse({"owner": owner, "repo": repo, "path": path, "entries": entries})
        except (GitHubValidationError, GitHubAPIError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def read_file(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        owner = request.query_params.get("owner") or user_session.active_owner or ""
        repo = request.query_params.get("repo") or user_session.active_repo or ""
        path = request.query_params.get("path", "")
        if not owner or not repo or not path:
            return JSONResponse({"error": "owner, repo, and path are required."}, status_code=400)

        try:
            async with user_session.make_github_client() as client:
                file_data = await client.get_file_content(owner, repo, path)
            return JSONResponse(file_data)
        except (GitHubValidationError, GitHubAPIError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def _maybe_register_agent_proposal(
        user_session: UserSession,
        agent: CodingAgent,
    ) -> dict[str, Any] | None:
        proposals = [
            step
            for step in agent.tool_history
            if step.get("name") == "propose_edit"
            and not str(step.get("result", "")).startswith("Error")
        ]
        if not proposals:
            return None

        args = proposals[-1].get("arguments") or {}
        p_owner = str(args.get("owner") or "").strip()
        p_repo = str(args.get("repo") or "").strip()
        p_path = str(args.get("path") or "").strip()
        p_content = args.get("proposed_content")
        p_summary = str(args.get("summary") or "").strip()
        if not (p_owner and p_repo and p_path and isinstance(p_content, str)):
            return None

        async with user_session.make_github_client() as client:
            proposal = await create_edit_proposal(
                client,
                p_owner,
                p_repo,
                p_path,
                p_content,
                summary=p_summary,
            )
        pid = uuid.uuid4().hex[:12]
        user_session.pending_proposals[pid] = proposal
        return _proposal_to_dict(pid, proposal)

    async def chat(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

        message = str(body.get("message") or "").strip()
        if not message:
            return JSONResponse({"error": "message must not be empty."}, status_code=400)

        owner = str(body.get("owner") or user_session.active_owner or "").strip()
        repo = str(body.get("repo") or user_session.active_repo or "").strip()

        try:
            agent = user_session.ensure_agent()
            with user_session.scoped_mcp_github_token():
                if owner and repo and agent.active_repo != (owner, repo):
                    try:
                        await agent.load_repo_context(owner, repo)
                    except Exception:
                        pass
                answer = await agent.ask(message)
                detected_proposal = await _maybe_register_agent_proposal(user_session, agent)
        except LLMClientError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)
        except (GitHubValidationError, GitHubAPIError, SafeEditError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        return JSONResponse(
            {
                "answer": answer,
                "tool_history": [
                    {"name": s["name"], "arguments": s["arguments"]} for s in agent.tool_history
                ],
                "turn_count": agent.memory.turn_count,
                "detected_proposal": detected_proposal,
            }
        )

    async def debug_traceback(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

        traceback_text = str(body.get("traceback_text") or "").strip()
        if not traceback_text:
            return JSONResponse({"error": "traceback_text must not be empty."}, status_code=400)

        owner = str(body.get("owner") or user_session.active_owner or "").strip()
        repo = str(body.get("repo") or user_session.active_repo or "").strip()
        if not owner or not repo:
            return JSONResponse({"error": "Connect a repository first."}, status_code=400)

        try:
            agent = user_session.ensure_agent()
            with user_session.scoped_mcp_github_token():
                if agent.active_repo != (owner, repo):
                    try:
                        await agent.load_repo_context(owner, repo)
                    except Exception:
                        pass
                diagnosis = await agent.ask_with_prompt(
                    "debug_error_prompt",
                    {"owner": owner, "repo": repo, "traceback_text": traceback_text},
                )
        except LLMClientError as exc:
            return JSONResponse({"error": str(exc)}, status_code=502)

        return JSONResponse(
            {
                "diagnosis": diagnosis,
                "tool_history": [
                    {"name": s["name"], "arguments": s["arguments"]} for s in agent.tool_history
                ],
                "turn_count": agent.memory.turn_count,
            }
        )

    async def propose_edit_endpoint(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

        owner = str(body.get("owner") or user_session.active_owner or "").strip()
        repo = str(body.get("repo") or user_session.active_repo or "").strip()
        path = str(body.get("path") or "").strip()
        proposed_content = body.get("proposed_content")
        summary = str(body.get("summary") or "").strip()

        if not owner or not repo or not path:
            return JSONResponse({"error": "owner, repo, and path are required."}, status_code=400)
        if not isinstance(proposed_content, str):
            return JSONResponse({"error": "proposed_content must be a string."}, status_code=400)

        try:
            async with user_session.make_github_client() as client:
                proposal = await create_edit_proposal(
                    client,
                    owner,
                    repo,
                    path,
                    proposed_content,
                    summary=summary,
                )
        except (GitHubValidationError, GitHubAPIError, SafeEditError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        pid = uuid.uuid4().hex[:12]
        user_session.pending_proposals[pid] = proposal
        return JSONResponse(_proposal_to_dict(pid, proposal))

    async def apply_edit_endpoint(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "Invalid JSON body."}, status_code=400)

        proposal_id = str(body.get("proposal_id") or "").strip()
        approved = bool(body.get("approved", False))
        proposal = user_session.pending_proposals.get(proposal_id)
        if proposal is None:
            return JSONResponse({"error": "Edit proposal not found or expired."}, status_code=404)

        expected_passcode = (os.getenv("REPOX_PR_PASSCODE") or "").strip()
        if approved and expected_passcode and not user_session.github_token:
            supplied_passcode = str(body.get("passcode") or "").strip()
            if not hmac.compare_digest(supplied_passcode, expected_passcode):
                return JSONResponse(
                    {"error": "Invalid or missing PR approval passcode (REPOX_PR_PASSCODE)."},
                    status_code=403,
                )

        try:
            async with user_session.make_github_client() as client:
                if not approved:
                    try:
                        await apply_edit_proposal(client, proposal, approved=False)
                    except SafeEditError as exc:
                        user_session.pending_proposals.pop(proposal_id, None)
                        return JSONResponse({"applied": False, "message": str(exc)})

                result = await apply_edit_proposal(client, proposal, approved=True)
        except (GitHubValidationError, GitHubAPIError, SafeEditError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        user_session.pending_proposals.pop(proposal_id, None)
        return JSONResponse(result)

    async def clear_session(request: Request) -> JSONResponse:
        user_session = state.get_session(request)
        if user_session.agent is not None:
            user_session.agent.clear_history()
        return JSONResponse({"cleared": True, "turn_count": 0})

    routes = [
        Route("/", index, methods=["GET"]),
        Route("/api/health", health, methods=["GET"]),
        Route("/api/session-keys", set_session_keys, methods=["POST"]),
        Route("/api/connect", connect_repo, methods=["POST"]),
        Route("/api/files", list_files, methods=["GET"]),
        Route("/api/file", read_file, methods=["GET"]),
        Route("/api/chat", chat, methods=["POST"]),
        Route("/api/debug", debug_traceback, methods=["POST"]),
        Route("/api/propose-edit", propose_edit_endpoint, methods=["POST"]),
        Route("/api/apply-edit", apply_edit_endpoint, methods=["POST"]),
        Route("/api/clear", clear_session, methods=["POST"]),
        Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
    ]
    return Starlette(routes=routes)


def main() -> None:
    """Launch the RepoX web UI server (supports HOST and PORT env vars for cloud deploy)."""
    port_raw = os.getenv("PORT", str(DEFAULT_PORT))
    port = int(port_raw)
    host = os.getenv("HOST") or ("0.0.0.0" if os.getenv("PORT") else DEFAULT_HOST)
    app = create_app()
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
