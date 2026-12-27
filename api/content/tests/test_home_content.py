import threading

from django.db import connections
from django.test import TestCase, TransactionTestCase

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
