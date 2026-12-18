from django.conf import settings

from .models import ImageAsset


def max_gallery_images():
    return int(getattr(settings, "PRODUCTS_GALLERY_MAX_IMAGES", 8))


def gallery_limit_fields():
    return {"image": [f"Envie no máximo {max_gallery_images()} fotos."]}


def owner_lookup(owner):
    if getattr(owner, "kind", None) == "kit":
        return {"kit_id": owner.pk}
    return {"product_id": owner.pk}


def active_gallery_assets(owner):
    return list(
        ImageAsset.objects.filter(
            **owner_lookup(owner), position__isnull=False
        ).order_by("position", "pk")
    )


def active_gallery_count(owner):
    return ImageAsset.objects.filter(
        **owner_lookup(owner), position__isnull=False
    ).count()


def _save_positions(assets, start=0):
    for index, asset in enumerate(assets, start=start):
        if asset.position != index:
            asset.position = index
            asset.save(update_fields=["position"])


def _save_cover(owner, cover):
    owner.image = cover
    owner.save(update_fields=["image", "updated_at"])


def prepend_gallery_image(owner, asset):
    existing = [
        item
        for item in active_gallery_assets(owner)
        if item.pk != asset.pk
    ]
    _save_positions(existing, start=1)
    asset.position = 0
    asset.save(update_fields=["position"])
    _save_cover(owner, asset)


def append_gallery_image(owner, asset):
    existing = [
        item
        for item in active_gallery_assets(owner)
        if item.pk != asset.pk
    ]
    asset.position = len(existing)
    asset.save(update_fields=["position"])
    if owner.image_id is None:
        _save_cover(owner, existing[0] if existing else asset)


def set_gallery_cover(owner, asset):
    existing = [
        item
        for item in active_gallery_assets(owner)
        if item.pk != asset.pk
    ]
    asset.position = 0
    asset.save(update_fields=["position"])
    _save_positions(existing, start=1)
    _save_cover(owner, asset)


def remove_gallery_image(owner, asset):
    existing = [
        item
        for item in active_gallery_assets(owner)
        if item.pk != asset.pk
    ]
    asset.position = None
    asset.save(update_fields=["position"])
    _save_positions(existing)
    if owner.image_id == asset.pk:
        _save_cover(owner, existing[0] if existing else None)
    return existing
