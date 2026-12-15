from django.db import migrations


class Migration(migrations.Migration):
    """The unused firmware app was removed; this drops the table it left behind.

    Its content type and permissions go with `manage.py remove_stale_contenttypes`.
    """

    dependencies = [
        ("machines", "0043_unique_compartment_id_per_locker"),
    ]

    operations = [
        migrations.RunSQL("DROP TABLE IF EXISTS firmware_firmware", migrations.RunSQL.noop),
    ]
