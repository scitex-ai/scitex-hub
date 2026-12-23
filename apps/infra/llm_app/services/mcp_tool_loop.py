"""The LLM + MCP tool loop, non-streaming."""

from __future__ import annotations

import logging
from typing import Any

from apps.infra.llm_app.assistant.chat_only import offered_names, refusal
from apps.infra.llm_app.assistant.reply_end import (
    CUT_CALL_ERROR,
    cut_off,
    log_cut_off,
    whole_arguments,
    without_cut_arguments,
)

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
        prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd; and
        cut_off when the reply ended at the output limit.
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

    def _usage(cut: bool) -> dict[str, Any]:
        return {
            "prompt_tokens": accumulated_prompt_tokens,
            "completion_tokens": accumulated_completion_tokens,
            "total_tokens": accumulated_prompt_tokens + accumulated_completion_tokens,
            "estimated_cost_usd": accumulated_cost,
            **({"cut_off": True} if cut else {}),
        }

    def _ended_at_limit(choice) -> bool:
        if not cut_off(getattr(choice, "finish_reason", None)):
            return False
        log_cut_off(
            litellm_model,
            max_tokens,
            visible=bool((choice.message.content or "").strip()),
            tool_call=bool(getattr(choice.message, "tool_calls", None)),
        )
        return True

    cut_in_a_call = False  # the model may write a cut-off call once more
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
        cut = _ended_at_limit(choice)

        # If no tool calls, we have the final text reply
        if not getattr(assistant_msg, "tool_calls", None):
            return assistant_msg.content or "", tools_used, _usage(cut)

        # Append assistant message with tool_calls to conversation
        said = assistant_msg.model_dump()
        said["tool_calls"] = without_cut_arguments(said["tool_calls"], cut=cut)
        messages.append(said)

        # Execute each tool call
        incomplete = False
        for tc in assistant_msg.tool_calls:
            tool_name = tc.function.name
            refused = refusal(tool_name, offered)
            if refused is not None:
                logger.warning("Refused a tool call not offered: %s", tool_name)
                messages.append(build_tool_result_message(tc, refused))
                continue
            args = whole_arguments(tc.function.arguments, cut=cut)
            if args is None:  # never run with a part of its arguments
                incomplete = True
                messages.append(build_tool_result_message(tc, CUT_CALL_ERROR))
                continue

            tools_used.append(tool_name)
            logger.info("MCP tool call: %s(%s)", tool_name, list(args.keys()))

            try:
                result_text = await execute_tool_call(tool_name, args, project_tools)
            except Exception as exc:
                logger.error("MCP tool %s failed: %s", tool_name, exc)
                result_text = f"Error executing {tool_name}: {exc}"

            messages.append(build_tool_result_message(tc, result_text))

        if cut and incomplete:
            if cut_in_a_call:
                return "", tools_used, _usage(cut)
            cut_in_a_call = True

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
    choice = response.choices[0]
    cut = _ended_at_limit(choice)
    return choice.message.content or "", tools_used, _usage(cut)


# EOF
