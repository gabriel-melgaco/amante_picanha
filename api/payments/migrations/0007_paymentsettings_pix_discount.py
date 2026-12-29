from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payments", "0006_paymentsettings_store_surcharge_enabled")]

    operations = [
        migrations.AddField(
            model_name="paymentsettings",
            name="pix_discount_percent",
            field=models.DecimalField(decimal_places=4, default=0, max_digits=7),
        ),
        migrations.AddConstraint(
            model_name="paymentsettings",
            constraint=models.CheckConstraint(
                condition=models.Q(pix_discount_percent__gte=0, pix_discount_percent__lt=100),
                name="payments_settings_pix_discount_bounded",
            ),
        ),
    ]
