from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from accounts.admin_access import admin_user_or_error
from accounts.permissions import can_access_admin
from accounts.views import private_json

from .audience import (
    client_ip,
    is_bot,
    is_internal_ip,
    is_public_referer,
    local_day,
    rate_limited,
    record_visit,
)
from .dashboard import build_dashboard, resolve_period


def _field_error(fields):
    return private_json(
        {
            "code": "validation_error",
            "detail": "Dados inválidos.",
            "fields": fields,
        },
        status=400,
    )


class AudienceConfigView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return HttpResponse(status=405)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return private_json(
            {
                "enabled": bool(
                    getattr(settings, "AUDIENCE_TRACKING_ENABLED", False)
                )
            }
        )


@method_decorator(csrf_exempt, name="dispatch")
class AudienceVisitView(View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return HttpResponse(status=405)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        if not getattr(settings, "AUDIENCE_TRACKING_ENABLED", False):
            return HttpResponse(status=204)
        if not is_public_referer(request):
            return HttpResponse(status=204)
        if is_bot(request.META.get("HTTP_USER_AGENT", "")):
            return HttpResponse(status=204)
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and can_access_admin(user)
        ):
            return HttpResponse(status=204)
        ip = client_ip(request)
        if ip is None or is_internal_ip(ip):
            return HttpResponse(status=204)
        now = timezone.now()
        day = local_day(now)
        if rate_limited(ip, day, now=now):
            response = HttpResponse(status=429)
            response["Retry-After"] = "60"
            return response
        record_visit(request, now=now)
        return HttpResponse(status=204)


class ManagementDashboardView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        _user, error = admin_user_or_error(request)
        if error is not None:
            return error
        if request.method.lower() not in self.http_method_names:
            return private_json(
                {"code": "method_not_allowed", "detail": "Método não permitido."},
                status=405,
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        period, errors = resolve_period(
            request.GET.get("period"),
            request.GET.get("from"),
            request.GET.get("to"),
        )
        if errors:
            return _field_error(errors)
        payload = build_dashboard(
            period["start"],
            period["end"],
            period["key"],
            now=timezone.now(),
        )
        return private_json(payload)
