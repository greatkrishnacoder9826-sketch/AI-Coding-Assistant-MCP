"""Bounded MCP <-> Groq tool-calling agent."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ai_coding_assistant_mcp.llm_client import GroqLLMClient, LLMConfigError

DEFAULT_MAX_ROUNDS = 6
DEFAULT_MAX_TURNS = 6
MAX_TOOL_RESULT_CHARS = 12_000
MAX_REPO_CONTEXT_CHARS = 2_500

DEFAULT_AGENT_SYSTEM_PROMPT = """You are an AI coding assistant connected to GitHub repository tools via MCP.
Rules:
1. Never pretend you inspected a file or searched code. Always use the provided tools to inspect GitHub repositories before answering repository questions.
2. Answer general programming questions directly without calling tools when no repository inspection is needed.
3. Base your final answer strictly on actual tool outputs and conversation history. Distinguish confirmed facts from inferences, and never claim persistent memory beyond the current session.
4. When diagnosing a bug, explain the root cause with evidence from the inspected file(s) and suggest a minimal fix without claiming to have executed code."""


class ConversationMemory:
    """Bounded, turn-based conversation history that preserves tool-call pairing."""

    def __init__(self, max_turns: int = DEFAULT_MAX_TURNS) -> None:
        if isinstance(max_turns, bool) or max_turns < 1:
            raise LLMConfigError("max_turns must be a positive integer.")
        self.max_turns = max_turns
        self._turns: list[list[dict[str, Any]]] = []

    @property
    def turn_count(self) -> int:
        return len(self._turns)

    def add_turn(self, turn_messages: Sequence[Mapping[str, Any]]) -> None:
        """Append one complete turn unit and drop the oldest whole turn if over budget."""
        if not turn_messages:
            return
        self._turns.append([dict(msg) for msg in turn_messages])
        while len(self._turns) > self.max_turns:
            self._turns.pop(0)

    def to_messages(self) -> list[dict[str, Any]]:
        """Flatten stored turns into a single ordered chat history list."""
        flattened: list[dict[str, Any]] = []
        for turn in self._turns:
            flattened.extend(dict(msg) for msg in turn)
        return flattened

    def clear(self) -> None:
        """Remove all stored conversation turns."""
        self._turns.clear()


def _get_tool_input_schema(tool: Any) -> dict[str, Any]:
    """Read input schema across MCP SDK v1 (inputSchema) and v2 (input_schema)."""
    schema = getattr(tool, "input_schema", None)
    if schema is None:
        schema = getattr(tool, "inputSchema", None)
    if isinstance(schema, dict):
        return schema
    return {"type": "object", "properties": {}}


def mcp_tools_to_groq_schema(mcp_tools: Sequence[Any]) -> list[dict[str, Any]]:
    """Convert discovered MCP tool definitions to Groq/OpenAI function-calling schema."""
    schemas: list[dict[str, Any]] = []
    for tool in mcp_tools:
        name = getattr(tool, "name", "")
        if not name:
            continue
        description = getattr(tool, "description", None) or ""
        input_schema = _get_tool_input_schema(tool)
        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": input_schema,
                },
            }
        )
    return schemas


def _parse_tool_arguments(
    raw_arguments: Any,
    tool_schema: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Parse and validate JSON arguments for a tool call."""
    if raw_arguments is None or (isinstance(raw_arguments, str) and not raw_arguments.strip()):
        parsed: Any = {}
    elif isinstance(raw_arguments, dict):
        parsed = raw_arguments
    elif isinstance(raw_arguments, str):
        try:
            parsed = json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            return None, f"Tool error: malformed JSON arguments ({exc.msg})."
    else:
        return None, "Tool error: tool arguments must be a JSON object."

    if not isinstance(parsed, dict):
        return None, "Tool error: tool arguments must decode to a JSON object."

    if isinstance(tool_schema, dict):
        required = tool_schema.get("required") or []
        missing = [field for field in required if field not in parsed]
        if missing:
            return None, f"Tool error: missing required argument(s): {', '.join(missing)}."

    return parsed, None


def _extract_mcp_tool_output(result: Any, *, max_chars: int = MAX_TOOL_RESULT_CHARS) -> str:
    """Extract and bound text output from an MCP CallToolResult."""
    content = getattr(result, "content", None)
    if content:
        parts = [getattr(item, "text", str(item)) for item in content]
        text = "\n".join(parts)
    else:
        text = str(result)

    if getattr(result, "isError", False) and not text.lower().startswith("error"):
        text = f"Tool error: {text}"

    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + f"\n\n... [truncated to {max_chars} characters]"
    return text


async def _execute_tool_call(
    session: Any,
    allowed_tools: dict[str, Any],
    tool_call: dict[str, Any],
) -> tuple[str, dict[str, Any], str]:
    """Validate and execute a single MCP tool call without raising on bad model output."""
    function_info = tool_call.get("function") or {}
    tool_name = str(function_info.get("name") or "")
    raw_arguments = function_info.get("arguments", "{}")

    if tool_name not in allowed_tools:
        available = ", ".join(sorted(allowed_tools)) or "none"
        return (
            tool_name,
            {"raw_arguments": raw_arguments},
            f"Tool error: unknown or disallowed tool {tool_name!r}. Available tools: {available}.",
        )

    tool_def = allowed_tools[tool_name]
    input_schema = _get_tool_input_schema(tool_def)
    parsed_args, validation_error = _parse_tool_arguments(raw_arguments, input_schema)
    if validation_error is not None or parsed_args is None:
        return (
            tool_name,
            {"raw_arguments": raw_arguments},
            validation_error or "Tool error: invalid arguments.",
        )

    try:
        mcp_result = await session.call_tool(tool_name, parsed_args)
    except Exception as exc:
        return tool_name, parsed_args, f"Tool execution error: {exc}"

    return tool_name, parsed_args, _extract_mcp_tool_output(mcp_result)


async def _run_agent_turn_internal(
    session: Any,
    llm_client: GroqLLMClient,
    question: str,
    *,
    history: Sequence[Mapping[str, Any]] | None = None,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    system_prompt: str = DEFAULT_AGENT_SYSTEM_PROMPT,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    on_tool_call: Callable[[str, dict[str, Any], str], None] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Run one bounded turn and return ``(final_answer, turn_messages)``."""
    cleaned_question = question.strip()
    if not cleaned_question:
        raise LLMConfigError("question must not be empty.")
    if isinstance(max_rounds, bool) or max_rounds < 1:
        raise LLMConfigError("max_rounds must be a positive integer.")

    tools_response = await session.list_tools()
    mcp_tools = getattr(tools_response, "tools", None) or []
    allowed_tools = {tool.name: tool for tool in mcp_tools if getattr(tool, "name", "")}
    groq_tools = mcp_tools_to_groq_schema(mcp_tools)

    history_messages = [dict(msg) for msg in history] if history else []
    turn_messages: list[dict[str, Any]] = [
        {"role": "user", "content": cleaned_question},
    ]

    for _ in range(max_rounds):
        messages = [{"role": "system", "content": system_prompt}, *history_messages, *turn_messages]
        assistant_reply = await asyncio.to_thread(
            llm_client.chat_with_tools,
            messages,
            tools=groq_tools or None,
            tool_choice="auto",
            temperature=temperature,
            max_tokens=max_tokens,
        )

        tool_calls = assistant_reply.get("tool_calls") or []
        if not tool_calls:
            final_text = str(assistant_reply.get("content") or "")
            turn_messages.append({"role": "assistant", "content": final_text})
            return final_text, turn_messages

        turn_messages.append(
            {
                "role": "assistant",
                "content": assistant_reply.get("content") or "",
                "tool_calls": tool_calls,
            }
        )

        for call in tool_calls:
            tool_name, parsed_args, result_text = await _execute_tool_call(
                session,
                allowed_tools,
                call,
            )
            if on_tool_call is not None:
                on_tool_call(tool_name, parsed_args, result_text)

            turn_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(call.get("id") or ""),
                    "content": result_text,
                }
            )

    fallback = (
        f"Stopped after reaching the maximum of {max_rounds} tool-calling rounds "
        "without a final answer. Please narrow down your request."
    )
    turn_messages.append({"role": "assistant", "content": fallback})
    return fallback, turn_messages


async def run_agent_turn(
    session: Any,
    llm_client: GroqLLMClient,
    question: str,
    *,
    history: Sequence[Mapping[str, Any]] | None = None,
    max_rounds: int = DEFAULT_MAX_ROUNDS,
    system_prompt: str = DEFAULT_AGENT_SYSTEM_PROMPT,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    on_tool_call: Callable[[str, dict[str, Any], str], None] | None = None,
) -> str:
    """Run one bounded tool-calling turn bridging an MCP session and GroqLLMClient."""
    answer, _ = await _run_agent_turn_internal(
        session,
        llm_client,
        question,
        history=history,
        max_rounds=max_rounds,
        system_prompt=system_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        on_tool_call=on_tool_call,
    )
    return answer


def _extract_resource_text(resource_result: Any) -> str:
    contents = getattr(resource_result, "contents", None)
    if contents:
        parts = [getattr(item, "text", str(item)) for item in contents]
        return "\n".join(parts).strip()
    return str(resource_result).strip()


def _extract_prompt_text(prompt_result: Any) -> str:
    messages = getattr(prompt_result, "messages", None) or []
    parts: list[str] = []
    for msg in messages:
        content = getattr(msg, "content", None)
        text = getattr(content, "text", None) if content is not None else None
        parts.append(text if isinstance(text, str) else str(content))
    return "\n\n".join(part for part in parts if part).strip()


class CodingAgent:
    """Stateful MCP coding assistant with bounded turn memory and repo overview context."""

    def __init__(
        self,
        session: Any,
        llm_client: GroqLLMClient,
        *,
        max_rounds: int = DEFAULT_MAX_ROUNDS,
        max_turns: int = DEFAULT_MAX_TURNS,
        system_prompt: str = DEFAULT_AGENT_SYSTEM_PROMPT,
    ) -> None:
        self.session = session
        self.llm_client = llm_client
        self.max_rounds = max_rounds
        self.system_prompt = system_prompt
        self.memory = ConversationMemory(max_turns=max_turns)
        self.repo_context: str | None = None
        self.active_repo: tuple[str, str] | None = None
        self.tool_history: list[dict[str, Any]] = []

    def clear_history(self) -> None:
        """Reset conversation turns for the current session."""
        self.memory.clear()
        self.tool_history = []

    async def load_repo_context(self, owner: str, repo: str) -> str:
        """Load or refresh the compact repository overview resource from MCP."""
        uri = f"repo://{owner.strip()}/{repo.strip()}/overview"
        resource_result = await self.session.read_resource(uri)
        overview = _extract_resource_text(resource_result)
        if len(overview) > MAX_REPO_CONTEXT_CHARS:
            overview = overview[:MAX_REPO_CONTEXT_CHARS].rstrip() + "\n... [truncated]"
        self.repo_context = overview
        self.active_repo = (owner.strip(), repo.strip())
        return overview

    def _build_system_prompt(self) -> str:
        if not self.repo_context:
            return self.system_prompt
        return (
            f"{self.system_prompt}\n\n"
            "Active Repository Context (cached overview resource; verify live files via tools if needed):\n"
            f"{self.repo_context}"
        )

    async def ask(
        self,
        question: str,
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> str:
        """Ask the agent a question with bounded session memory and return its answer."""
        self.tool_history = []

        def record(name: str, args: dict[str, Any], result: str) -> None:
            self.tool_history.append(
                {
                    "name": name,
                    "arguments": args,
                    "result": result,
                }
            )

        answer, turn_messages = await _run_agent_turn_internal(
            self.session,
            self.llm_client,
            question,
            history=self.memory.to_messages(),
            max_rounds=self.max_rounds,
            system_prompt=self._build_system_prompt(),
            temperature=temperature,
            max_tokens=max_tokens,
            on_tool_call=record,
        )
        self.memory.add_turn(turn_messages)
        return answer

    async def ask_with_prompt(
        self,
        prompt_name: str,
        arguments: dict[str, str] | None = None,
        *,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> str:
        """Render an explicit MCP prompt and run a turn with it (never injected automatically)."""
        prompt_result = await self.session.get_prompt(prompt_name, arguments or {})
        rendered = _extract_prompt_text(prompt_result)
        if not rendered:
            raise LLMConfigError(f"MCP prompt {prompt_name!r} returned empty content.")
        return await self.ask(rendered, temperature=temperature, max_tokens=max_tokens)
