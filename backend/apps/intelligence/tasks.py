from celery import shared_task
from django.db.models import Exists, OuterRef, Q

from apps.integrations.models import SourceItem

from .models import AIRun
from .pipeline import process_source_item
from .providers import ai_enabled

BATCH = 50


@shared_task(name="intelligence.process_item")
def process_item(source_item_id):
    run = process_source_item(source_item_id)
    return {"status": run.status if run else "skipped"}


@shared_task(name="intelligence.process_pending")
def process_pending():
    """Beat sweep (polling-first, like sync): emails from active connections not yet processed at their hash."""
    if not ai_enabled():
        return {"processed": 0}
    done = AIRun.objects.filter(source_item=OuterRef("pk"), source_hash=OuterRef("source_hash")).filter(
        Q(status__in=("ok", "running")) | Q(error_code="invalid_output"))
    ids = list(SourceItem.objects.filter(source_type="email", status="active", connection__status="active")
               .exclude(Exists(done)).order_by("id").values_list("id", flat=True)[:BATCH])
    n = sum(1 for i in ids if process_source_item(i) is not None)
    return {"processed": n}
