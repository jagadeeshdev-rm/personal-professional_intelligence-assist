"""Strict schema for LLM output. Anything outside it (extra keys, bad ranges) is rejected whole."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CLASSES = ("informational", "invitation", "action_request", "commitment", "deadline", "follow_up", "unknown")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TaskCandidate(_Strict):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2000)
    due_at: str | None = Field(default=None, max_length=64)
    estimate_minutes: int | None = Field(default=None, ge=1, le=100000)
    priority: int = Field(default=3, ge=1, le=5)
    evidence: str = Field(min_length=1, max_length=300)


class ExtractionOutput(_Strict):
    classification: Literal[CLASSES]  # type: ignore[valid-type]
    requires_action: bool
    confidence: float = Field(ge=0, le=1)
    risk_flags: list[str] = Field(default_factory=list, max_length=10)
    tasks: list[TaskCandidate] = Field(default_factory=list, max_length=10)


class BriefingOutput(_Strict):
    summary: str = Field(min_length=1, max_length=2000)


# Hand-written OpenAPI-subset schemas for Gemini's responseSchema (it rejects $defs/additionalProperties).
EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "classification": {"type": "string", "enum": list(CLASSES)},
        "requires_action": {"type": "boolean"},
        "confidence": {"type": "number"},
        "risk_flags": {"type": "array", "items": {"type": "string"}},
        "tasks": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "description": {"type": "string"},
                "due_at": {"type": "string", "nullable": True},
                "estimate_minutes": {"type": "integer", "nullable": True},
                "priority": {"type": "integer"},
                "evidence": {"type": "string"},
            },
            "required": ["title", "evidence"],
        }},
    },
    "required": ["classification", "requires_action", "confidence", "tasks"],
}
BRIEFING_SCHEMA = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}
