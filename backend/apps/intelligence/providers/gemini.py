import json

import requests
from django.conf import settings

from ..errors import ProviderFailure

BASE = "https://generativelanguage.googleapis.com/v1beta/models"
TIMEOUT = 60


class GeminiProvider:
    """Gemini over REST. No tools/function-calling are ever offered: the model only returns JSON
    that the application validates, and the application alone decides what to execute."""

    name = "gemini"

    @property
    def model(self):
        return settings.GEMINI_MODEL

    def _post(self, url, body):
        try:
            r = requests.post(url, json=body, headers={"x-goog-api-key": settings.GEMINI_API_KEY}, timeout=TIMEOUT)
        except requests.RequestException as e:
            raise ProviderFailure("provider_error") from e
        if r.status_code == 429:
            raise ProviderFailure("rate_limited")
        if not 200 <= r.status_code < 300:
            raise ProviderFailure("provider_error")
        try:
            return r.json()
        except ValueError as e:
            raise ProviderFailure("invalid_output") from e

    def generate_structured(self, system: str, prompt: str, schema: dict) -> dict:
        data = self._post(f"{BASE}/{settings.GEMINI_MODEL}:generateContent", {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema,
                                 "temperature": 0},
        })
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise ProviderFailure("invalid_output") from e
        u = data.get("usageMetadata", {})
        return {"data": parsed, "usage": {"input_tokens": u.get("promptTokenCount", 0),
                                          "output_tokens": u.get("candidatesTokenCount", 0)}}

    def embed(self, texts: list[str]) -> list[list[float]]:
        m = settings.GEMINI_EMBED_MODEL
        data = self._post(f"{BASE}/{m}:batchEmbedContents", {"requests": [
            {"model": f"models/{m}", "content": {"parts": [{"text": t}]},
             "outputDimensionality": settings.AI_EMBED_DIM} for t in texts]})
        try:
            return [e["values"] for e in data["embeddings"]]
        except (KeyError, TypeError) as e:
            raise ProviderFailure("invalid_output") from e
