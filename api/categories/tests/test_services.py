from django.test import TestCase

from categories.models import Category
from categories.services import (
    CategoryNotFound,
    CategoryValidationError,
    SlugConflict,
    create_category,
    normalize_slug,
    update_category,
)


class SlugNormalizationTests(TestCase):
    def test_normalizes_accents_case_spaces_and_punctuation(self):
        self.assertEqual(normalize_slug("Tábuas & Cia"), "tabuas-cia")
        self.assertEqual(normalize_slug("  Faca   do Chef  "), "faca-do-chef")
        self.assertEqual(normalize_slug("A__B--C"), "a-b-c")

    def test_slug_is_derived_once_from_the_name(self):
        category = create_category(name="Faca do Chef")
        self.assertEqual(category.slug, "faca-do-chef")

        update_category(category.pk, {"name": "Outro Nome"})
        category.refresh_from_db()
        self.assertEqual(category.slug, "faca-do-chef")


class CategoryServiceTests(TestCase):
    def test_create_and_update_tree_without_changing_children(self):
        root = create_category(
            name="Raiz", description="desc", sort_order=2
        )
        child = create_category(name="Filha", parent=root.pk, sort_order=1)
        grandchild = create_category(name="Neta", parent=child.pk)

        update_category(root.pk, {"name": "Raiz editada", "is_active": False})
        root.refresh_from_db()
        child.refresh_from_db()
        grandchild.refresh_from_db()

        self.assertEqual(root.name, "Raiz editada")
        self.assertFalse(root.is_active)
        self.assertTrue(child.is_active)
        self.assertTrue(grandchild.is_active)
        self.assertEqual(child.parent_id, root.pk)
        self.assertEqual(grandchild.parent_id, child.pk)

    def test_explicit_slug_is_normalized_and_collision_is_refused(self):
        first = create_category(name="Primeira", slug="Tábuas & Cia")
        self.assertEqual(first.slug, "tabuas-cia")

        with self.assertRaises(SlugConflict):
            create_category(name="Segunda", slug="TABUAS CIA")

    def test_blank_create_slug_derives_from_name(self):
        category = create_category(name="Novos", slug="")
        self.assertEqual(category.slug, "novos")

    def test_long_derived_slug_is_refused_instead_of_truncated(self):
        with self.assertRaises(CategoryValidationError) as raised:
            create_category(name="x" * 120)
        self.assertIn("slug", raised.exception.fields)

    def test_invalid_values_are_refused(self):
        cases = (
            ({"name": ""}, "name"),
            ({"name": "x" * 121}, "name"),
            ({"name": "Ok", "description": "x" * 2001}, "description"),
            ({"name": "Ok", "slug": "!!!"}, "slug"),
            ({"name": "Ok", "sort_order": -1}, "sort_order"),
            ({"name": "Ok", "sort_order": True}, "sort_order"),
            ({"name": "Ok", "sort_order": 1.5}, "sort_order"),
            ({"name": "Ok", "is_active": "true"}, "is_active"),
            ({"name": "Ok", "parent": True}, "parent"),
            ({"name": "Ok", "parent": "1"}, "parent"),
        )
        for payload, field in cases:
            with self.subTest(field=field, payload=payload):
                with self.assertRaises(CategoryValidationError) as raised:
                    create_category(**payload)
                self.assertIn(field, raised.exception.fields)

    def test_missing_self_and_descendant_parent_are_refused(self):
        root = create_category(name="Raiz", slug="svc-root")
        child = create_category(name="Filha", parent=root.pk, slug="svc-child")

        with self.assertRaises(CategoryValidationError) as missing:
            create_category(name="Órfã", parent=999999)
        self.assertIn("parent", missing.exception.fields)

        with self.assertRaises(CategoryValidationError):
            update_category(root.pk, {"parent": root.pk})

        with self.assertRaises(CategoryValidationError):
            update_category(root.pk, {"parent": child.pk})

    def test_update_unknown_or_empty_payload_is_refused(self):
        category = create_category(name="Raiz", slug="svc-empty")

        with self.assertRaises(CategoryValidationError):
            update_category(category.pk, {})
        with self.assertRaises(CategoryValidationError):
            update_category(category.pk, {"active": True})
        with self.assertRaises(CategoryNotFound):
            update_category(999999, {"name": "Nada"})

    def test_slug_can_be_changed_explicitly_but_not_silently(self):
        category = create_category(name="Raiz", slug="svc-explicit")

        update_category(category.pk, {"slug": "Facas & Tábuas"})
        category.refresh_from_db()
        self.assertEqual(category.slug, "facas-tabuas")

        other = create_category(name="Outra", slug="svc-other")
        with self.assertRaises(SlugConflict):
            update_category(other.pk, {"slug": "facas-tabuas"})

    def test_parent_can_be_cleared(self):
        root = create_category(name="Raiz", slug="svc-clear-root")
        child = create_category(
            name="Filha", slug="svc-clear-child", parent=root.pk
        )

        update_category(child.pk, {"parent": None})
        child.refresh_from_db()
        self.assertIsNone(child.parent_id)
