"""SSE streaming utilities for LLM chat endpoints."""

from apps.infra.llm_app.chat_limits import MAX_CHAT_IMAGES


async def with_keepalive(aiter, interval_s: float = 15.0):
    """Wrap an async iterator with SSE keepalive comments.

    Sends ``: keepalive`` comments when no data arrives within *interval_s*
    seconds, preventing proxies and browsers from closing idle connections.
    """
    import asyncio
    import json as _json

    iterator = aiter.__aiter__()
    pending = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(anext(iterator))
            ready, _ = await asyncio.wait({pending}, timeout=interval_s)
            if not ready:
                yield ": keepalive\n\n"
                continue
            event = pending.result()
            pending = None
            yield f"data: {_json.dumps(event)}\n\n"
    except StopAsyncIteration:
        return
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        # The reader can also leave between two events, with nothing pending.
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()


def build_multimodal_user_msg(prompt: str, attachments: list) -> dict:
    """Build a user message dict, multimodal if attachments present.

    Returns a standard ``{"role": "user", "content": ...}`` dict where
    *content* is a string (text-only) or a list of content parts (vision).
    """
    if attachments:
        user_content = [{"type": "text", "text": prompt}]
        for att in attachments[:MAX_CHAT_IMAGES]:
            mime = att.get("mime", "image/png")
            b64 = att.get("base64", "")
            if b64:
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    }
                )
        return {"role": "user", "content": user_content}
    return {"role": "user", "content": prompt}
