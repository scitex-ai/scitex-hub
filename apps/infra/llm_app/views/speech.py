"""Speech endpoints of the chat: offline text-to-speech and the container relay."""

import json

from channels.layers import get_channel_layer
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods


@login_required
@require_http_methods(["POST"])
def api_tts(request):
    """Read chat text using the Hub server's offline speech engine."""
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        return JsonResponse({"error": "text required"}, status=400)
    text = data["text"].strip()[:4096]
    voice = data.get("voice")
    if not text or (voice is not None and not isinstance(voice, str)):
        return JsonResponse({"error": "Invalid speech request"}, status=400)
    if data.get("backend") not in (None, "", "pyttsx3"):
        return JsonResponse(
            {"error": "Only offline server speech is available."}, status=400
        )

    try:
        from scitex_audio import generate_bytes

        audio = generate_bytes(text, backend="pyttsx3", voice=voice)
    except (ImportError, OSError, RuntimeError, ValueError):
        return JsonResponse(
            {"error": "Offline server speech is unavailable."}, status=503
        )
    if not audio:
        return JsonResponse(
            {"error": "Offline server speech is unavailable."}, status=503
        )
    content_type = (
        "audio/wav" if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE" else "audio/mpeg"
    )
    return HttpResponse(
        audio, content_type=content_type, headers={"Cache-Control": "no-store"}
    )


@login_required
@require_http_methods(["POST"])
def api_tts_relay(request):
    """Relay TTS from container agent to user's browser via channel layer.

    Called by scitex MCP ``audio_speak`` inside Apptainer when it detects
    it's running in a container context (SCITEX_CONTAINER=1).  Pushes a
    ``tts_speak`` message to the user's terminal WebSocket group so the
    browser can call ``/llm/api/tts/`` and play audio through speakers.
    """
    import logging

    logger = logging.getLogger(__name__)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    text = data.get("text", "").strip()[:4096]
    if not text:
        return JsonResponse({"error": "text required"}, status=400)

    username = request.user.username
    group_name = f"speech_{username}"

    try:
        from asgiref.sync import async_to_sync

        channel_layer = get_channel_layer()
        # Use async_to_sync (not a throwaway new_event_loop) so the send runs
        # on the same event loop the in-memory/Redis channel layer is bound to.
        # InMemoryChannelLayer keys its queues to the running loop, so sending
        # on an isolated loop would silently drop the message for any reader on
        # the request's loop.
        async_to_sync(channel_layer.group_send)(
            group_name,
            {"type": "tts_speak", "text": text},
        )
        return JsonResponse({"success": True, "relayed_to": group_name})
    except Exception as e:
        logger.error("TTS relay failed: %s", e)
        return JsonResponse({"error": str(e)}, status=500)
