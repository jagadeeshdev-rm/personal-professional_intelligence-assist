from django.db import migrations, models


def backfill(apps, schema_editor):
    User = apps.get_model("identity", "User")
    Membership = apps.get_model("organizations", "OrganizationMembership")
    pro = set(Membership.objects.values_list("user_id", flat=True))
    for u in User.objects.filter(account_type__isnull=True):
        u.account_type = "professional" if u.id in pro else "personal"
        u.save(update_fields=["account_type"])


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0001_initial"),
        ("organizations", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="account_type",
            field=models.CharField(
                blank=True,
                choices=[("personal", "Personal"), ("professional", "Professional")],
                max_length=12,
                null=True,
            ),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
