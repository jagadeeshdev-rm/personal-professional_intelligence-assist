from .models import SourceItem


def items_for(ctx):
    """The only sanctioned read path for imported items: scoped by the server-side context."""
    qs = SourceItem.objects.filter(
        workspace_type=ctx.workspace_type.value, workspace_id=ctx.workspace_id
    )
    if ctx.workspace_type.value == "professional":
        qs = qs.filter(connection__membership_id=ctx.membership_id)  # members' own imports only
    else:
        qs = qs.filter(connection__owner_user_id=ctx.owner_user_id)
    return qs
