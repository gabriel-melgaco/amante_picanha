from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from categories.models import Category
from categories.selectors import (
    descendant_ids,
    load_category_nodes,
    public_category_nodes,
)


def make(name, slug, **kwargs):
    return Category.objects.create(name=name, slug=slug, **kwargs)


class CategoryTreeSelectorTests(TestCase):
    def test_parent_deletion_is_protected(self):
        root = make("Raiz", "tree-raiz")
        make("Filha", "tree-filha", parent=root)

        with self.assertRaises(ProtectedError):
            root.delete()

    def test_database_rejects_self_parent(self):
        category = make("Raiz", "tree-self")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Category.objects.filter(pk=category.pk).update(
                parent_id=category.pk
            )

    def test_effective_state_comes_from_ancestors_without_rewriting_children(self):
        root = make("Raiz", "tree-root", is_active=False)
        child = make("Filha", "tree-child", parent=root, is_active=True)
        grandchild = make(
            "Neta", "tree-grandchild", parent=child, is_active=True
        )

        nodes = {node.category.pk: node for node in load_category_nodes()}
        self.assertTrue(nodes[child.pk].category.is_active)
        self.assertTrue(nodes[grandchild.pk].category.is_active)
        self.assertFalse(nodes[child.pk].effective_active)
        self.assertEqual(nodes[child.pk].blocked_by.pk, root.pk)
        self.assertEqual(nodes[grandchild.pk].blocked_by.pk, root.pk)
        self.assertEqual(
            [item.pk for item in nodes[grandchild.pk].path],
            [root.pk, child.pk, grandchild.pk],
        )
        self.assertFalse(
            {root.pk, child.pk, grandchild.pk}
            & {node.category.pk for node in public_category_nodes()}
        )

    def test_reactivation_preserves_child_own_state(self):
        root = make("Raiz", "tree-reactivate", is_active=False)
        child = make("Filha", "tree-reactivate-child", parent=root)
        child.is_active = False
        child.save(update_fields=["is_active"])
        root.is_active = True
        root.save(update_fields=["is_active"])

        nodes = {node.category.pk: node for node in load_category_nodes()}
        self.assertFalse(nodes[child.pk].effective_active)
        self.assertFalse(nodes[child.pk].category.is_active)

    def test_sibling_order_is_sort_order_then_name_then_id(self):
        first = make("Zulu", "tree-order-zulu", sort_order=1)
        second = make("Alpha", "tree-order-alpha", sort_order=1)
        third = make("Primeira", "tree-order-first", sort_order=0)
        child = make("Filha", "tree-order-child", parent=second)
        nodes = load_category_nodes()
        ids = [node.category.pk for node in nodes]
        subtree = [pk for pk in ids if pk in {first.pk, second.pk, third.pk, child.pk}]

        self.assertEqual(subtree[:2], [third.pk, second.pk])
        self.assertEqual(subtree[2], child.pk)
        self.assertEqual(subtree[3], first.pk)

    def test_descendant_ids_and_single_query(self):
        root = make("Raiz", "tree-desc-root")
        child = make("Filha", "tree-desc-child", parent=root)
        grandchild = make(
            "Neta", "tree-desc-grandchild", parent=child
        )

        with self.assertNumQueries(1):
            nodes = load_category_nodes()
        self.assertEqual(
            descendant_ids(root.pk, nodes),
            {child.pk, grandchild.pk},
        )

    def test_path_label_uses_names(self):
        root = make("Facas", "tree-path-root")
        child = make("Caça", "tree-path-child", parent=root)
        nodes = {node.category.pk: node for node in load_category_nodes()}

        self.assertEqual(
            " / ".join(item.name for item in nodes[child.pk].path),
            "Facas / Caça",
        )
