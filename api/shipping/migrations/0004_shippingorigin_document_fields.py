from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("shipping", "0003_shippingquote_shippingquoteoption_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="shippingorigin",
            name="document",
            field=models.CharField(blank=True, default="", max_length=14),
        ),
        migrations.AddField(
            model_name="shippingorigin",
            name="state_register",
            field=models.CharField(blank=True, default="", max_length=30),
        ),
        migrations.AddField(
            model_name="shippingorigin",
            name="economic_activity_code",
            field=models.CharField(blank=True, default="", max_length=16),
        ),
    ]
