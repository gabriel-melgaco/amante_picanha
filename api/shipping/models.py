from django.db import IntegrityError, models


class SingletonModel(models.Model):
    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self._state.adding and type(self).objects.filter(pk=1).exists():
            raise IntegrityError(f"{type(self).__name__} is a singleton.")
        self.pk = 1
        return super().save(*args, **kwargs)


class ShippingSettings(SingletonModel):
    reservation_minutes = models.PositiveIntegerField(default=30)
    quote_ttl_minutes = models.PositiveIntegerField(default=15)
    packing_algorithm_version = models.CharField(max_length=32, default="v1")
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(reservation_minutes__gte=1),
                name="shipping_settings_reservation_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(quote_ttl_minutes__gte=1),
                name="shipping_settings_quote_ttl_positive",
            ),
        ]

    def __str__(self):
        return "Shipping settings"


class ShippingOrigin(SingletonModel):
    sender_name = models.CharField(max_length=120)
    postal_code = models.CharField(max_length=8)
    street = models.CharField(max_length=160)
    number = models.CharField(max_length=30)
    complement = models.CharField(max_length=80, blank=True, default="")
    district = models.CharField(max_length=120)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2)
    phone = models.CharField(max_length=32)
    email = models.EmailField(max_length=254)
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.sender_name


class DispatchBox(models.Model):
    name = models.CharField(max_length=120)
    inner_length_cm = models.DecimalField(max_digits=8, decimal_places=2)
    inner_width_cm = models.DecimalField(max_digits=8, decimal_places=2)
    inner_height_cm = models.DecimalField(max_digits=8, decimal_places=2)
    tare_weight_kg = models.DecimalField(max_digits=8, decimal_places=3)
    max_gross_weight_kg = models.DecimalField(max_digits=8, decimal_places=3)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(inner_length_cm__gt=0),
                name="shipping_box_length_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(inner_width_cm__gt=0),
                name="shipping_box_width_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(inner_height_cm__gt=0),
                name="shipping_box_height_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(tare_weight_kg__gte=0),
                name="shipping_box_tare_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(max_gross_weight_kg__gt=0),
                name="shipping_box_max_gross_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    tare_weight_kg__lt=models.F("max_gross_weight_kg")
                ),
                name="shipping_box_tare_below_gross",
            ),
            models.CheckConstraint(
                condition=models.Q(sort_order__gte=0),
                name="shipping_box_sort_order_nonnegative",
            ),
        ]

    def __str__(self):
        return self.name
