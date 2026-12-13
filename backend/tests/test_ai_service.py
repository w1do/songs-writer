import base64
import json

import httpx
import pytest

from app.config import settings
from app.models import Message, Preset, Song
from app.schemas import PresetCreate, ReferenceAnalysis
from app.services.ai import (
    AIServiceError,
    ReferenceAnalysisInvalidJSONError,
    ReferenceAnalysisValidationError,
    analyze_reference_audio,
    build_chat_context,
    build_song_context,
    parse_structured,
    request_completion,
)


@pytest.fixture
def ai_settings(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "test-key")
    monkeypatch.setattr(settings, "ai_base_url", "https://ai.example.test/api/v1")
    monkeypatch.setattr(settings, "ai_model", "test-model")
    monkeypatch.setattr(settings, "ai_timeout_seconds", 5.0)


def completion_response(content: str) -> httpx.Response:
    body = {"choices": [{"message": {"role": "assistant", "content": content}}]}
    return httpx.Response(200, json=body)


def test_request_completion_sends_chat_request_and_returns_content(ai_settings):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["request"] = request
        return completion_response("Variant one")

    transport = httpx.MockTransport(handler)
    result = request_completion("system text", "user text", transport=transport)

    request = captured["request"]
    body = json.loads(request.content)
    assert result == "Variant one"
    assert str(request.url) == "https://ai.example.test/api/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert body["model"] == "test-model"
    assert body["messages"] == [
        {"role": "system", "content": "system text"},
        {"role": "user", "content": "user text"},
    ]
    assert body["temperature"] == 0.8
    assert "max_tokens" not in body


def test_request_completion_sends_temperature_and_max_tokens_from_settings(
    ai_settings, monkeypatch
):
    monkeypatch.setattr(settings, "ai_temperature", 0.35)
    monkeypatch.setattr(settings, "ai_max_tokens", 700)
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return completion_response("Variant one")

    request_completion("system", "user", transport=httpx.MockTransport(handler))

    assert captured["body"]["temperature"] == 0.35
    assert captured["body"]["max_tokens"] == 700


def test_request_completion_maps_timeout_to_ai_service_error(ai_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(AIServiceError, match="timed out"):
        request_completion("system", "user", transport=httpx.MockTransport(handler))


def test_request_completion_maps_network_error_to_ai_service_error(ai_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(AIServiceError, match="request failed"):
        request_completion("system", "user", transport=httpx.MockTransport(handler))


def test_request_completion_maps_error_status_to_ai_service_error(ai_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "upstream down"})

    with pytest.raises(AIServiceError, match="HTTP 500"):
        request_completion("system", "user", transport=httpx.MockTransport(handler))


def test_request_completion_rejects_unexpected_response_shape(ai_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    with pytest.raises(AIServiceError, match="unexpected response"):
        request_completion("system", "user", transport=httpx.MockTransport(handler))


def test_request_completion_without_api_key_does_not_send_request(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    with pytest.raises(AIServiceError, match="not configured"):
        request_completion("system", "user", transport=httpx.MockTransport(handler))


def test_parse_structured_accepts_json_wrapped_in_markdown_fence():
    result = parse_structured(
        '```json\n{"name": "A", "genre": "rap"}\n```', PresetCreate
    )

    assert result.name == "A"
    assert result.genre == "rap"


def test_build_song_context_with_partial_data_omits_empty_fields():
    song = Song(
        idea="rainy city at night",
        title=None,
        lyrics="",
        analysis=None,
        track_settings=None,
    )

    context = build_song_context(song)

    assert context == {"idea": "rainy city at night"}


def test_build_song_context_with_full_data_and_no_preset():
    song = Song(
        story="night drive through the city",
        idea="rainy city at night",
        title="Night",
        lyrics="[VERSE]\nrain on the glass",
        analysis={
            "theme": "loneliness",
            "emotion": "melancholy",
            "genre": "synth-pop",
            "bpm": 96,
            "energy": 0.4,
            "structure": ["[VERSE]", "[CHORUS]"],
        },
        track_settings={
            "style_prompt": "dark piano",
            "negative_style_prompt": "no distortion",
            "performance": "[DOUBLE] on chorus",
            "mix_notes": "wide reverb on vocals",
        },
        generation_settings={"bpm": 120, "duration": 180},
    )

    context = build_song_context(song)

    assert context == {
        "story": "night drive through the city",
        "idea": "rainy city at night",
        "title": "Night",
        "analysis": {
            "theme": "loneliness",
            "emotion": "melancholy",
            "genre": "synth-pop",
            "bpm": 96,
            "energy": 0.4,
            "structure": ["[VERSE]", "[CHORUS]"],
        },
        "lyrics": "[VERSE]\nrain on the glass",
        "generation_settings": {"bpm": 120, "duration": 180},
        "track_settings": {
            "style_prompt": "dark piano",
            "negative_style_prompt": "no distortion",
            "performance": "[DOUBLE] on chorus",
            "mix_notes": "wide reverb on vocals",
        },
    }
    assert "preset" not in context


def test_build_song_context_uses_generation_bpm_when_analysis_has_none():
    song = Song(
        idea="idea",
        analysis={"genre": "pop"},
        generation_settings={"bpm": 110},
    )

    context = build_song_context(song)

    assert context["analysis"] == {"genre": "pop", "bpm": 110}
    assert context["generation_settings"] == {"bpm": 110}


def test_build_song_context_keeps_analysis_bpm_over_generation_bpm():
    song = Song(
        idea="idea",
        analysis={"bpm": 96},
        generation_settings={"bpm": 120},
    )

    context = build_song_context(song)

    assert context["analysis"]["bpm"] == 96
    assert context["generation_settings"]["bpm"] == 120


def test_build_song_context_with_preset_adds_all_filled_preset_fields():
    song = Song(idea="idea", analysis={"genre": "pop"})
    preset = Preset(
        name="Pop",
        genre="pop",
        bpm_min=100,
        bpm_max=120,
        energy=0.7,
        style_prompt="bright pop",
        negative_style_prompt="no growl",
        sound_scene="sunny street",
        hooks_prompt="short catchy hook",
        effects_prompt="wide chorus",
        chorus_vocal_style="layered harmonies",
        description="warm radio pop",
    )

    context = build_song_context(song, preset)

    assert context["preset"] == {
        "name": "Pop",
        "genre": "pop",
        "bpm_min": 100,
        "bpm_max": 120,
        "energy": 0.7,
        "style_prompt": "bright pop",
        "negative_style_prompt": "no growl",
        "sound_scene": "sunny street",
        "hooks_prompt": "short catchy hook",
        "effects_prompt": "wide chorus",
        "chorus_vocal_style": "layered harmonies",
        "description": "warm radio pop",
    }


def test_build_song_context_with_preset_and_partial_song_data():
    song = Song(idea="idea")
    preset = Preset(name="Rock", genre="rock")

    context = build_song_context(song, preset)

    assert context == {
        "idea": "idea",
        "preset": {"name": "Rock", "genre": "rock"},
    }


def test_build_chat_context_has_same_song_fields_as_generation_context():
    song = Song(
        story="история",
        idea="идея",
        title="Title",
        lyrics="[VERSE]\nтекст",
        analysis={"theme": "тема", "genre": "trap", "bpm": 140, "energy": 0.8},
        track_settings={"style_prompt": "тёплый синт", "mix_notes": "wide"},
        generation_settings={"duration": 180},
    )
    preset = Preset(name="Trap", genre="trap", description="ночной трап")

    chat_context = build_chat_context(song, preset, [])

    assert chat_context == build_song_context(song, preset)
    assert "messages" not in chat_context


def test_build_chat_context_adds_history_on_top_of_song_context():
    song = Song(
        story="история",
        idea="идея",
        title="Title",
        lyrics="[VERSE]\nтекст",
        analysis={"theme": "тема", "genre": "trap", "bpm": 140},
        track_settings={"style_prompt": "тёплый синт"},
        generation_settings={"duration": 180},
    )
    preset = Preset(name="Trap", genre="trap", sound_scene="ночная улица")
    history = [
        Message(role="user", content="сделай припев ярче"),
        Message(role="assistant", content="готово"),
    ]

    context = build_chat_context(song, preset, history)

    assert context["messages"] == [
        {"role": "user", "content": "сделай припев ярче"},
        {"role": "assistant", "content": "готово"},
    ]
    assert context["story"] == "история"
    assert context["title"] == "Title"
    assert context["lyrics"] == "[VERSE]\nтекст"
    assert context["analysis"] == {"theme": "тема", "genre": "trap", "bpm": 140}
    assert context["track_settings"] == {"style_prompt": "тёплый синт"}
    assert context["generation_settings"] == {"duration": 180}
    assert context["preset"] == {
        "name": "Trap",
        "genre": "trap",
        "sound_scene": "ночная улица",
    }


ANALYSIS_FIELDS = {
    "theme": "lost love",
    "emotions": ["melancholy"],
    "genre_context": ["ballad"],
    "bpm": 72,
    "energy": "low",
    "structure": ["[VERSE]", "[CHORUS]"],
    "delivery": "sung",
    "rhyme_and_flow": "AABB couplets",
    "transcript": "[VERSE]\nrain on the glass",
}


@pytest.fixture
def audio_settings(ai_settings, monkeypatch):
    monkeypatch.setattr(settings, "ai_audio_model", "audio-test-model")


def test_analyze_reference_audio_sends_audio_part_and_returns_validated_result(
    audio_settings,
):
    captured = {}
    audio = b"RIFF-fake-wav-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return completion_response(json.dumps(ANALYSIS_FIELDS))

    result = analyze_reference_audio(
        audio, "wav", transport=httpx.MockTransport(handler)
    )

    body = captured["body"]
    assert body["model"] == "audio-test-model"
    # Параметры текстовой генерации в запрос аудио-модели не уходят.
    assert "temperature" not in body
    assert "max_tokens" not in body
    assert body["messages"][1]["content"][1] == {
        "type": "input_audio",
        "input_audio": {
            "data": base64.b64encode(audio).decode("ascii"),
            "format": "wav",
        },
    }
    assert result == ReferenceAnalysis(**ANALYSIS_FIELDS)


def test_analyze_reference_audio_accepts_json_wrapped_in_markdown_fence(audio_settings):
    content = "```json\n" + json.dumps(ANALYSIS_FIELDS) + "\n```"

    def handler(request: httpx.Request) -> httpx.Response:
        return completion_response(content)

    result = analyze_reference_audio(
        b"audio", "mp3", transport=httpx.MockTransport(handler)
    )

    assert result.theme == "lost love"


def test_analyze_reference_audio_invalid_json_raises_invalid_json_error(audio_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return completion_response("theme: lost love, no braces at all")

    with pytest.raises(ReferenceAnalysisInvalidJSONError, match="not valid JSON"):
        analyze_reference_audio(b"audio", "wav", transport=httpx.MockTransport(handler))


def test_analyze_reference_audio_schema_mismatch_raises_validation_error(
    audio_settings,
):
    invalid = {**ANALYSIS_FIELDS, "bpm": "fast"}
    invalid.pop("theme")

    def handler(request: httpx.Request) -> httpx.Response:
        return completion_response(json.dumps(invalid))

    with pytest.raises(
        ReferenceAnalysisValidationError, match="does not match expected schema"
    ):
        analyze_reference_audio(b"audio", "wav", transport=httpx.MockTransport(handler))


def test_analyze_reference_audio_normalizes_common_model_deviations(audio_settings):
    drifted = {
        **ANALYSIS_FIELDS,
        "energy": 7,
        "bpm": 72.4,
        "emotions": "melancholy",
        "transcript": None,
        "mood": "sad",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return completion_response(json.dumps(drifted))

    result = analyze_reference_audio(
        b"audio", "mp3", transport=httpx.MockTransport(handler)
    )

    assert result.energy == "7"
    assert result.bpm == 72
    assert result.emotions == ["melancholy"]
    assert result.transcript == ""


def test_analyze_reference_audio_provider_error_raises_ai_service_error(audio_settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "upstream down"})

    with pytest.raises(AIServiceError, match="HTTP 500") as exc_info:
        analyze_reference_audio(b"audio", "wav", transport=httpx.MockTransport(handler))

    assert "test-key" not in str(exc_info.value)
    assert not isinstance(exc_info.value, ReferenceAnalysisInvalidJSONError)
    assert not isinstance(exc_info.value, ReferenceAnalysisValidationError)


def test_analyze_reference_audio_rejects_unsupported_format_without_request(
    audio_settings,
):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("request must not be sent")

    with pytest.raises(AIServiceError, match="not supported"):
        analyze_reference_audio(b"audio", "ogg", transport=httpx.MockTransport(handler))


def test_build_song_context_with_preset_rhyme_settings():
    song = Song(idea="idea")
    preset = Preset(
        name="Rap",
        genre="rap",
        rhyme_scheme="AABB",
        syllables_min=8,
        syllables_max=12,
    )

    context = build_song_context(song, preset)

    assert context["preset"]["rhyme_scheme"] == "AABB"
    assert context["preset"]["syllables_min"] == 8
    assert context["preset"]["syllables_max"] == 12
