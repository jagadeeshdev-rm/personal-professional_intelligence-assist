from django.db import transaction
from rest_framework import serializers
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.access_control.permissions import HasAnyWorkspace

from . import actions, brain, docs, faq, retrieval
from .models import (
    MAX_CONVERSATIONS,
    Conversation,
    Document,
    DocumentChunk,
    Message,
    conversations_for,
    docs_for,
)


class ChatThrottle(UserRateThrottle):
    rate = "60/min"


class PublicThrottle(AnonRateThrottle):
    rate = "20/min"


class ChatSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=2000, trim_whitespace=True)
    conversation_id = serializers.IntegerField(required=False)


def _msg(m: Message) -> dict:
    return {"id": m.id, "role": m.role, "text": m.text, "meta": m.meta, "at": m.created_at}


def _prune(ctx) -> None:
    keep = list(conversations_for(ctx).order_by("-updated_at").values_list("id", flat=True)[:MAX_CONVERSATIONS])
    conversations_for(ctx).exclude(id__in=keep).delete()


class ChatView(APIView):
    permission_classes = [HasAnyWorkspace]
    throttle_classes = [ChatThrottle]
    serializer_class = ChatSerializer

    def post(self, request):
        s = ChatSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        ctx = request.workspace_ctx
        text = s.validated_data["text"]
        with transaction.atomic():
            conv = None
            if s.validated_data.get("conversation_id"):
                conv = conversations_for(ctx).filter(pk=s.validated_data["conversation_id"]).first()
                if conv is None:
                    return Response({"detail": "Conversation not found."}, status=404)
            if conv is None:
                conv = Conversation.objects.create(
                    user_id=ctx.actor_user_id, workspace_type=ctx.workspace_type.value,
                    workspace_id=ctx.workspace_id, title=text[:80])
            last = conv.messages.filter(role="assistant").order_by("-id").first()
            pending = (last.meta or {}).get("pending") if last else None
            Message.objects.create(conversation=conv, role="user", text=text)
            out = brain.reply(ctx, text, pending=pending)
            m = Message.objects.create(conversation=conv, role="assistant", text=out["text"], meta=out["meta"])
            conv.save(update_fields=["updated_at"])
            _prune(ctx)
        return Response({"conversation_id": conv.id, "reply": _msg(m)})


class ConversationListView(APIView):
    permission_classes = [HasAnyWorkspace]

    def get(self, request):
        qs = conversations_for(request.workspace_ctx).order_by("-updated_at")[:MAX_CONVERSATIONS]
        return Response([{"id": c.id, "title": c.title, "updated_at": c.updated_at} for c in qs])


class ConversationDetailView(APIView):
    permission_classes = [HasAnyWorkspace]

    def get(self, request, pk):
        c = conversations_for(request.workspace_ctx).filter(pk=pk).first()
        if c is None:
            return Response(status=404)
        return Response({"id": c.id, "title": c.title, "messages": [_msg(m) for m in c.messages.all()]})

    def delete(self, request, pk):
        c = conversations_for(request.workspace_ctx).filter(pk=pk).first()
        if c is None:
            return Response(status=404)
        c.delete()
        return Response(status=204)


class AcceptSerializer(serializers.Serializer):
    indices = serializers.ListField(child=serializers.IntegerField(min_value=0), allow_empty=False, max_length=20)


class AcceptCandidatesView(APIView):
    """Creates personal tasks from candidates the SERVER stored on the message. The client only picks indices."""

    permission_classes = [HasAnyWorkspace]
    serializer_class = AcceptSerializer

    def post(self, request, pk):
        ctx = request.workspace_ctx
        if ctx.workspace_type.value != "personal":
            return Response({"detail": "Only available in the Personal workspace."}, status=400)
        s = AcceptSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        m = Message.objects.filter(pk=pk, role="assistant", conversation__in=conversations_for(ctx)).first()
        cand = (m.meta or {}).get("candidates") if m else None
        if not cand:
            return Response(status=404)
        created = []
        with transaction.atomic():
            for i in s.validated_data["indices"]:
                if i >= len(cand["items"]) or i in cand["accepted"]:
                    continue
                it = cand["items"][i]
                note = f"Created from your document “{cand['document']}”. Source line: “{it['quote']}”"
                created.append(actions.create_task(ctx, {"title": it["title"]}, note=note))
                cand["accepted"].append(i)
            m.meta = {**m.meta, "candidates": cand}
            m.save(update_fields=["meta"])
        return Response({"created": created, "accepted": cand["accepted"]})


class DocumentListView(APIView):
    permission_classes = [HasAnyWorkspace]
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        return Response([
            {"id": d.id, "name": d.name, "kind": d.kind, "chars": d.char_count, "created_at": d.created_at}
            for d in docs_for(request.workspace_ctx).order_by("-id")])

    def post(self, request):
        ctx = request.workspace_ctx
        f = request.FILES.get("file")
        if f is None:
            return Response({"detail": "Choose a file."}, status=400)
        if docs_for(ctx).count() >= docs.MAX_DOCS:
            return Response({"detail": f"Document limit reached ({docs.MAX_DOCS}). Delete one first."}, status=400)
        try:
            kind, text = docs.extract(f.name, f.read(docs.MAX_BYTES + 1))
        except docs.DocError as e:
            return Response({"detail": str(e)}, status=400)
        with transaction.atomic():
            d = Document.objects.create(
                user_id=ctx.actor_user_id, workspace_type=ctx.workspace_type.value, workspace_id=ctx.workspace_id,
                name=f.name[:200], kind=kind, char_count=len(text))
            DocumentChunk.objects.bulk_create(
                [DocumentChunk(document=d, idx=i, text=c) for i, c in enumerate(retrieval.chunk_text(text))])
        return Response({"id": d.id, "name": d.name, "kind": d.kind, "chars": d.char_count}, status=201)


class DocumentDetailView(APIView):
    permission_classes = [HasAnyWorkspace]

    def delete(self, request, pk):
        d = docs_for(request.workspace_ctx).filter(pk=pk).first()
        if d is None:
            return Response(status=404)
        d.delete()
        return Response(status=204)


class PublicChatView(APIView):
    """Signed-out landing-page bot. Fixed FAQ only; no user data is reachable from here."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [PublicThrottle]
    serializer_class = ChatSerializer

    def post(self, request):
        s = ChatSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(faq.answer(s.validated_data["text"]))
