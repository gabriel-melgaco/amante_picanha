from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from .validators import (
    PERSON_TYPE_PF,
    PERSON_TYPE_PJ,
    PERSON_TYPES,
    UF_CHOICES,
    normalize_phone,
    normalize_postal_code,
    validate_document,
    validate_phone,
)


IDENTITY_FIELDS = ("person_type", "document")


class IdentityChangeNotAllowed(ValidationError):
    """A confirmed commercial identity changed outside the correction service."""


class PersonType(models.TextChoices):
    PF = PERSON_TYPE_PF, "Pessoa física"
    PJ = PERSON_TYPE_PJ, "Pessoa jurídica"


class CorrectionReason(models.TextChoices):
    DOCUMENT_TYPO = "document_typo", "Erro de digitação no documento"
    PERSON_TYPE_CHANGE = (
        "person_type_change",
        "Mudança entre pessoa física e jurídica",
    )
    CUSTOMER_REQUEST = "customer_request", "Solicitação do cliente"
    OTHER = "other", "Outra atualização cadastral"


class ClientProfileQuerySet(models.QuerySet):
    """Blocks ORM batch writes that could replace a confirmed identity."""

    def update(self, **kwargs):
        if set(IDENTITY_FIELDS) & kwargs.keys():
            raise IdentityChangeNotAllowed(
                "The confirmed commercial identity cannot be changed here."
            )
        return super().update(**kwargs)

    def bulk_update(self, objs, fields, batch_size=None):
        if set(IDENTITY_FIELDS) & set(fields):
            raise IdentityChangeNotAllowed(
                "The confirmed commercial identity cannot be changed here."
            )
        return super().bulk_update(objs, fields, batch_size)

    def bulk_create(self, objs, *args, **kwargs):
        if kwargs.get("update_conflicts") and set(IDENTITY_FIELDS) & set(
            kwargs.get("update_fields") or ()
        ):
            raise IdentityChangeNotAllowed(
                "The confirmed commercial identity cannot be changed here."
            )
        return super().bulk_create(objs, *args, **kwargs)


class ClientProfile(models.Model):
    """The single commercial identity of an account.

    Rows only come from the confirmation service. After confirmation, model
    saves and the project's ORM batch writes refuse to replace person_type or
    document; a PostgreSQL trigger also rejects any identity update that did
    not come from the audited correction function.

    shortcut: privileged SQL can still invoke the correction function or set
    the transaction-local writer setting directly. This guard covers the
    application ORM, not arbitrary database operators.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="client_profile",
    )
    person_type = models.CharField(max_length=2, choices=PersonType.choices)
    document = models.CharField(max_length=14)
    full_name = models.CharField(max_length=255, blank=True, default="")
    legal_name = models.CharField(max_length=255, blank=True, default="")
    trade_name = models.CharField(max_length=255, blank=True, default="")
    responsible_name = models.CharField(max_length=255, blank=True, default="")
    # Blank is tolerated only for defensive reads; the service requires it.
    phone = models.CharField(max_length=11, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ClientProfileQuerySet.as_manager()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(person_type__in=PERSON_TYPES),
                name="clients_profile_person_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        person_type=PERSON_TYPE_PF,
                        document__regex=r"^[0-9]{11}$",
                    )
                    | models.Q(
                        person_type=PERSON_TYPE_PJ,
                        document__regex=r"^[0-9A-Z]{12}[0-9]{2}$",
                    )
                ),
                name="clients_profile_document_shape",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        person_type=PERSON_TYPE_PF,
                        full_name__regex=r"\S",
                        legal_name="",
                        trade_name="",
                        responsible_name="",
                    )
                    | models.Q(
                        person_type=PERSON_TYPE_PJ,
                        full_name="",
                        legal_name__regex=r"\S",
                        responsible_name__regex=r"\S",
                    )
                ),
                name="clients_profile_type_fields",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(phone="")
                    | models.Q(phone__regex=r"^[1-9][1-9]9[0-9]{8}$")
                    | models.Q(phone__regex=r"^[1-9][1-9][2-5][0-9]{7}$")
                ),
                name="clients_profile_phone_shape",
            ),
            models.UniqueConstraint(
                fields=["document"],
                name="clients_profile_document_unique",
            ),
        ]

    def __str__(self):
        return f"{self.get_person_type_display()} profile of user {self.user_id}"

    def clean_fields(self, exclude=None):
        exclude = exclude or set()
        if "person_type" not in exclude and self.person_type not in PERSON_TYPES:
            raise ValidationError({"person_type": ["Unknown person type."]})
        if "document" not in exclude:
            try:
                self.document = validate_document(
                    self.document, self.person_type
                )
            except ValidationError as exc:
                raise ValidationError(
                    {"document": exc.messages}
                ) from None
        if "phone" not in exclude:
            try:
                self.phone = validate_phone(self.phone) if self.phone else ""
            except ValidationError as exc:
                raise ValidationError({"phone": exc.messages}) from None
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        errors = {}

        for field in ("full_name", "legal_name", "trade_name", "responsible_name"):
            value = getattr(self, field)
            if value is None:
                value = ""
            if not isinstance(value, str):
                errors[field] = ["Text fields must be strings."]
                continue
            setattr(self, field, value.strip())

        if self.person_type == PERSON_TYPE_PF:
            if not self.full_name:
                errors["full_name"] = ["Full name is required for PF."]
            if self.legal_name:
                errors["legal_name"] = ["Legal name is not allowed for PF."]
            if self.trade_name:
                errors["trade_name"] = ["Trade name is not allowed for PF."]
            if self.responsible_name:
                errors["responsible_name"] = [
                    "Responsible name is not allowed for PF."
                ]
        elif self.person_type == PERSON_TYPE_PJ:
            if self.full_name:
                errors["full_name"] = ["Full name is not allowed for PJ."]
            if not self.legal_name:
                errors["legal_name"] = ["Legal name is required for PJ."]
            if not self.responsible_name:
                errors["responsible_name"] = [
                    "Responsible name is required for PJ."
                ]
        else:
            errors["person_type"] = ["Unknown person type."]

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean(validate_unique=False, validate_constraints=False)

        update_fields = kwargs.get("update_fields")
        identity_fields = set(IDENTITY_FIELDS)
        if update_fields is not None:
            identity_fields &= set(update_fields)

        if self.pk is not None and identity_fields:
            stored = (
                type(self)
                .objects.filter(pk=self.pk)
                .values_list(*IDENTITY_FIELDS)
                .first()
            )
            if stored is not None:
                stored_by_field = dict(zip(IDENTITY_FIELDS, stored))
                if any(
                    getattr(self, field) != stored_by_field[field]
                    for field in identity_fields
                ):
                    raise IdentityChangeNotAllowed(
                        "The confirmed commercial identity cannot be changed here."
                    )

        return super().save(*args, **kwargs)


class Address(models.Model):
    """A complete address owned by one commercial profile.

    There is no soft-delete flag yet. Orders do not exist in this phase.

    shortcut: no deletion service is exposed; the orders phase must define
    soft-delete/history policy before deleting any referenced address.
    """

    profile = models.ForeignKey(
        ClientProfile,
        on_delete=models.CASCADE,
        related_name="addresses",
    )
    label = models.CharField(max_length=50, blank=True, default="")
    postal_code = models.CharField(max_length=8)
    street = models.CharField(max_length=255)
    number = models.CharField(max_length=20, blank=True, default="")
    no_number = models.BooleanField(default=False)
    complement = models.CharField(max_length=255, blank=True, default="")
    district = models.CharField(max_length=120)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2, choices=UF_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(postal_code__regex=r"^[0-9]{8}$"),
                name="clients_address_postal_code_shape",
            ),
            models.CheckConstraint(
                condition=models.Q(state__in=[uf for uf, _label in UF_CHOICES]),
                name="clients_address_state_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(street__regex=r"\S")
                    & models.Q(district__regex=r"\S")
                    & models.Q(city__regex=r"\S")
                ),
                name="clients_address_required_text",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(no_number=True, number="")
                    | models.Q(no_number=False, number__regex=r"\S")
                ),
                name="clients_address_number_exclusive",
            ),
        ]

    def __str__(self):
        return f"Address {self.pk} of profile {self.profile_id}"

    def clean_fields(self, exclude=None):
        exclude = exclude or set()
        if "postal_code" not in exclude:
            try:
                self.postal_code = normalize_postal_code(self.postal_code)
            except ValidationError as exc:
                raise ValidationError(
                    {"postal_code": exc.messages}
                ) from None
        if "state" not in exclude and isinstance(self.state, str):
            self.state = self.state.strip().upper()
        super().clean_fields(exclude=exclude)

    def clean(self):
        super().clean()
        errors = {}

        for field in (
            "label",
            "street",
            "number",
            "complement",
            "district",
            "city",
        ):
            value = getattr(self, field)
            if value is None:
                value = ""
            if not isinstance(value, str):
                errors[field] = ["Text fields must be strings."]
                continue
            setattr(self, field, value.strip())

        for field in ("street", "district", "city"):
            if not getattr(self, field):
                errors[field] = ["This field is required."]

        if self.no_number and self.number:
            errors["number"] = ["Omit the number when no_number is set."]
        if not self.no_number and not self.number:
            errors["number"] = ["Number is required when no_number is false."]

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean(validate_unique=False, validate_constraints=False)
        super().save(*args, **kwargs)


class ClientDocumentAudit(models.Model):
    """Append-only evidence of an administrative document/type correction.

    Full documents are never stored here: keyed fingerprints allow matching
    without keeping plaintext PII. New rows require a closed reason code and
    empty free text; PostgreSQL triggers also reject updates and deletes.

    shortcut: fingerprints are not recoverable and depend on SECRET_KEY;
    revisit before the admin phase if old/new values, key rotation or an
    erasure/retention policy are required.
    """

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="client_document_audits",
    )
    profile = models.ForeignKey(
        ClientProfile,
        on_delete=models.PROTECT,
        related_name="document_audits",
    )
    previous_person_type = models.CharField(max_length=2)
    new_person_type = models.CharField(max_length=2)
    previous_document_fingerprint = models.CharField(max_length=64)
    new_document_fingerprint = models.CharField(max_length=64)
    reason_code = models.CharField(
        max_length=32,
        choices=CorrectionReason.choices,
        blank=True,
        default="",
    )
    # Legacy free-text reason. New rows keep it empty; existing rows are
    # preserved until a separate inspection/remediation decision.
    reason = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(reason_code="")
                    | models.Q(reason_code__in=CorrectionReason.values)
                ),
                name="clients_audit_reason_code_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(reason_code="") | models.Q(reason=""),
                name="clients_audit_reason_shape",
            ),
        ]

    def __str__(self):
        return f"Document correction {self.pk} of profile {self.profile_id}"
