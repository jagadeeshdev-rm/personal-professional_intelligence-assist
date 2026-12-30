from django.dispatch import Signal

# Sent after a successful sync. Receivers live in the owning workspace app (never in integrations).
sync_completed = Signal()  # kwargs: connection_id
