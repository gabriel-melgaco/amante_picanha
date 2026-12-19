import json
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from categories.services import create_category
from listings.models import Listing
from listings.services import (
    create_listing,
    end_listing,
    pause_listing,
    publish_listing,
)
from products.models import Variant
from products.services import (
    create_product,
    create_variant,
    update_product,
    update_variant,
)


class PublicListingAPITests(TestCase):
    def setUp(self):
        self.category = create_category(name="Facas", slug="facas-publico")
        self.product = create_product(
            name="Faca Heineken", category=self.category.pk
        )
        self.variant = create_variant(
            self.product.pk,
            sku="HEI-9",
            label="9 polegadas",
            base_price="329.90",
            attributes={"aço": "carbono"},
        )
        self.second = create_variant(
            self.product.pk,
            sku="HEI-10",
            label="10 polegadas",
            base_price="399.90",
        )

    def fresh_campaign(
        self,
        *,
        name="Faca Heineken",
        category=None,
        base="329.90",
        publish=True,
        **kwargs,
    ):
        category = category or self.category
        product = create_product(name=name, category=category.pk)
        variant = create_variant(
            product.pk,
            sku=f"SKU-{product.pk}",
            label="Padrão",
            base_price=base,
        )
        listing = create_listing(
            product_id=product.pk,
            variants=[{"variant": variant.pk}],
            **kwargs,
        )
        if publish:
            listing = publish_listing(listing.pk)
        return listing, product, variant

    def campaign(self, *, variants=None, publish=True, **kwargs):
        listing = create_listing(
            product_id=self.product.pk,
            variants=variants or [{"variant": self.variant.pk}],
            **kwargs,
        )
        if publish:
            listing = publish_listing(listing.pk)
        return listing

    def get_json(self, path):
        response = self.client.get(path)
        return response, (
            response.json()
            if response["Content-Type"].startswith("application/json")
            else None
        )

    def test_only_public_in_window_campaigns_are_listed(self):
        published, published_product, _ = self.fresh_campaign()
        self.fresh_campaign(publish=False)
        self.fresh_campaign(starts_at=timezone.now() + timedelta(days=2))
        paused, _, _ = self.fresh_campaign()
        pause_listing(paused.pk)
        ended, _, _ = self.fresh_campaign()
        end_listing(ended.pk)

        response, data = self.get_json("/api/listings/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["slug"], published.slug)

        published_product.is_active = False
        published_product.save(update_fields=["is_active"])
        _, data = self.get_json("/api/listings/")
        self.assertEqual(data["count"], 0)

        published_product.is_active = True
        published_product.save(update_fields=["is_active"])
        self.category.is_active = False
        self.category.save(update_fields=["is_active"])
        _, data = self.get_json("/api/listings/")
        self.assertEqual(data["count"], 0)

    def test_sold_out_listing_stays_visible_and_variant_is_unavailable(self):
        listing = self.campaign(
            variants=[
                {"variant": self.variant.pk},
                {"variant": self.second.pk},
            ]
        )
        Variant.objects.filter(pk=self.second.pk).update(stock_quantity=4)
        update_variant(
            self.product.pk,
            self.second.pk,
            {
                "shipping_weight_kg": "1.250",
                "shipping_length_cm": "32.50",
                "shipping_width_cm": "12.40",
                "shipping_height_cm": "5.30",
            },
        )

        _, data = self.get_json("/api/listings/")
        self.assertEqual(data["count"], 1)
        self.assertFalse(data["results"][0]["sold_out"])
        self.assertEqual(data["results"][0]["variant_count"], 2)

        detail = self.get_json(f"/api/listings/{listing.slug}/")[1]
        by_label = {item["label"]: item for item in detail["listing"]["variants"]}
        self.assertFalse(by_label["9 polegadas"]["available"])
        self.assertTrue(by_label["9 polegadas"]["sold_out"])
        self.assertTrue(by_label["10 polegadas"]["available"])
        self.assertFalse(detail["listing"]["sold_out"])

        Variant.objects.filter(pk=self.second.pk).update(stock_quantity=0)
        detail = self.get_json(f"/api/listings/{listing.slug}/")[1]
        self.assertTrue(detail["listing"]["sold_out"])
        self.assertTrue(all(
            item["sold_out"] for item in detail["listing"]["variants"]
        ))

    def test_offer_discount_is_computed_server_side(self):
        listing = self.campaign(
            variants=[
                {"variant": self.variant.pk, "offer_price": "299.90"}
            ]
        )
        _, data = self.get_json("/api/listings/")
        item = data["results"][0]
        self.assertEqual(item["product"]["name"], "Faca Heineken")
        self.assertEqual(item["price_from"], "299.90")
        self.assertEqual(item["base_price_from"], "329.90")
        self.assertEqual(item["discount_percent"], "9.09")

        detail = self.get_json(f"/api/listings/{listing.slug}/")[1]
        variant = detail["listing"]["variants"][0]
        self.assertEqual(variant["base_price"], "329.90")
        self.assertEqual(variant["offer_price"], "299.90")
        self.assertEqual(variant["effective_price"], "299.90")
        self.assertEqual(variant["discount_percent"], "9.09")

    def test_price_from_uses_the_cheapest_variant_effective_price(self):
        self.campaign(
            variants=[
                {"variant": self.variant.pk, "offer_price": "299.90"},
                {"variant": self.second.pk, "offer_price": "289.90"},
            ]
        )
        _, data = self.get_json("/api/listings/")
        item = data["results"][0]
        self.assertEqual(item["variant_count"], 2)
        self.assertEqual(item["price_from"], "289.90")
        self.assertEqual(item["base_price_from"], "399.90")
        self.assertEqual(item["discount_percent"], "27.51")

    def test_without_offer_the_base_price_is_effective(self):
        self.campaign()
        _, data = self.get_json("/api/listings/")
        item = data["results"][0]
        self.assertEqual(item["price_from"], "329.90")
        self.assertEqual(item["base_price_from"], "329.90")
        self.assertIsNone(item["discount_percent"])

    def test_one_card_per_listing_even_with_two_variants(self):
        self.campaign(
            variants=[
                {"variant": self.variant.pk},
                {"variant": self.second.pk},
            ]
        )
        _, data = self.get_json("/api/listings/")
        self.assertEqual(data["count"], 1)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["variant_count"], 2)

    def test_featured_filter_and_order(self):
        start = timezone.now() - timedelta(hours=1)
        first, _, _ = self.fresh_campaign(
            starts_at=start, featured=True, sort_order=5
        )
        second, _, _ = self.fresh_campaign(
            starts_at=start, featured=True, sort_order=1
        )
        self.fresh_campaign(starts_at=start, featured=False)

        _, data = self.get_json("/api/listings/?featured=true")
        self.assertEqual(
            [item["slug"] for item in data["results"]],
            [second.slug, first.slug],
        )

    def test_search_category_filter_and_pagination(self):
        self.fresh_campaign(name="Faca Heineken")
        tabuas = create_category(name="Tábuas", slug="tabuas-publico")
        self.fresh_campaign(
            name="Tábua Boi", category=tabuas, base="249.00"
        )

        _, data = self.get_json("/api/listings/?q=heineken")
        self.assertEqual(data["count"], 1)
        _, data = self.get_json("/api/listings/?q=tabua")
        self.assertEqual(data["count"], 1)
        _, data = self.get_json("/api/listings/?category=tabuas-publico")
        self.assertEqual(data["count"], 1)

        _, data = self.get_json("/api/listings/?page_size=1&page=2")
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["pages"], 2)
        self.assertEqual(len(data["results"]), 1)

        response, _ = self.get_json("/api/listings/?page=0")
        self.assertEqual(response.status_code, 400)
        response, _ = self.get_json("/api/listings/?page_size=101")
        self.assertEqual(response.status_code, 400)
        response, _ = self.get_json("/api/listings/?featured=maybe")
        self.assertEqual(response.status_code, 400)

    def test_detail_visibility_and_historical_notice(self):
        draft, _, _ = self.fresh_campaign(publish=False)
        scheduled, _, _ = self.fresh_campaign(
            starts_at=timezone.now() + timedelta(days=2)
        )
        paused, _, _ = self.fresh_campaign()
        pause_listing(paused.pk)
        ended, _, _ = self.fresh_campaign()
        end_listing(ended.pk)
        published, _, _ = self.fresh_campaign()

        response, _ = self.get_json(f"/api/listings/{draft.slug}/")
        self.assertEqual(response.status_code, 404)
        response, _ = self.get_json(f"/api/listings/{scheduled.slug}/")
        self.assertEqual(response.status_code, 404)

        response, data = self.get_json(f"/api/listings/{paused.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "paused")
        response, data = self.get_json(f"/api/listings/{ended.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "ended")
        response, data = self.get_json(f"/api/listings/{published.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(data["listing"]["notice"])
        self.assertIsNone(data["listing"]["variants"][0]["purchase_limit"])

        response, _ = self.get_json("/api/listings/nao-existe/")
        self.assertEqual(response.status_code, 404)

    def test_expired_window_is_historical_without_manual_end(self):
        start = timezone.now() - timedelta(hours=2)
        end = timezone.now() + timedelta(hours=1)
        listing = self.campaign(starts_at=start, ends_at=end)

        response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(data["listing"]["notice"])

        after = end + timedelta(minutes=1)
        with patch("listings.views.timezone.now", return_value=after):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(data["listing"]["notice"], "ended")
            self.assertEqual(data["listing"]["variants"], [])
            self.assertTrue(data["listing"]["sold_out"])
            _, listed = self.get_json("/api/listings/")
            self.assertEqual(listed["count"], 0)

    def test_deactivated_product_keeps_previously_public_url(self):
        listing = self.campaign()
        self.product.is_active = False
        self.product.save(update_fields=["is_active"])

        response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "unavailable")
        self.assertEqual(data["listing"]["variants"], [])
        self.assertTrue(data["listing"]["sold_out"])

    def test_paused_detail_is_never_available_even_with_stock(self):
        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=5)
        listing = self.campaign()
        pause_listing(listing.pk)

        response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "paused")
        self.assertFalse(data["listing"]["variants"][0]["available"])

    def test_ended_campaign_is_minimal(self):
        listing = self.campaign()
        end_listing(listing.pk)

        response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "ended")
        self.assertEqual(data["listing"]["variants"], [])
        self.assertEqual(data["listing"]["options"], [])

    def test_never_published_slug_is_404(self):
        listing = create_listing(
            product_id=self.product.pk,
            variants=[{"variant": self.variant.pk}],
        )
        response, _ = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 404)

    def test_slug_is_stable_after_rename(self):
        listing, product, _ = self.fresh_campaign()
        update_product(product.pk, {"name": "Nome novo"})
        response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["product"]["name"], "Nome novo")
        self.assertEqual(data["listing"]["slug"], listing.slug)

    def test_inactive_variant_is_not_public_and_limit_is_exposed(self):
        listing = self.campaign(
            variants=[
                {"variant": self.variant.pk, "commercial_limit": 2},
                {"variant": self.second.pk},
            ]
        )
        Variant.objects.filter(pk=self.second.pk).update(is_active=False)
        _, data = self.get_json(f"/api/listings/{listing.slug}/")
        variants = data["listing"]["variants"]
        self.assertEqual([item["label"] for item in variants], ["9 polegadas"])
        self.assertEqual(variants[0]["purchase_limit"], 2)

        Variant.objects.filter(pk=self.variant.pk).update(is_active=False)
        _, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(data["listing"]["variants"], [])
        self.assertTrue(data["listing"]["sold_out"])

    def test_public_payload_never_exposes_private_data(self):
        listing = self.campaign(
            variants=[
                {"variant": self.variant.pk, "offer_price": "299.90"}
            ]
        )
        _, data = self.get_json(f"/api/listings/{listing.slug}/")
        text = str(data)
        for forbidden in (
            "stock_quantity",
            "is_active",
            "created_at",
            "updated_at",
            "published_at",
            "@example.com",
            "commercial_limit",
        ):
            self.assertNotIn(forbidden, text)

        def keys(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    yield key
                    if key == "attributes":
                        continue
                    yield from keys(item)
            elif isinstance(value, list):
                for item in value:
                    yield from keys(item)

        allowed = {
            "listing", "slug", "notice", "featured", "sold_out",
            "variant_count", "price_from", "base_price_from",
            "discount_percent", "starts_at", "ends_at", "sort_order",
            "product", "id", "image", "images", "url", "width", "height", "max_length",
            "name", "description", "category", "path", "variants", "label",
            "attributes", "base_price", "offer_price", "effective_price",
            "available", "unavailable_reason", "purchase_limit", "options",
            "kind", "required", "choices",
        }
        found = set(keys(data["listing"]))
        self.assertTrue(found <= allowed, found - allowed)

    def _scheduled(self, name, start, end=None):
        product = create_product(name=name, category=self.category.pk)
        variant = create_variant(
            product.pk,
            sku=f"SCH-{product.pk}",
            label="Padrão",
            base_price="100.00",
        )
        base = timezone.now()
        listing = create_listing(
            product_id=product.pk,
            variants=[{"variant": variant.pk}],
            starts_at=start,
            ends_at=end,
        )
        publish_listing(listing.pk, now=base)
        return listing, product, variant

    def test_scheduled_paused_before_start_never_becomes_historical(self):
        base = timezone.now()
        start = base + timedelta(days=2)
        end = start + timedelta(days=1)
        listing, product, _ = self._scheduled(
            "Faca Pausada Antes", start, end
        )
        listing.refresh_from_db()
        self.assertEqual(listing.state, Listing.State.SCHEDULED)
        self.assertIsNone(listing.exposed_at)

        pause_listing(listing.pk, now=base + timedelta(hours=1))
        listing.refresh_from_db()
        self.assertIsNone(listing.exposed_at)

        after = start + timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=after):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
            _, data = self.get_json("/api/listings/")
            self.assertEqual(data["count"], 0)

    def test_scheduled_ended_before_start_never_becomes_historical(self):
        base = timezone.now()
        start = base + timedelta(days=2)
        listing, _, _ = self._scheduled("Faca Encerrada Antes", start)
        end_listing(listing.pk)
        listing.refresh_from_db()
        self.assertIsNone(listing.exposed_at)

        after = start + timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=after):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)

    def test_product_or_category_disabled_before_first_exposure_is_404(self):
        base = timezone.now()
        start = base + timedelta(days=2)
        listing, product, _ = self._scheduled(
            "Faca Desativada Antes", start
        )
        product.is_active = False
        product.save(update_fields=["is_active"])
        after = start + timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=after):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
            listing.refresh_from_db()
            self.assertIsNone(listing.exposed_at)

        category = create_category(name="Outra", slug="outra-categoria")
        product2 = create_product(name="Faca Cat Inativa", category=category.pk)
        variant2 = create_variant(
            product2.pk, sku="CAT-1", label="Padrão", base_price="100.00"
        )
        listing2 = create_listing(
            product_id=product2.pk,
            variants=[{"variant": variant2.pk}],
            starts_at=start,
        )
        publish_listing(listing2.pk, now=base)
        category.is_active = False
        category.save(update_fields=["is_active"])
        with patch("django.utils.timezone.now", return_value=after):
            response, _ = self.get_json(f"/api/listings/{listing2.slug}/")
            self.assertEqual(response.status_code, 404)

    def test_campaign_exposed_inside_window_keeps_exposure(self):
        base = timezone.now()
        start = base + timedelta(days=2)
        end = start + timedelta(days=1)
        listing, product, _ = self._scheduled(
            "Faca Exibida", start, end
        )
        after = start + timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=after):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(data["listing"]["notice"])
            listing.refresh_from_db()
            self.assertIsNotNone(listing.exposed_at)

            product.is_active = False
            product.save(update_fields=["is_active"])
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(data["listing"]["notice"], "unavailable")
            self.assertEqual(data["listing"]["variants"], [])

    def test_pause_after_start_without_prior_read_is_historical(self):
        base = timezone.now()
        start = base + timedelta(days=2)
        end = start + timedelta(days=1)
        listing, _, _ = self._scheduled(
            "Faca Pausada Depois", start, end
        )
        pause_listing(listing.pk, now=start + timedelta(hours=1))
        listing.refresh_from_db()
        self.assertIsNotNone(listing.exposed_at)

        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=2),
        ):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(data["listing"]["notice"], "paused")

    def test_end_after_start_without_prior_read_is_historical(self):
        base = timezone.now()
        start = base + timedelta(days=2)
        listing, _, _ = self._scheduled("Faca Encerrada Depois", start)
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=1),
        ):
            end_listing(listing.pk)
        listing.refresh_from_db()
        self.assertIsNotNone(listing.exposed_at)
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=2),
        ):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "ended")

    def test_natural_end_of_visible_campaign_is_historical(self):
        now = timezone.now()
        start = now - timedelta(hours=1)
        end = now + timedelta(hours=1)
        listing = self.campaign(starts_at=start, ends_at=end)
        after = end + timedelta(minutes=1)
        with patch("django.utils.timezone.now", return_value=after):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(data["listing"]["notice"], "ended")
            self.assertEqual(data["listing"]["variants"], [])
            _, listed = self.get_json("/api/listings/")
            self.assertEqual(listed["count"], 0)

    def test_reactivated_product_after_unobserved_window_stays_closed(self):
        base = timezone.now()
        start = base + timedelta(days=1)
        end = start + timedelta(days=1)
        listing, product, _ = self._scheduled(
            "Faca Reativada Depois", start, end
        )
        product.is_active = False
        product.save(update_fields=["is_active"])

        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=1),
        ):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
            listing.refresh_from_db()
            self.assertIsNone(listing.exposed_at)

        product.is_active = True
        product.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=end + timedelta(hours=1),
        ):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
            listing.refresh_from_db()
            self.assertIsNone(listing.exposed_at)

    def test_reactivated_category_after_unobserved_window_stays_closed(self):
        category = create_category(
            name="Categoria Reativada", slug="categoria-reativada"
        )
        product = create_product(
            name="Faca Categoria Reativada", category=category.pk
        )
        variant = create_variant(
            product.pk, sku="CAT-REAT", label="Padrão", base_price="100.00"
        )
        base = timezone.now()
        start = base + timedelta(days=1)
        end = start + timedelta(days=1)
        listing = create_listing(
            product_id=product.pk,
            variants=[{"variant": variant.pk}],
            starts_at=start,
            ends_at=end,
        )
        publish_listing(listing.pk, now=base)
        category.is_active = False
        category.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=1),
        ):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
        category.is_active = True
        category.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=end + timedelta(hours=1),
        ):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
            listing.refresh_from_db()
            self.assertIsNone(listing.exposed_at)

    def test_visit_inside_window_records_exposure_and_unlocks_history(self):
        base = timezone.now()
        start = base + timedelta(days=1)
        end = start + timedelta(days=1)
        listing, _, _ = self._scheduled(
            "Faca Visitada Na Janela", start, end
        )
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=1),
        ):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(data["listing"]["notice"])
            listing.refresh_from_db()
            self.assertIsNotNone(listing.exposed_at)

        with patch(
            "django.utils.timezone.now",
            return_value=end + timedelta(hours=1),
        ):
            response, data = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(data["listing"]["notice"], "ended")
            self.assertEqual(data["listing"]["variants"], [])

    def test_pause_or_end_before_exposure_stays_closed_after_reactivation(self):
        base = timezone.now()
        start = base + timedelta(days=1)
        end = start + timedelta(days=1)
        paused, paused_product, _ = self._scheduled(
            "Faca Pausada Sem Exposicao", start, end
        )
        ended, ended_product, _ = self._scheduled(
            "Faca Encerrada Sem Exposicao", start, end
        )
        for product in (paused_product, ended_product):
            product.is_active = False
            product.save(update_fields=["is_active"])

        pause_listing(paused.pk, now=start + timedelta(hours=1))
        end_listing(ended.pk)
        paused.refresh_from_db()
        ended.refresh_from_db()
        self.assertIsNone(paused.exposed_at)
        self.assertIsNone(ended.exposed_at)

        for product in (paused_product, ended_product):
            product.is_active = True
            product.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=end + timedelta(hours=1),
        ):
            for listing in (paused, ended):
                response, _ = self.get_json(f"/api/listings/{listing.slug}/")
                self.assertEqual(response.status_code, 404)
                listing.refresh_from_db()
                self.assertIsNone(listing.exposed_at)

    def test_pause_or_end_after_exposure_preserves_history(self):
        base = timezone.now()
        start = base + timedelta(days=1)
        end = start + timedelta(days=1)
        paused, paused_product, _ = self._scheduled(
            "Faca Pausada Depois Exposicao", start, end
        )
        ended, ended_product, _ = self._scheduled(
            "Faca Encerrada Depois Exposicao", start, end
        )
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=1),
        ):
            for listing in (paused, ended):
                response, _ = self.get_json(f"/api/listings/{listing.slug}/")
                self.assertEqual(response.status_code, 200)
        pause_listing(paused.pk, now=start + timedelta(hours=2))
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=2),
        ):
            end_listing(ended.pk)
        for product in (paused_product, ended_product):
            product.is_active = False
            product.save(update_fields=["is_active"])
        with patch(
            "django.utils.timezone.now",
            return_value=start + timedelta(hours=3),
        ):
            for listing, expected_notice in (
                (paused, "unavailable"),
                (ended, "ended"),
            ):
                response, data = self.get_json(f"/api/listings/{listing.slug}/")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(data["listing"]["notice"], expected_notice)

    def test_scheduled_untouched_window_end_without_visit_stays_closed(self):
        base = timezone.now()
        start = base + timedelta(days=1)
        end = start + timedelta(days=1)
        listing, _, _ = self._scheduled("Faca Sem Leitura", start, end)
        with patch(
            "django.utils.timezone.now",
            return_value=end + timedelta(hours=1),
        ):
            response, _ = self.get_json(f"/api/listings/{listing.slug}/")
            self.assertEqual(response.status_code, 404)
            listing.refresh_from_db()
            self.assertIsNone(listing.exposed_at)

    def test_historical_unavailable_omits_current_description_and_media(self):
        listing, product, _ = self.fresh_campaign(name="Faca Sem Midia")
        product.description = "Descrição nova depois do encerramento"
        product.save(update_fields=["description"])
        end_listing(listing.pk)

        response, data = self.get_json(f"/api/listings/{listing.slug}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["listing"]["notice"], "ended")
        self.assertEqual(data["listing"]["product"]["description"], "")
        self.assertIsNone(data["listing"]["product"]["image"])
        self.assertEqual(data["listing"]["variants"], [])
        self.assertEqual(data["listing"]["options"], [])
        self.assertNotIn("Descrição nova", response.content.decode())

    def test_missing_shipping_profile_keeps_listing_visible_but_unavailable(self):
        listing = self.campaign()
        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=3)

        response, data = self.get_json("/api/listings/")
        self.assertEqual(response.status_code, 200)
        summary = next(
            item for item in data["results"] if item["slug"] == listing.slug
        )
        self.assertFalse(summary["sold_out"])
        self.assertFalse(summary["available"])
        self.assertEqual(
            summary["unavailable_reason"],
            "shipping_profile_missing",
        )

        detail = self.get_json(f"/api/listings/{listing.slug}/")[1]["listing"]
        variant = detail["variants"][0]
        self.assertFalse(variant["available"])
        self.assertFalse(variant["sold_out"])
        self.assertEqual(
            variant["unavailable_reason"],
            "shipping_profile_missing",
        )
        self.assertFalse(detail["available"])
        self.assertEqual(
            detail["unavailable_reason"],
            "shipping_profile_missing",
        )

        update_variant(
            self.product.pk,
            self.variant.pk,
            {
                "shipping_weight_kg": "1.250",
                "shipping_length_cm": "32.50",
                "shipping_width_cm": "12.40",
                "shipping_height_cm": "5.30",
            },
        )
        detail = self.get_json(f"/api/listings/{listing.slug}/")[1]["listing"]
        variant = detail["variants"][0]
        self.assertTrue(variant["available"])
        self.assertFalse(variant["sold_out"])
        self.assertIsNone(variant["unavailable_reason"])
        self.assertTrue(detail["available"])
        self.assertIsNone(detail["unavailable_reason"])

        Variant.objects.filter(pk=self.variant.pk).update(stock_quantity=0)
        detail = self.get_json(f"/api/listings/{listing.slug}/")[1]["listing"]
        variant = detail["variants"][0]
        self.assertTrue(variant["sold_out"])
        self.assertFalse(variant["available"])
        self.assertEqual(variant["unavailable_reason"], "out_of_stock")
        self.assertTrue(detail["sold_out"])
        self.assertEqual(detail["unavailable_reason"], "out_of_stock")

    def test_real_backend_responses_pass_the_client_validator(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not available")
        validator = (
            Path(settings.BASE_DIR).parent / "web/src/api/listings.js"
        )
        script = (
            "import { validPublicDetail } from "
            f"{json.dumps(validator.as_uri())};\n"
            "let input = '';\n"
            "process.stdin.on('data', chunk => { input += chunk; });\n"
            "process.stdin.on('end', () => {\n"
            "  const data = JSON.parse(input);\n"
            "  console.log(validPublicDetail(data.listing) ? 'OK' : 'INVALID');\n"
            "});\n"
        )

        def validate(response):
            completed = subprocess.run(
                [node, "--input-type=module", "-e", script],
                input=response.content.decode(),
                text=True,
                capture_output=True,
                timeout=20,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(completed.stdout.strip(), "OK")

        active, _, _ = self.fresh_campaign(name="Faca Contrato Ativo")
        validate(self.client.get(f"/api/listings/{active.slug}/"))

        end_listing(active.pk)
        validate(self.client.get(f"/api/listings/{active.slug}/"))

        other, other_product, _ = self.fresh_campaign(
            name="Faca Contrato Indisponivel"
        )
        other_product.is_active = False
        other_product.save(update_fields=["is_active"])
        unavailable = self.client.get(f"/api/listings/{other.slug}/")
        self.assertEqual(unavailable.status_code, 200)
        self.assertEqual(
            unavailable.json()["listing"]["notice"], "unavailable"
        )
        validate(unavailable)

        draft, _, _ = self.fresh_campaign(
            name="Faca Contrato Rascunho", publish=False
        )
        self.assertEqual(
            self.client.get(f"/api/listings/{draft.slug}/").status_code,
            404,
        )
