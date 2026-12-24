"""Unit tests for ai_coding_assistant_mcp.debugging and MCP inspect_error tool."""

from __future__ import annotations

import base64
import unittest
from unittest.mock import patch

import httpx

from ai_coding_assistant_mcp import mcp_server
from ai_coding_assistant_mcp.debugging import (
    build_debug_prompt,
    extract_code_window,
    match_frame_to_repo_path,
    parse_traceback,
)
from ai_coding_assistant_mcp.github_client import GitHubClient


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class DebuggingHelpersTests(unittest.TestCase):
    """Tests for traceback parsing, code window extraction, and debug prompt generation."""

    def test_parse_standard_tracebacks(self) -> None:
        tb_name = (
            "Traceback (most recent call last):\n"
            '  File "dummy.py", line 4, in <module>\n'
            '    z = print("z",z)\n'
            "NameError: name 'z' is not defined\n"
        )
        parsed = parse_traceback(tb_name)
        self.assertTrue(parsed["is_valid"])
        self.assertEqual(parsed["error_type"], "NameError")
        self.assertEqual(parsed["error_message"], "name 'z' is not defined")
        self.assertEqual(
            parsed["frames"],
            [{"file": "dummy.py", "line_number": 4, "function": "<module>"}],
        )

        tb_multi = (
            "Traceback (most recent call last):\n"
            '  File "C:\\repo\\src\\app.py", line 12, in main\n'
            "    total = add_prices('10', 5)\n"
            '  File "C:\\repo\\src\\helpers.py", line 3, in add_prices\n'
            "    return a + b\n"
            'TypeError: can only concatenate str (not "int") to str\n'
        )
        parsed_multi = parse_traceback(tb_multi)
        self.assertTrue(parsed_multi["is_valid"])
        self.assertEqual(parsed_multi["error_type"], "TypeError")
        self.assertEqual(len(parsed_multi["frames"]), 2)
        self.assertEqual(parsed_multi["frames"][1]["function"], "add_prices")

        tb_fnf = (
            "Traceback (most recent call last):\n"
            '  File "reader.py", line 7, in load_cfg\n'
            "    open('missing.json')\n"
            "FileNotFoundError: [Errno 2] No such file or directory: 'missing.json'\n"
        )
        parsed_fnf = parse_traceback(tb_fnf)
        self.assertTrue(parsed_fnf["is_valid"])
        self.assertEqual(parsed_fnf["error_type"], "FileNotFoundError")
        self.assertIn("missing.json", parsed_fnf["error_message"])

    def test_parse_malformed_or_empty_traceback_does_not_crash(self) -> None:
        empty = parse_traceback("   ")
        self.assertFalse(empty["is_valid"])
        self.assertEqual(empty["frames"], [])
        self.assertIsNone(empty["error_type"])

        malformed = parse_traceback("just some random log text\nnothing useful here")
        self.assertFalse(malformed["is_valid"])
        self.assertEqual(malformed["frames"], [])
        self.assertIn("random log text", malformed["raw_text"])

    def test_extract_code_window_and_edge_cases(self) -> None:
        content = "\n".join(f"line_{i}" for i in range(1, 11))

        start_win = extract_code_window(content, 1, radius=2)
        self.assertIn(">>> 1 | line_1", start_win)
        self.assertIn("    3 | line_3", start_win)
        self.assertNotIn("line_4", start_win)

        end_win = extract_code_window(content, 10, radius=2)
        self.assertIn("     8 | line_8", end_win)
        self.assertIn(">>> 10 | line_10", end_win)

        out_of_range = extract_code_window(content, 99, radius=2)
        self.assertIn("beyond end of file", out_of_range)

        empty_file = extract_code_window("", 1)
        self.assertIn("empty", empty_file.lower())

    def test_match_frame_to_repo_path_and_build_debug_prompt(self) -> None:
        repo_paths = ["src/app.py", "src/helpers.py", "README.md"]
        self.assertEqual(
            match_frame_to_repo_path("C:\\Users\\me\\proj\\src\\helpers.py", repo_paths),
            "src/helpers.py",
        )
        self.assertIsNone(
            match_frame_to_repo_path("C:\\Python312\\Lib\\json\\__init__.py", repo_paths)
        )
        self.assertIsNone(match_frame_to_repo_path("<stdin>", repo_paths))

        prompt = build_debug_prompt("NameError: name 'z' is not defined", "Krishna19960", "test-buggy-repo")
        for section in (
            "What the error says",
            "Likely cause",
            "Evidence from source code",
            "Minimal suggested fix",
            "What still needs verification",
        ):
            self.assertIn(section, prompt)


class InspectErrorToolTests(unittest.IsolatedAsyncioTestCase):
    """Tests for the inspect_error MCP tool with mocked GitHubClient."""

    def _mock_factory(self) -> GitHubClient:
        dummy_code = (
            'x=int(input("Enter the number 1"))\n'
            'y=int(input("Enter the number 2"))\n'
            "\n"
            'z = print("z",z)\n'
        )

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path == "/repos/octocat/demo/git/trees/HEAD":
                return httpx.Response(
                    200,
                    json={"tree": [{"path": "dummy.py", "type": "blob", "size": len(dummy_code)}]},
                )
            if path == "/repos/octocat/demo/contents/dummy.py":
                return httpx.Response(
                    200,
                    json={
                        "name": "dummy.py",
                        "path": "dummy.py",
                        "type": "file",
                        "size": len(dummy_code),
                        "sha": "abc",
                        "encoding": "base64",
                        "content": _b64(dummy_code),
                    },
                )
            return httpx.Response(404, json={"message": "Not Found"})

        return GitHubClient(
            token="test-token",
            load_env=False,
            transport=httpx.MockTransport(handler),
        )

    async def test_inspect_error_returns_window_and_skips_missing_files(self) -> None:
        tb = (
            "Traceback (most recent call last):\n"
            '  File "/usr/lib/python3.12/runpy.py", line 198, in _run_module_as_main\n'
            '  File "missing_local.py", line 10, in helper\n'
            '  File "dummy.py", line 4, in <module>\n'
            '    z = print("z",z)\n'
            "NameError: name 'z' is not defined\n"
        )
        with patch.object(mcp_server, "_client_factory", self._mock_factory):
            output = await mcp_server.inspect_error("octocat", "demo", tb)
            bad_output = await mcp_server.inspect_error("octocat", "demo", "not a traceback")
            missing_repo = await mcp_server.inspect_error("octocat", "missing", tb)

        self.assertIn("Error: NameError: name 'z' is not defined", output)
        self.assertIn("Frame: dummy.py:4 in <module>", output)
        self.assertIn('>>> 4 | z = print("z",z)', output)
        self.assertIn("missing_local.py:10", output)
        self.assertIn("Could not parse a valid Python traceback", bad_output)
        self.assertIn("HTTP 404", missing_repo)


if __name__ == "__main__":
    unittest.main()
