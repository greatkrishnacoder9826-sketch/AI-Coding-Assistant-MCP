"""End-to-end integration and error-path tests across MCP server, agent, safe edits, and CLI."""

from __future__ import annotations

import base64
import importlib
import io
import json
import os
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

import groq
import httpx

from ai_coding_assistant_mcp import mcp_server
from ai_coding_assistant_mcp.agent import CodingAgent
from ai_coding_assistant_mcp.github_client import GitHubClient
from ai_coding_assistant_mcp.llm_client import GroqLLMClient

cli_main = importlib.import_module("ai_coding_assistant_mcp.main")


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def _msg_reply(content: str | None = None, tool_calls: list[SimpleNamespace] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=tool_calls or [])
            )
        ]
    )


def _tool_call(call_id: str, name: str, arguments: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


class InProcessMCPSession:
    """Minimal ClientSession-compatible adapter calling the real MCPServer in-process."""

    def __init__(self, server) -> None:
        self._server = server

    async def list_tools(self):
        tools = await self._server.list_tools()
        return SimpleNamespace(tools=tools)

    async def call_tool(self, name: str, arguments: dict):
        return await self._server.call_tool(name, arguments)

    async def read_resource(self, uri: str):
        contents = await self._server.read_resource(uri)
        return SimpleNamespace(contents=list(contents))

    async def get_prompt(self, name: str, arguments: dict[str, str] | None = None):
        return await self._server.get_prompt(name, arguments)


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    """Integration tests covering normal workflows, approval gates, and failure paths."""

    def _build_mock_github_transport(self, write_log: list[tuple[str, str]]) -> httpx.MockTransport:
        dummy_code = (
            'x=int(input("Enter the number 1"))\n'
            'y=int(input("Enter the number 2"))\n'
            "\n"
            'z = print("z",z)\n'
        )

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if request.method != "GET":
                write_log.append((request.method, path))

            if request.method == "GET" and path == "/repos/octocat/buggy":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "octocat/buggy",
                        "description": "Test repo",
                        "private": False,
                        "default_branch": "main",
                        "language": "Python",
                        "stargazers_count": 1,
                        "forks_count": 0,
                        "open_issues_count": 1,
                        "html_url": "https://github.com/octocat/buggy",
                    },
                )
            if request.method == "GET" and path == "/repos/octocat/buggy/branches":
                return httpx.Response(200, json=[{"name": "main"}])
            if request.method == "GET" and path == "/repos/octocat/buggy/git/trees/HEAD":
                return httpx.Response(
                    200,
                    json={"tree": [{"path": "dummy.py", "type": "blob", "size": len(dummy_code)}]},
                )
            if request.method == "GET" and path == "/repos/octocat/buggy/contents/dummy.py":
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(dummy_code),
                        "sha": "sha_orig_123",
                        "encoding": "base64",
                        "content": _b64(dummy_code),
                        "html_url": "https://github.com/octocat/buggy/blob/main/dummy.py",
                    },
                )
            if request.method == "GET" and path == "/repos/octocat/buggy/git/ref/heads/main":
                return httpx.Response(200, json={"object": {"sha": "head_sha_999"}})
            if request.method == "POST" and path == "/repos/octocat/buggy/git/refs":
                body = json.loads(request.content.decode("utf-8"))
                return httpx.Response(201, json={"ref": body["ref"]})
            if request.method == "PUT" and path == "/repos/octocat/buggy/contents/dummy.py":
                return httpx.Response(200, json={"commit": {"sha": "commit_sha_777"}})
            if request.method == "POST" and path == "/repos/octocat/buggy/pulls":
                return httpx.Response(
                    201,
                    json={"number": 7, "html_url": "https://github.com/octocat/buggy/pull/7"},
                )
            return httpx.Response(404, json={"message": "Not Found"})

        return httpx.MockTransport(handler)

    async def test_search_read_explain_and_path_traversal_rejection(self) -> None:
        write_log: list[tuple[str, str]] = []
        transport = self._build_mock_github_transport(write_log)

        def gh_factory() -> GitHubClient:
            return GitHubClient(token="test-token", load_env=False, transport=transport)

        replies = [
            _msg_reply(
                None,
                [_tool_call("c1", "search_repo_code", {"owner": "octocat", "repo": "buggy", "query": "print"})],
            ),
            _msg_reply(
                None,
                [_tool_call("c2", "read_repo_file", {"owner": "octocat", "repo": "buggy", "path": "dummy.py"})],
            ),
            _msg_reply("`print` is on line 4 of `dummy.py`, where `z` is used before assignment."),
            _msg_reply(
                None,
                [_tool_call("c3", "read_repo_file", {"owner": "octocat", "repo": "buggy", "path": "../../.env"})],
            ),
            _msg_reply("The requested path `../../.env` was rejected as invalid."),
        ]

        sdk = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: replies.pop(0)))
        )
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        with patch.object(mcp_server, "_client_factory", gh_factory):
            session = InProcessMCPSession(mcp_server.mcp)
            agent = CodingAgent(session, llm)

            answer = await agent.ask("Where is print used and what is the bug?")
            self.assertIn("dummy.py", answer)
            self.assertEqual([t["name"] for t in agent.tool_history], ["search_repo_code", "read_repo_file"])

            traversal_answer = await agent.ask("Read ../../.env")
            self.assertIn("rejected", traversal_answer.lower())
            self.assertIn("Invalid repository path", agent.tool_history[0]["result"])
            self.assertEqual(write_log, [])

    async def test_cli_debug_propose_decline_and_approve_and_api_rate_limit(self) -> None:
        write_log: list[tuple[str, str]] = []
        transport = self._build_mock_github_transport(write_log)

        def gh_factory() -> GitHubClient:
            return GitHubClient(token="test-token", load_env=False, transport=transport)

        fixed_code = 'x = int(input("Enter the number 1: "))\ny = int(input("Enter the number 2: "))\nz = x + y\nprint("z", z)\n'
        dummy_request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        rate_limit_err = groq.RateLimitError(
            message="Rate limit exceeded",
            response=httpx.Response(429, request=dummy_request),
            body=None,
        )

        actions: list[object] = [
            # 1) /debug -> inspect_error -> 5-section diagnosis
            _msg_reply(
                None,
                [
                    _tool_call(
                        "dbg1",
                        "inspect_error",
                        {
                            "owner": "octocat",
                            "repo": "buggy",
                            "traceback_text": 'Traceback (most recent call last):\n  File "dummy.py", line 4, in <module>\nNameError: name \'z\' is not defined',
                        },
                    )
                ],
            ),
            _msg_reply(
                "1. What the error says: NameError\n"
                "2. Likely cause: z undefined\n"
                "3. Evidence from source code: line 4\n"
                "4. Minimal suggested fix: z = x + y\n"
                "5. What still needs verification: run script"
            ),
            # 2) /fix dummy.py -> propose_edit -> user answers 'n' (decline)
            _msg_reply(
                None,
                [
                    _tool_call(
                        "fix1",
                        "propose_edit",
                        {
                            "owner": "octocat",
                            "repo": "buggy",
                            "path": "dummy.py",
                            "proposed_content": fixed_code,
                            "summary": "Fix NameError",
                        },
                    )
                ],
            ),
            _msg_reply("Proposed fix for dummy.py."),
            # 3) /fix dummy.py -> propose_edit -> user answers 'y' (approve -> PR #7)
            _msg_reply(
                None,
                [
                    _tool_call(
                        "fix2",
                        "propose_edit",
                        {
                            "owner": "octocat",
                            "repo": "buggy",
                            "path": "dummy.py",
                            "proposed_content": fixed_code,
                            "summary": "Fix NameError",
                        },
                    )
                ],
            ),
            _msg_reply("Proposed fix for dummy.py."),
            # 4) Rate limit 429 error on next question -> CLI recovers cleanly
            rate_limit_err,
        ]

        def create(**_):
            item = actions.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        scripted_inputs = iter(
            [
                "/help",
                "/debug",
                "Traceback (most recent call last):",
                '  File "dummy.py", line 4, in <module>',
                "NameError: name 'z' is not defined",
                "END",
                "/fix dummy.py",
                "n",
                "/fix dummy.py",
                "y",
                "Will this crash on 429?",
                "/clear",
                "/exit",
            ]
        )
        outputs: list[str] = []

        with patch.object(mcp_server, "_client_factory", gh_factory):
            session = InProcessMCPSession(mcp_server.mcp)
            agent = CodingAgent(session, llm)
            exit_code = await cli_main.run_repl_loop(
                agent,
                "octocat",
                "buggy",
                github_client_factory=gh_factory,
                input_fn=lambda _: next(scripted_inputs),
                output_fn=outputs.append,
            )

        self.assertEqual(exit_code, 0)
        joined = "\n".join(outputs)
        self.assertIn("Active repository: octocat/buggy", joined)
        self.assertIn("What the error says: NameError", joined)
        self.assertIn("Cancelled: Edit proposal was rejected", joined)
        self.assertIn("https://github.com/octocat/buggy/pull/7", joined)
        self.assertIn("Assistant Error: Groq API rate limit exceeded", joined)
        self.assertIn("Conversation history cleared.", joined)
        self.assertIn("Goodbye!", joined)

        # Exactly one branch -> commit -> PR sequence (only from the approved 'y' run)
        self.assertEqual(
            write_log,
            [
                ("POST", "/repos/octocat/buggy/git/refs"),
                ("PUT", "/repos/octocat/buggy/contents/dummy.py"),
                ("POST", "/repos/octocat/buggy/pulls"),
            ],
        )

    def test_missing_api_keys_return_clean_startup_error(self) -> None:
        stderr_buf = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch(
            "ai_coding_assistant_mcp.main.load_dotenv"
        ), patch.object(cli_main.sys, "argv", ["ai-coding-assistant-mcp", "octocat/buggy"]):
            with redirect_stderr(stderr_buf):
                code = cli_main.main()
        self.assertEqual(code, 1)
        self.assertIn("GROQ_API_KEY", stderr_buf.getvalue())
        self.assertNotIn("Traceback", stderr_buf.getvalue())

        stderr_buf2 = io.StringIO()
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_only"}, clear=True), patch(
            "ai_coding_assistant_mcp.main.load_dotenv"
        ), patch.object(cli_main.sys, "argv", ["ai-coding-assistant-mcp", "octocat/buggy"]):
            with redirect_stderr(stderr_buf2):
                code2 = cli_main.main()
        self.assertEqual(code2, 1)
        self.assertIn("GITHUB_TOKEN", stderr_buf2.getvalue())
        self.assertNotIn("Traceback", stderr_buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
