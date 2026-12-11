from django.db import migrations


IDENTITY_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION clients_reject_untrusted_identity_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.person_type IS DISTINCT FROM OLD.person_type
       OR NEW.document IS DISTINCT FROM OLD.document THEN
        IF current_setting('clients.identity_correction', true)
           IS DISTINCT FROM 'trusted_writer' THEN
            RAISE EXCEPTION 'confirmed client identity is immutable'
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS clients_profile_identity_guard
    ON clients_clientprofile;
CREATE TRIGGER clients_profile_identity_guard
BEFORE UPDATE OF person_type, document ON clients_clientprofile
FOR EACH ROW
EXECUTE FUNCTION clients_reject_untrusted_identity_change();
"""

IDENTITY_GUARD_REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS clients_profile_identity_guard
    ON clients_clientprofile;
DROP FUNCTION IF EXISTS clients_reject_untrusted_identity_change();
"""

AUDIT_GUARD_SQL = r"""
-- Keep these codes in sync with clients.models.CorrectionReason.
CREATE OR REPLACE FUNCTION clients_guard_audit_insert()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.reason_code IS NULL
       OR NEW.reason_code NOT IN (
           'document_typo',
           'person_type_change',
           'customer_request',
           'other'
       )
       OR NEW.reason IS DISTINCT FROM '' THEN
        RAISE EXCEPTION
            'new client audit rows require a closed reason code and no free text'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS clients_audit_insert_guard
    ON clients_clientdocumentaudit;
CREATE TRIGGER clients_audit_insert_guard
BEFORE INSERT ON clients_clientdocumentaudit
FOR EACH ROW
EXECUTE FUNCTION clients_guard_audit_insert();

CREATE OR REPLACE FUNCTION clients_reject_audit_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'client audit rows are append-only'
        USING ERRCODE = 'integrity_constraint_violation';
END;
$$;

DROP TRIGGER IF EXISTS clients_audit_append_only
    ON clients_clientdocumentaudit;
CREATE TRIGGER clients_audit_append_only
BEFORE UPDATE OR DELETE ON clients_clientdocumentaudit
FOR EACH ROW
EXECUTE FUNCTION clients_reject_audit_mutation();
"""

AUDIT_GUARD_REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS clients_audit_append_only
    ON clients_clientdocumentaudit;
DROP FUNCTION IF EXISTS clients_reject_audit_mutation();
DROP TRIGGER IF EXISTS clients_audit_insert_guard
    ON clients_clientdocumentaudit;
DROP FUNCTION IF EXISTS clients_guard_audit_insert();
"""

CORRECTION_FUNCTION_SQL = r"""
CREATE OR REPLACE FUNCTION clients_apply_identity_correction(
    p_profile_id bigint,
    p_expected_person_type text,
    p_expected_document text,
    p_new_person_type text,
    p_new_document text,
    p_full_name text,
    p_legal_name text,
    p_trade_name text,
    p_responsible_name text
)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    current_person_type text;
    current_document text;
BEGIN
    SELECT person_type, document
      INTO current_person_type, current_document
      FROM clients_clientprofile
     WHERE id = p_profile_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'client profile not found'
            USING ERRCODE = 'no_data_found';
    END IF;

    IF current_person_type IS DISTINCT FROM p_expected_person_type
       OR current_document IS DISTINCT FROM p_expected_document THEN
        RAISE EXCEPTION 'client identity changed before correction'
            USING ERRCODE = 'serialization_failure';
    END IF;

    PERFORM set_config(
        'clients.identity_correction',
        'trusted_writer',
        true
    );

    UPDATE clients_clientprofile
       SET person_type = p_new_person_type,
           document = p_new_document,
           full_name = p_full_name,
           legal_name = p_legal_name,
           trade_name = p_trade_name,
           responsible_name = p_responsible_name,
           updated_at = NOW()
     WHERE id = p_profile_id;

    PERFORM set_config('clients.identity_correction', '', true);
END;
$$;
"""

CORRECTION_FUNCTION_REVERSE_SQL = r"""
DROP FUNCTION IF EXISTS clients_apply_identity_correction(
    bigint,
    text,
    text,
    text,
    text,
    text,
    text,
    text,
    text
);
"""


class Migration(migrations.Migration):

    dependencies = [
        ("clients", "0002_structured_audit_reason"),
    ]

    operations = [
        migrations.RunSQL(IDENTITY_GUARD_SQL, IDENTITY_GUARD_REVERSE_SQL),
        migrations.RunSQL(AUDIT_GUARD_SQL, AUDIT_GUARD_REVERSE_SQL),
        migrations.RunSQL(
            CORRECTION_FUNCTION_SQL,
            CORRECTION_FUNCTION_REVERSE_SQL,
        ),
    ]
