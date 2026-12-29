import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class PaymentSettings(models.Model):
    """Versioned administrative payment policy; methods start disabled."""

    card_enabled = models.BooleanField(default=False)
    pix_enabled = models.BooleanField(default=False)
    pix_discount_percent = models.DecimalField(max_digits=7, decimal_places=4, default=0)
    max_installments = models.PositiveSmallIntegerField(default=0)
    # Historical operator declaration; it does not verify MP's buyer total.
    seller_absorbs_installments = models.BooleanField(default=False)
    # Separate, explicit authorization for the store's own buyer surcharge
    # configured in PaymentInstallmentRate. It is never MP financing interest.
    store_surcharge_enabled = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(max_installments__lte=36),
                name="payments_settings_max_installments_bounded",
            ),
            models.CheckConstraint(
                condition=Q(pix_discount_percent__gte=0, pix_discount_percent__lt=100),
                name="payments_settings_pix_discount_bounded",
            ),
            models.CheckConstraint(
                condition=(
                    Q(card_enabled=False)
                    | Q(max_installments__gte=1)
                ),
                name="payments_settings_card_requires_max",
            ),
        ]

    def __str__(self):
        return f"Payment settings v{self.version}"


class PaymentInstallmentRate(models.Model):
    """Explicit store surcharge per installment (never MP financing interest)."""

    settings = models.ForeignKey(
        PaymentSettings,
        on_delete=models.CASCADE,
        related_name="installment_rates",
    )
    installments = models.PositiveSmallIntegerField()
    rate_percent = models.DecimalField(max_digits=7, decimal_places=4)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("installments",)
        constraints = [
            models.UniqueConstraint(
                fields=("settings", "installments"),
                name="payments_rate_installment_once",
            ),
            models.CheckConstraint(
                condition=Q(installments__gte=1, installments__lte=36),
                name="payments_rate_installment_bounded",
            ),
            models.CheckConstraint(
                condition=Q(rate_percent__gte=0),
                name="payments_rate_nonnegative",
            ),
        ]

    def __str__(self):
        return f"{self.installments}x {self.rate_percent}%"


class PaymentAttempt(models.Model):
    class Method(models.TextChoices):
        PIX = "pix", "Pix"
        CARD = "card", "Cartão de crédito"

    class Status(models.TextChoices):
        PREPARING = "preparing", "Preparando"
        PENDING = "pending", "Pendente"
        ACTION_REQUIRED = "action_required", "Ação necessária"
        APPROVED = "approved", "Aprovado"
        DECLINED = "declined", "Recusado"
        CANCELLED = "cancelled", "Cancelado"
        EXPIRED = "expired", "Expirado"
        UNCERTAIN = "uncertain", "Inconclusivo"

    class Environment(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox"
        PRODUCTION = "production", "Produção"

    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="payment_attempts",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_attempts",
    )
    method = models.CharField(max_length=8, choices=Method.choices)
    operation_id = models.UUIDField()
    intent_signature = models.CharField(max_length=64)
    reference = models.CharField(max_length=64, unique=True)
    provider_idempotency_key = models.CharField(max_length=64, unique=True)
    provider_order_id = models.CharField(
        max_length=128, null=True, blank=True, db_index=True
    )
    provider_transaction_id = models.CharField(
        max_length=128, null=True, blank=True
    )
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.PREPARING,
        db_index=True,
    )
    base_amount = models.DecimalField(max_digits=12, decimal_places=2)
    rate_percent = models.DecimalField(max_digits=7, decimal_places=4, default=0)
    surcharge_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0
    )
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    installment_amount = models.DecimalField(max_digits=12, decimal_places=2)
    installments = models.PositiveSmallIntegerField(default=1)
    settings_version = models.PositiveIntegerField()
    environment = models.CharField(
        max_length=16, choices=Environment.choices, default=Environment.SANDBOX
    )
    credential_fingerprint = models.CharField(max_length=64)
    provider_account_id = models.CharField(max_length=64, blank=True, default="")
    card_brand = models.CharField(max_length=32, blank=True, default="")
    failure_code = models.CharField(max_length=64, blank=True, default="")
    evidence = models.JSONField(default=dict, blank=True)
    preparing_until = models.DateTimeField(null=True, blank=True)
    hold_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    remote_expires_at = models.DateTimeField(null=True, blank=True)
    challenge_started_at = models.DateTimeField(null=True, blank=True)
    action_required_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    reconcile_attempts = models.PositiveSmallIntegerField(default=0)
    last_reconciled_at = models.DateTimeField(null=True, blank=True)
    post_approval_checks = models.PositiveIntegerField(default=0)
    post_approval_failures = models.PositiveIntegerField(default=0)
    post_approval_last_error = models.CharField(
        max_length=64, blank=True, default=""
    )
    post_approval_checked_at = models.DateTimeField(
        null=True, blank=True, db_index=True
    )
    post_approval_next_check_at = models.DateTimeField(
        null=True, blank=True, db_index=True
    )
    post_approval_alerted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("user", "operation_id"),
                name="payments_attempt_user_operation_once",
            ),
            models.CheckConstraint(
                condition=Q(method__in=("pix", "card")),
                name="payments_attempt_method_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    status__in=(
                        "preparing",
                        "pending",
                        "action_required",
                        "approved",
                        "declined",
                        "cancelled",
                        "expired",
                        "uncertain",
                    )
                ),
                name="payments_attempt_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(environment__in=("sandbox", "production")),
                name="payments_attempt_environment_valid",
            ),
            models.CheckConstraint(
                condition=Q(base_amount__gte=0, total_amount__gte=0),
                name="payments_attempt_amounts_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(total_amount=models.F("base_amount") + models.F("surcharge_amount")),
                name="payments_attempt_total_is_sum",
            ),
            models.CheckConstraint(
                condition=Q(installments__gte=1, installments__lte=36),
                name="payments_attempt_installments_bounded",
            ),
            models.CheckConstraint(
                condition=Q(rate_percent__gte=0),
                name="payments_attempt_rate_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(intent_signature__regex=r"^[0-9a-f]{64}$"),
                name="payments_attempt_signature_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=("order", "status"),
                name="payments_attempt_order_status",
            ),
            models.Index(
                fields=("status", "last_reconciled_at"),
                name="payments_attempt_reconcile",
            ),
        ]

    def __str__(self):
        return f"Payment attempt {self.pk} ({self.method}/{self.status})"


class PaymentOperationRecovery(models.Model):
    class State(models.TextChoices):
        OBSERVING = "observing", "Em observação"
        CLOSED = "closed", "Encerrada"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payment_operation_recoveries",
    )
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="payment_operation_recoveries",
    )
    operation_id = models.UUIDField()
    state = models.CharField(
        max_length=16, choices=State.choices, default=State.OBSERVING
    )
    first_observed_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("user", "order", "operation_id"),
                name="payments_operation_recovery_once",
            ),
            models.CheckConstraint(
                condition=Q(state__in=("observing", "closed")),
                name="payments_operation_recovery_state_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=("order", "operation_id"),
                name="payments_op_recovery_lookup",
            ),
        ]

    def __str__(self):
        return f"Payment operation recovery {self.operation_id} ({self.state})"


class PaymentIncident(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Aberto"
        RESOLVED = "resolved", "Resolvido"

    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    dedupe_key = models.CharField(max_length=64, unique=True)
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.PROTECT,
        related_name="payment_incidents",
    )
    attempt = models.ForeignKey(
        PaymentAttempt,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="incidents",
    )
    kind = models.CharField(max_length=48)
    detail_code = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.OPEN
    )
    evidence = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=("open", "resolved")),
                name="payments_incident_status_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=("status", "-created_at"),
                name="payments_incident_open",
            ),
            models.Index(
                fields=("order", "-created_at"),
                name="payments_incident_order",
            ),
        ]

    def __str__(self):
        return f"Payment incident {self.kind} ({self.status})"


class PaymentWebhookEvent(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Recebido"
        QUEUED = "queued", "Enfileirado"
        PROCESSED = "processed", "Processado"
        IGNORED = "ignored", "Ignorado"
        FAILED = "failed", "Falhou"

    id = models.UUIDField(
        primary_key=True, default=uuid.uuid4, editable=False
    )
    dedupe_key = models.CharField(max_length=64, unique=True)
    provider_order_id = models.CharField(max_length=128, blank=True, default="")
    external_reference = models.CharField(max_length=64, blank=True, default="")
    action = models.CharField(max_length=64, blank=True, default="")
    provider_status = models.CharField(max_length=32, blank=True, default="")
    provider_status_detail = models.CharField(
        max_length=64, blank=True, default=""
    )
    attempt = models.ForeignKey(
        PaymentAttempt,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="webhook_events",
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.RECEIVED
    )
    payload_sanitized = models.JSONField(default=dict, blank=True)
    request_id_hash = models.CharField(max_length=64, blank=True, default="")
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    next_attempt_at = models.DateTimeField(null=True, blank=True, db_index=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-received_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=(
                        "received",
                        "queued",
                        "processed",
                        "ignored",
                        "failed",
                    )
                ),
                name="payments_webhook_status_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=("status", "received_at"),
                name="payments_webhook_status",
            ),
        ]

    def __str__(self):
        return f"Webhook {self.provider_order_id or self.pk} ({self.status})"
