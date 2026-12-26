import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Order(models.Model):
    """Contracted local order; payment and stock consumption are future phases."""

    class Status(models.TextChoices):
        AWAITING_PAYMENT = "awaiting_payment", "Aguardando pagamento"
        PAID = "paid", "Pago"
        EXPIRED = "expired", "Expirado"
        CANCELLED = "cancelled", "Cancelado"

    class FulfillmentMethod(models.TextChoices):
        CARRIER_DELIVERY = "carrier_delivery", "Entrega por transportadora"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    quote = models.ForeignKey(
        "shipping.ShippingQuote",
        on_delete=models.PROTECT,
        related_name="orders",
    )
    quote_option = models.ForeignKey(
        "shipping.ShippingQuoteOption",
        on_delete=models.PROTECT,
        related_name="orders",
    )
    address = models.ForeignKey(
        "clients.Address",
        on_delete=models.PROTECT,
        related_name="orders",
    )
    status = models.CharField(
        max_length=32,
        choices=Status.choices,
        default=Status.AWAITING_PAYMENT,
    )
    fulfillment_method = models.CharField(
        max_length=32,
        choices=FulfillmentMethod.choices,
        default=FulfillmentMethod.CARRIER_DELIVERY,
    )
    buyer_snapshot = models.JSONField(default=dict)
    address_snapshot = models.JSONField(default=dict)
    service_snapshot = models.JSONField(default=dict)
    local_boxes_snapshot = models.JSONField(default=list)
    provider_packages_snapshot = models.JSONField(default=list)
    packages_link_snapshot = models.JSONField(default=dict)
    quote_fingerprint = models.CharField(max_length=64)
    packing_algorithm_version = models.CharField(max_length=32)
    packing_settings_version = models.PositiveIntegerField(default=0)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    shipping_amount = models.DecimalField(max_digits=12, decimal_places=2)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    reservation_expires_at = models.DateTimeField(db_index=True)
    # Extensions live outside the contracted snapshot; reservation_expires_at
    # above remains the immutable original deadline.
    payment_hold_until = models.DateTimeField(
        null=True, blank=True, db_index=True
    )
    payment_review_required = models.BooleanField(default=False)
    payment_review_reason = models.CharField(
        max_length=64, blank=True, default=""
    )
    paid_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    MUTABLE_FIELDS = frozenset(
        {
            "status",
            "expired_at",
            "cancelled_at",
            "paid_at",
            "payment_hold_until",
            "payment_review_required",
            "payment_review_reason",
            "updated_at",
        }
    )

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=(
                        "awaiting_payment",
                        "paid",
                        "expired",
                        "cancelled",
                    )
                ),
                name="orders_order_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(fulfillment_method="carrier_delivery"),
                name="orders_order_fulfillment_carrier_delivery",
            ),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0),
                name="orders_order_subtotal_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(shipping_amount__gte=0),
                name="orders_order_shipping_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(total__gte=0),
                name="orders_order_total_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(total=models.F("subtotal") + models.F("shipping_amount")),
                name="orders_order_total_is_sum",
            ),
            models.CheckConstraint(
                condition=Q(quote_fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="orders_order_fingerprint_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=("user", "-created_at"),
                name="orders_order_user_created",
            ),
            models.Index(
                fields=("status", "reservation_expires_at"),
                name="orders_order_expiry",
            ),
            models.Index(
                fields=("created_at",),
                name="orders_order_created",
            ),
        ]

    def __str__(self):
        return f"Order {self.pk} ({self.status})"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                if set(update_fields) - self.MUTABLE_FIELDS:
                    raise ValueError("Order contract fields are immutable.")
            else:
                tracked = tuple(
                    field.name
                    for field in self._meta.concrete_fields
                    if field.name not in self.MUTABLE_FIELDS
                )
                stored = (
                    type(self)
                    .objects.filter(pk=self.pk)
                    .values(*tracked)
                    .first()
                )
                if stored is not None and any(
                    getattr(self, field) != stored[field]
                    for field in tracked
                    if field not in ("id", "created_at")
                ):
                    raise ValueError("Order contract fields are immutable.")
        return super().save(*args, **kwargs)


class OrderItem(models.Model):
    class Kind(models.TextChoices):
        SINGLE = "single", "Anúncio individual"
        KIT = "kit", "Kit"

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="items"
    )
    sort_order = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    listing_id = models.BigIntegerField()
    variant = models.ForeignKey(
        "products.Variant",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="order_items",
    )
    listing_variant = models.ForeignKey(
        "listings.ListingVariant",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="order_items",
    )
    name = models.CharField(max_length=255)
    sku = models.CharField(max_length=64, blank=True, default="")
    variant_label = models.CharField(max_length=80, blank=True, default="")
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    total_price = models.DecimalField(max_digits=12, decimal_places=2)
    options = models.JSONField(default=list)
    physical_snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("order_id", "sort_order", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=("single", "kit")),
                name="orders_item_kind_valid",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="orders_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gt=0),
                name="orders_item_unit_price_positive",
            ),
            models.CheckConstraint(
                condition=Q(total_price__gte=0),
                name="orders_item_total_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        kind="single",
                        variant__isnull=False,
                        listing_variant__isnull=False,
                    )
                    | Q(
                        kind="kit",
                        variant__isnull=True,
                        listing_variant__isnull=True,
                    )
                ),
                name="orders_item_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=("order", "sort_order"),
                name="orders_item_order_sort",
            ),
            models.Index(
                fields=("listing_id", "variant"),
                name="orders_item_historical",
            ),
        ]

    def __str__(self):
        return f"Order item {self.pk} of order {self.order_id}"


class OrderItemComponent(models.Model):
    order_item = models.ForeignKey(
        OrderItem, on_delete=models.CASCADE, related_name="components"
    )
    variant = models.ForeignKey(
        "products.Variant",
        on_delete=models.PROTECT,
        related_name="order_item_components",
    )
    product_id = models.BigIntegerField()
    product_name = models.CharField(max_length=120)
    sku = models.CharField(max_length=64)
    variant_label = models.CharField(max_length=80)
    # Units of this component consumed by one unit of the kit.
    quantity = models.PositiveIntegerField()

    class Meta:
        ordering = ("order_item_id", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("order_item", "variant"),
                name="orders_item_component_once",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="orders_item_component_quantity_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=("variant", "order_item"),
                name="orders_item_component_variant",
            ),
        ]

    def __str__(self):
        return f"Order component {self.pk} of item {self.order_item_id}"


class StockReservation(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Ativa"
        RELEASED = "released", "Liberada"
        CONSUMED = "consumed", "Consumida"

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="stock_reservations"
    )
    order_item = models.ForeignKey(
        OrderItem, on_delete=models.CASCADE, related_name="stock_reservations"
    )
    component = models.ForeignKey(
        OrderItemComponent,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="stock_reservations",
    )
    variant = models.ForeignKey(
        "products.Variant",
        on_delete=models.PROTECT,
        related_name="stock_reservations",
    )
    quantity = models.PositiveIntegerField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    expires_at = models.DateTimeField(db_index=True)
    released_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("order_id", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="orders_stock_reservation_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("active", "released", "consumed")),
                name="orders_stock_reservation_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="active",
                        released_at__isnull=True,
                        consumed_at__isnull=True,
                    )
                    | Q(
                        status="released",
                        released_at__isnull=False,
                        consumed_at__isnull=True,
                    )
                    | Q(
                        status="consumed",
                        released_at__isnull=True,
                        consumed_at__isnull=False,
                    )
                ),
                name="orders_stock_reservation_release_shape",
            ),
            models.UniqueConstraint(
                fields=("order_item",),
                condition=Q(component__isnull=True),
                name="orders_stock_reservation_item_once",
            ),
            models.UniqueConstraint(
                fields=("order_item", "component"),
                condition=Q(component__isnull=False),
                name="orders_stock_reservation_component_once",
            ),
        ]
        indexes = [
            models.Index(
                fields=("variant", "status", "expires_at"),
                name="orders_stock_active_idx",
            ),
            models.Index(
                fields=("order", "status"),
                name="orders_stock_order_idx",
            ),
        ]

    def __str__(self):
        return f"Stock reservation {self.pk} for order {self.order_id}"


class CommercialLimitReservation(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Ativa"
        RELEASED = "released", "Liberada"
        CONSUMED = "consumed", "Consumida"

    order = models.ForeignKey(
        Order, on_delete=models.CASCADE, related_name="commercial_reservations"
    )
    order_item = models.ForeignKey(
        OrderItem, on_delete=models.CASCADE, related_name="commercial_reservations"
    )
    listing_variant = models.ForeignKey(
        "listings.ListingVariant",
        on_delete=models.PROTECT,
        related_name="commercial_reservations",
    )
    quantity = models.PositiveIntegerField()
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    expires_at = models.DateTimeField(db_index=True)
    released_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("order_id", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="orders_commercial_reservation_quantity_positive",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("active", "released", "consumed")),
                name="orders_commercial_reservation_status_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="active",
                        released_at__isnull=True,
                        consumed_at__isnull=True,
                    )
                    | Q(
                        status="released",
                        released_at__isnull=False,
                        consumed_at__isnull=True,
                    )
                    | Q(
                        status="consumed",
                        released_at__isnull=True,
                        consumed_at__isnull=False,
                    )
                ),
                name="orders_commercial_reservation_release_shape",
            ),
            models.UniqueConstraint(
                fields=("order_item",),
                name="orders_commercial_reservation_item_once",
            ),
        ]
        indexes = [
            models.Index(
                fields=("listing_variant", "status", "expires_at"),
                name="orders_comm_active_idx",
            ),
            models.Index(
                fields=("order", "status"),
                name="orders_comm_order_idx",
            ),
        ]

    def __str__(self):
        return f"Commercial reservation {self.pk} for order {self.order_id}"


class OrderOperation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        COMPLETED = "completed", "Concluída"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="order_operations",
    )
    operation_id = models.UUIDField()
    intent_signature = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    order = models.OneToOneField(
        Order,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="operation",
    )
    lease_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("user", "operation_id"),
                name="orders_operation_user_once",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("pending", "completed")),
                name="orders_operation_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(intent_signature__regex=r"^[0-9a-f]{64}$"),
                name="orders_operation_signature_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=("status", "lease_expires_at"),
                name="orders_operation_lease",
            ),
        ]

    def __str__(self):
        return f"Order operation {self.operation_id} ({self.status})"


class OrderEmailNotification(models.Model):
    class Kind(models.TextChoices):
        CREATED = "order_created", "Pedido criado"
        PAID = "order_paid", "Pagamento confirmado"
        POSTED = "order_posted", "Pedido postado"
        DELIVERED = "order_delivered", "Pedido entregue"

    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        SENT = "sent", "Enviado"
        FAILED = "failed", "Falhou"

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="email_notifications",
    )
    kind = models.CharField(max_length=24, choices=Kind.choices)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    attempts = models.PositiveIntegerField(default=0)
    last_error_code = models.CharField(max_length=64, blank=True, default="")
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("order", "kind"),
                name="orders_email_order_kind_once",
            ),
            models.CheckConstraint(
                condition=Q(
                    kind__in=(
                        "order_created",
                        "order_paid",
                        "order_posted",
                        "order_delivered",
                    )
                ),
                name="orders_email_kind_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("pending", "sent", "failed")),
                name="orders_email_status_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=("status", "created_at"),
                name="orders_email_pending_idx",
            ),
        ]

    def __str__(self):
        return f"Order email {self.kind} for {self.order_id} ({self.status})"
