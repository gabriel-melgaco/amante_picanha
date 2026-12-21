import uuid

from django.conf import settings
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, JsonResponse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.views import View

from accounts.admin_access import admin_user_or_error
from accounts.views import private_json
from categories.selectors import load_category_nodes
from products.gallery import (
    active_gallery_assets,
    active_gallery_count,
    append_gallery_image,
    gallery_limit_fields,
    max_gallery_images,
    prepend_gallery_image,
    remove_gallery_image,
    set_gallery_cover,
)
from products.http import image_payload, paginate
from products.images import (
    ImageNotFound,
    ImageValidationError,
    StorageUnavailable,
    delete_image_best_effort,
    open_image,
    save_image,
    validate_image,
)
from products.models import ImageAsset

from .http import (
    error_response,
    field_error_response,
    paginated_payload,
    parse_json_object,
    parse_pagination,
    kit_management_image_asset_url,
    kit_management_image_url,
    public_error,
    serialize_management,
    serialize_management_kit,
    serialize_management_summary,
    serialize_operation,
    reservation_maps_for_listings,
    serialize_public_detail,
    serialize_public_historical,
    serialize_public_summary,
    validate_create_payload,
    validate_kit_create_payload,
    _query_bool,
)
from .kit_services import (
    confirm_kit_action_operation,
    confirm_kit_create_operation,
    confirm_kit_update_operation,
    create_kit_draft,
    end_kit,
    pause_kit,
    publish_kit,
    republish_kit,
    resume_kit,
    update_kit_draft,
)
from .models import Listing, ListingOperation, ListingVariant
from .selectors import (
    is_publicly_eligible,
    management_kit_listing,
    management_kit_queryset,
    management_list_queryset,
    management_listing,
    public_list_queryset,
    public_listing_by_id,
    public_listing_by_slug,
)
from .services import (
    ListingConflict,
    ListingNotFound,
    ListingValidationError,
    create_listing,
    delete_listing,
    end_listing,
    pause_listing,
    publish_listing,
    republish_listing,
    resume_listing,
    update_listing,
)

ACTIONS = {
    "publish": publish_listing,
    "pause": pause_listing,
    "resume": resume_listing,
    "republish": republish_listing,
    "end": end_listing,
}

KIT_ACTIONS = {
    "publish": publish_kit,
    "pause": pause_kit,
    "resume": resume_kit,
    "republish": republish_kit,
    "end": end_kit,
}

LISTING_GROUPS = {
    "published": (
        Listing.State.SCHEDULED,
        Listing.State.PUBLISHED,
        Listing.State.PAUSED,
    ),
    "drafts": (Listing.State.DRAFT,),
    "ended": (Listing.State.ENDED,),
}


def _service_error(exc):
    if isinstance(exc, ListingValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, ListingNotFound):
        return error_response(
            404, "listing_not_found", "Anúncio não encontrado."
        )
    if isinstance(exc, ListingConflict):
        return error_response(409, exc.code, exc.detail)
    if isinstance(exc, DatabaseError):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    raise exc


def _method_not_allowed():
    return error_response(405, "method_not_allowed", "Método não permitido.")


def _parse_positive_id(raw):
    if raw is None:
        return None
    value = raw.strip()
    if (
        not value
        or len(value) > 19
        or any(char < "0" or char > "9" for char in value)
    ):
        return None
    parsed = int(value)
    if not 1 <= parsed <= 2**63 - 1:
        return None
    return parsed


def _operation_receipt(operation_id):
    if operation_id is None:
        return None
    if isinstance(operation_id, uuid.UUID):
        operation = operation_id
    else:
        try:
            operation = uuid.UUID(str(operation_id))
        except (TypeError, ValueError, AttributeError):
            return None
    return (
        ListingOperation.objects.select_related("listing")
        .filter(operation_id=operation)
        .first()
    )


def _admin_dispatch(view, request, *args, **kwargs):
    user, error = admin_user_or_error(request)
    if error is not None:
        return error
    if request.method.lower() not in view.http_method_names:
        return _method_not_allowed()
    view.user = user
    return View.dispatch(view, request, *args, **kwargs)


KIT_IMAGE_UPLOAD_OVERHEAD = 64 * 1024


def _parse_kit_upload(request):
    content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        return None, None, error_response(
            415,
            "unsupported_media_type",
            "Envie a imagem como multipart/form-data.",
        )
    max_bytes = getattr(
        settings, "PRODUCTS_IMAGE_MAX_BYTES", 10 * 1024 * 1024
    )
    raw_length = request.META.get("CONTENT_LENGTH")
    if raw_length not in (None, ""):
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            return None, None, field_error_response(
                {"image": ["Tamanho de upload inválido."]}
            )
        if length > max_bytes + KIT_IMAGE_UPLOAD_OVERHEAD:
            return None, None, error_response(
                413, "payload_too_large", "Arquivo muito grande."
            )
    try:
        uploaded = request.FILES.get("image")
    except Exception:
        return None, None, error_response(
            400, "invalid_payload", "Não foi possível ler o upload."
        )
    if uploaded is None:
        return None, None, field_error_response(
            {"image": ["Envie um arquivo de imagem."]}
        )
    raw_operation = request.POST.get("operation_id")
    try:
        operation = uuid.UUID(raw_operation)
    except (TypeError, ValueError, AttributeError):
        return None, None, field_error_response(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    if operation.version not in (1, 3, 4, 5, 6, 7):
        return None, None, field_error_response(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    return uploaded, operation, None


def _current_kit_image_payload(listing):
    listing.refresh_from_db(fields=["image"])
    if listing.image_id is None:
        return None
    return image_payload(
        listing.image, kit_management_image_url(listing)
    )


def _kit_image_conflict(listing, *, replaced):
    if replaced:
        return error_response(
            409,
            "image_operation_replaced",
            "Esta operação foi substituída por outra imagem. "
            "Consulte a imagem atual.",
            current_image=_current_kit_image_payload(listing),
        )
    return error_response(
        409,
        "operation_conflict",
        "Esta operação já foi usada com outros dados.",
        current_image=_current_kit_image_payload(listing),
    )


def _existing_kit_image_reply(existing, info, listing):
    if existing.kit_id != listing.pk:
        return None, error_response(
            409,
            "operation_conflict",
            "Esta operação já foi usada com outros dados.",
        )
    if existing.sha256 != info.sha256:
        return None, _kit_image_conflict(listing, replaced=False)
    listing.refresh_from_db(fields=["image"])
    if listing.image_id != existing.pk:
        return None, _kit_image_conflict(listing, replaced=True)
    return existing, None


def _upload_kit_image(request, listing):
    uploaded, operation, error = _parse_kit_upload(request)
    if error is not None:
        return None, error
    try:
        info = validate_image(uploaded)
    except ImageValidationError as exc:
        return None, field_error_response({"image": [str(exc)]})

    existing = ImageAsset.objects.filter(operation_id=operation).first()
    if existing is not None:
        return _existing_kit_image_reply(existing, info, listing)

    if active_gallery_count(listing) >= max_gallery_images():
        return None, field_error_response(gallery_limit_fields())

    try:
        key = save_image(info)
    except StorageUnavailable:
        return None, error_response(
            503,
            "storage_unavailable",
            "O armazenamento de imagens está indisponível.",
        )
    try:
        with transaction.atomic():
            kit = (
                Listing.objects.select_for_update()
                .filter(pk=listing.pk, kind=Listing.Kind.KIT)
                .first()
            )
            if kit is None:
                delete_image_best_effort(key)
                return None, error_response(
                    404, "listing_not_found", "Anúncio não encontrado."
                )
            if active_gallery_count(kit) >= max_gallery_images():
                delete_image_best_effort(key)
                return None, field_error_response(gallery_limit_fields())
            asset = ImageAsset.objects.create(
                operation_id=operation,
                kit=kit,
                product=None,
                variant=None,
                position=None,
                storage_key=key,
                content_type=info.content_type,
                byte_size=len(info.data),
                width=info.width,
                height=info.height,
                sha256=info.sha256,
            )
            prepend_gallery_image(kit, asset)
    except IntegrityError:
        delete_image_best_effort(key)
        existing = ImageAsset.objects.filter(
            operation_id=operation
        ).first()
        if existing is None:
            return None, error_response(
                409,
                "operation_conflict",
                "Esta operação já foi usada com outros dados.",
            )
        current = Listing.objects.filter(
            pk=listing.pk, kind=Listing.Kind.KIT
        ).first()
        if current is None:
            return None, error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        return _existing_kit_image_reply(existing, info, current)
    except Exception:
        delete_image_best_effort(key)
        return None, error_response(
            409,
            "request_conflict",
            "Não foi possível concluir o upload.",
        )
    return asset, None


def _serve_private_asset(asset, *, prefix, object_id):
    if asset is None:
        return error_response(
            404, "image_not_found", "Imagem não encontrada."
        )
    try:
        handle = open_image(asset.storage_key)
    except ImageNotFound:
        return error_response(
            404, "image_not_found", "Imagem não encontrada."
        )
    except StorageUnavailable:
        return error_response(
            503,
            "storage_unavailable",
            "O armazenamento de imagens está indisponível.",
        )
    response = FileResponse(
        handle,
        content_type=asset.content_type,
        as_attachment=False,
        filename=_image_filename(asset, prefix, object_id),
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    patch_vary_headers(response, ("Cookie",))
    return response


def _kit_gallery_response(listing, added=None):
    listing.refresh_from_db(fields=["image"])
    assets = active_gallery_assets(listing)
    by_id = {asset.pk: asset for asset in assets}

    def payload(asset):
        if asset is None:
            return None
        return image_payload(asset, kit_management_image_asset_url(listing, asset))

    cover = by_id.get(listing.image_id)
    chosen = added if added is not None else cover
    return {
        "images": [payload(asset) for asset in assets],
        "cover": payload(cover),
        "image": payload(chosen),
    }


def _existing_kit_gallery_reply(existing, info, listing):
    if existing.kit_id != listing.pk or existing.product_id is not None:
        return None, error_response(
            409,
            "operation_conflict",
            "Esta operação já foi usada com outros dados.",
        )
    if existing.sha256 != info.sha256:
        return None, error_response(
            409,
            "operation_conflict",
            "Esta operação já foi usada com outros dados.",
        )
    if existing.position is None:
        listing.refresh_from_db(fields=["image"])
        current = (
            image_payload(listing.image, kit_management_image_url(listing))
            if listing.image_id is not None
            else None
        )
        return None, error_response(
            409,
            "image_operation_replaced",
            "Esta operação foi substituída por outra imagem. "
            "Consulte a imagem atual.",
            current_image=current,
        )
    return existing, None


def _parse_gallery_cover(request):
    data, error = parse_json_object(request)
    if error is not None:
        return error
    if data != {"cover": True}:
        return field_error_response(
            {"cover": ["Envie {\"cover\": true}."]}
        )
    return None


class ManagementKitGalleryView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, listing_id):
        listing = Listing.objects.filter(
            pk=listing_id, kind=Listing.Kind.KIT
        ).first()
        if listing is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        uploaded, operation, error = _parse_kit_upload(request)
        if error is not None:
            return error
        try:
            info = validate_image(uploaded)
        except ImageValidationError as exc:
            return field_error_response({"image": [str(exc)]})

        existing = ImageAsset.objects.filter(operation_id=operation).first()
        if existing is not None:
            asset, error = _existing_kit_gallery_reply(
                existing, info, listing
            )
            if error is not None:
                return error
            return private_json(
                _kit_gallery_response(listing, added=asset)
            )
        if active_gallery_count(listing) >= max_gallery_images():
            return field_error_response(gallery_limit_fields())

        try:
            key = save_image(info)
        except StorageUnavailable:
            return error_response(
                503,
                "storage_unavailable",
                "O armazenamento de imagens está indisponível.",
            )
        try:
            with transaction.atomic():
                kit = (
                    Listing.objects.select_for_update()
                    .filter(pk=listing.pk, kind=Listing.Kind.KIT)
                    .first()
                )
                if kit is None:
                    delete_image_best_effort(key)
                    return error_response(
                        404, "listing_not_found", "Anúncio não encontrado."
                    )
                if active_gallery_count(kit) >= max_gallery_images():
                    delete_image_best_effort(key)
                    return field_error_response(gallery_limit_fields())
                asset = ImageAsset.objects.create(
                    operation_id=operation,
                    kit=kit,
                    product=None,
                    variant=None,
                    position=None,
                    storage_key=key,
                    content_type=info.content_type,
                    byte_size=len(info.data),
                    width=info.width,
                    height=info.height,
                    sha256=info.sha256,
                )
                append_gallery_image(kit, asset)
        except IntegrityError:
            delete_image_best_effort(key)
            existing = ImageAsset.objects.filter(
                operation_id=operation
            ).first()
            if existing is None:
                return error_response(
                    409,
                    "operation_conflict",
                    "Esta operação já foi usada com outros dados.",
                )
            asset, error = _existing_kit_gallery_reply(
                existing, info, listing
            )
            if error is not None:
                return error
            return private_json(
                _kit_gallery_response(listing, added=asset)
            )
        except Exception:
            delete_image_best_effort(key)
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir o upload.",
            )
        return private_json(_kit_gallery_response(listing, added=asset))


class ManagementKitGalleryImageView(View):
    http_method_names = ["patch", "delete"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def patch(self, request, listing_id, asset_id):
        error = _parse_gallery_cover(request)
        if error is not None:
            return error
        with transaction.atomic():
            listing = (
                Listing.objects.select_for_update()
                .filter(pk=listing_id, kind=Listing.Kind.KIT)
                .first()
            )
            if listing is None:
                return error_response(
                    404, "listing_not_found", "Anúncio não encontrado."
                )
            asset = ImageAsset.objects.filter(
                pk=asset_id,
                kit=listing,
                position__isnull=False,
            ).first()
            if asset is None:
                return error_response(
                    404, "image_not_found", "Imagem não encontrada."
                )
            set_gallery_cover(listing, asset)
            return private_json(_kit_gallery_response(listing))

    def delete(self, request, listing_id, asset_id):
        with transaction.atomic():
            listing = (
                Listing.objects.select_for_update()
                .filter(pk=listing_id, kind=Listing.Kind.KIT)
                .first()
            )
            if listing is None:
                return error_response(
                    404, "listing_not_found", "Anúncio não encontrado."
                )
            asset = ImageAsset.objects.filter(
                pk=asset_id,
                kit=listing,
                position__isnull=False,
            ).first()
            if asset is None:
                return error_response(
                    404, "image_not_found", "Imagem não encontrada."
                )
            remove_gallery_image(listing, asset)
            return private_json(_kit_gallery_response(listing))


class ManagementKitImageView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, listing_id):
        kit = Listing.objects.select_related("image").filter(
            pk=listing_id, kind=Listing.Kind.KIT
        ).first()
        if kit is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        asset = kit.image
        raw = request.GET.get("v")
        if raw not in (None, ""):
            parsed = _parse_positive_id(raw)
            if parsed is None:
                return error_response(
                    404, "image_not_found", "Imagem não encontrada."
                )
            asset = ImageAsset.objects.filter(
                pk=parsed, kit_id=kit.pk
            ).first()
        return _serve_private_asset(
            asset, prefix="kit", object_id=kit.pk
        )

    def post(self, request, listing_id):
        kit = Listing.objects.filter(
            pk=listing_id, kind=Listing.Kind.KIT
        ).first()
        if kit is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        asset, error = _upload_kit_image(request, kit)
        if error is not None:
            return error
        kit.refresh_from_db(fields=["image"])
        return private_json(
            {
                "image": image_payload(
                    asset, kit_management_image_url(kit)
                )
            }
        )


class ManagementListingListView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        query = request.GET.get("q", "").strip()
        if len(query) > 120:
            return field_error_response({"q": ["Busca muito longa."]})
        state = request.GET.get("state", "").strip()
        if state and state not in Listing.State.values:
            return field_error_response({"state": ["Estado inválido."]})
        group = request.GET.get("group", "").strip()
        if group and group not in LISTING_GROUPS:
            return field_error_response({"group": ["Grupo inválido."]})
        featured, error = _query_bool(request, "featured")
        if error is not None:
            return field_error_response(error)
        operation = request.GET.get("operation_id", "").strip()
        if operation:
            try:
                operation = uuid.UUID(operation)
            except (TypeError, ValueError):
                return field_error_response(
                    {"operation_id": ["Identificador da operação inválido."]}
                )
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return field_error_response(errors)

        listings = management_list_queryset()
        if state:
            listings = listings.filter(state=state)
        if group:
            listings = listings.filter(state__in=LISTING_GROUPS[group])
        if featured is not None:
            listings = listings.filter(featured=featured)
        if operation:
            listings = listings.filter(operation_id=operation)
        if query:
            listings = listings.filter(
                Q(product__name__icontains=query)
                | Q(slug__icontains=query)
                | Q(product__category__name__icontains=query)
            )
        return private_json(
            paginated_payload(
                listings, page, page_size, serialize_management_summary
            )
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_create_payload(data)
        if errors:
            return field_error_response(errors)
        try:
            listing = create_listing(
                product_id=data["product"],
                variants=data.get("variants"),
                options=data.get("options"),
                starts_at=data.get("starts_at"),
                ends_at=data.get("ends_at"),
                featured=data.get("featured", False),
                sort_order=data.get("sort_order", 0),
                operation_id=data.get("operation_id"),
            )
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        listing = management_listing(listing.pk)
        if listing is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        return private_json(
            {"listing": serialize_management(listing)}, status=201
        )


class ManagementListingDetailView(View):
    http_method_names = ["get", "patch", "delete"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, listing_id):
        listing = management_listing(listing_id)
        if listing is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        return private_json({"listing": serialize_management(listing)})

    def delete(self, request, listing_id):
        if not Listing.objects.filter(
            pk=listing_id, kind=Listing.Kind.SINGLE
        ).exists():
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        try:
            deleted_id = delete_listing(listing_id)
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        return private_json({"deleted": True, "id": deleted_id})

    def patch(self, request, listing_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        if not Listing.objects.filter(
            pk=listing_id, kind=Listing.Kind.SINGLE
        ).exists():
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        if "expected_version" not in data:
            return field_error_response(
                {"expected_version": ["Informe a versão atual do anúncio."]}
            )
        expected_version = data.pop("expected_version")
        operation_id = data.pop("operation_id", None)
        try:
            listing = update_listing(
                listing_id,
                data,
                expected_version=expected_version,
                operation_id=operation_id,
            )
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        listing = management_listing(listing.pk)
        if listing is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        return private_json({"listing": serialize_management(listing)})


class ManagementKitListView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        query = request.GET.get("q", "").strip()
        if len(query) > 120:
            return field_error_response({"q": ["Busca muito longa."]})
        state = request.GET.get("state", "").strip()
        if state and state not in Listing.State.values:
            return field_error_response({"state": ["Estado inválido."]})
        group = request.GET.get("group", "").strip()
        if group and group not in LISTING_GROUPS:
            return field_error_response({"group": ["Grupo inválido."]})
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return field_error_response(errors)
        listings = management_kit_queryset()
        if state:
            listings = listings.filter(state=state)
        if group:
            listings = listings.filter(state__in=LISTING_GROUPS[group])
        if query:
            listings = listings.filter(
                Q(kit_title__icontains=query)
                | Q(kit_description__icontains=query)
                | Q(slug__icontains=query)
                | Q(kit_category__name__icontains=query)
                | Q(
                    kit_items__variant__product__name__icontains=query
                )
            ).distinct()
        return private_json(
            paginated_payload(
                listings, page, page_size, serialize_management_kit
            )
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_kit_create_payload(data)
        if errors:
            return field_error_response(errors)
        try:
            listing = create_kit_draft(
                title=data.get("title"),
                description=data.get("description", ""),
                category_id=data.get("category"),
                price=data.get("price"),
                items=data.get("items"),
                starts_at=data.get("starts_at"),
                ends_at=data.get("ends_at"),
                featured=data.get("featured", False),
                sort_order=data.get("sort_order", 0),
                operation_id=data.get("operation_id"),
                shipping_weight_kg=data.get("shipping_weight_kg"),
                shipping_length_cm=data.get("shipping_length_cm"),
                shipping_width_cm=data.get("shipping_width_cm"),
                shipping_height_cm=data.get("shipping_height_cm"),
            )
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        kit = management_kit_listing(listing.pk)
        if kit is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        payload = {"listing": serialize_management_kit(kit)}
        receipt = _operation_receipt(data.get("operation_id"))
        if receipt is not None:
            payload["operation"] = serialize_operation(receipt)
        return private_json(payload, status=201)


class ManagementKitDetailView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, listing_id):
        listing = management_kit_listing(listing_id)
        if listing is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        return private_json(
            {"listing": serialize_management_kit(listing)}
        )

    def patch(self, request, listing_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        if "expected_version" not in data:
            return field_error_response(
                {"expected_version": ["Informe a versão atual do anúncio."]}
            )
        expected_version = data.pop("expected_version")
        operation_id = data.pop("operation_id", None)
        try:
            listing = update_kit_draft(
                listing_id,
                data,
                expected_version=expected_version,
                operation_id=operation_id,
            )
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        kit = management_kit_listing(listing.pk)
        if kit is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        payload = {"listing": serialize_management_kit(kit)}
        receipt = _operation_receipt(operation_id)
        if receipt is not None:
            payload["operation"] = serialize_operation(receipt)
        return private_json(payload)


class ManagementKitActionView(View):
    http_method_names = ["post"]
    action = None

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, listing_id):
        handler = KIT_ACTIONS.get(self.action)
        if handler is None:
            return _method_not_allowed()
        payload = {}
        operation_id = None
        if request.body:
            payload, error = parse_json_object(request)
            if error is not None:
                return error
            if set(payload) - {"operation_id"}:
                return field_error_response(
                    {"non_field_errors": ["Campo desconhecido."]}
                )
            operation_id = payload.get("operation_id")
        try:
            listing = handler(
                listing_id, operation_id=operation_id
            )
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        kit = management_kit_listing(listing.pk)
        if kit is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        response_payload = {
            "listing": serialize_management_kit(kit)
        }
        receipt = _operation_receipt(operation_id)
        if receipt is not None:
            response_payload["operation"] = serialize_operation(receipt)
        return private_json(response_payload)


class ManagementKitActionConfirmView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, listing_id, action, operation_id):
        parsed_listing_id = _parse_positive_id(listing_id)
        if parsed_listing_id is None:
            return field_error_response(
                {"listing_id": ["ID inválido."]}
            )
        if request.body:
            data, error = parse_json_object(request)
            if error is not None:
                return error
            if set(data) - {"operation_id"}:
                return field_error_response(
                    {"non_field_errors": ["Campo desconhecido."]}
                )
            raw_operation = data.get("operation_id")
            if raw_operation is not None:
                try:
                    parsed_operation = uuid.UUID(
                        str(raw_operation)
                    )
                except (ValueError, TypeError, AttributeError):
                    return field_error_response(
                        {
                            "operation_id": [
                                "Identificador da operação inválido."
                            ]
                        }
                    )
                if parsed_operation != operation_id:
                    return field_error_response(
                        {
                            "operation_id": [
                                "A operação não corresponde ao recibo."
                            ]
                        }
                    )
        try:
            receipt = confirm_kit_action_operation(
                parsed_listing_id, action, operation_id
            )
        except (
            ListingValidationError,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        if receipt is None:
            return error_response(
                404,
                "operation_not_found",
                "Operação não encontrada.",
            )
        return private_json(
            {
                "operation": serialize_operation(receipt),
                "verified": True,
            }
        )


class ManagementListingActionView(View):
    http_method_names = ["post"]
    action = None

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, listing_id):
        handler = ACTIONS.get(self.action)
        if handler is None:
            return _method_not_allowed()
        payload = {}
        if request.body:
            payload, error = parse_json_object(request)
            if error is not None:
                return error
            if set(payload) - {"operation_id"}:
                return field_error_response(
                    {"non_field_errors": ["Campo desconhecido."]}
                )
        try:
            listing = handler(
                listing_id, operation_id=payload.get("operation_id")
            )
        except (
            ListingValidationError,
            ListingNotFound,
            ListingConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        listing = management_listing(listing.pk)
        if listing is None:
            return error_response(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        return private_json({"listing": serialize_management(listing)})


class ManagementListingOperationView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, operation_id):
        receipt = (
            ListingOperation.objects.select_related("listing")
            .filter(operation_id=operation_id)
            .first()
        )
        if receipt is None:
            return error_response(
                404,
                "operation_not_found",
                "Operação não encontrada.",
            )
        return private_json(
            {"operation": serialize_operation(receipt)}
        )


class ManagementKitOperationView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, operation_id):
        listing_id = None
        if "listing_id" in request.GET:
            listing_id = _parse_positive_id(
                request.GET.get("listing_id", "")
            )
            if listing_id is None:
                return field_error_response(
                    {"listing_id": ["ID inválido."]}
                )
        intent_signature = None
        if "intent_signature" in request.GET:
            raw_signature = (
                request.GET.get("intent_signature", "").strip().lower()
            )
            if (
                len(raw_signature) != 64
                or any(
                    char not in "0123456789abcdef"
                    for char in raw_signature
                )
            ):
                return field_error_response(
                    {"intent_signature": ["Assinatura inválida."]}
                )
            intent_signature = raw_signature
        receipts = ListingOperation.objects.select_related("listing").filter(
            operation_id=operation_id,
            listing__kind=Listing.Kind.KIT,
            intent_signature__isnull=False,
        )
        if listing_id is not None:
            receipts = receipts.filter(listing_id=listing_id)
        if intent_signature is not None:
            receipts = receipts.filter(intent_signature=intent_signature)
        receipt = receipts.first()
        if receipt is None:
            return error_response(
                404,
                "operation_not_found",
                "Operação não encontrada.",
            )
        if receipt.action != "create" and listing_id is None:
            return field_error_response(
                {"listing_id": ["Informe o anúncio do kit."]}
            )
        return private_json(
            {
                "operation": serialize_operation(receipt),
                "verified": False,
            }
        )


class ManagementKitOperationConfirmView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    @staticmethod
    def _check_body_operation_id(data, path_operation_id):
        if "operation_id" not in data:
            return None
        raw = data.pop("operation_id")
        if not isinstance(raw, str):
            return field_error_response(
                {"operation_id": ["Identificador da operação inválido."]}
            )
        try:
            parsed = uuid.UUID(raw)
        except (ValueError, AttributeError, TypeError):
            return field_error_response(
                {"operation_id": ["Identificador da operação inválido."]}
            )
        if parsed != path_operation_id:
            return field_error_response(
                {"operation_id": ["A operação não corresponde ao recibo."]}
            )
        return None

    def post(self, request, operation_id, listing_id=None):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        if listing_id is None:
            errors = validate_kit_create_payload(data)
            if errors:
                return field_error_response(errors)
            mismatch = self._check_body_operation_id(data, operation_id)
            if mismatch is not None:
                return mismatch
            try:
                receipt = confirm_kit_create_operation(
                    operation_id,
                    title=data.get("title"),
                    description=data.get("description", ""),
                    category_id=data.get("category"),
                    price=data.get("price"),
                    items=data.get("items"),
                    starts_at=data.get("starts_at"),
                    ends_at=data.get("ends_at"),
                    featured=data.get("featured", False),
                    sort_order=data.get("sort_order", 0),
                    shipping_weight_kg=data.get("shipping_weight_kg"),
                    shipping_length_cm=data.get("shipping_length_cm"),
                    shipping_width_cm=data.get("shipping_width_cm"),
                    shipping_height_cm=data.get("shipping_height_cm"),
                )
            except (
                ListingValidationError,
                ListingConflict,
                DatabaseError,
            ) as exc:
                return _service_error(exc)
        else:
            parsed_listing_id = _parse_positive_id(listing_id)
            if parsed_listing_id is None:
                return field_error_response(
                    {"listing_id": ["ID inválido."]}
                )
            mismatch = self._check_body_operation_id(data, operation_id)
            if mismatch is not None:
                return mismatch
            if "expected_version" not in data:
                return field_error_response(
                    {
                        "expected_version": [
                            "Informe a versão atual do anúncio."
                        ]
                    }
                )
            expected_version = data.pop("expected_version")
            try:
                receipt = confirm_kit_update_operation(
                    parsed_listing_id,
                    operation_id,
                    data,
                    expected_version,
                )
            except (
                ListingValidationError,
                ListingConflict,
                DatabaseError,
            ) as exc:
                return _service_error(exc)
        if receipt is None:
            return error_response(
                404,
                "operation_not_found",
                "Operação não encontrada.",
            )
        return private_json(
            {
                "operation": serialize_operation(receipt),
                "verified": True,
            }
        )


class PublicListingListView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return public_error(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        query = request.GET.get("q", "").strip()
        if len(query) > 120:
            return public_error(
                400, "validation_error", "Dados inválidos.",
                {"q": ["Busca muito longa."]},
            )
        category = request.GET.get("category", "").strip()
        if len(category) > 80:
            return public_error(
                400, "validation_error", "Dados inválidos.",
                {"category": ["Categoria inválida."]},
            )
        featured, errors = _query_bool(request, "featured")
        if errors is not None:
            return public_error(
                400, "validation_error", "Dados inválidos.", errors
            )
        page, page_size, errors = parse_pagination(request)
        if errors is not None:
            return public_error(
                400, "validation_error", "Dados inválidos.", errors
            )

        now = timezone.now()
        listings = public_list_queryset(now)
        if category:
            listings = listings.filter(
                Q(product__category__slug=category)
                | Q(kit_category__slug=category)
            )
        if query:
            listings = listings.filter(
                Q(product__name__icontains=query)
                | Q(product__description__icontains=query)
                | Q(slug__icontains=query)
                | Q(kit_title__icontains=query)
                | Q(kit_description__icontains=query)
                | Q(kit_category__name__icontains=query)
                | Q(kit_items__variant__product__name__icontains=query)
                | Q(kit_items__variant__label__icontains=query)
            ).distinct()
        if featured is True:
            listings = listings.filter(featured=True).order_by(
                "sort_order", "-published_at", "pk"
            )
        elif featured is False:
            listings = listings.filter(featured=False).order_by(
                "-published_at", "-pk"
            )
        else:
            listings = listings.order_by("-published_at", "-pk")
        count, pages, items = paginate(listings, page, page_size)
        nodes = {node.category.pk: node for node in load_category_nodes()}
        exposed_ids = [
            listing.pk
            for listing in items
            if listing.exposed_at is None
            and is_publicly_eligible(listing, nodes)
        ]
        if exposed_ids:
            Listing.objects.filter(pk__in=exposed_ids).update(
                exposed_at=now
            )
        reserved_stock, reserved_commercial = reservation_maps_for_listings(
            items, now=now
        )
        return JsonResponse({
            "count": count,
            "page": page,
            "page_size": page_size,
            "pages": pages,
            "results": [
                serialize_public_summary(
                    listing,
                    category_nodes=nodes,
                    reserved_stock=reserved_stock,
                    reserved_commercial=reserved_commercial,
                )
                for listing in items
            ],
        })


def public_access(listing, now=None):
    """Return (notice, minimal) for a public URL, or None to hide it.

    Scheduling alone is not history: only an effective exposure (currently
    visible, or recorded when it entered its window) unlocks a historical
    page. A campaign paused/ended before its first exposure stays 404.
    """
    if listing.kind == Listing.Kind.SINGLE:
        if listing.product_id is None:
            return None
    elif listing.kind == Listing.Kind.KIT:
        if listing.kit_category_id is None:
            return None
    else:
        return None
    now = now or timezone.now()
    if listing.starts_at is None or listing.starts_at > now:
        return None
    eligible = is_publicly_eligible(listing)
    window_ended = listing.ends_at is not None and now >= listing.ends_at
    active_state = listing.state in (
        Listing.State.SCHEDULED,
        Listing.State.PUBLISHED,
    )
    if active_state and not window_ended and eligible:
        return None, False
    # Only a recorded exposure unlocks history. Never infer prior exposure
    # from the current eligibility after the window ended: a product/category
    # may have been inactive during the entire window and reactivated later.
    if listing.exposed_at is None:
        return None
    if listing.state == Listing.State.ENDED or window_ended:
        return "ended", True
    if listing.state == Listing.State.PAUSED:
        if eligible:
            return "paused", False
        return "unavailable", True
    if not eligible:
        return "unavailable", True
    return None


def _materialize_exposure(listing, now):
    if (
        listing.exposed_at is None
        and listing.state
        in (Listing.State.SCHEDULED, Listing.State.PUBLISHED)
        and public_access(listing, now) == (None, False)
    ):
        listing.exposed_at = now
        listing.save(update_fields=["exposed_at", "updated_at"])


class PublicListingDetailView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return public_error(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, slug):
        listing = public_listing_by_slug(slug)
        if listing is None:
            return public_error(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        now = timezone.now()
        access = public_access(listing, now)
        if access is None:
            return public_error(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        notice, minimal = access
        if not minimal:
            _materialize_exposure(listing, now)
        nodes = {node.category.pk: node for node in load_category_nodes()}
        if minimal:
            return JsonResponse(
                {
                    "listing": serialize_public_historical(
                        listing, notice=notice, category_nodes=nodes
                    )
                }
            )
        reserved_stock, reserved_commercial = reservation_maps_for_listings(
            [listing], now=now
        )
        return JsonResponse(
            {
                "listing": serialize_public_detail(
                    listing,
                    notice=notice,
                    category_nodes=nodes,
                    reserved_stock=reserved_stock,
                    reserved_commercial=reserved_commercial,
                )
            }
        )


class PublicListingDetailByIDView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return public_error(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, listing_id):
        listing = public_listing_by_id(listing_id)
        if listing is None:
            return public_error(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        now = timezone.now()
        access = public_access(listing, now)
        if access is None:
            return public_error(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        notice, minimal = access
        if not minimal:
            _materialize_exposure(listing, now)
        nodes = {node.category.pk: node for node in load_category_nodes()}
        if minimal:
            return JsonResponse(
                {
                    "listing": serialize_public_historical(
                        listing, notice=notice, category_nodes=nodes
                    )
                }
            )
        reserved_stock, reserved_commercial = reservation_maps_for_listings(
            [listing], now=now
        )
        return JsonResponse(
            {
                "listing": serialize_public_detail(
                    listing,
                    notice=notice,
                    category_nodes=nodes,
                    reserved_stock=reserved_stock,
                    reserved_commercial=reserved_commercial,
                )
            }
        )


def _media_listing(slug):
    listing = public_listing_by_slug(slug)
    if listing is None:
        return None
    access = public_access(listing)
    if access is None:
        return None
    notice, minimal = access
    if minimal or not is_publicly_eligible(listing):
        return None
    return listing


def _image_filename(asset, prefix, object_id):
    extension = (
        asset.storage_key.rsplit(".", 1)[-1]
        if "." in asset.storage_key
        else "img"
    )
    return f"{prefix}-{object_id}.{extension}"


def _serve_asset(asset, *, prefix, object_id):
    if asset is None:
        return public_error(404, "image_not_found", "Imagem não encontrada.")
    try:
        handle = open_image(asset.storage_key)
    except ImageNotFound:
        return public_error(404, "image_not_found", "Imagem não encontrada.")
    except StorageUnavailable:
        return public_error(
            503,
            "storage_unavailable",
            "O armazenamento de imagens está indisponível.",
        )
    response = FileResponse(
        handle,
        content_type=asset.content_type,
        as_attachment=False,
        filename=_image_filename(asset, prefix, object_id),
    )
    response["Cache-Control"] = "public, max-age=300"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class PublicListingProductImageView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return public_error(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, slug):
        listing = _media_listing(slug)
        if listing is None:
            return public_error(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        raw = request.GET.get("v")
        if raw not in (None, ""):
            asset_id = _parse_positive_id(raw)
            if asset_id is None:
                return public_error(
                    404, "image_not_found", "Imagem não encontrada."
                )
            if listing.kind == Listing.Kind.KIT:
                asset = ImageAsset.objects.filter(
                    pk=asset_id,
                    kit_id=listing.pk,
                    position__isnull=False,
                ).first()
            else:
                asset = ImageAsset.objects.filter(
                    pk=asset_id,
                    product_id=listing.product_id,
                    position__isnull=False,
                ).first()
            return _serve_asset(
                asset,
                prefix="kit" if listing.kind == Listing.Kind.KIT else "product",
                object_id=listing.pk,
            )
        if listing.kind == Listing.Kind.KIT:
            return _serve_asset(
                listing.image,
                prefix="kit",
                object_id=listing.pk,
            )
        return _serve_asset(
            listing.product.image,
            prefix="product",
            object_id=listing.product_id,
        )


class PublicListingVariantImageView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return public_error(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, slug, variant_id):
        listing = _media_listing(slug)
        if listing is None:
            return public_error(
                404, "listing_not_found", "Anúncio não encontrado."
            )
        entry = (
            ListingVariant.objects.select_related("variant__image")
            .filter(listing=listing, variant_id=variant_id)
            .first()
        )
        if (
            entry is None
            or not entry.variant.is_active
            or entry.variant.base_price is None
        ):
            return public_error(
                404, "image_not_found", "Imagem não encontrada."
            )
        asset = entry.variant.image or listing.product.image
        return _serve_asset(asset, prefix="variant", object_id=variant_id)
