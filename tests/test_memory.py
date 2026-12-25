"""Unit tests for bounded ConversationMemory, repo context, and multi-turn CodingAgent."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from ai_coding_assistant_mcp.agent import CodingAgent, ConversationMemory
from ai_coding_assistant_mcp.llm_client import GroqLLMClient


def _make_mcp_tool(name: str, description: str) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        description=description,
        input_schema={
            "type": "object",
            "properties": {"owner": {"type": "string"}, "repo": {"type": "string"}},
            "required": ["owner", "repo"],
        },
    )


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


class ConversationMemoryTests(unittest.TestCase):
    """Tests for turn-based bounded history without breaking tool-call pairing."""

    def test_oldest_complete_turn_dropped_without_orphaned_tool_messages(self) -> None:
        memory = ConversationMemory(max_turns=2)

        turn1 = [
            {"role": "user", "content": "Find print"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "search_repo_code", "arguments": "{}"}}],
            },
            {"role": "tool", "tool_call_id": "c1", "content": "dummy.py:4"},
            {"role": "assistant", "content": "Found in dummy.py"},
        ]
        turn2 = [
            {"role": "user", "content": "Explain it"},
            {"role": "assistant", "content": "It has a NameError."},
        ]
        turn3 = [
            {"role": "user", "content": "Suggest a fix"},
            {"role": "assistant", "content": "Define z = x + y."},
        ]

        memory.add_turn(turn1)
        memory.add_turn(turn2)
        self.assertEqual(memory.turn_count, 2)

        memory.add_turn(turn3)
        self.assertEqual(memory.turn_count, 2)
        msgs = memory.to_messages()
        self.assertEqual([m["content"] for m in msgs if m["role"] == "user"], ["Explain it", "Suggest a fix"])
        self.assertFalse(any(m.get("role") == "tool" for m in msgs))

    def test_clear_empties_turns(self) -> None:
        memory = ConversationMemory(max_turns=3)
        memory.add_turn([{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}])
        self.assertEqual(memory.turn_count, 1)
        memory.clear()
        self.assertEqual(memory.turn_count, 0)
        self.assertEqual(memory.to_messages(), [])


class MultiTurnAgentTests(unittest.IsolatedAsyncioTestCase):
    """Tests for CodingAgent multi-turn context, clear_history, load_repo_context, and prompts."""

    async def test_follow_up_receives_turn_1_history_and_clear_resets_it(self) -> None:
        recorded_messages: list[list[dict]] = []
        replies = [
            _msg_reply(
                None,
                [
                    _tool_call(
                        "call_1",
                        "search_repo_code",
                        json.dumps({"owner": "octocat", "repo": "demo"}),
                    )
                ],
            ),
            _msg_reply("`print` is used in `dummy.py` on line 4."),
            _msg_reply("In `dummy.py`, `z` is referenced before assignment."),
            _msg_reply("I do not have prior file context in this cleared session."),
        ]

        def create(**kwargs):
            recorded_messages.append(kwargs["messages"])
            return replies.pop(0)

        sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        overview_calls = 0

        async def read_resource(uri: str):
            nonlocal overview_calls
            overview_calls += 1
            return SimpleNamespace(
                contents=[SimpleNamespace(text=f"# octocat/demo\n- Refresh count: {overview_calls}")]
            )

        session = SimpleNamespace(
            list_tools=AsyncMock(
                return_value=SimpleNamespace(
                    tools=[_make_mcp_tool("search_repo_code", "Search code")]
                )
            ),
            call_tool=AsyncMock(
                return_value=SimpleNamespace(
                    isError=False,
                    content=[SimpleNamespace(text="dummy.py:4\nz = print('z', z)")],
                )
            ),
            read_resource=AsyncMock(side_effect=read_resource),
            get_prompt=AsyncMock(
                return_value=SimpleNamespace(
                    messages=[SimpleNamespace(content=SimpleNamespace(text="Review dummy.py carefully."))]
                )
            ),
        )

        agent = CodingAgent(session, llm, max_turns=4)
        loaded = await agent.load_repo_context("octocat", "demo")
        self.assertIn("Refresh count: 1", loaded)

        ans1 = await agent.ask("Find where print is used.")
        self.assertIn("dummy.py", ans1)
        self.assertEqual(agent.memory.turn_count, 1)

        ans2 = await agent.ask("Explain the bug in that file.")
        self.assertIn("dummy.py", ans2)
        self.assertEqual(agent.memory.turn_count, 2)

        # Turn 2 must receive Turn 1's user, assistant(tool_calls), tool, and assistant messages
        turn2_roles = [m["role"] for m in recorded_messages[-1]]
        self.assertEqual(turn2_roles, ["system", "user", "assistant", "tool", "assistant", "user"])
        self.assertIn("Active Repository Context", recorded_messages[-1][0]["content"])

        # Refresh repo overview and clear history
        refreshed = await agent.load_repo_context("octocat", "demo")
        self.assertIn("Refresh count: 2", refreshed)

        agent.clear_history()
        self.assertEqual(agent.memory.turn_count, 0)

        await agent.ask("Fresh question")
        turn3_roles = [m["role"] for m in recorded_messages[-1]]
        self.assertEqual(turn3_roles, ["system", "user"])
        self.assertIn("Refresh count: 2", recorded_messages[-1][0]["content"])

    async def test_ask_with_prompt_uses_explicit_mcp_prompt(self) -> None:
        recorded_messages: list[list[dict]] = []

        def create(**kwargs):
            recorded_messages.append(kwargs["messages"])
            return _msg_reply("Reviewed dummy.py.")

        sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        llm = GroqLLMClient(api_key="gsk_test", load_env=False, client=sdk)

        session = SimpleNamespace(
            list_tools=AsyncMock(return_value=SimpleNamespace(tools=[])),
            call_tool=AsyncMock(),
            get_prompt=AsyncMock(
                return_value=SimpleNamespace(
                    messages=[
                        SimpleNamespace(
                            content=SimpleNamespace(text="Perform a code review of dummy.py.")
                        )
                    ]
                )
            ),
        )

        agent = CodingAgent(session, llm)
        ans = await agent.ask_with_prompt(
            "code_review_prompt",
            {"owner": "octocat", "repo": "demo", "path": "dummy.py"},
        )
        self.assertEqual(ans, "Reviewed dummy.py.")
        session.get_prompt.assert_awaited_once_with(
            "code_review_prompt",
            {"owner": "octocat", "repo": "demo", "path": "dummy.py"},
        )
        self.assertIn("Perform a code review of dummy.py.", recorded_messages[0][1]["content"])


if __name__ == "__main__":
    unittest.main()
