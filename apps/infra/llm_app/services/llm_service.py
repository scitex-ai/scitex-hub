import time
from typing import Any, Dict, Optional

from django.utils import timezone

from apps.infra.integrations_app.models import IntegrationConnection
from apps.infra.llm_app.assistant.direct_reply import DirectReply, corrected
from apps.infra.llm_app.assistant.reply_end import cut_off, cut_off_event
from apps.infra.llm_app.funded_chat.errors import (
    classify_provider_exception,
    provider_error_payload,
)
from apps.infra.llm_app.models import LLMUsageLog


def _sanitized_error_reference(exc: BaseException) -> str:
    classified = classify_provider_exception(exc)
    return f"{classified.category}:{classified.support_id}"


class LLMProviderError(Exception):
    """Base exception for LLM provider errors"""

    pass


class RateLimitError(LLMProviderError):
    """Rate limit exceeded"""

    pass


class UserLLMService:
    """Service for managing user LLM connections and requests"""

    def __init__(self, user, preferred_provider: Optional[str] = None):
        """
        Initialize LLM service for a user.

        Args:
            user: Django User instance
            preferred_provider: Optional provider name (anthropic, openai, local_llm)
        """
        self.user = user
        self.preferred_provider = preferred_provider
        self.connection = None
        self.llm_connection = None

        self._find_active_connection()

    def _find_active_connection(self):
        """Find the active LLM connection for the user."""
        from apps.infra.llm_app.utils import ALL_LLM_SERVICE_IDS

        query = IntegrationConnection.objects.filter(
            user=self.user,
            service__in=list(ALL_LLM_SERVICE_IDS),
            status="active",
        ).select_related("llm_connection")

        if self.preferred_provider:
            query = query.filter(service=self.preferred_provider)

        try:
            self.connection = query.first()
            if self.connection and hasattr(self.connection, "llm_connection"):
                self.llm_connection = self.connection.llm_connection
        except IntegrationConnection.DoesNotExist:
            pass

    def check_rate_limits(self) -> tuple[bool, Optional[str]]:
        """
        Check if the user has exceeded rate limits.

        Returns:
            (allowed, error_message): Tuple of boolean and optional error message
        """
        if not self.llm_connection:
            return False, "No active LLM connection found"

        return self.llm_connection.check_rate_limits()

    def complete(
        self,
        prompt: str,
        app_name: str,
        feature: str,
        model: Optional[str] = None,
        max_tokens: int = 1000,
        temperature: float = 0.7,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Generate a completion using the connected LLM provider.

        Args:
            prompt: The prompt text
            app_name: Which SciTeX app is using this (writer, scholar, console)
            feature: Feature name (improve_clarity, summarize, etc.)
            model: Optional model override
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            **kwargs: Additional provider-specific parameters

        Returns:
            Dict containing response text, tokens used, and cost estimate
        """
        if not self.connection:
            raise LLMProviderError("No active LLM connection found for this user")

        # Check rate limits
        allowed, error_msg = self.check_rate_limits()
        if not allowed:
            raise RateLimitError(error_msg)

        # Use default model if not specified
        model_to_use = model or self.llm_connection.default_model
        if not model_to_use:
            raise LLMProviderError("No model specified and no default model configured")

        # Start timing
        start_time = time.time()

        try:
            from apps.infra.llm_app.litellm_import import import_litellm

            litellm = import_litellm()

            # Get API key
            from apps.infra.llm_app.utils import LLM_PROVIDERS

            api_key = self.connection.get_api_key()
            needs_key = LLM_PROVIDERS.get(self.connection.service, {}).get(
                "needs_key", True
            )
            if not api_key and needs_key:
                raise LLMProviderError("No API key configured for this connection")

            from apps.infra.llm_app.utils import litellm_model_string

            litellm_model = litellm_model_string(self.connection.service, model_to_use)

            result = litellm.completion(
                model=litellm_model,
                messages=[{"role": "user", "content": prompt}],
                api_key=api_key,
                max_tokens=max_tokens,
                temperature=temperature,
                **kwargs,
            )

            # Cost from litellm (uses up-to-date provider pricing)
            try:
                estimated_cost = litellm.completion_cost(completion_response=result)
            except Exception:
                estimated_cost = 0.0

            response = {
                "text": result.choices[0].message.content,
                "cut_off": cut_off(result.choices[0].finish_reason),
                "usage": {
                    "prompt_tokens": result.usage.prompt_tokens,
                    "completion_tokens": result.usage.completion_tokens,
                },
                "estimated_cost": estimated_cost,
            }

        except Exception as e:
            # Log failed request
            response_time_ms = int((time.time() - start_time) * 1000)
            self._log_usage(
                app_name=app_name,
                feature=feature,
                model_used=model_to_use,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                response_time_ms=response_time_ms,
                estimated_cost_usd=0,
                success=False,
                error_message=_sanitized_error_reference(e),
            )
            raise

        # Calculate response time
        response_time_ms = int((time.time() - start_time) * 1000)

        # Extract token counts from response
        prompt_tokens = response.get("usage", {}).get("prompt_tokens", 0)
        completion_tokens = response.get("usage", {}).get("completion_tokens", 0)
        total_tokens = prompt_tokens + completion_tokens

        estimated_cost = response.get("estimated_cost", 0.0)

        # Log successful request
        self._log_usage(
            app_name=app_name,
            feature=feature,
            model_used=model_to_use,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            response_time_ms=response_time_ms,
            estimated_cost_usd=estimated_cost,
            success=True,
        )

        # Update connection stats
        self.llm_connection.total_tokens_used += total_tokens
        self.llm_connection.total_requests += 1
        self.llm_connection.estimated_cost_usd += estimated_cost
        self.llm_connection.last_request_at = timezone.now()
        self.llm_connection.save()

        return {
            "text": response.get("text", ""),
            "cut_off": response["cut_off"],  # ended at max_tokens: not whole
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": float(estimated_cost),
            "response_time_ms": response_time_ms,
        }

    def _log_usage(
        self,
        app_name: str,
        feature: str,
        model_used: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        response_time_ms: int,
        estimated_cost_usd: float,
        success: bool,
        error_message: str = "",
    ):
        """Log API usage to the database"""
        LLMUsageLog.objects.create(
            connection=self.connection,
            app_name=app_name,
            feature=feature,
            model_used=model_used,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            response_time_ms=response_time_ms,
            estimated_cost_usd=estimated_cost_usd,
            success=success,
            error_message=error_message,
        )

    async def complete_with_tools(
        self,
        messages: list,
        app_name: str,
        feature: str,
        model: Optional[str] = None,
        max_tokens: int = 8192,
        temperature: float = 0.3,
        request=None,
        *,
        api_base: str | None = None,
    ) -> Dict[str, Any]:
        """
        Generate a completion with MCP tool access (async).

        Loads tools from the scitex MCP server, runs the LLM + tool loop,
        and logs usage.

        Returns:
            Dict with text, tools_used, usage, cost info.
        """
        from asgiref.sync import sync_to_async

        from apps.infra.llm_app.services.mcp_client import (
            run_tool_loop,
            turn_tools,
        )

        if not self.connection:
            raise LLMProviderError("No active LLM connection found for this user")

        allowed, error_msg = await sync_to_async(self.check_rate_limits)()
        if not allowed:
            raise RateLimitError(error_msg)

        model_to_use = model or self.llm_connection.default_model
        if not model_to_use:
            raise LLMProviderError("No model specified and no default model configured")

        api_key = await sync_to_async(self.connection.get_api_key)()
        from apps.infra.llm_app.utils import LLM_PROVIDERS, litellm_model_string

        needs_key = LLM_PROVIDERS.get(self.connection.service, {}).get(
            "needs_key", True
        )
        if not api_key and needs_key:
            raise LLMProviderError("No API key configured for this connection")

        litellm_model = litellm_model_string(self.connection.service, model_to_use)
        log_usage = sync_to_async(self._log_usage)

        start_time = time.time()
        try:
            tools, scoped_tools = await turn_tools(self.user, request, app_name)
            reply = DirectReply(messages, self.user)
            text, tools_used, loop_usage = await run_tool_loop(
                litellm_model=litellm_model,
                api_key=api_key,
                api_base=api_base,
                messages=messages,
                tools=tools,
                project_tools=scoped_tools,
                max_tokens=max_tokens,
                temperature=temperature,
            )
        except Exception as e:
            response_time_ms = int((time.time() - start_time) * 1000)
            await log_usage(
                app_name=app_name,
                feature=feature,
                model_used=model_to_use,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                response_time_ms=response_time_ms,
                estimated_cost_usd=0,
                success=False,
                error_message=_sanitized_error_reference(e),
            )
            raise

        response_time_ms = int((time.time() - start_time) * 1000)
        prompt_tokens = loop_usage.get("prompt_tokens", 0)
        completion_tokens = loop_usage.get("completion_tokens", 0)
        total_tokens = loop_usage.get("total_tokens", 0)
        estimated_cost_usd = loop_usage.get("estimated_cost_usd", 0.0)
        await log_usage(
            app_name=app_name,
            feature=feature,
            model_used=model_to_use,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            response_time_ms=response_time_ms,
            estimated_cost_usd=estimated_cost_usd,
            success=True,
        )

        fix = reply.correction(text, project_tools=scoped_tools)
        cut = loop_usage.get("cut_off") and not (fix and fix["type"] == "replace")
        return {
            "text": corrected(text, fix),
            "cut_off": cut_off_event(visible=bool(text.strip())) if cut else None,
            "tools_used": tools_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": float(estimated_cost_usd),
            "response_time_ms": response_time_ms,
        }

    async def complete_with_tools_streaming(
        self,
        messages: list,
        app_name: str,
        feature: str,
        model: Optional[str] = None,
        max_tokens: int = 8192,
        temperature: float = 0.3,
        project_root: str | None = None,
        request=None,
        *,
        api_base: str | None = None,
    ):
        """
        Streaming version of complete_with_tools.

        Yields SSE-ready dicts:
          {"type": "model",      "name": "provider/model"}
          {"type": "chunk",      "text": "..."}
          {"type": "tool_start", "name": "tool_name"}
          {"type": "tool_end",   "name": "tool_name"}
          {"type": "replace",    "text": "..."}  (instead of every chunk before)
          {"type": "cut_off",    "text": "..."}  (ended at the output limit)
          {"type": "done",       "tools_used": [...], "response_time_ms": N}
          {"type": "error",      "error": "..."}
        """
        from asgiref.sync import sync_to_async

        from apps.infra.llm_app.services.mcp_client import (
            run_tool_loop_streaming,
            turn_tools,
        )
        from apps.infra.llm_app.utils import LLM_PROVIDERS, litellm_model_string

        if not self.connection:
            yield {"type": "error", "error": "No active LLM connection found"}
            return

        allowed, error_msg = await sync_to_async(self.check_rate_limits)()
        if not allowed:
            yield {"type": "error", "error": error_msg}
            return

        model_to_use = model or self.llm_connection.default_model
        if not model_to_use:
            yield {
                "type": "error",
                "error": "No model specified and no default model configured",
            }
            return

        api_key = await sync_to_async(self.connection.get_api_key)()
        needs_key = LLM_PROVIDERS.get(self.connection.service, {}).get(
            "needs_key", True
        )
        if not api_key and needs_key:
            yield {
                "type": "error",
                "error": "No API key configured for this connection",
            }
            return

        litellm_model = litellm_model_string(self.connection.service, model_to_use)
        yield {"type": "model", "name": litellm_model or model_to_use}

        log_usage = sync_to_async(self._log_usage)
        start_time = time.time()
        tools_used: list[str] = []

        try:
            tools, scoped_tools = await turn_tools(self.user, request, app_name)
            reply, streamed = DirectReply(messages, self.user), ""
            async for event in run_tool_loop_streaming(
                litellm_model=litellm_model,
                api_key=api_key,
                api_base=api_base,
                messages=messages,
                tools=tools,
                project_tools=scoped_tools,
                max_tokens=max_tokens,
                temperature=temperature,
                project_root=project_root,
            ):
                if event["type"] == "tool_start":
                    tools_used.append(event["name"])
                    streamed += "\n"  # what follows stands in a part of its own
                elif event["type"] == "chunk":
                    streamed += event["text"]
                if event["type"] == "done":
                    response_time_ms = int((time.time() - start_time) * 1000)
                    loop_usage = event.get("usage", {})
                    prompt_tokens = loop_usage.get("prompt_tokens", 0)
                    completion_tokens = loop_usage.get("completion_tokens", 0)
                    total_tokens = loop_usage.get("total_tokens", 0)
                    estimated_cost_usd = loop_usage.get("estimated_cost_usd", 0.0)
                    await log_usage(
                        app_name=app_name,
                        feature=feature,
                        model_used=model_to_use,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=total_tokens,
                        response_time_ms=response_time_ms,
                        estimated_cost_usd=estimated_cost_usd,
                        success=True,
                    )
                    fix = reply.correction(streamed, project_tools=scoped_tools)
                    if fix is not None:
                        yield fix
                    cut = event.pop("cut_off", None)
                    if cut and not (fix and fix["type"] == "replace"):
                        yield cut_off_event(visible=cut["visible"])
                    yield {**event, "response_time_ms": response_time_ms}
                else:
                    yield event
        except Exception as e:
            response_time_ms = int((time.time() - start_time) * 1000)
            await log_usage(
                app_name=app_name,
                feature=feature,
                model_used=model_to_use,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                response_time_ms=response_time_ms,
                estimated_cost_usd=0,
                success=False,
                error_message=_sanitized_error_reference(e),
            )
            payload = provider_error_payload(
                e,
                remaining=None,
                reset_at="",
                model=litellm_model,
            )
            yield {"type": "error", **payload}

    def get_usage_stats(self, days: int = 30) -> Dict[str, Any]:
        """Get usage statistics for the connection."""
        from apps.infra.llm_app.services._usage_stats import get_usage_stats as _fn

        return _fn(self.connection, self.llm_connection, days)
