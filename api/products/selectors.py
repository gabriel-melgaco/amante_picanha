from django.db.models import Count, Prefetch

from categories.selectors import category_node, load_category_nodes

from .models import ImageAsset, Product, StockMovement, Variant


def _gallery_prefetch():
    return Prefetch(
        "image_assets",
        queryset=ImageAsset.objects.filter(position__isnull=False).order_by(
            "position", "pk"
        ),
        to_attr="active_gallery",
    )


def product_list_queryset():
    return (
        Product.objects.select_related("category", "image")
        .prefetch_related(_gallery_prefetch())
        .annotate(variant_count=Count("variants", distinct=True))
        .order_by("name", "pk")
    )


def product_detail(product_id):
    return (
        Product.objects.select_related("category", "image")
        .prefetch_related(
            _gallery_prefetch(),
            Prefetch(
                "variants",
                queryset=Variant.objects.select_related("image").order_by(
                    "sku", "pk"
                ),
            ),
        )
        .filter(pk=product_id)
        .first()
    )


def variant_detail(product_id, variant_id):
    return (
        Variant.objects.select_related("product", "image")
        .filter(pk=variant_id, product_id=product_id)
        .first()
    )


def movement_queryset(product_id, variant_id):
    return (
        StockMovement.objects.select_related("operator")
        .filter(variant_id=variant_id, variant__product_id=product_id)
        .order_by("-created_at", "-pk")
    )


def category_map():
    return {node.category.pk: node for node in load_category_nodes()}


def product_category_node(product, nodes=None):
    nodes = nodes if nodes is not None else category_map()
    return nodes.get(product.category_id) or category_node(product.category_id)
