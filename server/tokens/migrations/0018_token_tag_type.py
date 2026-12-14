from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tokens", "0017_remove_duplicate_serial_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="token",
            name="tag_type",
            field=models.CharField(
                blank=True,
                help_text="Set by the first access check. Tags of another type are refused; clear it when the tag is replaced.",
                max_length=30,
                verbose_name="Tag Type",
            ),
        ),
    ]
