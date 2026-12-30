"""Text extraction for uploads. Only text is kept; the file itself is discarded."""

from __future__ import annotations

import io
import re

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 200_000
MAX_DOCS = 20
ALLOWED = {"txt": "text", "md": "text", "csv": "text", "pdf": "pdf", "docx": "docx"}


class DocError(Exception):
    pass


def extract(name: str, data: bytes) -> tuple[str, str]:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED:
        raise DocError("Unsupported file type. Use .txt, .md, .csv, .pdf or .docx.")
    if len(data) > MAX_BYTES:
        raise DocError("File too large (max 5 MB).")
    try:
        if ALLOWED[ext] == "text":
            text = data.decode("utf-8", errors="replace")
        elif ALLOWED[ext] == "pdf":
            from pypdf import PdfReader

            text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        else:
            from docx import Document as Docx

            d = Docx(io.BytesIO(data))
            text = "\n".join(p.text for p in d.paragraphs)
    except DocError:
        raise
    except Exception as e:  # noqa: BLE001 - corrupt/encrypted files must not crash the request
        raise DocError("Could not read this file.") from e
    text = text.replace("\x00", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise DocError("No readable text found in this file (scanned images are not supported).")
    return ALLOWED[ext], text[:MAX_CHARS]


CHECK = re.compile(r"^\s*(?:[-*•]\s*)?(?:\[\s?[ xX]?\s?\]|☐|todo:?|task:?|action(?: item)?:?)\s*(.+)$", re.I)


def task_candidates(text: str, limit: int = 20) -> list[dict]:
    """Lines the document itself marks as tasks (checkboxes, TODO:, Task:, Action:). Verbatim quotes only."""
    out, seen = [], set()
    for line in text.splitlines():
        m = CHECK.match(line)
        if not m:
            continue
        title = m.group(1).strip(" .")[:300]
        if len(title) < 3 or title.lower() in seen:
            continue
        seen.add(title.lower())
        out.append({"title": title, "quote": line.strip()[:400]})
        if len(out) >= limit:
            break
    return out
