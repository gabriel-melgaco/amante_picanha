from django.db import migrations

LEGACY_CATEGORIES = (
    ("facas", "Facas", 0),
    ("tabuas", "Tábuas", 1),
    ("diversos", "Diversos", 2),
)


def seed_legacy_categories(apps, schema_editor):
    """Insert only missing legacy slugs.

    An existing slug is deliberately left untouched: no rename, reactivation
    or merge. This keeps administrative edits and prior conflicts intact when
    the migration is replayed on a prepared database.
    """
    Category = apps.get_model("categories", "Category")
    for slug, name, sort_order in LEGACY_CATEGORIES:
        Category.objects.get_or_create(
            slug=slug,
            defaults={
                "name": name,
                "description": "",
                "parent": None,
                "sort_order": sort_order,
                "is_active": True,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("categories", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_legacy_categories, migrations.RunPython.noop),
    ]
