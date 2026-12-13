from django.test import override_settings

from categories.models import Category
from categories.tests.utils import CategoriesAPITestCase


class CategoryAuthorizationTests(CategoriesAPITestCase):
    def test_anonymous_is_rejected(self):
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 401)
        self.assert_private(response)

    def test_common_client_is_rejected(self):
        self.make_admin(grant=False)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_staff_and_superuser_need_the_explicit_grant(self):
        self.make_admin("staff@example.com", grant=False, is_staff=True)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)

        self.make_admin(
            "root@example.com", grant=False, is_superuser=True
        )
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)

    def test_inactive_and_unverified_admins_are_rejected(self):
        self.make_admin("inactive@example.com", is_active=False)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 401)

        self.make_admin("unverified@example.com", verified=False)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )

    def test_revoked_grant_is_rejected_on_the_next_request(self):
        user = self.make_admin()
        self.assertEqual(self.client.get(self.management_url).status_code, 200)

        user.groups.clear()
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

    def test_writes_require_csrf(self):
        self.make_admin()
        response = self.client.post(
            self.management_url,
            data='{"name": "Sem CSRF"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "csrf_failed")

    def test_delete_and_put_are_method_not_allowed(self):
        self.make_admin()
        token = self.csrf_token()
        response = self.client.delete(
            self.management_url, HTTP_X_CSRFTOKEN=token
        )
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.json()["code"], "method_not_allowed")

        response = self.put_json(
            self.management_url, {"name": "Nope"}, token=token
        )
        self.assertEqual(response.status_code, 405)


class PublicCategoryTests(CategoriesAPITestCase):
    @override_settings(ACCOUNTS_API_ENABLED=False)
    def test_public_read_does_not_require_login_or_the_accounts_gate(self):
        Category.objects.create(name="Pública", slug="public-open")

        response = self.client.get(self.public_url)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertGreaterEqual(data["count"], 1)
        self.assertIn(
            "public-open", {item["slug"] for item in data["results"]}
        )

    def test_public_projection_excludes_inactive_subtrees_and_internal_fields(self):
        root = Category.objects.create(name="Raiz", slug="pub-root")
        Category.objects.create(name="Filha", slug="pub-child", parent=root)
        inactive = Category.objects.create(
            name="Inativa", slug="pub-inactive", is_active=False
        )
        Category.objects.create(
            name="Filha da inativa", slug="pub-blocked", parent=inactive
        )

        response = self.client.get(f"{self.public_url}?is_active=false")

        data = response.json()
        slugs = {item["slug"] for item in data["results"]}
        self.assertIn("pub-root", slugs)
        self.assertIn("pub-child", slugs)
        self.assertNotIn("pub-inactive", slugs)
        self.assertNotIn("pub-blocked", slugs)
        for item in data["results"]:
            self.assertEqual(
                set(item),
                {"id", "name", "slug", "parent_id", "path", "depth"},
            )
            self.assertNotIn("description", item)

    def test_public_list_only_supports_get(self):
        response = self.client.post(
            self.public_url,
            data="{}",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 405)

    def test_public_query_is_one_round_trip_for_the_whole_tree(self):
        root = Category.objects.create(name="Raiz", slug="pub-n1-root")
        child = Category.objects.create(
            name="Filha", slug="pub-n1-child", parent=root
        )
        Category.objects.create(
            name="Neta", slug="pub-n1-grandchild", parent=child
        )

        with self.assertNumQueries(1):
            response = self.client.get(self.public_url)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertGreaterEqual(data["count"], 3)
        self.assertIn(
            "pub-n1-grandchild",
            {item["slug"] for item in data["results"]},
        )


class CategoryCrudTests(CategoriesAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()

    def test_create_root_child_and_grandchild_with_paths(self):
        response = self.post_json(
            self.management_url,
            {
                "name": "  Caça  ",
                "description": "Peças de caça",
                "sort_order": 3,
            },
        )
        self.assertEqual(response.status_code, 201)
        self.assert_private(response)
        root = response.json()["category"]
        self.assertEqual(root["name"], "Caça")
        self.assertEqual(root["slug"], "caca")
        self.assertEqual(root["path"], "Caça")
        self.assertEqual(root["depth"], 0)
        self.assertTrue(root["is_active"])

        response = self.post_json(
            self.management_url,
            {"name": "Facas de caça", "parent": root["id"]},
        )
        self.assertEqual(response.status_code, 201)
        child = response.json()["category"]
        self.assertEqual(child["parent_id"], root["id"])
        self.assertEqual(child["path"], "Caça / Facas de caça")

        response = self.post_json(
            self.management_url,
            {"name": "Neta", "parent": child["id"]},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json()["category"]["path"],
            "Caça / Facas de caça / Neta",
        )

        detail = self.client.get(self.category_url(root["id"]))
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["category"]["description"], "Peças de caça")

    def test_name_edit_does_not_change_slug_and_slug_edit_is_explicit(self):
        created = self.post_json(
            self.management_url, {"name": "Nome antigo"}
        ).json()["category"]

        response = self.patch_json(
            self.category_url(created["id"]), {"name": "Nome novo"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["category"]["slug"], "nome-antigo")

        response = self.patch_json(
            self.category_url(created["id"]), {"slug": "Slug Novo"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["category"]["slug"], "slug-novo")

    def test_duplicate_slug_is_conflict_and_does_not_rename(self):
        first = self.post_json(
            self.management_url, {"name": "Primeira", "slug": "duplicado"}
        ).json()["category"]

        response = self.post_json(
            self.management_url, {"name": "Segunda", "slug": "duplicado"}
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "slug_conflict")
        self.assertEqual(
            Category.objects.get(pk=first["id"]).slug, "duplicado"
        )

    def test_validation_types_unknown_fields_and_computed_fields(self):
        payloads = (
            {"name": 1},
            {"name": "Ok", "description": None},
            {"name": "Ok", "slug": None},
            {"name": "Ok", "parent": True},
            {"name": "Ok", "parent": "1"},
            {"name": "Ok", "sort_order": True},
            {"name": "Ok", "sort_order": -1},
            {"name": "Ok", "is_active": "true"},
            {"name": "Ok", "path": "x"},
            {"name": "Ok", "active": True},
            {"name": "Ok", "unexpected_key": "secret"},
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                response = self.post_json(self.management_url, payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertNotIn("unexpected_key", response.content.decode())

    def test_missing_self_and_indirect_cycle_are_refused(self):
        root = self.post_json(
            self.management_url, {"name": "Raiz", "slug": "cycle-root"}
        ).json()["category"]
        child = self.post_json(
            self.management_url,
            {"name": "Filha", "slug": "cycle-child", "parent": root["id"]},
        ).json()["category"]

        for category_id, parent_id in (
            (root["id"], root["id"]),
            (root["id"], child["id"]),
        ):
            with self.subTest(category_id=category_id, parent_id=parent_id):
                response = self.patch_json(
                    self.category_url(category_id), {"parent": parent_id}
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("parent", response.json()["fields"])

        response = self.post_json(
            self.management_url, {"name": "Órfã", "parent": 999999}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("parent", response.json()["fields"])

    def test_empty_patch_and_missing_detail(self):
        created = self.post_json(
            self.management_url, {"name": "Alvo", "slug": "target"}
        ).json()["category"]

        response = self.patch_json(self.category_url(created["id"]), {})
        self.assertEqual(response.status_code, 400)

        response = self.client.get(self.category_url(999999))
        self.assertEqual(response.status_code, 404)
        response = self.patch_json(
            self.category_url(999999), {"name": "Nada"}
        )
        self.assertEqual(response.status_code, 404)

    def test_delete_is_not_part_of_the_contract(self):
        created = self.post_json(
            self.management_url, {"name": "Sem exclusão", "slug": "no-delete"}
        ).json()["category"]

        response = self.client.delete(
            self.category_url(created["id"]),
            HTTP_X_CSRFTOKEN=self.csrf_token(),
        )
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Category.objects.filter(pk=created["id"]).exists())

    def test_search_filters_and_blocked_reason(self):
        root = self.post_json(
            self.management_url, {"name": "Raiz busca", "slug": "search-root"}
        ).json()["category"]
        child = self.post_json(
            self.management_url,
            {
                "name": "Filha busca",
                "slug": "search-child",
                "parent": root["id"],
            },
        ).json()["category"]
        self.patch_json(
            self.category_url(root["id"]), {"is_active": False}
        )

        response = self.client.get(
            f"{self.management_url}?q=Raiz%20busca"
        )
        self.assertEqual(response.status_code, 200)
        rows = response.json()["results"]
        self.assertEqual(
            {row["id"] for row in rows}, {root["id"], child["id"]}
        )
        root_row = next(row for row in rows if row["id"] == root["id"])
        child_row = next(row for row in rows if row["id"] == child["id"])
        self.assertFalse(root_row["effective_active"])
        self.assertEqual(child_row["path"], "Raiz busca / Filha busca")

        response = self.client.get(
            f"{self.management_url}?available=false"
        )
        rows = response.json()["results"]
        child_row = next(row for row in rows if row["id"] == child["id"])
        self.assertTrue(child_row["is_active"])
        self.assertFalse(child_row["effective_active"])
        self.assertEqual(child_row["blocked_by"]["id"], root["id"])
        self.assertEqual(child_row["path"], "Raiz busca / Filha busca")

        response = self.client.get(f"{self.management_url}?q=search-child")
        self.assertEqual(response.json()["count"], 1)

        response = self.client.get(f"{self.management_url}?is_active=maybe")
        self.assertEqual(response.status_code, 400)


class CategoryAvailabilityTests(CategoriesAPITestCase):
    def setUp(self):
        super().setUp()
        self.make_admin()
        self.root = self.post_json(
            self.management_url, {"name": "Mãe", "slug": "avail-mother"}
        ).json()["category"]
        self.child = self.post_json(
            self.management_url,
            {"name": "Filha", "slug": "avail-child", "parent": self.root["id"]},
        ).json()["category"]

    def public_slugs(self):
        response = self.client.get(self.public_url)
        return {item["slug"] for item in response.json()["results"]}

    def test_inactive_mother_hides_child_but_keeps_own_state(self):
        response = self.patch_json(
            self.category_url(self.root["id"]), {"is_active": False}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("avail-mother", self.public_slugs())
        self.assertNotIn("avail-child", self.public_slugs())

        response = self.client.get(f"{self.management_url}?q=avail-child")
        child = response.json()["results"][0]
        self.assertTrue(child["is_active"])
        self.assertFalse(child["effective_active"])
        self.assertEqual(child["blocked_by"]["id"], self.root["id"])

    def test_reactivating_mother_preserves_inactive_child(self):
        self.patch_json(
            self.category_url(self.child["id"]), {"is_active": False}
        )
        self.patch_json(
            self.category_url(self.root["id"]), {"is_active": False}
        )
        self.patch_json(
            self.category_url(self.root["id"]), {"is_active": True}
        )

        response = self.client.get(f"{self.management_url}?q=avail-child")
        child = response.json()["results"][0]
        self.assertFalse(child["is_active"])
        self.assertFalse(child["effective_active"])
        self.assertNotIn("avail-child", self.public_slugs())

    def test_moving_parent_recalculates_the_whole_descendant(self):
        grandchild = self.post_json(
            self.management_url,
            {
                "name": "Neta",
                "slug": "avail-grandchild",
                "parent": self.child["id"],
            },
        ).json()["category"]
        other = self.post_json(
            self.management_url, {"name": "Outra", "slug": "avail-other"}
        ).json()["category"]
        self.patch_json(
            self.category_url(self.root["id"]), {"is_active": False}
        )
        self.assertNotIn("avail-grandchild", self.public_slugs())

        response = self.patch_json(
            self.category_url(self.child["id"]), {"parent": other["id"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["category"]["path"], "Outra / Filha"
        )
        self.assertIn("avail-child", self.public_slugs())
        self.assertIn("avail-grandchild", self.public_slugs())

        response = self.client.get(f"{self.management_url}?q=avail-grandchild")
        self.assertEqual(
            response.json()["results"][0]["blocked_by"], None
        )
        self.assertTrue(response.json()["results"][0]["effective_active"])
