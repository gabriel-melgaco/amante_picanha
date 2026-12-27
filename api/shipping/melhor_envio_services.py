from datetime import timedelta
import re
import secrets

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .crypto import MelhorEnvioTokenError, decrypt_token, encrypt_token
from .errors import MelhorEnvioDomainError, ShippingValidationError
from .melhor_envio import (
    MelhorEnvioClient,
    MelhorEnvioError,
    MelhorEnvioForbidden,
    MelhorEnvioInvalidGrant,
    MelhorEnvioInvalidResponse,
    MelhorEnvioNetworkError,
    MelhorEnvioRateLimited,
    MelhorEnvioServerError,
    MelhorEnvioTimeout,
    MelhorEnvioUnauthorized,
    MelhorEnvioUnprocessable,
    sanitize_validation_fields,
)
from .melhor_envio_config import (
    ACCESS_TOKEN_REFRESH_SKEW_SECONDS,
    CONNECTION_ERROR_CODES,
    OAUTH_STATE_TTL_SECONDS,
    REFRESH_LEASE_SECONDS,
    REQUIRED_SCOPES,
    get_melhor_envio_runtime,
    scopes_satisfy,
)
from .models import (
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
)

OAUTH_SESSION_KEY = "melhor_envio_oauth_state"
MAX_VERSION = 2**31 - 1
REFRESH_MIN_INTERVAL_SECONDS = 300
SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

ERROR_DETAILS = {
    "melhor_envio_disabled": (
        "A integração com o Melhor Envio está desativada."
    ),
    "melhor_envio_not_configured": (
        "A integração com o Melhor Envio não está configurada no servidor."
    ),
    "melhor_envio_not_connected": (
        "Nenhuma conta do Melhor Envio está conectada."
    ),
    "melhor_envio_already_connected": (
        "Já existe uma conta do Melhor Envio conectada."
    ),
    "melhor_envio_oauth_state_invalid": (
        "A solicitação de autorização expirou ou é inválida."
    ),
    "melhor_envio_oauth_denied": (
        "A autorização no Melhor Envio foi recusada."
    ),
    "melhor_envio_reauthorization_required": (
        "É necessário reautorizar a conta no Melhor Envio."
    ),
    "melhor_envio_provider_timeout": (
        "O Melhor Envio demorou para responder. Tente novamente."
    ),
    "melhor_envio_provider_unavailable": (
        "O Melhor Envio está indisponível no momento. Tente novamente."
    ),
    "melhor_envio_provider_validation_error": (
        "O Melhor Envio recusou os dados do envio. Corrija as informações e "
        "tente novamente."
    ),
    "melhor_envio_rate_limited": (
        "O Melhor Envio limitou as requisições. Tente novamente em instantes."
    ),
    "melhor_envio_invalid_response": (
        "O Melhor Envio retornou uma resposta inválida."
    ),
    "melhor_envio_version_conflict": (
        "Os dados mudaram em outra sessão. Recarregue antes de salvar."
    ),
    "melhor_envio_service_not_found": "Serviço não encontrado.",
    "melhor_envio_service_unavailable": (
        "Este serviço está indisponível e não pode ser habilitado."
    ),
    "melhor_envio_provider_network": (
        "Falha de rede ao comunicar com o Melhor Envio. Tente novamente."
    ),
    "melhor_envio_provider_server_error": (
        "O Melhor Envio retornou um erro interno. Atualize o status antes de "
        "tentar novamente."
    ),
    "melhor_envio_order_not_paid": (
        "O pedido precisa estar pago para criar o envio."
    ),
    "melhor_envio_origin_incomplete": (
        "Preencha o CPF/CNPJ do remetente na origem de envio."
    ),
    "melhor_envio_state_register_required": (
        "Informe a inscrição estadual do remetente para envio com NF-e."
    ),
    "melhor_envio_cart_already_exists": (
        "Já existe um envio em andamento para este pedido."
    ),
    "melhor_envio_cart_uncertain": (
        "O carrinho ficou incerto. Confira o Melhor Envio e libere uma nova "
        "tentativa."
    ),
    "melhor_envio_cart_not_found": (
        "Nenhum envio do Melhor Envio foi criado para este pedido."
    ),
    "melhor_envio_volume_mapping_unavailable": (
        "Não foi possível mapear os volumes do pedido para o envio."
    ),
    "melhor_envio_purchase_not_ready": (
        "Os envios ainda não estão prontos para a compra."
    ),
    "melhor_envio_purchase_uncertain": (
        "A compra ficou incerta. Sincronize o status antes de tentar novamente."
    ),
    "melhor_envio_generate_not_ready": (
        "Os envios ainda não estão liberados para gerar a etiqueta."
    ),
    "melhor_envio_generate_uncertain": (
        "A geração da etiqueta ficou incerta. Sincronize o status."
    ),
    "melhor_envio_generate_failed": (
        "O Melhor Envio recusou a geração da etiqueta."
    ),
    "melhor_envio_print_not_ready": "As etiquetas ainda não foram geradas.",
    "melhor_envio_status_invalid": "Status de envio inválido.",
}

ERROR_STATUS = {
    "melhor_envio_disabled": 503,
    "melhor_envio_not_configured": 503,
    "melhor_envio_rate_limited": 503,
    "melhor_envio_not_connected": 409,
    "melhor_envio_already_connected": 409,
    "melhor_envio_reauthorization_required": 409,
    "melhor_envio_version_conflict": 409,
    "melhor_envio_service_unavailable": 409,
    "melhor_envio_service_not_found": 404,
    "melhor_envio_oauth_state_invalid": 400,
    "melhor_envio_oauth_denied": 400,
    "melhor_envio_provider_timeout": 504,
    "melhor_envio_provider_unavailable": 502,
    "melhor_envio_provider_validation_error": 422,
    "melhor_envio_provider_network": 502,
    "melhor_envio_provider_server_error": 502,
    "melhor_envio_invalid_response": 502,
    "melhor_envio_order_not_paid": 409,
    "melhor_envio_origin_incomplete": 409,
    "melhor_envio_state_register_required": 409,
    "melhor_envio_cart_already_exists": 409,
    "melhor_envio_cart_uncertain": 409,
    "melhor_envio_cart_not_found": 409,
    "melhor_envio_volume_mapping_unavailable": 409,
    "melhor_envio_purchase_not_ready": 409,
    "melhor_envio_purchase_uncertain": 409,
    "melhor_envio_generate_not_ready": 409,
    "melhor_envio_generate_uncertain": 409,
    "melhor_envio_generate_failed": 409,
    "melhor_envio_print_not_ready": 409,
    "melhor_envio_status_invalid": 409,
}


def _now():
    return timezone.now()


def _error(
    code,
    *,
    retry_after_seconds=None,
    status=None,
    http_status=None,
    validation_fields=(),
):
    return MelhorEnvioDomainError(
        code,
        ERROR_DETAILS.get(code, "Não foi possível concluir a operação."),
        status=status or ERROR_STATUS.get(code, 409),
        retry_after_seconds=retry_after_seconds,
        http_status=http_status,
        validation_fields=validation_fields,
    )


def _expected_version(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > MAX_VERSION
    ):
        raise ShippingValidationError(
            {"expected_version": ["Informe uma versão válida."]}
        )
    return value


def _boolean(value, field):
    if not isinstance(value, bool):
        raise ShippingValidationError(
            {field: ["Deve ser verdadeiro ou falso."]}
        )
    return value


def _require_config():
    runtime = get_melhor_envio_runtime()
    if not runtime["enabled"]:
        raise _error("melhor_envio_disabled")
    if not runtime["configured"] or runtime["config"] is None:
        raise _error("melhor_envio_not_configured")
    return runtime["config"]


def _scopes_satisfy(scopes):
    return scopes_satisfy(scopes)


def _normalize_scopes(scopes):
    result = []
    for scope in scopes:
        if isinstance(scope, str) and SCOPE_PATTERN.fullmatch(scope):
            if scope not in result:
                result.append(scope)
    return result


def get_melhor_envio_connection():
    return MelhorEnvioConnection.objects.filter(pk=1).first()


def list_melhor_envio_services():
    return MelhorEnvioService.objects.select_related("company").order_by(
        "company__name",
        "company_id",
        "name",
        "external_id",
        "pk",
    )


def _mark_reauth_fields(connection, now):
    connection.status = MelhorEnvioConnection.Status.REAUTHORIZATION_REQUIRED
    connection.access_token_ciphertext = None
    connection.refresh_token_ciphertext = None
    connection.access_token_expires_at = None
    connection.refresh_token_expires_at = None
    connection.refresh_lease_id = None
    connection.refresh_lease_expires_at = None
    connection.last_error_code = "melhor_envio_reauthorization_required"
    connection.last_error_at = now


def _mark_reauth_by_id():
    now = _now()
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if connection is not None:
            _mark_reauth_fields(connection, now)
            connection.version += 1
            connection.save(
                update_fields=[
                    "status",
                    "access_token_ciphertext",
                    "refresh_token_ciphertext",
                    "access_token_expires_at",
                    "refresh_token_expires_at",
                    "refresh_lease_id",
                    "refresh_lease_expires_at",
                    "last_error_code",
                    "last_error_at",
                    "version",
                    "updated_at",
                ]
            )


def _mark_reauthorization_and_raise():
    _mark_reauth_by_id()
    raise _error("melhor_envio_reauthorization_required")


def _record_connection_error(code):
    if code not in CONNECTION_ERROR_CODES:
        return
    now = _now()
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if connection is None or connection.status != "connected":
            return
        connection.last_error_code = code
        connection.last_error_at = now
        connection.version += 1
        connection.save(
            update_fields=[
                "last_error_code",
                "last_error_at",
                "version",
                "updated_at",
            ]
        )


def _require_connected_connection(config):
    connection = MelhorEnvioConnection.objects.filter(pk=1).first()
    if connection is None or connection.status == "disconnected":
        raise _error("melhor_envio_not_connected")
    if connection.status == "reauthorization_required":
        raise _error("melhor_envio_reauthorization_required")
    if connection.status != "connected":
        raise _error("melhor_envio_not_connected")
    if connection.environment != config.environment:
        now = _now()
        with transaction.atomic():
            locked = (
                MelhorEnvioConnection.objects.select_for_update()
                .filter(pk=1)
                .first()
            )
            if locked is not None and locked.environment != config.environment:
                _mark_reauth_fields(locked, now)
                locked.version += 1
                locked.save(
                    update_fields=[
                        "status",
                        "access_token_ciphertext",
                        "refresh_token_ciphertext",
                        "access_token_expires_at",
                        "refresh_token_expires_at",
                        "refresh_lease_id",
                        "refresh_lease_expires_at",
                        "last_error_code",
                        "last_error_at",
                        "version",
                        "updated_at",
                    ]
                )
        raise _error("melhor_envio_reauthorization_required")
    if not _scopes_satisfy(connection.granted_scopes):
        _mark_reauth_by_id()
        raise _error("melhor_envio_reauthorization_required")
    return connection


def _decrypt_access_or_mark(connection):
    try:
        return decrypt_token(connection.access_token_ciphertext)
    except MelhorEnvioTokenError:
        _mark_reauth_by_id()
        raise _error("melhor_envio_reauthorization_required")


def _needs_proactive_refresh(connection, now):
    expires = connection.access_token_expires_at
    if expires is None:
        return True
    if expires <= now:
        return True
    if expires > now + timedelta(seconds=ACCESS_TOKEN_REFRESH_SKEW_SECONDS):
        return False
    # Avoid a refresh loop when a provider issues tokens shorter than the skew.
    last_refresh = connection.last_refresh_at
    if (
        last_refresh is not None
        and timedelta(0)
        <= now - last_refresh
        < timedelta(seconds=REFRESH_MIN_INTERVAL_SECONDS)
    ):
        return False
    return True


def _valid_access_snapshot(config):
    connection = _require_connected_connection(config)
    now = _now()
    if (
        not connection.refresh_token_expires_at
        or connection.refresh_token_expires_at <= now
    ):
        _mark_reauth_by_id()
        raise _error("melhor_envio_reauthorization_required")
    if not _needs_proactive_refresh(connection, now):
        return (
            _decrypt_access_or_mark(connection),
            connection.access_token_ciphertext,
        )
    return _refresh_with_lease(
        config, proactive=True, stale_ciphertext=None
    )


def get_valid_access_token():
    config = _require_config()
    token, _ciphertext = _valid_access_snapshot(config)
    return token


def ensure_melhor_envio_quote_scope():
    """Fail before quotation/fulfillment work if stored scopes are insufficient."""
    connection = MelhorEnvioConnection.objects.filter(pk=1).first()
    if connection is None:
        return
    if connection.status == "reauthorization_required":
        raise _error("melhor_envio_reauthorization_required")
    if connection.status in ("connected", "error") and not _scopes_satisfy(
        connection.granted_scopes
    ):
        _mark_reauth_by_id()
        raise _error("melhor_envio_reauthorization_required")


def calculate_melhor_envio_shipping(payload):
    """Quote shipping through the provider; no transaction should be open."""
    config = _require_config()
    _require_connected_connection(config)
    return _call_authenticated(
        lambda client, token: client.calculate_shipping(token, payload)
    )


def add_melhor_envio_to_cart(payload):
    """Create a cart shipment; no transaction should be open."""
    config = _require_config()
    _require_connected_connection(config)
    return _call_authenticated(
        lambda client, token: client.add_to_cart(token, payload)
    )


def purchase_melhor_envio_shipments(order_ids):
    """Checkout cart shipments; no transaction should be open."""
    config = _require_config()
    _require_connected_connection(config)
    return _call_authenticated(
        lambda client, token: client.purchase_shipments(token, order_ids)
    )


def generate_melhor_envio_labels(order_ids):
    """Generate labels for purchased shipments; no transaction should be open."""
    config = _require_config()
    _require_connected_connection(config)
    return _call_authenticated(
        lambda client, token: client.generate_labels(token, order_ids)
    )


def print_melhor_envio_labels(order_ids):
    """Get the provider print URL; no transaction should be open."""
    config = _require_config()
    _require_connected_connection(config)
    return _call_authenticated(
        lambda client, token: client.print_labels(token, order_ids)
    )


def get_melhor_envio_tracking(order_ids):
    """Fetch tracking events; no transaction should be open."""
    config = _require_config()
    _require_connected_connection(config)
    return _call_authenticated(
        lambda client, token: client.get_tracking(token, order_ids)
    )


def _map_client_error(exc):
    if isinstance(exc, MelhorEnvioTimeout):
        return "melhor_envio_provider_timeout", None
    if isinstance(exc, MelhorEnvioNetworkError):
        # Distinct from 4xx/5xx refusals: fulfillment treats network failures
        # as ambiguous (uncertain), never as definitive rejections.
        return "melhor_envio_provider_network", None
    if isinstance(exc, MelhorEnvioRateLimited):
        return (
            "melhor_envio_rate_limited",
            getattr(exc, "retry_after_seconds", None),
        )
    if (
        isinstance(exc, MelhorEnvioUnprocessable)
        and getattr(exc, "http_status", 422) == 422
    ):
        return "melhor_envio_provider_validation_error", None
    if isinstance(exc, MelhorEnvioInvalidResponse):
        return "melhor_envio_invalid_response", None
    if isinstance(exc, MelhorEnvioServerError):
        return "melhor_envio_provider_server_error", None
    if isinstance(
        exc, (MelhorEnvioUnauthorized, MelhorEnvioForbidden, MelhorEnvioInvalidGrant)
    ):
        return "melhor_envio_reauthorization_required", None
    return "melhor_envio_provider_unavailable", None


def _callback_code_for_client_error(exc, *, exchange):
    if isinstance(exc, MelhorEnvioTimeout):
        return "provider_timeout"
    if isinstance(exc, MelhorEnvioRateLimited):
        return "rate_limited"
    if isinstance(exc, MelhorEnvioInvalidResponse):
        return "invalid_response"
    if exchange and isinstance(
        exc, (MelhorEnvioUnauthorized, MelhorEnvioForbidden, MelhorEnvioInvalidGrant)
    ):
        return "oauth_denied"
    return "provider_unavailable"


def _refresh_failure(lease_id, *, reauth, code, retry_after_seconds=None):
    now = _now()
    failure = None
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if connection is None:
            return _error("melhor_envio_not_connected")
        if connection.refresh_lease_id != lease_id:
            return _error(
                "melhor_envio_provider_unavailable",
                retry_after_seconds=retry_after_seconds,
            )
        connection.refresh_lease_id = None
        connection.refresh_lease_expires_at = None
        if reauth:
            _mark_reauth_fields(connection, now)
            connection.version += 1
            connection.save(
                update_fields=[
                    "status",
                    "access_token_ciphertext",
                    "refresh_token_ciphertext",
                    "access_token_expires_at",
                    "refresh_token_expires_at",
                    "refresh_lease_id",
                    "refresh_lease_expires_at",
                    "last_error_code",
                    "last_error_at",
                    "version",
                    "updated_at",
                ]
            )
            failure = _error("melhor_envio_reauthorization_required")
        else:
            connection.last_error_code = code
            connection.last_error_at = now
            connection.version += 1
            connection.save(
                update_fields=[
                    "refresh_lease_id",
                    "refresh_lease_expires_at",
                    "last_error_code",
                    "last_error_at",
                    "version",
                    "updated_at",
                ]
            )
            failure = _error(
                code, retry_after_seconds=retry_after_seconds
            )
    return failure


def _refresh_success(lease_id, token_set):
    try:
        access_ciphertext = encrypt_token(token_set.access_token)
        refresh_ciphertext = encrypt_token(token_set.refresh_token)
    except MelhorEnvioTokenError:
        return _refresh_failure(
            lease_id,
            reauth=False,
            code="melhor_envio_invalid_response",
        ), None
    now = _now()
    lost = False
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if (
            connection is None
            or connection.refresh_lease_id != lease_id
            or connection.status != "connected"
        ):
            lost = True
        else:
            scopes = (
                _normalize_scopes(token_set.scopes)
                if token_set.scopes is not None
                else list(connection.granted_scopes)
            )
            connection.access_token_ciphertext = access_ciphertext
            connection.refresh_token_ciphertext = refresh_ciphertext
            connection.access_token_expires_at = now + timedelta(
                seconds=token_set.expires_in
            )
            connection.refresh_token_expires_at = now + timedelta(
                seconds=token_set.refresh_expires_in
            )
            connection.granted_scopes = scopes
            connection.last_refresh_at = now
            connection.last_error_code = None
            connection.last_error_at = None
            connection.refresh_lease_id = None
            connection.refresh_lease_expires_at = None
            connection.status = "connected"
            connection.version += 1
            connection.save(
                update_fields=[
                    "access_token_ciphertext",
                    "refresh_token_ciphertext",
                    "access_token_expires_at",
                    "refresh_token_expires_at",
                    "granted_scopes",
                    "last_refresh_at",
                    "last_error_code",
                    "last_error_at",
                    "refresh_lease_id",
                    "refresh_lease_expires_at",
                    "status",
                    "version",
                    "updated_at",
                ]
            )
            return None, (token_set.access_token, access_ciphertext)
    if lost:
        return _error("melhor_envio_provider_unavailable"), None
    return _error("melhor_envio_provider_unavailable"), None


def _refresh_with_lease(config, *, proactive, stale_ciphertext):
    lease_id = secrets.token_hex(16)
    now = _now()
    early = None
    early_result = None
    acquired = False
    refresh_plain = None

    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if connection is None or connection.status == "disconnected":
            early = _error("melhor_envio_not_connected")
        elif connection.status == "reauthorization_required":
            early = _error("melhor_envio_reauthorization_required")
        elif connection.status != "connected":
            early = _error("melhor_envio_not_connected")
        elif connection.environment != config.environment:
            _mark_reauth_fields(connection, now)
            connection.version += 1
            connection.save()
            early = _error("melhor_envio_reauthorization_required")
        elif not _scopes_satisfy(connection.granted_scopes):
            _mark_reauth_fields(connection, now)
            connection.version += 1
            connection.save()
            early = _error("melhor_envio_reauthorization_required")
        elif (
            not proactive
            and stale_ciphertext is not None
            and connection.access_token_ciphertext != stale_ciphertext
            and connection.access_token_expires_at
            and connection.access_token_expires_at > now
        ):
            try:
                early_result = (
                    decrypt_token(connection.access_token_ciphertext),
                    connection.access_token_ciphertext,
                )
            except MelhorEnvioTokenError:
                _mark_reauth_fields(connection, now)
                connection.version += 1
                connection.save()
                early = _error("melhor_envio_reauthorization_required")
        elif (
            proactive
            and connection.access_token_ciphertext
            and not _needs_proactive_refresh(connection, now)
        ):
            try:
                early_result = (
                    decrypt_token(connection.access_token_ciphertext),
                    connection.access_token_ciphertext,
                )
            except MelhorEnvioTokenError:
                _mark_reauth_fields(connection, now)
                connection.version += 1
                connection.save()
                early = _error("melhor_envio_reauthorization_required")
        elif (
            not connection.refresh_token_ciphertext
            or not connection.refresh_token_expires_at
            or connection.refresh_token_expires_at <= now
        ):
            _mark_reauth_fields(connection, now)
            connection.version += 1
            connection.save()
            early = _error("melhor_envio_reauthorization_required")
        elif (
            connection.refresh_lease_id
            and connection.refresh_lease_expires_at
            and connection.refresh_lease_expires_at > now
        ):
            if (
                proactive
                and connection.access_token_ciphertext
                and connection.access_token_expires_at
                and connection.access_token_expires_at > now
            ):
                try:
                    early_result = (
                        decrypt_token(connection.access_token_ciphertext),
                        connection.access_token_ciphertext,
                    )
                except MelhorEnvioTokenError:
                    _mark_reauth_fields(connection, now)
                    connection.version += 1
                    connection.save()
                    early = _error(
                        "melhor_envio_reauthorization_required"
                    )
            else:
                early = _error("melhor_envio_provider_unavailable")
        else:
            try:
                refresh_plain = decrypt_token(
                    connection.refresh_token_ciphertext
                )
            except MelhorEnvioTokenError:
                _mark_reauth_fields(connection, now)
                connection.version += 1
                connection.save()
                early = _error("melhor_envio_reauthorization_required")
            else:
                connection.refresh_lease_id = lease_id
                connection.refresh_lease_expires_at = now + timedelta(
                    seconds=REFRESH_LEASE_SECONDS
                )
                connection.save(
                    update_fields=[
                        "refresh_lease_id",
                        "refresh_lease_expires_at",
                        "updated_at",
                    ]
                )
                acquired = True

    if early is not None:
        raise early
    if early_result is not None:
        return early_result
    if not acquired:
        raise _error("melhor_envio_provider_unavailable")

    client = MelhorEnvioClient(config)
    try:
        token_set = client.refresh_token(refresh_plain)
    except (
        MelhorEnvioInvalidGrant,
        MelhorEnvioUnauthorized,
        MelhorEnvioForbidden,
    ):
        failure = _refresh_failure(
            lease_id, reauth=True, code="melhor_envio_reauthorization_required"
        )
        raise failure
    except MelhorEnvioError as exc:
        code, retry_after = _map_client_error(exc)
        if code == "melhor_envio_reauthorization_required":
            failure = _refresh_failure(lease_id, reauth=True, code=code)
            raise failure
        failure = _refresh_failure(
            lease_id,
            reauth=False,
            code=code,
            retry_after_seconds=retry_after,
        )
        raise failure

    if token_set.scopes is not None and not _scopes_satisfy(
        token_set.scopes
    ):
        failure = _refresh_failure(
            lease_id, reauth=True, code="melhor_envio_reauthorization_required"
        )
        raise failure

    failure, result = _refresh_success(lease_id, token_set)
    if failure is not None:
        raise failure
    return result


def _client_error_metadata(exc):
    if (
        not isinstance(exc, MelhorEnvioUnprocessable)
        or getattr(exc, "http_status", 422) != 422
    ):
        return {}
    http_status = getattr(exc, "http_status", 422)
    if (
        isinstance(http_status, bool)
        or not isinstance(http_status, int)
        or not 400 <= http_status <= 599
    ):
        http_status = 422
    return {
        "http_status": http_status,
        "validation_fields": sanitize_validation_fields(
            getattr(exc, "validation_fields", ())
        ),
    }


def _raise_operation_error(exc):
    code, retry_after = _map_client_error(exc)
    metadata = _client_error_metadata(exc)
    if code == "melhor_envio_reauthorization_required":
        _mark_reauthorization_and_raise()
    if code in CONNECTION_ERROR_CODES:
        _record_connection_error(code)
    raise _error(code, retry_after_seconds=retry_after, **metadata)


def _call_authenticated(operation):
    config = _require_config()
    token, ciphertext = _valid_access_snapshot(config)
    client = MelhorEnvioClient(config)
    try:
        return operation(client, token)
    except MelhorEnvioUnauthorized:
        token2, _ciphertext2 = _refresh_with_lease(
            config, proactive=False, stale_ciphertext=ciphertext
        )
        try:
            return operation(client, token2)
        except MelhorEnvioUnauthorized:
            _mark_reauthorization_and_raise()
        except MelhorEnvioForbidden:
            _mark_reauthorization_and_raise()
        except MelhorEnvioError as exc:
            _raise_operation_error(exc)
    except MelhorEnvioForbidden:
        _mark_reauthorization_and_raise()
    except MelhorEnvioError as exc:
        _raise_operation_error(exc)


def sync_melhor_envio_catalog():
    config = _require_config()
    _require_connected_connection(config)
    me = _call_authenticated(lambda client, token: client.get_me(token))
    companies = _call_authenticated(
        lambda client, token: client.list_companies(token)
    )
    services = _call_authenticated(
        lambda client, token: client.list_services(token)
    )
    company_ids = {company.external_id for company in companies}
    if any(service.company_external_id not in company_ids for service in services):
        _record_connection_error("melhor_envio_invalid_response")
        raise _error("melhor_envio_invalid_response")

    now = _now()
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if (
            connection is None
            or connection.status != "connected"
            or connection.environment != config.environment
        ):
            raise _error("melhor_envio_not_connected")

        existing_companies = {
            company.external_id: company
            for company in MelhorEnvioCompany.objects.select_for_update().all()
        }
        provider_company_ids = set()
        company_objects = {}
        for info in companies:
            provider_company_ids.add(info.external_id)
            company = existing_companies.get(info.external_id)
            if company is None:
                company = MelhorEnvioCompany.objects.create(
                    external_id=info.external_id,
                    name=info.name,
                    picture_url=info.picture_url,
                    is_available=True,
                    last_seen_at=now,
                )
            else:
                company.name = info.name
                company.picture_url = info.picture_url
                company.is_available = True
                company.last_seen_at = now
                company.save(
                    update_fields=[
                        "name",
                        "picture_url",
                        "is_available",
                        "last_seen_at",
                        "updated_at",
                    ]
                )
            company_objects[info.external_id] = company
        for external_id, company in existing_companies.items():
            if external_id not in provider_company_ids and company.is_available:
                company.is_available = False
                company.save(update_fields=["is_available", "updated_at"])

        existing_services = {
            service.external_id: service
            for service in MelhorEnvioService.objects.select_for_update().all()
        }
        provider_service_ids = set()
        for info in services:
            provider_service_ids.add(info.external_id)
            company = company_objects[info.company_external_id]
            service = existing_services.get(info.external_id)
            if service is None:
                MelhorEnvioService.objects.create(
                    external_id=info.external_id,
                    company=company,
                    name=info.name,
                    type=info.type,
                    range=info.range,
                    is_available=True,
                    is_enabled=False,
                    last_seen_at=now,
                )
            else:
                changed = (
                    service.name != info.name
                    or service.company_id != company.pk
                    or service.type != info.type
                    or service.range != info.range
                    or not service.is_available
                )
                service.name = info.name
                service.company = company
                service.type = info.type
                service.range = info.range
                service.is_available = True
                service.last_seen_at = now
                update_fields = [
                    "name",
                    "company",
                    "type",
                    "range",
                    "is_available",
                    "last_seen_at",
                    "updated_at",
                ]
                if changed:
                    service.version += 1
                    update_fields.append("version")
                service.save(update_fields=update_fields)
        for external_id, service in existing_services.items():
            if external_id not in provider_service_ids and service.is_available:
                service.is_available = False
                service.version += 1
                service.save(
                    update_fields=["is_available", "version", "updated_at"]
                )

        connection.account_name = me.name
        connection.account_email = me.email
        connection.last_sync_at = now
        connection.last_error_code = None
        connection.last_error_at = None
        connection.version += 1
        connection.save(
            update_fields=[
                "account_name",
                "account_email",
                "last_sync_at",
                "last_error_code",
                "last_error_at",
                "version",
                "updated_at",
            ]
        )
    return {
        "companies": len(companies),
        "services": len(services),
    }


def _expected_version_field(data):
    if "expected_version" not in data:
        raise ShippingValidationError(
            {"expected_version": ["Informe a versão atual."]}
        )
    return _expected_version(data["expected_version"])


def update_melhor_envio_service(service_id, *, is_enabled, expected_version):
    expected = _expected_version(expected_version)
    enabled = _boolean(is_enabled, "is_enabled")
    not_found = False
    conflict = False
    unavailable = False
    with transaction.atomic():
        service = (
            MelhorEnvioService.objects.select_for_update()
            .select_related("company")
            .filter(pk=service_id)
            .first()
        )
        if service is None:
            not_found = True
        elif service.version != expected:
            conflict = True
        elif enabled and not service.is_available:
            unavailable = True
        else:
            service.is_enabled = enabled
            service.version += 1
            service.save(
                update_fields=["is_enabled", "version", "updated_at"]
            )
    if not_found:
        raise _error("melhor_envio_service_not_found")
    if conflict:
        raise _error("melhor_envio_version_conflict")
    if unavailable:
        raise _error("melhor_envio_service_unavailable")
    return service


def disconnect_melhor_envio(data):
    if not isinstance(data, dict):
        raise ShippingValidationError(
            {"non_field_errors": ["Envie um objeto JSON."]}
        )
    allowed = {"confirm", "expected_version"}
    if set(data) - allowed:
        raise ShippingValidationError(
            {"non_field_errors": ["Campo desconhecido."]}
        )
    if data.get("confirm") is not True:
        raise ShippingValidationError(
            {"confirm": ["Confirme a desconexão."]}
        )
    expected = _expected_version_field(data)
    not_connected = False
    conflict = False
    now = _now()
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if connection is None or connection.status == "disconnected":
            not_connected = True
        elif connection.version != expected:
            conflict = True
        else:
            connection.status = MelhorEnvioConnection.Status.DISCONNECTED
            connection.access_token_ciphertext = None
            connection.refresh_token_ciphertext = None
            connection.access_token_expires_at = None
            connection.refresh_token_expires_at = None
            connection.refresh_lease_id = None
            connection.refresh_lease_expires_at = None
            connection.external_account_id = None
            connection.account_name = None
            connection.account_email = None
            connection.granted_scopes = []
            connection.disconnected_at = now
            connection.last_error_code = None
            connection.last_error_at = None
            connection.version += 1
            connection.save()
            MelhorEnvioCompany.objects.filter(is_available=True).update(
                is_available=False, updated_at=now
            )
            MelhorEnvioService.objects.filter(is_available=True).update(
                is_available=False,
                version=F("version") + 1,
                updated_at=now,
            )
    if not_connected:
        raise _error("melhor_envio_not_connected")
    if conflict:
        raise _error("melhor_envio_version_conflict")
    return connection


def _consume_oauth_state(user, session, provided_state):
    try:
        record = session.pop(OAUTH_SESSION_KEY, None)
    except Exception:
        record = None
    try:
        session.modified = True
    except Exception:
        pass
    if not isinstance(record, dict):
        return False
    if (
        not isinstance(provided_state, str)
        or not provided_state
        or len(provided_state) > 256
    ):
        return False
    state = record.get("state")
    issued_at = record.get("issued_at")
    user_id = record.get("user_id")
    if (
        not isinstance(state, str)
        or not isinstance(issued_at, int)
        or isinstance(issued_at, bool)
        or not isinstance(user_id, int)
        or isinstance(user_id, bool)
    ):
        return False
    if user_id != getattr(user, "pk", None):
        return False
    now_ts = int(_now().timestamp())
    if issued_at > now_ts or now_ts - issued_at > OAUTH_STATE_TTL_SECONDS:
        return False
    return secrets.compare_digest(state, provided_state)


def _session_save(session):
    save = getattr(session, "save", None)
    if callable(save):
        save()


def start_melhor_envio_authorization(user, session):
    config = _require_config()
    connection = MelhorEnvioConnection.objects.filter(pk=1).first()
    if (
        connection is not None
        and connection.status == "connected"
        and _scopes_satisfy(connection.granted_scopes)
        and connection.access_token_ciphertext
        and connection.refresh_token_ciphertext
    ):
        raise _error("melhor_envio_already_connected")
    state = secrets.token_urlsafe(32)
    session[OAUTH_SESSION_KEY] = {
        "state": state,
        "issued_at": int(_now().timestamp()),
        "user_id": user.pk,
    }
    try:
        session.modified = True
    except Exception:
        pass
    client = MelhorEnvioClient(config)
    return client.authorization_url(state)


def _persist_reauth_from_scope(config, scopes):
    now = _now()
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if connection is not None and (
            connection.status == "connected"
            or connection.access_token_ciphertext
            or connection.refresh_token_ciphertext
        ):
            return
        values = {
            "environment": config.environment,
            "status": MelhorEnvioConnection.Status.REAUTHORIZATION_REQUIRED,
            "granted_scopes": _normalize_scopes(scopes),
            "access_token_ciphertext": None,
            "refresh_token_ciphertext": None,
            "access_token_expires_at": None,
            "refresh_token_expires_at": None,
            "refresh_lease_id": None,
            "refresh_lease_expires_at": None,
            "last_error_code": "melhor_envio_reauthorization_required",
            "last_error_at": now,
        }
        if connection is None:
            MelhorEnvioConnection.objects.create(pk=1, **values)
        else:
            for field, value in values.items():
                setattr(connection, field, value)
            connection.version += 1
            connection.save()


def handle_melhor_envio_callback(user, session, params):
    getter = getattr(params, "get", None)
    provided_state = getter("state") if callable(getter) else None
    valid_state = _consume_oauth_state(user, session, provided_state)
    _session_save(session)
    if not valid_state:
        return "oauth_state_invalid"

    runtime = get_melhor_envio_runtime()
    if not runtime["enabled"] or not runtime["configured"]:
        return "not_configured"
    config = runtime["config"]
    error = getter("error") if callable(getter) else None
    if error is not None:
        return "oauth_denied"
    code = getter("code") if callable(getter) else None
    if (
        not isinstance(code, str)
        or not code
        or len(code) > 2048
        or any(char.isspace() for char in code)
    ):
        return "oauth_state_invalid"

    client = MelhorEnvioClient(config)
    try:
        token_set = client.exchange_code(code)
    except MelhorEnvioError as exc:
        return _callback_code_for_client_error(exc, exchange=True)

    scopes = (
        _normalize_scopes(token_set.scopes)
        if token_set.scopes is not None
        else list(REQUIRED_SCOPES)
    )
    if not _scopes_satisfy(scopes):
        _persist_reauth_from_scope(config, scopes)
        return "reauthorization_required"

    try:
        me = client.get_me(token_set.access_token)
    except MelhorEnvioError as exc:
        return _callback_code_for_client_error(exc, exchange=False)

    try:
        access_ciphertext = encrypt_token(token_set.access_token)
        refresh_ciphertext = encrypt_token(token_set.refresh_token)
    except MelhorEnvioTokenError:
        return "provider_unavailable"

    now = _now()
    access_expires_at = now + timedelta(seconds=token_set.expires_in)
    refresh_expires_at = now + timedelta(seconds=token_set.refresh_expires_in)
    blocked = False
    with transaction.atomic():
        connection = (
            MelhorEnvioConnection.objects.select_for_update()
            .filter(pk=1)
            .first()
        )
        if (
            connection is not None
            and connection.status == "connected"
            and _scopes_satisfy(connection.granted_scopes)
            and connection.access_token_ciphertext
            and connection.refresh_token_ciphertext
        ):
            blocked = True
        elif connection is None:
            MelhorEnvioConnection.objects.create(
                pk=1,
                environment=config.environment,
                status=MelhorEnvioConnection.Status.CONNECTED,
                external_account_id=me.external_id,
                account_name=me.name,
                account_email=me.email,
                granted_scopes=scopes,
                access_token_ciphertext=access_ciphertext,
                refresh_token_ciphertext=refresh_ciphertext,
                access_token_expires_at=access_expires_at,
                refresh_token_expires_at=refresh_expires_at,
                connected_at=now,
                version=0,
            )
        else:
            connection.environment = config.environment
            connection.status = MelhorEnvioConnection.Status.CONNECTED
            connection.external_account_id = me.external_id
            connection.account_name = me.name
            connection.account_email = me.email
            connection.granted_scopes = scopes
            connection.access_token_ciphertext = access_ciphertext
            connection.refresh_token_ciphertext = refresh_ciphertext
            connection.access_token_expires_at = access_expires_at
            connection.refresh_token_expires_at = refresh_expires_at
            connection.refresh_lease_id = None
            connection.refresh_lease_expires_at = None
            connection.connected_at = now
            connection.disconnected_at = None
            connection.last_refresh_at = None
            connection.last_sync_at = None
            connection.last_error_code = None
            connection.last_error_at = None
            connection.version += 1
            connection.save()
    return "already_connected" if blocked else "connected"
