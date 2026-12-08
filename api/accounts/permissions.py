from allauth.account.models import EmailAddress


def has_verified_primary_email(user):
    return EmailAddress.objects.filter(
        user_id=user.pk,
        primary=True,
        verified=True,
    ).exists()


def can_access_admin(user):
    return bool(
        user.is_authenticated
        and user.is_active
        and user.is_staff
        and has_verified_primary_email(user)
    )
