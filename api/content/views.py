from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from accounts.admin_access import admin_user_or_error
from accounts.views import private_json

from .http import (
    error_response,
    field_error_response,
    parse_json_object,
    serialize_home_content,
    serialize_management_home_content,
)
from .services import (
    HomeContentConflict,
    HomeContentValidationError,
    get_home_content,
    update_home_content,
)


@method_decorator(csrf_exempt, name="dispatch")
class PublicHomeContentView(View):
    http_method_names = ["get"]

    def dispatch(self, request, *args, **kwargs):
        if request.method.lower() not in self.http_method_names:
            return error_response(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return private_json(
            {"content": serialize_home_content(get_home_content())}
        )


class ManagementHomeContentView(View):
    http_method_names = ["get", "patch"]

    def dispatch(self, request, *args, **kwargs):
        _user, error = admin_user_or_error(request)
        if error is not None:
            return error
        if request.method.lower() not in self.http_method_names:
            return error_response(
                405, "method_not_allowed", "Método não permitido."
            )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return private_json(
            {
                "content": serialize_management_home_content(
                    get_home_content()
                )
            }
        )

    def patch(self, request):
        data, error = parse_json_object(request)
        if error is not None:
            return error
        if "expected_version" not in data:
            return field_error_response(
                {"expected_version": ["Informe a versão atual."]}
            )
        expected_version = data.pop("expected_version")
        try:
            content = update_home_content(data, expected_version)
        except HomeContentValidationError as exc:
            return field_error_response(exc.fields)
        except HomeContentConflict as exc:
            return error_response(409, exc.code, exc.detail)
        return private_json(
            {"content": serialize_management_home_content(content)}
        )
