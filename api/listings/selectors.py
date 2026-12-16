from django.db.models import Prefetch, Q
from django.utils import timezone

from categories.selectors import category_node, public_category_nodes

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


def is_publicly_eligible(listing):
    if (
        listing.kind != Listing.Kind.SINGLE
        or listing.product_id is None
    ):
        return False
    if not listing.product.is_active:
        return False
    node = category_node(listing.product.category_id)
    return node is not None and node.effective_active


def _detail_queryset(queryset):
    return queryset.select_related(
        "product", "product__category", "product__image"
    ).prefetch_related(
        Prefetch(
            "variants",
            queryset=ListingVariant.objects.select_related(
                "variant", "variant__image"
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
        .select_related("kit_category")
        .prefetch_related(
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
    return _detail_queryset(
        Listing.objects.filter(
            public_window_q(now),
            kind=Listing.Kind.SINGLE,
            product__is_active=True,
            product__category_id__in=category_ids,
        )
    )


def public_listing_by_slug(slug):
    return _detail_queryset(
        Listing.objects.filter(
            slug=slug, kind=Listing.Kind.SINGLE
        )
    ).first()
