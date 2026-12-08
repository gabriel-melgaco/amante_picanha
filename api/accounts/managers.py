from django.contrib.auth.base_user import BaseUserManager
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.translation import gettext_lazy as _


def normalize_email(email):
    """Return the canonical form used for storage and lookups."""
    return (email or "").strip().lower()


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _normalize_and_validate_email(self, email):
        if not isinstance(email, str) or not email.strip():
            raise ValueError(_("An email address is required."))

        normalized = normalize_email(email)
        try:
            validate_email(normalized)
        except ValidationError as exc:
            raise ValueError(_("Enter a valid email address.")) from exc

        return normalized

    def _create_user(self, email, password, **extra_fields):
        email = self._normalize_and_validate_email(email)
        user = self.model(email=email, **extra_fields)

        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()

        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError(_("Superuser must have is_staff=True."))
        if extra_fields.get("is_superuser") is not True:
            raise ValueError(_("Superuser must have is_superuser=True."))
        if not password:
            raise ValueError(_("Superuser must have a non-empty password."))

        return self._create_user(email, password, **extra_fields)

    def get_by_natural_key(self, username):
        lookup = f"{self.model.USERNAME_FIELD}__iexact"
        return self.get(**{lookup: normalize_email(username)})
