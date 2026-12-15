from django.db import migrations, models
from django.db.models import Min
from django.db.models.functions import Lower


def delete_duplicates(apps, schema_editor):
    """Keeps the first row of each serial; the others are copies."""
    BlacklistedToken = apps.get_model("tokens", "BlacklistedToken")
    # Rows from before serials were saved in lower case.
    BlacklistedToken.objects.update(serial=Lower("serial"))
    keep = (
        BlacklistedToken.objects.order_by()
        .values("serial")
        .annotate(first=Min("id"))
        .values_list("first", flat=True)
    )
    BlacklistedToken.objects.exclude(id__in=list(keep)).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("tokens", "0021_limit_label_id_padding"),
    ]

    operations = [
        migrations.RunPython(delete_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="blacklistedtoken",
            constraint=models.UniqueConstraint(
                fields=("serial",), name="unique_blacklisted_token_serial"
            ),
        ),
    ]
