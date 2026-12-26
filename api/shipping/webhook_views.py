import logging

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from .http import error_response
from .melhor_envio_config import get_melhor_envio_runtime
from .models import MelhorEnvioWebhookEvent
from .tasks import process_melhor_envio_webhook_event
from .webhook_services import (
    parse_webhook_payload,
    store_webhook_event,
    verify_signature,
    webhook_max_attempts,
)

logger = logging.getLogger(__name__)


def _method_not_allowed():
    return error_response(
        405, "method_not_allowed", "Método não permitido."
    )


def _body_limit():
    try:
        limit = int(
            getattr(settings, "MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES", 65536)
        )
    except (TypeError, ValueError):
        limit = 65536
    return max(1, limit)


def _payload_too_large():
    return error_response(
        413, "payload_too_large", "Corpo da requisição muito grande."
    )


@method_decorator(csrf_exempt, name="dispatch")
class MelhorEnvioWebhookView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return _method_not_allowed()
        return View.dispatch(self, request, *args, **kwargs)

    def post(self, request):
        runtime = get_melhor_envio_runtime()
        config = runtime.get("config")
        secret = getattr(config, "client_secret", "") if config else ""
        if (
            not runtime.get("enabled")
            or not runtime.get("configured")
            or not isinstance(secret, str)
            or not secret
        ):
            return error_response(
                503, "webhook_unavailable", "Webhook indisponível."
            )

        content_type = (request.content_type or "").split(";", 1)[0]
        if content_type.strip().lower() != "application/json":
            return error_response(
                415,
                "unsupported_media_type",
                "Envie o corpo como application/json.",
            )

        body, error = self._read_body(request)
        if error is not None:
            return error

        signature = request.headers.get("X-ME-Signature", "")
        if not verify_signature(body, signature, secret):
            return error_response(
                401, "invalid_signature", "Assinatura inválida."
            )

        try:
            payload = parse_webhook_payload(body)
            event, created = store_webhook_event(payload)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return error_response(
                400, "invalid_payload", "Payload inválido."
            )
        except DatabaseError:
            return error_response(
                503, "webhook_unavailable", "Webhook indisponível."
            )

        # Provider retries must recover events whose first enqueue failed.
        should_enqueue = created or (
            (event.processing_status == "failed" or bool(event.last_error_code))
            and event.processing_status
            in (
                MelhorEnvioWebhookEvent.ProcessingStatus.RECEIVED,
                MelhorEnvioWebhookEvent.ProcessingStatus.FAILED,
            )
            and event.attempts < webhook_max_attempts()
        )
        if should_enqueue:
            event_id = str(event.pk)

            def enqueue(event_id=event_id):
                try:
                    process_melhor_envio_webhook_event.delay(event_id)
                except Exception:
                    logger.warning(
                        "melhor_envio_webhook_enqueue_failed",
                        extra={"event_id": event_id},
                    )
                    MelhorEnvioWebhookEvent.objects.filter(
                        pk=event_id,
                        processing_status=(
                            MelhorEnvioWebhookEvent.ProcessingStatus.RECEIVED
                        ),
                    ).update(
                        processing_status=(
                            MelhorEnvioWebhookEvent.ProcessingStatus.FAILED
                        ),
                        last_error_code="queue_unavailable",
                    )

            transaction.on_commit(enqueue)
        return JsonResponse({"status": "ok"}, status=200)

    def _read_body(self, request):
        limit = _body_limit()
        raw_length = request.META.get("CONTENT_LENGTH")
        if raw_length not in (None, ""):
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                return None, error_response(
                    400, "invalid_request", "Requisição inválida."
                )
            if length < 0:
                return None, error_response(
                    400, "invalid_request", "Requisição inválida."
                )
            if length > limit:
                return None, _payload_too_large()
        try:
            body = request.body
        except RequestDataTooBig:
            return None, _payload_too_large()
        if len(body) > limit:
            return None, _payload_too_large()
        if not body:
            return None, error_response(
                400, "invalid_json", "Corpo JSON inválido."
            )
        return body, None
