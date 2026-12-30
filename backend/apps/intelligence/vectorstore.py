"""Qdrant access. Every read/write goes through ScopedIndex(ctx): the workspace/owner filter is built
from the server context inside this module and cannot be supplied or widened by callers."""

from dataclasses import dataclass

from django.conf import settings
from qdrant_client import QdrantClient, models

from .providers import get_provider

_client = None


def get_client() -> QdrantClient:
    global _client
    if _client is None:
        if settings.QDRANT_URL:
            _client = QdrantClient(url=settings.QDRANT_URL)
        elif settings.QDRANT_PATH == ":memory:":
            _client = QdrantClient(":memory:")
        else:
            _client = QdrantClient(path=settings.QDRANT_PATH)
    return _client


def reset_client() -> None:
    global _client
    if _client is not None:
        try:
            _client.close()
        except Exception:  # noqa: BLE001, S110 - best-effort close in tests/reset
            pass
    _client = None


@dataclass(frozen=True)
class Hit:
    source_item_id: int
    score: float


class ScopedIndex:
    def __init__(self, ctx):
        self._ctx = ctx
        self._type = ctx.workspace_type.value
        self._collection = f"upi_{self._type}"  # personal and professional never share a collection
        self._owner_field, self._owner_value = (
            ("owner_user_id", ctx.owner_user_id) if self._type == "personal" else ("membership_id", ctx.membership_id)
        )

    def _filter(self, extra=()):
        return models.Filter(must=[
            models.FieldCondition(key="workspace_id", match=models.MatchValue(value=self._ctx.workspace_id)),
            models.FieldCondition(key=self._owner_field, match=models.MatchValue(value=self._owner_value)),
            *extra,
        ])

    def _ensure(self):
        c = get_client()
        if not c.collection_exists(self._collection):
            c.create_collection(self._collection, vectors_config=models.VectorParams(
                size=settings.AI_EMBED_DIM, distance=models.Distance.COSINE))
        return c

    def _owns(self, item) -> bool:
        conn = item.connection
        own = conn.owner_user_id if self._type == "personal" else conn.membership_id
        return (item.workspace_type, item.workspace_id) == (self._type, self._ctx.workspace_id) and own == self._owner_value

    def upsert(self, item) -> None:
        if not self._owns(item):
            raise PermissionError("item is outside this workspace context")
        text = f"{item.title}\n{item.sender}\n{item.snippet}"
        vec = get_provider().embed([text])[0]
        self._ensure().upsert(self._collection, points=[models.PointStruct(
            id=item.id, vector=vec, payload={
                "workspace_id": self._ctx.workspace_id, self._owner_field: self._owner_value,
                "source_item_id": item.id, "source_type": item.source_type})])

    def search(self, query, k=5) -> list[Hit]:
        vec = get_provider().embed([query])[0]
        res = self._ensure().query_points(self._collection, query=vec, query_filter=self._filter(), limit=k)
        return [Hit(source_item_id=p.payload["source_item_id"], score=p.score) for p in res.points]

    def delete(self, item) -> None:
        if not self._owns(item):
            raise PermissionError("item is outside this workspace context")
        self._ensure().delete(self._collection, points_selector=models.FilterSelector(
            filter=self._filter([models.HasIdCondition(has_id=[item.id])])))
