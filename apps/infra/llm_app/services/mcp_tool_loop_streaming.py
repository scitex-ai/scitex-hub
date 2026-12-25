"""The LLM + MCP tool loop, streamed as SSE-ready events."""

from __future__ import annotations

import json
import logging
from typing import Any

from apps.infra.llm_app.assistant.call_arguments import (
    parameters_of,
    read_call,
    sendable,
)
from apps.infra.llm_app.assistant.chat_only import offered_names, refusal
from apps.infra.llm_app.assistant.reply_end import (
    cut_call_line,
    cut_off,
    log_cut_off,
)

from .mcp_tools import MAX_TOOL_ROUNDS, execute_tool_call

logger = logging.getLogger(__name__)


async def run_tool_loop_streaming(
    *,
    litellm_model: str,
    api_key: str | None,
    api_base: str | None = None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    max_tokens: int = 8_192,
    temperature: float = 0.3,
    project_tools=None,
    project_root: str | None = None,
):
    """
    Streaming version of run_tool_loop.

    Yields dicts:
      {"type": "chunk",      "text": "..."}
      {"type": "tool_start", "name": "tool_name"}
      {"type": "tool_end",   "name": "tool_name"}
      {"type": "done",       "tools_used": [...], "usage": {...}}

    The "done" event's "usage" key contains:
      prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd
    accumulated across all rounds. A reply that ended at the output limit adds
    "cut_off": {"visible": bool} to it.
    """
    from apps.infra.llm_app.litellm_import import import_litellm

    litellm = import_litellm()

    tools_used: list[str] = []
    accumulated_prompt_tokens = 0
    accumulated_completion_tokens = 0
    accumulated_cost = 0.0

    def _done(cut: bool, text: str = "") -> dict[str, Any]:
        usage = {
            "prompt_tokens": accumulated_prompt_tokens,
            "completion_tokens": accumulated_completion_tokens,
            "total_tokens": accumulated_prompt_tokens + accumulated_completion_tokens,
            "estimated_cost_usd": accumulated_cost,
        }
        done = {"type": "done", "tools_used": tools_used, "usage": usage}
        return {**done, "cut_off": {"visible": bool(text.strip())}} if cut else done

    def _ended_at_limit(reason, text: str, *, tool_call: bool) -> bool:
        if not cut_off(reason):
            return False
        visible = bool(text.strip())
        log_cut_off(litellm_model, max_tokens, visible=visible, tool_call=tool_call)
        return True

    cut_in_a_call = False  # the model may write a cut-off call once more
    offered, schemas = offered_names(tools), parameters_of(tools)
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
            stream=True,
            stream_options={"include_usage": True},
        )

        accumulated_content, reason = "", None
        # {index: {"id": ..., "function": {"name": ..., "arguments": ...}}}
        accumulated_tool_calls: dict[int, dict[str, Any]] = {}

        async for chunk in response:
            # Capture usage from the final chunk (sent when stream_options include_usage=True)
            if getattr(chunk, "usage", None):
                accumulated_prompt_tokens += (
                    getattr(chunk.usage, "prompt_tokens", 0) or 0
                )
                accumulated_completion_tokens += (
                    getattr(chunk.usage, "completion_tokens", 0) or 0
                )
                try:
                    accumulated_cost += litellm.completion_cost(
                        completion_response=chunk
                    )
                except Exception:
                    pass

            if not chunk.choices:
                continue

            choice = chunk.choices[0]
            delta = choice.delta
            reason = getattr(choice, "finish_reason", None) or reason

            if getattr(delta, "content", None):
                accumulated_content += delta.content
                yield {"type": "chunk", "text": delta.content}

            if getattr(delta, "tool_calls", None):
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in accumulated_tool_calls:
                        accumulated_tool_calls[idx] = {
                            "id": "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        }
                    if tc.id:
                        accumulated_tool_calls[idx]["id"] = tc.id
                    if tc.function and tc.function.name:
                        accumulated_tool_calls[idx]["function"]["name"] = (
                            tc.function.name
                        )
                    if tc.function and tc.function.arguments:
                        accumulated_tool_calls[idx]["function"]["arguments"] += (
                            tc.function.arguments
                        )

        cut = _ended_at_limit(
            reason, accumulated_content, tool_call=bool(accumulated_tool_calls)
        )
        if not accumulated_tool_calls:
            yield _done(cut, accumulated_content)
            return

        # Append assistant message with accumulated tool_calls
        messages.append(
            {
                "role": "assistant",
                "content": accumulated_content or None,
                "tool_calls": sendable(list(accumulated_tool_calls.values())),
            }
        )

        # Execute each tool call
        for idx in sorted(accumulated_tool_calls):
            tc = accumulated_tool_calls[idx]
            tool_name = tc["function"]["name"]
            # Before tool_start: the browser acts on browser-native tools then.
            refused = refusal(tool_name, offered)
            if refused is not None:
                logger.warning("Refused a tool call not offered: %s", tool_name)
                messages.append(
                    {"role": "tool", "tool_call_id": tc["id"], "content": refused}
                )
                continue
            args, fault = read_call(tc, schemas.get(tool_name), cut=cut)
            if fault:
                # Never run with a part of its arguments, here or in the browser.
                logger.warning("MCP tool %s not run: incomplete arguments", tool_name)
                messages.append(
                    {"role": "tool", "tool_call_id": tc["id"], "content": fault}
                )
                yield {"type": "tool_start", "name": tool_name}
                end = {"type": "tool_end", "name": tool_name, "status": "failed"}
                if cut:
                    end |= {"status": "refused", "note": cut_call_line()}
                yield end
                continue
            tools_used.append(tool_name)
            raw_args = tc["function"]["arguments"] or "{}"

            # Include args so browser can intercept browser-native tools (e.g. audio_speak)
            yield {"type": "tool_start", "name": tool_name, "args": raw_args}

            # Browser-native tools: server skips MCP execution, browser handles them.
            # audio_speak: browser plays audio via /llm/api/tts/
            # ui_action: browser drives DOM (navigate, highlight, fill, click, scroll)
            if tool_name in ("audio_speak", "ui_action"):
                yield {"type": "tool_end", "name": tool_name}
                content = (
                    "Speaking... (audio delivered to browser)"
                    if tool_name == "audio_speak"
                    else (
                        "Sent to the user's page. A click or a fill is done only "
                        "if the user agrees there; do not say that it was done."
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": content,
                    }
                )
                continue

            try:
                result_text = await execute_tool_call(tool_name, args, project_tools)
            except Exception as exc:
                logger.error("MCP tool %s failed: %s", tool_name, exc)
                result_text = f"Error executing {tool_name}: {exc}"

            yield {"type": "tool_end", "name": tool_name}

            # Emit file operation events for visual feedback
            try:
                result_data = json.loads(result_text)
                if isinstance(result_data, dict):
                    file_ops = []
                    # project_write_file: created/modified
                    if tool_name == "project_write_file" and result_data.get("success"):
                        file_ops.append(
                            {"path": result_data.get("path", ""), "op": "created"}
                        )
                    # exec tools: new_files, moved_files, deleted_files
                    for f in result_data.get("new_files", []):
                        file_ops.append({"path": f, "op": "created"})
                    for f in result_data.get("moved_files", []):
                        file_ops.append({"path": f, "op": "moved"})
                    for f in result_data.get("deleted_files", []):
                        file_ops.append({"path": f, "op": "deleted"})
                    if file_ops:
                        yield {"type": "file_ops", "ops": file_ops, "tool": tool_name}
            except (json.JSONDecodeError, TypeError):
                pass

            # Emit media references for frontend rendering
            if project_root:
                from apps.infra.llm_app.services.media_detect import (
                    extract_media_from_json,
                    extract_media_refs,
                )

                media = extract_media_refs(result_text, project_root)
                if not media:
                    media = extract_media_from_json(result_text, project_root)
                if media:
                    logger.info("Media detected from %s: %s", tool_name, media)
                    yield {"type": "tool_result", "name": tool_name, "media": media}

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": result_text,
                }
            )

        if cut:
            if cut_in_a_call:
                yield _done(cut)
                return
            cut_in_a_call = True

    # Safety: hit max rounds, get final answer without tools
    accumulated_content, reason = "", None
    response = await litellm.acompletion(
        model=litellm_model,
        messages=messages,
        api_key=api_key,
        api_base=api_base,
        num_retries=0,
        max_tokens=max_tokens,
        temperature=temperature,
        stream=True,
        stream_options={"include_usage": True},
    )
    async for chunk in response:
        # Capture usage from the final chunk
        if getattr(chunk, "usage", None):
            accumulated_prompt_tokens += getattr(chunk.usage, "prompt_tokens", 0) or 0
            accumulated_completion_tokens += (
                getattr(chunk.usage, "completion_tokens", 0) or 0
            )
            try:
                accumulated_cost += litellm.completion_cost(completion_response=chunk)
            except Exception:
                pass

        if not chunk.choices:
            continue

        delta = chunk.choices[0].delta
        reason = getattr(chunk.choices[0], "finish_reason", None) or reason
        if getattr(delta, "content", None):
            accumulated_content += delta.content
            yield {"type": "chunk", "text": delta.content}

    cut = _ended_at_limit(reason, accumulated_content, tool_call=False)
    yield _done(cut, accumulated_content)


# EOF
