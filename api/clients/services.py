import re
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.crypto import salted_hmac

from accounts.permissions import can_access_admin

from .models import Address, ClientDocumentAudit, ClientProfile
from .validators import PERSON_TYPE_PF, validate_document

PROFILE_FIELDS = (
    "person_type",
    "document",
    "full_name",
    "legal_name",
    "trade_name",
    "responsible_name",
    "phone",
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
AUDIT_REASON_MAX_LENGTH = 1000
_REASON_DOCUMENT_MASK = re.compile(r"[.\-/\s()]")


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


class AdminAuthorizationRequired(ClientServiceError):
    pass


class CorrectionReasonRequired(ClientServiceError):
    pass


class CorrectionReasonContainsDocument(ClientServiceError):
    pass


class DocumentUnchanged(ClientServiceError):
    pass


@dataclass(frozen=True)
class CheckoutReadiness:
    ready: bool
    missing: tuple[str, ...]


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


def _reason_contains_document(reason, *documents):
    normalized = _REASON_DOCUMENT_MASK.sub("", reason).upper()
    return any(document and document.upper() in normalized for document in documents)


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


def _document_fingerprint(document):
    return salted_hmac(
        "clients.document-audit.v1",
        document,
        algorithm="sha256",
    ).hexdigest()


def correct_client_profile_document(
    actor,
    profile,
    *,
    person_type,
    document,
    reason,
    full_name=None,
    legal_name=None,
    trade_name=None,
    responsible_name=None,
):
    """Administrative correction of a document/type, never by the client.

    Requires the explicit admin grant, a reason and a valid unique document.
    Only document/type are corrected: when the type is unchanged, a name
    change is refused; when it changes, the target type's names are required.
    The audit row is written in the same transaction; no audit means no
    correction.

    shortcut: a type change clears the previous type's names and the audit
    keeps only document/type fingerprints. Retaining old names needs a PII
    retention/encryption decision.
    """
    if actor is None or not can_access_admin(actor):
        raise AdminAuthorizationRequired(
            "The actor cannot correct commercial documents."
        )

    if not isinstance(reason, str) or not reason.strip():
        raise CorrectionReasonRequired("A correction reason is required.")
    reason = reason.strip()
    if len(reason) > AUDIT_REASON_MAX_LENGTH:
        raise ValidationError(
            {"reason": ["The correction reason is too long."]}
        )

    new_document = validate_document(document, person_type)

    with transaction.atomic():
        locked = ClientProfile.objects.select_for_update().get(pk=profile.pk)
        previous_document = locked.document
        previous_person_type = locked.person_type

        if (
            new_document == previous_document
            and person_type == previous_person_type
        ):
            raise DocumentUnchanged("The document and type are unchanged.")

        if _reason_contains_document(reason, previous_document, new_document):
            raise CorrectionReasonContainsDocument(
                "The reason must not contain the previous or new document."
            )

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

        try:
            with transaction.atomic():
                locked.save()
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

        ClientDocumentAudit.objects.create(
            actor=actor,
            profile=locked,
            previous_person_type=previous_person_type,
            new_person_type=person_type,
            previous_document_fingerprint=_document_fingerprint(previous_document),
            new_document_fingerprint=_document_fingerprint(new_document),
            reason=reason,
        )

    return locked


def create_address(
    profile,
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


def get_owned_address(profile, address_id):
    try:
        return profile.addresses.get(pk=address_id)
    except Address.DoesNotExist:
        raise AddressNotFound("Address not found for this profile.") from None


def list_addresses(profile):
    return profile.addresses.all()


def update_address(profile, address_id, **changes):
    unknown = set(changes) - set(ADDRESS_FIELDS)
    if unknown:
        raise ValueError(f"Unknown address fields: {sorted(unknown)}")

    address = get_owned_address(profile, address_id)
    for field, value in changes.items():
        setattr(address, field, value)
    address.save()
    return address


def checkout_readiness(user):
    """Safe pre-checkout state without persisting a readiness flag.

    Returns only reason codes and never profile, document, phone or address
    values. It does not create an order or reserve stock.
    """
    if (
        not getattr(user, "pk", None)
        or not getattr(user, "is_authenticated", False)
        or not getattr(user, "is_active", False)
    ):
        return CheckoutReadiness(False, ("account",))

    profile = ClientProfile.objects.filter(user=user).first()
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
