from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("shipping", "0005_melhorenvioshipment_melhorenviowebhookevent"),
    ]

    operations = [
        migrations.AddField(
            model_name="melhorenvioshipment",
            name="last_error_http_status",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="melhorenvioshipment",
            name="last_error_fields",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
