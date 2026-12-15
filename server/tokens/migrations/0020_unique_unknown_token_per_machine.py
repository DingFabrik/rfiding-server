from django.db import migrations, models
from django.db.models import Min


def delete_duplicates(apps, schema_editor):
    """Keeps the first row of each serial and machine; the others are copies."""
    UnknownToken = apps.get_model("tokens", "UnknownToken")
    keep = (
        UnknownToken.objects.values("serial", "machine")
        .annotate(first=Min("id"))
        .values_list("first", flat=True)
    )
    UnknownToken.objects.exclude(id__in=list(keep)).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("machines", "0043_unique_compartment_id_per_locker"),
        ("tokens", "0019_lowercase_serials_unique_active_serial"),
    ]

    operations = [
        migrations.RunPython(delete_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="unknowntoken",
            constraint=models.UniqueConstraint(
                fields=("serial", "machine"), name="unique_unknown_token_per_machine"
            ),
        ),
    ]
