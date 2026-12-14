from django.db import migrations, models
from django.db.models import Count
from django.db.models.functions import Lower


def lowercase_serials(apps, schema_editor):
    Token = apps.get_model("tokens", "Token")
    duplicates = list(
        Token.objects.filter(archived__isnull=True)
        .values(lowered=Lower("serial"))
        .annotate(count=Count("id"))
        .filter(count__gt=1)
        .values_list("lowered", flat=True)
    )
    if duplicates:
        raise RuntimeError(
            "These serials belong to more than one active token. Archive or fix "
            f"all but one of each, then migrate again: {', '.join(duplicates)}"
        )
    Token.objects.update(serial=Lower("serial"))
    apps.get_model("tokens", "BlacklistedToken").objects.update(serial=Lower("serial"))


class Migration(migrations.Migration):

    dependencies = [
        ("tokens", "0018_token_tag_type"),
    ]

    operations = [
        migrations.AlterUniqueTogether(name="token", unique_together=set()),
        migrations.RunPython(lowercase_serials, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="token",
            constraint=models.UniqueConstraint(
                condition=models.Q(("archived__isnull", True)),
                fields=("serial",),
                name="unique_active_token_serial",
                violation_error_message="An active token with this serial already exists.",
            ),
        ),
    ]
