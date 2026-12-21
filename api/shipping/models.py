from django.db import IntegrityError, models
from django.utils import timezone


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


class MelhorEnvioConnection(SingletonModel):
    class Environment(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox"
        PRODUCTION = "production", "Produção"

    class Status(models.TextChoices):
        DISCONNECTED = "disconnected", "Desconectada"
        CONNECTED = "connected", "Conectada"
        REAUTHORIZATION_REQUIRED = (
            "reauthorization_required",
            "Reautorização necessária",
        )
        ERROR = "error", "Erro"

    environment = models.CharField(
        max_length=16,
        choices=Environment.choices,
        default=Environment.SANDBOX,
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.DISCONNECTED,
    )
    external_account_id = models.CharField(max_length=128, null=True, blank=True)
    account_name = models.CharField(max_length=255, null=True, blank=True)
    account_email = models.EmailField(max_length=254, null=True, blank=True)
    granted_scopes = models.JSONField(default=list, blank=True)
    access_token_ciphertext = models.TextField(null=True, blank=True)
    refresh_token_ciphertext = models.TextField(null=True, blank=True)
    access_token_expires_at = models.DateTimeField(null=True, blank=True)
    refresh_token_expires_at = models.DateTimeField(null=True, blank=True)
    refresh_lease_id = models.CharField(max_length=64, null=True, blank=True)
    refresh_lease_expires_at = models.DateTimeField(null=True, blank=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    disconnected_at = models.DateTimeField(null=True, blank=True)
    last_refresh_at = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error_code = models.CharField(max_length=64, null=True, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    environment__in=["sandbox", "production"]
                ),
                name="melhor_envio_connection_environment_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "disconnected",
                        "connected",
                        "reauthorization_required",
                        "error",
                    ]
                ),
                name="melhor_envio_connection_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="disconnected")
                    | (
                        (
                            models.Q(access_token_ciphertext__isnull=True)
                            | models.Q(access_token_ciphertext="")
                        )
                        & (
                            models.Q(refresh_token_ciphertext__isnull=True)
                            | models.Q(refresh_token_ciphertext="")
                        )
                    )
                ),
                name="melhor_envio_connection_disconnected_no_tokens",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="connected")
                    | (
                        models.Q(access_token_ciphertext__isnull=False)
                        & ~models.Q(access_token_ciphertext="")
                        & models.Q(refresh_token_ciphertext__isnull=False)
                        & ~models.Q(refresh_token_ciphertext="")
                        & models.Q(access_token_expires_at__isnull=False)
                        & models.Q(refresh_token_expires_at__isnull=False)
                    )
                ),
                name="melhor_envio_connection_connected_tokens",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(status="reauthorization_required")
                    | (
                        (
                            models.Q(access_token_ciphertext__isnull=True)
                            | models.Q(access_token_ciphertext="")
                        )
                        & (
                            models.Q(refresh_token_ciphertext__isnull=True)
                            | models.Q(refresh_token_ciphertext="")
                        )
                    )
                ),
                name="melhor_envio_connection_reauth_no_tokens",
            ),
        ]

    def __str__(self):
        return f"Melhor Envio ({self.environment}, {self.status})"


class MelhorEnvioCompany(models.Model):
    external_id = models.BigIntegerField(unique=True)
    name = models.CharField(max_length=255)
    picture_url = models.URLField(max_length=500, null=True, blank=True)
    is_available = models.BooleanField(default=True)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name", "pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(external_id__gte=0),
                name="melhor_envio_company_external_id_nonnegative",
            )
        ]

    def __str__(self):
        return self.name


class MelhorEnvioService(models.Model):
    external_id = models.BigIntegerField(unique=True)
    company = models.ForeignKey(
        MelhorEnvioCompany,
        on_delete=models.PROTECT,
        related_name="services",
    )
    name = models.CharField(max_length=255)
    type = models.CharField(max_length=64, blank=True, default="")
    range = models.CharField(max_length=64, blank=True, default="")
    is_available = models.BooleanField(default=True)
    is_enabled = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("company__name", "name", "pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(external_id__gte=0),
                name="melhor_envio_service_external_id_nonnegative",
            )
        ]

    def __str__(self):
        return self.name
