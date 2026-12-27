from django.contrib.auth import get_user_model
from django.views import View

from accounts.admin_access import admin_user_or_error
from accounts.constants import ADMIN_GROUP_NAME
from accounts.views import private_json
from products.http import paginate

from .http import mask_document, parse_pagination


class ManagementClientListView(View):
    http_method_names = ["get"]

    def get(self, request):
        _, error = admin_user_or_error(request)
        if error is not None:
            return error
        page, page_size, error = parse_pagination(request)
        if error is not None:
            return error

        users = (
            get_user_model().objects
            .filter(is_staff=False, is_superuser=False)
            .exclude(groups__name=ADMIN_GROUP_NAME)
            .select_related("client_profile")
            .order_by("-date_joined", "-pk")
        )
        count, pages, users = paginate(users, page, page_size)
        results = []
        for user in users:
            profile = getattr(user, "client_profile", None)
            results.append({
                "id": user.pk,
                "email": user.email,
                "is_active": user.is_active,
                "date_joined": user.date_joined.isoformat(),
                "profile": {
                    "person_type": profile.person_type,
                    "name": profile.full_name or profile.legal_name,
                    "trade_name": profile.trade_name,
                    "responsible_name": profile.responsible_name,
                    "document_masked": mask_document(profile),
                    "phone": profile.phone,
                } if profile else None,
            })
        return private_json({
            "count": count,
            "page": page,
            "page_size": page_size,
            "pages": pages,
            "results": results,
        })
