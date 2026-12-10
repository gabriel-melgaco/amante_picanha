from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import models
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from .constants import ADMIN_PERMISSION_CODENAME, ADMIN_PERMISSION_NAME
from .managers import UserManager, normalize_email


class User(AbstractUser):
    username = None
    email = models.EmailField(_("email address"), unique=True)
    google_link_prompt_seen = models.BooleanField(default=False)
    groups = models.ManyToManyField(
        "auth.Group",
        verbose_name=_("groups"),
        blank=True,
        help_text=_(
            "The groups this user belongs to. A user will get all permissions "
            "granted to each of their groups."
        ),
        related_name="accounts_users",
        related_query_name="accounts_user",
    )
    user_permissions = models.ManyToManyField(
        "auth.Permission",
        verbose_name=_("user permissions"),
        blank=True,
        help_text=_("Specific permissions for this user."),
        related_name="accounts_user_permissions",
        related_query_name="accounts_user_permission",
    )

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
            ),
        ]
        permissions = [
            (ADMIN_PERMISSION_CODENAME, ADMIN_PERMISSION_NAME),
        ]

    def __str__(self):
        return self.email or ""

    def clean_fields(self, exclude=None):
        self.email = normalize_email(self.email)
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        self.email = normalize_email(self.email)
        try:
            validate_email(self.email)
        except ValidationError as exc:
            raise ValidationError({"email": exc.messages}) from exc
