from django.db import migrations


def validate_existing_kit_children(apps, schema_editor):
    """Refuse to install locking triggers over inconsistent historical rows.

    The migration must not delete or repair data. The diagnostic contains only
    aggregate counts so it cannot leak listing contents.
    """
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                (SELECT count(*)
                 FROM listings_listingvariant lv
                 JOIN listings_listing l ON l.id = lv.listing_id
                 WHERE l.kind IS DISTINCT FROM 'single'),
                (SELECT count(*)
                 FROM listings_listingkititem ki
                 JOIN listings_listing l ON l.id = ki.listing_id
                 WHERE l.kind IS DISTINCT FROM 'kit')
            """
        )
        variant_count, kit_item_count = cursor.fetchone()
    if variant_count or kit_item_count:
        raise RuntimeError(
            "Migration 0007 aborted: existing incompatible child rows "
            f"(non-single listings={variant_count} variant rows; "
            f"non-kit listings={kit_item_count} kit item rows). "
            "No rows were changed; review the data explicitly before migrating."
        )


class Migration(migrations.Migration):
    """Serialize parent kind changes and child writes with one row lock."""

    dependencies = [
        ("listings", "0006_listing_kit_integrity"),
    ]

    operations = [
        migrations.RunPython(
            validate_existing_kit_children,
            migrations.RunPython.noop,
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
                WHERE id = NEW.listing_id
                FOR SHARE;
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
                WHERE id = NEW.listing_id
                FOR SHARE;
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
        ),
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION listings_listing_kind_children()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            DECLARE
                has_variants boolean;
                has_kit_items boolean;
            BEGIN
                IF NEW.kind IS DISTINCT FROM OLD.kind THEN
                    PERFORM 1
                    FROM listings_listing
                    WHERE id = NEW.id
                    FOR UPDATE;
                    IF NEW.kind = 'kit' THEN
                        SELECT EXISTS (
                            SELECT 1 FROM listings_listingvariant
                            WHERE listing_id = NEW.id
                        ) INTO has_variants;
                        IF has_variants THEN
                            RAISE EXCEPTION
                                'Kit listing cannot keep single variants.'
                                USING ERRCODE = 'check_violation';
                        END IF;
                    ELSIF NEW.kind = 'single' THEN
                        SELECT EXISTS (
                            SELECT 1 FROM listings_listingkititem
                            WHERE listing_id = NEW.id
                        ) INTO has_kit_items;
                        IF has_kit_items THEN
                            RAISE EXCEPTION
                                'Single listing cannot keep kit items.'
                                USING ERRCODE = 'check_violation';
                        END IF;
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$;
            """,
            reverse_sql="""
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
        ),
    ]
