import uuid

from django.conf import settings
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
    document = models.CharField(max_length=14, blank=True, default="")
    state_register = models.CharField(max_length=30, blank=True, default="")
    economic_activity_code = models.CharField(
        max_length=16, blank=True, default=""
    )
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

class ShippingQuote(models.Model):
    """Short-lived authoritative shipping quote session (no order/reservation)."""

    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="shipping_quotes",
    )
    address = models.ForeignKey(
        "clients.Address",
        on_delete=models.PROTECT,
        related_name="shipping_quotes",
    )
    destination_postal_code = models.CharField(max_length=8)
    origin_postal_code = models.CharField(max_length=8)
    composition = models.JSONField(default=list)
    fingerprint = models.CharField(max_length=64)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    packing_algorithm_version = models.CharField(max_length=32)
    packing_settings_version = models.PositiveIntegerField(default=0)
    local_boxes = models.JSONField(default=list)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(subtotal__gte=0),
                name="shipping_quote_subtotal_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="shipping_quote_fingerprint_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=("user", "expires_at"),
                name="shipping_quote_user_expiry",
            ),
        ]

    def __str__(self):
        return f"Shipping quote {self.pk}"


class ShippingQuoteOption(models.Model):
    quote = models.ForeignKey(
        ShippingQuote,
        on_delete=models.CASCADE,
        related_name="options",
    )
    service = models.ForeignKey(
        MelhorEnvioService,
        on_delete=models.PROTECT,
        related_name="quote_options",
    )
    service_external_id = models.BigIntegerField()
    company_external_id = models.BigIntegerField()
    service_name = models.CharField(max_length=255)
    company_name = models.CharField(max_length=255)
    custom_price = models.DecimalField(max_digits=12, decimal_places=2)
    original_price = models.DecimalField(max_digits=12, decimal_places=2)
    custom_delivery_time = models.PositiveIntegerField()
    original_delivery_time = models.PositiveIntegerField()
    provider_packages = models.JSONField(default=list)
    packages_link = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = (
            "custom_price",
            "custom_delivery_time",
            "service_external_id",
            "pk",
        )
        constraints = [
            models.UniqueConstraint(
                fields=("quote", "service_external_id"),
                name="shipping_quote_option_service_once",
            ),
            models.CheckConstraint(
                condition=models.Q(custom_price__gte=0),
                name="shipping_quote_option_custom_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(original_price__gte=0),
                name="shipping_quote_option_original_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(service_external_id__gte=0),
                name="shipping_quote_option_service_external_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(company_external_id__gte=0),
                name="shipping_quote_option_company_external_nonnegative",
            ),
        ]

    def __str__(self):
        return f"Shipping quote option {self.pk}"


class MelhorEnvioShipment(models.Model):
    class Environment(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox"
        PRODUCTION = "production", "Produção"

    class Status(models.TextChoices):
        CART_PREPARING = "cart_preparing", "Preparando carrinho"
        CART_FAILED = "cart_failed", "Falha no carrinho"
        CART_UNCERTAIN = "cart_uncertain", "Carrinho incerto"
        PENDING = "pending", "Pendente"
        PURCHASE_UNCERTAIN = "purchase_uncertain", "Compra incerta"
        RELEASED = "released", "Liberado"
        GENERATE_UNCERTAIN = "generate_uncertain", "Geração incerta"
        GENERATED = "generated", "Etiqueta gerada"
        RECEIVED = "received", "Recebido"
        POSTED = "posted", "Postado"
        DELIVERED = "delivered", "Entregue"
        CANCELLED = "cancelled", "Cancelado"
        UNDELIVERED = "undelivered", "Não entregue"
        PAUSED = "paused", "Pausado"
        SUSPENDED = "suspended", "Suspenso"
        EXPIRED = "expired", "Expirado"

    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="melhor_envio_shipments",
    )
    environment = models.CharField(
        max_length=16,
        choices=Environment.choices,
        default=Environment.SANDBOX,
    )
    attempt = models.PositiveIntegerField()
    volume_index = models.PositiveIntegerField()
    invoice_key = models.CharField(max_length=44, blank=True, default="")
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.CART_PREPARING,
    )
    remote_order_id = models.CharField(
        max_length=64, null=True, blank=True, unique=True
    )
    protocol = models.CharField(max_length=64, blank=True, default="")
    cart_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    purchase_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    tracking_code = models.CharField(max_length=128, blank=True, default="")
    tracking_url = models.CharField(max_length=500, blank=True, default="")
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    last_error_at = models.DateTimeField(null=True, blank=True)
    last_error_http_status = models.PositiveSmallIntegerField(
        null=True, blank=True
    )
    last_error_fields = models.JSONField(default=list, blank=True)
    status_changed_at = models.DateTimeField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(
        null=True, blank=True, db_index=True
    )
    cart_requested_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    generated_at = models.DateTimeField(null=True, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    version = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("order_id", "attempt", "volume_index")
        constraints = [
            models.UniqueConstraint(
                fields=("order", "attempt", "volume_index"),
                name="melhor_envio_shipment_order_attempt_volume_once",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "cart_preparing",
                        "cart_failed",
                        "cart_uncertain",
                        "pending",
                        "purchase_uncertain",
                        "released",
                        "generate_uncertain",
                        "generated",
                        "received",
                        "posted",
                        "delivered",
                        "cancelled",
                        "undelivered",
                        "paused",
                        "suspended",
                        "expired",
                    ]
                ),
                name="melhor_envio_shipment_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(attempt__gte=1),
                name="melhor_envio_shipment_attempt_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(volume_index__gte=0),
                name="melhor_envio_shipment_volume_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(cart_price__gte=0),
                name="melhor_envio_shipment_cart_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(purchase_price__gte=0),
                name="melhor_envio_shipment_purchase_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(remote_order_id__isnull=True)
                    | ~models.Q(remote_order_id="")
                ),
                name="melhor_envio_shipment_remote_order_nonempty",
            ),
        ]
        indexes = [
            models.Index(
                fields=("order", "attempt"),
                name="me_shipment_order_attempt",
            ),
            models.Index(
                fields=("status", "updated_at"),
                name="me_shipment_status_updated",
            ),
        ]

    def __str__(self):
        return (
            f"Melhor Envio shipment {self.pk} for order {self.order_id} "
            f"({self.status})"
        )


class MelhorEnvioWebhookEvent(models.Model):
    class ProcessingStatus(models.TextChoices):
        RECEIVED = "received", "Recebido"
        PROCESSING = "processing", "Processando"
        PROCESSED = "processed", "Processado"
        IGNORED = "ignored", "Ignorado"
        FAILED = "failed", "Falhou"

    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    dedupe_key = models.CharField(max_length=64, unique=True)
    event = models.CharField(max_length=64)
    remote_order_id = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=32, blank=True, default="")
    payload = models.JSONField(default=dict)
    processing_status = models.CharField(
        max_length=16,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.RECEIVED,
    )
    attempts = models.PositiveIntegerField(default=0)
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    received_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-received_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    processing_status__in=[
                        "received",
                        "processing",
                        "processed",
                        "ignored",
                        "failed",
                    ]
                ),
                name="melhor_envio_webhook_processing_status_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=("processing_status", "received_at"),
                name="me_webhook_status_received",
            ),
        ]

    def __str__(self):
        return f"Melhor Envio webhook {self.event} ({self.processing_status})"
