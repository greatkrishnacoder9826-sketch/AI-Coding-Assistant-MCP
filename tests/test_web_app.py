"""Tests for the RepoX Starlette web backend and static UI assets."""

from __future__ import annotations

import base64
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

from ai_coding_assistant_mcp import mcp_server
from ai_coding_assistant_mcp.github_client import GitHubClient
from ai_coding_assistant_mcp.llm_client import GroqLLMClient
from ai_coding_assistant_mcp.web_app import create_app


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


class WebAppTests(unittest.TestCase):
    """End-to-end tests for RepoX web routes and static files."""

    def _make_test_client(self) -> tuple[TestClient, list[tuple[str, str]]]:
        write_log: list[tuple[str, str]] = []
        dummy_code = 'x = 1\nz = print("z", z)\n'

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if request.method != "GET":
                write_log.append((request.method, path))

            if request.method == "GET" and path == "/repos/octocat/buggy":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "octocat/buggy",
                        "description": "Buggy demo",
                        "private": False,
                        "default_branch": "main",
                        "language": "Python",
                        "stargazers_count": 3,
                        "forks_count": 1,
                        "open_issues_count": 1,
                        "html_url": "https://github.com/octocat/buggy",
                    },
                )
            if request.method == "GET" and path == "/repos/octocat/buggy/branches":
                return httpx.Response(200, json=[{"name": "main"}])
            if request.method == "GET" and path == "/repos/octocat/buggy/contents":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "name": "dummy.py",
                            "path": "dummy.py",
                            "type": "file",
                            "size": len(dummy_code),
                            "sha": "sha1234",
                            "html_url": "https://github.com/octocat/buggy/blob/main/dummy.py",
                        }
                    ],
                )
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
                        "sha": "sha1234",
                        "encoding": "base64",
                        "content": _b64(dummy_code),
                    },
                )
            if request.method == "GET" and path == "/repos/octocat/buggy/git/ref/heads/main":
                return httpx.Response(200, json={"object": {"sha": "head123"}})
            if request.method == "POST" and path == "/repos/octocat/buggy/git/refs":
                body = json.loads(request.content.decode("utf-8"))
                return httpx.Response(201, json={"ref": body["ref"]})
            if request.method == "PUT" and path == "/repos/octocat/buggy/contents/dummy.py":
                return httpx.Response(200, json={"commit": {"sha": "commit999"}})
            if request.method == "POST" and path == "/repos/octocat/buggy/pulls":
                return httpx.Response(
                    201,
                    json={"number": 9, "html_url": "https://github.com/octocat/buggy/pull/9"},
                )
            return httpx.Response(404, json={"message": "Not Found"})

        transport = httpx.MockTransport(handler)

        def gh_factory() -> GitHubClient:
            return GitHubClient(token="test-token", load_env=False, transport=transport)

        replies = [
            _msg_reply(
                None,
                [_tool_call("c1", "read_repo_file", {"owner": "octocat", "repo": "buggy", "path": "dummy.py"})],
            ),
            _msg_reply("`dummy.py` fails on line 2 because `z` is undefined."),
            _msg_reply(
                None,
                [
                    _tool_call(
                        "d1",
                        "inspect_error",
                        {
                            "owner": "octocat",
                            "repo": "buggy",
                            "traceback_text": 'File "dummy.py", line 2\nNameError: name \'z\' is not defined',
                        },
                    )
                ],
            ),
            _msg_reply("1. What the error says: NameError on line 2."),
        ]

        sdk = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: replies.pop(0)))
        )

        def llm_factory() -> GroqLLMClient:
            return GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        self._gh_patch = patch.object(mcp_server, "_client_factory", gh_factory)
        self._gh_patch.start()
        self.addCleanup(self._gh_patch.stop)

        app = create_app(llm_factory=llm_factory, github_factory=gh_factory, load_env=False)
        return TestClient(app), write_log

    def test_static_ui_served_with_repox_branding_and_liquid_filter(self) -> None:
        client, _ = self._make_test_client()
        html = client.get("/")
        self.assertEqual(html.status_code, 200)
        self.assertIn("Repo<span>X</span>", html.text)
        self.assertIn('id="liquid-distort"', html.text)

        css = client.get("/static/styles.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("backdrop-filter", css.text)
        self.assertIn("--neon-orange", css.text)

        js = client.get("/static/app.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("/api/propose-edit", js.text)

    def test_full_api_flow_connect_chat_debug_propose_reject_and_approve(self) -> None:
        client, write_log = self._make_test_client()

        health = client.get("/api/health").json()
        self.assertEqual(health["brand"], "RepoX")

        conn = client.post("/api/connect", json={"repo_slug": "octocat/buggy"})
        self.assertEqual(conn.status_code, 200)
        self.assertEqual(conn.json()["full_name"], "octocat/buggy")

        file_res = client.get("/api/file", params={"owner": "octocat", "repo": "buggy", "path": "dummy.py"})
        self.assertEqual(file_res.status_code, 200)
        self.assertIn("z = print", file_res.json()["content"])

        chat_res = client.post("/api/chat", json={"message": "Explain dummy.py"})
        self.assertEqual(chat_res.status_code, 200)
        self.assertIn("dummy.py", chat_res.json()["answer"])
        self.assertEqual([t["name"] for t in chat_res.json()["tool_history"]], ["read_repo_file"])

        dbg_res = client.post(
            "/api/debug",
            json={"traceback_text": 'File "dummy.py", line 2\nNameError: name \'z\' is not defined'},
        )
        self.assertEqual(dbg_res.status_code, 200)
        self.assertIn("NameError", dbg_res.json()["diagnosis"])

        # Propose & Reject -> zero writes
        prop1 = client.post(
            "/api/propose-edit",
            json={
                "path": "dummy.py",
                "proposed_content": 'x = 1\nz = x + 1\nprint("z", z)\n',
                "summary": "Fix NameError",
            },
        )
        self.assertEqual(prop1.status_code, 200)
        pid1 = prop1.json()["proposal_id"]
        rej = client.post("/api/apply-edit", json={"proposal_id": pid1, "approved": False})
        self.assertEqual(rej.status_code, 200)
        self.assertFalse(rej.json()["applied"])
        self.assertEqual(write_log, [])

        # Propose & Approve -> branch -> commit -> PR #9
        prop2 = client.post(
            "/api/propose-edit",
            json={
                "path": "dummy.py",
                "proposed_content": 'x = 1\nz = x + 1\nprint("z", z)\n',
                "summary": "Fix NameError",
            },
        )
        pid2 = prop2.json()["proposal_id"]
        app_res = client.post("/api/apply-edit", json={"proposal_id": pid2, "approved": True})
        self.assertEqual(app_res.status_code, 200)
        self.assertTrue(app_res.json()["applied"])
        self.assertEqual(app_res.json()["pr_url"], "https://github.com/octocat/buggy/pull/9")
        self.assertEqual(
            write_log,
            [
                ("POST", "/repos/octocat/buggy/git/refs"),
                ("PUT", "/repos/octocat/buggy/contents/dummy.py"),
                ("POST", "/repos/octocat/buggy/pulls"),
            ],
        )

        clr = client.post("/api/clear")
        self.assertEqual(clr.status_code, 200)
        self.assertTrue(clr.json()["cleared"])

    def test_passcode_guard_blocks_unauthorized_pr_apply(self) -> None:
        client, write_log = self._make_test_client()
        with patch.dict(os.environ, {"REPOX_PR_PASSCODE": "secret123"}):
            health = client.get("/api/health").json()
            self.assertTrue(health["passcode_required"])

            client.post("/api/connect", json={"repo_slug": "octocat/buggy"})
            prop = client.post(
                "/api/propose-edit",
                json={
                    "path": "dummy.py",
                    "proposed_content": 'x = 1\nz = 2\nprint("z", z)\n',
                    "summary": "Fix NameError",
                },
            )
            pid = prop.json()["proposal_id"]

            blocked = client.post(
                "/api/apply-edit",
                json={"proposal_id": pid, "approved": True, "passcode": "wrong"},
            )
            self.assertEqual(blocked.status_code, 403)
            self.assertEqual(write_log, [])

            allowed = client.post(
                "/api/apply-edit",
                json={"proposal_id": pid, "approved": True, "passcode": "secret123"},
            )
            self.assertEqual(allowed.status_code, 200)
            self.assertTrue(allowed.json()["applied"])

    def test_multi_user_sessions_are_isolated(self) -> None:
        client, _ = self._make_test_client()
        hdr_a = {"X-RepoX-Session": "friend-alice"}
        hdr_b = {"X-RepoX-Session": "friend-bob"}

        client.post("/api/connect", json={"repo_slug": "octocat/buggy"}, headers=hdr_a)
        health_a = client.get("/api/health", headers=hdr_a).json()
        health_b = client.get("/api/health", headers=hdr_b).json()

        self.assertEqual(health_a["active_repo"], "octocat/buggy")
        self.assertIsNone(health_b["active_repo"])

        keys_res = client.post(
            "/api/session-keys",
            json={"github_token": "ghp_alice_only"},
            headers=hdr_a,
        )
        self.assertTrue(keys_res.json()["using_custom_github"])
        self.assertTrue(client.get("/api/health", headers=hdr_a).json()["using_custom_github"])
        self.assertFalse(client.get("/api/health", headers=hdr_b).json()["using_custom_github"])


if __name__ == "__main__":
    unittest.main()
