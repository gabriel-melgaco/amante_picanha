from django.db import models


class Category(models.Model):
    """A category in an arbitrary-depth tree.

    ``is_active`` is the node's own state. Effective availability is always
    derived from the node and its ancestors; it is never stored on children.
    """

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    slug = models.SlugField(max_length=80, unique=True)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("sort_order", "name", "pk")
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(parent_id=models.F("id")),
                name="categories_no_self_parent",
            ),
            models.CheckConstraint(
                condition=models.Q(sort_order__gte=0),
                name="categories_sort_order_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=("parent", "sort_order", "name"),
                name="categories_sibling_order",
            ),
        ]

    def __str__(self):
        return self.name
