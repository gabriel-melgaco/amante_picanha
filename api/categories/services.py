import re
import unicodedata

from django.db import IntegrityError, connection, transaction

from .models import Category

NAME_MAX_LENGTH = 120
DESCRIPTION_MAX_LENGTH = 2000
SLUG_MAX_LENGTH = 80
SORT_ORDER_MAX = 2**31 - 1

# Fixed advisory-lock key for every category writer in this application.
TREE_LOCK_KEY = 0x43415453  # "CATS"

EDITABLE_FIELDS = frozenset(
    {"name", "description", "slug", "parent", "sort_order", "is_active"}
)


class CategoryError(Exception):
    """Base class for category domain refusals."""


class CategoryValidationError(CategoryError):
    def __init__(self, fields):
        self.fields = dict(fields)
        super().__init__("Invalid category data.")


class CategoryNotFound(CategoryError):
    pass


class SlugConflict(CategoryError):
    pass


class CategoryConflict(CategoryError):
    pass


def normalize_slug(value):
    text = unicodedata.normalize("NFKD", value)
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return re.sub(r"-{2,}", "-", text).strip("-")


def _text(value, field, *, maximum, required):
    if not isinstance(value, str):
        raise CategoryValidationError({field: ["Deve ser um texto."]})
    if "\x00" in value:
        raise CategoryValidationError({field: ["Texto inválido."]})
    value = value.strip()
    if required and not value:
        raise CategoryValidationError({field: ["Este campo é obrigatório."]})
    if len(value) > maximum:
        raise CategoryValidationError({field: ["Texto muito longo."]})
    return value


def _sort_order(value):
    if not isinstance(value, int) or isinstance(value, bool):
        raise CategoryValidationError(
            {"sort_order": ["Deve ser um inteiro não negativo."]}
        )
    if not 0 <= value <= SORT_ORDER_MAX:
        raise CategoryValidationError(
            {"sort_order": ["Deve ser um inteiro não negativo."]}
        )
    return value


def _boolean(value):
    if not isinstance(value, bool):
        raise CategoryValidationError(
            {"is_active": ["Deve ser verdadeiro ou falso."]}
        )
    return value


def _slug(value):
    if not isinstance(value, str):
        raise CategoryValidationError({"slug": ["Deve ser um texto."]})
    normalized = normalize_slug(value)
    if not normalized:
        raise CategoryValidationError(
            {"slug": ["Informe um slug com letras ou números."]}
        )
    if len(normalized) > SLUG_MAX_LENGTH:
        raise CategoryValidationError({"slug": ["Texto muito longo."]})
    return normalized


def _lock_tree():
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [TREE_LOCK_KEY])
        return
    # shortcut: this fallback only keeps non-PostgreSQL development writers
    # ordered; the concurrency guarantee is PostgreSQL advisory-lock based.
    list(Category.objects.select_for_update().values_list("pk", flat=True))


def _locked_category(category_id):
    return (
        Category.objects.select_for_update()
        .filter(pk=category_id)
        .first()
    )


def _resolve_parent(parent_id, *, category_id=None):
    if parent_id is None:
        return None
    if (
        not isinstance(parent_id, int)
        or isinstance(parent_id, bool)
        or not 1 <= parent_id <= 2**63 - 1
    ):
        raise CategoryValidationError(
            {"parent": ["ID de categoria pai inválido."]}
        )

    parent = _locked_category(parent_id)
    if parent is None:
        raise CategoryValidationError(
            {"parent": ["Categoria pai não encontrada."]}
        )
    if category_id is not None and parent.pk == category_id:
        raise CategoryValidationError(
            {"parent": ["Uma categoria não pode ser filha dela mesma."]}
        )

    if category_id is not None:
        seen = set()
        current = parent
        while current is not None:
            if current.pk in seen:
                raise CategoryConflict("A árvore de categorias está inconsistente.")
            seen.add(current.pk)
            if current.pk == category_id:
                raise CategoryValidationError(
                    {"parent": ["O pai escolhido é descendente desta categoria."]}
                )
            current = (
                _locked_category(current.parent_id)
                if current.parent_id is not None
                else None
            )
    return parent


def _raise_slug_taken():
    raise SlugConflict("slug already exists")


def create_category(
    *,
    name,
    description="",
    slug=None,
    parent=None,
    sort_order=0,
    is_active=True,
):
    name = _text(name, "name", maximum=NAME_MAX_LENGTH, required=True)
    description = _text(
        description, "description", maximum=DESCRIPTION_MAX_LENGTH, required=False
    )
    sort_order = _sort_order(sort_order)
    is_active = _boolean(is_active)
    slug = _slug(slug) if slug not in (None, "") else _slug(name)

    with transaction.atomic():
        _lock_tree()
        parent_category = _resolve_parent(parent)
        if Category.objects.filter(slug=slug).exists():
            _raise_slug_taken()
        try:
            with transaction.atomic():
                return Category.objects.create(
                    name=name,
                    description=description,
                    slug=slug,
                    parent=parent_category,
                    sort_order=sort_order,
                    is_active=is_active,
                )
        except IntegrityError as exc:
            if Category.objects.filter(slug=slug).exists():
                raise SlugConflict("slug already exists") from exc
            raise CategoryConflict("category write conflict") from exc


def update_category(category_id, changes):
    unknown = set(changes) - EDITABLE_FIELDS
    if unknown:
        raise CategoryValidationError({"non_field_errors": ["Campo desconhecido."]})
    if not changes:
        raise CategoryValidationError(
            {"non_field_errors": ["Nenhum campo para atualizar."]}
        )

    with transaction.atomic():
        _lock_tree()
        category = _locked_category(category_id)
        if category is None:
            raise CategoryNotFound("category not found")

        if "name" in changes:
            category.name = _text(
                changes["name"], "name", maximum=NAME_MAX_LENGTH, required=True
            )
        if "description" in changes:
            category.description = _text(
                changes["description"],
                "description",
                maximum=DESCRIPTION_MAX_LENGTH,
                required=False,
            )
        if "sort_order" in changes:
            category.sort_order = _sort_order(changes["sort_order"])
        if "is_active" in changes:
            category.is_active = _boolean(changes["is_active"])
        if "parent" in changes:
            category.parent = _resolve_parent(
                changes["parent"], category_id=category.pk
            )
        if "slug" in changes:
            slug = _slug(changes["slug"])
            if (
                Category.objects.filter(slug=slug)
                .exclude(pk=category.pk)
                .exists()
            ):
                _raise_slug_taken()
            category.slug = slug

        try:
            with transaction.atomic():
                category.save()
        except IntegrityError as exc:
            if "slug" in changes and Category.objects.filter(
                slug=category.slug
            ).exclude(pk=category.pk).exists():
                raise SlugConflict("slug already exists") from exc
            raise CategoryConflict("category write conflict") from exc
        return category
