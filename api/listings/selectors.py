from django.db.models import Exists, OuterRef, Prefetch, Q
from django.utils import timezone

from categories.selectors import (
    load_category_nodes,
    public_category_nodes,
)
from products.models import ImageAsset

from .models import (
    Listing,
    ListingKitItem,
    ListingOption,
    ListingOptionChoice,
    ListingVariant,
)


def public_window_q(now=None):
    now = now or timezone.now()
    return (
        Q(state__in=(Listing.State.SCHEDULED, Listing.State.PUBLISHED))
        & Q(starts_at__lte=now)
        & (Q(ends_at__isnull=True) | Q(ends_at__gt=now))
    )


def is_publicly_eligible(listing, category_nodes=None):
    nodes = (
        category_nodes
        if category_nodes is not None
        else {node.category.pk: node for node in load_category_nodes()}
    )
    if listing.kind == Listing.Kind.SINGLE:
        if listing.product_id is None:
            return False
        if not listing.product.is_active:
            return False
        node = nodes.get(listing.product.category_id)
        return node is not None and node.effective_active
    if listing.kind != Listing.Kind.KIT or listing.kit_category_id is None:
        return False
    kit_node = nodes.get(listing.kit_category_id)
    if kit_node is None or not kit_node.effective_active:
        return False
    items = list(listing.kit_items.all()) if hasattr(
        listing, "_prefetched_objects_cache"
    ) and "kit_items" in listing._prefetched_objects_cache else list(
        listing.kit_items.select_related("variant", "variant__product")
    )
    if not items:
        return False
    for item in items:
        variant = item.variant
        product = variant.product
        if not variant.is_active or not product.is_active:
            return False
        product_node = nodes.get(product.category_id)
        if product_node is None or not product_node.effective_active:
            return False
    return True


def _gallery_prefetch():
    return Prefetch(
        "image_assets",
        queryset=ImageAsset.objects.filter(position__isnull=False).order_by(
            "position", "pk"
        ),
        to_attr="active_gallery",
    )


def _detail_queryset(queryset):
    return queryset.select_related(
        "product",
        "product__category",
        "product__image",
        "kit_category",
        "image",
    ).prefetch_related(
        _gallery_prefetch(),
        Prefetch(
            "product__image_assets",
            queryset=ImageAsset.objects.filter(position__isnull=False).order_by(
                "position", "pk"
            ),
            to_attr="active_gallery",
        ),
        Prefetch(
            "variants",
            queryset=ListingVariant.objects.select_related(
                "variant", "variant__image"
            ).order_by("sort_order", "pk"),
        ),
        Prefetch(
            "kit_items",
            queryset=ListingKitItem.objects.select_related(
                "variant",
                "variant__product",
                "variant__product__category",
            ).order_by("sort_order", "pk"),
        ),
        Prefetch(
            "options",
            queryset=ListingOption.objects.prefetch_related(
                Prefetch(
                    "choices",
                    queryset=ListingOptionChoice.objects.order_by(
                        "sort_order", "pk"
                    ),
                )
            ).order_by("sort_order", "pk"),
        ),
    )


def management_list_queryset():
    return _detail_queryset(
        Listing.objects.filter(kind=Listing.Kind.SINGLE)
    ).order_by("-created_at", "-pk")


def management_listing(listing_id):
    return _detail_queryset(
        Listing.objects.filter(
            pk=listing_id, kind=Listing.Kind.SINGLE
        )
    ).first()


def management_kit_queryset():
    return (
        Listing.objects.filter(kind=Listing.Kind.KIT)
        .select_related("kit_category", "image")
        .prefetch_related(
            _gallery_prefetch(),
            Prefetch(
                "kit_items",
                queryset=ListingKitItem.objects.select_related(
                    "variant", "variant__product"
                ).order_by("sort_order", "pk"),
            )
        )
        .order_by("-created_at", "-pk")
    )


def management_kit_listing(listing_id):
    return management_kit_queryset().filter(pk=listing_id).first()


def public_list_queryset(now=None):
    now = now or timezone.now()
    category_ids = [
        node.category.pk for node in public_category_nodes()
    ]
    if not category_ids:
        return _detail_queryset(Listing.objects.none())
    active_items = ListingKitItem.objects.filter(
        listing_id=OuterRef("pk"),
        variant__is_active=True,
        variant__product__is_active=True,
        variant__product__category_id__in=category_ids,
    )
    invalid_items = ListingKitItem.objects.filter(
        listing_id=OuterRef("pk"),
    ).exclude(
        variant__is_active=True,
        variant__product__is_active=True,
        variant__product__category_id__in=category_ids,
    )
    return (
        _detail_queryset(
            Listing.objects.annotate(
                _has_active_kit_item=Exists(active_items),
                _has_invalid_kit_item=Exists(invalid_items),
            ).filter(
                Q(
                    kind=Listing.Kind.SINGLE,
                    product__is_active=True,
                    product__category_id__in=category_ids,
                )
                | Q(
                    kind=Listing.Kind.KIT,
                    kit_category_id__in=category_ids,
                    _has_active_kit_item=True,
                    _has_invalid_kit_item=False,
                ),
                public_window_q(now),
            )
        )
    )


def public_listing_by_slug(slug):
    return _detail_queryset(
        Listing.objects.filter(slug=slug)
    ).first()


def public_listing_by_id(listing_id):
    return _detail_queryset(Listing.objects.filter(pk=listing_id)).first()
