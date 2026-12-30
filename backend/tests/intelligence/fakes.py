import hashlib
import math
import re

DIM = 64
DEFAULT_REPLY = {
    "classification": "action_request", "requires_action": True, "confidence": 0.9, "risk_flags": [],
    "tasks": [{
        "title": "Send the Q3 report", "description": "Report requested by Ann.",
        "due_at": None, "estimate_minutes": 60, "priority": 2,
        "evidence": "please send the Q3 report",
    }],
}


class FakeProvider:
    """Deterministic stand-in for Gemini. Records every prompt it is shown."""

    name, model = "fake", "fake-1"
    prompts: list = []
    reply = None  # dict, callable(prompt)->dict, or Exception
    embedded: list = []

    def generate_structured(self, system, prompt, schema):
        FakeProvider.prompts.append(prompt)
        r = FakeProvider.reply
        if isinstance(r, Exception):
            raise r
        out = r(prompt) if callable(r) else (r if r is not None else DEFAULT_REPLY)
        return {"data": out, "usage": {"input_tokens": 10, "output_tokens": 5}}

    def embed(self, texts):
        FakeProvider.embedded.extend(texts)
        return [self._vec(t) for t in texts]

    @staticmethod
    def _vec(text):
        v = [0.0] * DIM
        for w in re.findall(r"\w+", text.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]
