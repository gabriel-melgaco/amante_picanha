import json

from django.core.management.base import BaseCommand

from listings.models import Listing


class Command(BaseCommand):
    help = (
        "Relatório somente leitura dos anúncios não-rascunho sem exposição "
        "comprovada (exposed_at nulo). Nenhum dado é alterado."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--json", action="store_true", help="Emite o relatório em JSON."
        )

    def _rows(self):
        queryset = (
            Listing.objects.filter(exposed_at__isnull=True)
            .exclude(state=Listing.State.DRAFT)
            .select_related("product")
            .order_by("pk")
        )
        return [
            {
                "id": listing.pk,
                "slug": listing.slug,
                "state": listing.state,
                "product_id": listing.product_id,
                "starts_at": (
                    listing.starts_at.isoformat()
                    if listing.starts_at is not None
                    else None
                ),
                "ends_at": (
                    listing.ends_at.isoformat()
                    if listing.ends_at is not None
                    else None
                ),
                "published_at": (
                    listing.published_at.isoformat()
                    if listing.published_at is not None
                    else None
                ),
                "motivo": "sem evidencia registrada de exposicao publica",
            }
            for listing in queryset
        ]

    def handle(self, *args, **options):
        rows = self._rows()
        if options["json"]:
            self.stdout.write(json.dumps({"count": len(rows), "results": rows}))
            return
        self.stdout.write(
            f"{len(rows)} anuncio(s) sem exposicao comprovada "
            f"(exposed_at nulo; historico fechado)."
        )
        for row in rows:
            self.stdout.write(
                f"id={row['id']} slug={row['slug']} state={row['state']} "
                f"starts_at={row['starts_at']} ends_at={row['ends_at']} "
                f"published_at={row['published_at']} motivo={row['motivo']}"
            )
