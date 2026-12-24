"""Unit tests for ai_coding_assistant_mcp.agent and tool calling."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from ai_coding_assistant_mcp.agent import (
    CodingAgent,
    mcp_tools_to_groq_schema,
    run_agent_turn,
)
from ai_coding_assistant_mcp.llm_client import GroqLLMClient


def _make_mcp_tool(name: str, description: str, required: list[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": {"owner": {"type": "string"}, "repo": {"type": "string"}},
            "required": required or [],
        },
    )


def _make_groq_sdk_mock(responses: list[SimpleNamespace]) -> tuple[SimpleNamespace, list[list[dict]]]:
    recorded_messages: list[list[dict]] = []
    idx = 0

    def create(**kwargs):
        nonlocal idx
        recorded_messages.append(kwargs["messages"])
        resp = responses[idx]
        idx += 1
        return resp

    sdk = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return sdk, recorded_messages


def _msg_reply(content: str | None = None, tool_calls: list[SimpleNamespace] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=tool_calls or [])
            )
        ]
    )


def _tool_call(call_id: str, name: str, arguments: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


class AgentTests(unittest.IsolatedAsyncioTestCase):
    """Tests for schema conversion, allowlist validation, and bounded agent loop."""

    def _make_session(self) -> SimpleNamespace:
        tools = [
            _make_mcp_tool("search_repo_code", "Search code", required=["owner", "repo"]),
            _make_mcp_tool("read_repo_file", "Read a file", required=["owner", "repo"]),
        ]

        async def call_tool(name: str, args: dict):
            if name == "search_repo_code":
                return SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(text="dummy.py:4\nz = print('z', z)")],
                )
            if name == "read_repo_file":
                return SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(text="File: dummy.py\nz = print('z', z)")],
                )
            raise AssertionError(f"Unexpected tool call: {name}")

        return SimpleNamespace(
            list_tools=AsyncMock(return_value=SimpleNamespace(tools=tools)),
            call_tool=AsyncMock(side_effect=call_tool),
        )

    def test_mcp_tools_to_groq_schema(self) -> None:
        tools = [
            _make_mcp_tool("list_repo_files", "List files", required=["owner"]),
            SimpleNamespace(
                name="read_repo_file",
                description="Read file",
                input_schema={
                    "type": "object",
                    "properties": {"owner": {"type": "string"}},
                    "required": ["owner"],
                },
            ),
        ]
        converted = mcp_tools_to_groq_schema(tools)
        self.assertEqual(len(converted), 2)
        self.assertEqual(converted[0]["type"], "function")
        self.assertEqual(converted[0]["function"]["name"], "list_repo_files")
        self.assertEqual(converted[0]["function"]["parameters"]["required"], ["owner"])
        self.assertEqual(converted[1]["function"]["parameters"]["required"], ["owner"])

    async def test_no_tool_question_returns_direct_answer(self) -> None:
        session = self._make_session()
        sdk, _ = _make_groq_sdk_mock([_msg_reply("A Python list is mutable.")])
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        answer = await run_agent_turn(session, llm, "What is a Python list?")
        self.assertEqual(answer, "A Python list is mutable.")
        session.call_tool.assert_not_called()

    async def test_multi_tool_search_then_read_flow(self) -> None:
        session = self._make_session()
        sdk, recorded = _make_groq_sdk_mock(
            [
                _msg_reply(
                    None,
                    [
                        _tool_call(
                            "call_1",
                            "search_repo_code",
                            json.dumps({"owner": "Krishna19960", "repo": "test-buggy-repo"}),
                        )
                    ],
                ),
                _msg_reply(
                    None,
                    [
                        _tool_call(
                            "call_2",
                            "read_repo_file",
                            json.dumps({"owner": "Krishna19960", "repo": "test-buggy-repo"}),
                        )
                    ],
                ),
                _msg_reply("Bug found: z is used before assignment in dummy.py line 4."),
            ]
        )
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)
        agent = CodingAgent(session, llm, max_rounds=5)

        answer = await agent.ask("Find print and explain the bug.")
        self.assertIn("NameError" if "NameError" in answer else "dummy.py", answer)
        self.assertEqual(
            [item["name"] for item in agent.tool_history],
            ["search_repo_code", "read_repo_file"],
        )
        # Verify tool_call_id pairing in final request sent to LLM
        last_messages = recorded[-1]
        tool_messages = [m for m in last_messages if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_messages], ["call_1", "call_2"])

    async def test_unknown_tool_and_invalid_json_return_controlled_errors(self) -> None:
        session = self._make_session()
        sdk, recorded = _make_groq_sdk_mock(
            [
                _msg_reply(
                    None,
                    [
                        _tool_call("call_bad_name", "delete_everything", "{}"),
                        _tool_call("call_bad_json", "search_repo_code", "{not valid json"),
                    ],
                ),
                _msg_reply("Recovered after receiving controlled tool errors."),
            ]
        )
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        answer = await run_agent_turn(session, llm, "Inspect repo")
        self.assertEqual(answer, "Recovered after receiving controlled tool errors.")
        session.call_tool.assert_not_called()

        tool_msgs = [m for m in recorded[1] if m.get("role") == "tool"]
        self.assertIn("unknown or disallowed tool", tool_msgs[0]["content"])
        self.assertIn("malformed JSON arguments", tool_msgs[1]["content"])

    async def test_max_rounds_stops_loop_safely(self) -> None:
        session = self._make_session()
        looping_reply = _msg_reply(
            None,
            [
                _tool_call(
                    "call_loop",
                    "search_repo_code",
                    json.dumps({"owner": "Krishna19960", "repo": "test-buggy-repo"}),
                )
            ],
        )
        sdk, _ = _make_groq_sdk_mock([looping_reply, looping_reply])
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        answer = await run_agent_turn(session, llm, "Keep searching", max_rounds=2)
        self.assertIn("maximum of 2 tool-calling rounds", answer)
        self.assertEqual(session.call_tool.call_count, 2)


if __name__ == "__main__":
    unittest.main()
