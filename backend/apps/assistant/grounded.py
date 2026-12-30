"""Optional model-written answer, accepted only if every citation is a verbatim quote from the evidence."""

import re

from apps.intelligence.providers import ai_enabled, get_provider

SCHEMA = {"type": "OBJECT", "properties": {
    "found": {"type": "BOOLEAN"}, "answer": {"type": "STRING"},
    "quotes": {"type": "ARRAY", "items": {"type": "STRING"}}}, "required": ["found", "answer", "quotes"]}
SYSTEM = ("Answer ONLY from the numbered excerpts. Never use outside knowledge. If the excerpts do not contain the "
          "answer, set found=false. Every claim must be supported by an exact quote copied from the excerpts, "
          "listed in quotes.")


def _n(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def grounded_answer(question: str, hits: list[dict]) -> str | None:
    if not ai_enabled():
        return None
    evidence = "\n\n".join(f"[{i + 1}] ({h['document']}) {h['text']}" for i, h in enumerate(hits))
    out = get_provider().generate_structured(SYSTEM, f"Question: {question}\n\nExcerpts:\n{evidence}", SCHEMA)["data"]
    if not out.get("found") or not out.get("answer") or not out.get("quotes"):
        return None
    blob = _n(" ".join(h["text"] for h in hits))
    if not all(_n(q) and _n(q) in blob for q in out["quotes"]):
        return None  # a quote that is not in the documents => reject, fall back to verbatim text
    return str(out["answer"])[:1500]
