"""Grounded retrieval over the caller's own documents. Lexical (BM25-style) so it works without any
AI key and never invents text: answers are verbatim sentences from the user's documents."""

from __future__ import annotations

import math
import re
from collections import Counter

from .models import DocumentChunk, docs_for

STOP = set("""a an the and or of to in on at for with from by is are was were be been it this that these those as
what who when where why how do does did can could should would will my your me i you we they he she its our their
about tell show please give any there here if then than so not no yes""".split())
CHUNK_CHARS = 700
OVERLAP = 100
MIN_COVERAGE = 0.5  # share of the question's meaningful words that must appear in the evidence


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in STOP]


def chunk_text(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    out, i = [], 0
    while i < len(text):
        end = min(len(text), i + CHUNK_CHARS)
        if end < len(text):
            cut = max(text.rfind("\n", i, end), text.rfind(". ", i, end))
            if cut > i + CHUNK_CHARS // 2:
                end = cut + 1
        piece = text[i:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        i = max(end - OVERLAP, i + 1)
    return out


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def search(ctx, query: str, k: int = 3) -> list[dict]:
    """Best evidence sentences for the question, or [] if the documents do not cover it."""
    q = list(dict.fromkeys(tokens(query)))
    if not q:
        return []
    chunks = list(DocumentChunk.objects.filter(document__in=docs_for(ctx)).select_related("document"))
    if not chunks:
        return []
    toks = [Counter(tokens(c.text)) for c in chunks]
    n = len(chunks)
    avg = sum(sum(t.values()) for t in toks) / n or 1
    df = {w: sum(1 for t in toks if w in t) for w in q}
    scored = []
    for c, tf in zip(chunks, toks, strict=True):
        s = 0.0
        ln = sum(tf.values()) or 1
        for w in q:
            if tf.get(w):
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * ln / avg))
        if s > 0:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    hits = []
    for s, c in scored[:k]:
        sents = sentences(c.text)
        # Best sentence, plus at most one directly adjacent sentence that also matches: the quote stays
        # a contiguous passage of the document (never stitched from distant lines).
        ov = [len(set(tokens(x)) & set(q)) for x in sents]
        i = max(range(len(sents)), key=lambda j: (ov[j], -j))
        lo = hi = i
        for j in (i - 1, i + 1):
            if 0 <= j < len(sents) and ov[j] > 0:
                lo, hi = min(lo, j), max(hi, j)
        best = sents[lo:hi + 1] if ov[i] > 0 else []
        matched = set(tokens(" ".join(best))) & set(q)
        hits.append({"document_id": c.document_id, "document": c.document.name, "chunk_id": c.id,
                     "score": round(s, 3), "text": c.text, "quote": " ".join(best),
                     "coverage": len(matched) / len(q)})
    hits = [h for h in hits if h["coverage"] >= MIN_COVERAGE]
    return hits
