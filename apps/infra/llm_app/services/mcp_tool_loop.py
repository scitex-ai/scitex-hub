"""The LLM + MCP tool loop, non-streaming."""

from __future__ import annotations

import json
import logging
from typing import Any

from apps.infra.llm_app.assistant.chat_only import offered_names, refusal

from .mcp_tools import MAX_TOOL_ROUNDS, build_tool_result_message, execute_tool_call

logger = logging.getLogger(__name__)


async def run_tool_loop(
    *,
    litellm_model: str,
    api_key: str | None,
    api_base: str | None = None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    max_tokens: int = 8_192,
    temperature: float = 0.3,
    project_tools=None,
) -> tuple[str, list[str], dict[str, Any]]:
    """
    Run the LLM + tool-call loop until a text response is produced.

    Returns:
        (final_text, tools_used, usage): The assistant reply, list of tool names
        called, and accumulated token/cost usage dict with keys:
        prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd.
    """
    from apps.infra.llm_app.litellm_import import import_litellm

    litellm = import_litellm()

    tools_used: list[str] = []
    accumulated_prompt_tokens = 0
    accumulated_completion_tokens = 0
    accumulated_cost = 0.0

    def _accumulate_usage(resp) -> None:
        nonlocal \
            accumulated_prompt_tokens, \
            accumulated_completion_tokens, \
            accumulated_cost
        if resp.usage:
            accumulated_prompt_tokens += getattr(resp.usage, "prompt_tokens", 0) or 0
            accumulated_completion_tokens += (
                getattr(resp.usage, "completion_tokens", 0) or 0
            )
        try:
            accumulated_cost += litellm.completion_cost(completion_response=resp)
        except Exception:
            pass

    offered = offered_names(tools)
    for _round in range(MAX_TOOL_ROUNDS):
        response = await litellm.acompletion(
            model=litellm_model,
            messages=messages,
            tools=tools or None,
            api_key=api_key,
            api_base=api_base,
            num_retries=0,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        _accumulate_usage(response)
        choice = response.choices[0]
        assistant_msg = choice.message

        # If no tool calls, we have the final text reply
        if not getattr(assistant_msg, "tool_calls", None):
            usage = {
                "prompt_tokens": accumulated_prompt_tokens,
                "completion_tokens": accumulated_completion_tokens,
                "total_tokens": accumulated_prompt_tokens
                + accumulated_completion_tokens,
                "estimated_cost_usd": accumulated_cost,
            }
            return assistant_msg.content or "", tools_used, usage

        # Append assistant message with tool_calls to conversation
        messages.append(assistant_msg.model_dump())

        # Execute each tool call
        for tc in assistant_msg.tool_calls:
            tool_name = tc.function.name
            refused = refusal(tool_name, offered)
            if refused is not None:
                logger.warning("Refused a tool call not offered: %s", tool_name)
                messages.append(build_tool_result_message(tc, refused))
                continue
            try:
                args = json.loads(tc.function.arguments)
            except (json.JSONDecodeError, TypeError):
                args = {}

            tools_used.append(tool_name)
            logger.info("MCP tool call: %s(%s)", tool_name, list(args.keys()))

            try:
                result_text = await execute_tool_call(tool_name, args, project_tools)
            except Exception as exc:
                logger.error("MCP tool %s failed: %s", tool_name, exc)
                result_text = f"Error executing {tool_name}: {exc}"

            messages.append(build_tool_result_message(tc, result_text))

    # Safety: hit max rounds, ask LLM for final answer without tools
    response = await litellm.acompletion(
        model=litellm_model,
        messages=messages,
        api_key=api_key,
        api_base=api_base,
        num_retries=0,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    _accumulate_usage(response)
    usage = {
        "prompt_tokens": accumulated_prompt_tokens,
        "completion_tokens": accumulated_completion_tokens,
        "total_tokens": accumulated_prompt_tokens + accumulated_completion_tokens,
        "estimated_cost_usd": accumulated_cost,
    }
    return response.choices[0].message.content or "", tools_used, usage


# EOF
