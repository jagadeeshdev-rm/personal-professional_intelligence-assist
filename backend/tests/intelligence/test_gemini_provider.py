import json

import pytest
import responses

from apps.intelligence.errors import ProviderFailure

BASE = "https://generativelanguage.googleapis.com/v1beta/models"


@pytest.fixture
def gem(settings):
    settings.GEMINI_API_KEY = "gem-key"
    settings.GEMINI_MODEL = "gemini-test"
    settings.GEMINI_EMBED_MODEL = "embed-test"
    settings.AI_EMBED_DIM = 4
    from apps.intelligence.providers.gemini import GeminiProvider

    return GeminiProvider()


def test_structured_call_uses_json_schema_mode_and_header_key(gem, rsps):
    out = {"classification": "informational", "requires_action": False, "confidence": 0.5, "risk_flags": [], "tasks": []}
    rsps.add(responses.POST, f"{BASE}/gemini-test:generateContent", json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}],
        "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7}})
    r = gem.generate_structured("sys", "prompt", {"type": "object"})
    assert r["data"] == out and r["usage"] == {"input_tokens": 11, "output_tokens": 7}
    req = rsps.calls[0].request
    assert req.headers["x-goog-api-key"] == "gem-key" and "gem-key" not in req.url  # key never in URL
    body = json.loads(req.body)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["responseSchema"] == {"type": "object"}
    assert "tools" not in body  # the model is given no tools


def test_non_json_output_is_a_failure(gem, rsps):
    rsps.add(responses.POST, f"{BASE}/gemini-test:generateContent", json={
        "candidates": [{"content": {"parts": [{"text": "not json"}]}}]})
    with pytest.raises(ProviderFailure) as e:
        gem.generate_structured("s", "p", {})
    assert e.value.code == "invalid_output"


@pytest.mark.parametrize("status,code", [(429, "rate_limited"), (500, "provider_error"), (403, "provider_error")])
def test_http_errors_map_to_codes_without_leaking_bodies(gem, rsps, status, code):
    rsps.add(responses.POST, f"{BASE}/gemini-test:generateContent", status=status, json={"error": "SECRET BODY"})
    with pytest.raises(ProviderFailure) as e:
        gem.generate_structured("s", "p", {})
    assert e.value.code == code and "SECRET" not in str(e.value)


def test_embeddings_batch(gem, rsps):
    rsps.add(responses.POST, f"{BASE}/embed-test:batchEmbedContents", json={
        "embeddings": [{"values": [1, 0, 0, 0]}, {"values": [0, 1, 0, 0]}]})
    assert gem.embed(["a", "b"]) == [[1, 0, 0, 0], [0, 1, 0, 0]]
    assert json.loads(rsps.calls[0].request.body)["requests"][0]["outputDimensionality"] == 4


def test_default_settings_disable_ai_without_key(settings):
    from apps.intelligence.providers import ai_enabled

    settings.GEMINI_API_KEY = ""
    settings.AI_ENABLED = False
    assert ai_enabled() is False
