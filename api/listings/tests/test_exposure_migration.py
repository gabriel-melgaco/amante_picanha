import json
import uuid
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from listings.models import Listing, ListingOperation
from products.models import Product
from categories.models import Category


MIGRATION_0003 = ("listings", "0003_listing_exposed_at_and_more")
MIGRATION_0004 = (
    "listings",
    "0004_listingoperation_intent_signature_and_more",
)
MIGRATION_0005 = ("listings", "0005_listing_kit_fields")
MIGRATION_0006 = ("listings", "0006_listing_kit_integrity")
MIGRATION_0007 = ("listings", "0007_listing_kit_child_locking")
MIGRATION_0008 = ("listings", "0008_kit_publication")
PRODUCT_KIT_MIGRATION = ("products", "0003_imageasset_kit")
IMAGE_POSITION_MIGRATION = ("products", "0004_imageasset_position")


class ExposureBackfillMigrationTests(TransactionTestCase):
    def test_backfill_uses_only_proven_immediate_publish_exposure(self):
        executor = MigrationExecutor(connection)
        try:
            executor.migrate([MIGRATION_0003])
            old_apps = executor.loader.project_state([MIGRATION_0003]).apps
            OldCategory = old_apps.get_model("categories", "Category")
            OldProduct = old_apps.get_model("products", "Product")
            OldListing = old_apps.get_model("listings", "Listing")
            OldOperation = old_apps.get_model("listings", "ListingOperation")

            category = OldCategory.objects.create(name="Facas", slug="facas-mig")
            product = OldProduct.objects.create(
                name="Faca Migração", category=category
            )
            base = timezone.now()
            common = {
                "product": product,
                "starts_at": base - timedelta(hours=1),
                "published_at": base,
            }
            immediate = OldListing.objects.create(
                slug="imediata",
                state="published",
                ends_at=base + timedelta(days=1),
                **common,
            )
            immediate_paused = OldListing.objects.create(
                slug="imediata-pausada",
                state="paused",
                ends_at=None,
                **common,
            )
            scheduled = OldListing.objects.create(
                product=product,
                slug="agendada",
                state="scheduled",
                starts_at=base + timedelta(days=1),
                ends_at=base + timedelta(days=2),
                published_at=base,
            )
            scheduled_paused_before_start = OldListing.objects.create(
                product=product,
                slug="agendada-pausada",
                state="paused",
                starts_at=base + timedelta(days=1),
                ends_at=base + timedelta(days=2),
                published_at=base,
            )
            draft = OldListing.objects.create(
                product=product,
                slug="rascunho",
                state="draft",
                starts_at=base - timedelta(hours=1),
                published_at=base,
                ends_at=None,
            )
            create_op = uuid.uuid4()
            legacy_create = OldListing.objects.create(
                product=product,
                slug="com-recibo",
                state="draft",
                operation_id=create_op,
            )
            collision_op = uuid.uuid4()
            old_receipt = OldOperation.objects.create(
                listing=legacy_create,
                action="publish",
                operation_id=collision_op,
            )
            collided_listing = OldListing.objects.create(
                product=product,
                slug="recibo-colidido",
                state="draft",
                operation_id=collision_op,
            )

            forward = MigrationExecutor(connection)
            forward.migrate([MIGRATION_0008, PRODUCT_KIT_MIGRATION])

            self.assertEqual(
                Listing.objects.get(pk=immediate.pk).exposed_at, base
            )
            self.assertEqual(
                Listing.objects.get(pk=immediate_paused.pk).exposed_at, base
            )
            for untouched in (
                scheduled,
                scheduled_paused_before_start,
                draft,
            ):
                self.assertIsNone(
                    Listing.objects.get(pk=untouched.pk).exposed_at
                )
            copied = ListingOperation.objects.get(operation_id=create_op)
            self.assertEqual(copied.listing_id, legacy_create.pk)
            self.assertEqual(copied.action, "create")
            self.assertIsNone(copied.intent_signature)
            self.assertEqual(
                ListingOperation.objects.filter(
                    operation_id=collision_op
                ).count(),
                1,
            )
            kept = ListingOperation.objects.get(operation_id=collision_op)
            self.assertEqual(kept.pk, old_receipt.pk)
            self.assertEqual(kept.action, "publish")
            self.assertEqual(
                Listing.objects.get(pk=collided_listing.pk).operation_id,
                collision_op,
            )
        finally:
            restore = MigrationExecutor(connection)
            restore.migrate([MIGRATION_0008, PRODUCT_KIT_MIGRATION, IMAGE_POSITION_MIGRATION])


class ExposureReviewCommandTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name="Facas", slug="facas-revisao"
        )
        self.product = Product.objects.create(
            name="Faca Revisão", category=self.category
        )

    def test_review_command_reports_unproven_without_mutating(self):
        pending = Listing.objects.create(
            product=self.product,
            slug="sem-prova",
            state=Listing.State.SCHEDULED,
            starts_at=timezone.now() + timedelta(days=2),
            ends_at=timezone.now() + timedelta(days=3),
            published_at=timezone.now(),
        )
        draft = Listing.objects.create(
            product=self.product,
            slug="rascunho-ignorado",
            state=Listing.State.DRAFT,
        )
        exposed = Listing.objects.create(
            product=self.product,
            slug="ja-exposto",
            state=Listing.State.PUBLISHED,
            starts_at=timezone.now() - timedelta(hours=1),
            published_at=timezone.now() - timedelta(hours=1),
            exposed_at=timezone.now() - timedelta(hours=1),
        )
        output = StringIO()
        call_command("revisar_exposicao_anuncios", "--json", stdout=output)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["results"][0]["slug"], "sem-prova")
        self.assertEqual(payload["results"][0]["id"], pending.pk)
        self.assertNotIn(draft.slug, output.getvalue())
        self.assertNotIn(exposed.slug, output.getvalue())

        text = StringIO()
        call_command("revisar_exposicao_anuncios", stdout=text)
        self.assertIn("sem-prova", text.getvalue())
        self.assertIn("1 anuncio(s) sem exposicao comprovada", text.getvalue())
        pending.refresh_from_db()
        self.assertIsNone(pending.exposed_at)
        self.assertEqual(pending.state, Listing.State.SCHEDULED)
