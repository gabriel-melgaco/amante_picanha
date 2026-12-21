from django.contrib import admin

from .models import (
    DispatchBox,
    MelhorEnvioCompany,
    MelhorEnvioConnection,
    MelhorEnvioService,
    ShippingOrigin,
    ShippingSettings,
)

admin.site.register(ShippingSettings)
admin.site.register(ShippingOrigin)
admin.site.register(DispatchBox)


@admin.register(MelhorEnvioConnection)
class MelhorEnvioConnectionAdmin(admin.ModelAdmin):
    fields = (
        "environment",
        "status",
        "external_account_id",
        "account_name",
        "account_email",
        "granted_scopes",
        "access_token_expires_at",
        "refresh_token_expires_at",
        "refresh_lease_expires_at",
        "connected_at",
        "disconnected_at",
        "last_refresh_at",
        "last_sync_at",
        "last_error_code",
        "last_error_at",
        "version",
        "created_at",
        "updated_at",
    )
    readonly_fields = fields
    list_display = (
        "environment",
        "status",
        "account_name",
        "account_email",
        "last_refresh_at",
        "last_sync_at",
        "last_error_code",
        "version",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MelhorEnvioCompany)
class MelhorEnvioCompanyAdmin(admin.ModelAdmin):
    fields = (
        "external_id",
        "name",
        "picture_url",
        "is_available",
        "first_seen_at",
        "last_seen_at",
        "created_at",
        "updated_at",
    )
    readonly_fields = fields
    list_display = (
        "external_id",
        "name",
        "is_available",
        "last_seen_at",
    )

    def has_add_permission(self, request):
        return False


@admin.register(MelhorEnvioService)
class MelhorEnvioServiceAdmin(admin.ModelAdmin):
    fields = (
        "external_id",
        "company",
        "name",
        "type",
        "range",
        "is_available",
        "is_enabled",
        "version",
        "first_seen_at",
        "last_seen_at",
        "created_at",
        "updated_at",
    )
    readonly_fields = fields
    list_display = (
        "external_id",
        "name",
        "company",
        "is_available",
        "is_enabled",
        "version",
    )

    def has_add_permission(self, request):
        return False
