from django.db import migrations, models


class Migration(migrations.Migration):
    """Phase 1 kit integrity at the database boundary.

    ``listings_kit_draft_only`` is temporary for phase 1 and must be replaced
    when kit publication is implemented. The PostgreSQL triggers enforce the
    child/parent kind invariant for bulk_create(), QuerySet.update(),
    bulk_update() and direct SQL writes, which skip Model.save(). They assume
    PostgreSQL and do not stop a schema owner from dropping/disabling them;
    save() guards remain as application-level checks.
    """

    dependencies = [
        ("listings", "0005_listing_kit_fields"),
    ]

    operations = [
        migrations.AddConstraint(
            model_name="listing",
            constraint=models.CheckConstraint(
                condition=(
                    ~models.Q(kind="kit")
                    | models.Q(state="draft")
                ),
                name="listings_kit_draft_only",
            ),
        ),
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION listings_variant_single_parent()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            DECLARE
                parent_kind text;
            BEGIN
                SELECT kind INTO parent_kind
                FROM listings_listing
                WHERE id = NEW.listing_id;
                IF parent_kind IS DISTINCT FROM 'single' THEN
                    RAISE EXCEPTION
                        'ListingVariant requires a single listing.'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END;
            $$;
            """,
            reverse_sql="""
            DROP FUNCTION IF EXISTS listings_variant_single_parent();
            """,
        ),
        migrations.RunSQL(
            sql="""
            CREATE TRIGGER listings_variant_single_parent_trigger
            BEFORE INSERT OR UPDATE ON listings_listingvariant
            FOR EACH ROW
            EXECUTE FUNCTION listings_variant_single_parent();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS listings_variant_single_parent_trigger
            ON listings_listingvariant;
            """,
        ),
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION listings_kit_item_kit_parent()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            DECLARE
                parent_kind text;
            BEGIN
                SELECT kind INTO parent_kind
                FROM listings_listing
                WHERE id = NEW.listing_id;
                IF parent_kind IS DISTINCT FROM 'kit' THEN
                    RAISE EXCEPTION
                        'ListingKitItem requires a kit listing.'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END;
            $$;
            """,
            reverse_sql="""
            DROP FUNCTION IF EXISTS listings_kit_item_kit_parent();
            """,
        ),
        migrations.RunSQL(
            sql="""
            CREATE TRIGGER listings_kit_item_kit_parent_trigger
            BEFORE INSERT OR UPDATE ON listings_listingkititem
            FOR EACH ROW
            EXECUTE FUNCTION listings_kit_item_kit_parent();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS listings_kit_item_kit_parent_trigger
            ON listings_listingkititem;
            """,
        ),
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION listings_listing_kind_children()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NEW.kind IS DISTINCT FROM OLD.kind THEN
                    IF NEW.kind = 'kit' AND EXISTS (
                        SELECT 1 FROM listings_listingvariant
                        WHERE listing_id = NEW.id
                    ) THEN
                        RAISE EXCEPTION
                            'Kit listing cannot keep single variants.'
                            USING ERRCODE = 'check_violation';
                    END IF;
                    IF NEW.kind = 'single' AND EXISTS (
                        SELECT 1 FROM listings_listingkititem
                        WHERE listing_id = NEW.id
                    ) THEN
                        RAISE EXCEPTION
                            'Single listing cannot keep kit items.'
                            USING ERRCODE = 'check_violation';
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$;
            """,
            reverse_sql="""
            DROP FUNCTION IF EXISTS listings_listing_kind_children();
            """,
        ),
        migrations.RunSQL(
            sql="""
            CREATE TRIGGER listings_listing_kind_children_trigger
            BEFORE UPDATE OF kind ON listings_listing
            FOR EACH ROW
            EXECUTE FUNCTION listings_listing_kind_children();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS listings_listing_kind_children_trigger
            ON listings_listing;
            """,
        ),
    ]
