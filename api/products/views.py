import uuid

from django.conf import settings
from django.db import DatabaseError, IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse
from django.utils.cache import patch_vary_headers
from django.views import View

from accounts.admin_access import admin_user_or_error
from accounts.views import private_json
from categories.views import _query_bool

from .gallery import (
    active_gallery_assets,
    active_gallery_count,
    append_gallery_image,
    gallery_limit_fields,
    max_gallery_images,
    prepend_gallery_image,
    remove_gallery_image,
    set_gallery_cover,
)
from .http import (
    build_product_values,
    build_variant_values,
    error_response,
    field_error_response,
    image_payload,
    paginate,
    parse_json_object,
    parse_pagination,
    product_image_asset_url,
    product_image_url,
    serialize_movement,
    serialize_product,
    serialize_variant,
    validate_movement_payload,
    validate_product_payload,
    validate_variant_payload,
    variant_image_url,
)
from .images import (
    ImageNotFound,
    ImageValidationError,
    StorageUnavailable,
    delete_image_best_effort,
    open_image,
    save_image,
    validate_image,
)
from .models import ImageAsset, Product, Variant
from .selectors import (
    category_map,
    movement_queryset,
    product_detail,
    product_list_queryset,
    variant_detail,
)
from .services import (
    InsufficientStock,
    OperationConflict,
    ProductNotFound,
    ProductValidationError,
    SkuConflict,
    VariantNotFound,
    create_product,
    create_variant,
    record_movement,
    update_product,
    update_variant,
)

IMAGE_UPLOAD_OVERHEAD = 64 * 1024


def _service_error(exc):
    if isinstance(exc, ProductValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, ProductNotFound):
        return error_response(404, "product_not_found", "Produto não encontrado.")
    if isinstance(exc, VariantNotFound):
        return error_response(404, "variant_not_found", "Variante não encontrada.")
    if isinstance(exc, SkuConflict):
        return error_response(
            409,
            "sku_conflict",
            "O SKU já está em uso.",
            fields={"sku": ["Este SKU já está em uso."]},
        )
    if isinstance(exc, InsufficientStock):
        return error_response(
            409,
            "insufficient_stock",
            "Saldo insuficiente para esta saída.",
            available_balance=exc.available,
        )
    if isinstance(exc, OperationConflict):
        return error_response(
            409,
            "operation_conflict",
            "Esta operação já foi usada com outros dados.",
        )
    if isinstance(exc, DatabaseError):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    raise exc


def _method_not_allowed():
    return error_response(405, "method_not_allowed", "Método não permitido.")


def _not_found_product():
    return error_response(404, "product_not_found", "Produto não encontrado.")


def _not_found_variant():
    return error_response(404, "variant_not_found", "Variante não encontrada.")


def _admin_dispatch(view, request, *args, **kwargs):
    user, error = admin_user_or_error(request)
    if error is not None:
        return error
    if request.method.lower() not in view.http_method_names:
        return _method_not_allowed()
    view.user = user
    return View.dispatch(view, request, *args, **kwargs)


class ManagementProductListView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request):
        query = request.GET.get("q", "").strip()
        if len(query) > 120:
            return field_error_response({"q": ["Busca muito longa."]})
        own_active, error = _query_bool(request, "is_active")
        if error is not None:
            return error

        category = request.GET.get("category")
        category_id = None
        if category not in (None, ""):
            try:
                category_id = int(category)
            except (TypeError, ValueError):
                return field_error_response(
                    {"category": ["ID de categoria inválido."]}
                )
            if category_id < 1:
                return field_error_response(
                    {"category": ["ID de categoria inválido."]}
                )

        ordering = request.GET.get("ordering", "name")
        if ordering not in {"name", "-name"}:
            return field_error_response(
                {"ordering": ["Use name ou -name."]}
            )

        page, page_size, error = parse_pagination(request)
        if error is not None:
            return error

        products = product_list_queryset().order_by(ordering, "pk")
        if own_active is not None:
            products = products.filter(is_active=own_active)
        if category_id is not None:
            products = products.filter(category_id=category_id)
        if query:
            matching = Variant.objects.filter(
                Q(sku__icontains=query) | Q(label__icontains=query)
            ).values("product_id")
            products = products.filter(
                Q(name__icontains=query)
                | Q(description__icontains=query)
                | Q(pk__in=matching)
            )

        count, pages, items = paginate(products, page, page_size)
        nodes = category_map()
        return private_json(
            {
                "count": count,
                "page": page,
                "page_size": page_size,
                "pages": pages,
                "results": [
                    serialize_product(product, nodes=nodes) for product in items
                ],
            }
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_product_payload(data, create=True)
        if errors:
            return field_error_response(errors)
        try:
            product = create_product(**build_product_values(data))
        except (
            ProductValidationError,
            ProductNotFound,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        product = product_detail(product.pk)
        if product is None:
            return _not_found_product()
        variants = list(product.variants.all())
        return private_json(
            {
                "product": serialize_product(
                    product,
                    nodes=category_map(),
                    variants=variants,
                )
            },
            status=201,
        )


class ManagementProductDetailView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, product_id):
        product = product_detail(product_id)
        if product is None:
            return _not_found_product()
        return private_json(
            {
                "product": serialize_product(
                    product,
                    nodes=category_map(),
                    variants=list(product.variants.all()),
                )
            }
        )

    def patch(self, request, product_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_product_payload(data, create=False)
        if errors:
            return field_error_response(errors)
        try:
            product = update_product(product_id, data)
        except (
            ProductValidationError,
            ProductNotFound,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        product = product_detail(product.pk)
        if product is None:
            return _not_found_product()
        return private_json(
            {
                "product": serialize_product(
                    product,
                    nodes=category_map(),
                    variants=list(product.variants.all()),
                )
            }
        )


class ManagementVariantListView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, product_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_variant_payload(data, create=True)
        if errors:
            return field_error_response(errors)
        try:
            variant = create_variant(
                product_id, **build_variant_values(data)
            )
        except (
            ProductValidationError,
            ProductNotFound,
            SkuConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        variant = variant_detail(product_id, variant.pk)
        if variant is None:
            return _not_found_variant()
        return private_json(
            {"variant": serialize_variant(variant)}, status=201
        )


class ManagementVariantDetailView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, product_id, variant_id):
        variant = variant_detail(product_id, variant_id)
        if variant is None:
            return _not_found_variant()
        return private_json({"variant": serialize_variant(variant)})

    def patch(self, request, product_id, variant_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_variant_payload(data, create=False)
        if errors:
            return field_error_response(errors)
        try:
            variant = update_variant(product_id, variant_id, data)
        except (
            ProductValidationError,
            VariantNotFound,
            SkuConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        variant = variant_detail(product_id, variant.pk)
        if variant is None:
            return _not_found_variant()
        return private_json({"variant": serialize_variant(variant)})


class ManagementMovementView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, product_id, variant_id):
        variant = variant_detail(product_id, variant_id)
        if variant is None:
            return _not_found_variant()
        page, page_size, error = parse_pagination(request)
        if error is not None:
            return error
        movements = movement_queryset(product_id, variant_id)
        count, pages, items = paginate(movements, page, page_size)
        return private_json(
            {
                "count": count,
                "page": page,
                "page_size": page_size,
                "pages": pages,
                "results": [serialize_movement(item) for item in items],
            }
        )

    def post(self, request, product_id, variant_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_movement_payload(data)
        if errors:
            return field_error_response(errors)
        try:
            movement, created = record_movement(
                product_id=product_id,
                variant_id=variant_id,
                movement_type=data["type"],
                quantity=data.get("quantity"),
                target_balance=data.get("target_balance"),
                reason=data["reason"],
                operator=self.user,
                operation_id=data["operation_id"],
            )
        except (
            ProductValidationError,
            VariantNotFound,
            InsufficientStock,
            OperationConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        return private_json(
            {"movement": serialize_movement(movement), "replayed": not created},
            status=201 if created else 200,
        )


def _parse_upload(request):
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
        if length > max_bytes + IMAGE_UPLOAD_OVERHEAD:
            return None, None, error_response(
                413,
                "payload_too_large",
                "Arquivo muito grande.",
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
    operation_id = request.POST.get("operation_id")
    try:
        operation = uuid.UUID(operation_id)
    except (TypeError, ValueError, AttributeError):
        return None, None, field_error_response(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    if operation.version not in (1, 3, 4, 5, 6, 7):
        return None, None, field_error_response(
            {"operation_id": ["Identificador da operação inválido."]}
        )
    return uploaded, operation, None


def _asset_owned_by(asset, product, variant):
    if variant is not None:
        return asset.variant_id == variant.pk
    return asset.product_id == product.pk


def _refresh_owner_image(product, variant):
    if variant is not None:
        variant.refresh_from_db(fields=["image"])
    else:
        product.refresh_from_db(fields=["image"])


def _current_image_payload(product, variant):
    _refresh_owner_image(product, variant)
    if variant is not None:
        return image_payload(
            variant.image, variant_image_url(product.pk, variant)
        )
    return image_payload(product.image, product_image_url(product))


def _image_conflict(product, variant, *, replaced):
    if replaced:
        return error_response(
            409,
            "image_operation_replaced",
            "Esta operação foi substituída por outra imagem. "
            "Consulte a imagem atual.",
            current_image=_current_image_payload(product, variant),
        )
    return error_response(
        409,
        "operation_conflict",
        "Esta operação já foi usada com outros dados.",
        current_image=_current_image_payload(product, variant),
    )


def _asset_is_current(asset, product, variant):
    _refresh_owner_image(product, variant)
    if variant is not None:
        return variant.image_id == asset.pk
    return product.image_id == asset.pk


def _existing_image_reply(existing, info, product, variant):
    if not _asset_owned_by(existing, product, variant):
        return None, _image_conflict(product, variant, replaced=False)
    if existing.sha256 != info.sha256:
        return None, _image_conflict(product, variant, replaced=False)
    if not _asset_is_current(existing, product, variant):
        return None, _image_conflict(product, variant, replaced=True)
    return existing, None


def _upload_image(request, product, variant=None):
    uploaded, operation, error = _parse_upload(request)
    if error is not None:
        return None, error

    try:
        info = validate_image(uploaded)
    except ImageValidationError as exc:
        return None, field_error_response({"image": [str(exc)]})

    existing = ImageAsset.objects.filter(operation_id=operation).first()
    if existing is not None:
        return _existing_image_reply(existing, info, product, variant)

    if variant is None and active_gallery_count(product) >= max_gallery_images():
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
            if variant is None:
                target = (
                    Product.objects.select_for_update()
                    .filter(pk=product.pk)
                    .first()
                )
                if target is None:
                    delete_image_best_effort(key)
                    return None, _not_found_product()
                if active_gallery_count(target) >= max_gallery_images():
                    delete_image_best_effort(key)
                    return None, field_error_response(gallery_limit_fields())
                asset = ImageAsset.objects.create(
                    operation_id=operation,
                    product=target,
                    variant=None,
                    position=None,
                    storage_key=key,
                    content_type=info.content_type,
                    byte_size=len(info.data),
                    width=info.width,
                    height=info.height,
                    sha256=info.sha256,
                )
                prepend_gallery_image(target, asset)
                product.image = asset
            else:
                asset = ImageAsset.objects.create(
                    operation_id=operation,
                    product=None,
                    variant=variant,
                    storage_key=key,
                    content_type=info.content_type,
                    byte_size=len(info.data),
                    width=info.width,
                    height=info.height,
                    sha256=info.sha256,
                )
                variant.image = asset
                variant.save(update_fields=["image", "updated_at"])
    except IntegrityError:
        delete_image_best_effort(key)
        existing = ImageAsset.objects.filter(
            operation_id=operation
        ).first()
        if existing is None:
            return None, _image_conflict(
                product, variant, replaced=False
            )
        return _existing_image_reply(existing, info, product, variant)
    except Exception:
        delete_image_best_effort(key)
        return None, error_response(
            409,
            "request_conflict",
            "Não foi possível concluir o upload.",
        )
    return asset, None


def _requested_asset(request, *, product_id=None, variant_id=None, current):
    # ``v`` is the asset id, not only a cache-buster: a success URL must keep
    # serving the asset it identifies even after a later replacement.
    raw = request.GET.get("v")
    if raw in (None, ""):
        return current
    try:
        asset_id = int(raw)
    except (TypeError, ValueError):
        return None
    if asset_id < 1:
        return None
    assets = ImageAsset.objects.filter(pk=asset_id)
    if variant_id is not None:
        assets = assets.filter(variant_id=variant_id)
    else:
        assets = assets.filter(product_id=product_id)
    return assets.first()


def _serve_image(request, asset, filename):
    if asset is None:
        return error_response(404, "image_not_found", "Imagem não encontrada.")
    try:
        handle = open_image(asset.storage_key)
    except ImageNotFound:
        return error_response(404, "image_not_found", "Imagem não encontrada.")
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
        filename=filename,
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    patch_vary_headers(response, ("Cookie",))
    return response


def _image_filename(asset, prefix, object_id):
    if asset is None:
        return f"{prefix}-{object_id}.img"
    extension = (
        asset.storage_key.rsplit(".", 1)[-1]
        if "." in asset.storage_key
        else "img"
    )
    return f"{prefix}-{object_id}.{extension}"


def _product_gallery_response(product, added=None):
    product.refresh_from_db(fields=["image"])
    assets = active_gallery_assets(product)
    by_id = {asset.pk: asset for asset in assets}

    def payload(asset):
        if asset is None:
            return None
        return image_payload(asset, product_image_asset_url(product, asset))

    cover = by_id.get(product.image_id)
    chosen = added if added is not None else cover
    return {
        "images": [payload(asset) for asset in assets],
        "cover": payload(cover),
        "image": payload(chosen),
    }


def _existing_gallery_reply(existing, info, product):
    if existing.product_id != product.pk or existing.kit_id is not None:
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
        product.refresh_from_db(fields=["image"])
        current = (
            image_payload(product.image, product_image_url(product))
            if product.image_id is not None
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


class ManagementProductGalleryView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def post(self, request, product_id):
        product = Product.objects.filter(pk=product_id).first()
        if product is None:
            return _not_found_product()
        uploaded, operation, error = _parse_upload(request)
        if error is not None:
            return error
        try:
            info = validate_image(uploaded)
        except ImageValidationError as exc:
            return field_error_response({"image": [str(exc)]})

        existing = ImageAsset.objects.filter(operation_id=operation).first()
        if existing is not None:
            asset, error = _existing_gallery_reply(existing, info, product)
            if error is not None:
                return error
            return private_json(
                _product_gallery_response(product, added=asset)
            )
        if active_gallery_count(product) >= max_gallery_images():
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
                locked = (
                    Product.objects.select_for_update()
                    .filter(pk=product.pk)
                    .first()
                )
                if locked is None:
                    delete_image_best_effort(key)
                    return _not_found_product()
                if active_gallery_count(locked) >= max_gallery_images():
                    delete_image_best_effort(key)
                    return field_error_response(gallery_limit_fields())
                asset = ImageAsset.objects.create(
                    operation_id=operation,
                    product=locked,
                    variant=None,
                    kit=None,
                    position=None,
                    storage_key=key,
                    content_type=info.content_type,
                    byte_size=len(info.data),
                    width=info.width,
                    height=info.height,
                    sha256=info.sha256,
                )
                append_gallery_image(locked, asset)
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
            asset, error = _existing_gallery_reply(
                existing, info, product
            )
            if error is not None:
                return error
            return private_json(
                _product_gallery_response(product, added=asset)
            )
        except Exception:
            delete_image_best_effort(key)
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir o upload.",
            )
        return private_json(_product_gallery_response(product, added=asset))


class ManagementProductGalleryImageView(View):
    http_method_names = ["patch", "delete"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def patch(self, request, product_id, asset_id):
        error = _parse_gallery_cover(request)
        if error is not None:
            return error
        with transaction.atomic():
            product = (
                Product.objects.select_for_update()
                .filter(pk=product_id)
                .first()
            )
            if product is None:
                return _not_found_product()
            asset = ImageAsset.objects.filter(
                pk=asset_id,
                product=product,
                position__isnull=False,
            ).first()
            if asset is None:
                return error_response(
                    404, "image_not_found", "Imagem não encontrada."
                )
            set_gallery_cover(product, asset)
            return private_json(_product_gallery_response(product))

    def delete(self, request, product_id, asset_id):
        with transaction.atomic():
            product = (
                Product.objects.select_for_update()
                .filter(pk=product_id)
                .first()
            )
            if product is None:
                return _not_found_product()
            asset = ImageAsset.objects.filter(
                pk=asset_id,
                product=product,
                position__isnull=False,
            ).first()
            if asset is None:
                return error_response(
                    404, "image_not_found", "Imagem não encontrada."
                )
            remove_gallery_image(product, asset)
            return private_json(_product_gallery_response(product))


class ManagementProductImageView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, product_id):
        product = Product.objects.select_related("image").filter(
            pk=product_id
        ).first()
        if product is None:
            return _not_found_product()
        asset = _requested_asset(
            request, product_id=product.pk, current=product.image
        )
        return _serve_image(
            request,
            asset,
            _image_filename(asset, "product", product.pk),
        )

    def post(self, request, product_id):
        product = Product.objects.filter(pk=product_id).first()
        if product is None:
            return _not_found_product()
        asset, error = _upload_image(request, product)
        if error is not None:
            return error
        return private_json(
            {
                "image": image_payload(
                    asset, product_image_url(product)
                )
            }
        )


class ManagementVariantImageView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        return _admin_dispatch(self, request, *args, **kwargs)

    def get(self, request, product_id, variant_id):
        variant = variant_detail(product_id, variant_id)
        if variant is None:
            return _not_found_variant()
        asset = _requested_asset(
            request, variant_id=variant.pk, current=variant.image
        )
        return _serve_image(
            request,
            asset,
            _image_filename(asset, "variant", variant.pk),
        )

    def post(self, request, product_id, variant_id):
        variant = variant_detail(product_id, variant_id)
        if variant is None:
            return _not_found_variant()
        asset, error = _upload_image(request, variant.product, variant)
        if error is not None:
            return error
        return private_json(
            {
                "image": image_payload(
                    asset, variant_image_url(product_id, variant)
                )
            }
        )
