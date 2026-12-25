from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0005_widen_post_approval_counters"),
    ]

    operations = [
        migrations.AddField(
            model_name="paymentsettings",
            name="store_surcharge_enabled",
            field=models.BooleanField(default=False),
        ),
    ]
