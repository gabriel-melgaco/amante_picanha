from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils.crypto import salted_hmac

from accounts.permissions import can_access_admin

from .models import (
    IDENTITY_FIELDS,
    Address,
    ClientDocumentAudit,
    ClientProfile,
    CorrectionReason,
    IdentityChangeNotAllowed,
)
from .validators import PERSON_TYPE_PF, PERSON_TYPE_PJ, validate_document

PROFILE_FIELDS = (
    "person_type",
    "document",
    "full_name",
    "legal_name",
    "trade_name",
    "responsible_name",
    "phone",
)
EDITABLE_PROFILE_FIELDS = (
    "phone",
    "full_name",
    "legal_name",
    "trade_name",
    "responsible_name",
)
PROFILE_NAME_FIELDS = {
    PERSON_TYPE_PF: ("full_name",),
    PERSON_TYPE_PJ: ("legal_name", "trade_name", "responsible_name"),
}
PROFILE_OWNER_FIELDS = (
    "user",
    "user_id",
    "profile",
    "profile_id",
    "client_profile",
    "client_profile_id",
)
ADDRESS_FIELDS = (
    "label",
    "postal_code",
    "street",
    "number",
    "no_number",
    "complement",
    "district",
    "city",
    "state",
)


class ClientServiceError(Exception):
    """Base class for domain refusals. Messages never contain PII."""


class InactiveAccount(ClientServiceError):
    pass


class ProfileAlreadyConfirmed(ClientServiceError):
    pass


class DocumentAlreadyInUse(ClientServiceError):
    pass


class AddressNotFound(ClientServiceError):
    pass


class ProfileNotFound(ClientServiceError):
    pass


class ProfileIncomplete(ClientServiceError):
    def __init__(self, fields):
        self.fields = tuple(dict.fromkeys(fields))
        super().__init__("The commercial profile is incomplete.")


class AddressIncomplete(ClientServiceError):
    def __init__(self, fields):
        self.fields = tuple(dict.fromkeys(fields))
        super().__init__("The selected address is incomplete.")


class AdminAuthorizationRequired(ClientServiceError):
    pass


class CorrectionReasonRequired(ClientServiceError):
    pass


class CorrectionReasonInvalid(ClientServiceError):
    pass


class DocumentUnchanged(ClientServiceError):
    pass


@dataclass(frozen=True)
class CheckoutReadiness:
    ready: bool
    missing: tuple[str, ...]


@dataclass(frozen=True)
class CheckoutReview:
    profile: ClientProfile
    address: Address


def _candidate_profile(
    user,
    *,
    person_type,
    document,
    full_name,
    legal_name,
    trade_name,
    responsible_name,
    phone,
):
    candidate = ClientProfile(
        user=user,
        person_type=person_type,
        document=document,
        full_name=full_name,
        legal_name=legal_name,
        trade_name=trade_name,
        responsible_name=responsible_name,
        phone=phone,
    )
    candidate.full_clean(validate_unique=False, validate_constraints=False)
    if not candidate.phone:
        raise ValidationError({"phone": ["Phone is required."]})
    return {field: getattr(candidate, field) for field in PROFILE_FIELDS}


def _profile_matches(profile, values):
    return all(getattr(profile, field) == values[field] for field in PROFILE_FIELDS)


def _optional_correction_text(value, field):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValidationError({field: ["Text fields must be strings."]})
    return value.strip()


def _required_correction_text(value, field):
    value = _optional_correction_text(value, field)
    if not value:
        raise ValidationError(
            {field: ["This field is required for the new person type."]}
        )
    return value


def _validated_reason_code(reason_code):
    if not isinstance(reason_code, str) or not reason_code.strip():
        raise CorrectionReasonRequired("A correction reason code is required.")
    if reason_code not in CorrectionReason.values:
        raise CorrectionReasonInvalid("Unknown correction reason code.")
    return reason_code


def confirm_client_profile(
    user,
    *,
    person_type,
    document,
    phone,
    full_name="",
    legal_name="",
    trade_name="",
    responsible_name="",
):
    """Create the account's one confirmed commercial identity.

    The call is the confirmation act. Repeating it with the same canonical
    data is idempotent; any divergence is refused instead of overwriting.
    """
    if not getattr(user, "pk", None) or not getattr(user, "is_active", False):
        raise InactiveAccount("Only an active account can confirm a profile.")

    values = _candidate_profile(
        user,
        person_type=person_type,
        document=document,
        full_name=full_name,
        legal_name=legal_name,
        trade_name=trade_name,
        responsible_name=responsible_name,
        phone=phone,
    )

    with transaction.atomic():
        user_model = get_user_model()
        try:
            user_model.objects.select_for_update().get(
                pk=user.pk, is_active=True
            )
        except user_model.DoesNotExist:
            raise InactiveAccount(
                "Only an active account can confirm a profile."
            ) from None

        existing = ClientProfile.objects.select_for_update().filter(user=user).first()
        if existing is not None:
            if _profile_matches(existing, values):
                return existing
            raise ProfileAlreadyConfirmed(
                "This account already has a different confirmed profile."
            )

        try:
            with transaction.atomic():
                return ClientProfile.objects.create(user=user, **values)
        except IntegrityError:
            existing = (
                ClientProfile.objects.select_for_update().filter(user=user).first()
            )
            if existing is not None:
                if _profile_matches(existing, values):
                    return existing
                raise ProfileAlreadyConfirmed(
                    "This account already has a different confirmed profile."
                ) from None
            if ClientProfile.objects.filter(document=values["document"]).exists():
                raise DocumentAlreadyInUse(
                    "This document is already linked to another account."
                ) from None
            # Never re-raise the database error: PostgreSQL may include row
            # values such as the document and name in its message.
            raise ClientServiceError(
                "The profile could not be saved."
            ) from None


def update_client_profile(user, /, **changes):
    """Update only the account's editable commercial fields.

    Identity and owner fields are refused even when they carry the current
    value. The profile row is locked and only the supplied editable columns
    are written, so a concurrent administrative identity correction is not
    overwritten by a stale instance.
    """
    with transaction.atomic():
        profile = _active_profile(user, for_update=True)

        forbidden = set(changes) & (
            set(IDENTITY_FIELDS) | set(PROFILE_OWNER_FIELDS)
        )
        if forbidden:
            raise IdentityChangeNotAllowed(
                "The confirmed commercial identity cannot be changed here."
            )

        unknown = set(changes) - set(EDITABLE_PROFILE_FIELDS)
        if unknown:
            raise ValueError(f"Unknown profile fields: {sorted(unknown)}")

        allowed = {"phone", *PROFILE_NAME_FIELDS.get(profile.person_type, ())}
        not_allowed = set(changes) - allowed
        if not_allowed:
            raise ValidationError(
                {
                    field: [
                        "This field is not allowed for the current person type."
                    ]
                    for field in not_allowed
                }
            )

        for field, value in changes.items():
            if not isinstance(value, str):
                raise ValidationError(
                    {field: ["Text fields must be strings."]}
                )
            setattr(profile, field, value)

        profile.full_clean(validate_unique=False, validate_constraints=False)
        if not profile.phone:
            raise ValidationError({"phone": ["Phone is required."]})

        if changes:
            profile.save(update_fields=[*changes, "updated_at"])

    return profile


def _lock_accounts(*user_ids):
    """Lock account rows in ascending id order, deduplicating equal ids.

    Every write path locks the account before the profile. Administrative
    corrections involve two accounts (actor and target), so they need one
    deterministic order across both to avoid reciprocal deadlocks.
    """
    user_model = get_user_model()
    ordered_ids = sorted(
        {user_id for user_id in user_ids if user_id is not None}
    )
    for user_id in ordered_ids:
        user_model.objects.select_for_update().get(pk=user_id)


def _document_fingerprint(document):
    return salted_hmac(
        "clients.document-audit.v1",
        document,
        algorithm="sha256",
    ).hexdigest()


def _apply_identity_correction(
    profile,
    *,
    previous_document,
    previous_person_type,
    new_document,
    new_person_type,
):
    """Call the database function that is the only trusted identity writer.

    The function locks the row, verifies the expected old identity and updates
    it. The trigger only accepts the identity update while that function sets
    the transaction-local writer marker. The audit row is inserted by the
    caller in the same transaction.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT clients_apply_identity_correction(
                %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            [
                profile.pk,
                previous_person_type,
                previous_document,
                new_person_type,
                new_document,
                profile.full_name,
                profile.legal_name,
                profile.trade_name,
                profile.responsible_name,
            ],
        )


def correct_client_profile_document(
    actor,
    profile,
    *,
    person_type,
    document,
    reason_code=None,
    reason=None,
    full_name=None,
    legal_name=None,
    trade_name=None,
    responsible_name=None,
):
    """Administrative correction of a document/type, never by the client.

    Requires the explicit admin grant, a closed reason code and a valid unique
    document. Only document/type are corrected: when the type is unchanged, a
    name change is refused; when it changes, the target type's names are
    required. The audit row is written in the same transaction; no audit means
    no correction.

    ``reason`` is accepted only as a compatibility alias for a catalog code;
    free text is always refused and never stored.

    shortcut: a type change clears the previous type's names and the audit
    keeps only document/type fingerprints. Retaining old names needs a PII
    retention/encryption decision.
    """
    if actor is None or not can_access_admin(actor):
        raise AdminAuthorizationRequired(
            "The actor cannot correct commercial documents."
        )

    if reason is not None:
        if reason_code is not None:
            raise CorrectionReasonInvalid(
                "Provide a single correction reason code."
            )
        reason_code = reason

    reason_code = _validated_reason_code(reason_code)

    new_document = validate_document(document, person_type)

    with transaction.atomic():
        # The audit insert takes a key-share lock on the actor, so both the
        # actor and target account rows must be acquired before the profile.
        # A single global order (ascending user id) makes reciprocal
        # corrections serialize instead of deadlocking; equal ids dedupe.
        _lock_accounts(actor.pk, profile.user_id)
        locked = ClientProfile.objects.select_for_update().get(pk=profile.pk)
        previous_document = locked.document
        previous_person_type = locked.person_type

        if (
            new_document == previous_document
            and person_type == previous_person_type
        ):
            raise DocumentUnchanged("The document and type are unchanged.")

        if (
            ClientProfile.objects.filter(document=new_document)
            .exclude(pk=locked.pk)
            .exists()
        ):
            raise DocumentAlreadyInUse(
                "This document is already linked to another account."
            )

        if person_type != previous_person_type:
            if person_type == PERSON_TYPE_PF:
                locked.full_name = _required_correction_text(
                    full_name, "full_name"
                )
                locked.legal_name = ""
                locked.trade_name = ""
                locked.responsible_name = ""
            else:
                locked.full_name = ""
                locked.legal_name = _required_correction_text(
                    legal_name, "legal_name"
                )
                locked.trade_name = (
                    _optional_correction_text(trade_name, "trade_name") or ""
                )
                locked.responsible_name = _required_correction_text(
                    responsible_name, "responsible_name"
                )
        else:
            provided_names = {
                "full_name": _optional_correction_text(full_name, "full_name"),
                "legal_name": _optional_correction_text(
                    legal_name, "legal_name"
                ),
                "trade_name": _optional_correction_text(trade_name, "trade_name"),
                "responsible_name": _optional_correction_text(
                    responsible_name, "responsible_name"
                ),
            }
            changed_names = {
                field: value
                for field, value in provided_names.items()
                if value is not None and value != getattr(locked, field)
            }
            if changed_names:
                raise ValidationError(
                    {
                        field: ["Name changes are not part of document correction."]
                        for field in changed_names
                    }
                )

        locked.person_type = person_type
        locked.document = new_document
        locked.full_clean(validate_unique=False, validate_constraints=False)

        try:
            with transaction.atomic():
                _apply_identity_correction(
                    locked,
                    previous_document=previous_document,
                    previous_person_type=previous_person_type,
                    new_document=new_document,
                    new_person_type=person_type,
                )
                ClientDocumentAudit.objects.create(
                    actor=actor,
                    profile=locked,
                    previous_person_type=previous_person_type,
                    new_person_type=person_type,
                    previous_document_fingerprint=_document_fingerprint(
                        previous_document
                    ),
                    new_document_fingerprint=_document_fingerprint(new_document),
                    reason_code=reason_code,
                    reason="",
                )
        except IntegrityError:
            if (
                ClientProfile.objects.filter(document=new_document)
                .exclude(pk=locked.pk)
                .exists()
            ):
                raise DocumentAlreadyInUse(
                    "This document is already linked to another account."
                ) from None
            # Never re-raise the database error: PostgreSQL may include row
            # values such as the document and name in its message.
            raise ClientServiceError(
                "The correction could not be saved."
            ) from None
        except DatabaseError:
            raise ClientServiceError(
                "The correction could not be saved."
            ) from None

        locked.refresh_from_db()

    return locked


def _active_profile(user, *, for_update=False):
    """Return the profile only while the account is active in the database.

    Writes (addresses and profile updates) pass ``for_update=True``, so a
    concurrent deactivation waits for them. Reads re-check the persisted flag
    but do not lock it: a deactivation committed after the check can still
    complete while a read already in flight returns its result.
    """
    if not getattr(user, "pk", None) or not getattr(
        user, "is_authenticated", False
    ):
        raise InactiveAccount(
            "Only an active authenticated account can manage addresses."
        )

    user_model = get_user_model()
    users = user_model.objects.filter(pk=user.pk, is_active=True)
    if for_update:
        users = users.select_for_update()

    try:
        users.get()
    except user_model.DoesNotExist:
        raise InactiveAccount(
            "Only an active authenticated account can manage addresses."
        ) from None

    # Keep the same lock order as the profile update service: account row
    # first, then the profile row. Administrative corrections lock only the
    # profile, so they cannot deadlock against these writers.
    profiles = ClientProfile.objects.filter(user_id=user.pk)
    if for_update:
        profiles = profiles.select_for_update()
    profile = profiles.first()
    if profile is None:
        raise ProfileNotFound("A confirmed commercial profile is required.")
    return profile


def _owned_address(profile, address_id):
    try:
        return profile.addresses.get(pk=address_id)
    except (Address.DoesNotExist, TypeError, ValueError):
        raise AddressNotFound("Address not found.") from None


def create_address(
    user,
    *,
    postal_code,
    street,
    number="",
    no_number=False,
    complement="",
    district,
    city,
    state,
    label="",
):
    with transaction.atomic():
        profile = _active_profile(user, for_update=True)
        address = Address(
            profile=profile,
            postal_code=postal_code,
            street=street,
            number=number,
            no_number=no_number,
            complement=complement,
            district=district,
            city=city,
            state=state,
            label=label,
        )
        address.save()
    return address


def get_owned_address(user, address_id):
    return _owned_address(_active_profile(user), address_id)


def list_addresses(user):
    return _active_profile(user).addresses.all()


def update_address(user, address_id, **changes):
    with transaction.atomic():
        profile = _active_profile(user, for_update=True)
        unknown = set(changes) - set(ADDRESS_FIELDS)
        if unknown:
            raise ValueError(f"Unknown address fields: {sorted(unknown)}")

        address = _owned_address(profile, address_id)
        for field, value in changes.items():
            setattr(address, field, value)
        address.save()
    return address


def _validation_field_names(exc, allowed):
    if not hasattr(exc, "message_dict"):
        return ("non_field_errors",)
    fields = []
    for field in exc.message_dict:
        if field in allowed:
            fields.append(field)
        else:
            fields.append("non_field_errors")
    return tuple(dict.fromkeys(fields))


def review_checkout_selection(user, address_id):
    """Validate one explicitly selected address without writing anything.

    The profile is checked before the address so a profile-less account cannot
    use this read to discover whether another account owns an address.
    """
    profile = _active_profile(user)
    profile_errors = []
    try:
        profile.full_clean(
            validate_unique=False, validate_constraints=False
        )
    except ValidationError as exc:
        profile_errors.extend(_validation_field_names(exc, PROFILE_FIELDS))
    if not profile.phone:
        profile_errors.append("phone")
    if profile_errors:
        raise ProfileIncomplete(profile_errors)

    address = _owned_address(profile, address_id)
    try:
        address.full_clean(
            validate_unique=False, validate_constraints=False
        )
    except ValidationError as exc:
        raise AddressIncomplete(
            _validation_field_names(exc, set(ADDRESS_FIELDS) | {"no_number"})
        ) from None

    return CheckoutReview(profile=profile, address=address)


def checkout_readiness(user):
    """Safe pre-checkout state without persisting a readiness flag.

    Returns only reason codes and never profile, document, phone or address
    values. It does not create an order or reserve stock.
    """
    if not getattr(user, "pk", None) or not getattr(
        user, "is_authenticated", False
    ):
        return CheckoutReadiness(False, ("account",))

    user_model = get_user_model()
    if not user_model.objects.filter(pk=user.pk, is_active=True).exists():
        return CheckoutReadiness(False, ("account",))

    profile = ClientProfile.objects.filter(user_id=user.pk).first()
    if profile is None:
        return CheckoutReadiness(False, ("profile",))

    missing = []
    try:
        profile.full_clean(validate_unique=False, validate_constraints=False)
    except ValidationError:
        missing.append("profile")

    if not profile.phone:
        missing.append("phone")

    if not profile.addresses.exists():
        missing.append("address")

    return CheckoutReadiness(not missing, tuple(missing))
