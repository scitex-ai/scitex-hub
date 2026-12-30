"""The Hub chat speech endpoint must select a local backend explicitly."""

import json
from types import SimpleNamespace

import scitex_audio
from django.test import RequestFactory

from apps.infra.llm_app.views.chat import api_tts


def _request(payload):
    request = RequestFactory().post(
        "/apps/llm/api/tts/", json.dumps(payload), content_type="application/json",
    )
    request.user = SimpleNamespace(is_authenticated=True)
    return request


def test_tts_pins_the_offline_backend(monkeypatch):
    calls = []

    def generate(text, *, backend, voice):
        calls.append((text, backend, voice))
        return b"RIFF\x00\x00\x00\x00WAVEtest"

    monkeypatch.setattr(scitex_audio, "generate_bytes", generate)
    response = api_tts(_request({"text": "Synthetic speech check"}))

    assert calls == [("Synthetic speech check", "pyttsx3", None)]
    assert response.status_code == 200
    assert response["Content-Type"] == "audio/wav"
    assert response["Cache-Control"] == "no-store"


def test_explicit_remote_tts_and_local_failure_never_fall_back(monkeypatch):
    calls = []

    def unavailable(text, *, backend, voice):
        calls.append(backend)
        raise ValueError("Synthetic local failure")

    monkeypatch.setattr(scitex_audio, "generate_bytes", unavailable)
    for provider in ("gtts", "elevenlabs"):
        assert api_tts(_request({"text": "Synthetic speech check", "backend": provider})).status_code == 400
    assert calls == []

    response = api_tts(_request({"text": "Synthetic speech check"}))
    assert response.status_code == 503
    assert calls == ["pyttsx3"]
    assert b"Synthetic local failure" not in response.content
