from django.db import models


class DailyAudience(models.Model):
    """Aggregated audience counts for one America/Sao_Paulo calendar day."""

    day = models.DateField(primary_key=True)
    visits = models.PositiveIntegerField(default=0)
    estimated_daily_unique_visitors = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("day",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(visits__gte=0),
                name="analytics_daily_visits_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(estimated_daily_unique_visitors__gte=0),
                name="analytics_daily_unique_nonnegative",
            ),
        ]

    def __str__(self):
        return f"Daily audience {self.day}"


class DailyVisitor(models.Model):
    """Ephemeral daily HMAC digest used only for unique/session deduplication.

    Never stores raw IP, User-Agent or the HMAC secret. Pruned after the short
    identifier retention configured in settings.
    """

    day = models.DateField()
    digest = models.CharField(max_length=64)
    last_seen_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("day", "digest"),
                name="analytics_daily_visitor_once",
            ),
        ]
        indexes = [
            models.Index(
                fields=("digest", "last_seen_at"),
                name="analytics_visitor_seen",
            ),
            models.Index(
                fields=("last_seen_at",),
                name="analytics_visitor_prune",
            ),
        ]

    def __str__(self):
        return f"Daily visitor {self.day}"
