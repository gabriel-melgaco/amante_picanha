from django.conf import settings
from django.db import models

# Base price contract: up to R$ 9.999.999.999,99 (12 digits, 2 decimals).
BASE_PRICE_MAX_DIGITS = 12
BASE_PRICE_DECIMAL_PLACES = 2


class Product(models.Model):
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    category = models.ForeignKey(
        "categories.Category",
        on_delete=models.PROTECT,
        related_name="products",
    )
    image = models.ForeignKey(
        "products.ImageAsset",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name", "pk")
        indexes = [
            models.Index(
                fields=("category", "is_active"),
                name="products_product_category",
            ),
            models.Index(
                fields=("is_active", "name"),
                name="products_product_active",
            ),
        ]

    def __str__(self):
        return self.name


class Variant(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="variants",
    )
    sku = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=80)
    attributes = models.JSONField(default=dict, blank=True)
    # Nullable on purpose: existing rows and new drafts have no invented price.
    base_price = models.DecimalField(
        max_digits=BASE_PRICE_MAX_DIGITS,
        decimal_places=BASE_PRICE_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    image = models.ForeignKey(
        "products.ImageAsset",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    # Protected shipping profile for one sellable unit (not the bare knife).
    shipping_weight_kg = models.DecimalField(
        max_digits=8,
        decimal_places=3,
        null=True,
        blank=True,
    )
    shipping_length_cm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
    )
    shipping_width_cm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
    )
    shipping_height_cm = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
    )
    shipping_profile_updated_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    stock_quantity = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sku", "pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(stock_quantity__gte=0),
                name="products_variant_stock_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(base_price__isnull=True)
                    | models.Q(base_price__gt=0)
                ),
                name="products_variant_base_price_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_weight_kg__isnull=True)
                    | models.Q(shipping_weight_kg__gt=0)
                ),
                name="products_variant_shipping_weight_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_length_cm__isnull=True)
                    | models.Q(shipping_length_cm__gt=0)
                ),
                name="products_variant_shipping_length_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_width_cm__isnull=True)
                    | models.Q(shipping_width_cm__gt=0)
                ),
                name="products_variant_shipping_width_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_height_cm__isnull=True)
                    | models.Q(shipping_height_cm__gt=0)
                ),
                name="products_variant_shipping_height_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=("product", "is_active"),
                name="products_variant_product",
            ),
        ]

    def __str__(self):
        return self.sku


class ImageAsset(models.Model):
    """A stored image. The current owner points at it from Product/Variant.

    Old assets keep their ownership row after replacement, so the previous
    file is never silently destroyed or forgotten.
    """

    operation_id = models.UUIDField(unique=True)
    # Non-null position marks an active photo in the owner's gallery.
    position = models.PositiveIntegerField(null=True, blank=True)
    product = models.ForeignKey(
        Product,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="image_assets",
    )
    variant = models.ForeignKey(
        Variant,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="image_assets",
    )
    kit = models.ForeignKey(
        "listings.Listing",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="image_assets",
    )
    storage_key = models.CharField(max_length=255, unique=True)
    content_type = models.CharField(max_length=40)
    byte_size = models.PositiveIntegerField()
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=~(
                    (
                        models.Q(product__isnull=False)
                        & models.Q(variant__isnull=False)
                    )
                    | (
                        models.Q(product__isnull=False)
                        & models.Q(kit__isnull=False)
                    )
                    | (
                        models.Q(variant__isnull=False)
                        & models.Q(kit__isnull=False)
                    )
                ),
                name="products_image_single_owner",
            ),
        ]

    def __str__(self):
        return self.storage_key


class StockMovement(models.Model):
    class Type(models.TextChoices):
        IN = "in", "Entrada"
        OUT = "out", "Saída"
        ADJUST = "adjust", "Ajuste"

    class Origin(models.TextChoices):
        MANUAL = "manual", "Manual"
        ORDER_PAYMENT = "order_payment", "Pagamento confirmado"

    variant = models.ForeignKey(
        Variant,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    movement_type = models.CharField(max_length=10, choices=Type.choices)
    quantity = models.PositiveIntegerField()
    delta = models.IntegerField()
    previous_balance = models.PositiveIntegerField()
    resulting_balance = models.PositiveIntegerField()
    reason = models.CharField(max_length=500)
    # Automatic order consumption has no human operator; manual movements
    # always require one.
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="stock_movements",
        null=True,
        blank=True,
    )
    origin = models.CharField(
        max_length=24,
        choices=Origin.choices,
        default=Origin.MANUAL,
    )
    # Unique reservation correlation for automatic consumption (no FK to
    # orders to keep migration dependencies acyclic).
    reservation_id = models.BigIntegerField(null=True, blank=True, unique=True)
    operation_id = models.UUIDField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(delta=0),
                name="products_movement_nonzero_delta",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="products_movement_positive_quantity",
            ),
            models.CheckConstraint(
                condition=models.Q(previous_balance__gte=0),
                name="products_movement_previous_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(resulting_balance__gte=0),
                name="products_movement_resulting_nonnegative",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        origin="manual",
                        operator__isnull=False,
                        reservation_id__isnull=True,
                    )
                    | models.Q(
                        origin="order_payment",
                        operator__isnull=True,
                        reservation_id__isnull=False,
                    )
                ),
                name="products_movement_origin_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=("variant", "-created_at"),
                name="products_movement_variant_time",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Stock movements are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Stock movements are immutable.")

    def __str__(self):
        return f"{self.variant_id}:{self.delta:+d}"
