import json
import threading

from django.db import connections
from django.test import TestCase, TransactionTestCase

from accounts.tests.utils import APITestCase
from content.models import HomeContent
from content.services import (
    EDITABLE_FIELDS,
    HomeContentConflict,
    HomeContentValidationError,
    get_home_content,
    update_home_content,
)

EXPECTED_DEFAULTS = {
    "hero_eyebrow": "Amante da Picanha",
    "hero_title_line1": "Acessórios personalizados",
    "hero_title_line2": "para churrasco",
    "cut_eyebrow": "O corte",
    "cut_title": "O fio da lâmina.",
    "cut_body": (
        "Do calcanhar, junto ao cabo, até a ponta, o fio desenha uma curva "
        "suave. Na aproximação, a faixa polida junto ao gume reflete a luz e "
        "destaca a linha de corte sobre a face texturizada da lâmina."
    ),
    "cup_identity_eyebrow": "O copo · Personalização",
    "cup_identity_title": "Sua paixão em cada brinde.",
    "cup_identity_body": (
        "A personalização leva para o copo aquilo que representa você. O "
        "escudo do seu time dá identidade à peça e torna cada encontro ao "
        "redor da churrasqueira ainda mais seu."
    ),
    "profile_eyebrow": "O perfil",
    "profile_title": "O dorso da faca.",
    "profile_body": (
        "Vista de lado, a lâmina é larga junto ao cabo e se estreita em "
        "direção à ponta. A câmera revela o perfil, a espessura e os detalhes "
        "da versão escolhida."
    ),
    "cup_set_eyebrow": "O copo · Seu conjunto",
    "cup_set_title": "Uma identidade, cada detalhe.",
    "cup_set_body": (
        "Faca e copo compartilham a mesma inspiração. A personalização conecta "
        "as peças em um conjunto com a sua cara, para acompanhar seus "
        "churrascos ou presentear quem divide essa paixão."
    ),
    "grip_eyebrow": "A empunhadura",
    "grip_title": "Os detalhes do cabo.",
    "grip_body": (
        "As cores, os materiais e os desenhos acompanham o contorno arredondado "
        "da empunhadura. Escolha um time para explorar sua personalização na "
        "lâmina e no cabo."
    ),
    "scroll_cue": "Role para explorar",
    "featured_title": "Destaques",
    "collection_note": "Preços e disponibilidade sujeitos a confirmação.",
    "custom_order_title": "Não encontrou o que procurava?",
    "custom_order_body": (
        "Fale com nossa equipe e encomende uma faca personalizada do seu jeito."
    ),
    "custom_order_cta_label": "Encomendar faca personalizada",
    "custom_order_url": (
        "https://api.whatsapp.com/send?phone=5522981866809&text="
        "Ol%C3%A1!%20Gostaria%20de%20encomendar%20uma%20faca%20personalizada."
        "%20Podem%20me%20ajudar%3F"
    ),
    "footer_brand": "© Amante da Picanha",
    "footer_document": "CNPJ 42.442.510/0001-57",
    "footer_about_prefix": "Marca e fotos dos produtos do",
    "footer_about_link_label": "site oficial da Amante da Picanha",
    "footer_about_url": "https://www.amantedapicanha.com/",
    "footer_about_suffix": ". Os preços desta apresentação são ilustrativos.",
    "footer_contact_prefix": "Atendimento por",
    "footer_whatsapp_label": "WhatsApp (22) 98186-6809",
    "footer_whatsapp_url": "https://api.whatsapp.com/send?phone=5522981866809",
    "footer_contact_email_prefix": "ou pelo e-mail",
    "footer_email": "carlao.a_oliveira@hotmail.com",
    "social_instagram_url": "https://www.instagram.com/amante_da_picanha/",
    "social_facebook_url": "https://www.facebook.com/amantedapicanha20",
    "social_whatsapp_url": "https://api.whatsapp.com/send?phone=5522981866809",
}


class HomeContentServiceTests(TestCase):
    def test_home_content_model_defaults_match_spec(self):
        self.assertEqual(len(EDITABLE_FIELDS), 39)
        self.assertEqual(tuple(EXPECTED_DEFAULTS), EDITABLE_FIELDS)
        content = HomeContent()
        for field, expected in EXPECTED_DEFAULTS.items():
            with self.subTest(field=field):
                self.assertEqual(getattr(content, field), expected)
        self.assertEqual(content.version, 0)

    def test_get_home_content_returns_defaults_without_writing(self):
        content = get_home_content()
        self.assertEqual(content.pk, 1)
        self.assertEqual(content.version, 0)
        self.assertIsNone(content.updated_at)
        self.assertEqual(HomeContent.objects.count(), 0)

    def test_update_home_content_partial_trims_and_increments_version(self):
        updated = update_home_content(
            {
                "hero_eyebrow": "  Novo topo  ",
                "footer_email": "  novo@example.com ",
            },
            0,
        )
        self.assertEqual(updated.pk, 1)
        self.assertEqual(updated.hero_eyebrow, "Novo topo")
        self.assertEqual(updated.footer_email, "novo@example.com")
        self.assertEqual(
            updated.footer_brand, EXPECTED_DEFAULTS["footer_brand"]
        )
        self.assertEqual(updated.version, 1)
        self.assertIsNotNone(updated.updated_at)
        self.assertEqual(HomeContent.objects.count(), 1)

        second = update_home_content({"featured_title": "Selecionados"}, 1)
        self.assertEqual(second.featured_title, "Selecionados")
        self.assertEqual(second.hero_eyebrow, "Novo topo")
        self.assertEqual(second.version, 2)

    def test_update_rejects_invalid_fields_atomically(self):
        invalid_cases = [
            ("hero_eyebrow", 123),
            ("hero_eyebrow", "   "),
            ("hero_eyebrow", "x" * 81),
            ("hero_eyebrow", "Linha\nquebrada"),
            ("hero_eyebrow", "abc\x00"),
            ("cut_body", "x" * 601),
            ("custom_order_url", "http://example.com"),
            ("custom_order_url", "https://user:pass@example.com/"),
            ("custom_order_url", "javascript:alert(1)"),
            ("custom_order_url", "https://example.com/\n"),
            ("custom_order_url", "https://"),
            ("custom_order_url", "https://example.com/" + "a" * 490),
            ("footer_email", "sem-arroba"),
        ]
        for field, value in invalid_cases:
            with self.subTest(field=field, value=repr(value)[:30]):
                companion = (
                    {"featured_title": "Título válido"}
                    if field == "hero_eyebrow"
                    else {"hero_eyebrow": "Válido"}
                )
                with self.assertRaises(HomeContentValidationError) as ctx:
                    update_home_content({**companion, field: value}, 0)
                self.assertIn(field, ctx.exception.fields)
                self.assertEqual(HomeContent.objects.count(), 0)

        accepted = update_home_content(
            {
                "hero_eyebrow": "x" * 80,
                "cut_body": "y" * 600,
                "custom_order_url": (
                    "  https://example.com/path?x=1&y=2  "
                ),
            },
            0,
        )
        self.assertEqual(accepted.hero_eyebrow, "x" * 80)
        self.assertEqual(len(accepted.cut_body), 600)
        self.assertEqual(
            accepted.custom_order_url, "https://example.com/path?x=1&y=2"
        )

    def test_update_rejects_unknown_and_empty_changes(self):
        for changes in ({"desconhecido": "x"}, {}):
            with self.subTest(changes=changes):
                with self.assertRaises(HomeContentValidationError) as ctx:
                    update_home_content(changes, 0)
                self.assertIn("non_field_errors", ctx.exception.fields)
                self.assertEqual(HomeContent.objects.count(), 0)

        for version in (True, "0", -1, 2**31):
            with self.subTest(version=version):
                with self.assertRaises(HomeContentValidationError) as ctx:
                    update_home_content({"hero_eyebrow": "Válido"}, version)
                self.assertIn("expected_version", ctx.exception.fields)
                self.assertEqual(HomeContent.objects.count(), 0)

        with self.assertRaises(HomeContentValidationError) as ctx:
            update_home_content({"hero_eyebrow": "Válido"}, None)
        self.assertIn("expected_version", ctx.exception.fields)

    def test_validation_matches_client_boundaries(self):
        accepted = update_home_content(
            {
                "hero_eyebrow": "😀" * 40,
                "custom_order_url": "HTTPS://example.com/x",
                "footer_email": "user+tag@example.com.br",
                "featured_title": " \ufeffTexto\ufeff ",
            },
            0,
        )
        self.assertEqual(accepted.hero_eyebrow, "😀" * 40)
        self.assertEqual(
            accepted.custom_order_url, "HTTPS://example.com/x"
        )
        self.assertEqual(accepted.footer_email, "user+tag@example.com.br")
        self.assertEqual(accepted.featured_title, "Texto")

        invalid = [
            ("footer_email", "user@localhost"),
            ("footer_email", "a@b.c"),
            ("hero_eyebrow", "😀" * 41),
            ("hero_eyebrow", "\ufeff"),
            ("custom_order_url", "https:example.com"),
        ]
        for field, value in invalid:
            with self.subTest(field=field, value=repr(value)[:30]):
                with self.assertRaises(HomeContentValidationError) as ctx:
                    update_home_content({field: value}, 1)
                self.assertIn(field, ctx.exception.fields)
        stored = HomeContent.objects.get(pk=1)
        self.assertEqual(stored.version, 1)
        self.assertEqual(stored.hero_eyebrow, "😀" * 40)
        self.assertEqual(stored.footer_email, "user+tag@example.com.br")

    def test_update_conflict_does_not_overwrite(self):
        winner = update_home_content({"hero_eyebrow": "Primeiro"}, 0)
        self.assertEqual(winner.version, 1)
        with self.assertRaises(HomeContentConflict) as ctx:
            update_home_content({"hero_eyebrow": "Segundo"}, 0)
        self.assertEqual(ctx.exception.code, "home_content_conflict")
        self.assertEqual(
            ctx.exception.detail,
            "Os textos mudaram em outra sessão. Recarregue antes de salvar.",
        )
        stored = HomeContent.objects.get(pk=1)
        self.assertEqual(stored.hero_eyebrow, "Primeiro")
        self.assertEqual(stored.version, 1)


class HomeContentConcurrencyTests(TransactionTestCase):
    def test_concurrent_initial_updates_only_one_wins(self):
        barrier = threading.Barrier(2)
        results = {}

        def worker(index):
            barrier.wait(timeout=5)
            try:
                content = update_home_content(
                    {"hero_eyebrow": f"Topo {index}"}, 0
                )
                results[index] = ("ok", content.version)
            except HomeContentConflict:
                results[index] = ("conflict", None)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=worker, args=(index,))
            for index in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        self.assertEqual(
            sorted(kind for kind, _version in results.values()),
            ["conflict", "ok"],
        )
        self.assertEqual(
            [version for kind, version in results.values() if kind == "ok"],
            [1],
        )
        self.assertEqual(HomeContent.objects.count(), 1)
        self.assertEqual(HomeContent.objects.get(pk=1).version, 1)


class HomeContentAPITests(APITestCase):
    public_url = "/api/content/home/"
    management_url = "/api/management/content/home/"

    def make_admin(self):
        user = self.create_user(
            "admin-home@example.com", verified=True
        )
        self.grant_admin(user)
        self.client.force_login(user)
        return user

    def patch_home(self, payload, token=None):
        if token is None:
            token = self.csrf_token()
        return self.client.patch(
            self.management_url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def assert_private(self, response):
        self.assert_no_store(response)
        self.assertIn("Cookie", response["Vary"])

    def test_public_endpoint_returns_defaults_and_updates_without_caching(
        self,
    ):
        response = self.client.get(self.public_url)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), {"content"})
        self.assertEqual(set(body["content"]), set(EXPECTED_DEFAULTS))
        self.assertEqual(body["content"], EXPECTED_DEFAULTS)
        self.assertEqual(HomeContent.objects.count(), 0)
        self.assert_private(response)

        post = self.client.post(self.public_url)
        self.assertEqual(post.status_code, 405)
        self.assertEqual(post.json()["code"], "method_not_allowed")

        update_home_content({"hero_eyebrow": "Topo atualizado"}, 0)
        refreshed = self.client.get(self.public_url)
        self.assertEqual(
            refreshed.json()["content"]["hero_eyebrow"], "Topo atualizado"
        )

    def test_management_auth_gate(self):
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

        response = self.patch_home(
            {"expected_version": 0, "hero_eyebrow": "Anônimo"}
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

        plain = self.create_user("plain-home@example.com", verified=True)
        self.client.force_login(plain)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "admin_access_denied")

        unverified = self.create_user(
            "unverified-home@example.com", verified=False
        )
        self.client.force_login(unverified)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["code"], "email_verification_required"
        )

        inactive = self.create_user(
            "inactive-home@example.com", verified=True
        )
        self.client.force_login(inactive)
        type(inactive).objects.filter(pk=inactive.pk).update(is_active=False)
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "authentication_required")

        self.make_admin()
        response = self.client.get(self.management_url)
        self.assertEqual(response.status_code, 200)
        content = response.json()["content"]
        self.assertEqual(
            set(content), set(EXPECTED_DEFAULTS) | {"version", "updated_at"}
        )
        for field, value in EXPECTED_DEFAULTS.items():
            self.assertEqual(content[field], value)
        self.assertEqual(content["version"], 0)
        self.assertIsNone(content["updated_at"])
        self.assertEqual(HomeContent.objects.count(), 0)
        self.assert_private(response)

    def test_patch_updates_partially_and_enforces_version(self):
        self.make_admin()
        response = self.patch_home(
            {"expected_version": 0, "hero_eyebrow": "  Novo topo  "}
        )
        self.assertEqual(response.status_code, 200, response.content)
        content = response.json()["content"]
        self.assertEqual(content["hero_eyebrow"], "Novo topo")
        self.assertEqual(content["footer_email"], EXPECTED_DEFAULTS["footer_email"])
        self.assertEqual(content["version"], 1)
        self.assertIsInstance(content["updated_at"], str)
        self.assertEqual(HomeContent.objects.count(), 1)

        invalid = self.patch_home(
            {
                "expected_version": 1,
                "footer_email": "contato@example.com",
                "hero_eyebrow": "",
            }
        )
        self.assertEqual(invalid.status_code, 400)
        stored_after_invalid = HomeContent.objects.get(pk=1)
        self.assertEqual(
            stored_after_invalid.footer_email,
            EXPECTED_DEFAULTS["footer_email"],
        )
        self.assertEqual(stored_after_invalid.hero_eyebrow, "Novo topo")
        self.assertEqual(stored_after_invalid.version, 1)

        stale = self.patch_home(
            {"expected_version": 0, "hero_eyebrow": "Outro"}
        )
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["code"], "home_content_conflict")
        self.assertEqual(
            stale.json()["detail"],
            "Os textos mudaram em outra sessão. Recarregue antes de salvar.",
        )
        stored = HomeContent.objects.get(pk=1)
        self.assertEqual(stored.hero_eyebrow, "Novo topo")
        self.assertEqual(stored.version, 1)

        second = self.patch_home(
            {"expected_version": 1, "footer_email": "contato@example.com"}
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["content"]["version"], 2)
        self.assertEqual(
            second.json()["content"]["hero_eyebrow"], "Novo topo"
        )

    def test_patch_validation_and_expected_version_errors(self):
        self.make_admin()

        response = self.patch_home({})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertEqual(
            response.json()["fields"]["expected_version"],
            ["Informe a versão atual."],
        )

        for version in (True, -1, "0"):
            with self.subTest(expected_version=version):
                response = self.patch_home(
                    {"expected_version": version, "hero_eyebrow": "Ok"}
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("expected_version", response.json()["fields"])

        response = self.patch_home(
            {"expected_version": 0, "desconhecido": "x"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["fields"]["non_field_errors"],
            ["Campo desconhecido."],
        )

        response = self.patch_home({"expected_version": 0})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["fields"]["non_field_errors"],
            ["Nenhum campo para atualizar."],
        )

        invalid_cases = [
            ("hero_eyebrow", 123),
            ("hero_eyebrow", ""),
            ("hero_eyebrow", "   "),
            ("hero_eyebrow", "x" * 81),
            ("cut_body", "Linha\nquebrada"),
            ("custom_order_url", "http://example.com"),
            ("footer_email", "sem-arroba"),
        ]
        for field, value in invalid_cases:
            with self.subTest(field=field, value=repr(value)[:30]):
                response = self.patch_home(
                    {"expected_version": 0, field: value}
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "validation_error")
                self.assertIn(field, response.json()["fields"])
        self.assertEqual(HomeContent.objects.count(), 0)

    def test_patch_rejects_bad_body_and_csrf(self):
        self.make_admin()
        token = self.csrf_token()

        malformed = self.client.patch(
            self.management_url,
            data='{"expected_version":',
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(malformed.json()["code"], "invalid_json")

        array_body = self.client.patch(
            self.management_url,
            data="[]",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(array_body.status_code, 400)
        self.assertEqual(array_body.json()["code"], "invalid_payload")

        wrong_type = self.client.patch(
            self.management_url,
            data=json.dumps({"expected_version": 0, "hero_eyebrow": "x"}),
            content_type="text/plain",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(wrong_type.status_code, 415)
        self.assertEqual(
            wrong_type.json()["code"], "unsupported_media_type"
        )

        oversized = self.client.patch(
            self.management_url,
            data=json.dumps(
                {"expected_version": 0, "hero_eyebrow": "x" * 20000}
            ),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(oversized.json()["code"], "payload_too_large")

        put = self.put_json(
            self.management_url,
            {"expected_version": 0, "hero_eyebrow": "x"},
        )
        self.assertEqual(put.status_code, 405)
        self.assertEqual(put.json()["code"], "method_not_allowed")

        no_csrf = self.client.patch(
            self.management_url,
            data=json.dumps({"expected_version": 0, "hero_eyebrow": "x"}),
            content_type="application/json",
        )
        self.assertEqual(no_csrf.status_code, 403)
        self.assertEqual(no_csrf.json()["code"], "csrf_failed")

        ok = self.patch_home(
            {"expected_version": 0, "hero_eyebrow": "Com token"}, token
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["content"]["version"], 1)
