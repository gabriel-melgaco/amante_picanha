from django.db import IntegrityError, models

from products.models import BASE_PRICE_DECIMAL_PLACES, BASE_PRICE_MAX_DIGITS


class Listing(models.Model):
    """A campaign for one product or a closed kit draft.

    ``slug`` is stable: it is generated once and never rewritten when the
    title/product is renamed, so public URLs keep working.
    """

    class Kind(models.TextChoices):
        SINGLE = "single", "Anúncio individual"
        KIT = "kit", "Kit"

    class State(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        SCHEDULED = "scheduled", "Agendado"
        PUBLISHED = "published", "Publicado"
        PAUSED = "paused", "Pausado"
        ENDED = "ended", "Encerrado"

    kind = models.CharField(
        max_length=12,
        choices=Kind.choices,
        default=Kind.SINGLE,
    )
    product = models.ForeignKey(
        "products.Product",
        on_delete=models.PROTECT,
        related_name="listings",
        null=True,
        blank=True,
    )
    # Kit-only identity and manual price. Kept NULL on individual listings.
    kit_title = models.CharField(max_length=120, null=True, blank=True)
    kit_description = models.TextField(null=True, blank=True)
    kit_category = models.ForeignKey(
        "categories.Category",
        on_delete=models.PROTECT,
        related_name="kit_listings",
        null=True,
        blank=True,
    )
    kit_price = models.DecimalField(
        max_digits=BASE_PRICE_MAX_DIGITS,
        decimal_places=BASE_PRICE_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    # Kit-only physical profile for the assembled, protected kit.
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
    image = models.ForeignKey(
        "products.ImageAsset",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    slug = models.SlugField(max_length=160, unique=True)
    # Legacy mirror of the create receipt (authority is ListingOperation).
    operation_id = models.UUIDField(null=True, blank=True)
    # Optimistic lock for administrative edits (expected_version).
    version = models.PositiveIntegerField(default=0)
    state = models.CharField(
        max_length=12, choices=State.choices, default=State.DRAFT
    )
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    # When the campaign was scheduled/published (administrative activation).
    published_at = models.DateTimeField(null=True, blank=True)
    # When the campaign first became effectively public (eligible inside its
    # window). Scheduling or pausing before that never creates history.
    exposed_at = models.DateTimeField(null=True, blank=True)
    featured = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "-published_at", "pk")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(starts_at__isnull=True)
                    | models.Q(ends_at__isnull=True)
                    | models.Q(ends_at__gt=models.F("starts_at"))
                ),
                name="listings_window_ordered",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=("single", "kit")),
                name="listings_kind_valid",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(kind="single")
                    | (
                        models.Q(product__isnull=False)
                        & models.Q(kit_title__isnull=True)
                        & models.Q(kit_description__isnull=True)
                        & models.Q(kit_category__isnull=True)
                        & models.Q(kit_price__isnull=True)
                        & models.Q(image__isnull=True)
                    )
                ),
                name="listings_single_shape",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(kind="kit")
                    | (
                        models.Q(product__isnull=True)
                        & models.Q(kit_title__isnull=False)
                        & ~models.Q(kit_title="")
                        & models.Q(kit_description__isnull=False)
                        & models.Q(kit_category__isnull=False)
                        & models.Q(kit_price__isnull=False)
                        & models.Q(kit_price__gt=0)
                    )
                ),
                name="listings_kit_shape",
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(kind="single")
                    | (
                        models.Q(shipping_weight_kg__isnull=True)
                        & models.Q(shipping_length_cm__isnull=True)
                        & models.Q(shipping_width_cm__isnull=True)
                        & models.Q(shipping_height_cm__isnull=True)
                        & models.Q(shipping_profile_updated_at__isnull=True)
                    )
                ),
                name="listings_single_no_shipping_profile",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_weight_kg__isnull=True)
                    | models.Q(shipping_weight_kg__gt=0)
                ),
                name="listings_shipping_weight_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_length_cm__isnull=True)
                    | models.Q(shipping_length_cm__gt=0)
                ),
                name="listings_shipping_length_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_width_cm__isnull=True)
                    | models.Q(shipping_width_cm__gt=0)
                ),
                name="listings_shipping_width_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(shipping_height_cm__isnull=True)
                    | models.Q(shipping_height_cm__gt=0)
                ),
                name="listings_shipping_height_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=("product", "state"),
                name="listings_product_state",
            ),
            models.Index(
                fields=("state", "starts_at", "ends_at"),
                name="listings_public_window",
            ),
            models.Index(
                fields=("featured", "sort_order"),
                name="listings_featured_order",
            ),
            models.Index(
                fields=("kind", "state"),
                name="listings_kind_state",
            ),
        ]

    def __str__(self):
        return self.slug


class ListingVariant(models.Model):
    listing = models.ForeignKey(
        Listing, on_delete=models.CASCADE, related_name="variants"
    )
    variant = models.ForeignKey(
        "products.Variant",
        on_delete=models.PROTECT,
        related_name="listing_entries",
    )
    sort_order = models.PositiveIntegerField(default=0)
    offer_price = models.DecimalField(
        max_digits=BASE_PRICE_MAX_DIGITS,
        decimal_places=BASE_PRICE_DECIMAL_PLACES,
        null=True,
        blank=True,
    )
    # NULL means unlimited. Confirmed orders consume it and cancellations
    # return it in the checkout phase; nothing consumes it yet.
    commercial_limit = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("listing", "variant"),
                name="listings_variant_once_per_listing",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(offer_price__isnull=True)
                    | models.Q(offer_price__gt=0)
                ),
                name="listings_variant_offer_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(commercial_limit__isnull=True)
                    | models.Q(commercial_limit__gte=1)
                ),
                name="listings_variant_limit_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=("variant", "listing"),
                name="listings_variant_lookup",
            ),
        ]

    def __str__(self):
        return f"{self.listing_id}:{self.variant_id}"

    def save(self, *args, **kwargs):
        # Migration 0006 trigger also enforces this for bulk/queryset/SQL writes.
        if self.listing_id is not None:
            kind = (
                Listing.objects.filter(pk=self.listing_id)
                .values_list("kind", flat=True)
                .first()
            )
            if kind != Listing.Kind.SINGLE:
                raise IntegrityError(
                    "ListingVariant requires a single listing."
                )
        return super().save(*args, **kwargs)


class ListingKitItem(models.Model):
    """One fixed component of a closed kit draft."""

    listing = models.ForeignKey(
        Listing, on_delete=models.CASCADE, related_name="kit_items"
    )
    variant = models.ForeignKey(
        "products.Variant",
        on_delete=models.PROTECT,
        related_name="kit_item_entries",
    )
    quantity = models.PositiveIntegerField()
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("listing", "variant"),
                name="listings_kit_item_once",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name="listings_kit_item_quantity_positive",
            ),
        ]
        indexes = [
            models.Index(
                fields=("variant", "listing"),
                name="listings_kit_item_variant",
            ),
        ]

    def __str__(self):
        return f"{self.listing_id}:{self.variant_id}x{self.quantity}"

    def save(self, *args, **kwargs):
        # Migration 0006 trigger also enforces the parent kind on bypasses.
        if (
            not isinstance(self.quantity, int)
            or isinstance(self.quantity, bool)
            or not 1 <= self.quantity <= 2**31 - 1
        ):
            raise IntegrityError(
                "ListingKitItem quantity must be a positive integer."
            )
        if self.listing_id is not None:
            kind = (
                Listing.objects.filter(pk=self.listing_id)
                .values_list("kind", flat=True)
                .first()
            )
            if kind != Listing.Kind.KIT:
                raise IntegrityError("ListingKitItem requires a kit listing.")
        return super().save(*args, **kwargs)


class ListingOperation(models.Model):
    """Receipt for a transition retried after a lost response."""

    listing = models.ForeignKey(
        Listing, on_delete=models.CASCADE, related_name="operations"
    )
    operation_id = models.UUIDField(unique=True)
    action = models.CharField(max_length=12)
    # SHA-256 of the normalized intent (target, action, payload, base version).
    # NULL marks a legacy receipt whose equivalence cannot be proven.
    intent_signature = models.CharField(max_length=64, null=True, blank=True)
    resulting_version = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = [
            models.Index(
                fields=("listing", "action"),
                name="listings_operation_listing",
            ),
        ]

    def __str__(self):
        return f"{self.listing_id}:{self.action}"


class ListingOption(models.Model):
    class Kind(models.TextChoices):
        SINGLE_CHOICE = "single_choice", "Escolha única"
        FREE_TEXT = "free_text", "Texto livre"

    listing = models.ForeignKey(
        Listing, on_delete=models.CASCADE, related_name="options"
    )
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    required = models.BooleanField(default=False)
    # Response budget for free text; always null for single choice.
    max_length = models.PositiveIntegerField(null=True, blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("sort_order", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("listing", "name"),
                name="listings_option_name_once",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(max_length__isnull=True)
                    | models.Q(max_length__gte=1)
                ),
                name="listings_option_max_length_positive",
            ),
        ]

    def __str__(self):
        return f"{self.listing_id}:{self.name}"


class ListingOptionChoice(models.Model):
    option = models.ForeignKey(
        ListingOption, on_delete=models.CASCADE, related_name="choices"
    )
    label = models.CharField(max_length=80)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("sort_order", "pk")
        constraints = [
            models.UniqueConstraint(
                fields=("option", "label"),
                name="listings_choice_label_once",
            ),
        ]

    def __str__(self):
        return self.label
