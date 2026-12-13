from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.http import JsonResponse
from django.views import View

from accounts.permissions import can_access_admin, has_verified_primary_email
from accounts.views import private_json

from .http import (
    build_create_values,
    error_response,
    field_error_response,
    parse_json_object,
    serialize_management,
    serialize_public,
    validate_payload,
)
from .selectors import category_node, load_category_nodes, public_category_nodes
from .services import (
    CategoryConflict,
    CategoryNotFound,
    CategoryValidationError,
    SlugConflict,
    create_category,
    update_category,
)

User = get_user_model()


def _admin_user(request):
    user = request.user
    if not user.is_authenticated:
        return None, error_response(
            401,
            "authentication_required",
            "Autenticação necessária.",
        )

    fresh = User.objects.filter(pk=user.pk).first()
    if fresh is None or not fresh.is_active:
        return None, error_response(403, "account_inactive", "Conta inativa.")
    if not has_verified_primary_email(fresh):
        return None, error_response(
            403,
            "email_verification_required",
            "É necessário confirmar o e-mail.",
        )
    if not can_access_admin(fresh):
        return None, error_response(
            403,
            "admin_access_denied",
            "Acesso administrativo negado.",
        )
    return fresh, None


def _service_error(exc):
    if isinstance(exc, CategoryValidationError):
        return field_error_response(exc.fields)
    if isinstance(exc, CategoryNotFound):
        return error_response(404, "not_found", "Categoria não encontrada.")
    if isinstance(exc, SlugConflict):
        return error_response(
            409,
            "slug_conflict",
            "O slug já está em uso.",
            fields={"slug": ["Este slug já está em uso."]},
        )
    if isinstance(exc, (CategoryConflict, DatabaseError)):
        return error_response(
            409,
            "request_conflict",
            "Não foi possível concluir a operação.",
        )
    raise exc


def _query_bool(request, name):
    raw = request.GET.get(name)
    if raw is None:
        return None, None
    if raw == "true":
        return True, None
    if raw == "false":
        return False, None
    return None, field_error_response(
        {name: ["Use true ou false."]}
    )


def _search_text(value):
    return value.casefold()


class PublicCategoryListView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return error_response(405, "method_not_allowed", "Método não permitido.")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        nodes = public_category_nodes()
        return JsonResponse(
            {
                "count": len(nodes),
                "results": [serialize_public(node) for node in nodes],
            }
        )


class ManagementCategoryListView(View):
    http_method_names = ["get", "post"]

    def dispatch(self, request, *args, **kwargs):
        user, error = _admin_user(request)
        if error is not None:
            return error
        if request.method.lower() not in self.http_method_names:
            return error_response(405, "method_not_allowed", "Método não permitido.")
        self.user = user
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        query = request.GET.get("q", "").strip()
        if len(query) > 120:
            return field_error_response({"q": ["Busca muito longa."]})
        own_active, error = _query_bool(request, "is_active")
        if error is not None:
            return error
        effective, error = _query_bool(request, "available")
        if error is not None:
            return error

        needle = _search_text(query) if query else ""
        nodes = load_category_nodes()
        if own_active is not None:
            nodes = [
                node for node in nodes if node.category.is_active is own_active
            ]
        if effective is not None:
            nodes = [
                node for node in nodes if node.effective_active is effective
            ]
        if needle:
            nodes = [
                node
                for node in nodes
                if needle in _search_text(node.category.name)
                or needle in _search_text(node.category.slug)
                or needle in _search_text(" / ".join(item.name for item in node.path))
            ]
        return private_json(
            {
                "count": len(nodes),
                "results": [serialize_management(node) for node in nodes],
            }
        )

    def post(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_payload(data, create=True)
        if errors:
            return field_error_response(errors)
        try:
            category = create_category(**build_create_values(data))
        except (
            CategoryValidationError,
            CategoryNotFound,
            SlugConflict,
            CategoryConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        node = category_node(category.pk)
        if node is None:
            return error_response(
                409,
                "request_conflict",
                "Não foi possível concluir a operação.",
            )
        return private_json(
            {"category": serialize_management(node)},
            status=201,
        )


class ManagementCategoryDetailView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        user, error = _admin_user(request)
        if error is not None:
            return error
        if request.method.lower() not in self.http_method_names:
            return error_response(405, "method_not_allowed", "Método não permitido.")
        self.user = user
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, category_id):
        node = category_node(category_id)
        if node is None:
            return error_response(404, "not_found", "Categoria não encontrada.")
        return private_json({"category": serialize_management(node)})

    def patch(self, request, category_id):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        errors = validate_payload(data, create=False)
        if errors:
            return field_error_response(errors)
        try:
            category = update_category(category_id, data)
        except (
            CategoryValidationError,
            CategoryNotFound,
            SlugConflict,
            CategoryConflict,
            DatabaseError,
        ) as exc:
            return _service_error(exc)
        node = category_node(category.pk)
        if node is None:
            return error_response(404, "not_found", "Categoria não encontrada.")
        return private_json({"category": serialize_management(node)})