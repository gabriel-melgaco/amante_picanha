from allauth.account.models import EmailAddress

from .constants import ADMIN_GROUP_NAME, ADMIN_PERMISSION_CODENAME


def has_verified_primary_email(user):
    return EmailAddress.objects.filter(
        user_id=user.pk,
        primary=True,
        verified=True,
    ).exists()


def has_admin_grant(user):
    if not user.is_authenticated:
        return False
    return user.groups.filter(
        name=ADMIN_GROUP_NAME,
        permissions__codename=ADMIN_PERMISSION_CODENAME,
        permissions__content_type__app_label=user._meta.app_label,
        permissions__content_type__model=user._meta.model_name,
    ).exists()


def can_access_admin(user):
    return bool(
        user.is_authenticated
        and user.is_active
        and has_verified_primary_email(user)
        and has_admin_grant(user)
    )
